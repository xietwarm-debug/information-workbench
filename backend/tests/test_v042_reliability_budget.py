"""
test_v042_reliability_budget.py —— v0.4.2 可靠性、并发预算、状态机同步与 API 安全实测（真实 SQLite + 多线程）

验证覆盖：
  1. 运行中（RUNNING）任务通过 threading.Event 同步暂停：立即在下一检查点停止，零后续外部调用，
     状态保持 PAUSED；恢复后 PAUSED -> PENDING 并跑完 COMPLETED；运行中取消立即释放预留并保持 CANCELLED。
  2. 8 线程并发争抢 budget.reserve / settle（紧上限 budget_limit=1.0）：actual_cost 绝不超上限，
     _reserved 零泄漏/零负值；同一 reservation_id 二次 settle 严格幂等；actual > reserved 超支全额记账；
     AI 全局 governor 日额度约束与 summarise() 诚实成本状态（CONFIRMED vs PARTIAL_UNCONFIRMED）。
  3. AiCallError(..., credits=0.42) 全额结算进 SearchTask.actual_cost 与 budget_ledger(ok=0, actual=0.42)；
     planner.ai_plan 在调用 LLM 前先 reserve 任务预算。
  4. 模拟崩溃残留 settled=0 台账行 + RUNNING 任务 -> recover_after_restart() 对账冲销并转入 RETRY_WAIT。
  5. effective_new_info 严格口径、Hit 日期透传、部分失败 vs 全部失败拒绝假成功、2 字中文与多词 AND 检索、
     /health 极速响应（<100ms）、/backup 与 /exports/articles 路径穿越拦截（HTTP 400）。
"""
from __future__ import annotations

import threading
import time
import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from app.analysis import client as ai_client
from app.config import settings
from app.db import raw_connect, session_scope
from app.event_models import Event
from app.models import AiUsageLog, Article, Publisher
from app.research import budget as B
from app.research import loop as L
from app.research import pipeline as P
from app.research import planner as PL
from app.research import providers as PR
from app.research import tasks as T
from app.research_models import EvidenceDiscovery, ResearchGap
from app.services import settings_service


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _one(sql: str, params: tuple = ()):
    con = raw_connect()
    try:
        r = con.execute(sql, params).fetchone()
        return None if r is None else r[0]
    finally:
        con.close()


def _rows(sql: str, params: tuple = ()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _mk_event(title_zh: str = "欧盟算力与人工智能芯片新规") -> str:
    eid = "EV" + uuid.uuid4().hex[:14]
    with session_scope() as s:
        s.add(Event(
            event_id=eid,
            title_zh=title_zh,
            title_original="EU AI Chip Regulation Official Release",
            summary="欧盟围绕先进人工智能芯片与算力中心发布监管草案。",
            event_type="POLICY",
            event_status="DEVELOPING",
            primary_domain="政治、政策与法律",
            occurred_at=_now() - timedelta(days=2),
            occurred_precision="DATE",
        ))
        s.add(ResearchGap(
            gap_id="GP" + uuid.uuid4().hex[:14],
            event_id=eid,
            gap_type="MISSING_PRIMARY_SOURCE",
            description="缺少欧盟委员会原始公报全文",
            priority=1,
            status="OPEN",
        ))
    return eid


# ================================================================
# 1. 运行中任务（RUNNING）真实多线程暂停 / 恢复 / 取消
# ================================================================
def test_running_task_pause_resume_and_cancel_mid_execution(client, monkeypatch):
    eid = _mk_event("欧盟半导体补贴审查")
    created = L.create_task(
        task_type="GAP_FILL",
        mode="QUICK",
        event_id=eid,
        question="欧盟半导体补贴官方公报与生效日期",
        budget=2.0,
    )
    tid = created["task_id"]

    # 创建页面展示检查：新任务处于 PENDING 且出现在 ACTIVE_STATUSES 与 overview.active_tasks
    ov = client.get("/api/v1/research/overview").json()
    assert "PENDING" in ov["active_statuses"]
    assert "RETRY_WAIT" in ov["active_statuses"]
    assert any(x["task_id"] == tid and x["event_title"] == "欧盟半导体补贴审查"
               for x in ov["active_tasks"])

    search_calls: list[str] = []
    hit_calls: list[str] = []
    entered_search = threading.Event()
    allow_search_finish = threading.Event()
    pause_phase = {"active": True}

    monkeypatch.setattr(
        PL, "ai_plan",
        lambda event_id, gaps, mode="QUICK", model=None, task_id=None: {
            "goal": "查找欧盟补贴原始公报",
            "claims_to_verify": [],
            "target_types": ["official"],
            "priority_domains": [],
            "priority_orgs": ["European Commission"],
            "keywords_zh": ["欧盟 半导体 补贴 官方公报", "欧盟 芯片 审查 生效日期"],
            "keywords_en": ["EU semiconductor subsidy official journal"],
            "keywords_local": [],
            "max_queries": 3,
            "max_pages": 3,
            "budget": 1.0,
            "source": "RULE",
            "credits": 0.0,
        },
    )

    class _FakeRouter:
        def search(self, req: PR.SearchRequest):
            search_calls.append(req.query)
            if pause_phase["active"] and len(search_calls) == 1:
                entered_search.set()
                assert allow_search_finish.wait(timeout=10), "主线程未及时放行"
            return [
                PR.SearchHit(
                    title=f"EU Official Journal Notice for {req.query}",
                    url=f"https://ec.europa.eu/commission/presscorner/detail/en/{len(search_calls)}",
                    canonical_url=f"https://ec.europa.eu/commission/presscorner/detail/en/{len(search_calls)}",
                    snippet="European Commission official semiconductor subsidy decision " * 4,
                    provider="fake_official",
                    query=req.query,
                    rank=1,
                    published_at="2026-11-20",
                    date_confidence="HIGH",
                    domain="ec.europa.eu",
                    fetched_at="2026-11-28T00:00:00Z",
                    content_type="official",
                    accessible="OK",
                    extra={"doi": "10.1000/eu-semi"},
                )
            ]

    def _fake_process_material(*, task_id, event_id, result, **kwargs):
        hit_calls.append(result["url"])
        st = P.Steps()
        st.add("03_PAGE_FETCHED", "OK", "fetched")
        with session_scope() as s:
            a = Article(
                original_url=result["url"],
                canonical_url=result["url"],
                original_title=result["title"],
                clean_content="European Commission official text " * 20,
                extraction_status="ok",
                processing_status="NEW",
            )
            s.add(a)
            s.flush()
            aid = a.article_id
        return {
            "ok": True,
            "steps": st,
            "article_id": aid,
            "duplicate": False,
            "evidence_id": "ED1",
            "evidence_class": "NEW_FACT_EVIDENCE",
            "effective": True,
            "credits": 0.0,
            "new_facts": 1,
            "new_fact_items": ["欧盟正式公布补贴决定"],
        }

    monkeypatch.setattr(PR, "SearchRouter", _FakeRouter)
    monkeypatch.setattr(P, "process_material", _fake_process_material)

    worker_out: dict = {}
    worker = threading.Thread(target=lambda: worker_out.update(L.run_task(tid)))
    worker.start()

    assert entered_search.wait(timeout=10), "工作线程未进入第 1 条搜索"
    # 此时任务真正在后台线程处于 RUNNING 状态
    assert T.status_of(tid) == T.RUNNING

    # 通过真实 API 路由暂停该 RUNNING 任务
    resp_pause = client.post(f"/api/v1/research/tasks/{tid}/pause")
    assert resp_pause.status_code == 200
    assert resp_pause.json()["ok"] is True
    assert T.status_of(tid) == T.PAUSED

    allow_search_finish.set()
    worker.join(timeout=10)
    assert not worker.is_alive()

    # 第 1 条查询返回后，必须在下一检查点（第 2 条查询前）立即停止：零后续搜索、零页面抓取
    assert len(search_calls) == 1
    assert len(hit_calls) == 0
    assert T.status_of(tid) == T.PAUSED
    assert B.summarise(tid)["reserved_now"] == 0.0

    # 通过 API 恢复：状态必须从 PAUSED -> PENDING（而不是旧的 QUEUED）
    resp_resume = client.post(f"/api/v1/research/tasks/{tid}/resume")
    assert resp_resume.status_code == 200
    assert resp_resume.json()["ok"] is True
    assert T.status_of(tid) == T.PENDING

    # 恢复后继续执行：补跑剩余查询与材料处理并正常 COMPLETED
    pause_phase["active"] = False
    resumed_out = L.run_task(tid)
    assert resumed_out["status"] == T.COMPLETED
    assert T.status_of(tid) == T.COMPLETED
    assert len(search_calls) >= 2
    assert len(hit_calls) >= 1

    # ---- 验证运行中取消（CANCELLED）：立即停止、释放预留预算、终态不被覆盖
    tid_cancel = L.create_task(
        task_type="GAP_FILL", mode="QUICK", event_id=eid,
        question="取消测试任务", budget=2.0,
    )["task_id"]
    entered_cancel = threading.Event()
    release_cancel = threading.Event()
    cancel_searches: list[str] = []

    class _CancelRouter:
        def search(self, req: PR.SearchRequest):
            cancel_searches.append(req.query)
            if len(cancel_searches) == 1:
                # 模拟同时存在另一笔未结算内存预留
                B.reserve(tid_cancel, 0.25, "AI", detail="dangling_in_memory")
                entered_cancel.set()
                assert release_cancel.wait(timeout=10)
            return []

    monkeypatch.setattr(PR, "SearchRouter", _CancelRouter)
    t_cancel = threading.Thread(target=lambda: L.run_task(tid_cancel))
    t_cancel.start()
    assert entered_cancel.wait(timeout=10)
    assert T.status_of(tid_cancel) == T.RUNNING
    assert B.summarise(tid_cancel)["reserved_now"] > 0

    resp_cancel = client.post(f"/api/v1/research/tasks/{tid_cancel}/cancel")
    assert resp_cancel.status_code == 200
    assert resp_cancel.json()["ok"] is True
    # cancel 立即释放内存预留
    assert B.summarise(tid_cancel)["reserved_now"] == 0.0

    release_cancel.set()
    t_cancel.join(timeout=10)
    assert not t_cancel.is_alive()
    assert len(cancel_searches) == 1
    assert T.status_of(tid_cancel) == T.CANCELLED
    assert B.summarise(tid_cancel)["reserved_now"] == 0.0
    assert _one("SELECT COUNT(*) FROM budget_ledger WHERE task_id = ? AND settled = 0",
                (tid_cancel,)) == 0


# ================================================================
# 2. 8 线程并发原子预算控制、幂等双结算、超支保护与全局 Governor 联动
# ================================================================
def test_concurrent_8_threads_budget_cap_and_idempotent_settle(db):
    tid = L.create_task(question="并发预算压测", budget=1.0)["task_id"]
    barrier = threading.Barrier(8)
    success_rids: list[str] = []
    exceeded_cnt = 0
    unexpected_errors: list[str] = []
    mu = threading.Lock()

    def worker():
        nonlocal exceeded_cnt
        barrier.wait(timeout=10)
        for _ in range(15):
            try:
                r = B.reserve(tid, 0.15, "AI", provider="test_llm", detail="concurrent_call")
                rid = r["reservation_id"]
                time.sleep(0.002)
                B.settle(tid, 0.15, 0.15, "AI", provider="test_llm",
                         ok=True, confirmed=True, reservation_id=rid)
                with mu:
                    success_rids.append(rid)
            except B.BudgetExceeded:
                with mu:
                    exceeded_cnt += 1
            except Exception as e:  # noqa: BLE001
                with mu:
                    unexpected_errors.append(repr(e))

    threads = [threading.Thread(target=worker) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)

    assert not unexpected_errors, unexpected_errors
    # 1.0 / 0.15 = 6.66 -> 严格最多允许 6 次成功（0.90 <= 1.0），第 7 次（1.05）必须被拒绝
    assert len(success_rids) == 6
    assert exceeded_cnt == 8 * 15 - 6

    summary = B.summarise(tid)
    assert summary["spent"] == pytest.approx(0.90, abs=1e-5)
    assert summary["spent"] <= 1.0
    assert summary["reserved_now"] == 0.0
    assert summary["remaining"] == pytest.approx(0.10, abs=1e-5)
    assert summary["cost_status"] == "CONFIRMED"
    assert summary["has_unconfirmed_cost"] is False

    # 幂等双结算验证：对已结算 reservation_id 再次调用 settle 绝不重复扣费
    sample_rid = success_rids[0]
    dup = B.settle(tid, 0.15, 0.15, "AI", provider="test_llm", reservation_id=sample_rid)
    assert dup["noop"] is True
    assert dup["actual"] == 0.0
    assert B.summarise(tid)["spent"] == pytest.approx(0.90, abs=1e-5)


def test_budget_overrun_global_governor_ceiling_and_unconfirmed_status(db, monkeypatch):
    # 1) 超支（actual > reserved）全额入账并阻断后续超限预留
    tid = L.create_task(question="超支与治理联动", budget=0.50)["task_id"]
    r = B.reserve(tid, 0.20, "AI", provider="llm", detail="heavy_call")
    B.settle(tid, 0.20, 0.55, "AI", provider="llm", ok=True, confirmed=True,
             detail="heavy_call", reservation_id=r["reservation_id"])
    sm = B.summarise(tid)
    assert sm["spent"] == pytest.approx(0.55, abs=1e-5)
    assert sm["remaining"] == pytest.approx(-0.05, abs=1e-5)
    row = _rows("SELECT actual, released, detail FROM budget_ledger WHERE reservation_id = ?",
                (r["reservation_id"],))[0]
    assert row["actual"] == pytest.approx(0.55, abs=1e-5)
    assert row["released"] == 0.0
    assert "overrun(" in (row["detail"] or "")

    with pytest.raises(B.BudgetExceeded):
        B.reserve(tid, 0.01, "AI", provider="llm")

    # 2) 未确认外部搜索调用必须把 cost_status 标为 PARTIAL_UNCONFIRMED
    tid2 = L.create_task(question="未定价搜索成本状态", budget=2.0)["task_id"]
    rs = B.reserve(tid2, 0.01, "SEARCH", provider="bing")
    B.settle(tid2, 0.01, 0.0, "SEARCH", provider="bing", ok=True, confirmed=False,
             reservation_id=rs["reservation_id"])
    sm2 = B.summarise(tid2)
    assert sm2["unconfirmed_calls"] == 1
    assert sm2["has_unconfirmed_cost"] is True
    assert sm2["cost_status"] == "PARTIAL_UNCONFIRMED"

    # 3) 全局 AI governor 当日额度上限低于任务预算时，reserve("AI") 必须被全局上限拦住
    tid3 = L.create_task(question="全局日上限约束", budget=10.0)["task_id"]
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_force_disabled", False)
    monkeypatch.setattr(settings, "ai_api_key", "sk-test-governor-limit-123456")
    prev_ai_cfg = settings_service.get("ai", {})
    try:
        settings_service.set_many({"ai": {**prev_ai_cfg, "enabled": True, "daily_credit_limit": 0.30}})
        with session_scope() as s:
            s.add(AiUsageLog(
                task="test_seed", model="gpt-test", tokens_in=100, tokens_out=50,
                cost_usd=0.01, credits=0.22, ok=True,
                called_at=datetime.now(timezone.utc),
            ))
        # 任务自身还有 10.0，但全局今日只剩 ~0.08 < 0.20 -> 必须抛 BudgetExceeded
        with pytest.raises(B.BudgetExceeded) as ei:
            B.reserve(tid3, 0.20, "AI", provider="planner", detail="exceeds_global_daily")
        assert ei.value.left <= 0.10
    finally:
        settings_service.set_many({"ai": prev_ai_cfg})
        con = raw_connect()
        try:
            con.execute("DELETE FROM ai_usage_logs WHERE task = 'test_seed'")
            con.commit()
        finally:
            con.close()


# ================================================================
# 3. AiCallError 真实扣费传递 & planner.ai_plan 事前预留
# ================================================================
def test_ai_call_error_carries_credits_and_planner_settles_failed_spend(db, monkeypatch):
    # 3a) 验证 client.chat_json 在截断重试失败抛 AiCallError 时携带累计真实 credits 与 tokens
    monkeypatch.setattr(settings, "ai_enabled", True)
    monkeypatch.setattr(settings, "ai_force_disabled", False)
    monkeypatch.setattr(settings, "ai_api_key", "sk-test-valid-placeholder-999999")
    monkeypatch.setattr(settings, "ai_retries", 0)
    prev_ai_cfg = settings_service.get("ai", {})
    settings_service.set_many({"ai": {**prev_ai_cfg, "enabled": True}})

    class _FakeResp:
        status_code = 200
        text = '{"choices":[{"message":{"content":"{truncated"},"finish_reason":"length"}]}'

        def json(self):
            return {
                "choices": [{"message": {"content": "{truncated_json"}, "finish_reason": "length"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 80, "credits": 0.14},
            }

    class _FakeHttpClient:
        def __init__(self, *a, **kw):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **kw):
            return _FakeResp()

    monkeypatch.setattr(httpx, "Client", _FakeHttpClient)
    try:
        with pytest.raises(ai_client.AiCallError) as exc_info:
            ai_client.chat_json("research_plan", "sys", "usr")
        # grow 最多尝试 3 次，每次 0.14 -> 累计 0.42 credits, tokens_in=360, tokens_out=240
        assert exc_info.value.credits == pytest.approx(0.42, abs=1e-5)
        assert exc_info.value.tokens_in == 360
        assert exc_info.value.tokens_out == 240
    finally:
        settings_service.set_many({"ai": prev_ai_cfg})
        con = raw_connect()
        try:
            con.execute("DELETE FROM ai_usage_logs WHERE task = 'research_plan'")
            con.commit()
        finally:
            con.close()

    # 3b) planner.ai_plan 必须在调用 chat_json 之前 reserve 任务预算，并在 AiCallError 时结算 0.42
    eid = _mk_event("模型计划预算测试事件")
    gaps = _rows("SELECT * FROM research_gaps WHERE event_id = ?", (eid,))
    tid = L.create_task(event_id=eid, budget=2.0, question="计划失败扣费验证")["task_id"]

    observed_during_llm: dict = {}

    def _failing_chat_json(*args, **kwargs):
        # 断言此时预留已经发生（在调用 LLM 之前！）
        sm_mid = B.summarise(tid)
        observed_during_llm["reserved_now"] = sm_mid["reserved_now"]
        observed_during_llm["unsettled"] = _one(
            "SELECT COUNT(*) FROM budget_ledger WHERE task_id = ? AND settled = 0", (tid,)
        )
        raise ai_client.AiCallError("JSON truncated after token spend",
                                    credits=0.42, tokens_in=500, tokens_out=300)

    monkeypatch.setattr(PL, "chat_json", _failing_chat_json)
    plan = PL.ai_plan(eid, gaps, mode="STANDARD", task_id=tid)
    assert observed_during_llm["reserved_now"] == pytest.approx(0.25, abs=1e-5)
    assert observed_during_llm["unsettled"] == 1
    assert plan["source"] == "RULE"  # 自动降级规则计划
    assert plan["credits"] == pytest.approx(0.42, abs=1e-5)

    # SearchTask.actual_cost 与 budget_ledger 均如实记入 0.42 且 ok=0, settled=1
    sm_after = B.summarise(tid)
    assert sm_after["spent"] == pytest.approx(0.42, abs=1e-5)
    assert sm_after["reserved_now"] == 0.0
    ledger_rows = _rows(
        "SELECT ok, settled, actual, released, detail FROM budget_ledger WHERE task_id = ?",
        (tid,),
    )
    assert len(ledger_rows) == 1
    assert ledger_rows[0]["ok"] == 0
    assert ledger_rows[0]["settled"] == 1
    assert ledger_rows[0]["actual"] == pytest.approx(0.42, abs=1e-5)
    assert ledger_rows[0]["released"] == 0.0
    assert "overrun" in (ledger_rows[0]["detail"] or "")

    # 3c) 当任务剩余预算不足 0.25 时，planner.ai_plan 必须在调用 LLM 之前直接抛 BudgetExceeded
    tid_tight = L.create_task(event_id=eid, budget=0.10, question="预算不足拦截 LLM")["task_id"]
    llm_called = {"n": 0}

    def _never_called(*a, **kw):
        llm_called["n"] += 1
        return {"data": {}}

    monkeypatch.setattr(PL, "chat_json", _never_called)
    with pytest.raises(B.BudgetExceeded):
        PL.ai_plan(eid, gaps, mode="QUICK", task_id=tid_tight)
    assert llm_called["n"] == 0


# ================================================================
# 4. 模拟崩溃恢复：settled=0 台账冲销 + RUNNING -> RETRY_WAIT
# ================================================================
def test_Simulated_crash_recovery_reconciles_unsettled_ledger_and_task(db):
    tid = L.create_task(question="崩溃重启恢复测试", budget=3.0)["task_id"]
    T.set_status(tid, T.RUNNING, reason="崩溃前正在运行")
    r1 = B.reserve(tid, 0.35, "AI", provider="planner", detail="crash_inflight_ai")
    r2 = B.reserve(tid, 0.01, "SEARCH", provider="searxng", detail="crash_inflight_search")

    assert B.summarise(tid)["reserved_now"] == pytest.approx(0.36, abs=1e-5)
    assert _one("SELECT COUNT(*) FROM budget_ledger WHERE task_id = ? AND settled = 0",
                (tid,)) == 2

    rec = T.recover_after_restart()
    assert rec["recovered"] >= 1
    assert rec["budget_reconciled"]["reconciled"] >= 2

    # RUNNING 任务转入 RETRY_WAIT，绝不伪装成功
    assert T.status_of(tid) == T.RETRY_WAIT
    # 未结算台账全部冲销（settled=1, released=reserved, ok=0, detail 含 restarted_unsettled）
    assert _one("SELECT COUNT(*) FROM budget_ledger WHERE task_id = ? AND settled = 0",
                (tid,)) == 0
    assert B.summarise(tid)["reserved_now"] == 0.0
    for rid in (r1["reservation_id"], r2["reservation_id"]):
        row = _rows("SELECT settled, released, reserved, ok, detail FROM budget_ledger "
                    "WHERE reservation_id = ?", (rid,))[0]
        assert row["settled"] == 1
        assert row["ok"] == 0
        assert row["released"] == pytest.approx(row["reserved"], abs=1e-6)
        assert "restarted_unsettled" in (row["detail"] or "")


# ================================================================
# 5. 部分失败/假成功防护、Hit 日期透传、有效证据口径、2 字中文检索、/health 性能与路径安全
# ================================================================
def test_loop_hit_date_forwarding_and_partial_vs_total_failure(db, monkeypatch):
    eid = _mk_event("光刻机出口许可新规")
    observed_hits: list[dict] = []

    class _HitRouter:
        def search(self, req: PR.SearchRequest):
            return [
                PR.SearchHit(
                    title="Official Export Control Regulation Document 1",
                    url="https://www.government.nl/documents/reg-2026-01",
                    canonical_url="https://www.government.nl/documents/reg-2026-01",
                    snippet="Official export license regulation announcement " * 4,
                    provider="gov_api",
                    query=req.query,
                    rank=1,
                    published_at="2026-11-15",
                    date_confidence="HIGH",
                    domain="www.government.nl",
                    fetched_at="2026-11-28T00:00:00Z",
                    content_type="official",
                    accessible="OK",
                    extra={"crossref_published": "2026-11-15"},
                ),
                PR.SearchHit(
                    title="Official Export Control Annex Document 2",
                    url="https://www.government.nl/documents/reg-2026-02",
                    canonical_url="https://www.government.nl/documents/reg-2026-02",
                    snippet="Official export license annex details " * 4,
                    provider="gov_api",
                    query=req.query,
                    rank=2,
                    published_at="2026-11-16",
                    date_confidence="MEDIUM",
                    domain="www.government.nl",
                    fetched_at="2026-11-28T00:00:00Z",
                    content_type="official",
                    accessible="OK",
                    extra={"feed_date": "2026-11-16"},
                ),
            ]

    monkeypatch.setattr(PR, "SearchRouter", _HitRouter)
    monkeypatch.setattr(
        PL, "ai_plan",
        lambda event_id, gaps, mode="QUICK", model=None, task_id=None: {
            "goal": "获取官方许可公报",
            "keywords_en": ["Official Export Control Regulation"],
            "keywords_zh": [],
            "keywords_local": [],
            "max_queries": 1,
            "max_pages": 2,
            "budget": 1.0,
            "source": "RULE",
            "credits": 0.0,
        },
    )

    # 5a) 全部命中页面抓取/处理失败（new_articles == 0 且 failed_steps 非空）-> 必须标 FAILED 而非 COMPLETED
    def _all_fail_process(*, task_id, event_id, result, **kwargs):
        observed_hits.append(dict(result))
        st = P.Steps()
        st.add("03_PAGE_FETCHED", "FAILED", "HTTP 503 upstream unavailable")
        return {"ok": False, "steps": st, "article_id": None, "credits": 0.0}

    monkeypatch.setattr(P, "process_material", _all_fail_process)
    tid_fail = L.create_task(event_id=eid, mode="QUICK", question="全部抓取失败测试")["task_id"]
    res_fail = L.run_task(tid_fail)
    assert res_fail["status"] == T.FAILED
    assert res_fail["partial_failure"] is True
    assert len(res_fail["failed_steps"]) >= 2
    # 验证 §7.8：published_at / date_confidence / extra 完整透传给 process_material
    assert observed_hits[0]["published_at"] in ("2026-11-15", "2026-11-16")
    assert observed_hits[0]["date_confidence"] in ("HIGH", "MEDIUM")
    assert isinstance(observed_hits[0]["extra"], dict) and observed_hits[0]["extra"]

    # 5b) 部分成功 + 部分失败 -> COMPLETED 且 partial_failure=True, failed_steps 非空
    call_idx = {"n": 0}

    def _partial_process(*, task_id, event_id, result, **kwargs):
        call_idx["n"] += 1
        st = P.Steps()
        if call_idx["n"] == 1:
            st.add("03_PAGE_FETCHED", "OK", "ok")
            st.add("15_TIMELINE", "FAILED", "timeline write conflict")
            with session_scope() as s:
                a = Article(
                    original_url=result["url"] + "?ok=1",
                    canonical_url=result["url"] + "?ok=1",
                    original_title=result["title"],
                    clean_content="Valid official content " * 20,
                    extraction_status="ok",
                    processing_status="NEW",
                )
                s.add(a)
                s.flush()
                aid = a.article_id
            return {
                "ok": True, "steps": st, "article_id": aid, "duplicate": False,
                "evidence_id": "ED_OK", "evidence_class": "NEW_FACT_EVIDENCE",
                "effective": True, "credits": 0.0, "new_facts": 1, "new_fact_items": ["fact"],
            }
        st.add("03_PAGE_FETCHED", "FAILED", "timeout on second page")
        return {"ok": False, "steps": st, "article_id": None, "credits": 0.0}

    monkeypatch.setattr(P, "process_material", _partial_process)
    tid_part = L.create_task(event_id=eid, mode="QUICK", question="部分失败测试")["task_id"]
    res_part = L.run_task(tid_part)
    assert res_part["status"] == T.COMPLETED
    assert res_part["new_articles"] == 1
    assert res_part["partial_failure"] is True
    assert len(res_part["failed_steps"]) >= 2


def test_effective_new_info_cjk_search_fast_health_and_path_security(client):
    # ---- 1) effective_new_info 严格口径 + 任务/缺口 event_title 富化
    eid = _mk_event("台积电欧洲晶圆厂进展")
    tid = L.create_task(event_id=eid, mode="QUICK", question="核实晶圆厂动工时间")["task_id"]

    with session_scope() as s:
        a1 = Article(
            original_url="https://example.org/dup-1",
            canonical_url="https://example.org/dup-1",
            original_title="Duplicate Material",
            clean_content="Duplicate content " * 15,
            extraction_status="ok",
        )
        a2 = Article(
            original_url="https://example.org/rel-2",
            canonical_url="https://example.org/rel-2",
            original_title="Related Material",
            clean_content="Verified factory construction began in June. " + "Related content " * 15,
            extraction_status="ok",
        )
        s.add_all([a1, a2])
        s.flush()
        aid1, aid2 = a1.article_id, a2.article_id
        # 即使 new_articles > 0，且有 DUPLICATE / RELATED / HISTORICAL / 被降级的 final_evidence_class，
        # effective_new_info 仍必须为 False！
        s.add_all([
            EvidenceDiscovery(
                task_id=tid, article_id=aid1, event_id=eid,
                discovery_type="DUPLICATE_EVIDENCE",
                evidence_class="DUPLICATE_EVIDENCE",
                final_evidence_class="DUPLICATE_EVIDENCE",
            ),
            EvidenceDiscovery(
                task_id=tid, article_id=aid2, event_id=eid,
                discovery_type="NEW_EVIDENCE",
                evidence_class="NEW_FACT_EVIDENCE",
                final_evidence_class="RELATED_MATERIAL",  # 引文校验未通过被降级
            ),
        ])
    con = raw_connect()
    try:
        con.execute("UPDATE search_tasks SET new_articles = 2 WHERE task_id = ?", (tid,))
        con.commit()
    finally:
        con.close()

    detail1 = client.get(f"/api/v1/research/tasks/{tid}").json()
    assert detail1["effective_new_info"] is False
    assert detail1["event_title"] == "台积电欧洲晶圆厂进展"
    assert "budget" in detail1 and detail1["budget"]["task_id"] == tid

    gaps_resp = client.get("/api/v1/research/gaps", params={"event_id": eid}).json()
    assert gaps_resp["items"] and gaps_resp["items"][0]["event_title"] == "台积电欧洲晶圆厂进展"

    # 写入真实 NEW_FACT_EVIDENCE 后，effective_new_info 变为 True
    with session_scope() as s:
        s.add(EvidenceDiscovery(
            task_id=tid, article_id=aid2, event_id=eid,
            discovery_type="NEW_FACT_EVIDENCE",
            evidence_class="NEW_FACT_EVIDENCE",
            final_evidence_class="NEW_FACT_EVIDENCE",
            quote_verified=True,
            raw_quote="Verified factory construction began in June.",
        ))
    detail2 = client.get(f"/api/v1/research/tasks/{tid}").json()
    assert detail2["effective_new_info"] is True

    # ---- 2) 2 字中文词（"欧盟"）正文命中 + 多词 AND（"欧盟 芯片"）检索
    with session_scope() as s:
        if not s.get(Publisher, "Pcjk001"):
            s.add(Publisher(pub_id="Pcjk001", name="CJK Test Pub", domain="科技"))
        a_eu_only = Article(
            pub_id="Pcjk001",
            original_url="https://example.org/cjk-eu-only-" + uuid.uuid4().hex[:8],
            canonical_url="https://example.org/cjk-eu-only-" + uuid.uuid4().hex[:8],
            original_title="グリーンエネルギー政策報告",
            title_zh="年度绿色能源转型报告",
            summary_zh="聚焦风电与电网投资。",
            clean_content="本报告第三章讨论了欧盟在可再生能源并网方面的财政拨款机制。",
            extraction_status="ok",
            processing_status="NEW",
        )
        a_eu_chip = Article(
            pub_id="Pcjk001",
            original_url="https://example.org/cjk-eu-chip-" + uuid.uuid4().hex[:8],
            canonical_url="https://example.org/cjk-eu-chip-" + uuid.uuid4().hex[:8],
            original_title="European Semiconductor Act Review",
            title_zh="欧洲数字主权观察",
            summary_zh="涉及跨国制造补贴。",
            clean_content="最新文件显示欧盟正在评估新一代车规级芯片供应链韧性与算力中心布局。",
            extraction_status="ok",
            processing_status="NEW",
        )
        s.add_all([a_eu_only, a_eu_chip])
        s.flush()
        id_eu_only, id_eu_chip = a_eu_only.article_id, a_eu_chip.article_id

    r_eu = client.get("/api/v1/articles", params={"q": "欧盟", "size": 50})
    assert r_eu.status_code == 200
    eu_ids = {it["article_id"] for it in r_eu.json()["items"]}
    assert id_eu_only in eu_ids and id_eu_chip in eu_ids

    r_and = client.get("/api/v1/articles", params={"q": "欧盟 芯片", "size": 50})
    assert r_and.status_code == 200
    and_ids = {it["article_id"] for it in r_and.json()["items"]}
    assert id_eu_chip in and_ids
    assert id_eu_only not in and_ids

    r_search_and = client.get("/api/v1/search", params={"q": "欧盟 芯片"})
    assert r_search_and.status_code == 200
    s_and_ids = {it["article_id"] for it in r_search_and.json()["items"]}
    assert id_eu_chip in s_and_ids and id_eu_only not in s_and_ids

    # ---- 3) /api/v1/health 极速响应（<100ms）与完整契约字段
    client.get("/api/v1/health")  # 预热连接
    t0 = time.perf_counter()
    rh = client.get("/api/v1/health")
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    assert rh.status_code == 200
    assert elapsed_ms < 100.0, f"/health 耗时过长: {elapsed_ms:.2f}ms"
    hb = rh.json()
    assert set(hb.keys()) >= {"status", "version", "time", "db", "counts", "ai", "scheduler"}
    assert hb["status"] == "ok" and hb["db"]["integrity"] == "ok"

    # /api/v1/events/system/health 使用真实剩余额度而非硬编码 999.0
    reh = client.get("/api/v1/events/system/health")
    assert reh.status_code == 200
    assert reh.json()["credits_left"] != 999.0

    # ---- 4) /backup 与 /exports/articles 路径穿越防护（必须返回 400）
    rb_evil = client.post("/api/v1/backup", params={"target": "../../evil.db"})
    assert rb_evil.status_code == 400
    assert rb_evil.json()["detail"]["code"] == "INVALID_BACKUP_PATH"

    re_evil1 = client.post("/api/v1/exports/articles", json={"out_dir": "../../backend"})
    assert re_evil1.status_code == 400
    assert re_evil1.json()["detail"]["code"] == "INVALID_EXPORT_DIR"

    re_evil2 = client.post("/api/v1/exports/articles", json={"out_dir": "/etc"})
    assert re_evil2.status_code == 400
    assert re_evil2.json()["detail"]["code"] == "INVALID_EXPORT_DIR"
