"""
research/stats.py —— 用量与效果统计（单位有效证据成本等）
research/report.py 需要的结构化数据也在这里产出。
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..db import raw_connect


def _rows(sql: str, params=()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _one(sql: str, params=()):
    con = raw_connect()
    try:
        r = con.execute(sql, params).fetchone()
        return r[0] if r else None
    finally:
        con.close()


def usage_summary(days: int = 7) -> dict:
    since = "datetime('now', '-%d days')" % int(days)
    rows = _rows("""SELECT kind, COUNT(*) n, COALESCE(SUM(cost_usd),0) usd,
                           COALESCE(SUM(credits),0) credits,
                           SUM(CASE WHEN ok=1 THEN 1 ELSE 0 END) ok_n
                    FROM search_usage_logs WHERE created_at >= %s GROUP BY kind""" % since)
    by_kind = {r["kind"]: r for r in rows}
    tasks = _rows("""SELECT COUNT(*) n, COALESCE(SUM(actual_cost),0) credits,
                            COALESCE(SUM(new_articles),0) articles,
                            COALESCE(SUM(new_evidence),0) evidence,
                            COALESCE(SUM(queries_used),0) queries,
                            COALESCE(SUM(pages_fetched),0) pages
                     FROM search_tasks WHERE created_at >= %s""" % since)[0]
    ev = tasks["evidence"] or 0
    return {"days": days, "by_kind": by_kind, "tasks": tasks,
            "credits_per_evidence": round(tasks["credits"] / ev, 3) if ev else None,
            "credits_per_article": (round(tasks["credits"] / tasks["articles"], 3)
                                    if tasks["articles"] else None),
            "pages_per_task": (round(tasks["pages"] / tasks["n"], 2) if tasks["n"] else None)}


def overall() -> dict:
    gaps = _rows("SELECT status, COUNT(*) n FROM research_gaps GROUP BY 1")
    gap_by_status = {r["status"]: r["n"] for r in gaps}
    total = sum(gap_by_status.values())
    resolved = gap_by_status.get("RESOLVED", 0)
    partial = gap_by_status.get("PARTIALLY_RESOLVED", 0)
    tasks = _one("SELECT COUNT(*) FROM search_tasks") or 0
    completed = _one("SELECT COUNT(*) FROM search_tasks WHERE status='COMPLETED'") or 0
    results = _one("SELECT COUNT(*) FROM search_results") or 0
    accepted = _one("SELECT COUNT(*) FROM search_results WHERE decision='ACCEPT'") or 0
    imported = _one("SELECT COUNT(*) FROM articles WHERE discovery_method IN "
                    "('EVENT_SEARCH','TOPIC_SEARCH','SOURCE_DISCOVERY','MANUAL')") or 0
    discoveries_total = _one("SELECT COUNT(*) FROM evidence_discoveries") or 0
    eff_pred = (
        "COALESCE(final_evidence_class, evidence_class, 'RELATED_MATERIAL') IN "
        "('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION','CONTRADICTING_EVIDENCE',"
        "'CORRECTION','CORRECTION_EVIDENCE') AND COALESCE(quote_verified, 0) = 1"
    )
    discoveries = _one(f"SELECT COUNT(*) FROM evidence_discoveries WHERE {eff_pred}") or 0
    independent = _one(
        f"SELECT COUNT(*) FROM evidence_discoveries WHERE is_independent=1 AND {eff_pred}"
    ) or 0
    cands = _rows("SELECT status, COUNT(*) n FROM source_candidates GROUP BY 1")
    cand_by_status = {r["status"]: r["n"] for r in cands}
    spent = _one("SELECT COALESCE(SUM(actual_cost),0) FROM search_tasks") or 0.0
    return {
        "tasks": tasks, "tasks_completed": completed,
        "search_results": results, "accepted_results": accepted,
        "accepted_rate": round(accepted / results, 3) if results else None,
        "imported_articles": imported,
        "evidence_discoveries": discoveries,
        "evidence_discoveries_total_rows": discoveries_total,
        "independent_evidence": independent,
        "gaps_total": total, "gaps_resolved": resolved, "gaps_partial": partial,
        "gap_by_status": gap_by_status,
        "gap_resolution_rate": (round((resolved + partial) / total, 3) if total else None),
        "candidates_total": sum(cand_by_status.values()),
        "candidates_by_status": cand_by_status,
        "search_credits_spent": round(spent, 3),
        "credits_per_evidence": (round(spent / discoveries, 3) if discoveries else None),
        "generated_at": datetime.now(timezone.utc).isoformat(),
    }
