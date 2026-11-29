"""
registry_runner.py —— 调度器 v2：per-source `next_run_at` 优先级认领 + 并发上限 + tick 硬截止

为什么替换 v0.5 的选源方式（architecture_v06 §5.1）：
  `collector_runner.due_subscriptions()` 是 `return sorted(ids)` + `due[:12]`，
  **按 ep_id 字典序**取前 12 → 尾部队列永久饥饿（141 源时已实测）。
  本模块改为：`health_service.claim_due()`（`BEGIN IMMEDIATE` 原子认领，
  与 `research/tasks.py:186` 同一协议）+ 三键排序（优先级 → next_run_at → source_id）。

一个 tick 的完整生命周期：
  1. `reclaim_stale()`：回收崩溃遗留认领（崩溃算一次失败尝试，加退避、不写 collection_jobs）
  2. `claim_due(limit)`：预算不足时**先少认领**（不"先认领再发现没预算"）
  3. 线程池跑（并发上限 = settings.registry_concurrency），每个源跑完立即：
     `record_outcome()`（退避/熔断/漂移）→ `advance_next_run()`（推进到期并释放认领）
  4. 硬截止：超过 `deadline_seconds` 后未开始的源**释放认领**、不推进 next_run_at，
     下一 tick 自然继续（tick=60s、截止 50s ⇒ 永不重叠）

对外只有两个入口：APScheduler 的 `job()`，以及测试/CLI 的 `run_due_sources()`。
"""
from __future__ import annotations

import logging
import os
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from ..config import settings
from ..db import session_scope
from ..models import utcnow
from ..registry import adapters, health_service, service
from ..registry.adapters.base import AdapterContext
from ..registry.fetch import (RequestBudget, daily_budget, default_client)
from ..registry.models import RegistrySource

log = logging.getLogger("iw.scheduler.registry")

WORKER_ID = "reg-%d-%s" % (os.getpid(), uuid.uuid4().hex[:6])

_STATE: dict = {
    "ticks": 0, "claimed_total": 0, "deadline_hits": 0, "tick_overrun_count": 0,
    "budget_limited": 0, "last_result": None, "last_run_at": None, "per_tick": [],
}
_LOCK = threading.Lock()


# ============================================================ 一次采集（真实执行器）
def _date_coverage(result) -> float | None:
    """从适配器 raw 里取"日期字段覆盖率"（漂移基线 H7 的输入）。"""
    raw = getattr(result, "raw", None) or {}
    feed = raw.get("feed") or {}
    cov = feed.get("date_field_coverage") or {}
    if "with_any_date" in cov:
        return float(cov["with_any_date"])
    jcov = raw.get("field_coverage") or {}
    if "date" in jcov:
        return float(jcov["date"])
    if getattr(result, "date_available", False):
        return 1.0
    return 0.0 if getattr(result, "sample_count", 0) else None


def _load_snapshot(source_id: str) -> dict | None:
    with session_scope() as session:
        row = session.get(RegistrySource, source_id)
        if row is None:
            return None
        return {
            "source_id": row.source_id, "display_name": row.display_name,
            "endpoint": row.endpoint, "endpoint_kind": row.endpoint_kind,
            "adapter_config": dict(row.adapter_config or {}),
            "etag": row.etag, "last_modified": row.last_modified, "cursor": row.cursor,
            "max_items": int(row.max_items or 60),
            "request_budget_per_run": int(row.request_budget_per_run or 6),
            "legacy_ep_id": row.legacy_ep_id, "observed_format": row.observed_format,
            "breaker_state": None,
        }


def _has_runtime_subscription(ep_id: str) -> bool:
    """该 endpoint 是否带有 v0.5 运行时订阅（= 它真的是一个"老采集源"）。

    为什么必须判这一条：`registry/ingest_bridge.ensure_legacy_triple()` 会给纯 v0.6 源补一根
    骨架 `endpoint`（只为满足 `articles.ep_id` 外键）并把它写进 `registry_sources.legacy_ep_id`，
    但**不会**建 `Subscription`。若只看 `legacy_ep_id` 就转发给 `collector_runner.run_one()`，
    结果是"首采成功、次采全部以『端点或订阅不存在』失败"——比缺口本身更糟。
    因此转发条件收紧为"有 legacy_ep_id **且** 有运行时订阅"，老源的行为完全不变。
    """
    from sqlalchemy import select

    from ..models import Subscription
    with session_scope() as session:
        row = session.execute(select(Subscription)
                              .where(Subscription.ep_id == ep_id)).scalars().first()
        return row is not None


def _detail_fetcher(client):
    """给 ingest_bridge 用的详情页抓取器：走同一个 HttpClient（SSRF 守卫 + 主机限速 + 预算）。"""
    def _fetch(url: str) -> str | None:
        try:
            out = client.get(url)
        except Exception:  # noqa: BLE001
            return None
        if not out.ok or not out.content:
            return None
        try:
            enc = (out.headers or {}).get("content-type", "") or ""
            return out.content.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return None
    return _fetch


def _ingest(source_id: str, items, run_id: str, client=None) -> dict:
    """把适配器条目落成材料（`articles` + `material_links`）。

    入库异常只记录、不改变采集成功事实：健康/漂移/退避基于"取回是否成功"，
    把入库失败也算成采集失败会让一个坏条目把整条源打进熔断。
    """
    try:
        from ..registry.ingest_bridge import ingest_items
        return ingest_items(source_id, items, run_id=run_id,
                            detail_fetcher=_detail_fetcher(client)
                            if client is not None else None)
    except Exception as exc:  # noqa: BLE001
        log.exception("registry ingest failed: %s", source_id)
        return {"error": "INGEST_FAILED", "error_message": "%s: %s" % (type(exc).__name__,
                                                                       str(exc)[:200])}


def execute_source(source_id: str, *, now: datetime | None = None,
                   daily=None) -> dict:
    """
    真实执行器：按源类型选路（有 legacy_ep_id 且确有运行时订阅 → 走 v0.5
    `collector_runner.run_one`，纯 v0.6 源 → 走本层适配器 + `ingest_bridge` 落库）。
    返回统一的 outcome 字典。

    为什么不自己重新实现入库：`collection_jobs` / `articles` 的写入契约（C12/C6）由
    `collector_runner` 负责，v0.6 只替换"选谁、什么时候采"，不替换"怎么入库"。
    纯 v0.6 源没有 endpoint/订阅可转发，因此由 `ingest_bridge` **复用同一套去重与入库语义**，
    只把结果写进 `articles`（v0.6.1 之前这里只数数、什么都不落库）。
    """
    snap = _load_snapshot(source_id)
    if snap is None:
        return {"ok": False, "error_type": "INTERNAL", "error_message": "来源不存在"}
    if snap["legacy_ep_id"] and _has_runtime_subscription(snap["legacy_ep_id"]):
        from ..services import collector_runner
        res = collector_runner.run_one(snap["legacy_ep_id"], trigger="registry")
        return {"ok": bool(res.get("ok")), "items": int(res.get("fetched") or 0),
                "error_type": res.get("error_type"), "http_status": res.get("http_status"),
                "skipped": bool(res.get("skipped")), "note": res.get("error"),
                "path": "collector_runner"}
    if daily is None:
        daily = daily_budget()
    client = default_client(daily=daily, sleep=True)
    budget = RequestBudget(max_requests=max(1, snap["request_budget_per_run"]))
    try:
        adapter = adapters.resolve_adapter(snap["endpoint_kind"],
                                           observed_format=snap["observed_format"])
    except adapters.UnknownAdapterError as exc:
        return {"ok": False, "error_type": "ADAPTER", "error_message": str(exc)[:300],
                "reason_code": exc.code, "path": "adapter"}
    ctx = AdapterContext(source_id=source_id, endpoint_url=snap["endpoint"],
                         config=snap["adapter_config"], http=client, budget=budget,
                         etag=snap["etag"], last_modified=snap["last_modified"],
                         cursor=snap["cursor"], max_items=snap["max_items"],
                         now=health_service._naive(now), kind=snap["endpoint_kind"])  # noqa: SLF001
    result = adapter.collect(ctx)
    # 增量头双写（不变量 C10：registry_sources 与 endpoint 同名列都要写）
    if result.etag or result.last_modified or result.cursor:
        with session_scope() as session:
            row = session.get(RegistrySource, source_id)
            if row is not None:
                if result.etag:
                    row.etag = result.etag[:300]
                if result.last_modified:
                    row.last_modified = result.last_modified[:120]
                if result.cursor:
                    row.cursor = result.cursor[:300]
    # v0.6.1：适配器只"把字节变成条目"，落成材料是这一步的事。
    # 仅走适配器路径才入库 —— 上面的 legacy 转发已经在 collector_runner 里写过库，绝不双写。
    run_id = "regrun-" + uuid.uuid4().hex[:10]
    counts: dict = {}
    if result.ok and result.items:
        counts = _ingest(source_id, result.items, run_id, client)
    return {"ok": bool(result.ok), "items": len(result.items),
            "new_articles": int(counts.get("new_articles") or 0),
            "duplicates": int(counts.get("duplicates") or 0),
            "filtered": int(counts.get("filtered") or 0),
            "linked": int(counts.get("linked") or 0),
            "ingest_error": counts.get("error"),
            "run_id": run_id if counts else None,
            "error_type": result.error_type, "http_status": result.http_status,
            "reason_code": result.reason_code, "note": result.note,
            "text_chars": result.text_chars, "date_coverage": _date_coverage(result),
            "observed_format": result.observed_format, "elapsed_ms": result.elapsed_ms,
            "bytes_received": result.bytes_received, "path": "adapter",
            "adapter": adapter.adapter_name}


# ============================================================ tick
def _call_executor(executor, source_id: str, now: datetime) -> dict:
    """执行器允许两种签名：f(source_id) 或 f(source_id, now=...)。"""
    try:
        return executor(source_id, now=now)
    except TypeError:
        return executor(source_id)


def _finish(sid: str, outcome: dict, *, now: datetime, advance: bool = True) -> dict:
    """跑完一个源：先记健康，再推进到期/释放认领（顺序不能反，否则崩溃会丢"已跑过"的事实）。"""
    health_service.record_outcome(
        sid, ok=bool(outcome.get("ok")),
        error_type=outcome.get("error_type"), http_status=outcome.get("http_status"),
        items=int(outcome.get("items") or 0),
        text_chars=float(outcome.get("text_chars") or 0),
        date_coverage=outcome.get("date_coverage"),
        observed_format=outcome.get("observed_format"),
        elapsed_ms=int(outcome.get("elapsed_ms") or 0),
        bytes_received=int(outcome.get("bytes_received") or 0),
        now=now, advance_next_run=False)
    if advance:
        health_service.advance_next_run(sid, now=now)
    else:
        health_service.release_claim([sid])
    return outcome


def run_due_sources(limit: int | None = None, *, now: datetime | None = None,
                    deadline_seconds: float | None = None,
                    concurrency: int | None = None, executor=None,
                    worker_id: str | None = None, daily=None,
                    tick_budget: dict | None = None) -> dict:
    """
    跑一个调度 tick（APScheduler、CLI、测试共用同一个入口）。

    返回 tick 统计（也是 `/registry/health/overview` 里 `scheduler` 块的来源）：
      claimed / ran / ok / failed / skipped_deadline / deadline_hit / budget_limited
    """
    now = health_service._naive(now) or datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: SLF001
    limit = int(limit if limit is not None
                else getattr(settings, "registry_max_sources_per_tick", 40))
    concurrency = max(1, int(concurrency if concurrency is not None
                            else getattr(settings, "registry_concurrency", 4)))
    deadline_seconds = float(deadline_seconds if deadline_seconds is not None
                             else getattr(settings, "registry_tick_deadline_sec", 50))
    executor = executor or execute_source
    if daily is None:
        daily = daily_budget()

    t0 = time.monotonic()
    deadline = t0 + max(1.0, deadline_seconds)
    result: dict = {"tick_at": service.iso_z(now), "claimed": 0, "ran": 0, "ok": 0,
                    "failed": 0, "skipped_deadline": 0, "deadline_hit": False,
                    "budget_limited": False, "reclaimed_stale": 0, "worker": worker_id or WORKER_ID,
                    "results": []}

    # 1) 崩溃恢复（陈旧认领）
    result["reclaimed_stale"] = health_service.reclaim_stale(now=now)

    # 2) 认领（预算不足则少认领；绝不"先认领再发现没预算"）
    tick_budget = dict(tick_budget or {})
    per_source = int(tick_budget.get("requests_per_source")
                     or getattr(settings, "registry_probe_max_requests", 3))
    budget_dict = {"max_sources_per_tick": limit,
                   "requests_remaining": tick_budget.get("requests_remaining"),
                   "requests_per_source": per_source, "daily": daily}
    claimed = health_service.claim_due(limit, now=now, global_budget=budget_dict,
                                       worker_id=worker_id or WORKER_ID)
    result["claimed"] = len(claimed)
    result["claimed_ids"] = list(claimed)
    claim_state = getattr(health_service.claim_due, "last_result", {}) or {}
    if claim_state.get("budget_limited"):
        result["budget_limited"] = True
        result["budget_reason"] = "PROBE_BUDGET_EXCEEDED"
    if not claimed:
        result["reason"] = "no_due"
        _remember(result)
        return result

    # 3) 执行（并发上限 + 硬截止）
    def _one(sid: str) -> dict:
        if time.monotonic() >= deadline:
            return {"source_id": sid, "skipped": "DEADLINE"}
        try:
            outcome = _call_executor(executor, sid, now)
        except Exception as exc:  # noqa: BLE001 —— 单个源崩溃不能带走整个 tick
            log.exception("registry collect failed: %s", sid)
            outcome = {"ok": False, "error_type": "INTERNAL",
                       "error_message": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        try:
            _finish(sid, outcome, now=now)
        except Exception:  # noqa: BLE001
            log.exception("registry record_outcome failed: %s", sid)
            health_service.release_claim([sid])
        return {"source_id": sid, **outcome}

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(_one, claimed))

    for item in outcomes:
        if item.get("skipped") == "DEADLINE":
            result["skipped_deadline"] += 1
        else:
            result["ran"] += 1
            if item.get("ok"):
                result["ok"] += 1
            else:
                result["failed"] += 1
        result["results"].append({k: v for k, v in item.items()
                                  if k in ("source_id", "ok", "items", "error_type",
                                           "http_status", "skipped", "reason_code")})

    # 4) 截止后未开始的源：释放认领（不推进 next_run_at，下一 tick 继续）
    skipped_ids = [i["source_id"] for i in outcomes if i.get("skipped") == "DEADLINE"]
    if skipped_ids:
        health_service.release_claim(skipped_ids)
        result["deadline_hit"] = True
        result["skipped_ids"] = skipped_ids
    result["elapsed_ms"] = int((time.monotonic() - t0) * 1000)
    _remember(result)
    return result


def _remember(result: dict) -> None:
    with _LOCK:
        _STATE["ticks"] += 1
        _STATE["claimed_total"] += int(result.get("claimed") or 0)
        _STATE["last_result"] = result
        _STATE["last_run_at"] = result.get("tick_at")
        if result.get("deadline_hit"):
            _STATE["deadline_hits"] += 1
            _STATE["tick_overrun_count"] += 1
        if result.get("budget_limited"):
            _STATE["budget_limited"] += 1
        _STATE["per_tick"].append({"at": result.get("tick_at"),
                                   "claimed": result.get("claimed"),
                                   "ran": result.get("ran")})
        _STATE["per_tick"] = _STATE["per_tick"][-50:]


def recover_after_restart(*, stale_minutes: int | None = None,
                          now: datetime | None = None) -> dict:
    """进程重启恢复：释放陈旧认领 + （可选）回收研究任务残留 RUNNING。"""
    now = health_service._naive(now) or datetime.now(timezone.utc).replace(tzinfo=None)  # noqa: SLF001
    out: dict = {"stale_claims_reclaimed": health_service.reclaim_stale(
        older_than_minutes=stale_minutes, now=now)}
    try:
        from ..research import tasks as research_tasks
        if hasattr(research_tasks, "recover_after_restart"):
            out["research_tasks"] = research_tasks.recover_after_restart()
    except Exception as exc:  # noqa: BLE001 —— 恢复失败不能让调度器起不来
        out["research_tasks_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:200])
    return out


# ============================================================ APScheduler 入口
def job(*, executor=None) -> dict:
    """
    APScheduler job 体：与 v0.5 的 `_job_collect` 同契约（返回结果供 /health 展示）。

    `executor` 可以注入（测试/CLI 用），默认就是真实执行器 `execute_source()`。
    """
    try:
        if not bool(getattr(settings, "registry_scheduler_enabled", True)):
            return {"skipped": "REGISTRY_SCHEDULER_DISABLED"}
        result = run_due_sources(executor=executor)
        log.info("registry tick: claimed=%s ran=%s ok=%s failed=%s deadline=%s",
                 result.get("claimed"), result.get("ran"), result.get("ok"),
                 result.get("failed"), result.get("deadline_hit"))
        return result
    except Exception as exc:  # noqa: BLE001
        log.exception("registry tick failed")
        _STATE["last_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:300])
        return {"error": _STATE["last_error"]}


def state() -> dict:
    """只读状态快照（不触发任何调度动作）。"""
    with _LOCK:
        return {k: (v if k != "per_tick" else list(v)) for k, v in _STATE.items()}


def reset_state() -> None:
    """测试/运维用：清空进程内统计（不影响数据库事实）。"""
    with _LOCK:
        _STATE.update({"ticks": 0, "claimed_total": 0, "deadline_hits": 0,
                       "tick_overrun_count": 0, "budget_limited": 0, "last_result": None,
                       "last_run_at": None, "per_tick": []})
        _STATE.pop("last_error", None)
