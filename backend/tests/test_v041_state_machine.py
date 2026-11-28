"""
test_v041_state_machine.py —— v0.4.1 任务状态机真实测试（真 SQLite，不用 mock）

为什么不用 mock：
  这一层的 bug 几乎全部来自"SQL 与事务的真实行为"（法外状态转换、并发重复认领、
  事件没落库、暂停后还在发请求），mock 掉数据库只能测到 Python 分支写对了没有，
  测不到真正会出事的地方。所以这里一律读写真 SQLite（conftest 给的是临时库，
  `IW_DB_PATH` 指向 tmp，绝不碰 data/runtime/workbench.db）。

覆盖范围（任务书 v0.4.1 §06 状态机）：
  1. 8 状态矩阵：合法/非法转换（含 64 组全矩阵 + 10 组带名字的关键用例）
  2. checkpoint()：RUNNING 放行；PAUSED/CANCELLED/COMPLETED 抛 TaskStopped
  3. claim_next() 原子性：5 线程并发只认领一次
  4. recover_after_restart()：RUNNING → RETRY_WAIT；attempts≥3 → FAILED
  5. 暂停后 run_round 立刻返回 TASK_PAUSED，且不写 budget_ledger（不发外部请求）
  6. 取消后 run_round 返回 TASK_CLOSED
  7. 所有状态变更都写进 research_task_events

运行：
    cd backend; python -X utf8 -m pytest tests/test_v041_state_machine.py -q
"""
from __future__ import annotations

import threading
import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db import raw_connect
from app.research import tasks as T

# 8 个状态（与 tasks.py 的常量一一对应；用常量本身做断言，避免拼写错误被掩盖）
ALL_STATES = [T.PENDING, T.RUNNING, T.PAUSED, T.CANCELLED,
              T.COMPLETED, T.FAILED, T.BUDGET_EXHAUSTED, T.RETRY_WAIT]

# research_task_events / budget_ledger 只存在于 Alembic 迁移（0008_v041），
# 没有对应的 ORM 模型，所以 create_all 不会建；这里按迁移里的 DDL 建（真表，不是 mock）
V041_DDL = (
    """CREATE TABLE IF NOT EXISTS research_task_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id VARCHAR(32) NOT NULL,
        from_status VARCHAR(24),
        to_status VARCHAR(24) NOT NULL,
        reason VARCHAR(400),
        actor VARCHAR(24),
        at DATETIME NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS budget_ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        task_id VARCHAR(32),
        kind VARCHAR(24) NOT NULL,
        provider VARCHAR(40),
        estimated FLOAT DEFAULT 0.0,
        reserved FLOAT DEFAULT 0.0,
        actual FLOAT DEFAULT 0.0,
        released FLOAT DEFAULT 0.0,
        confirmed BOOLEAN DEFAULT 0,
        ok BOOLEAN DEFAULT 1,
        detail VARCHAR(400),
        at DATETIME NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_rte_task ON research_task_events(task_id)",
    "CREATE INDEX IF NOT EXISTS ix_bl_task ON budget_ledger(task_id)",
)


# ---------------------------------------------------------------- 基础设施
def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ensure_v041_tables() -> None:
    con = raw_connect()
    try:
        for ddl in V041_DDL:
            con.execute(ddl)
        con.commit()
    finally:
        con.close()


def _rows(sql: str, params: tuple = ()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _one(sql: str, params: tuple = ()):
    con = raw_connect()
    try:
        r = con.execute(sql, params).fetchone()
        return None if r is None else r[0]
    finally:
        con.close()


def _mk_task(status: str = T.PENDING, *, attempts: int = 0,
             started_at: datetime | None = None, priority: int = 1,
             mode: str = "STANDARD", budget_limit: float = 5.0,
             max_iterations: int = 3, current_iteration: int = 0,
             next_run_at: datetime | None = None) -> str:
    """直接插一行任务（不做状态转换，用于把测试对象放到指定初始状态）

    时间列按库里真实的存储形态写成 ISO 文本（sqlite3 的默认 datetime adapter
    在 3.12 已弃用，写文本同时也更贴近线上数据）。
    """
    tid = "RT" + uuid.uuid4().hex[:16]
    created = (_now() - timedelta(minutes=10)).isoformat(sep=" ")
    con = raw_connect()
    try:
        con.execute(
            "INSERT INTO search_tasks(task_id, task_type, mode, question, priority, status, "
            "budget_limit, actual_cost, max_iterations, current_iteration, queries_used, "
            "pages_fetched, new_articles, new_evidence, gaps_resolved, attempts, "
            "created_at, started_at, next_run_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (tid, "GAP_FILL", mode, "状态机测试任务", priority, status,
             budget_limit, 0.0, max_iterations, current_iteration, 0, 0, 0, 0, 0,
             attempts, created,
             started_at.isoformat(sep=" ") if started_at else None,
             next_run_at.isoformat(sep=" ") if next_run_at else None))
        con.commit()
    finally:
        con.close()
    return tid


def _events(task_id: str) -> list[dict]:
    return _rows("SELECT from_status, to_status, reason, actor, at FROM research_task_events "
                 "WHERE task_id = ? ORDER BY id", (task_id,))


def _ledger_count() -> int:
    return int(_one("SELECT COUNT(*) FROM budget_ledger") or 0)


@pytest.fixture(scope="module", autouse=True)
def _v041_schema(db):
    """依赖 conftest 的 db fixture（会话级临时库 + create_all），再补 v0.4.1 的两张表"""
    _ensure_v041_tables()
    yield


@pytest.fixture(autouse=True)
def _clean_state():
    """每条用例前后清空，保证互不干扰（临时库，不会碰到真实数据）"""
    _ensure_v041_tables()

    def wipe() -> None:
        con = raw_connect()
        try:
            for tbl in ("research_task_events", "budget_ledger", "search_tasks",
                        "search_results", "search_queries", "search_plans"):
                con.execute("DELETE FROM %s" % tbl)
            con.commit()
        finally:
            con.close()

    wipe()
    yield
    wipe()


# ================================================================ 1 状态矩阵
@pytest.mark.parametrize("frm,to", [(f, t) for f in ALL_STATES for t in ALL_STATES])
def test_full_transition_matrix(frm: str, to: str) -> None:
    """8×8 全矩阵：合法就转、非法就拒，且事件表与数据库状态都要对得上"""
    tid = _mk_task(frm)
    r = T.set_status(tid, to, reason="matrix %s->%s" % (frm, to))

    if frm == to:
        # 自己转自己：幂等 noop，不改库、不写事件（否则审计日志会被噪音淹没）
        assert r.get("ok") is True and r.get("noop") is True
        assert T.status_of(tid) == frm
        assert _events(tid) == []
        return

    if to in T.TRANSITIONS[frm]:
        assert r.get("ok") is True, r
        assert "error" not in r
        assert T.status_of(tid) == to
        ev = _events(tid)
        assert len(ev) == 1
        assert (ev[0]["from_status"], ev[0]["to_status"]) == (frm, to)
    else:
        assert r.get("ok") is False
        assert r["error"] == "ILLEGAL_TRANSITION"
        assert r["allowed"] == sorted(T.TRANSITIONS[frm])
        assert T.status_of(tid) == frm          # 库里的状态没动
        assert _events(tid) == []               # 非法转换不写事件


# 10 组带名字的关键用例（比矩阵更可读，出问题时报错信息直接说明业务含义）
NAMED_CASES = [
    ("PENDING→RUNNING(调度器认领)", T.PENDING, T.RUNNING, True),
    ("RUNNING→PAUSED(用户暂停)", T.RUNNING, T.PAUSED, True),
    ("PAUSED→PENDING(用户恢复)", T.PAUSED, T.PENDING, True),
    ("RUNNING→CANCELLED(用户取消)", T.RUNNING, T.CANCELLED, True),
    ("CANCELLED→RUNNING(终态不可复活)", T.CANCELLED, T.RUNNING, False),
    ("COMPLETED→RUNNING(终态不可复活)", T.COMPLETED, T.RUNNING, False),
    ("FAILED→RETRY_WAIT(失败重试)", T.FAILED, T.RETRY_WAIT, True),
    ("RUNNING→BUDGET_EXHAUSTED(预算耗尽)", T.RUNNING, T.BUDGET_EXHAUSTED, True),
    ("PAUSED→COMPLETED(暂停中不得直接完成)", T.PAUSED, T.COMPLETED, False),
    ("RETRY_WAIT→RUNNING(重试被认领)", T.RETRY_WAIT, T.RUNNING, True),
    ("BUDGET_EXHAUSTED→PENDING(加预算后可重排)", T.BUDGET_EXHAUSTED, T.PENDING, True),
    ("PENDING→RETRY_WAIT(直接延后)", T.PENDING, T.RETRY_WAIT, True),
]


@pytest.mark.parametrize("name,frm,to,ok", NAMED_CASES,
                         ids=[c[0] for c in NAMED_CASES])
def test_named_transitions(name: str, frm: str, to: str, ok: bool) -> None:
    tid = _mk_task(frm)
    r = T.set_status(tid, to, reason=name)
    if ok:
        assert r.get("ok") is True, "%s 应该是合法的，实际 %s" % (name, r)
        assert T.status_of(tid) == to
        ev = _events(tid)
        assert len(ev) == 1 and ev[0]["from_status"] == frm and ev[0]["to_status"] == to
        assert ev[0]["reason"] == name
        assert ev[0]["actor"] == "system"
    else:
        assert r.get("ok") is False and r["error"] == "ILLEGAL_TRANSITION", \
            "%s 应该被拒绝，实际 %s" % (name, r)
        assert T.status_of(tid) == frm


def test_transition_table_covers_all_eight_states() -> None:
    """TRANSITIONS 必须覆盖全部 8 个状态；两个终态（COMPLETED/CANCELLED）不允许出边"""
    assert set(T.TRANSITIONS) == set(ALL_STATES)
    for s in ALL_STATES:
        assert T.TRANSITIONS[s] <= set(ALL_STATES), "%s 的目态里有非法状态名" % s
    assert T.TRANSITIONS[T.COMPLETED] == set()
    assert T.TRANSITIONS[T.CANCELLED] == set()
    assert T.TERMINAL == {T.COMPLETED, T.CANCELLED, T.BUDGET_EXHAUSTED}


def test_legacy_status_alias_is_normalised() -> None:
    """历史状态名 QUEUED/DONE/ERROR 归一成 PENDING/COMPLETED/FAILED"""
    assert T.norm("QUEUED") == T.PENDING
    assert T.norm("DONE") == T.COMPLETED
    assert T.norm("ERROR") == T.FAILED
    assert T.norm("running") == T.RUNNING
    assert T.norm(None) == ""
    # QUEUED 任务被 set_status 转 RUNNING 时，事件的 from_status 记的是归一后的名字
    tid = _mk_task("QUEUED")
    r = T.set_status(tid, T.RUNNING, reason="认领遗留 QUEUED 任务")
    assert r.get("ok") is True and r.get("from") == T.PENDING
    assert _events(tid)[0]["from_status"] == T.PENDING


def test_pause_resume_cancel_write_events_with_user_actor() -> None:
    """pause/resume/cancel 三个用户动作都要留审计事件（actor=user）"""
    tid = _mk_task(T.PENDING)
    assert T.set_status(tid, T.RUNNING, reason="开始执行")["ok"] is True

    assert T.pause(tid, "用户暂停")["ok"] is True
    assert T.status_of(tid) == T.PAUSED
    assert _one("SELECT paused_at FROM search_tasks WHERE task_id = ?", (tid,)) is not None

    assert T.resume(tid)["ok"] is True
    assert T.status_of(tid) == T.PENDING

    assert T.cancel(tid, "用户取消")["ok"] is True
    assert T.status_of(tid) == T.CANCELLED
    assert _one("SELECT completed_at FROM search_tasks WHERE task_id = ?", (tid,)) is not None

    seq = [(e["from_status"], e["to_status"], e["actor"]) for e in _events(tid)]
    assert seq == [
        (T.PENDING, T.RUNNING, "system"),
        (T.RUNNING, T.PAUSED, "user"),
        (T.PAUSED, T.PENDING, "user"),
        (T.PENDING, T.CANCELLED, "user"),
    ]
    # 终态之后不允许复活
    assert T.set_status(tid, T.RUNNING)["error"] == "ILLEGAL_TRANSITION"


# ================================================================ 2 checkpoint
def test_checkpoint_returns_when_running() -> None:
    tid = _mk_task(T.RUNNING, started_at=_now())
    assert T.checkpoint(tid, "before_search") == T.RUNNING
    assert _events(tid) == []              # 正常放行不留中止事件


def test_checkpoint_returns_when_pending() -> None:
    """PENDING 是"已认领但还没正式置 RUNNING"的窗口，不应在这里打断"""
    tid = _mk_task(T.PENDING)
    assert T.checkpoint(tid, "before_plan") == T.PENDING


@pytest.mark.parametrize("status", [T.PAUSED, T.CANCELLED, T.COMPLETED,
                                    T.BUDGET_EXHAUSTED, T.FAILED])
def test_checkpoint_raises_task_stopped(status: str) -> None:
    """暂停/取消/终态：外部调用前必须抛 TaskStopped（否则会继续发请求烧钱）"""
    tid = _mk_task(status)
    with pytest.raises(T.TaskStopped) as ei:
        T.checkpoint(tid, "before_paid_call")
    assert ei.value.task_id == tid
    assert ei.value.status == status
    ev = _events(tid)
    assert len(ev) == 1
    assert ev[0]["from_status"] == status and ev[0]["to_status"] == status
    assert "before_paid_call" in ev[0]["reason"]


def test_checkpoint_raises_for_missing_task() -> None:
    with pytest.raises(T.TaskStopped) as ei:
        T.checkpoint("RT_missing_task", "before_search")
    assert ei.value.status == "MISSING"


# ================================================================ 3 claim_next
def test_claim_next_is_atomic_under_concurrency() -> None:
    """5 个线程同时抢：3 个待跑任务只能各自被认领一次，不允许出现双认领"""
    tids = [_mk_task(T.PENDING, priority=1) for _ in range(3)]
    claimed: list[str] = []
    errors: list[str] = []
    lock = threading.Lock()
    start = threading.Barrier(5)

    def worker() -> None:
        try:
            start.wait(timeout=10)
            got = T.claim_next()
        except Exception as e:  # noqa: BLE001
            with lock:
                errors.append(repr(e))
            return
        with lock:
            if got:
                claimed.append(got["task_id"])

    threads = [threading.Thread(target=worker) for _ in range(5)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    assert not errors, errors

    assert len(claimed) == len(set(claimed)), "同一任务被认领了多次：%s" % claimed
    assert set(claimed) == set(tids), "认领结果不对：%s" % claimed
    assert len(claimed) == 3

    for tid in tids:
        assert T.status_of(tid) == T.RUNNING
        ev = _events(tid)
        assert len(ev) == 1, "任务 %s 的认领事件应只有 1 条：%s" % (tid, ev)
        assert (ev[0]["from_status"], ev[0]["to_status"]) == (T.PENDING, T.RUNNING)
        assert ev[0]["actor"] == "scheduler"
        assert _one("SELECT started_at FROM search_tasks WHERE task_id = ?", (tid,)) is not None

    # 队列空了：已经 RUNNING 的任务不能被再次认领
    assert T.claim_next() is None


def test_claim_next_respects_retry_wait_and_priority() -> None:
    future = _mk_task(T.RETRY_WAIT, next_run_at=_now() + timedelta(hours=1))
    due = _mk_task(T.RETRY_WAIT, next_run_at=_now() - timedelta(minutes=1))
    low = _mk_task(T.PENDING, priority=5)

    got = T.claim_next()
    assert got is not None
    assert got["task_id"] == due            # 到期的 RETRY_WAIT 优先于 P5 的 PENDING
    assert T.status_of(due) == T.RUNNING
    assert T.status_of(future) == T.RETRY_WAIT   # 没到期的不许动
    assert T.status_of(low) == T.PENDING


def test_claim_next_claims_legacy_queued_row() -> None:
    """遗留 QUEUED 行也要能被认领（claim_next 直接按 SQL 匹配旧状态名）"""
    tid = _mk_task("QUEUED")
    got = T.claim_next()
    assert got is not None and got["task_id"] == tid
    assert T.status_of(tid) == T.RUNNING
    ev = _events(tid)
    assert (ev[0]["from_status"], ev[0]["to_status"]) == (T.PENDING, T.RUNNING)


# ================================================================ 4 重启恢复
def test_recover_after_restart_moves_running_to_retry_wait() -> None:
    tid = _mk_task(T.RUNNING, started_at=_now() - timedelta(minutes=5), attempts=0)
    r = T.recover_after_restart()
    assert r["recovered"] == 1
    assert T.status_of(tid) == T.RETRY_WAIT
    row = _rows("SELECT attempts, next_run_at FROM search_tasks WHERE task_id = ?", (tid,))[0]
    assert row["attempts"] == 1
    assert row["next_run_at"] is not None
    ev = _events(tid)
    assert len(ev) == 1
    assert (ev[0]["from_status"], ev[0]["to_status"]) == (T.RUNNING, T.RETRY_WAIT)
    assert ev[0]["actor"] == "recovery"


def test_recover_after_restart_fails_when_attempts_exhausted() -> None:
    """已经重试 3 次还是 RUNNING（说明每次都把进程搞挂）：不许假装成功，标 FAILED"""
    tid = _mk_task(T.RUNNING, started_at=_now() - timedelta(minutes=5), attempts=3)
    r = T.recover_after_restart()
    assert r["recovered"] == 1
    assert T.status_of(tid) == T.FAILED
    row = _rows("SELECT attempts, completed_at FROM search_tasks WHERE task_id = ?", (tid,))[0]
    assert row["attempts"] == 4
    ev = _events(tid)
    assert (ev[0]["from_status"], ev[0]["to_status"]) == (T.RUNNING, T.FAILED)
    assert "重启恢复" in ev[0]["reason"]


def test_recover_after_restart_mixed_batch() -> None:
    a = _mk_task(T.RUNNING, started_at=_now() - timedelta(minutes=2), attempts=1)
    b = _mk_task(T.RUNNING, started_at=_now() - timedelta(minutes=2), attempts=3)
    c = _mk_task(T.PENDING)
    r = T.recover_after_restart()
    assert r["recovered"] == 2
    assert T.status_of(a) == T.RETRY_WAIT
    assert T.status_of(b) == T.FAILED
    assert T.status_of(c) == T.PENDING          # 没在跑的不动
    items = {i["task_id"]: i for i in r["items"]}
    assert items[a]["to"] == T.RETRY_WAIT and items[a]["attempts"] == 2
    assert items[b]["to"] == T.FAILED and items[b]["attempts"] == 4


# ================================================================ 5/6 run_round
def test_run_round_returns_task_paused_without_any_external_call(monkeypatch) -> None:
    """暂停后 run_round 必须立刻返回 TASK_PAUSED：不搜、不抓、不记账"""
    tid = _mk_task(T.PENDING)
    assert T.set_status(tid, T.RUNNING, reason="开始执行")["ok"] is True
    assert T.pause(tid, "用户暂停")["ok"] is True

    # 兜底：一旦有人真的去构造搜索路由（=准备发外部请求），立刻让用例失败
    import app.research.providers as providers

    class _Boom:
        def __init__(self, *a, **kw):
            raise AssertionError("暂停的任务不得发起外部搜索请求")

    monkeypatch.setattr(providers, "SearchRouter", _Boom, raising=True)

    from app.research import loop

    ledger_before = _ledger_count()
    results_before = int(_one("SELECT COUNT(*) FROM search_results") or 0)
    r = loop.run_round(tid)

    assert r["ok"] is False
    assert r["error"] == "TASK_PAUSED"
    assert r["status"] == T.PAUSED
    assert T.status_of(tid) == T.PAUSED                 # 没有被偷偷改成 RUNNING
    assert _ledger_count() == ledger_before, "暂停后仍然写了预算台账（说明发起了调用）"
    assert int(_one("SELECT COUNT(*) FROM search_results") or 0) == results_before
    assert int(_one("SELECT COUNT(*) FROM search_queries") or 0) == 0
    assert int(_one("SELECT COUNT(*) FROM search_plans") or 0) == 0


def test_run_round_returns_task_closed_after_cancel(monkeypatch) -> None:
    tid = _mk_task(T.PENDING)
    assert T.set_status(tid, T.RUNNING, reason="开始执行")["ok"] is True
    assert T.cancel(tid, "用户取消")["ok"] is True

    import app.research.providers as providers

    class _Boom:
        def __init__(self, *a, **kw):
            raise AssertionError("已取消的任务不得发起外部搜索请求")

    monkeypatch.setattr(providers, "SearchRouter", _Boom, raising=True)

    from app.research import loop

    ledger_before = _ledger_count()
    r = loop.run_round(tid)
    assert r["ok"] is False
    assert r["error"] == "TASK_CLOSED"
    assert r["status"] == T.CANCELLED
    assert T.status_of(tid) == T.CANCELLED
    assert _ledger_count() == ledger_before
    assert int(_one("SELECT COUNT(*) FROM search_queries") or 0) == 0


def test_run_task_stops_on_paused_and_closed() -> None:
    """run_task 的外层循环也不会绕过暂停/取消"""
    from app.research import loop

    paused = _mk_task(T.PENDING)
    assert T.set_status(paused, T.RUNNING, reason="开始")["ok"] is True
    assert T.pause(paused, "暂停")["ok"] is True
    out = loop.run_task(paused, max_rounds=1)
    assert out["status"] == T.PAUSED
    assert out["rounds"] == 0

    closed = _mk_task(T.PENDING)
    assert T.cancel(closed, "取消")["ok"] is True
    out2 = loop.run_task(closed, max_rounds=1)
    assert out2["status"] == T.CANCELLED
    assert out2["rounds"] == 0


# ================================================================ 7 事件审计
def test_every_status_change_is_audited() -> None:
    """整条生命周期走一遍，事件表必须一条不落地对上（from → to 串联）"""
    tid = _mk_task(T.PENDING)
    assert T.set_status(tid, T.RUNNING, reason="开始执行")["ok"] is True
    assert T.pause(tid, "用户暂停")["ok"] is True
    assert T.resume(tid)["ok"] is True
    assert T.set_status(tid, T.RUNNING, reason="再次执行")["ok"] is True
    assert T.set_status(tid, T.FAILED, reason="执行异常")["ok"] is True
    assert T.set_status(tid, T.RETRY_WAIT, reason="等待重试")["ok"] is True
    assert T.set_status(tid, T.PENDING, reason="重排")["ok"] is True

    ev = _events(tid)
    chain = [(e["from_status"], e["to_status"]) for e in ev]
    assert chain == [
        (T.PENDING, T.RUNNING), (T.RUNNING, T.PAUSED), (T.PAUSED, T.PENDING),
        (T.PENDING, T.RUNNING), (T.RUNNING, T.FAILED), (T.FAILED, T.RETRY_WAIT),
        (T.RETRY_WAIT, T.PENDING),
    ]
    # 时间戳单调不减 + reason 全部落库
    stamps = [e["at"] for e in ev]
    assert stamps == sorted(stamps)
    assert all(e["reason"] for e in ev)
    # history() 能按倒序读回来（前端时间线用）
    assert T.history(tid)[0]["to_status"] == T.PENDING
    assert len(T.history(tid, limit=3)) == 3


def test_set_status_rejects_unknown_task() -> None:
    r = T.set_status("RT_does_not_exist", T.RUNNING)
    assert r["ok"] is False and r["error"] == "NOT_FOUND"
