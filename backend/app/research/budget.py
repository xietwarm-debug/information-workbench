"""
research/budget.py —— 原子调用级预算控制 + 全局治理联动 + 重启对账（v0.4.2 §7.7）

核心不变量：
  1. 零竞态窗口：`_lock` 贯穿 `reserve()` 的余量检查 + `budget_ledger(settled=0)` 写入，
     以及 `settle()` 的 `SearchTask.actual_cost` SQLite 提交 + `budget_ledger(settled=1)`
     更新 + `_reserved` 释放，`remaining()` 任意时刻都不会读到“未预留也未扣费”的中间态；
  2. 幂等结算：同一 `reservation_id` 二次 `settle()` 返回 `noop=True`，绝不双扣或双释；
  3. 超支保护：当 `actual > reserved` 时，全额计入 `actual_cost`，`released = 0.0`，并在
     `detail` 标注 `overrun(+X)`；
  4. 全局 AI 治理联动：`kind == "AI"` 时同时受 `governor` 当日剩余 credit 约束；
  5. 重启恢复：`reconcile_unsettled()` 清理崩溃残留的 `settled = 0` 台账行；
  6. 诚实成本：`summarise()` 明确区分 `CONFIRMED` 与 `PARTIAL_UNCONFIRMED`。
"""
from __future__ import annotations

import sqlite3
import threading
import uuid
from datetime import datetime, timezone

from ..config import settings
from ..db import raw_connect

_lock = threading.RLock()
_reserved: dict[str, float] = {}                    # task_id -> 已预留未结算总额
_settled_rids: set[str] = set()                     # 已结算 reservation_id（进程内快速幂等）
_active_rids: dict[str, tuple[str, float]] = {}     # reservation_id -> (task_id, reserved)
_schema_ready_for: str | None = None


class BudgetExceeded(Exception):
    """预算不足，禁止发起新的付费调用"""

    def __init__(self, task_id: str, need: float, left: float):
        super().__init__("预算不足：需要 %.3f，剩余 %.3f" % (need, left))
        self.task_id, self.need, self.left = task_id, need, left


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _now_iso() -> str:
    return _now().isoformat(sep=" ")


def _ensure_ledger_schema(con: sqlite3.Connection) -> None:
    """确保测试库/旧库上的 budget_ledger 具备 reservation_id 与 settled 列"""
    global _schema_ready_for
    db_key = str(settings.db_path)
    if _schema_ready_for == db_key:
        try:
            # 快速确认表仍存在（测试可能重建表）
            cols = {c[1] for c in con.execute("PRAGMA table_info(budget_ledger)").fetchall()}
            if "reservation_id" in cols and "settled" in cols:
                return
        except sqlite3.Error:
            pass
    con.execute(
        """CREATE TABLE IF NOT EXISTS budget_ledger (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reservation_id VARCHAR(48),
            task_id VARCHAR(32),
            kind VARCHAR(24) NOT NULL,
            provider VARCHAR(40),
            estimated FLOAT DEFAULT 0.0,
            reserved FLOAT DEFAULT 0.0,
            actual FLOAT DEFAULT 0.0,
            released FLOAT DEFAULT 0.0,
            confirmed BOOLEAN DEFAULT 0,
            settled BOOLEAN DEFAULT 1,
            ok BOOLEAN DEFAULT 1,
            detail VARCHAR(400),
            at DATETIME NOT NULL
        )"""
    )
    cols = {c[1] for c in con.execute("PRAGMA table_info(budget_ledger)").fetchall()}
    if "reservation_id" not in cols:
        con.execute("ALTER TABLE budget_ledger ADD COLUMN reservation_id VARCHAR(48)")
    if "settled" not in cols:
        con.execute("ALTER TABLE budget_ledger ADD COLUMN settled BOOLEAN DEFAULT 1")
    con.execute("CREATE INDEX IF NOT EXISTS ix_bl_rsv ON budget_ledger(reservation_id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_bl_task ON budget_ledger(task_id)")
    con.commit()
    _schema_ready_for = db_key


def _task_usage_with_con(con: sqlite3.Connection, task_id: str) -> tuple[float, float]:
    r = con.execute(
        "SELECT budget_limit, actual_cost FROM search_tasks WHERE task_id = ?",
        (task_id,),
    ).fetchone()
    if not r:
        return 0.0, 0.0
    return float(r[0] or 0.0), float(r[1] or 0.0)


def _task_usage(task_id: str) -> tuple[float, float]:
    """返回 (budget_limit, 已花费)"""
    con = raw_connect()
    try:
        return _task_usage_with_con(con, task_id)
    finally:
        con.close()


def remaining(task_id: str) -> float:
    with _lock:
        limit, spent = _task_usage(task_id)
        res = _reserved.get(task_id, 0.0)
        return round(limit - spent - res, 6)


def reserve(task_id: str | None, estimated: float, kind: str, *,
            provider: str | None = None, detail: str | None = None) -> dict:
    """原子申请预算并写入 settled=0 台账行。不足抛 BudgetExceeded。"""
    est = max(0.0, float(estimated or 0.0))
    if not task_id:
        return {"ok": True, "task_id": None, "reserved": 0.0, "reservation_id": None}

    with _lock:
        con = raw_connect()
        try:
            _ensure_ledger_schema(con)
            limit, spent = _task_usage_with_con(con, task_id)
            cur_res = _reserved.get(task_id, 0.0)
            task_left = round(limit - spent - cur_res, 6)
            effective_left = task_left
            gov_note = ""

            if kind == "AI":
                try:
                    from ..analysis import governor as gov_mod
                    gov_left = gov_mod.daily_credit_remaining()
                    if gov_left is not None and gov_left < effective_left:
                        effective_left = gov_left
                        gov_note = " (global_daily_left=%.3f)" % gov_left
                except Exception:  # noqa: BLE001
                    pass

            if est > effective_left + 1e-9:
                rej_detail = ((detail or "")[:200] + " | 预算不足 left=%.3f%s"
                              % (effective_left, gov_note))[:400]
                try:
                    con.execute(
                        "INSERT INTO budget_ledger(reservation_id, task_id, kind, provider, "
                        "estimated, reserved, actual, released, confirmed, settled, ok, detail, at) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (None, task_id, kind, provider, est, 0.0, 0.0, 0.0,
                         1, 1, 0, rej_detail, _now_iso()),
                    )
                    con.commit()
                except Exception:  # noqa: BLE001
                    pass
                raise BudgetExceeded(task_id, est, effective_left)

            rid = "RSV" + uuid.uuid4().hex[:20]
            con.execute(
                "INSERT INTO budget_ledger(reservation_id, task_id, kind, provider, "
                "estimated, reserved, actual, released, confirmed, settled, ok, detail, at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rid, task_id, kind, provider, est, est, 0.0, 0.0,
                 0, 0, 1, (detail[:400] if detail else None), _now_iso()),
            )
            con.commit()
            _reserved[task_id] = round(cur_res + est, 6)
            _active_rids[rid] = (task_id, est)
        finally:
            con.close()

    return {"ok": True, "task_id": task_id, "reserved": est, "reservation_id": rid}


def settle(task_id: str | None, reserved: float, actual: float, kind: str, *,
           provider: str | None = None, ok: bool = True,
           confirmed: bool = True, detail: str | None = None,
           reservation_id: str | None = None) -> dict:
    """原子结算：同一把锁内完成 SQLite actual_cost 累加 + 台账 settled=1 + 内存预留扣减"""
    if not task_id:
        return {"ok": True, "actual": 0.0, "released": 0.0}

    res_amt = max(0.0, float(reserved or 0.0))
    act_amt = max(0.0, float(actual or 0.0))

    with _lock:
        if reservation_id and reservation_id in _settled_rids:
            return {"ok": True, "noop": True, "actual": 0.0, "released": 0.0}

        con = raw_connect()
        try:
            _ensure_ledger_schema(con)
            con.execute("BEGIN IMMEDIATE")
            row = None
            eff_rid = reservation_id
            if eff_rid:
                row = con.execute(
                    "SELECT id, settled, reserved, reservation_id FROM budget_ledger "
                    "WHERE reservation_id = ? LIMIT 1",
                    (eff_rid,),
                ).fetchone()
                if row is not None and int(row[1] or 0) == 1:
                    con.rollback()
                    _settled_rids.add(eff_rid)
                    return {"ok": True, "noop": True, "actual": 0.0, "released": 0.0}
                if row is not None:
                    res_amt = float(row[2] if row[2] is not None else res_amt)
            else:
                # 兼容未显式回传 reservation_id 的旧调用方：优先匹配该任务同类型最近一条未结算预留
                row = con.execute(
                    "SELECT id, settled, reserved, reservation_id FROM budget_ledger "
                    "WHERE task_id = ? AND kind = ? AND settled = 0 "
                    "ORDER BY id DESC LIMIT 1",
                    (task_id, kind),
                ).fetchone()
                if row is not None:
                    eff_rid = row[3]
                    res_amt = float(row[2] if row[2] is not None else res_amt)

            if act_amt > res_amt + 1e-9:
                overrun = act_amt - res_amt
                released = 0.0
                base_det = (detail or "").strip()
                final_detail = (
                    ("%s | overrun(+%.4f)" % (base_det, overrun))
                    if base_det else ("overrun(+%.4f)" % overrun)
                )[:400]
            else:
                released = round(max(0.0, res_amt - act_amt), 6)
                final_detail = detail[:400] if detail else None

            if act_amt > 0:
                con.execute(
                    "UPDATE search_tasks "
                    "SET actual_cost = ROUND(COALESCE(actual_cost, 0.0) + ?, 6) "
                    "WHERE task_id = ?",
                    (act_amt, task_id),
                )

            if row is not None:
                con.execute(
                    "UPDATE budget_ledger "
                    "SET provider = COALESCE(?, provider), actual = ?, released = ?, "
                    "    confirmed = ?, settled = 1, ok = ?, "
                    "    detail = COALESCE(?, detail), at = ? "
                    "WHERE id = ?",
                    (provider, act_amt, released, 1 if confirmed else 0,
                     1 if ok else 0, final_detail, _now_iso(), row[0]),
                )
            else:
                con.execute(
                    "INSERT INTO budget_ledger(reservation_id, task_id, kind, provider, "
                    "estimated, reserved, actual, released, confirmed, settled, ok, detail, at) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (eff_rid, task_id, kind, provider, res_amt, res_amt, act_amt,
                     released, 1 if confirmed else 0, 1, 1 if ok else 0,
                     final_detail, _now_iso()),
                )

            con.commit()

            cur_res = _reserved.get(task_id, 0.0)
            next_res = round(max(0.0, cur_res - res_amt), 6)
            if next_res <= 1e-9:
                _reserved.pop(task_id, None)
            else:
                _reserved[task_id] = next_res

            if eff_rid:
                _settled_rids.add(eff_rid)
                _active_rids.pop(eff_rid, None)
        except Exception:
            try:
                con.rollback()
            except Exception:  # noqa: BLE001
                pass
            raise
        finally:
            con.close()

    return {"ok": True, "actual": act_amt, "released": released, "reservation_id": eff_rid}


def release_all(task_id: str, *, settle_abandoned: bool = False) -> None:
    """释放指定任务的全部内存预留；可选将已放弃的 settled=0 台账行一并冲销"""
    with _lock:
        _reserved.pop(task_id, None)
        for rid in [k for k, (tid, _) in _active_rids.items() if tid == task_id]:
            _active_rids.pop(rid, None)
        if settle_abandoned:
            try:
                con = raw_connect()
                try:
                    _ensure_ledger_schema(con)
                    con.execute(
                        """UPDATE budget_ledger
                           SET settled = 1,
                               released = reserved,
                               ok = 0,
                               detail = SUBSTR(
                                   CASE WHEN detail IS NULL OR detail = ''
                                        THEN 'released_on_stop'
                                        ELSE detail || ' | released_on_stop'
                                   END, 1, 400)
                           WHERE task_id = ? AND settled = 0""",
                        (task_id,),
                    )
                    con.commit()
                finally:
                    con.close()
            except Exception:  # noqa: BLE001
                pass


def reconcile_unsettled() -> dict:
    """进程重启对账：清理所有残留 settled=0 的预留行并重置内存 _reserved"""
    with _lock:
        con = raw_connect()
        try:
            _ensure_ledger_schema(con)
            rows = con.execute(
                "SELECT id, reservation_id, task_id, reserved FROM budget_ledger WHERE settled = 0"
            ).fetchall()
            if rows:
                con.execute(
                    """UPDATE budget_ledger
                       SET settled = 1,
                           released = reserved,
                           ok = 0,
                           detail = SUBSTR(
                               CASE WHEN detail IS NULL OR detail = ''
                                    THEN 'restarted_unsettled'
                                    ELSE detail || ' | restarted_unsettled'
                               END, 1, 400)
                       WHERE settled = 0"""
                )
                con.commit()
            _reserved.clear()
            _active_rids.clear()
            items = []
            for r in rows:
                if r[1]:
                    _settled_rids.add(r[1])
                items.append({
                    "id": r[0],
                    "reservation_id": r[1],
                    "task_id": r[2],
                    "released": round(float(r[3] or 0.0), 6),
                })
            return {
                "reconciled": len(items),
                "released_total": round(sum(i["released"] for i in items), 6),
                "items": items,
            }
        finally:
            con.close()


def summarise(task_id: str) -> dict:
    with _lock:
        con = raw_connect()
        try:
            _ensure_ledger_schema(con)
            rows = con.execute(
                "SELECT kind, COUNT(*), COALESCE(SUM(estimated),0), COALESCE(SUM(actual),0), "
                "COALESCE(SUM(released),0), "
                "COALESCE(SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN confirmed=0 THEN 1 ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN confirmed=1 THEN actual ELSE 0 END), 0), "
                "COALESCE(SUM(CASE WHEN settled=0 THEN 1 ELSE 0 END), 0) "
                "FROM budget_ledger WHERE task_id = ? GROUP BY kind",
                (task_id,),
            ).fetchall()
            limit, spent = _task_usage_with_con(con, task_id)
            res = _reserved.get(task_id, 0.0)
        finally:
            con.close()

        confirmed_spent = round(sum(float(r[7] or 0.0) for r in rows), 6)
        unconfirmed_calls = int(sum(int(r[6] or 0) for r in rows))
        failed_calls = int(sum(int(r[5] or 0) for r in rows))
        unsettled_calls = int(sum(int(r[8] or 0) for r in rows))
        has_unconfirmed = bool(unconfirmed_calls > 0 or unsettled_calls > 0)
        return {
            "task_id": task_id,
            "budget_limit": limit,
            "spent": round(spent, 6),
            "confirmed_spent": confirmed_spent,
            "reserved_now": round(res, 6),
            "remaining": round(limit - spent - res, 6),
            "unconfirmed_calls": unconfirmed_calls,
            "failed_calls": failed_calls,
            "unsettled_calls": unsettled_calls,
            "has_unconfirmed_cost": has_unconfirmed,
            "cost_status": "PARTIAL_UNCONFIRMED" if has_unconfirmed else "CONFIRMED",
            "by_kind": {
                r[0]: {
                    "calls": int(r[1] or 0),
                    "estimated": round(float(r[2] or 0.0), 6),
                    "actual": round(float(r[3] or 0.0), 6),
                    "released": round(float(r[4] or 0.0), 6),
                    "failed": int(r[5] or 0),
                    "unconfirmed": int(r[6] or 0),
                }
                for r in rows
            },
        }
