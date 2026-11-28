#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_audit.py —— Stage 0 系统真实状态审计（不改数据，只读 + 启动探测）"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "evidence" / "v0.4.1"
OUT.mkdir(parents=True, exist_ok=True)
DB = ROOT / "data" / "runtime" / "workbench.db"

rep: dict = {"generated_at": datetime.now(timezone.utc).isoformat(), "stage": "Stage 0 audit"}

# ---------------------------------------------------------------- 1 数据库
con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row


def q(sql, p=()):
    try:
        return con.execute(sql, p).fetchone()[0]
    except Exception as e:  # noqa: BLE001
        return "ERR:%s" % str(e)[:60]


tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
rep["db"] = {
    "path": str(DB), "size_mb": round(DB.stat().st_size / 1048576, 1),
    "tables": len(tables),
    "alembic_head": q("SELECT version_num FROM alembic_version"),
    "articles": q("SELECT COUNT(*) FROM articles"),
    "articles_by_method": {r[0] or "NULL": r[1] for r in con.execute(
        "SELECT discovery_method, COUNT(*) FROM articles GROUP BY 1")},
    "events": q("SELECT COUNT(*) FROM events WHERE COALESCE(merged_into,'')=''"),
    "events_multi_article": q("SELECT COUNT(*) FROM events WHERE article_count>=2 "
                              "AND COALESCE(merged_into,'')=''"),
    "events_multi_source": q("SELECT COUNT(*) FROM events WHERE independent_source_count>=2 "
                             "AND COALESCE(merged_into,'')=''"),
    "claims": q("SELECT COUNT(*) FROM event_claims"),
    "claims_with_evidence": q("SELECT COUNT(*) FROM event_claims WHERE "
                              "COALESCE(json_array_length(support_article_ids),0)>0"),
    "event_updates": q("SELECT COUNT(*) FROM event_updates"),
    "updates_material": q("SELECT COUNT(*) FROM event_updates WHERE is_material=1"),
    "search_tasks": q("SELECT COUNT(*) FROM search_tasks"),
    "tasks_by_status": {r[0]: r[1] for r in con.execute(
        "SELECT status, COUNT(*) FROM search_tasks GROUP BY 1")},
    "search_queries": q("SELECT COUNT(*) FROM search_queries"),
    "search_results": q("SELECT COUNT(*) FROM search_results"),
    "evidence_discoveries": q("SELECT COUNT(*) FROM evidence_discoveries"),
    "evidence_independent": q("SELECT COUNT(*) FROM evidence_discoveries "
                              "WHERE is_independent=1"),
    "gaps": q("SELECT COUNT(*) FROM research_gaps"),
    "gaps_by_status": {r[0]: r[1] for r in con.execute(
        "SELECT status, COUNT(*) FROM research_gaps GROUP BY 1")},
    "source_candidates": q("SELECT COUNT(*) FROM source_candidates"),
    "cand_by_status": {r[0]: r[1] for r in con.execute(
        "SELECT status, COUNT(*) FROM source_candidates GROUP BY 1")},
    "cand_channels": q("SELECT COUNT(*) FROM source_candidate_channels"),
    "subscriptions": q("SELECT COUNT(*) FROM subscriptions"),
    "topics": q("SELECT COUNT(*) FROM topics"),
    "ai_usage_today": q("SELECT COALESCE(SUM(credits),0) FROM ai_usage_logs "
                        "WHERE date(created_at)=date('now')"),
}

# 溯源完整性（§11 的核心问题）
rep["provenance"] = {
    "discovered_articles": q("SELECT COUNT(*) FROM articles WHERE discovery_method IS NOT NULL "
                             "AND discovery_method<>'SUBSCRIPTION'"),
    "with_task_id": q("SELECT COUNT(*) FROM articles WHERE search_task_id IS NOT NULL"),
    "with_query_id": q("SELECT COUNT(*) FROM articles WHERE search_query_id IS NOT NULL"),
    "with_result_id": q("SELECT COUNT(*) FROM articles WHERE search_result_id IS NOT NULL")
    if "search_result_id" in {c[1] for c in con.execute("PRAGMA table_info(articles)")} else "NO_COLUMN",
    "with_provider": q("SELECT COUNT(*) FROM articles WHERE search_provider IS NOT NULL"),
    "with_published_at": q("SELECT COUNT(*) FROM articles WHERE discovery_method='EVENT_SEARCH' "
                           "AND published_at IS NOT NULL"),
    "with_identity": q("SELECT COUNT(*) FROM articles WHERE source_identity IS NOT NULL"),
}
con.close()

# ---------------------------------------------------------------- 2 调度器（真实启动）
os.environ["IW_SCHEDULER"] = "true"
sched_info: dict = {"registered": [], "error": None}
try:
    from app.scheduler import runner as sched_mod
    rep["scheduler_module"] = {"start": hasattr(sched_mod, "start"),
                               "stop": hasattr(sched_mod, "stop"),
                               "jobs": [n for n in dir(sched_mod) if n.startswith("_job_")]}
except Exception as e:  # noqa: BLE001
    rep["scheduler_module"] = {"error": str(e)[:300]}

# 静态枚举 add_job 的 id
src = (ROOT / "backend/app/scheduler/runner.py").read_text(encoding="utf-8")
import re
ids = re.findall(r'id="([a-z_]+)"', src)
rep["scheduler_registered_ids_in_code"] = sorted(set(ids))
rep["scheduler_missing_ids"] = sorted(
    {"collect", "ai_batch", "event_cluster", "event_facts", "fts_sync",
     "research_worker", "topic_search", "source_verify", "brief"} - set(ids))

# ---------------------------------------------------------------- 3 模型/搜索服务
try:
    from app.analysis.client import usage_snapshot
    from app.services.settings_service import ai_runtime_config
    cfg = ai_runtime_config()
    rep["ai"] = {"runtime": {k: cfg.get(k) for k in
                             ("enabled", "daily_cost_limit_usd", "daily_credit_limit",
                              "semantic_recall", "event_cluster_batch", "event_facts_batch")},
                 "usage": {k: usage_snapshot().get(k) for k in
                           ("credits_today", "remaining_credits", "calls_today",
                            "success_rate_pct")}}
except Exception as e:  # noqa: BLE001
    rep["ai"] = {"error": str(e)[:200]}

try:
    from app.research import providers as prov
    r = prov.SearchRouter()
    rep["search"] = {p.name: {"available": p.available(),
                              "requires_credentials": bool(getattr(p, "requires_credentials", False))}
                     for p in r.providers}
except Exception as e:  # noqa: BLE001
    rep["search"] = {"error": str(e)[:200]}

(OUT / "stage0_audit.json").write_text(json.dumps(rep, ensure_ascii=False, indent=1, default=str),
                                       encoding="utf-8")
print(json.dumps(rep, ensure_ascii=False, indent=1, default=str)[:6000])
