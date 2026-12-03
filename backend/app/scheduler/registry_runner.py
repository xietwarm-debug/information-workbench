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

import httpx

from ..config import settings
from ..db import session_scope
from ..models import utcnow
from ..registry import adapters, admission, fetch, health_service, service
from ..registry.adapters.base import AdapterContext
from ..registry.fetch import BudgetExhausted, RequestBudget, daily_budget
from ..registry.models import RegistrySource

log = logging.getLogger("iw.scheduler.registry")

WORKER_ID = "reg-%d-%s" % (os.getpid(), uuid.uuid4().hex[:6])

# v0.6.2（AUD-SCH-02）：取消/暂停的内部原因码
REASON_CANCELLED = "CANCELLED"
REASON_PAUSED = "PAUSED_AFTER_CLAIM"
REASON_BUDGET = "REQUEST_BUDGET"

_STATE: dict = {
    "ticks": 0, "claimed_total": 0, "deadline_hits": 0, "tick_overrun_count": 0,
    "budget_limited": 0, "last_result": None, "last_run_at": None, "per_tick": [],
}
_LOCK = threading.Lock()


# ============================================================ 一次采集（真实执行器）
class _AttemptStop(httpx.HTTPError):
    """内部信号：下**一次**真实请求被预算/暂停拦下。

    为什么继承 `httpx.HTTPError`：`HttpClient.get()` 自己的重试循环会捕获传输层异常并
    收敛成本次取回的 `error_type`，于是"第 N 跳被拦"不会被当成未处理异常抛出。
    本类只用来在 `_AttemptBudgetClient` 内部传递原因，最终都翻译成
    `error_type/reason_code = CANCELLED | REQUEST_BUDGET`。
    """


class _AttemptBudgetClient(fetch.HttpClient):
    """Compatibility name; all accounting now belongs to HttpClient."""
    def __init__(self, *, source_id="", **kw):
        super().__init__(**kw)
        self.source_id = source_id
    def get(self, url, **kw):
        kw.pop("_credited", None)
        return super().get(url, **kw)
    def fetch_robots(self, url, timeout=10.0, **kw):
        return self.get_text_probe(url, timeout=timeout)


def _http_client_params() -> set[str]:
    try:
        import inspect
        return set(inspect.signature(fetch.HttpClient.__init__).parameters)
    except (TypeError, ValueError):  # pragma: no cover
        return set()


# 安全组 fetch 侧能力的自动探测（接口约定：cancel_check / budget / stats["attempts"]）
_NATIVE_CANCEL = "cancel_check" in _http_client_params()
_NATIVE_BUDGET = "budget" in _http_client_params()


def _caller_pre_takes() -> bool:
    """适配器 `fetch_once()` 是否仍自行 `ctx.budget.take(1)`（预扣）。

    安全组此前的约定是"由 fetch 内部按尝试扣减"，`fetch_once` 的预扣可能先移除；
    两种形态都要能对齐 `budget.used == 真实请求数`，因此这里读一次它的源码来判定，
    不做假设（也不改别人的文件）。
    """
    try:
        import inspect
        from ..registry.adapters import base as adapter_base
        return "budget.take" in inspect.getsource(adapter_base.fetch_once)
    except Exception:  # noqa: BLE001 —— 探测失败按"仍预扣"处理（保守，等价于现状）
        return True


_CALLER_PRE_TAKES = _caller_pre_takes()


def _build_client(*, budget: RequestBudget, source_id: str, cancel_check, daily,
                  sleep: bool = True) -> fetch.HttpClient:
    """造采集用客户端：**同一个** budget + **同一个** cancel_check 喂给 fetch（原生或兼容）。"""
    return _AttemptBudgetClient(
        budget=budget, cancel_check=cancel_check, source_id=source_id,
        daily=daily, sleep=sleep, retries=2,
        timeout=(float(getattr(settings, "http_timeout", 25)) * 0.4,
                 float(getattr(settings, "http_timeout", 25))),
        max_bytes=int(getattr(settings, "max_response_bytes", fetch.MAX_BODY_BYTES)))


def default_client(*, budget: RequestBudget | None = None, source_id: str = "",
                   cancel_check=None, daily=None, sleep: bool = True,
                   **legacy_kw) -> fetch.HttpClient:
    """向后兼容入口（v0.6.1 公开契约）：`registry_runner.default_client(...)`。

    为什么保留这个名字：v0.6.1 的 `execute_source` 用模块级 `default_client(...)` 取客户端，
    已有测试与外部调用点通过 `monkeypatch.setattr(registry_runner, "default_client", ...)`
    替换它来隔离网络。v0.6.2 引入预算/取消能力后改名 `_build_client` 会让这些调用点失效
    （实测 2 个 v0.6.1 回归测试因此报 AttributeError）。这里保留**同一语义的薄封装**：
    预算与取消照旧生效，同时不破坏既有替换点——**不允许**把测试改成新名字来"绕过"。
    """
    if budget is None:
        budget = RequestBudget(max_requests=max(1, int(legacy_kw.pop("max_requests", 6))))
    legacy_kw.pop("retries", None)
    legacy_kw.pop("timeout", None)
    legacy_kw.pop("max_bytes", None)
    return _build_client(budget=budget, source_id=source_id or str(legacy_kw.pop("sid", "")),
                         cancel_check=cancel_check, daily=daily, sleep=sleep)


def _client_stats(client) -> dict:
    """安全读取客户端统计。

    为什么容错：v0.6.1 的回归测试用 `monkeypatch.setattr(registry_runner, "default_client",
    lambda **kw: object())` 隔离网络——裸 `object()` 没有 `.stats`。生产路径下客户端一定是
    `_AttemptBudgetClient`（有 stats），所以这里只做"读不到就当空"的降级，**不改变**真实计数语义
    （有 stats 时仍然精确读 attempts/budget_denied）。
    """
    stats = getattr(client, "stats", None)
    return stats if isinstance(stats, dict) else {}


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
            # v0.6.2（AUD-SCH-02）：快照必须带"是否还允许采集"，否则暂停对已认领任务无效
            "enabled": bool(row.enabled), "status": row.status,
            "soft_deleted": bool(row.soft_deleted),
            "adapter_config": dict(row.adapter_config or {}),
            "etag": row.etag, "last_modified": row.last_modified, "cursor": row.cursor,
            "fingerprint": admission.configuration_fingerprint(row),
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


def _detail_fetcher(client, *, budget: RequestBudget | None = None,
                    counter: dict | None = None):
    """
    给 ingest_bridge 用的详情页抓取器：**同一个** `HttpClient` + **同一个** `RequestBudget`。

    v0.6.1 的缺口（AUD-SCH-01）：详情走 `ingest_bridge` 自己的 `max_detail_fetches=6`，
    与每源 `RequestBudget` 完全无关 → 一轮内真实请求可以远超每源预算。
    现在每次详情抓取前都从共享预算里 `take(1)`，预算耗尽直接放弃详情（不失败整条源）。
    """
    stats = counter if counter is not None else {}

    def _fetch(url: str) -> str | None:
        if budget is not None and budget.remaining <= 0:
            # 预算已满：详情直接放弃（不失败整条源），并记一次拒绝
            stats["detail_denied"] = int(stats.get("detail_denied") or 0) + 1
            return None
        stats["detail_tries"] = int(stats.get("detail_tries") or 0) + 1
        try:
            # 本模块调用方**不**预扣：由 fetch 在每次真实请求前扣（不重复计账）
            out = client.get(url, _credited=False)
        except Exception:  # noqa: BLE001
            return None
        if not out.ok or not out.content:
            if getattr(out, "error_type", None) in (REASON_CANCELLED, REASON_BUDGET):
                stats["detail_stopped"] = getattr(out, "error_type", None)
            return None
        try:
            enc = (out.headers or {}).get("content-type", "") or ""
            return out.content.decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            return None
    _fetch.stats = stats  # type: ignore[attr-defined]
    return _fetch


def _ingest(source_id: str, items, run_id: str, client=None,
            *, budget: RequestBudget | None = None) -> dict:
    """把适配器条目落成材料（`articles` + `material_links`）。

    入库异常只记录、不改变采集成功事实：健康/漂移/退避基于"取回是否成功"，
    把入库失败也算成采集失败会让一个坏条目把整条源打进熔断。
    """
    try:
        from ..registry.ingest_bridge import ingest_items
        detail_counter: dict = {}
        max_detail = 6
        if budget is not None:
            # 详情配额必须落在**同一个**每源预算之内（AUD-SCH-01）
            max_detail = max(0, min(6, budget.remaining))
        detail_fetcher = (_detail_fetcher(client, budget=budget, counter=detail_counter)
                          if client is not None else None)
        out = ingest_items(source_id, items, run_id=run_id, detail_fetcher=detail_fetcher,
                           max_detail_fetches=max_detail, defer_details=True)
        if detail_counter:
            out = dict(out or {})
            out["detail"] = detail_counter
        return out
    except Exception as exc:  # noqa: BLE001
        log.exception("registry ingest failed: %s", source_id)
        return {"error": "INGEST_FAILED", "error_message": "%s: %s" % (type(exc).__name__,
                                                                       str(exc)[:200])}


def _paused_outcome(source_id: str, *, phase: str, pause, budget: RequestBudget | None = None,
                    counters: dict | None = None) -> dict:
    """暂停/取消的统一 outcome：`cancelled=True` + `claim_state=released`，且**零**新请求。"""
    used = int(getattr(budget, "used", 0) or 0)
    left = int(getattr(budget, "remaining", 0) or 0) if budget is not None else 0
    return {"ok": False, "items": 0,
            "error_type": REASON_CANCELLED, "reason_code": REASON_PAUSED,
            "note": "来源在执行前/请求前被暂停（%s：%s），已停止且不再发新请求"
                    % (phase, (pause.as_dict().get("reason_code") if pause else "PAUSED")),
            "cancelled": True, "skipped": True, "claim_state": "released",
            "released": True, "pause_phase": phase,
            "pause": (pause.as_dict() if hasattr(pause, "as_dict") else None),
            "http_attempts": int((counters or {}).get("attempts") or 0),
            "budget_used": used, "budget_left": left, "budget_denied": 0, "path": "gate"}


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

    v0.6.2（AUD-SCH-02 / AUD-SCH-01）：
      * 执行前先过 `admission.pause_state()`（轻量查询 + ≤1s 缓存）：暂停/停用/软删/非可调度
        状态 → 直接返回 `cancelled`（零请求），由 `_finish` 释放认领；
      * 每源只有**一个** `RequestBudget`，同时喂给适配器 ctx、详情抓取器、robots 与分页；
      * 每次真实请求前由 `cancel_check` 复查暂停（`_AttemptBudgetClient._client`）。
    """
    budget = None
    counters = {"attempts": 0, "budget_denied": 0, "cancelled": 0}
    # ---- 闸门 1：执行前（快照都还没读）
    gate = admission.execution_check(source_id)
    if not gate.allowed:
        return _paused_outcome(source_id, phase="before_execute", pause=gate)

    snap = _load_snapshot(source_id)
    if snap is None:
        return {"ok": False, "error_type": "INTERNAL", "error_message": "来源不存在"}
    if not snap["enabled"] or snap["soft_deleted"] or \
            snap["status"] not in health_service.SCHEDULABLE_STATUSES:
        # 闸门 1 与快照之间发生的暂停（或缓存命中旧值）：同样零请求退出
        gate2 = admission.execution_check(source_id)
        return _paused_outcome(source_id, phase="before_execute", pause=gate2)

    if snap["legacy_ep_id"] and _has_runtime_subscription(snap["legacy_ep_id"]):
        # 闸门 2：转发给 v0.5 前再确认一次（旧路径同样不能在暂停后发请求）
        gate3 = admission.execution_check(source_id)
        if not gate3.allowed:
            return _paused_outcome(source_id, phase="before_legacy_forward", pause=gate3)
        from ..services import collector_runner
        res = collector_runner.run_one(snap["legacy_ep_id"], trigger="registry", request_context=fetch.RequestContext(source_id=source_id, admission_fingerprint=snap["fingerprint"], budget=RequestBudget(snap["request_budget_per_run"]), daily=daily if daily is not None else daily_budget(), cancel_check=lambda: not admission.execution_check(source_id, expected_fingerprint=snap["fingerprint"]).allowed))
        return {"ok": bool(res.get("ok")), "items": int(res.get("fetched") or 0),
                "error_type": res.get("error_type"), "http_status": res.get("http_status"),
                "skipped": bool(res.get("skipped")), "note": res.get("error"),
                "path": "collector_runner", "new_articles": res.get("new", 0),
                "duplicates": res.get("duplicates", 0)}

    if daily is None:
        daily = daily_budget()
    budget = RequestBudget(max_requests=max(1, snap["request_budget_per_run"]))

    # ---- 每次真实请求前的取消检查（DB 轻量查询，≤1s 缓存）
    def _on_cancel(state) -> None:
        counters["cancelled"] = int(counters.get("cancelled") or 0) + 1
        log.info("registry collect cancelled mid-run: %s (%s)", source_id,
                 state.as_dict().get("reason_code"))
        try:
            with session_scope() as s:
                admission.record_pause_trace(s, source_id, reason_code=REASON_PAUSED,
                                             reason="请求前检查发现来源已暂停（%s）"
                                                    % state.as_dict().get("reason_code"))
        except Exception:  # noqa: BLE001 —— 留痕失败不得影响"立刻停手"
            log.exception("pause trace failed: %s", source_id)

    client = default_client(budget=budget, source_id=source_id,
                           cancel_check=lambda: not admission.execution_check(source_id, expected_fingerprint=snap["fingerprint"]).allowed,
                           daily=daily, sleep=True)

    try:
        adapter = adapters.resolve_adapter(snap["endpoint_kind"],
                                           observed_format=snap["observed_format"])
    except adapters.UnknownAdapterError as exc:
        return {"ok": False, "error_type": "ADAPTER", "error_message": str(exc)[:300],
                "reason_code": exc.code, "path": "adapter"}

    # ---- robots：采集前按策略复查（与 probe 同一套判定），**计同一份预算**
    robots_note = None
    if bool(getattr(settings, "registry_collect_robots_check", False)):
        if budget.remaining <= 0:
            counters["budget_denied"] = int(counters.get("budget_denied") or 0) + 1
        else:
            if isinstance(client, _AttemptBudgetClient):
                verdict = fetch.check_robots(snap["endpoint"], client.ua,
                                             client.fetch_robots)
            else:                                  # pragma: no cover - 原生客户端路径
                verdict = fetch.check_robots(snap["endpoint"], client.ua,
                                             client.get_text_probe)
            robots_note = verdict.as_dict()
            if verdict.status in ("disallowed", "blocked"):
                return {"ok": False, "error_type": "POLICY", "reason_code": "ROBOTS_DISALLOW",
                        "note": "robots.txt 禁止采集：%s" % (verdict.robots_url or ""),
                        "skipped": True, "robots": robots_note, "path": "robots",
                        "budget_used": budget.used, "budget_left": budget.remaining,
                        "http_attempts": int(_client_stats(client).get("attempts", 0)),
                        "budget_denied": int(_client_stats(client).get("budget_denied", 0))}

    ctx = AdapterContext(source_id=source_id, endpoint_url=snap["endpoint"],
                         config=snap["adapter_config"], http=client, budget=budget,
                         etag=snap["etag"], last_modified=snap["last_modified"],
                         cursor=snap["cursor"], max_items=snap["max_items"],
                         now=health_service._naive(now), kind=snap["endpoint_kind"])  # noqa: SLF001
    stats_after_collect = int(_client_stats(client).get("attempts", 0))
    result = adapter.collect(ctx)
    stats_after_collect = int(_client_stats(client).get("attempts", 0)) - stats_after_collect
    # v0.6.1：适配器只"把字节变成条目"，落成材料是这一步的事。
    # 仅走适配器路径才入库 —— 上面的 legacy 转发已经在 collector_runner 里写过库，绝不双写。
    run_id = "regrun-" + uuid.uuid4().hex[:10]
    counts: dict = {}
    if result.ok and result.items:
        counts = _ingest(source_id, result.items, run_id, client, budget=budget)
    ingest_error = counts.get("error") or ("ITEM_INGEST_FAILED" if counts.get("errors") else None)
    # Only advance the feed cursor once its articles have been stored.
    if result.ok and not ingest_error and (result.etag or result.last_modified or result.cursor):
        with session_scope() as session:
            row = session.get(RegistrySource, source_id)
            if row is not None:
                if result.etag:
                    row.etag = result.etag[:300]
                if result.last_modified:
                    row.last_modified = result.last_modified[:120]
                if result.cursor:
                    row.cursor = result.cursor[:300]
    detail_stats = dict((counts or {}).get("detail") or {})
    used = int(budget.used)
    cs = _client_stats(client)
    attempts = int(cs.get("attempts", 0))
    denied = int(cs.get("budget_denied", 0))
    cancelled = bool((result.error_type in (REASON_CANCELLED,)) or (result.reason_code in
                                                                  (REASON_CANCELLED,))
                     or int(cs.get("cancelled", 0)))
    out = {"ok": bool(result.ok), "items": len(result.items),
           "new_articles": int(counts.get("new_articles") or 0),
           "duplicates": int(counts.get("duplicates") or 0),
           "filtered": int(counts.get("filtered") or 0),
           "linked": int(counts.get("linked") or 0),
           "ingest_error": ingest_error,
           "first_new_article_id": counts.get("first_new_article_id"),
           "run_id": run_id if counts else None,
           "error_type": result.error_type, "http_status": result.http_status,
           "reason_code": result.reason_code, "note": result.note,
           "text_chars": result.text_chars, "date_coverage": _date_coverage(result),
           "observed_format": result.observed_format, "elapsed_ms": result.elapsed_ms,
           "bytes_received": result.bytes_received, "path": "adapter",
           "adapter": adapter.adapter_name,
           # ---- 可观测的预算事实（AUD-SCH-01 验收：budget_used == stats["attempts"]）
           # 键名对应关系（台账已写明）：
           #   budget_max     ⇔ RequestBudget.max_requests
           #   budget_used    ⇔ 每源预算已扣次数（= 真实 HTTP 尝试数）
           #   budget_left    ⇔ RequestBudget.remaining
           #   budget_denied  ⇔ HttpClient.stats["budget_denied"]
           #   http_attempts  ⇔ HttpClient.stats["attempts"]（真实发出次数）
           "budget_max": int(budget.max_requests), "budget_used": used,
           "budget_left": int(budget.remaining), "budget_denied": denied,
           "http_attempts": attempts, "adapter_attempts": int(stats_after_collect),
           "detail_attempts": int(detail_stats.get("detail_tries") or 0),
           "detail_denied": int(detail_stats.get("detail_denied") or 0),
           "budget_consistent": bool(used == attempts),
           "http_stats": {"attempts": attempts, "requests": int(cs.get("requests", 0)),
                          "budget_denied": denied,
                          "cancelled": int(cs.get("cancelled", 0)),
                          "errors": int(cs.get("errors", 0)),
                          "retries": int(cs.get("retries", 0))},
           "cancelled": cancelled}
    if robots_note is not None:
        out["robots"] = robots_note
    if cancelled:
        # 中途被暂停：任务按"released"收尾（`_finish` 走 release_claim，不推进到期）
        out["claim_state"] = "released"
        out["skipped"] = True
        out["reason_code"] = REASON_PAUSED
    return out


# ============================================================ tick
def _call_executor(executor, source_id: str, now: datetime, daily=None) -> dict:
    import inspect
    params = inspect.signature(executor).parameters
    kwargs = {}
    if "now" in params: kwargs["now"] = now
    if "daily" in params: kwargs["daily"] = daily
    return executor(source_id, **kwargs)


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


def _release_cancelled(sid: str, gate, *, now: datetime, outcome: dict | None = None) -> None:
    """
    "认领后暂停"的收尾：**释放认领 + 留痕**，但不写健康、不推进 `next_run_at`。

    为什么不记成失败：用户按下"停用"不是对端故障，记失败会污染
    `consecutive_failures` 并触发退避熔断（停用期间源被误判为"坏源"）。
    """
    try:
        health_service.release_claim([sid])
    except Exception:  # noqa: BLE001
        log.exception("release_claim failed: %s", sid)
    phase = (outcome or {}).get("pause_phase") or "before_execute"
    try:
        with session_scope() as s:
            admission.record_pause_trace(
                s, sid, reason_code=REASON_PAUSED,
                reason="认领后暂停：已按 cancelled/released 收尾（%s）" % phase,
                actor="scheduler")
    except Exception:  # noqa: BLE001
        log.exception("pause trace failed: %s", sid)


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
                    "budget_limited": False, "reclaimed_stale": 0,
                    "cancelled": 0, "released": 0,
                    "worker": worker_id or WORKER_ID,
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
        # 认领后、执行前的暂停检查（AUD-SCH-02 的并发栅栏）：已认领但要停就立刻放回队列
        gate = admission.pause_state(sid)
        if not gate.allowed:
            _release_cancelled(sid, gate, now=now)
            return {"source_id": sid, "ok": False, "items": 0, "cancelled": True,
                    "skipped": "CANCELLED", "claim_state": "released",
                    "error_type": REASON_CANCELLED, "reason_code": REASON_PAUSED,
                    "pause": gate.as_dict()}
        try:
            outcome = _call_executor(executor, sid, now, daily=daily)
        except Exception as exc:  # noqa: BLE001 —— 单个源崩溃不能带走整个 tick
            log.exception("registry collect failed: %s", sid)
            outcome = {"ok": False, "error_type": "INTERNAL",
                       "error_message": "%s: %s" % (type(exc).__name__, str(exc)[:200])}
        if outcome.get("cancelled"):
            # 暂停不是失败：不写健康、不推进到期，只释放认领（下一 tick 会重新判定）
            _release_cancelled(sid, None, now=now, outcome=outcome)
            return {"source_id": sid, **outcome}
        try:
            _finish(sid, outcome, now=now)
        except Exception:  # noqa: BLE001
            log.exception("registry record_outcome failed: %s", sid)
            try:
                health_service.release_claim([sid])
            except Exception:      # noqa: BLE001 —— 与其它写者抢锁失败不能掀翻整个 tick
                log.exception("release_claim failed: %s", sid)
        return {"source_id": sid, **outcome}

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        outcomes = list(pool.map(_one, claimed))

    for item in outcomes:
        if item.get("cancelled"):
            result["cancelled"] += 1
            result["released"] += 1
        elif item.get("skipped") == "DEADLINE":
            result["skipped_deadline"] += 1
        else:
            result["ran"] += 1
            if item.get("ok"):
                result["ok"] += 1
            else:
                result["failed"] += 1
        result["results"].append({k: v for k, v in item.items()
                                  if k in ("source_id", "ok", "items", "error_type",
                                           "http_status", "skipped", "reason_code",
                                           "cancelled", "claim_state", "budget_used",
                                           "budget_left", "budget_denied", "http_attempts",
                                           "new_articles", "duplicates", "ingest_error", "first_new_article_id")})

    # 4) 截止后未开始的源：释放认领（不推进 next_run_at，下一 tick 继续）
    skipped_ids = [i["source_id"] for i in outcomes if i.get("skipped") == "DEADLINE"]
    if skipped_ids:
        try:
            health_service.release_claim(skipped_ids)
        except Exception:          # noqa: BLE001 —— 锁冲突下宁可下个 tick 重试
            log.exception("release_claim (deadline) failed")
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
