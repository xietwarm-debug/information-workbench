"""
homepage.py —— 今日情报（首页准入）与信息质量相关 API

核心：首页不再"按时间取前 10 条"，而是走 value.homepage_gate() 准入门槛：
  - 时间：只看 NEW/UPDATED（BACKFILL 不进首页）
  - 层级：只接受 S/A
  - 门槛：全球重要性 / 置信度 / 完整性
  - 配额：同机构 ≤2、同领域 ≤3、同一事件只取一条
  - 不足 10 条就少于 10 条；0 条就明确说明原因
  - 未分析内容进入「尚待判断」区，不冒充重要情报
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter
from sqlalchemy import func, select

from ..db import raw_connect, session_scope
from ..models import Article, ArticleAnalysis, DailyBrief, Publisher, Topic, TopicMatch
from ..quality import assess_service, time_model, value
from .common import article_card, iso

router = APIRouter(tags=["homepage"])


def _tz() -> str:
    try:
        from ..services.settings_service import get
        return (get("ui", {}) or {}).get("timezone") or "Asia/Shanghai"
    except Exception:  # noqa: BLE001
        return "Asia/Shanghai"


@router.get("/home")
def home(day: str | None = None, hours: int = 24, include_pending: bool = True):
    """今日情报：{top_changes, pending, watchlist, domains, stats}"""
    tz = _tz()
    start, end, day_str = time_model.brief_window(day, tz, hours)
    # 查看历史某一天时，不把发布时间未知的存量内容带进那一天
    today_str = datetime.now(timezone.utc).astimezone().strftime('%Y-%m-%d')
    cands = assess_service.load_candidates(
        start, end, limit=600,
        include_unknown_date=(day is None or day_str == today_str))
    gate = value.homepage_gate(cands)
    with session_scope() as s:
        def enrich(c: dict) -> dict:
            a = s.get(Article, c["article_id"])
            if a is None:
                return c
            an = s.execute(select(ArticleAnalysis)
                           .where(ArticleAnalysis.article_id == a.article_id)
                           .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
            pub = s.get(Publisher, a.pub_id) if a.pub_id else None
            card = article_card(a, an, pub, None)
            card.update({
                "value_tier": a.value_tier,
                "content_kind": a.content_kind,
                "content_kind_zh": value.CONTENT_KINDS.get(a.content_kind or "", a.content_kind),
                "time_state": a.time_state,
                "time_state_zh": time_model.TIME_STATES.get(a.time_state or "", a.time_state),
                "time_state_reason": a.time_state_reason,
                "global_importance": a.global_importance,
                "domain_importance": a.domain_importance,
                "completeness": a.completeness,
                "rule_confidence": a.rule_confidence,
                "publisher_domain": a.publisher_domain,
                "domain_method": a.domain_method,
                "topic_tags": (a.topic_tags or "").split(",") if a.topic_tags else [],
                "extraction_status": a.extraction_status,
                "value_detail": (a.source_metadata or {}).get("value_detail"),
            })
            return card

        top = [enrich(c) for c in gate["selected"]]
        pending = [enrich(c) for c in gate["pending"]] if include_pending else []

        # 领域动态（只看 NEW/UPDATED，且按领域统计 S/A/B）
        dom_rows = s.execute(
            select(Article.primary_domain, Article.value_tier, func.count())
            .where(Article.time_state.in_(("NEW", "UPDATED")))
            .where(Article.published_at >= start.replace(tzinfo=None))
            .where(Article.published_at < end.replace(tzinfo=None))
            .where(Article.duplicate_of.is_(None))
            .group_by(Article.primary_domain, Article.value_tier)).all()
        dom_stats: dict[str, dict] = {}
        for d, tier, n in dom_rows:
            key = d or "未分类"
            dom_stats.setdefault(key, {"domain": key, "total": 0, "S": 0, "A": 0, "B": 0,
                                       "C": 0, "D": 0, "U": 0})
            dom_stats[key]["total"] += n
            dom_stats[key][tier or "U"] = dom_stats[key].get(tier or "U", 0) + n

        # 关注主题动态（窗口内）
        personal = []
        tms = s.execute(select(TopicMatch).where(TopicMatch.matched_at >= start)
                        .limit(60)).scalars().all()
        tnames = {t.id: t.name for t in s.execute(select(Topic)).scalars().all()}
        for tm in tms:
            a = s.get(Article, tm.article_id)
            if a is None or a.duplicate_of is not None:
                continue
            item = enrich({"article_id": a.article_id})
            item["topic"] = tnames.get(tm.topic_id)
            item["match_reason"] = tm.reason
            personal.append(item)
            if len(personal) >= 8:
                break

        # 值得继续观察：B 级但证据强/置信度低的
        watch = [enrich(c) for c in cands if c.get("value_tier") == "B"
                 and (c.get("domain_importance") or 0) >= 58][:8]

        brief = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day_str)
                          ).scalars().first()
        # 口径说明：
        #  new_or_updated / unknown_date / future_date  = 发布时间落在窗口内的候选
        #  backfill_collected_today = 今天采集到的、但发布于更早的历史内容（不进今日情报）
        backfill_today = s.execute(
            select(func.count()).select_from(Article)
            .where(Article.time_state == "BACKFILL")
            .where(Article.collected_at >= start.replace(tzinfo=None))
            .where(Article.collected_at < end.replace(tzinfo=None))).scalar_one()
        counts = {
            "candidates_in_window": gate["stats"]["candidates"],
            "new_or_updated": sum(1 for c in cands if c.get("time_state") in ("NEW", "UPDATED")),
            "backfill_collected_today": backfill_today,
            "unknown_date": sum(1 for c in cands if c.get("time_state") == "UNKNOWN_DATE"),
            "future_date": sum(1 for c in cands if c.get("time_state") == "FUTURE_DATE"),
            "pending": gate["stats"]["pending"],
        }
    return {
        "day": day_str, "timezone": tz,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
        "top_changes": top,
        "pending": pending,
        "watchlist": watch,
        "personal": personal,
        "domains": sorted(dom_stats.values(), key=lambda x: -x["total"]),
        "stats": {**gate["stats"], **counts},
        "brief": {
            "exists": brief is not None,
            "ai_status": brief.ai_status if brief else None,
            "generated_at": iso(brief.generated_at) if brief else None,
            "narrative_zh": brief.narrative_zh if brief else None,
        },
        "thresholds_explained": {
            "tier": "只收 S（重大变化）与 A（重要信息）",
            "global_importance": value.HOMEPAGE_MIN_GLOBAL,
            "confidence": value.HOMEPAGE_MIN_CONF,
            "completeness": value.HOMEPAGE_MIN_COMPLETE,
            "per_publisher": value.HOMEPAGE_PER_PUBLISHER,
            "per_domain": value.HOMEPAGE_PER_DOMAIN,
            "max_items": value.HOMEPAGE_MAX_ITEMS,
        },
    }


@router.get("/quality/distribution")
def quality_distribution(days: int = 7):
    """质量分布：层级 × 内容类型 × 时间状态 × 领域判定方式 × 语言（真实数据）"""
    since = (datetime.now(timezone.utc) - timedelta(days=days)).replace(tzinfo=None)
    con = raw_connect()
    try:
        def dist(col: str) -> dict:
            rows = con.execute(
                "SELECT COALESCE(%s,'(NULL)'), COUNT(*) FROM articles WHERE collected_at >= ? "
                "GROUP BY 1 ORDER BY 2 DESC" % col, (since.isoformat(sep=" "),)).fetchall()
            return dict(rows)

        home_rate = con.execute(
            "SELECT COUNT(*) FROM articles WHERE time_state IN ('NEW','UPDATED') "
            "AND value_tier IN ('S','A') AND collected_at >= ?",
            (since.isoformat(sep=" "),)).fetchone()[0]
        total_recent = con.execute("SELECT COUNT(*) FROM articles WHERE collected_at >= ?",
                                   (since.isoformat(sep=" "),)).fetchone()[0]
        new_updated = con.execute(
            "SELECT COUNT(*) FROM articles WHERE time_state IN ('NEW','UPDATED') "
            "AND collected_at >= ?", (since.isoformat(sep=" "),)).fetchone()[0]
        high_all = con.execute(
            "SELECT COUNT(*) FROM articles WHERE value_tier IN ('S','A') "
            "AND collected_at >= ?", (since.isoformat(sep=" "),)).fetchone()[0]
        return {
            "window_days": days, "total": total_recent,
            "by_tier": dist("value_tier"), "by_content_kind": dist("content_kind"),
            "by_time_state": dist("time_state"), "by_domain_method": dist("domain_method"),
            "by_language": dist("original_language"),
            "by_primary_domain": dist("primary_domain"),
            "new_or_updated": new_updated,
            "high_value_count": high_all,
            # 口径：窗口内 S/A 占"窗口内新发布(UPDATED/NEW)"的比例 —— 这是首页真实可用供给
            "high_value_ratio": round(100.0 * home_rate / new_updated, 1) if new_updated else 0.0,
            "high_value_ratio_all": round(100.0 * high_all / total_recent, 1) if total_recent else 0.0,
            "content_kinds_legend": value.CONTENT_KINDS,
            "tiers_legend": value.VALUE_TIERS,
            "time_states_legend": time_model.TIME_STATES,
        }
    finally:
        con.close()


@router.post("/quality/reassess")
def reassess(limit: int = 200, article_id: int | None = None):
    """重算价值/时间/语言/领域（不触碰收藏、笔记、阅读状态与原始采集记录）"""
    if article_id:
        return {"ok": True, "result": assess_service.assess_article_id(article_id)}
    r = assess_service.reprocess(limit=limit, only_missing=False)
    return {"ok": True, **r}
