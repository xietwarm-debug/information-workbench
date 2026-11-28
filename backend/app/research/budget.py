"""
research/budget.py —— 调用级预算控制（任务书 v0.4.1 §14）

要求：**每一次付费调用之前**都必须检查并预留下预算，而不是每轮开始检查一次。
并且必须支持并发（多个 worker/线程同时跑任务）。

机制：
  · 每个任务有 `budget_limit`；每次调用 reserve(estimated) 成功才允许发起；
  · 调用结束 settle(actual)：实际 < 预留 → 释放差额；失败也要记账（失败请求费用）；
  · 全局同时受 governor 的日额度约束（credits）；
  · 全部写 `budget_ledger`，包含 预估/预留/实际/释放/是否已确认费用。

费用口径：
  · 搜索 API：有定价的用定价，无定价按 0 计但**标记 confirmed=False**；
  · 抓取：0 成本（本地 HTTP），仍记一条以确保可审计；
  · AI：用 `usage.credit` 实测值（confirmed=True）。
"""
from __future__ import annotations

import threading
from datetime import datetime, timezone

from ..db import raw_connect, session_scope
from ..research_models import SearchTask

_lock = threading.RLock()
_reserved: dict[str, float] = {}      # task_id -> 已预留未结算


class BudgetExceeded(Exception):
    """预算不足，禁止发起新的付费调用"""

    def __init__(self, task_id: str, need: float, left: float):
        super().__init__("预算不足：需要 %.3f，剩余 %.3f" % (need, left))
        self.task_id, self.need, self.left = task_id, need, left


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _task_usage(task_id: str) -> tuple[float, float]:
    """返回 (budget_limit, 已花费)"""
    con = raw_connect()
    try:
        r = con.execute("SELECT budget_limit, actual_cost FROM search_tasks WHERE task_id = ?",
                        (task_id,)).fetchone()
        if not r:
            return 0.0, 0.0
        return float(r[0] or 0.0), float(r[1] or 0.0)
    finally:
        con.close()


def remaining(task_id: str) -> float:
    limit, spent = _task_usage(task_id)
    with _lock:
        res = _reserved.get(task_id, 0.0)
    return round(limit - spent - res, 6)


def reserve(task_id: str | None, estimated: float, kind: str, *,
            provider: str | None = None, detail: str | None = None) -> dict:
    """申请预算。不足抛 BudgetExceeded（调用方必须停止发起外部请求）。"""
    if not task_id:
        return {"ok": True, "task_id": None, "reserved": 0.0}
    with _lock:
        left = remaining(task_id)
        if estimated > left + 1e-9:
            _ledger(task_id, kind, estimated=estimated, reserved=0.0, actual=0.0,
                    released=0.0, confirmed=False, ok=False, provider=provider,
                    detail=(detail or "")[:200] + " | 预算不足 left=%.3f" % left)
            raise BudgetExceeded(task_id, estimated, left)
        _reserved[task_id] = _reserved.get(task_id, 0.0) + estimated
    return {"ok": True, "task_id": task_id, "reserved": estimated}


def settle(task_id: str | None, reserved: float, actual: float, kind: str, *,
           provider: str | None = None, ok: bool = True,
           confirmed: bool = True, detail: str | None = None) -> dict:
    """结算：释放差额，把实际费用写入任务与台账"""
    if not task_id:
        return {"ok": True}
    with _lock:
        cur = _reserved.get(task_id, 0.0)
        _reserved[task_id] = max(0.0, cur - reserved)
        released = max(0.0, reserved - actual)
    if actual > 0:
        with session_scope() as s:
            t = s.execute(__import__("sqlalchemy").select(SearchTask).where(
                SearchTask.task_id == task_id)).scalars().first()
            if t is not None:
                t.actual_cost = round((t.actual_cost or 0.0) + actual, 6)
    _ledger(task_id, kind, estimated=reserved, reserved=reserved, actual=actual,
            released=released, confirmed=confirmed, ok=ok, provider=provider,
            detail=detail)
    return {"ok": True, "actual": actual, "released": released}


def _ledger(task_id: str | None, kind: str, **kw) -> None:
    try:
        con = raw_connect()
        try:
            con.execute(
                "INSERT INTO budget_ledger(task_id, kind, provider, estimated, reserved, "
                "actual, released, confirmed, ok, detail, at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                (task_id, kind, kw.get("provider"), kw.get("estimated", 0.0),
                 kw.get("reserved", 0.0), kw.get("actual", 0.0),
                 kw.get("released", 0.0), 1 if kw.get("confirmed") else 0,
                 1 if kw.get("ok", True) else 0, kw.get("detail"),
                 _now().isoformat(sep=" ")))
            con.commit()
        finally:
            con.close()
    except Exception:  # noqa: BLE001 —— 记账失败不能影响主流程
        pass


def release_all(task_id: str) -> None:
    with _lock:
        _reserved.pop(task_id, None)


def summarise(task_id: str) -> dict:
    con = raw_connect()
    try:
        rows = con.execute(
            "SELECT kind, COUNT(*), COALESCE(SUM(estimated),0), COALESCE(SUM(actual),0), "
            "COALESCE(SUM(released),0), SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END), "
            "SUM(CASE WHEN confirmed=0 THEN 1 ELSE 0 END) "
            "FROM budget_ledger WHERE task_id = ? GROUP BY kind", (task_id,)).fetchall()
        limit, spent = _task_usage(task_id)
        with _lock:
            res = _reserved.get(task_id, 0.0)
        return {"task_id": task_id, "budget_limit": limit, "spent": round(spent, 6),
                "reserved_now": round(res, 6),
                "remaining": round(limit - spent - res, 6),
                "by_kind": {r[0]: {"calls": r[1], "estimated": round(r[2], 6),
                                   "actual": round(r[3], 6), "released": round(r[4], 6),
                                   "failed": r[5], "unconfirmed": r[6]}
                            for r in rows}}
    finally:
        con.close()
