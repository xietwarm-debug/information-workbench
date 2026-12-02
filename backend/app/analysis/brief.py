"""
brief.py —— 每日情报简报（v0.2.1 重写）

修复的问题（任务书 §06/§12）：
1. **窗口错误**：v0.2.0 的 `build_brief(day=...)` 虽然收 day，但内部用 `now - 24h` 算窗口，
   历史简报会混入"今天"的信息。现在统一用 `time_model.brief_window(day, tz)`：
   本地自然日 [00:00, 次日 00:00)，时区默认 Asia/Shanghai（可配）。
2. **历史补采混入**：BACKFILL 不再进入"今日重要变化"；
   为历史日期重生成时会显式标注 `rebuild_from_backfill=true`。
3. **三个层次**（3 分钟 / 10 分钟 / 专题）共享同一批分析结果，不重复调用模型。
4. 每条判断都带 `article_id` 与原文 `url`，可追溯。
5. 没有达标内容时留空并说明原因，不强行填充。
"""
from __future__ import annotations

from ..material_migration import archive_document

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import session_scope
from ..models import (Article, ArticleAnalysis, DailyBrief, Publisher, Topic, TopicMatch)
from ..services.settings_service import ai_runtime_config, get as get_setting
from ..quality import time_model, value
from . import prompts
from .client import AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json

LEVELS = {
    "quick": "3 分钟快速了解（最多 5 条重要变化）",
    "deep": "10 分钟深度了解（重要变化 + 分领域动态）",
    "topic": "专题研究简报（基于你的关注主题）",
}


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _tz() -> str:
    return ((get_setting("ui", {}) or {}).get("timezone")) or "Asia/Shanghai"


def _card(s, a: Article, an: ArticleAnalysis | None, pub: Publisher | None) -> dict:
    return {
        "article_id": a.article_id,
        "title": a.original_title,
        "title_zh": a.title_zh,
        "summary": (an.summary_one_line if an else None) or a.summary_zh or "",
        "publisher": (pub.name if pub else None),
        "pub_id": a.pub_id,
        "domain": a.primary_domain,
        "publisher_domain": a.publisher_domain,
        "content_kind": a.content_kind,
        "content_kind_zh": value.CONTENT_KINDS.get(a.content_kind or "", a.content_kind),
        "value_tier": a.value_tier,
        "tier": a.source_tier,
        "global_importance": a.global_importance,
        "domain_importance": a.domain_importance,
        "confidence": (an.confidence if an else a.rule_confidence),
        "needs_verification": bool(an.needs_verification) if an else False,
        "published_at": _aware(a.published_at).isoformat() if a.published_at else None,
        "collected_at": _aware(a.collected_at).isoformat() if a.collected_at else None,
        "time_state": a.time_state,
        "url": a.original_url,
        "analyzed": an is not None,
        "score_reason": (an.score_reason if an else None),
    }


def build_brief(day: str | None = None, window_hours: int = 24, ai: bool = True,
                tz_name: str | None = None) -> dict:
    tz = tz_name or _tz()
    start, end, day_str = time_model.brief_window(day, tz, window_hours)
    naive_start = start.replace(tzinfo=None)
    naive_end = end.replace(tzinfo=None)
    now = datetime.now(timezone.utc)
    rebuild = end < now - timedelta(hours=1)      # 生成"过去的日期" → 属于回溯重建

    with session_scope() as s:
        rows = s.execute(
            select(Article, ArticleAnalysis, Publisher)
            .outerjoin(ArticleAnalysis, ArticleAnalysis.article_id == Article.article_id)
            .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
            .where(Article.duplicate_of.is_(None))
            .where(Article.processing_status != "FILTERED")
            .where(Article.published_at.isnot(None))
            .where(Article.published_at >= naive_start)
            .where(Article.published_at < naive_end)).all()

        # 只保留 NEW / UPDATED；BACKFILL 单独统计（历史补采不属于"当天发生"）
        in_day, backfill = [], []
        for r in rows:
            st = r[0].time_state
            if st == "BACKFILL":
                backfill.append(r)
            elif st in ("NEW", "UPDATED"):
                in_day.append(r)
            else:
                in_day.append(r)      # UNKNOWN/FUTURE 在时间上仍落在窗口内，保留但会标注

        def sort_key(r):
            a, an = r[0], r[1]
            return (-(a.global_importance if a.global_importance is not None else -1),
                    -((_aware(a.published_at) or now).timestamp()))

        in_day.sort(key=sort_key)

        # ---- 第一层：3 分钟（最多 5 条，S/A 且过门槛）
        quick_pool = [r for r in in_day if (r[0].value_tier in ("S", "A"))
                      and (r[0].global_importance or 0) >= value.HOMEPAGE_MIN_GLOBAL]
        quick = [_card(s, *r) for r in quick_pool[:5]]

        # ---- 第二层：10 分钟（重要变化 + 分领域，每域最多 3 条）
        top10 = [_card(s, *r) for r in quick_pool[:10]]
        by_domain: dict[str, list[dict]] = {}
        for r in in_day:
            a = r[0]
            key = a.primary_domain or "未分类"
            bucket = by_domain.setdefault(key, [])
            if len(bucket) >= 3:
                continue
            if a.value_tier in ("S", "A", "B"):
                bucket.append(_card(s, *r))

        # ---- 值得继续观察：B 级里证据强但影响未明的
        watch = [_card(s, *r) for r in in_day
                 if r[0].value_tier == "B" and (r[0].domain_importance or 0) >= 58][:8]

        # ---- 第三层：专题（关注主题在该窗口内的命中）
        tms = s.execute(select(TopicMatch).where(TopicMatch.matched_at >= start,
                                                TopicMatch.matched_at < end)
                        .limit(80)).scalars().all()
        tnames = {t.id: t.name for t in s.execute(select(Topic)).scalars().all()}
        personal = []
        for tm in tms:
            a = s.get(Article, tm.article_id)
            if a is None or a.duplicate_of is not None:
                continue
            an = s.execute(select(ArticleAnalysis)
                           .where(ArticleAnalysis.article_id == a.article_id)
                           .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
            pub = s.get(Publisher, a.pub_id) if a.pub_id else None
            item = _card(s, a, an, pub)
            item["topic"] = tnames.get(tm.topic_id)
            item["match_reason"] = tm.reason
            personal.append(item)
            if len(personal) >= 10:
                break

        stats = {
            "window_hours": window_hours, "timezone": tz,
            "published_in_window": len([r for r in in_day if r[0].time_state in
                                        ("NEW", "UPDATED")]),
            "backfill_in_window": len(backfill),
            "tier_counts": {t: sum(1 for r in in_day if r[0].value_tier == t)
                            for t in ("S", "A", "B", "C", "D", "U")},
            "domains_with_updates": len(by_domain),
            "analyzed": sum(1 for r in rows if r[1] is not None),
            "rebuild_from_backfill": bool(rebuild),
            "data_gap_note": None,
        }
        if not quick:
            stats["data_gap_note"] = (
                "该时间窗口内没有达到 S/A 级门槛的信息；已采集 %d 条（其中历史补采 %d 条），"
                "未强行填充。" % (len(in_day), len(backfill)))

        # ---- AI 叙事（可选，只在已配置时；只把 quick 条目交给模型）
        ai_status, narrative, model_name = "RULE_ONLY", None, None
        cfg = ai_runtime_config()
        if ai and cfg["configured"] and cfg["enabled"] and quick:
            items_txt = "\n".join(
                "- [%s|%s] %s（%s，全球重要性 %.0f）" % (
                    i["value_tier"], i["content_kind_zh"], i["title_zh"] or i["title"],
                    i["publisher"] or "?", i["global_importance"] or 0) for i in quick)
            try:
                r = chat_json("brief", prompts.SYSTEM_BRIEF, prompts.BRIEF_USER.format(items=items_txt),
                              max_tokens=700)
                narrative = (r["data"] or {}).get("narrative")
                model_name = r["model"]
                ai_status = "AI_ENHANCED" if narrative else "RULE_ONLY"
            except (AiNotConfigured, AiBudgetExceeded):
                ai_status = "RULE_ONLY"
            except (AiCallError, Exception):  # noqa: BLE001
                ai_status = "FAILED"

        old = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day_str)
                        ).scalars().first()
        if old is not None:
            archive_document(s, old)
            s.delete(old)
            s.flush()
        brief = DailyBrief(brief_date=day_str, generated_at=datetime.now(timezone.utc),
                           window_start=start, window_end=end, top_changes=top10,
                           domain_updates=by_domain, watchlist=watch, personal=personal,
                           narrative_zh=narrative, stats=stats, model=model_name,
                           ai_status=ai_status, taxonomy_version="v0.6.4", review_status="AUTO")
        s.add(brief)

        return {
            "brief_date": day_str, "timezone": tz,
            "generated_at": brief.generated_at.isoformat(),
            "window": {"start": start.isoformat(), "end": end.isoformat()},
            "levels": {
                "quick": {"label": LEVELS["quick"], "items": quick},
                "deep": {"label": LEVELS["deep"], "top_changes": top10,
                         "domain_updates": by_domain},
                "topic": {"label": LEVELS["topic"], "items": personal},
            },
            "top_changes": top10, "domain_updates": by_domain, "watchlist": watch,
            "personal": personal, "narrative_zh": narrative, "stats": stats,
            "ai_status": ai_status, "model": model_name,
        }


def get_brief(day: str) -> dict | None:
    with session_scope() as s:
        b = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day)).scalars().first()
        if b is None:
            return None
        stats = b.stats or {}
        return {
            "brief_date": b.brief_date, "generated_at": b.generated_at.isoformat(),
            "window": {"start": _iso(b.window_start), "end": _iso(b.window_end)},
            "timezone": stats.get("timezone"),
            "levels": {
                "quick": {"label": LEVELS["quick"], "items": (b.top_changes or [])[:5]},
                "deep": {"label": LEVELS["deep"], "top_changes": b.top_changes or [],
                         "domain_updates": b.domain_updates or {}},
                "topic": {"label": LEVELS["topic"], "items": b.personal or []},
            },
            "top_changes": b.top_changes or [], "domain_updates": b.domain_updates or {},
            "watchlist": b.watchlist or [], "personal": b.personal or [],
            "narrative_zh": b.narrative_zh, "stats": stats,
            "ai_status": b.ai_status, "model": b.model,
            "taxonomy_version": getattr(b, "taxonomy_version", None),
            "review_status": getattr(b, "review_status", None),
            "review_note": getattr(b, "review_note", None),
        }


def list_briefs(limit: int = 30) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(select(DailyBrief).order_by(DailyBrief.brief_date.desc())
                         .limit(limit)).scalars().all()
        return [{"brief_date": b.brief_date, "generated_at": b.generated_at.isoformat(),
                 "ai_status": b.ai_status, "count": len(b.top_changes or []),
                 "review_status": b.review_status, "taxonomy_version": b.taxonomy_version,
                 "backfill_rebuild": bool((b.stats or {}).get("rebuild_from_backfill"))}
                for b in rows]


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None
