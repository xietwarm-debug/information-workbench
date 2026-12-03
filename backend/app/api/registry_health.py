"""
api/registry_health.py —— 契约 §4（探测）与 §5（健康/漂移）的实现

为什么单独成文件：`api/registry.py` 由另一位工程师独占（契约 §1–§3、§6–§9），
本文件只挂 §4/§5 的四个端点，避免与他的改动互相踩：
  POST /registry/sources/{source_id}/probe   §4 同步探测（15 分钟内重复请求返回缓存）
  POST /registry/probe-batch                 §4 批量探测（后台任务）
  GET  /registry/health/overview             §5 健康总览
  GET  /registry/health/drift                §5 漂移事件

`GET /registry/sources/{id}/probes` 已在 `api/registry.py` 实现，这里**不重复**。

与 api/registry.py 完全一致的约定：同步 `def` 端点（FastAPI 丢线程池执行）、
错误信封 `{"error":{"code","message","detail"}}`、`settings.registry.enabled=false` → 503。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select

from ..db import session_scope
from ..models import utcnow
from ..registry import health_service, probe_service, service
from ..registry.models import RegistrySource

router = APIRouter(tags=["registry-health"])

# 后台批量探测的进程内进度（真正的任务台账在 collection_jobs / probe_runs 里）
_BATCH: dict[str, Any] = {"job_id": "v06_probe_batch", "running": False, "queued": 0,
                          "finished": 0, "summary": None, "started_at": None,
                          "finished_at": None}
_BATCH_LOCK = threading.Lock()


def _fail(status: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    return JSONResponse(status_code=status,
                        content={"error": {"code": code, "message": message, "detail": detail}})


def _guard() -> JSONResponse | None:
    if not service.registry_enabled():
        return _fail(503, "REGISTRY_DISABLED",
                     "信源注册中心已关闭（settings.registry.enabled=false）")
    return None


@router.post("/registry/collect-due")
def collect_due_sources():
    """手动执行一轮已准入来源的采集，沿用到期、认领和预算检查。"""
    blocked = _guard()
    if blocked is not None:
        return blocked
    from ..scheduler import registry_runner

    batch = registry_runner.run_due_sources(limit=12)
    results = batch["results"]
    if results:
        with session_scope() as session:
            names = dict(session.execute(select(RegistrySource.source_id, RegistrySource.display_name)
                         .where(RegistrySource.source_id.in_(item["source_id"] for item in results))).all())
        results = [{**item, "name": names.get(item["source_id"], item["source_id"])} for item in results]
    return {"results": results, "budget_limited": batch["budget_limited"]}


# ============================================================ §4 探测
@router.post("/registry/sources/{source_id}/probe")
def probe_source(source_id: str, detail: bool | None = None, force: bool = False,
                 strict: bool = False, run_kind: str = "manual"):
    """
    同步探测一个源。

    - 默认命中 15 分钟去重缓存 → `200 {"cached": true}`（契约 §4 正文语义）
    - `?force=true` 强制真打一次（仍受每源 3 次 / 主机间隔 / 每日预算约束）
    - `?strict=true` 且命中缓存 → `429 PROBE_RATE_LIMITED`（契约 §10 的错误码语义）
    """
    blocked = _guard()
    if blocked is not None:
        return blocked
    try:
        res = probe_service.probe_source(source_id, detail=detail, force=force,
                                         run_kind=run_kind, actor="user")
    except service.RegistryError as exc:
        return _fail(exc.status, exc.code, exc.message, exc.detail)
    except Exception as exc:  # noqa: BLE001 —— 探测异常必须变成结构化错误，而不是 500 空白
        return _fail(500, "PROBE_FAILED", "探测失败：%s" % str(exc)[:300],
                     {"source_id": source_id})
    if res.get("cached") and strict:
        return _fail(429, "PROBE_RATE_LIMITED",
                     "同源 15 分钟内已探测过，请使用缓存结果或加 ?force=true",
                     {"probe_run_id": res.get("probe_run_id")})
    if res.get("error"):
        code = (res["error"] or {}).get("code") or "PROBE_FAILED"
        status = 429 if code in ("PROBE_BUDGET_EXCEEDED", "PROBE_RATE_LIMITED") else 422
        body = {"probe_run_id": res.get("probe_run_id"), "cached": False,
                "result": res.get("result"), "error": res["error"]}
        if status == 200:
            return body
        return JSONResponse(status_code=status, content=body)
    return {"probe_run_id": res.get("probe_run_id"), "cached": bool(res.get("cached")),
            "result": _contract_result(res.get("result") or {})}


def _contract_result(record: dict) -> dict:
    """把内部记录裁剪成契约 §4 的 `result` 形状（新增字段只追加，不改既有语义）。"""
    levels = record.get("levels") or {}
    return {
        "tested_at": record.get("tested_at"),
        "http_status": record.get("http_status"),
        "dns_ok": bool((record.get("dns") or {}).get("ok")),
        "robots_status": record.get("robots_status"),
        "observed_format": record.get("observed_format"),
        "levels": {"official_entry_reachable": bool(levels.get("official_entry_reachable")),
                   "endpoint_reachable": bool(levels.get("endpoint_reachable")),
                   "sample_obtained": bool(levels.get("sample_obtained")),
                   "sample_parsed": bool(levels.get("sample_parsed")),
                   "lts_stable": None},
        "sample_count": record.get("sample_count"),
        "text_chars": record.get("text_chars"),
        "date_available": bool(record.get("date_available")),
        "elapsed_ms": record.get("elapsed_ms"),
        "bytes": record.get("bytes_received"),
        "capability_score": record.get("capability_score"),
        "capability_class": record.get("capability_class"),
        "recommended_strategy": record.get("recommended_strategy"),
        "failure": record.get("failure"),
        "issues": record.get("issues") or [],
        # ---- 追加字段（契约允许追加）
        "probe_id": record.get("probe_id"),
        "adapter": record.get("adapter"),
        "degradation_path": record.get("degradation_path"),
        "requests_used": record.get("requests_used"),
        "status_after": record.get("status_after"),
        "reason_code": record.get("reason_code"),
    }


@router.post("/registry/probe-batch")
def probe_batch(payload: dict, background: BackgroundTasks):
    """
    批量探测（后台执行）。`{"source_ids": [...], "filter": {...}, "limit": 50}`。

    filter 支持的键与 `GET /registry/sources` 的过滤同名（status/domain_category/
    access_mode/endpoint_kind），语义为 OR（逗号分隔多值）。
    """
    blocked = _guard()
    if blocked is not None:
        return blocked
    payload = payload or {}
    ids = [str(s) for s in (payload.get("source_ids") or [])]
    if not ids:
        ids = _select_by_filter(payload.get("filter") or {})
    limit = int(payload.get("limit") or 50)
    ids = list(dict.fromkeys(ids))[: max(1, limit)]
    detail = payload.get("detail")
    run_kind = payload.get("run_kind") or "batch"
    with _BATCH_LOCK:
        _BATCH.update({"running": bool(ids), "queued": len(ids), "finished": 0,
                       "summary": None, "started_at": service.iso_z(utcnow()),
                       "finished_at": None})
    if ids:
        background.add_task(_run_batch, ids, detail, run_kind)
    return {"job_id": _BATCH["job_id"], "queued": len(ids),
            "source_ids": ids[:20], "detail": detail, "run_kind": run_kind}


def _run_batch(ids: list[str], detail: bool | None, run_kind: str) -> None:
    with _BATCH_LOCK:
        _BATCH["running"] = True
    try:
        res = probe_service.probe_many(ids, concurrency=4, detail=bool(detail)
                                       if detail is not None else True,
                                       run_kind=run_kind, actor="batch")
        with _BATCH_LOCK:
            _BATCH.update({"summary": res.get("summary"), "finished": len(ids),
                           "running": False, "finished_at": service.iso_z(utcnow())})
    except Exception as exc:  # noqa: BLE001
        with _BATCH_LOCK:
            _BATCH.update({"running": False, "error": "%s: %s" % (type(exc).__name__,
                                                                 str(exc)[:300]),
                           "finished_at": service.iso_z(utcnow())})


@router.get("/registry/probe-batch")
def probe_batch_status():
    """批量探测进度（便于前端/CLI 轮询；`/api/v1/jobs` 仍由 workspace.py 提供）。"""
    blocked = _guard()
    if blocked is not None:
        return blocked
    with _BATCH_LOCK:
        return dict(_BATCH)


def _select_by_filter(filt: dict) -> list[str]:
    with session_scope() as session:
        q = select(RegistrySource.source_id).where(RegistrySource.soft_deleted.is_(False))
        for col, key in ((RegistrySource.status, "status"),
                         (RegistrySource.domain_category, "domain_category"),
                         (RegistrySource.access_mode, "access_mode"),
                         (RegistrySource.endpoint_kind, "endpoint_kind")):
            vals = service.split_multi(filt.get(key))
            if vals:
                q = q.where(col.in_(vals))
        limit = int(filt.get("limit") or 200)
        return list(session.execute(q.limit(max(1, limit))).scalars().all())


# ============================================================ §5 健康与漂移
@router.get("/registry/health/overview")
def health_overview():
    blocked = _guard()
    if blocked is not None:
        return blocked
    data = health_service.health_overview()
    from ..scheduler import registry_runner
    data["scheduler"] = registry_runner.state()

    # ---- 追加字段：漂移未结数、预算余额（契约允许追加）
    with session_scope() as session:
        unconfirmed = len(health_service.drift_events(limit=500)["items"])
    data["drift_events_recent"] = unconfirmed
    try:
        from ..registry.fetch import daily_budget
        data["request_budget"] = daily_budget().snapshot()
    except Exception:  # noqa: BLE001
        data["request_budget"] = None
    return data


@router.get("/registry/health/drift")
def health_drift(since: str | None = None, limit: int = Query(200, ge=1, le=1000),
                 flag: str | None = None, source_id: str | None = None,
                 confirmed: bool = False):
    """漂移事件（契约 §5）。`since` 接受 ISO8601；`flag` 可传契约 kind 或内部 flag。"""
    blocked = _guard()
    if blocked is not None:
        return blocked
    since_dt: datetime | None = None
    if since:
        since_dt = service.parse_dt(since)
        if since_dt is None:
            return _fail(422, "BAD_QUERY", "since 必须是 ISO8601 时间：%r" % since)
    return health_service.drift_events(since=since_dt, flag=flag, source_id=source_id,
                                       limit=limit, confirmed_only=confirmed)
