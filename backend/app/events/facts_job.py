"""
events/facts_job.py —— 事实提取自动化（任务书 4.2）

v0.3 的问题：993 个事件只有 124 条主张，绝大多数事件没有结构化事实，只能靠手动脚本补。

本模块把"该给哪个事件提事实"变成一个**可调度、可预算、可幂等**的任务：
  优先级（不按文章数量，按"用户价值 + 时效 + 证据厚度"）：
    P0 用户关注的事件（user_event_state.following=1）
    P1 有实质进展或多独立来源的事件
    P2 高重要性事件（global_importance 高）
    P3 其余有价值事件
  跳过：已被用户锁定且已有主张（不重复花钱）；超出日预算；AI 不可用。
每次运行有 `limit`，并记录每次调用的 credits 到 clustering_jobs / ai_usage_logs。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..db import raw_connect
from . import dossier as ev_dossier


def select_events(limit: int = 10, *, min_importance: float = 0.0,
                  only_following: bool = False, stale_days: int = 0) -> list[dict]:
    """挑出"最值得提事实"的事件"""
    con = raw_connect()
    try:
        cutoff = ""
        params: list = [float(min_importance)]
        if stale_days:
            cutoff = " AND (g.last_attempt IS NULL OR g.last_attempt < ?)"
        rows = con.execute("""
            WITH claim_stats AS (
              SELECT event_id, COUNT(*) AS n, MAX(updated_at) AS last_claim
              FROM event_claims GROUP BY event_id
            )
            SELECT e.event_id, e.title_zh, e.global_importance, e.article_count,
                   e.independent_source_count, e.material_update_count,
                   COALESCE(cs.n,0) AS claims,
                   (SELECT MAX(j.finished_at) FROM clustering_jobs j
                     WHERE j.event_id = e.event_id AND j.job_type='claims') AS last_attempt,
                   COALESCE(u.following,0) AS following
            FROM events e
            LEFT JOIN claim_stats cs ON cs.event_id = e.event_id
            LEFT JOIN user_event_state u ON u.event_id = e.event_id
            LEFT JOIN (SELECT event_id, MAX(updated_at) AS last_attempt FROM event_claims
                       GROUP BY event_id) g ON g.event_id = e.event_id
            WHERE COALESCE(e.merged_into,'') = ''
              AND COALESCE(e.global_importance,0) >= ?
              %s
            ORDER BY COALESCE(u.following,0) DESC,
                     (COALESCE(e.material_update_count,0) > 0) DESC,
                     COALESCE(e.independent_source_count,0) DESC,
                     COALESCE(e.global_importance,0) DESC
            LIMIT ?""" % cutoff, params + ([int(limit * 4)] if not cutoff else
                                           [(datetime.now(timezone.utc)
                                             - timedelta(days=stale_days)).isoformat(sep=" "),
                                            int(limit * 4)])).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            # 已有主张且不在关注列表 → 降低优先级（不重复花钱）
            if d["claims"] >= 3 and not d["following"]:
                continue
            out.append(d)
            if len(out) >= limit:
                break
        return out
    finally:
        con.close()


def run_batch(limit: int = 6, *, budget_credits: float = 4.0,
              min_importance: float = 30.0) -> dict:
    """给若干事件提事实（+ 轻量档案摘要），带预算闸"""
    from ..analysis.client import usage_snapshot
    from ..db import session_scope
    from ..event_models import ClusteringJob

    u0 = usage_snapshot()
    left = float(u0.get("remaining_credits") or 0)
    budget = min(budget_credits, left)
    report = {"candidates": 0, "processed": 0, "claims_written": 0, "digest_ok": 0,
              "credits": 0.0, "skipped": 0, "errors": [], "items": [],
              "budget": round(budget, 3)}
    if budget <= 0.2:
        report["skipped_reason"] = "BUDGET_LOW"
        return report
    events = select_events(limit)
    report["candidates"] = len(events)
    for e in events:
        if report["credits"] >= budget:
            report["skipped_reason"] = "BUDGET_REACHED"
            break
        eid = e["event_id"]
        c = ev_dossier.extract_claims_for_event(eid)
        cr = c.get("credits") or 0.0
        d = {"event_id": eid, "claims_ok": bool(c.get("ok")),
             "written": c.get("written", 0), "total": c.get("total"),
             "credits": round(cr, 4)}
        report["credits"] += cr
        if c.get("ok"):
            report["processed"] += 1
            report["claims_written"] += c.get("written", 0)
            # 事实齐全后再生成档案摘要（省一次调用）
            if c.get("written", 0) > 0 or (c.get("total") or 0) > 0:
                g = ev_dossier.digest(eid)
                report["credits"] += g.get("credits") or 0.0
                d["digest_ok"] = bool(g.get("ok"))
                report["digest_ok"] += 1 if g.get("ok") else 0
        else:
            report["skipped"] += 1
            if c.get("error") == "AI_NOT_CONFIGURED":
                report["skipped_reason"] = "AI_NOT_CONFIGURED"
                report["items"].append(d)
                break
            report["errors"].append({"event_id": eid, "error": c.get("error"),
                                     "message": c.get("message")})
        report["items"].append(d)
        with session_scope() as s:
            s.add(ClusteringJob(job_type="claims", status="DONE" if c.get("ok") else "FAILED",
                                event_id=eid, credits=round(cr, 4), ok=bool(c.get("ok")),
                                reason="facts_job", finished_at=datetime.now(timezone.utc)))
    report["credits"] = round(report["credits"], 3)
    return report
