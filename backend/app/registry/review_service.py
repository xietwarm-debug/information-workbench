"""
registry/review_service.py —— 人工复核队列

为什么复核必须是独立实体而不是一张“问题日志”：
- 04 文档 §5/§7 要求“谁、何时、依据什么把一条源放进生产”必须可回答，
  因此复核项有独立状态机（open / in_progress / resolved / rejected / expired）与
  `reviewer / review_result / review_note / resolved_at` 留痕；
- 校验问题（`import_service` 的 issue）与探测问题（`probe_issues`）都只是**事实**，
  是否需要人工介入由本层决定，所以两条来源都通过 `enqueue()` 汇聚到这里；
- `uq_rvw_open` 部分唯一索引保证“同一主体同一原因”只有一个 open 项，
  重复导入不会把队列刷爆（幂等）。
"""
from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..models import utcnow
from . import identity, service
from .models import ReviewQueueItem, RegistrySource
from .service import RegistryError

DECISIONS = ("valid", "invalid", "needs_more", "reject", "approve_active", "retire")
# 决策 → (复核项状态, 复核结论)
_DECISION_MAP = {
    "valid": ("resolved", "valid"),
    "invalid": ("resolved", "invalid"),
    "reject": ("rejected", "reject"),
    "retire": ("resolved", "retire"),
    "needs_more": ("in_progress", "needs_more"),
    "approve_active": ("resolved", "approve_active"),
}


def enqueue(session: Session, *, subject_type: str, subject_id: str, code: str,
            severity: str = "warning", message: str | None = None, priority: int = 100,
            probe_id: str | None = None, batch_id: str | None = None,
            due_in_days: int = 5, evidence_refs: list | None = None) -> str | None:
    """入队；同一主体同一原因的 open 项已存在时返回 None（幂等）。"""
    if not subject_id:
        return None
    if service.register_review_exists(session, subject_type, subject_id, code):
        return None
    display_name = None
    if subject_type == "source":
        row = session.get(RegistrySource, subject_id)
        display_name = row.display_name if row is not None else None
    item = ReviewQueueItem(
        review_id=identity.make_id("review", subject_type, subject_id, code),
        subject_type=subject_type, subject_id=subject_id, display_name=display_name,
        reason_code=code, severity=severity, priority=priority,
        due_at=service.due_at_default(due_in_days), status="open",
        review_note=message, probe_id=probe_id, batch_id=batch_id,
        evidence_refs=evidence_refs or [])
    session.add(item)
    session.flush()
    return item.review_id


def list_items(session: Session, *, state: str | None = "open",
               severity: str | None = None, subject_type: str | None = None,
               reason_code: str | None = None, limit: int = 100,
               offset: int = 0) -> dict:
    q = select(ReviewQueueItem)
    if state and state != "all":
        states = service.split_multi(state)
        q = q.where(ReviewQueueItem.status.in_(states))
    if severity:
        q = q.where(ReviewQueueItem.severity.in_(service.split_multi(severity)))
    if subject_type:
        q = q.where(ReviewQueueItem.subject_type == subject_type)
    if reason_code:
        q = q.where(ReviewQueueItem.reason_code == reason_code)
    total = session.execute(select(func.count()).select_from(q.subquery())).scalar_one()
    rows = session.execute(q.order_by(ReviewQueueItem.priority, ReviewQueueItem.id)
                           .offset(max(0, offset)).limit(limit)).scalars().all()
    ids = [r.subject_id for r in rows if r.subject_type == "source"]
    names = {r.source_id: r.display_name for r in session.execute(
        select(RegistrySource).where(RegistrySource.source_id.in_(ids))).scalars().all()} if ids else {}
    items = [{
        "item_id": r.id,
        "review_id": r.review_id,
        "source_id": r.subject_id if r.subject_type == "source" else None,
        "subject_type": r.subject_type,
        "subject_id": r.subject_id,
        "display_name": r.display_name or names.get(r.subject_id),
        "severity": r.severity,
        "code": r.reason_code,
        "message": r.review_note,
        "state": r.status,
        "status": r.status,
        "assignee": r.assignee,
        "reviewer": r.reviewer,
        "review_result": r.review_result,
        "due_at": service.iso_z(r.due_at),
        "created_at": service.iso_z(r.created_at),
        "resolved_at": service.iso_z(r.resolved_at),
    } for r in rows]
    return {"items": items, "total": int(total or 0)}


def _get(session: Session, item_ref: str | int) -> ReviewQueueItem:
    txt = str(item_ref)
    row = session.get(ReviewQueueItem, int(txt)) if txt.isdigit() else None
    if row is None:
        row = session.execute(select(ReviewQueueItem).where(
            ReviewQueueItem.review_id == txt)).scalars().first()
    if row is None:
        raise RegistryError("REVIEW_NOT_FOUND", "复核项不存在：%s" % item_ref, None, status=404)
    return row


def assign(session: Session, item_ref: str | int, assignee: str) -> dict:
    row = _get(session, item_ref)
    row.assignee = assignee
    if row.status == "open":
        row.status = "in_progress"
    return {"review_id": row.review_id, "item_id": row.id, "status": row.status,
            "assignee": row.assignee}


def resolve(session: Session, item_ref: str | int, decision: str, *,
            note: str | None = None, reviewer: str | None = None) -> dict:
    """
    人工决策。`approve_active` 是 verified → active 的唯一允许触发器（架构 §6.2）：
    验证工具本身不得自行把源置为 active，必须有人在这里点一下。
    """
    if decision not in _DECISION_MAP:
        raise RegistryError("BAD_DECISION", "不支持的复核结论：%s（可选 %s）"
                            % (decision, ", ".join(DECISIONS)), None, status=422)
    row = _get(session, item_ref)
    if row.status not in ("open", "in_progress"):
        raise RegistryError("REVIEW_STALE", "该复核项已处理（当前状态 %s）" % row.status,
                            {"review_id": row.review_id, "status": row.status}, status=409)
    to_status, review_result = _DECISION_MAP[decision]
    applied: list[dict] = []
    if row.subject_type == "source":
        src = session.get(RegistrySource, row.subject_id)
        if src is not None:
            target = None
            if decision == "approve_active" and src.status in ("verified", "degraded", "suspended"):
                target = "active"
            elif decision == "retire" and src.status in ("degraded", "suspended", "dead",
                                                         "candidate", "probed", "verified",
                                                         "active"):
                target = "retired"
            if target is not None:
                try:
                    change = service.transition(session, src, target, reason_code="review",
                                                reason=note or ("复核结论 %s" % decision),
                                                actor=reviewer or "user")
                    applied.append({"subject_id": src.source_id, "from": change["from"],
                                    "to": change["to"]})
                except ValueError:
                    raise RegistryError("INVALID_STATUS_TRANSITION",
                                        "状态机不允许 %s → %s" % (src.status, target),
                                        {"source_id": src.source_id, "from": src.status,
                                         "to": target}, status=409)
    row.status = to_status
    row.review_result = review_result
    row.review_note = note or row.review_note
    row.reviewer = reviewer or row.reviewer or "user"
    row.resolved_at = utcnow() if to_status in ("resolved", "rejected") else None
    return {"review_id": row.review_id, "item_id": row.id, "status": row.status,
            "review_result": row.review_result, "applied": applied,
            "decision": decision}


def summary(session: Session) -> dict:
    counts = dict(session.execute(
        select(ReviewQueueItem.status, func.count()).group_by(ReviewQueueItem.status)).all())
    by_code = dict(session.execute(
        select(ReviewQueueItem.reason_code, func.count())
        .where(ReviewQueueItem.status == "open")
        .group_by(ReviewQueueItem.reason_code)).all())
    today = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    resolved_today = session.execute(
        select(func.count()).select_from(ReviewQueueItem)
        .where(ReviewQueueItem.status.in_(("resolved", "rejected")),
               ReviewQueueItem.resolved_at >= today)).scalar_one()
    return {
        "open": int(counts.get("open", 0)),
        "in_progress": int(counts.get("in_progress", 0)),
        "resolved": int(counts.get("resolved", 0)),
        "rejected": int(counts.get("rejected", 0)),
        "resolved_today": int(resolved_today or 0),
        "by_code": {k: int(v) for k, v in sorted(by_code.items())},
        "total": int(sum(counts.values())),
    }


def enqueue_probe_issues(session: Session, source_id: str, probe_id: str,
                         issues: list[dict[str, Any]]) -> int:
    """探测问题 → 复核队列（probe 侧只需给出 code/severity/message）。"""
    queued = 0
    for issue in issues:
        if issue.get("severity") not in ("error", "warning"):
            continue
        if enqueue(session, subject_type="source", subject_id=source_id,
                   code=str(issue.get("code") or "PROBE_ISSUE"),
                   severity=str(issue.get("severity")), message=issue.get("message"),
                   probe_id=probe_id):
            queued += 1
    return queued
