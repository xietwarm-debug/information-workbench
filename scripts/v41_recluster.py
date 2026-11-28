#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_recluster.py —— 在同一份库快照上重跑 335 篇评测集聚类，再用 v3_eval.py 打分

做法与 scripts/v4_experiment.py --mode A 完全一致（复制库快照 → 清空事件层 →
按 published_at DESC 顺序重跑 cluster_batch → v3_eval.py --reuse 打分），
只是把输出路径参数化，用于 v0.4.1 的"修复前 / 修复后"两轮对照。

用法：
  python -X utf8 scripts/v41_recluster.py \
      --db evidence/v0.4.1/evalA_before.db \
      --bench evidence/v0.4.1/benchmark_before.json --label v0.4.1-before
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_DB = ROOT / "data" / "runtime" / "workbench.db"
EVAL_SET = ROOT / "evidence" / "v0.3" / "eval_set.json"

TABLES = ("event_articles", "event_updates", "event_claims", "event_entities",
          "event_relations", "event_history", "clustering_jobs", "event_embeddings",
          "user_event_state", "event_watchlist", "events", "entities")


def _snapshot(dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        dst.unlink()
    src = sqlite3.connect(str(SRC_DB), timeout=60)
    d = sqlite3.connect(str(dst))
    with d:
        src.backup(d)
    d.close()
    src.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--bench", required=True)
    ap.add_argument("--label", required=True)
    ap.add_argument("--use-ai", type=int, default=1)
    a = ap.parse_args()

    db = Path(a.db).resolve()
    bench = Path(a.bench).resolve()
    _snapshot(db)
    os.environ["IW_DB_PATH"] = str(db)
    os.environ["IW_DATA_DIR"] = str(db.parent)
    os.environ["IW_SCHEDULER"] = "false"
    sys.path.insert(0, str(ROOT / "backend"))

    from app.db import raw_connect                      # noqa: E402
    from app.events import cluster as ev_cluster        # noqa: E402

    con = raw_connect()
    con.execute("PRAGMA foreign_keys=OFF")
    for t in TABLES:
        con.execute("DELETE FROM %s" % t)
    con.commit()
    ev = json.loads(EVAL_SET.read_text(encoding="utf-8"))
    if isinstance(ev, dict):
        ev = ev.get("articles") or ev.get("items") or []
    ids = [int(x["article_id"]) if isinstance(x, dict) else int(x) for x in ev]
    order = con.execute(
        "SELECT article_id FROM articles WHERE article_id IN (%s) "
        "ORDER BY published_at DESC" % ",".join("?" * len(ids)), ids).fetchall()
    con.close()
    ordered = [r[0] for r in order]
    print("snapshot:", db, "articles:", len(ordered), flush=True)
    t0 = datetime.now(timezone.utc)
    stats = ev_cluster.cluster_batch(ordered, use_ai=bool(a.use_ai),
                                     progress=lambda i, n, s: print(
                                         "  %d/%d decisions=%s" % (i, n, s["decisions"]),
                                         flush=True))
    elapsed = (datetime.now(timezone.utc) - t0).total_seconds()
    print("cluster stats:", json.dumps({k: v for k, v in stats.items() if k != "errors"},
                                       ensure_ascii=False), flush=True)
    subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "v3_eval.py"),
                    "--db", str(db), "--reuse", "--out", str(bench), "--label", a.label],
                   cwd=str(ROOT), check=False)
    out = {"label": a.label, "articles": len(ordered), "elapsed_s": round(elapsed, 1),
           "db": str(db), "benchmark": str(bench),
           "cluster_stats": {k: v for k, v in stats.items() if k != "errors"},
           "finished_at": datetime.now(timezone.utc).isoformat()}
    (bench.parent / ("%s_run.json" % a.label)).write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
