"""汇总 Stage G 的最终数字（全部直接查库/查记录文件，不手写）。"""
import json
import sqlite3
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
DB = REPO / "data/runtime/workbench.db"
con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row

BASE = 2571  # v0.6 结束时最大 article_id


def one(sql, *a):
    return con.execute(sql, a).fetchone()[0]


out = {}
out["db"] = {
    "articles_total": one("SELECT COUNT(*) FROM articles"),
    "registry_sources": one("SELECT COUNT(*) FROM registry_sources"),
    "registry_enabled": one("SELECT COUNT(*) FROM registry_sources WHERE enabled=1"),
    "registry_active": one("SELECT COUNT(*) FROM registry_sources WHERE status='active'"),
    "publishers": one("SELECT COUNT(*) FROM publisher"),
    "channels": one("SELECT COUNT(*) FROM channel"),
    "endpoints": one("SELECT COUNT(*) FROM endpoint"),
    "events": one("SELECT COUNT(*) FROM events"),
    "event_articles": one("SELECT COUNT(*) FROM event_articles"),
    "weak_signals": one("SELECT COUNT(*) FROM weak_signals"),
    "material_links": one("SELECT COUNT(*) FROM material_links"),
    "source_health": one("SELECT COUNT(*) FROM source_health"),
    "probe_runs": one("SELECT COUNT(*) FROM probe_runs"),
}
out["new_materials"] = {
    "articles_after_v06_baseline": one("SELECT COUNT(*) FROM articles WHERE article_id > ?", BASE),
    "with_body": one("SELECT COUNT(*) FROM articles WHERE article_id > ? AND length(COALESCE(clean_content,''))>0", BASE),
    "eligible_tier": one("SELECT COUNT(*) FROM articles WHERE article_id > ? AND COALESCE(value_tier,'U') IN ('S','A','B','C')", BASE),
    "no_published_at": one("SELECT COUNT(*) FROM articles WHERE article_id > ? AND published_at IS NULL", BASE),
    "backfill_flagged": one("SELECT COUNT(*) FROM articles WHERE article_id > ? AND COALESCE(time_state,'')='BACKFILL'", BASE),
    "by_tier": [tuple(r) for r in con.execute(
        "SELECT COALESCE(value_tier,'U'), COUNT(*) FROM articles WHERE article_id>? GROUP BY 1 ORDER BY 2 DESC", (BASE,))],
    "by_source": [dict(r) for r in con.execute("""
        SELECT json_extract(source_metadata,'$.registry_source_id') sid,
               json_extract(source_metadata,'$.provider') provider,
               COUNT(*) c, ROUND(AVG(length(COALESCE(clean_content,'')))) avg_body,
               SUM(CASE WHEN published_at IS NULL THEN 1 ELSE 0 END) no_date
        FROM articles WHERE article_id>? GROUP BY 1,2 ORDER BY c DESC""", (BASE,))],
    "provenance_complete": one(
        "SELECT COUNT(*) FROM articles WHERE article_id>? AND "
        "json_extract(source_metadata,'$.registry_source_id') IS NOT NULL", BASE),
}
out["registry_status"] = [tuple(r) for r in con.execute(
    "SELECT status, COUNT(*) FROM registry_sources GROUP BY 1 ORDER BY 2 DESC")]
out["enabled_list"] = [dict(r) for r in con.execute(
    "SELECT source_id, display_name, status, endpoint_kind, poll_interval_minutes, next_run_at "
    "FROM registry_sources WHERE enabled=1 ORDER BY source_id")]
out["admission"] = json.loads((REPO / "research/v0.6.1/records/admission_batches.json")
                              .read_text(encoding="utf-8"))["summary"]
out["stage_c_totals"] = json.loads((REPO / "research/v0.6.1/records/stage_c_final.json")
                                   .read_text(encoding="utf-8"))["totals"]
out["core_catalog"] = json.loads((REPO / "research/v0.6.1/records/core_catalog.json")
                                 .read_text(encoding="utf-8"))["summary"]

print(json.dumps(out, ensure_ascii=False, indent=1))
(REPO / "research/v0.6.1/records/stage_g_final_numbers.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
