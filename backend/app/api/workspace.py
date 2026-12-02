"""workspace.py —— 主题 / 简报 / 采集管理 / 收藏笔记 / 导出 / AI 触发"""
from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Query
from sqlalchemy import func, select

from ..analysis import brief as brief_mod
from ..analysis import pipeline as ai_pipeline
from ..analysis.client import usage_snapshot
from ..db import session_scope
from ..exports import obsidian
from ..models import (AiUsageLog, Article, ArticleAnalysis, CollectionJob, DailyBrief, Endpoint,
                      Note, Publisher, Subscription, Topic, TopicMatch, UserArticleState)
from ..services import collector_runner, topics_service
from .common import ApiError, Page, article_card, iso

router = APIRouter(tags=["workspace"])


# ---------------------------------------------------------------- 主题
@router.get("/topics")
def list_topics():
    with session_scope() as s:
        rows = s.execute(select(Topic).order_by(Topic.id)).scalars().all()
        counts = dict(s.execute(select(TopicMatch.topic_id, func.count())
                                .group_by(TopicMatch.topic_id)).all())
        return {"items": [{"id": t.id, "name": t.name,
                           "include_keywords": t.include_keywords or [],
                           "exclude_keywords": t.exclude_keywords or [],
                           "domains": t.domains or [], "regions": t.regions or [],
                           "pub_ids": t.pub_ids or [], "enabled": t.enabled,
                           "note": t.note, "matches": counts.get(t.id, 0),
                           "created_at": iso(t.created_at)} for t in rows]}


@router.post("/topics")
def create_topic(payload: dict):
    name = (payload.get("name") or "").strip()
    if not name:
        raise ApiError(400, "MISSING_NAME", "主题名称不能为空")
    with session_scope() as s:
        if s.execute(select(Topic).where(Topic.name == name)).scalars().first():
            raise ApiError(409, "TOPIC_EXISTS", "主题已存在：%s" % name)
        t = Topic(name=name,
                  include_keywords=payload.get("include_keywords") or [],
                  exclude_keywords=payload.get("exclude_keywords") or [],
                  domains=payload.get("domains") or [], regions=payload.get("regions") or [],
                  pub_ids=payload.get("pub_ids") or [], enabled=bool(payload.get("enabled", True)),
                  note=payload.get("note"))
        s.add(t)
        s.flush()
        tid = t.id
    if payload.get("run_now", True):
        topics_service.run_topic_matching(tid, days=int(payload.get("days") or 7))
    return {"id": tid, "name": name}


@router.patch("/topics/{topic_id}")
def update_topic(topic_id: int, payload: dict):
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if t is None:
            raise ApiError(404, "TOPIC_NOT_FOUND", "主题不存在")
        for k in ("name", "include_keywords", "exclude_keywords", "domains", "regions",
                  "pub_ids", "enabled", "note"):
            if k in payload:
                setattr(t, k, payload[k])
    return {"id": topic_id, "updated": True}


@router.delete("/topics/{topic_id}")
def delete_topic(topic_id: int):
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if t is None:
            raise ApiError(404, "TOPIC_NOT_FOUND", "主题不存在")
        s.delete(t)
    return {"deleted": topic_id}


@router.post("/topics/run")
def run_topics(topic_id: int | None = None, days: int = 7):
    return topics_service.run_topic_matching(topic_id, days=days)


@router.get("/topics/{topic_id}/articles")
def topic_articles(topic_id: int, limit: int = Query(30, ge=1, le=100), page: int = 1):
    return topics_service.topic_feed(topic_id, limit=limit, page=page)


# ---------------------------------------------------------------- 简报
@router.get("/briefs")
def list_briefs(limit: int = Query(30, ge=1, le=100)):
    return {"items": brief_mod.list_briefs(limit)}


@router.get("/briefs/{day}")
def get_brief(day: str):
    b = brief_mod.get_brief(day)
    if b is None:
        raise ApiError(404, "BRIEF_NOT_FOUND", "该日期还没有简报：%s" % day)
    return b


@router.post("/briefs/generate")
def generate_brief(day: str | None = None, window_hours: int = 24, ai: bool = True):
    return brief_mod.build_brief(day=day, window_hours=window_hours, ai=ai)


@router.post("/briefs/{day}/export")
def export_brief(day: str, out_dir: str | None = None):
    obsidian.resolve_export_dir(out_dir)
    b = brief_mod.get_brief(day)
    if b is None:
        raise ApiError(404, "BRIEF_NOT_FOUND", "该日期还没有简报：%s" % day)
    return obsidian.export_brief_markdown(b, out_dir=out_dir)


# ---------------------------------------------------------------- 采集管理 / 任务
@router.get("/jobs")
def list_jobs(page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=200),
              status: str | None = None, ep_id: str | None = None):
    with session_scope() as s:
        base = select(CollectionJob)
        if status:
            base = base.where(CollectionJob.status == status)
        if ep_id:
            base = base.where(CollectionJob.ep_id == ep_id)
        total = s.execute(select(func.count()).select_from(base.subquery())).scalar_one()
        rows = s.execute(base.order_by(CollectionJob.started_at.desc())
                         .offset((page - 1) * size).limit(size)).scalars().all()
        items = [{
            "id": j.id, "ep_id": j.ep_id, "collector": j.collector, "trigger": j.trigger,
            "status": j.status, "started_at": iso(j.started_at), "finished_at": iso(j.finished_at),
            "http_status": j.http_status, "fetched": j.fetched, "new_articles": j.new_articles,
            "duplicates": j.duplicates, "extracted": j.extracted,
            "error_type": j.error_type, "error_message": j.error_message,
            "duration_ms": j.duration_ms, "detail": j.detail,
        } for j in rows]
    return Page(items, total, page, size).as_dict()


@router.get("/collections/status")
def collection_status():
    with session_scope() as s:
        states = dict(s.execute(select(Endpoint.collection_state, func.count())
                                .group_by(Endpoint.collection_state)).all())
        subs_total = s.execute(select(func.count()).select_from(Subscription)).scalar_one()
        subs_enabled = s.execute(select(func.count()).select_from(Subscription)
                                 .where(Subscription.enabled.is_(True))).scalar_one()
        job_states = dict(s.execute(select(CollectionJob.status, func.count())
                                    .group_by(CollectionJob.status)).all())
        last_ok = s.execute(select(func.max(Endpoint.last_success_at))).scalar()
        extract_ok = s.execute(select(func.count()).select_from(Article)
                               .where(Article.extraction_status == "ok")).scalar_one()
        extract_partial = s.execute(select(func.count()).select_from(Article)
                                    .where(Article.extraction_status == "partial")).scalar_one()
        extract_failed = s.execute(select(func.count()).select_from(Article)
                                   .where(Article.extraction_status == "failed")).scalar_one()
        articles = s.execute(select(func.count()).select_from(Article)).scalar_one()
        by_domain = s.execute(select(Article.primary_domain, func.count())
                              .group_by(Article.primary_domain)
                              .order_by(func.count().desc())).all()
        failing = s.execute(select(Endpoint).where(Endpoint.consecutive_failures >= 1)
                            .order_by(Endpoint.consecutive_failures.desc()).limit(15)).scalars().all()
        ai = dict(s.execute(select(AiUsageLog.task, func.count())
                            .group_by(AiUsageLog.task)).all())
        ai_fail = s.execute(select(func.count()).select_from(AiUsageLog)
                            .where(AiUsageLog.ok.is_(False))).scalar_one()
        # ---- v0.2.1：AI 流水线状态 / 质量分布 / 最近简报
        pending_ai = s.execute(select(func.count()).select_from(Article)
                               .where(Article.processing_status == "NEW",
                                      Article.duplicate_of.is_(None),
                                      Article.extraction_status != "failed")).scalar_one()
        analyzed_ai = s.execute(select(func.count()).select_from(ArticleAnalysis)).scalar_one()
        tier_counts = dict(s.execute(select(Article.value_tier, func.count())
                                     .group_by(Article.value_tier)).all())
        time_counts = dict(s.execute(select(Article.time_state, func.count())
                                     .group_by(Article.time_state)).all())
        last_brief = s.execute(select(DailyBrief).order_by(DailyBrief.brief_date.desc())
                               .limit(1)).scalars().first()
        total_arts = s.execute(select(func.count()).select_from(Article)).scalar_one()
        high = s.execute(select(func.count()).select_from(Article)
                         .where(Article.value_tier.in_(("S", "A")))).scalar_one()
    return {
        "subscriptions": {"total": subs_total, "enabled": subs_enabled},
        "endpoint_states": states,
        "job_states": job_states,
        "last_success_at": iso(last_ok),
        "extraction": {"ok": extract_ok, "partial": extract_partial,
                       "failed": extract_failed, "total": articles,
                       "success_rate": round((extract_ok / articles) * 100, 1) if articles else 0},
        "articles_by_domain": [{"domain": d or "未分类", "count": c} for d, c in by_domain],
        "failing_endpoints": [{"ep_id": e.ep_id, "publisher": e.pub_name, "url": e.url,
                               "state": e.collection_state,
                               "failures": e.consecutive_failures,
                               "error": (e.last_error or "")[:160]} for e in failing],
        "ai": {"calls_by_task": ai, "failures": ai_fail, "usage": usage_snapshot(),
               "pending": pending_ai, "analyzed": analyzed_ai,
               "analysis_rate": round(100.0 * analyzed_ai / total_arts, 1) if total_arts else 0.0},
        "quality": {"by_tier": tier_counts, "by_time_state": time_counts,
                    "high_value_count": high,
                    "high_value_ratio": round(100.0 * high / total_arts, 1) if total_arts else 0.0},
        "brief": {"review_status": last_brief.review_status if last_brief else None,
                  "last_date": last_brief.brief_date if last_brief else None,
                  "last_generated_at": iso(last_brief.generated_at) if last_brief else None,
                  "ai_status": last_brief.ai_status if last_brief else None},
    }


@router.post("/collections/run")
def run_collection(ep_ids: list[str] | None = None, due_only: bool = True,
                   limit: int = 10, trigger: str = "manual"):
    ids = list(ep_ids or [])
    if not ids and due_only:
        ids = collector_runner.due_subscriptions()[:limit]
    elif not ids:
        with session_scope() as s:
            ids = [sub.ep_id for sub in s.execute(
                select(Subscription).where(Subscription.enabled.is_(True))
                .order_by(Subscription.priority).limit(limit)).scalars()]
    if not ids:
        return {"attempted": 0, "results": [], "note": "没有到期或启用的入口"}
    results = collector_runner.run_many(ids, trigger=trigger)
    return {"attempted": len(results),
            "ok": sum(1 for r in results if r.get("ok")),
            "new_articles": sum(r.get("new", 0) for r in results),
            "results": results}


@router.get("/health/endpoints")
def endpoint_health(limit: int = Query(50, ge=1, le=200)):
    with session_scope() as s:
        rows = s.execute(select(Endpoint).where(Endpoint.collection_state.in_(
            ("NETWORK_ERROR", "PARSE_ERROR", "AUTH_ERROR", "RESTRICTED", "ADAPTER_NEEDED")))
            .order_by(Endpoint.consecutive_failures.desc()).limit(limit)).scalars().all()
        return {"items": [{"ep_id": e.ep_id, "publisher": e.pub_name, "channel": e.channel_name,
                           "url": e.url, "state": e.collection_state, "fails": e.consecutive_failures,
                           "error": (e.last_error or "")[:200],
                           "last_run_at": iso(e.last_run_at)} for e in rows]}


# ---------------------------------------------------------------- 用户状态 / 笔记 / 收藏
@router.patch("/articles/{article_id}/state")
def set_state(article_id: int, payload: dict):
    with session_scope() as s:
        if s.get(Article, article_id) is None:
            raise ApiError(404, "ARTICLE_NOT_FOUND", "信息不存在")
        st = s.get(UserArticleState, article_id)
        if st is None:
            st = UserArticleState(article_id=article_id)
            s.add(st)
            s.flush()
        for k in ("read", "read_later", "starred", "not_interested"):
            if k in payload and payload[k] is not None:
                setattr(st, k, bool(payload[k]))
        if "tags" in payload:
            st.tags = payload["tags"]
        st.updated_at = datetime.now(timezone.utc)
        return {"article_id": article_id, "read": st.read, "starred": st.starred,
                "read_later": st.read_later, "not_interested": st.not_interested,
                "tags": st.tags or []}


@router.get("/collections")
def list_collection(kind: str = Query("starred", pattern="^(starred|read_later|unread|read|not_interested)$"),
                    page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=100)):
    flag = {"starred": UserArticleState.starred, "read_later": UserArticleState.read_later,
            "unread": UserArticleState.read, "read": UserArticleState.read,
            "not_interested": UserArticleState.not_interested}[kind]
    want = (kind == "read") if kind in ("read", "unread") else True
    with session_scope() as s:
        base = (select(Article, ArticleAnalysis, Publisher, UserArticleState)
                .join(UserArticleState, UserArticleState.article_id == Article.article_id)
                .outerjoin(ArticleAnalysis, ArticleAnalysis.article_id == Article.article_id)
                .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                .where(flag.is_(want) if hasattr(flag, "is_") else flag == want))
        total = s.execute(select(func.count()).select_from(base.subquery())).scalar_one()
        rows = s.execute(base.order_by(Article.published_at.desc().nullslast())
                         .offset((page - 1) * size).limit(size)).all()
        items = [article_card(a, an, p, st) for a, an, p, st in rows]
    return Page(items, total, page, size).as_dict()


@router.post("/notes")
def upsert_note(payload: dict):
    article_id = payload.get("article_id")
    with session_scope() as s:
        n = (s.execute(select(Note).where(Note.article_id == article_id)).scalars().first()
             if article_id else None)
        if n is None:
            n = Note(article_id=article_id, title=payload.get("title"))
            s.add(n)
        n.content = payload.get("content") or ""
        n.updated_at = datetime.now(timezone.utc)
        s.flush()
        return {"id": n.id, "article_id": n.article_id, "updated_at": iso(n.updated_at)}


@router.get("/notes")
def list_notes(limit: int = Query(50, ge=1, le=200)):
    with session_scope() as s:
        rows = s.execute(select(Note).order_by(Note.updated_at.desc()).limit(limit)).scalars().all()
        return {"items": [{"id": n.id, "article_id": n.article_id,
                           "title": n.title or (s.get(Article, n.article_id).original_title
                                                if n.article_id and s.get(Article, n.article_id)
                                                else None),
                           "content": n.content, "archived_to": n.archived_to,
                           "updated_at": iso(n.updated_at)} for n in rows]}


@router.get("/notes/{article_id}")
def get_note(article_id: int):
    with session_scope() as s:
        n = s.execute(select(Note).where(Note.article_id == article_id)).scalars().first()
        if n is None:
            return {"article_id": article_id, "content": "", "exists": False}
        return {"id": n.id, "article_id": article_id, "content": n.content,
                "archived_to": n.archived_to, "updated_at": iso(n.updated_at), "exists": True}


# ---------------------------------------------------------------- 导出 / AI
@router.post("/exports/articles")
def export_articles(payload: dict | None = None):
    payload = payload or {}
    obsidian.resolve_export_dir(payload.get("out_dir"))
    ids = payload.get("article_ids") or []
    if payload.get("article_id"):
        ids = [int(payload["article_id"])]
    return obsidian.export_articles(ids, out_dir=payload.get("out_dir"),
                                    include_content=bool(payload.get("include_content")),
                                    overwrite=bool(payload.get("overwrite")),
                                    starred_only=bool(payload.get("starred_only")),
                                    limit=int(payload.get("limit") or 200))


@router.get("/exports/preview/{article_id}")
def export_preview(article_id: int, include_content: bool = False):
    fname, md = obsidian.render_markdown(article_id, include_content=include_content)
    return {"filename": fname, "markdown": md}


@router.post("/analysis/run")
def run_analysis(limit: int = 5, article_id: int | None = None, level: int = 2,
                 force: bool = False):
    """level=2 基础层；level=3 深度层（会先确保 L2）；level=0 自动跑 L2+L3 队列"""
    if article_id:
        return ai_pipeline.analyze_article(article_id, level=level or 2, force=force)
    if level == 0:
        return ai_pipeline.auto_run(limit_l2=limit, limit_l3=max(1, limit // 2))
    return ai_pipeline.analyze_batch(limit=limit, level=level)


@router.get("/analysis/usage")
def analysis_usage():
    return usage_snapshot()


@router.get("/analysis/status")
def analysis_status():
    """AI 运行状态总览：队列/速度/成功率/credits/失败原因（前端状态面板用）"""
    status = ai_pipeline.queue_status()
    usage = usage_snapshot()
    return {"queue": {k: status[k] for k in (
                "l2_queue", "l3_queue", "queue_total", "stale_cache_l2", "stale_cache_l3",
                "stage2", "stage3", "ai_verified", "ai_level2", "ai_level3",
                "articles_total", "coverage_pct", "throughput_per_hour",
                "backfill_days_guard", "prompt_version", "models")},
            "rate_series_10min": status.get("rate_series_10min") or [],
            "history": status.get("history") or {},
            "usage": usage}


@router.get("/analysis/stages")
def analysis_stages(limit: int = Query(30, ge=1, le=200), stage: int | None = None):
    """L2/L3 分阶段状态明细（用于验收与排障）"""
    from ..models import ArticleAnalysisStage
    with session_scope() as s:
        q = select(ArticleAnalysisStage).order_by(ArticleAnalysisStage.updated_at.desc())
        if stage:
            q = q.where(ArticleAnalysisStage.stage == stage)
        rows = s.execute(q.limit(limit)).scalars().all()
        return {"summary": ai_pipeline.queue_status(),
                "items": [{"article_id": r.article_id, "stage": r.stage, "status": r.status,
                           "model": r.model, "prompt_version": r.prompt_version,
                           "content_hash": (r.content_hash or "")[:12],
                           "tokens_in": r.tokens_in, "tokens_out": r.tokens_out,
                           "credits": r.credits, "latency_ms": r.latency_ms,
                           "attempts": r.attempts, "error": r.error,
                           "updated_at": iso(r.updated_at)} for r in rows]}


@router.get("/analysis/queue")
def analysis_queue(limit: int = Query(20, ge=1, le=100)):
    with session_scope() as s:
        new = s.execute(select(func.count()).select_from(Article)
                        .where(Article.processing_status == "NEW",
                               Article.duplicate_of.is_(None))).scalar_one()
        analyzed = s.execute(select(func.count()).select_from(ArticleAnalysis)).scalar_one()
        failed = s.execute(select(func.count()).select_from(Article)
                           .where(Article.processing_status == "FAILED")).scalar_one()
        rows = s.execute(select(Article).where(Article.processing_status == "NEW",
                                               Article.duplicate_of.is_(None))
                         .order_by(Article.global_importance.desc().nullslast(),
                                   Article.collected_at.desc()).limit(limit)).scalars().all()
        stages = ai_pipeline.queue_status()
        return {"pending": new, "analyzed": analyzed, "failed": failed,
                "stages": stages,
                "items": [{"article_id": a.article_id, "title": a.original_title,
                           "tier": a.source_tier, "domain": a.primary_domain,
                           "value_tier": a.value_tier, "ai_level": a.ai_level,
                           "global_importance": a.global_importance,
                           "collected_at": iso(a.collected_at)} for a in rows]}
