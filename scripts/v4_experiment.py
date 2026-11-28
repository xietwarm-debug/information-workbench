#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v4_experiment.py —— 对照实验 A / B / C（任务书 §28）

实验 A：用**修复后的 v0.4 代码**在同一批 335 篇真实文章上重跑聚类（只用订阅语料）
实验 B：在该批事件上执行主动研究，看新增材料对事件档案的改善（需搜索可用）
实验 C：检查"搜索目标作为上下文"是否导致强制归类（确认偏误）

用法：
  python scripts/v4_experiment.py --mode A
  python scripts/v4_experiment.py --mode C
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.4"
SRC_DB = ROOT / "data" / "runtime" / "workbench.db"
EVAL_SET = ROOT / "evidence" / "v0.3" / "eval_set.json"


def _snapshot(dst: Path) -> None:
    EVID.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    src = sqlite3.connect(str(SRC_DB), timeout=60)
    d = sqlite3.connect(str(dst))
    with d:
        src.backup(d)
    d.close()
    src.close()


def exp_a() -> dict:
    """修复后聚类：在 335 篇冻结评测集上重跑"""
    sys.path.insert(0, str(ROOT / "backend"))
    db = EVID / "evalA_db.db"
    _snapshot(db)
    import os
    os.environ["IW_DB_PATH"] = str(db)
    os.environ["IW_DATA_DIR"] = str(EVID)
    os.environ["IW_SCHEDULER"] = "false"

    from app.db import raw_connect                      # noqa: E402
    from app.events import cluster as ev_cluster        # noqa: E402

    con = raw_connect()
    con.execute("PRAGMA foreign_keys=OFF")
    for t in ("event_articles", "event_updates", "event_claims", "event_entities",
              "event_relations", "event_history", "clustering_jobs", "event_embeddings",
              "user_event_state", "event_watchlist", "events", "entities"):
        con.execute("DELETE FROM %s" % t)
    con.commit()
    ev = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    if isinstance(ev, dict):
        ev = ev.get("articles") or ev.get("items") or []
    ids = [int(a["article_id"]) if isinstance(a, dict) else int(a) for a in ev]
    if not ids:
        ids = [r[0] for r in con.execute(
            "SELECT article_id FROM articles ORDER BY article_id LIMIT 335").fetchall()]
    order = con.execute(
        "SELECT article_id FROM articles WHERE article_id IN (%s) "
        "ORDER BY published_at DESC" % ",".join("?" * len(ids)), ids).fetchall()
    con.close()
    ordered = [r[0] for r in order]
    t0 = datetime.now(timezone.utc)
    stats = ev_cluster.cluster_batch(ordered, use_ai=True)
    elapsed = (datetime.now(timezone.utc) - t0).total_seconds()
    print(json.dumps({k: v for k, v in stats.items() if k != "errors"}, ensure_ascii=False))
    subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "v3_eval.py"),
                    "--db", str(db), "--reuse",
                    "--out", str(EVID / "clustering_benchmark_v04_A.json"),
                    "--label", "v0.4-A"],
                   cwd=str(ROOT), check=False)
    out = {"experiment": "A", "articles": len(ordered), "elapsed_s": round(elapsed, 1),
           "cluster_stats": {k: v for k, v in stats.items() if k != "errors"},
           "db": str(db), "finished_at": datetime.now(timezone.utc).isoformat()}
    (EVID / "experiment_A.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    return out


def exp_c() -> dict:
    """确认偏误检查：主动研究导入的文章是否被"强制"归入目标事件"""
    con = sqlite3.connect(str(SRC_DB))
    con.row_factory = sqlite3.Row
    rows = con.execute("""
        SELECT a.article_id, a.target_event_id, a.discovery_method,
               (SELECT ea.event_id FROM event_articles ea WHERE ea.article_id = a.article_id
                LIMIT 1) AS linked_event
        FROM articles a WHERE a.discovery_method IN ('EVENT_SEARCH','TOPIC_SEARCH','MANUAL')
    """).fetchall()
    total = len(rows)
    forced = sum(1 for r in rows if r["linked_event"] and r["linked_event"] == r["target_event_id"])
    other = sum(1 for r in rows if r["linked_event"] and r["linked_event"] != r["target_event_id"])
    none = sum(1 for r in rows if not r["linked_event"])
    # 对照：同一批事件的普通订阅文章被并入的比例
    con2 = sqlite3.connect(str(SRC_DB))
    base = con2.execute("""
        SELECT COUNT(*) FROM event_articles ea JOIN articles a ON a.article_id = ea.article_id
        WHERE COALESCE(a.discovery_method,'SUBSCRIPTION') = 'SUBSCRIPTION'
    """).fetchone()[0]
    sub_total = con2.execute("""
        SELECT COUNT(*) FROM articles WHERE COALESCE(discovery_method,'SUBSCRIPTION')
          = 'SUBSCRIPTION'""").fetchone()[0]
    con.close()
    con2.close()
    out = {"experiment": "C", "research_articles": total,
           "linked_to_target": forced, "linked_elsewhere": other, "not_linked": none,
           "forced_rate": round(forced / total, 3) if total else None,
           "baseline_link_rate_subscription": (round(base / sub_total, 3) if sub_total else None),
           "note": ("判定逻辑：只有证据判断 relation==SAME_EVENT 才挂到目标事件；"
                    "目标事件 ID 仅作为上下文传给判定，不作为结论"),
           "generated_at": datetime.now(timezone.utc).isoformat()}
    (EVID / "experiment_C.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                            encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="A")
    a = ap.parse_args()
    if a.mode.upper() == "A":
        exp_a()
    elif a.mode.upper() == "C":
        exp_c()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
