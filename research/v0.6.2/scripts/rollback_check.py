#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""rollback_check.py —— 两条独立实验，验证 identity_migration.py 的**幂等**与**可回滚**

  Probe A（幂等）：干净副本 → apply → apply → 期望第二次 0 改动（changed_rows=0,
                  group_fk_fixed=0, 源行 0 变化）
  Probe B（回滚）：干净副本 → 快照 → apply（70 行分组外键修正）→ rollback
                  → 期望分组外键与 registry_sources 全部回到迁前值

两条实验分别用自己的库文件与自己的 JSONL 日志，绝不碰主副本与正式审计日志。
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
SCRIPT = REPO / "research" / "v0.6.2" / "scripts" / "identity_migration.py"
SRC_DB = REPO / "data" / "runtime" / "v062_ident.db"
RECORDS = REPO / "research" / "v0.6.2" / "records"
OUT = RECORDS / "identity_rollback_check.json"
PY = sys.executable


def snapshot(db: Path) -> dict:
    con = sqlite3.connect(str(db))
    try:
        groups = {r[0]: r[1] for r in con.execute(
            "SELECT group_id, organization_id FROM source_groups").fetchall()}
        sources = {r[0]: (r[1], r[2], r[3]) for r in con.execute(
            "SELECT source_id, organization_id, publisher_key, independence_key"
            " FROM registry_sources").fetchall()}
    finally:
        con.close()
    return {"groups": groups, "sources": sources}


def run(tag: str, *args: str) -> dict:
    db = RECORDS / ("_probe_%s.db" % tag)
    log = RECORDS / ("_probe_%s.jsonl" % tag)
    res = subprocess.run(
        [PY, "-X", "utf8", str(SCRIPT), "--db", str(db), "--log", str(log),
         "--records", str(RECORDS / ("_probe_%s.json" % tag)),
         "--review-out", str(RECORDS / ("_probe_%s_review.json" % tag)), "--no-backup", *args],
        cwd=str(BACKEND), capture_output=True, text=True,
        env={**os.environ, "PYTHONPATH": str(BACKEND)})
    try:
        parsed = json.loads(res.stdout)
    except Exception:  # noqa: BLE001
        parsed = {"raw_stdout": (res.stdout or "")[-2000:], "raw_stderr": (res.stderr or "")[-2000:]}
    return {"returncode": res.returncode, "out": parsed}


def fresh(tag: str) -> Path:
    db = RECORDS / ("_probe_%s.db" % tag)
    for path in (db, RECORDS / ("_probe_%s.jsonl" % tag)):
        if path.exists():
            path.unlink()
    shutil.copy2(SRC_DB, db)
    return db


def main() -> int:
    # ---------------- Probe A：幂等
    db_a = fresh("idem")
    a1 = run("idem", "--apply")
    snap_a1 = snapshot(db_a)
    a2 = run("idem", "--apply")
    snap_a2 = snapshot(db_a)
    idem_changed = [s for s in snap_a1["sources"] if snap_a1["sources"][s] != snap_a2["sources"].get(s)]

    # ---------------- Probe B：回滚
    db_b = fresh("rollback")
    before_b = snapshot(db_b)
    b1 = run("rollback", "--apply")
    after_apply = snapshot(db_b)
    b2 = run("rollback", "--rollback")
    after_rollback = snapshot(db_b)

    group_changed = [g for g in before_b["groups"]
                     if before_b["groups"][g] != after_apply["groups"].get(g)]
    source_changed = [s for s in before_b["sources"]
                      if before_b["sources"][s] != after_apply["sources"].get(s)]
    groups_back = [g for g in before_b["groups"]
                   if after_rollback["groups"].get(g) == before_b["groups"][g]]
    sources_back = [s for s in before_b["sources"]
                    if after_rollback["sources"].get(s) == before_b["sources"][s]]

    idem_ok = (a2["out"].get("counts", {}).get("changed_rows") == 0
               and a2["out"].get("counts", {}).get("group_fk_fixed") == 0
               and not idem_changed)
    rollback_ok = (len(groups_back) == len(before_b["groups"])
                   and len(sources_back) == len(before_b["sources"]))

    report = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "migration_script": "research/v0.6.2/scripts/identity_migration.py",
        "probe_databases": {"idempotency": str(db_a), "rollback": str(db_b)},
        "probe_A_idempotency": {
            "apply_1_counts": a1["out"].get("counts"),
            "apply_1_applied": a1["out"].get("applied"),
            "apply_2_counts": a2["out"].get("counts"),
            "apply_2_idempotent_flag": a2["out"].get("idempotent"),
            "source_rows_changed_on_second_apply": len(idem_changed),
            "verdict": "PASS" if idem_ok else "FAIL",
        },
        "probe_B_rollback": {
            "apply_counts": b1["out"].get("counts"),
            "group_rows_changed_on_apply": len(group_changed),
            "source_rows_changed_on_apply": len(source_changed),
            "rollback_result": b2["out"],
            "groups_equal_to_pre_migration": len(groups_back),
            "groups_total": len(before_b["groups"]),
            "sources_equal_to_pre_migration": len(sources_back),
            "sources_total": len(before_b["sources"]),
            "verdict": "PASS" if rollback_ok else "FAIL",
        },
    }
    report["verdict"] = ("PASS" if idem_ok and rollback_ok
                         else ("FAIL_IDEMPOTENCY" if not idem_ok else "FAIL_ROLLBACK"))
    OUT.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps({k: report[k] for k in
                      ("verdict", "probe_A_idempotency", "probe_B_rollback")},
                     ensure_ascii=False, indent=1)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
