"""
api/research.py —— 主动研究 API（v0.4.2 §7.9：真实状态路由 + 严格有效证据口径 + 事件标题/预算富化）

所有数字来自真实数据库；没有结果时明确说明"没有找到实质新证据"，不生成虚构摘要。
"""
from __future__ import annotations

import json

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ..db import raw_connect
from ..exports import obsidian
from ..research import budget as budget_mod
from ..research import gaps as gaps_mod
from ..research import loop as loop_mod
from ..research import sources as sources_mod
from ..research import stats as stats_mod
from ..research import tasks as tasks_mod

router = APIRouter(prefix="/research", tags=["research"])

ACTIVE_STATUSES = ["RUNNING", "PENDING", "QUEUED", "RETRY_WAIT"]
EFFECTIVE_EVIDENCE_CLASSES = {
    "NEW_FACT_EVIDENCE",
    "INDEPENDENT_CORROBORATION",
    "CONTRADICTING_EVIDENCE",
    "CORRECTION",
    "CORRECTION_EVIDENCE",
}


def _rows(sql: str, params=()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _event_titles(event_ids: set[str]) -> dict[str, str | None]:
    clean = [eid for eid in event_ids if eid]
    if not clean:
        return {}
    placeholders = ",".join("?" for _ in clean)
    con = raw_connect()
    try:
        rows = con.execute(
            f"SELECT event_id, COALESCE(NULLIF(title_zh, ''), title_original) "
            f"FROM events WHERE event_id IN ({placeholders})",
            tuple(clean),
        ).fetchall()
        return {r[0]: r[1] for r in rows}
    except Exception:  # noqa: BLE001
        return {}
    finally:
        con.close()


def _parse_json_list(val) -> list:
    if isinstance(val, list):
        return val
    if isinstance(val, str) and val.strip():
        try:
            parsed = json.loads(val)
            return parsed if isinstance(parsed, list) else []
        except Exception:  # noqa: BLE001
            return []
    return []


def _enrich_tasks(items: list[dict]) -> list[dict]:
    if not items:
        return []
    titles = _event_titles({str(t.get("target_event_id") or "") for t in items})
    out: list[dict] = []
    for raw in items:
        t = dict(raw)
        tid = t.get("task_id")
        eid = t.get("target_event_id")
        t["status"] = tasks_mod.norm(t.get("status"))
        t["partial_failure"] = bool(t.get("partial_failure"))
        t["failed_steps"] = _parse_json_list(t.get("failed_steps"))
        t["event_title"] = titles.get(eid) if eid else None
        t["budget"] = budget_mod.summarise(tid) if tid else None
        out.append(t)
    return out


def _enrich_gaps(items: list[dict]) -> list[dict]:
    if not items:
        return []
    titles = _event_titles({str(g.get("event_id") or "") for g in items})
    out: list[dict] = []
    for raw in items:
        g = dict(raw)
        eid = g.get("event_id")
        g["event_title"] = titles.get(eid) if eid else None
        out.append(g)
    return out


# ---------------------------------------------------------------- 首页
@router.get("/overview")
def overview():
    """主动研究首页：任务、缺口、候选信源、搜索服务状态、今日预算"""
    raw_tasks = _rows("""SELECT task_id, task_type, mode, target_event_id, question, priority,
                                status, budget_limit, actual_cost, current_iteration,
                                max_iterations, queries_used, pages_fetched, new_articles,
                                new_evidence, partial_failure, failed_steps, error,
                                created_at, started_at, completed_at, summary
                         FROM search_tasks ORDER BY
                         CASE status
                           WHEN 'RUNNING' THEN 0
                           WHEN 'PENDING' THEN 1
                           WHEN 'QUEUED' THEN 1
                           WHEN 'RETRY_WAIT' THEN 2
                           WHEN 'PAUSED' THEN 3
                           ELSE 4
                         END,
                         priority ASC, created_at DESC LIMIT 20""")
    tasks = _enrich_tasks(raw_tasks)
    active_tasks = [t for t in tasks if t.get("status") in ACTIVE_STATUSES]
    gap_stats = gaps_mod.stats()
    raw_open_gaps = _rows("""SELECT gap_id, event_id, gap_type, description, priority, status,
                                    last_searched_at FROM research_gaps
                             WHERE status IN ('OPEN','SEARCHING','PARTIALLY_RESOLVED')
                             ORDER BY priority ASC, id ASC LIMIT 20""")
    open_gaps = _enrich_gaps(raw_open_gaps)
    cands = sources_mod.list_candidates(limit=12)
    providers = _rows("SELECT name, kind, requires_credentials, enabled, status, daily_quota,"
                      " used_today, cost_per_call, last_error, last_ok_at "
                      "FROM search_providers ORDER BY name")
    if not providers:
        try:
            from ..research import providers as prov_mod
            r = prov_mod.SearchRouter()
            providers = [{"name": pr.name,
                          "kind": getattr(pr, "kind", "unknown"),
                          "requires_credentials": bool(pr.requires_credentials),
                          "enabled": True,
                          "status": ("READY" if pr.available() else "UNAVAILABLE"),
                          "daily_quota": getattr(pr, "daily_quota", None),
                          "used_today": getattr(pr, "used_today", 0),
                          "cost_per_call": getattr(pr, "cost_per_call", 0),
                          "last_error": getattr(pr, "last_error", None),
                          "last_ok_at": None}
                         for pr in getattr(r, "providers", [])]
        except Exception:  # noqa: BLE001
            providers = []
    usage = _rows("""SELECT kind, COUNT(*) AS n, COALESCE(SUM(cost_usd),0) AS usd,
                            COALESCE(SUM(credits),0) AS credits
                     FROM search_usage_logs WHERE date(created_at) = date('now')
                     GROUP BY kind""")
    from ..analysis.client import usage_snapshot
    ai = usage_snapshot()
    return {
        "active_statuses": ACTIVE_STATUSES,
        "active_tasks": active_tasks,
        "tasks": tasks,
        "gaps": gap_stats,
        "open_gaps": open_gaps,
        "candidates": cands,
        "providers": providers,
        "today_usage": {u["kind"]: u for u in usage},
        "ai_usage": {k: ai.get(k) for k in ("credits_today", "credit_limit",
                                            "remaining_credits", "calls_today",
                                            "success_rate_pct")},
    }


# ---------------------------------------------------------------- 任务
class TaskIn(BaseModel):
    task_type: str = "GAP_FILL"
    mode: str = "STANDARD"
    event_id: str | None = None
    gap_id: str | None = None
    question: str | None = None
    priority: int | None = None
    budget: float | None = None
    run: bool = False


@router.post("/tasks")
def create_task(body: TaskIn):
    """新建研究任务（可立即执行）"""
    if body.event_id:
        with_gaps = loop_mod.ensure_gaps_for_event(body.event_id)
    else:
        with_gaps = 0
    r = loop_mod.create_task(task_type=body.task_type, mode=body.mode,
                             event_id=body.event_id, gap_id=body.gap_id,
                             question=body.question, priority=body.priority,
                             budget=body.budget)
    r["gaps_detected"] = with_gaps
    if body.run:
        r["run"] = loop_mod.run_task(r["task_id"], max_rounds=None)
    return r


@router.get("/tasks")
def list_tasks(status: str | None = None, limit: int = 50):
    st_up = (status or "").strip().upper()
    if st_up == "ACTIVE":
        placeholders = ",".join("?" for _ in ACTIVE_STATUSES)
        sql = (f"SELECT * FROM search_tasks WHERE status IN ({placeholders}) "
               f"ORDER BY created_at DESC LIMIT {int(limit)}")
        params: tuple = tuple(ACTIVE_STATUSES)
    elif st_up in ("PENDING", "QUEUED"):
        sql = ("SELECT * FROM search_tasks WHERE status IN ('PENDING', 'QUEUED') "
               "ORDER BY created_at DESC LIMIT %d" % int(limit))
        params = ()
    elif st_up:
        sql = ("SELECT * FROM search_tasks WHERE status = ? "
               "ORDER BY created_at DESC LIMIT %d" % int(limit))
        params = (st_up,)
    else:
        sql = "SELECT * FROM search_tasks ORDER BY created_at DESC LIMIT %d" % int(limit)
        params = ()
    return {"items": _enrich_tasks(_rows(sql, params)), "active_statuses": ACTIVE_STATUSES}


@router.get("/tasks/{task_id}")
def get_task(task_id: str):
    t = loop_mod.task_state(task_id)
    if not t:
        raise HTTPException(status_code=404, detail="任务不存在")
    enriched = _enrich_tasks([t])[0]
    queries = _rows("SELECT * FROM search_queries WHERE task_id = ? ORDER BY id", (task_id,))
    results = _rows("""SELECT result_id, query_id, title, url, domain, rank, quality_score,
                              is_primary AS primary_candidate, decision, reject_reason, article_id, accessible,
                              published_at, date_confidence, extraction_status, failure_reason
                       FROM search_results WHERE task_id = ?
                       ORDER BY quality_score DESC LIMIT 200""", (task_id,))
    plans = _rows("SELECT * FROM search_plans WHERE task_id = ? ORDER BY id DESC", (task_id,))
    gaps = _enrich_gaps(_rows(
        """SELECT gap_id, event_id, gap_type, description, status, last_searched_at
           FROM research_gaps WHERE event_id = ? ORDER BY priority""",
        (enriched.get("target_event_id"),),
    )) if enriched.get("target_event_id") else []
    usage = _rows("""SELECT kind, COUNT(*) n, COALESCE(SUM(credits),0) credits
                     FROM search_usage_logs WHERE task_id = ? GROUP BY kind""", (task_id,))
    discoveries = _rows("""SELECT d.id, d.article_id, d.discovery_type, d.evidence_class,
                                  d.final_evidence_class, d.is_independent, d.note,
                                  d.raw_quote, d.quote_verified, d.quote_match_kind,
                                  d.char_start, d.char_end,
                                  COALESCE(d.final_evidence_class, d.evidence_class) AS effective_class,
                                  a.original_title, a.original_url
                           FROM evidence_discoveries d
                           LEFT JOIN articles a ON a.article_id = d.article_id
                           WHERE d.task_id = ?""", (task_id,))
    effective_new_info = any(
        (d.get("effective_class") or "") in EFFECTIVE_EVIDENCE_CLASSES
        and bool(d.get("quote_verified"))
        for d in discoveries
    )
    reports = _rows("""SELECT report_id, task_id, event_id, title, question, credits, markdown,
                              taxonomy_version, review_status, review_note, created_at
                       FROM research_reports WHERE task_id = ? ORDER BY created_at DESC""", (task_id,))
    return {
        "task": enriched,
        "event_title": enriched.get("event_title"),
        "partial_failure": enriched.get("partial_failure"),
        "failed_steps": enriched.get("failed_steps"),
        "budget": enriched.get("budget"),
        "plans": plans,
        "queries": queries,
        "results": results,
        "gaps": gaps,
        "usage": usage,
        "discoveries": discoveries,
        "reports": reports,
        "latest_report": reports[0] if reports else None,
        "effective_new_info": effective_new_info,
    }


# 保留旧函数别名兼容直接 Python 调用
task_detail = get_task


class RunIn(BaseModel):
    max_rounds: int | None = None
    do_fetch: bool = True


@router.post("/tasks/{task_id}/run")
def run_task(task_id: str, body: RunIn):
    return loop_mod.run_task(task_id, max_rounds=body.max_rounds, do_fetch=body.do_fetch)


@router.post("/tasks/{task_id}/pause")
def pause_task(task_id: str):
    r = tasks_mod.pause(task_id)
    if r.get("error") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="任务不存在")
    return r


@router.post("/tasks/{task_id}/resume")
def resume_task(task_id: str):
    if not tasks_mod.get(task_id):
        raise HTTPException(status_code=404, detail="任务不存在")
    return tasks_mod.resume(task_id)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: str):
    r = tasks_mod.cancel(task_id)
    if r.get("error") == "NOT_FOUND":
        raise HTTPException(status_code=404, detail="任务不存在")
    return r


# ---------------------------------------------------------------- 缺口
@router.get("/gaps")
def list_gaps(event_id: str | None = None, status: str | None = None, limit: int = 100):
    sql = "SELECT * FROM research_gaps"
    where, params = [], []
    if event_id:
        where.append("event_id = ?")
        params.append(event_id)
    if status:
        where.append("status = ?")
        params.append(status)
    if where:
        sql += " WHERE " + " AND ".join(where)
    sql += " ORDER BY priority ASC, id ASC LIMIT %d" % int(limit)
    return {"items": _enrich_gaps(_rows(sql, params)), "stats": gaps_mod.stats()}


@router.post("/events/{event_id}/gaps/analyze")
def analyze_gaps(event_id: str):
    g = gaps_mod.analyze_event(event_id)
    r = gaps_mod.upsert_gaps(event_id, g)
    return {"event_id": event_id, "detected": len(g), **r,
            "items": _enrich_gaps(gaps_mod.open_gaps(event_id, limit=50))}


class GapMarkIn(BaseModel):
    status: str
    note: str | None = None


@router.post("/gaps/{gap_id}/status")
def mark_gap(gap_id: str, body: GapMarkIn):
    return gaps_mod.mark(gap_id, body.status, note=body.note)


# ---------------------------------------------------------------- 信源发现
@router.get("/sources/candidates")
def candidates(status: str | None = None, limit: int = 50):
    return {"items": sources_mod.list_candidates(status, limit=limit)}


@router.post("/sources/candidates/{candidate_id}/verify")
def verify_candidate(candidate_id: str):
    return sources_mod.verify_candidate(candidate_id)


@router.post("/sources/candidates/{candidate_id}/approve")
def approve_candidate(candidate_id: str):
    return sources_mod.approve(candidate_id)


@router.post("/sources/candidates/{candidate_id}/reject")
def reject_candidate(candidate_id: str, reason: str = "用户拒绝"):
    return sources_mod.reject(candidate_id, reason)


@router.post("/tasks/{task_id}/discover-sources")
def discover_sources(task_id: str):
    return sources_mod.discover_from_results(task_id)


@router.post("/sources/quality-snapshot")
def quality_snapshot(window_days: int = 30):
    return sources_mod.quality_snapshot(window_days)


# ---------------------------------------------------------------- 报告与用量
@router.get("/reports")
def list_reports(page: int = Query(1, ge=1), size: int = Query(20, ge=1, le=100)):
    """Saved research reports ordered by creation date, without loading their bodies."""
    total = _rows("SELECT COUNT(*) AS n FROM research_reports")[0]["n"]
    items = _rows("""SELECT report_id, task_id, title, created_at, review_status, taxonomy_version
                     FROM research_reports ORDER BY created_at DESC, report_id DESC
                     LIMIT ? OFFSET ?""", (size, (page - 1) * size))
    return {"items": items, "total": total}


@router.get("/reports/{report_id}")
def get_report(report_id: str):
    rows = _rows("SELECT * FROM research_reports WHERE report_id = ?", (report_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="报告不存在")
    return rows[0]


@router.post("/tasks/{task_id}/report")
def build_report(task_id: str):
    from ..research import report as report_mod
    r = report_mod.build(task_id)
    if not r.get("ok"):
        raise HTTPException(status_code=400, detail=r.get("error"))
    return r


@router.post("/reports/{report_id}/export")
def export_report(report_id: str, out_dir: str | None = None):
    from ..research import report as report_mod
    out = obsidian.resolve_export_dir(out_dir) / "research"
    return report_mod.export(report_id, out)


@router.get("/usage")
def usage(days: int = 7):
    return stats_mod.usage_summary(days=days)


@router.get("/stats")
def stats():
    return stats_mod.overall()


@router.get("/providers")
def providers():
    return {"items": _rows("SELECT * FROM search_providers ORDER BY name")}


@router.post("/providers/probe")
def probe_providers():
    from ..research import providers_probe as pp
    return pp.probe_all()
