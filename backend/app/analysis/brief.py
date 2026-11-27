"""
brief.py —— 每日情报简报

原则（任务书 §17）：
- 只用数据库里真实存在的条目，每条都带 article_id 与原文链接；
- 分四块：今日最重要变化（≤10）、分领域动态、值得继续观察、个人关注动态；
- 没有重要内容就留空，不强行填充；
- 区分"过去 24h 真实发布"与"历史补采"（用 published_at 与 collected_at 判断）；
- AI 只在已配置时生成叙事段落；未配置时输出规则版简报（ai_status=RULE_ONLY）。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import or_, select

from ..db import session_scope
from ..models import (Article, ArticleAnalysis, DailyBrief, Publisher, Topic, TopicMatch)
from ..services.settings_service import ai_runtime_config
from . import prompts
from .client import AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json


def _aware(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _row_brief(s, a: Article, an: ArticleAnalysis | None, pub: Publisher | None) -> dict:
    pub_at = _aware(a.published_at)
    col_at = _aware(a.collected_at)
    return {
        "article_id": a.article_id,
        "title": a.original_title,
        "title_zh": a.title_zh,
        "summary": (an.summary_one_line if an else None) or a.summary_zh or "",
        "publisher": (pub.name if pub else None),
        "pub_id": a.pub_id,
        "domain": a.primary_domain,
        "tier": a.source_tier,
        "score": (an.importance_score if an else None),
        "score_reason": (an.score_reason if an else None),
        "confidence": (an.confidence if an else None),
        "needs_verification": bool(an.needs_verification) if an else False,
        "published_at": (pub_at.isoformat() if pub_at else None),
        "collected_at": col_at.isoformat() if col_at else None,
        "url": a.original_url,
        "is_backfill": bool(pub_at and pub_at <
                            datetime.now(timezone.utc) - timedelta(days=2)),
        "analyzed": an is not None,
    }


def build_brief(day: str | None = None, window_hours: int = 24, ai: bool = True) -> dict:
    """生成（或重建）某天的简报"""
    day = day or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    end = datetime.now(timezone.utc)
    start = end - timedelta(hours=window_hours)
    naive_start = start.replace(tzinfo=None)
    with session_scope() as s:
        base = (select(Article, ArticleAnalysis, Publisher)
                .outerjoin(ArticleAnalysis, ArticleAnalysis.article_id == Article.article_id)
                .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                .where(Article.duplicate_of.is_(None))
                .where(Article.processing_status != "FILTERED")
                .where(or_(Article.published_at >= naive_start,
                           Article.collected_at >= naive_start)))
        raw_rows = list(s.execute(base).all())
        # 真实时间窗在 Python 侧判定（SQLite 存的是 naive datetime，避免时区误判）
        rows = []
        for r in raw_rows:
            a = r[0]
            pub_at = _aware(a.published_at)
            col_at = _aware(a.collected_at)
            if (pub_at is not None and start <= pub_at <= end) or \
                    (pub_at is None and col_at is not None and col_at >= start):
                rows.append(r)

        def sort_key(r):
            an = r[1]
            a = r[0]
            ts = _aware(a.published_at) or _aware(a.collected_at)
            return (-(an.importance_score if an and an.importance_score is not None else -1),
                    -(ts.timestamp() if ts else 0))

        rows.sort(key=sort_key)
        top = [_row_brief(s, r[0], r[1], r[2]) for r in rows[:10]]

        by_domain: dict[str, list[dict]] = {}
        for r in rows:
            a = r[0]
            an = r[1]
            key = a.primary_domain or "未分类"
            if len(by_domain.setdefault(key, [])) < 5:
                if an is None or (an.importance_score or 0) >= 30:
                    by_domain[key].append(_row_brief(s, a, an, r[2]))

        watch = [_row_brief(s, r[0], r[1], r[2]) for r in rows
                 if r[1] is not None and (r[1].importance_score or 0) >= 45
                 and (r[1].confidence is not None and r[1].confidence < 0.6
                      or r[1].needs_verification or r[1].uncertainties)][:8]

        # 个人关注（主题命中）
        personal = []
        tms = s.execute(select(TopicMatch).where(TopicMatch.matched_at >= start)
                        .limit(50)).scalars().all()
        tnames = {t.id: t.name for t in s.execute(select(Topic)).scalars().all()}
        for tm in tms:
            a = s.get(Article, tm.article_id)
            if a is None or a.duplicate_of is not None:
                continue
            an = s.execute(select(ArticleAnalysis)
                           .where(ArticleAnalysis.article_id == a.article_id)
                           .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
            pub = s.get(Publisher, a.pub_id) if a.pub_id else None
            item = _row_brief(s, a, an, pub)
            item["topic"] = tnames.get(tm.topic_id)
            personal.append(item)
            if len(personal) >= 8:
                break

        stats = {
            "window_hours": window_hours,
            "total_in_window": len(rows),
            "analyzed": sum(1 for r in rows if r[1] is not None),
            "with_score": sum(1 for r in rows if r[1] is not None
                              and r[1].importance_score is not None),
            "backfill": sum(1 for r in rows
                            if _aware(r[0].published_at) is not None
                            and _aware(r[0].published_at) <
                            datetime.now(timezone.utc) - timedelta(days=2)),
            "domains": len(by_domain),
        }

        # AI 叙事（可选）
        ai_status = "RULE_ONLY"
        narrative = None
        model = None
        cfg = ai_runtime_config()
        if ai and cfg["configured"] and cfg["enabled"] and top:
            items_txt = "\n".join(
                "- [%s] %s（%s，重要度 %s）" % (i["domain"] or "?", i["title_zh"] or i["title"],
                                              i["publisher"] or "?", i["score"]) for i in top[:10])
            try:
                r = chat_json("brief", prompts.SYSTEM_BRIEF,
                              prompts.BRIEF_USER.format(items=items_txt), max_tokens=600)
                narrative = (r["data"] or {}).get("narrative")
                model = r["model"]
                ai_status = "AI_ENHANCED" if narrative else "RULE_ONLY"
            except (AiNotConfigured, AiBudgetExceeded):
                ai_status = "RULE_ONLY"
            except (AiCallError, Exception):  # noqa: BLE001
                ai_status = "FAILED"

        old = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day)).scalars().first()
        if old is not None:
            s.delete(old)
            s.flush()
        brief = DailyBrief(brief_date=day, generated_at=datetime.now(timezone.utc),
                           window_start=start, window_end=end, top_changes=top,
                           domain_updates=by_domain, watchlist=watch, personal=personal,
                           narrative_zh=narrative, stats=stats, model=model, ai_status=ai_status)
        s.add(brief)
        s.flush()
        out = {
            "brief_date": day, "generated_at": brief.generated_at.isoformat(),
            "window": {"start": start.isoformat(), "end": end.isoformat()},
            "top_changes": top, "domain_updates": by_domain, "watchlist": watch,
            "personal": personal, "narrative_zh": narrative, "stats": stats,
            "ai_status": ai_status, "model": model,
        }
    return out


def get_brief(day: str) -> dict | None:
    with session_scope() as s:
        b = s.execute(select(DailyBrief).where(DailyBrief.brief_date == day)).scalars().first()
        if b is None:
            return None
        return {"brief_date": b.brief_date, "generated_at": b.generated_at.isoformat(),
                "window": {"start": _iso(b.window_start), "end": _iso(b.window_end)},
                "top_changes": b.top_changes or [], "domain_updates": b.domain_updates or {},
                "watchlist": b.watchlist or [], "personal": b.personal or [],
                "narrative_zh": b.narrative_zh, "stats": b.stats or {},
                "ai_status": b.ai_status, "model": b.model}


def list_briefs(limit: int = 30) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(select(DailyBrief).order_by(DailyBrief.brief_date.desc())
                         .limit(limit)).scalars().all()
        return [{"brief_date": b.brief_date, "generated_at": b.generated_at.isoformat(),
                 "ai_status": b.ai_status,
                 "count": len(b.top_changes or [])} for b in rows]


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None
