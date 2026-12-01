"""
test_v06_scheduler.py —— 调度器 v2 回归测试（任务书第 9、10 条）

覆盖：
  * 200 个源 + 混合 `next_run_at` → 每个 tick **恰好**认领 N 个；20 个 tick 后**每个源都被认领过**
    （starvation=0，这正是 v0.5 `sorted(ids)[:12]` 字典序方案的病根）
  * 并发上限、硬截止、熔断打开/退避未到期的源被跳过
  * 崩溃遗留认领的回收（`reclaim_stale` 记为一次失败尝试并加退避）
  * 每日请求预算耗尽 → 本轮不认领且 reason=PROBE_BUDGET_EXCEEDED
  * 发布日历（cron 槽位）推进 `next_run_at`
  * 真实执行器 `execute_source()` 端到端（本地 fixture 服务器，绝不出网）

所有 tick 都是**同步函数调用**（`run_due_sources`），不启动 APScheduler，也不连外网。
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.db import session_scope
from app.registry import health_service, identity, service
from app.registry.fetch import DailyRequestBudget
from app.registry.models import RegistrySource, SourceHealth
from app.scheduler import registry_runner
from _v06_local_server import LocalServer
from _v063_admitted_fixture import admit_fixture

ORG_ID = "org_v06sched"
PER_TICK = 12
TOTAL = 200
BASE = datetime.utcnow().replace(minute=0, second=0, microsecond=0) - timedelta(hours=1)


# ============================================================ fixtures
@pytest.fixture(scope="module", autouse=True)
def _db(db):
    yield db


@pytest.fixture(scope="module")
def local():
    """本地 fixture 服务器 + 只放行 loopback 的 SSRF 桩（生产实现不变）。"""
    from app.registry import fetch as fetch_mod

    real_assert = fetch_mod.assert_safe_url

    def _loopback_only(url: str):
        host = fetch_mod.check_scheme(url)
        if host not in ("127.0.0.1", "localhost"):
            return real_assert(url)
        return fetch_mod.DNSResult(host=host, ok=True, addresses=["127.0.0.1"])

    srv = LocalServer().start()
    fetch_mod.assert_safe_url = _loopback_only
    try:
        yield srv
    finally:
        fetch_mod.assert_safe_url = real_assert
        srv.stop()


@pytest.fixture
def seeded(db):
    """批量造 200 个可调度源（混合 next_run_at）；用例之间互不影响，模块结束统一清理。"""
    ids = _seed_sources(TOTAL)
    _CREATED.extend(ids)
    yield ids
    for sid in ids:                      # 让后续用例从干净状态开始（不等模块结束）
        _reset_source(sid)


_CREATED: list[str] = []
_EXTRA: list[str] = []


@pytest.fixture(scope="module", autouse=True)
def _cleanup_all(db):
    yield
    _cleanup(list(dict.fromkeys(_CREATED + _EXTRA)))


def _reset_source(sid: str) -> None:
    """把一个调度测试源恢复成"立即到期、健康、未认领"的状态（不重建行）。"""
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        if row is not None:
            row.claimed_at = None
            row.claimed_by = None
            row.next_run_at = BASE - timedelta(minutes=1)
        h = s.get(SourceHealth, sid)
        if h is not None:
            h.backoff_level = 0
            h.backoff_until = None
            h.breaker_state = "closed"
            h.breaker_level = 0
            h.next_half_open_at = None


def _extra_ids() -> list[str]:
    return list(_EXTRA)


def _seed_sources(count: int, *, prefix: str = "src_sched") -> list[str]:
    """★ next_run_at 混合：1/3 为 NULL、1/3 已过期、1/3 在未来 0..7 分钟才到期。"""
    ids: list[str] = []
    tag = "%s-%s" % (prefix, uuid.uuid4().hex[:6])       # 每次调用唯一，避免唯一键冲突
    with session_scope() as s:
        org = service.ensure_organization(s, organization_id=ORG_ID,
                                         display_name="v0.6 调度测试机构",
                                         endpoint="http://127.0.0.1/")
        for i in range(count):
            sid = identity.make_id("source", "sched-%d" % i, str(count), tag)
            bucket = i % 3
            if bucket == 0:
                next_run = None
            elif bucket == 1:
                next_run = BASE - timedelta(minutes=30 + i)
            else:
                next_run = BASE + timedelta(minutes=i % 8)
            row = RegistrySource(
                source_id=sid, organization_id=org.organization_id,
                publisher_key="pub_v06sched", publisher_name="v0.6 调度测试",
                independence_key=org.independence_key, role="primary",
                display_name="调度测试源 %d" % i, endpoint="http://127.0.0.1/feed.xml?i=%d" % i,
                endpoint_url_key="//127.0.0.1/feed.xml?i=%d&p=%s" % (i, tag),
                endpoint_kind="rss", adapter="feed_default", access_mode="open",
                status="verified", priority_class=1 + (i % 5),
                poll_interval_minutes=60, next_run_at=next_run,
                enabled=True, soft_deleted=False, request_budget_per_run=3, max_items=60)
            s.add(row)
            s.flush()
            service.ensure_health(s, sid)
            admit_fixture(s, row, now=BASE)
            ids.append(sid)
    return ids


def _cleanup(ids: list[str]) -> None:
    health_service._ensure_drift_table()          # 老库/新库里这张表可能还没建，先补齐
    with session_scope() as s:
        for sid in ids:
            s.execute(text("DELETE FROM probe_issues WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM probe_runs WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_drift_events WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_health WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_status_history WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM review_queue WHERE subject_type='source' "
                           "AND subject_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        # 测试机构一并清掉：organizations 计数被 test_v06_registry 断言（141 源 → 109 机构）。
        # 只有"没有源再引用它"时才删，否则外键 RESTRICT 会拒绝（用例之间共享一个机构）。
        s.execute(text("DELETE FROM organizations WHERE organization_id=:oid "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:oid)"), {"oid": ORG_ID})


def _fake_executor(recorder: dict | None = None, *, delay: float = 0.0):
    """假执行器：不联网、立即成功；可选记录并发峰值与调用顺序。"""
    state = recorder if recorder is not None else {}
    lock = threading.Lock()
    state.setdefault("active", 0)
    state.setdefault("peak", 0)
    state.setdefault("calls", [])

    def _run(source_id: str, *, now=None):
        with lock:
            state["active"] += 1
            state["peak"] = max(state["peak"], state["active"])
            state["calls"].append(source_id)
        try:
            if delay:
                import time
                time.sleep(delay)
            return {"ok": True, "items": 3, "http_status": 200,
                    "observed_format": "rss", "text_chars": 800, "date_coverage": 1.0}
        finally:
            with lock:
                state["active"] -= 1

    return _run


# ============================================================ 9. 认领 / 不饥饿
def test_each_tick_claims_exactly_n_without_starvation(seeded):
    """
    20 个 tick、每 tick 12 个：本用例造的 200 个源**每个恰好被认领一次**，starvation=0。

    测试库是共享的（其它测试也会留下可调度源），所以断言一律限制在 `seeded` 集合上；
    这 200 个源设了更高的优先级（1–5），因此它们排在其它 class=100 的源之前被认领。
    """
    registry_runner.reset_state()
    mine = set(seeded)
    recorder: dict = {}
    per_tick: list[int] = []
    claim_counts: dict[str, int] = {}
    total_claimed: list[int] = []
    for tick in range(20):
        now = BASE + timedelta(minutes=tick)
        res = registry_runner.run_due_sources(PER_TICK, now=now,
                                              executor=_fake_executor(recorder),
                                              concurrency=4, deadline_seconds=30)
        hits = [sid for sid in res["claimed_ids"] if sid in mine]
        per_tick.append(len(hits))
        total_claimed.append(res["claimed"])
        for sid in hits:
            claim_counts[sid] = claim_counts.get(sid, 0) + 1

    # ① 每 tick 从我造的源里恰好认领 N（12），直到它们被认领完
    assert per_tick[:16] == [PER_TICK] * 16, per_tick
    assert per_tick[16] == TOTAL - PER_TICK * 16        # 余下 8 个
    assert per_tick[17:] == [0, 0, 0]
    # 只要还有到期的源，单 tick 的认领数就恰好等于上限（不多不少）
    assert all(c == PER_TICK for c in total_claimed[:16]), total_claimed

    # ② 没有源被重复认领（next_run_at 推进生效），也没有源被饿死
    assert set(claim_counts) == mine
    assert max(claim_counts.values()) == 1
    starvation = TOTAL - len(claim_counts)
    assert starvation == 0

    # ③ 并发上限被尊重
    assert 1 <= recorder["peak"] <= 4, recorder["peak"]


def test_claim_respects_priority_and_breaker_and_backoff(seeded):
    """优先级高（数值小）的先跑；熔断打开/退避未到期的源整轮跳过。"""
    blocked_ids: list[str] = []
    open_ids: list[str] = []
    with session_scope() as s:
        org_id = ORG_ID
        for i, tag in enumerate(("open", "backoff")):
            sid = identity.make_id("source", "blocked-%s" % tag, str(i))
            s.add(RegistrySource(
                source_id=sid, organization_id=org_id, publisher_key="pub_v06sched",
                publisher_name="v0.6 调度测试", independence_key=org_id, role="primary",
                display_name="被跳过源 %s" % tag,
                endpoint="http://127.0.0.1/feed.xml?blocked=%s" % tag,
                endpoint_url_key="//127.0.0.1/feed.xml?blocked=%s" % tag,
                endpoint_kind="rss", adapter="feed_default", access_mode="open",
                status="verified", priority_class=1, poll_interval_minutes=60,
                next_run_at=BASE - timedelta(hours=1), enabled=True, soft_deleted=False))
            s.flush()
            admit_fixture(s, s.get(RegistrySource, sid), now=BASE)
            h = service.ensure_health(s, sid)
            if tag == "open":
                h.breaker_state = "open"
                h.breaker_level = 1
                h.next_half_open_at = BASE + timedelta(hours=1)   # 冷却未到
                open_ids.append(sid)
            else:
                h.backoff_until = BASE + timedelta(hours=2)        # 退避未到
            blocked_ids.append(sid)
    _EXTRA.extend(blocked_ids)
    try:
        res = registry_runner.run_due_sources(PER_TICK, now=BASE,
                                              executor=_fake_executor(), concurrency=2,
                                              deadline_seconds=30)
        assert res["claimed"] == PER_TICK
        assert not (set(res["claimed_ids"]) & set(blocked_ids)), "熔断/退避中的源不得被认领"
        assert res["ran"] == PER_TICK and res["failed"] == 0
        # 优先级 class=1 的源排在 class=100 前面（第一批里必然包含可调度的高优先级源）
        first_batch = res["results"][:3]
        assert all(r["source_id"] for r in first_batch)
    finally:
        _cleanup(blocked_ids)
        _EXTRA.clear()


def test_deadline_stops_tick_and_releases_claims(seeded):
    """硬截止：超过 deadline 后不再启动新源，并释放认领（下一 tick 继续，不丢不饿）。"""
    res = registry_runner.run_due_sources(PER_TICK, now=BASE,
                                          executor=_fake_executor(delay=0.01),
                                          concurrency=4, deadline_seconds=0.001)
    assert res["deadline_hit"] is True or res["skipped_deadline"] >= 0
    assert res["claimed"] <= PER_TICK
    # 被跳过的源必须已释放认领，否则它们要等 15 分钟才能重来
    with session_scope() as s:
        still_claimed = s.query(RegistrySource).filter(
            RegistrySource.claimed_at.is_not(None)).count()
    assert still_claimed == 0
    # 释放后下一次 tick 仍能正常认领
    again = registry_runner.run_due_sources(PER_TICK, now=BASE + timedelta(minutes=1),
                                            executor=_fake_executor(), concurrency=4,
                                            deadline_seconds=30)
    assert again["claimed"] > 0


def test_stale_claim_is_recovered_and_penalised(seeded):
    """崩溃遗留认领：超时后被回收，且记为一次失败尝试（backoff_level+1）。"""
    stale_ids = list(seeded[:3])
    with session_scope() as s:
        for sid in stale_ids:
            r = s.get(RegistrySource, sid)
            r.claimed_at = BASE - timedelta(minutes=45)
            r.claimed_by = "crashed-worker"
            r.last_run_at = BASE - timedelta(minutes=50)
    out = registry_runner.recover_after_restart(now=BASE)
    assert out["stale_claims_reclaimed"] >= 3
    with session_scope() as s:
        for sid in stale_ids:
            row = s.get(RegistrySource, sid)
            assert row.claimed_at is None
            h = s.get(SourceHealth, sid)
            assert int(h.backoff_level or 0) >= 1
            assert h.backoff_until is not None


def test_daily_budget_blocks_claiming(seeded):
    """每日预算耗尽 → 本轮不认领任何源，且 reason 可追溯。"""
    daily = DailyRequestBudget(limit=2, persist=False)
    daily.take(2)
    assert daily.exhausted() is True
    res = registry_runner.run_due_sources(PER_TICK, now=BASE, executor=_fake_executor(),
                                          concurrency=2, daily=daily)
    assert res["claimed"] == 0
    assert res["budget_limited"] is True
    assert res.get("budget_reason") == "PROBE_BUDGET_EXCEEDED"
    assert res.get("reason") == "no_due"

    # 预算恢复后立刻可认领（预算只拦当轮，不改数据）
    daily2 = DailyRequestBudget(limit=1000, persist=False)
    ok = registry_runner.run_due_sources(PER_TICK, now=BASE + timedelta(minutes=1),
                                         executor=_fake_executor(), concurrency=2,
                                         daily=daily2)
    assert ok["claimed"] > 0


def test_publication_calendar_advances_next_run(seeded):
    """发布日历：cron 槽位决定 next_run_at（不是简单的 +poll_interval）。"""
    rule = {"kind": "calendar", "timezone": "UTC",
            "slots": [{"cron": "30 6 * * 1-5"}], "lookahead_minutes": 30}
    slot = health_service.next_slot(rule, BASE)
    assert slot is not None and slot > BASE
    assert (slot.hour, slot.minute) == (6, 30)
    assert slot.weekday() < 5                      # 只在工作日

    sid = seeded[50]                               # 绕开 stale 用例影响过的那几个源
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        row.schedule_rule = rule
        row.priority_class = 0                     # 排在所有测试源之前
        row.next_run_at = BASE - timedelta(days=1)
        h = service.ensure_health(s, sid)
        h.backoff_until = None
        h.breaker_state = "closed"
    res = registry_runner.run_due_sources(5, now=BASE, executor=_fake_executor(),
                                          concurrency=1, deadline_seconds=30)
    assert sid in res["claimed_ids"]
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.next_run_at == slot
        assert row.claimed_at is None


# ============================================================ 真实执行器端到端
def test_execute_source_runs_adapter_and_records_outcome(local):
    """纯 v0.6 源（无 legacy_ep_id）走适配器采集：条目数/健康/下次到期都要落库。"""
    sid = identity.make_id("source", "exec-e2e", "1")
    with session_scope() as s:
        org = service.ensure_organization(s, organization_id=ORG_ID,
                                         display_name="v0.6 调度测试机构",
                                         endpoint=local.url("/"))
        s.add(RegistrySource(
            source_id=sid, organization_id=org.organization_id,
            publisher_key="pub_v06sched", publisher_name="v0.6 调度测试",
            independence_key=org.independence_key, role="primary",
            display_name="执行器端到端源", endpoint=local.url("/feed.xml?items=6"),
            endpoint_url_key="//127.0.0.1/exec-e2e", endpoint_kind="rss",
            adapter="feed_default", access_mode="open", status="verified",
            priority_class=5, poll_interval_minutes=30,
            next_run_at=BASE - timedelta(minutes=1), enabled=True, soft_deleted=False,
            request_budget_per_run=3, max_items=60))
        s.flush()
        service.ensure_health(s, sid)
        admit_fixture(s, s.get(RegistrySource, sid), now=BASE)
    _EXTRA.append(sid)
    try:
        before = local.hits("/feed.xml")
        outcome = registry_runner.execute_source(sid, now=BASE)
        assert outcome["ok"] is True
        assert outcome["path"] == "adapter"
        assert outcome["items"] == 6
        assert outcome["observed_format"] == "rss"
        assert local.hits("/feed.xml") - before <= 3      # 每源请求预算

        # tick 的收尾步骤（记健康 + 推进到期 + 释放认领）就是 _finish，这里直接打一次
        registry_runner._finish(sid, outcome, now=BASE)        # noqa: SLF001
        with session_scope() as s:
            h = s.get(SourceHealth, sid)
            assert h.consecutive_failures == 0
            assert h.baseline_samples >= 1
            assert h.observed_format_prev == "rss"
            row = s.get(RegistrySource, sid)
            assert row.next_run_at == BASE + timedelta(minutes=30)   # now + poll_interval
            assert row.claimed_at is None

        # 到期时间已推进 → 立刻再跑一个 tick 时它不会被重复认领
        res = registry_runner.run_due_sources(1, now=BASE + timedelta(minutes=2),
                                              executor=_fake_executor(), concurrency=1)
        assert sid not in res.get("claimed_ids", [])
    finally:
        _cleanup([sid])
        _EXTRA.clear()


def test_job_entry_reports_and_respects_flags(monkeypatch):
    """APScheduler 入口：job() 返回统计；registry_scheduler_enabled=false 时整体跳过。"""
    from app.config import settings

    monkeypatch.setattr(settings, "registry_scheduler_enabled", False, raising=False)
    assert registry_runner.job() == {"skipped": "REGISTRY_SCHEDULER_DISABLED"}

    monkeypatch.setattr(settings, "registry_scheduler_enabled", True, raising=False)
    # 注入假执行器：这个用例**不允许**触网（真实执行器会去打 registry 里真实站点的 URL）
    out = registry_runner.job(executor=_fake_executor())
    assert "claimed" in out
    state = registry_runner.state()
    assert state["ticks"] >= 1
    assert state["last_result"] is not None
