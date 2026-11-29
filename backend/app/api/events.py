"""
api/events.py —— 事件中心 API（§18–§21）

路由前缀 /api/v1/events。
设计原则：所有写操作都是幂等的；人工操作会锁定事件；返回体与前端类型一一对应。
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..analysis import governor, pipeline
from ..analysis.client import usage_snapshot
from ..config import settings
from ..db import raw_connect
from ..exports import obsidian
from ..events import brief as event_brief
from ..events import cluster as event_cluster
from ..events import dossier as event_dossier
from ..events import export as event_export
from ..events import service as event_service
from ..events.core import EVENT_TYPES, TIME_WINDOW_DAYS

router = APIRouter(prefix="/events", tags=["events"])


# ---------------------------------------------------------------- 基础
@router.get("/meta")
def events_meta():
    """枚举与说明（前端筛选器直接用，避免前后端枚举漂移）"""
    return {
        "event_types": [{"value": k, "label": v} for k, v in EVENT_TYPES.items()],
        "time_windows": TIME_WINDOW_DAYS,
        "statuses": [
            {"value": "EMERGING", "label": "初步出现"},
            {"value": "DEVELOPING", "label": "持续发展"},
            {"value": "MILESTONE_REACHED", "label": "达到重要阶段"},
            {"value": "MONITORING", "label": "观察中"},
            {"value": "DORMANT", "label": "沉寂"},
            {"value": "CLOSED", "label": "已结束"},
            {"value": "ARCHIVED", "label": "已归档"},
        ],
        "claim_statuses": event_dossier.CLAIM_STATUS_LABEL,
        "sorts": list(event_service.EVENT_LIST_SORTS.keys()),
        "notify_levels": [
            {"value": "ALL", "label": "所有实质进展"},
            {"value": "MATERIAL", "label": "仅重大进展"},
            {"value": "OFFICIAL", "label": "仅官方确认"},
            {"value": "NEW_EVIDENCE", "label": "仅新增独立证据"},
            {"value": "DISPUTE", "label": "仅争议与纠正"},
        ],
        "clustering_version": event_cluster.CLUSTER_VERSION,
    }


@router.get("")
def list_events(domain: str | None = None, event_type: str | None = None,
                status: str | None = None, importance_min: float | None = None,
                since_days: int | None = None, following_only: bool = False,
                min_sources: int | None = None, q: str | None = None,
                sort: str = "recent_change", limit: int = 30, offset: int = 0):
    return event_service.list_events(
        domain=domain, event_type=event_type, status=status,
        importance_min=importance_min, since_days=since_days,
        following_only=following_only, min_sources=min_sources, q=q, sort=sort,
        limit=min(200, max(1, limit)), offset=max(0, offset))


@router.get("/stats")
def events_stats():
    return event_service.stats()


@router.get("/dashboard")
def events_dashboard():
    """今日情报：事件优先的首页数据（§18）"""
    today = datetime.now().strftime("%Y-%m-%d")
    sec = event_brief.collect_sections(today, window_hours=24)
    stats = event_service.stats()
    return {"day": today, "stats": stats, "new_events": sec["new_events"],
            "updates": sec["updates"], "domains": sec["domains"],
            "personal": sec["personal"], "unconfirmed": sec["unconfirmed"],
            "watch_next": sec["watch_next"]}


@router.get("/review-queue")
def review_queue(limit: int = 50):
    return event_service.review_queue(limit=limit)


@router.get("/unread")
def unread(hours: int = 168, limit: int = 50):
    return event_service.unread_changes(hours=hours, limit=limit)


@router.get("/{event_id}")
def get_event(event_id: str, mark_read: bool = False):
    d = event_service.get_event(event_id, mark_read=mark_read)
    if d is None:
        raise HTTPException(status_code=404, detail="事件不存在")
    return d


@router.get("/{event_id}/gaps")
def event_gaps(event_id: str):
    """v0.4 交接：证据缺口与主动搜索输入契约"""
    g = event_brief.missing_dossier_gaps(event_id)
    if not g:
        raise HTTPException(status_code=404, detail="事件不存在")
    return g


# ---------------------------------------------------------------- 人工干预
class EventPatch(BaseModel):
    title_zh: str | None = None
    primary_domain: str | None = None
    event_type: str | None = None
    event_status: str | None = None
    summary: str | None = None
    lock: bool | None = None


@router.patch("/{event_id}")
def patch_event(event_id: str, body: EventPatch):
    r = event_service.update_event(event_id, **body.model_dump(exclude_none=True))
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error"))
    return r


class MergeIn(BaseModel):
    source_ids: list[str] = Field(min_length=1)
    reason: str = "用户手动合并"


@router.post("/{event_id}/merge")
def merge_events(event_id: str, body: MergeIn):
    r = event_service.merge_events(body.source_ids, event_id, reason=body.reason)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("error"))
    return r


class SplitIn(BaseModel):
    article_ids: list[int] = Field(min_length=1)
    new_title: str | None = None
    reason: str = "用户手动拆分"


@router.post("/{event_id}/split")
def split_event(event_id: str, body: SplitIn):
    r = event_service.split_event(event_id, body.article_ids,
                                  new_title=body.new_title, reason=body.reason)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("error"))
    return r


class ArticleRef(BaseModel):
    article_id: int
    reason: str = "用户操作"


@router.post("/{event_id}/articles/remove")
def remove_article(event_id: str, body: ArticleRef):
    return event_service.remove_article(event_id, body.article_id, reason=body.reason)


@router.post("/{event_id}/articles/add")
def add_article(event_id: str, body: ArticleRef):
    r = event_service.add_article(event_id, body.article_id, reason=body.reason)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("error"))
    return r


@router.post("/{event_id}/undo")
def undo(event_id: str):
    return event_service.undo_last(event_id)


class WatchIn(BaseModel):
    notify_level: str = "MATERIAL"
    following: bool = True


@router.post("/{event_id}/watch")
def watch(event_id: str, body: WatchIn):
    return event_service.watch(event_id, notify_level=body.notify_level,
                               following=body.following)


class StarIn(BaseModel):
    starred: bool = True


@router.post("/{event_id}/star")
def star(event_id: str, body: StarIn):
    return event_service.star(event_id, starred=body.starred)


class NoteIn(BaseModel):
    note: str | None = None
    tags: list[str] | None = None


@router.post("/{event_id}/note")
def note(event_id: str, body: NoteIn):
    return event_service.set_note(event_id, body.note, body.tags)


# ---------------------------------------------------------------- AI 任务
class ClusterIn(BaseModel):
    limit: int = 30
    days: int = 0
    use_ai: bool = True
    tiers: list[str] = ["S", "A", "B", "C"]


@router.post("/cluster")
def cluster(body: ClusterIn):
    """对可聚类文章跑一批事件识别（增量，不重跑历史）"""
    r = event_cluster.cluster_batch(limit=body.limit, days=body.days,
                                    use_ai=body.use_ai, tiers=tuple(body.tiers))
    return r


@router.post("/{event_id}/claims")
def build_claims(event_id: str):
    return event_dossier.extract_claims_for_event(event_id)


@router.post("/{event_id}/digest")
def build_digest(event_id: str):
    return event_dossier.digest(event_id)


class BriefIn(BaseModel):
    day: str | None = None
    window_hours: int = 24
    ai: bool = True


@router.post("/brief/build")
def build_brief(body: BriefIn):
    day = body.day or datetime.now().strftime("%Y-%m-%d")
    return event_brief.build_event_brief(day, window_hours=body.window_hours, ai=body.ai)


class ExportIn(BaseModel):
    event_ids: list[str] | None = None
    domain: str | None = None
    limit: int = 0
    out_dir: str | None = None


@router.post("/export")
def export(body: ExportIn):
    out = obsidian.resolve_export_dir(body.out_dir)
    return event_export.export_events(body.event_ids, out_dir=out, domain=body.domain,
                                      limit=body.limit)


@router.post("/{event_id}/export")
def export_one(event_id: str, out_dir: str | None = None):
    out = obsidian.resolve_export_dir(out_dir)
    r = event_export.export_event(event_id, out)
    if not r.get("ok"):
        raise HTTPException(status_code=404, detail=r.get("error"))
    return r


@router.post("/{event_id}/import-evidence")
def import_evidence(event_id: str, payload: dict):
    """v0.4 交接：外部新证据导入接口（本轮只建立契约，不主动抓取）"""
    url = (payload or {}).get("url")
    if not url:
        raise HTTPException(status_code=400, detail="缺少 url")
    con = raw_connect()
    try:
        row = con.execute("SELECT event_id FROM events WHERE event_id = ?",
                          (event_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="事件不存在")
    finally:
        con.close()
    # 只记录待入库请求，真正抓取留给 v0.4
    return {"ok": True, "accepted": True, "event_id": event_id, "url": url,
            "note": "v0.3 仅接受契约；抓取与入库在 v0.4 主动搜索阶段实现",
            "payload_keys": sorted((payload or {}).keys())}


# ---------------------------------------------------------------- 治理
@router.get("/system/health")
def system_health():
    snap = usage_snapshot()
    rem_daily = float(snap.get("remaining_credits") or 0.0)
    credits_left = round(max(0.0, rem_daily - governor.reserved_credits()), 4)
    qs = pipeline.queue_status()
    avg_cr = float(snap.get("avg_credits_per_call") or 0.25) or 0.25
    return {
        "governor": governor.state_dict(),
        "plan": governor.adaptive_plan(
            l2_queue=qs["l2_queue"],
            l3_queue=qs["l3_queue"],
            credits_left=credits_left,
            avg_credits=avg_cr,
        ),
        "credits_left": credits_left,
        "usage": snap,
        "queue": {
            k: qs[k]
            for k in (
                "l2_queue",
                "l3_queue",
                "queue_total",
                "throughput_per_hour",
                "backfill_days_guard",
            )
        },
    }


class PauseIn(BaseModel):
    minutes: int = 30
    reason: str = "手动暂停"


@router.post("/system/pause")
def pause(body: PauseIn):
    return governor.pause(body.minutes, body.reason)


@router.post("/system/resume")
def resume():
    return governor.resume()
