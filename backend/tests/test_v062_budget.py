"""
test_v062_budget.py —— AUD-SCH-01（接线部分）+ AUD-SCH-02 回归。

验收口径（审计原文）：
  * AUD-SCH-01：`RequestBudget(max_requests=1)` 的源，一轮内（含重定向 / 重试 / 详情 / robots）
    真实请求总数 = 1；`budget_used` 与 `HttpClient.stats["attempts"]` **逐次一致**。
    分页/详情/robots 必须共用**同一个** `RequestBudget`（v0.6.1 的详情走独立的
    `max_detail_fetches=6`，与每源预算完全无关 —— 这就是缺口）。
  * AUD-SCH-02：**并发栅栏**——认领之后、第一次请求发出之前把源停用 → 新增外部请求数 = 0，
    任务以 released/cancelled 收尾并留痕。

全部使用本地 fixture 服务器（127.0.0.1，随机端口），绝不对真实站点施压。
"""
from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from sqlalchemy import text

from app.db import session_scope
from app.registry import admission, identity, service
from app.registry.adapters import base as adapter_base
from app.registry.fetch import RequestBudget
from app.registry.models import RegistrySource, SourceStatusHistory, ProbeRun
from app.scheduler import registry_runner
from _v06_local_server import LocalServer

ORG_ID = "org_v062budget"
NOW = datetime.utcnow().replace(microsecond=0)
_CREATED: list[str] = []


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


@pytest.fixture(scope="module", autouse=True)
def _cleanup(db):
    yield
    with session_scope() as s:
        for sid in _CREATED:
            for table in ("probe_runs", "source_health", "source_status_history",
                          "source_drift_events"):
                s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
            s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        s.execute(text("DELETE FROM organizations WHERE organization_id=:oid "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:oid)"), {"oid": ORG_ID})


def _make_source(local, *, tag: str, path: str = "/feed.xml?items=3", kind: str = "rss",
                 adapter: str = "feed_default", budget: int = 3, enabled: bool = True,
                 status: str = "active", priority: int = 0,
                 config: dict | None = None) -> str:
    sid = identity.make_id("source", "v062budget", tag)
    suffix = uuid.uuid4().hex[:6]
    with session_scope() as s:
        org = service.ensure_organization(s, organization_id=ORG_ID,
                                         display_name="v0.6.2 预算测试机构",
                                         endpoint="http://127.0.0.1/")
        s.add(RegistrySource(
            source_id=sid, organization_id=org.organization_id,
            publisher_key="pub_v062budget", publisher_name="v0.6.2 budget pub",
            independence_key="v062budget-%s" % tag, role="primary", publisher_role="primary",
            display_name="v0.6.2 budget %s" % tag, endpoint=local.url(path),
            endpoint_url_key="//127.0.0.1/%s?%s" % (tag, suffix), endpoint_kind=kind,
            adapter=adapter, adapter_config=dict(config or {}), access_mode="open",
            status=status, enabled=enabled, quality_score=70.0, quality_tier="B",
            priority_class=priority, poll_interval_minutes=60, next_run_at=None,
            request_budget_per_run=budget, max_items=20, soft_deleted=False))
        s.flush()
        service.ensure_health(s, sid)
        row = s.get(RegistrySource, sid)
        s.add(ProbeRun(probe_id=sid, source_id=sid, tested_at=NOW, sample_obtained=True,
                       sample_parsed=True, observed_format="rss", text_chars=1200,
                       record={"configuration_fingerprint": admission.configuration_fingerprint(row)}))
        s.flush()
        if enabled:
            decision = admission.enable_source(s, sid, actor="test", reason="legal budget fixture", now=NOW)
            assert decision.ok, decision.as_dict()

    _CREATED.append(sid)
    return sid


# ============================================================ 1. 预算 = 真实尝试数
def test_budget_one_counts_redirect_as_request(local):
    """预算 1 + 首跳 302：只能发 1 次请求（第 2 跳被预算拦下，不发）。"""
    sid = _make_source(local, tag="redirect1", path="/redirect?to=/feed.xml", budget=1)
    before = local.hits("/")
    out = registry_runner.execute_source(sid, now=NOW)
    sent = local.hits("/") - before
    assert sent == 1, "预算=1 遇到 302 只能发 1 次真实请求，实测 %d" % sent
    assert out["budget_used"] == 1
    assert out["http_attempts"] == 1
    assert out["budget_used"] == out["http_attempts"]        # 审计要求的等式
    assert out["budget_denied"] >= 1, "第二跳必须记一次预算拒绝"
    assert out["ok"] is False and out["reason_code"] == "REQUEST_BUDGET"


def test_budget_used_equals_attempts_on_success(local):
    sid = _make_source(local, tag="ok3", path="/feed.xml?items=3", budget=3)
    before = local.hits("/feed.xml")
    out = registry_runner.execute_source(sid, now=NOW)
    sent = local.hits("/feed.xml") - before
    assert out["ok"] is True and out["items"] >= 1
    assert sent == out["budget_used"] == out["http_attempts"] == 1
    assert out["budget_max"] == 3 and out["budget_left"] == 2


def test_budget_exhaustion_blocks_any_request(local):
    """预算被占满后一个请求都不发（不是"发了再算"）。"""
    sid = _make_source(local, tag="zero", path="/feed.xml?items=2", budget=1)
    budget = RequestBudget(max_requests=1)
    budget.used = 1                                            # 预算已经用完
    client = registry_runner._build_client(  # noqa: SLF001
        budget=budget, source_id=sid, cancel_check=None, daily=None, sleep=False)
    ctx = adapter_base.AdapterContext(source_id=sid, endpoint_url=local.url("/feed.xml"),
                                      http=client, budget=budget, kind="rss")
    before = local.hits("/feed.xml")
    out, early = adapter_base.fetch_once(ctx)
    assert local.hits("/feed.xml") - before == 0, "预算耗尽后不得发出任何请求"
    assert early is not None and early.ok is False
    assert early.reason_code in ("REQUEST_BUDGET", "PROBE_BUDGET_EXCEEDED")
    assert client.stats["attempts"] == 0 and budget.used == 1


# ============================================================ 2. 详情与 robots 共用同一预算
def test_detail_fetcher_consumes_shared_budget(local):
    """详情抓取必须扣**同一个** `RequestBudget`（v0.6.1 的独立 6 次配额是缺口）。"""
    budget = RequestBudget(max_requests=1)
    counter: dict = {}
    client = registry_runner._build_client(  # noqa: SLF001
        budget=budget, source_id="detail-unit", cancel_check=None, daily=None, sleep=False)
    fetch = registry_runner._detail_fetcher(client, budget=budget, counter=counter)  # noqa: SLF001
    before = local.hits("/html/article")
    html = fetch(local.url("/html/article.html"))
    assert html and "article" in html.lower()
    assert local.hits("/html/article") - before == 1
    assert budget.remaining == 0 and budget.used == client.stats["attempts"] == 1
    # 第二次详情：预算已尽 → 不发请求、返回 None，并记账
    assert fetch(local.url("/html/article.html")) is None
    assert local.hits("/html/article") - before == 1
    assert counter["detail_denied"] == 1


def test_ingest_phase_stays_inside_source_budget(local):
    """整轮（列表 + 详情）真实请求数不得超过每源预算，且与 attempts 一致。"""
    sid = _make_source(local, tag="ingest2", path="/html/list.html", kind="html_list",
                       adapter="html_trafilatura", budget=2)
    before = local.hits("/")
    out = registry_runner.execute_source(sid, now=NOW)
    sent = local.hits("/") - before
    assert out["budget_used"] == out["http_attempts"], out
    assert sent == out["budget_used"], (sent, out)
    assert sent <= 2, "整轮（含详情）不得超过每源预算 2，实测 %d" % sent
    assert out["budget_left"] == 2 - sent


def test_robots_consumes_shared_budget(local, monkeypatch):
    """robots 取回也计同一份预算：预算 1 时只够 robots，入口请求被拒。"""
    from app.config import settings
    monkeypatch.setattr(settings, "registry_collect_robots_check", True, raising=False)
    sid = _make_source(local, tag="robots1", path="/html/list.html", kind="html_list",
                       adapter="html_trafilatura", budget=1)
    before_all = local.hits("/")
    before_robots = local.hits("/robots.txt")
    out = registry_runner.execute_source(sid, now=NOW)
    assert local.hits("/robots.txt") - before_robots == 1, "robots 必须真的取一次"
    assert local.hits("/") - before_all == 1, "预算 1 时总请求数只能是 1（robots 就花完了）"
    assert out["budget_used"] == out["http_attempts"] == 1
    assert out["ok"] is False and out["reason_code"] == "REQUEST_BUDGET"


# ============================================================ 3. 暂停：并发栅栏（认领后、首请求前）
class _PausingAdapter:
    """在"第一次请求发出之前"把源停用，然后照常尝试取回（模拟用户按下停止）。"""

    adapter_name = "pausing"
    kind = "rss"

    def __init__(self, source_id: str):
        self.source_id = source_id
        self.called = 0
        self.out = None

    def collect(self, ctx):
        from app.api.registry import patch_source
        self.called += 1
        patch_source(self.source_id, {"enabled": False, "reason": "单测：认领后暂停"})
        out, early = adapter_base.fetch_once(ctx)
        self.out = out
        return early if early is not None else adapter_base.AdapterResult(ok=True, items=[])


def test_pause_between_claim_and_first_request_sends_nothing(local, monkeypatch):
    sid = _make_source(local, tag="fence1", path="/feed.xml?items=3", budget=6)
    stub = _PausingAdapter(sid)
    monkeypatch.setattr(registry_runner.adapters, "resolve_adapter", lambda *a, **k: stub)
    before = local.hits("/")
    out = registry_runner.execute_source(sid, now=NOW)
    assert stub.called == 1, "适配器确实被调用了（否则这个用例没有证明力）"
    assert local.hits("/") - before == 0, "暂停后新增外部请求数必须为 0"
    assert out.get("cancelled") is True
    assert out["http_attempts"] == 0 and out["budget_used"] == 0
    assert out["reason_code"] == "PAUSED_AFTER_CLAIM"
    assert out.get("claim_state") == "released"
    assert stub.out is not None and stub.out.error_type == "CANCELLED"
    assert stub.out.attempts == 0


def test_tick_releases_claim_when_paused_mid_run(local, monkeypatch):
    """完整 tick：认领 → 执行前暂停 → 执行器拿不到请求，认领释放并留痕。"""
    sid = _make_source(local, tag="fence2", path="/feed.xml?items=3", budget=6)
    stub = _PausingAdapter(sid)
    monkeypatch.setattr(registry_runner.adapters, "resolve_adapter", lambda *a, **k: stub)
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        row.next_run_at = NOW
        row.priority_class = -1000        # 本轮唯一被认领者（测试库共享）
    before = local.hits("/")
    res = registry_runner.run_due_sources(1, now=NOW, concurrency=1,
                                          executor=lambda source_id, **kw:
                                          registry_runner.execute_source(source_id, now=NOW))
    assert res["claimed"] == 1 and res["claimed_ids"] == [sid], res
    assert res["cancelled"] == 1 and res["released"] == 1
    assert local.hits("/") - before == 0
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.claimed_at is None
        trace = s.query(SourceStatusHistory).filter(
            SourceStatusHistory.source_id == sid,
            SourceStatusHistory.reason_code == "PAUSED_CANCEL").first()
        assert trace is not None


def test_paused_source_is_not_claimed_again(local):
    """停用的源连"认领"都不会发生（SQL 里就必须排除）。"""
    sid = _make_source(local, tag="fence3", path="/feed.xml?items=1", budget=2,
                       enabled=False, status="active")
    with session_scope() as s:
        s.get(RegistrySource, sid).next_run_at = NOW
    res = registry_runner.run_due_sources(5, now=NOW, concurrency=1,
                                          executor=lambda source_id, **kw:
                                          {"ok": True, "items": 0})
    assert sid not in res.get("claimed_ids", [])


def test_pause_gate_cache_is_short_and_immediately_invalidated(local, monkeypatch):
    """暂停闸门：缓存 ≤1s，且同进程 note_pause 立刻生效（不等 TTL）。"""
    from app.config import settings
    sid = _make_source(local, tag="cache1", path="/feed.xml?items=1", budget=2)
    assert admission.pause_state(sid, refresh=True).allowed is True
    # 直接改库（模拟另一个进程停用）：缓存窗口内允许旧值，TTL 过后必须看到新值
    monkeypatch.setattr(settings, "registry_pause_check_cache_ms", 0, raising=False)
    with session_scope() as s:
        s.get(RegistrySource, sid).enabled = False
    assert admission.pause_state(sid, refresh=True).allowed is False
    admission.note_pause(sid)
    with session_scope() as s:
        s.get(RegistrySource, sid).enabled = True
    assert admission.pause_state(sid).allowed is True
    admission.note_pause(sid)
    with session_scope() as s:
        s.get(RegistrySource, sid).status = "suspended"
    assert admission.pause_state(sid).allowed is False
    assert admission.pause_state(sid, refresh=True).reason_code == "STATUS_NOT_SCHEDULABLE"
