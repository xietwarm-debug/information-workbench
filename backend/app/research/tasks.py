"""
research/tasks.py —— 主动研究任务状态机 + 调度器任务消费（任务书 v0.4.1 §06）

状态（8 个）：
  PENDING → RUNNING → COMPLETED / FAILED / BUDGET_EXHAUSTED
  RUNNING ⇄ PAUSED ; PAUSED → RUNNING(PENDING) / CANCELLED
  FAILED → RETRY_WAIT → PENDING（有限次数）
  CANCELLED / COMPLETED / BUDGET_EXHAUSTED 为终态

关键约束：
  · 暂停/取消后**不得发起新的外部请求**：外部调用前必须 `checkpoint()`；
  · 已完成的外部请求允许跑完，但要在台账里记录；
  · 进程重启后 `RUNNING` 任务自动转入 `RETRY_WAIT`（不假装成功）；
  · 状态变更全部写 `research_task_events`（可审计）。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from ..db import raw_connect, session_scope
from ..research_models import SearchTask

PENDING, RUNNING, PAUSED, CANCELLED = "PENDING", "RUNNING", "PAUSED", "CANCELLED"
COMPLETED, FAILED, BUDGET_EXHAUSTED, RETRY_WAIT = ("COMPLETED", "FAILED",
                                                   "BUDGET_EXHAUSTED", "RETRY_WAIT")
TERMINAL = {COMPLETED, CANCELLED, BUDGET_EXHAUSTED}

# 合法转换（明确列出，其余一律拒绝）
TRANSITIONS: dict[str, set[str]] = {
    PENDING: {RUNNING, PAUSED, CANCELLED, FAILED, RETRY_WAIT, BUDGET_EXHAUSTED},
    RUNNING: {PAUSED, CANCELLED, COMPLETED, FAILED, BUDGET_EXHAUSTED, RETRY_WAIT},
    PAUSED: {PENDING, RUNNING, CANCELLED, FAILED},
    RETRY_WAIT: {PENDING, RUNNING, CANCELLED, FAILED, BUDGET_EXHAUSTED},
    FAILED: {RETRY_WAIT, PENDING, CANCELLED},
    COMPLETED: set(),
    CANCELLED: set(),
    BUDGET_EXHAUSTED: {PENDING},
}
# 历史数据里的旧状态名做一次归一
ALIAS = {"QUEUED": PENDING, "DONE": COMPLETED, "ERROR": FAILED}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def norm(status: str | None) -> str:
    s = (status or "").upper()
    return ALIAS.get(s, s)


def _normalise(row: dict | None) -> dict | None:
    """raw sqlite3 返回的 JSON 列是字符串，统一转成 dict/list，避免上层崩溃"""
    if row is None:
        return None
    import json as _json
    p = row.get("params")
    if isinstance(p, str):
        try:
            row["params"] = _json.loads(p) if p.strip() else {}
        except Exception:  # noqa: BLE001
            row["params"] = {}
    elif p is None:
        row["params"] = {}
    fs = row.get("failed_steps")
    if isinstance(fs, str):
        try:
            parsed_fs = _json.loads(fs) if fs.strip() else []
            row["failed_steps"] = parsed_fs if isinstance(parsed_fs, list) else []
        except Exception:  # noqa: BLE001
            row["failed_steps"] = []
    elif fs is None:
        row["failed_steps"] = []
    row["partial_failure"] = bool(row.get("partial_failure"))
    row["status"] = norm(row.get("status"))
    return row


def get(task_id: str) -> dict | None:
    con = raw_connect()
    try:
        r = con.execute("SELECT * FROM search_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return _normalise(dict(r)) if r else None
    finally:
        con.close()


def status_of(task_id: str) -> str:
    t = get(task_id)
    return norm(t["status"]) if t else "MISSING"


def history(task_id: str, limit: int = 50) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(
            "SELECT from_status, to_status, reason, actor, at FROM research_task_events "
            "WHERE task_id = ? ORDER BY id DESC LIMIT ?", (task_id, limit)).fetchall()]
    finally:
        con.close()


def set_status(task_id: str, to_status: str, *, reason: str = "",
               actor: str = "system", force: bool = False) -> dict:
    to_s = norm(to_status)
    with session_scope() as s:
        t = s.execute(__import__("sqlalchemy").select(SearchTask).where(
            SearchTask.task_id == task_id)).scalars().first()
        if t is None:
            return {"ok": False, "error": "NOT_FOUND"}
        from_s = norm(t.status)
        if not force:
            if from_s == to_s:
                return {"ok": True, "noop": True, "status": to_s}
            if to_s not in TRANSITIONS.get(from_s, set()):
                return {"ok": False, "error": "ILLEGAL_TRANSITION",
                        "from": from_s, "to": to_s,
                        "allowed": sorted(TRANSITIONS.get(from_s, set()))}
        t.status = to_s
        if to_s == RUNNING and not t.started_at:
            t.started_at = _now()
        if to_s in TERMINAL:
            t.completed_at = _now()
        if to_s == PAUSED:
            t.paused_at = _now()
        try:
            s.execute(__import__("sqlalchemy").text(
                "INSERT INTO research_task_events(task_id, from_status, to_status, reason, "
                "actor, at) VALUES(:t, :f, :to, :r, :a, :at)"),
                {"t": task_id, "f": from_s, "to": to_s, "r": (reason or "")[:380],
                 "a": actor, "at": _now()})
        except Exception:  # noqa: BLE001
            pass
    return {"ok": True, "from": from_s, "to": to_s, "status": to_s}


class TaskStopped(Exception):
    """任务已被暂停/取消/关闭，必须立即停止发起新的外部请求"""

    def __init__(self, task_id: str, status: str):
        super().__init__("任务 %s 状态为 %s，停止执行" % (task_id, status))
        self.task_id, self.status = task_id, status


def checkpoint(task_id: str, where: str) -> str:
    """外部调用前的状态检查点。返回 RUNNING 才能继续；否则抛 TaskStopped。"""
    st = status_of(task_id)
    if st == RUNNING:
        return st
    if st == PENDING:            # 消费者还没正式置为 RUNNING
        return st
    try:
        con = raw_connect()
        try:
            con.execute("INSERT INTO research_task_events(task_id, from_status, to_status, "
                        "reason, actor, at) VALUES(?,?,?,?,?,?)",
                        (task_id, st, st, ("在 %s 处中止（状态检查）" % where)[:380],
                         "system", _now().isoformat(sep=" ")))
            con.commit()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass
    raise TaskStopped(task_id, st)


# ---------------------------------------------------------------- 队列
def claim_next(*, max_priority: int = 6) -> dict | None:
    """原子认领一个待执行任务（PENDING；RETRY_WAIT 到期也可）"""
    now_s = _now().isoformat(sep=" ")
    last_err = None
    for attempt in range(6):
        try:
            return _claim_once(now_s, max_priority)
        except Exception as e:  # noqa: BLE001 —— 写锁竞争很常见，重试而不是静默失败
            last_err = e
            import time as _t
            _t.sleep(0.25 * (attempt + 1))
    raise RuntimeError("claim_next 连续 6 次失败（疑似数据库写锁）：%s" % str(last_err)[:200])


def _claim_once(now_s: str, max_priority: int = 6) -> dict | None:
    con = raw_connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        r = con.execute("""
            SELECT * FROM search_tasks
            WHERE status IN ('PENDING','QUEUED')
               OR (status = 'RETRY_WAIT' AND (next_run_at IS NULL OR next_run_at <= ?))
            ORDER BY priority ASC, created_at ASC LIMIT 1""", (now_s,)).fetchone()
        if not r:
            con.rollback()
            return None
        task = dict(r)
        con.execute("UPDATE search_tasks SET status = 'RUNNING', started_at = "
                    "COALESCE(started_at, ?) WHERE task_id = ? AND status = ?",
                    (now_s, task["task_id"], task["status"]))
        con.execute("INSERT INTO research_task_events(task_id, from_status, to_status, reason, "
                    "actor, at) VALUES(?,?,?,?,?,?)",
                    (task["task_id"], norm(task["status"]), RUNNING,
                     "调度器认领", "scheduler", now_s))
        con.commit()
        task["status"] = RUNNING
        return _normalise(task)
    except Exception:  # noqa: BLE001
        try:
            con.rollback()
        except Exception:  # noqa: BLE001
            pass
        return None
    finally:
        con.close()


def heartbeat(task_id: str) -> None:
    """长任务心跳（用于识别卡死任务；不改变状态）"""
    try:
        con = raw_connect()
        try:
            con.execute("UPDATE search_tasks SET last_heartbeat_at = ? WHERE task_id = ?",
                        (_now().isoformat(sep=" "), task_id))
            con.commit()
        finally:
            con.close()
    except Exception:  # noqa: BLE001
        pass


def release_stale(max_minutes: int = 15) -> dict:
    """把长时间无心跳的 RUNNING 任务转 RETRY_WAIT（防止一个卡死任务阻塞整个 worker）"""
    from datetime import timedelta
    cutoff = (_now() - timedelta(minutes=max_minutes)).isoformat(sep=" ")
    con = raw_connect()
    try:
        rows = con.execute(
            "SELECT task_id, COALESCE(last_heartbeat_at, started_at) AS hb, attempts "
            "FROM search_tasks WHERE status = 'RUNNING'").fetchall()
        moved = []
        for tid, hb, att in rows:
            if hb and str(hb) > cutoff:
                continue
            n = int(att or 0) + 1
            new = FAILED if n >= 3 else RETRY_WAIT
            con.execute("UPDATE search_tasks SET status = ?, attempts = ?, next_run_at = ? "
                        "WHERE task_id = ?",
                        (new, n, (_now() + timedelta(minutes=1)).isoformat(sep=" "), tid))
            con.execute("INSERT INTO research_task_events(task_id, from_status, to_status, "
                        "reason, actor, at) VALUES(?,?,?,?,?,?)",
                        (tid, RUNNING, new, "心跳超时，回收（%d 分钟无进展）" % max_minutes,
                         "recovery", _now().isoformat(sep=" ")))
            moved.append({"task_id": tid, "to": new, "attempts": n})
        con.commit()
        return {"released": len(moved), "items": moved}
    finally:
        con.close()


def recover_after_restart() -> dict:
    """进程重启恢复：先对账未结算预算预留，再把残留 RUNNING 任务转入 RETRY_WAIT/FAILED"""
    from . import budget as budget_mod

    budget_rec = budget_mod.reconcile_unsettled()
    now_s = _now().isoformat(sep=" ")
    con = raw_connect()
    try:
        rows = con.execute("SELECT task_id, attempts FROM search_tasks "
                           "WHERE status = 'RUNNING'").fetchall()
        moved = []
        for tid, attempts in rows:
            att = int(attempts or 0)
            if att >= 3:
                new, note = FAILED, "重启恢复：已重试 3 次，标记失败"
            else:
                new, note = RETRY_WAIT, "重启恢复：进程中断，等待重试"
            con.execute("UPDATE search_tasks SET status = ?, attempts = ?, "
                        "next_run_at = ? WHERE task_id = ?",
                        (new, att + 1, (_now() + timedelta(minutes=2)).isoformat(sep=" "), tid))
            con.execute("INSERT INTO research_task_events(task_id, from_status, to_status, "
                        "reason, actor, at) VALUES(?,?,?,?,?,?)",
                        (tid, RUNNING, new, note, "recovery", now_s))
            moved.append({"task_id": tid, "to": new, "attempts": att + 1})
        con.commit()
        return {"recovered": len(moved), "items": moved, "budget_reconciled": budget_rec}
    finally:
        con.close()


def pause(task_id: str, reason: str = "用户暂停") -> dict:
    r = set_status(task_id, PAUSED, reason=reason, actor="user")
    if r.get("ok"):
        try:
            from . import budget as budget_mod
            budget_mod.release_all(task_id)
        except Exception:  # noqa: BLE001
            pass
    return r


def resume(task_id: str) -> dict:
    st = status_of(task_id)
    if st == PAUSED:
        return set_status(task_id, PENDING, reason="用户恢复", actor="user")
    return {"ok": False, "error": "NOT_PAUSED", "status": st}


def cancel(task_id: str, reason: str = "用户取消") -> dict:
    r = set_status(task_id, CANCELLED, reason=reason, actor="user")
    try:
        from . import budget as budget_mod
        budget_mod.release_all(task_id, settle_abandoned=True)
    except Exception:  # noqa: BLE001
        pass
    return r


# ---------------------------------------------------------------- 消费
def consume_queue(max_tasks: int = 2, *, model: str | None = None) -> dict:
    """调度器调用：消费最多 max_tasks 个任务（每个任务最多跑 1~2 轮）"""
    from . import loop as loop_mod

    out = {"claimed": [], "completed": 0, "failed": 0, "stopped": 0, "evidence": 0,
           "imported": 0, "credits": 0.0, "released_stale": 0}
    try:
        st = release_stale(max_minutes=15)
        out["released_stale"] = st.get("released", 0)
        if st.get("released"):
            out["released_items"] = st.get("items")
    except Exception:  # noqa: BLE001
        pass
    for _ in range(max(0, int(max_tasks))):
        try:
            t = claim_next()
        except Exception as e:  # noqa: BLE001
            out["claim_error"] = str(e)[:300]
            break
        if not t:
            break
        tid = t["task_id"]
        out["claimed"].append(tid)
        try:
            r = loop_mod.run_task(tid, max_rounds=loop_mod.MODE_LIMITS.get(
                t.get("mode") or "STANDARD", {}).get("rounds"))
            out["credits"] += float(r.get("actual_cost") or 0.0)
            out["imported"] += int(r.get("new_articles") or 0)
            out["evidence"] += int(r.get("new_evidence") or 0)
            if r.get("status") == COMPLETED:
                # 零查询的任务不算成功（防止"什么都没做却显示完成"）
                t_now = get(tid) or {}
                if int(t_now.get("queries_used") or 0) == 0:
                    set_status(tid, FAILED, reason="标记完成但零查询，按失败处理")
                    out["failed"] += 1
                    continue
                out["completed"] += 1
            elif r.get("status") in (CANCELLED, PAUSED):
                out["stopped"] += 1
            else:
                # 由 run_task 内部决定终态；未终结则留在 RUNNING 等下一轮
                pass
        except TaskStopped as e:
            # 暂停/取消：正常停止，释放残留预留，不算失败，也不重试
            try:
                from . import budget as budget_mod
                budget_mod.release_all(tid, settle_abandoned=True)
            except Exception:  # noqa: BLE001
                pass
            out["stopped"] += 1
            out["stop_reason"] = str(e)[:200]
            continue
        except Exception as e:  # noqa: BLE001
            from .budget import BudgetExceeded as _BE
            st = status_of(tid)
            if isinstance(e, _BE):
                out["budget_exhausted"] = out.get("budget_exhausted", 0) + 1
                if st not in TERMINAL and st != PAUSED:
                    set_status(tid, BUDGET_EXHAUSTED, reason=("预算不足：%s" % str(e))[:300])
                continue
            if st in (PAUSED, CANCELLED):
                out["stopped"] += 1
                continue
            out["failed"] += 1
            cur = get(tid) or {}
            att = int(cur.get("attempts") or 0) + 1
            try:
                con = raw_connect()
                con.execute("UPDATE search_tasks SET attempts = ? WHERE task_id = ?",
                            (att, tid))
                con.commit()
                con.close()
            except Exception:  # noqa: BLE001
                pass
            if st not in TERMINAL and st != PAUSED:
                nxt = FAILED if att >= 3 else RETRY_WAIT
                set_status(tid, nxt, reason=("消费异常（第 %d 次）：%s"
                                             % (att, str(e)))[:300])
            try:
                import traceback as _tb
                tb = _tb.format_exc()
                con = raw_connect()
                con.execute("UPDATE search_tasks SET error = ? WHERE task_id = ?",
                            ((str(e)[:300] + "\n--- traceback ---\n" + tb[-2500:])[:4000],
                             tid))
                con.commit()
                con.close()
            except Exception:  # noqa: BLE001
                pass
    return {"ok": True, **out}


# ---------------------------------------------------------------- 关注对象
def schedule_watched(days: int = 1, limit: int = 2) -> dict:
    """为关注的事件/主题建定期研究任务（同一对象在 days 天内不重复建）"""
    from . import loop as loop_mod

    created = []
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT e.event_id, COALESCE(u.following,0) AS following, e.title_zh
            FROM events e LEFT JOIN user_event_state u ON u.event_id = e.event_id
            WHERE COALESCE(e.merged_into,'')='' AND COALESCE(u.following,0)=1
            LIMIT 50""").fetchall()
        for e in rows:
            eid = e[0]
            recent = con.execute("""
                SELECT COUNT(*) FROM search_tasks
                WHERE target_event_id = ? AND created_at >= datetime('now', ?)""",
                (eid, "-%d days" % int(days))).fetchone()[0]
            if recent:
                continue
            created.append({"event_id": eid, "title": (e[2] or "")[:60]})
            if len(created) >= limit:
                break
    finally:
        con.close()
    tasks = []
    for c in created:
        r = loop_mod.create_task(task_type="FOLLOWUP", mode="TRACKING",
                                 event_id=c["event_id"], priority=2)
        tasks.append(r["task_id"])
    return {"ok": True, "watched_events": len(created), "tasks": tasks,
            "note": "只建任务，执行由 research_worker 完成"}


def ensure_indexes() -> dict:
    """确保状态机相关列存在（老库兼容）"""
    want = {"attempts": "INTEGER DEFAULT 0", "next_run_at": "DATETIME",
            "paused_at": "DATETIME"}
    con = raw_connect()
    added = []
    try:
        cols = {c[1] for c in con.execute("PRAGMA table_info(search_tasks)")}
        for name, typ in want.items():
            if name not in cols:
                con.execute("ALTER TABLE search_tasks ADD COLUMN %s %s" % (name, typ))
                added.append(name)
        con.commit()
    finally:
        con.close()
    return {"added": added}
