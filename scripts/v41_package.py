#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_package.py —— 生成脱敏快照 + 打包 information-workbench-v0.4.1.zip"""
from __future__ import annotations

import shutil
import sqlite3
import subprocess
import sys
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
EV = ROOT / "evidence" / "v0.4.1"
EV.mkdir(parents=True, exist_ok=True)
DB = ROOT / "data" / "runtime" / "workbench.db"

# ---------------- 1) 脱敏快照
snap = EV / "db_snapshot_desensitized.db"
if snap.exists():
    snap.unlink()
src = sqlite3.connect(str(DB), timeout=90)
dst = sqlite3.connect(str(snap))
with dst:
    src.backup(dst)
src.close()
tables = {r[0] for r in dst.execute("SELECT name FROM sqlite_master WHERE type='table'")}
with dst:
    for t in ("notes", "user_article_state", "user_event_state", "event_watchlist"):
        if t in tables:
            dst.execute("DELETE FROM %s" % t)
    for t, cols in (("ai_usage_logs", ("error",)), ("search_tasks", ("error",)),
                    ("search_results", ("failure_reason",))):
        if t in tables:
            have = {c[1] for c in dst.execute("PRAGMA table_info(%s)" % t)}
            for c in cols:
                if c in have:
                    dst.execute("UPDATE %s SET %s='[redacted]' WHERE %s IS NOT NULL"
                                % (t, c, c))
    # 清空可能含密钥的配置
    if "app_settings" in tables:
        try:
            dst.execute("UPDATE app_settings SET value='{}' WHERE key='search'")
        except Exception:  # noqa: BLE001
            pass
dst.execute("VACUUM")
dst.close()
size_mb = round(snap.stat().st_size / 1048576, 1)
blob = snap.read_bytes()
print("snapshot: %.1f MB | sk-Leak=%d" % (size_mb, blob.count(b"sk-" + b"Fork7")))

# ---------------- 2) 版本号
p = ROOT / "backend" / "app" / "config.py"
s = p.read_text(encoding="utf-8").replace('version: str = "0.4.0"', 'version: str = "0.4.1"')
p.write_text(s, encoding="utf-8")
p = ROOT / "frontend" / "package.json"
s = p.read_text(encoding="utf-8").replace('"version": "0.4.0"', '"version": "0.4.1"')
p.write_text(s, encoding="utf-8")

# ---------------- 3) 打包（沿用现有 package.py 的排除规则，替换目标与清单）
pkg = ROOT / "scripts" / "package.py"
s = pkg.read_text(encoding="utf-8")
s = s.replace("information-workbench-v0.4.zip", "information-workbench-v0.4.1.zip")
s = s.replace('"evidence/v0.4/real_research_batch.json",',
              '"evidence/v0.4.1/stage0_audit.json",\n'
              '            "evidence/v0.4.1/live_scheduler_test.json",\n'
              '            "evidence/v0.4.1/five_cases_summary.json",\n'
              '            "evidence/v0.4.1/search_benchmark_20q.json",\n'
              '            "evidence/v0.4.1/provenance_repair.json",\n'
              '            "evidence/v0.4.1/task_repair.json",\n'
              '            "evidence/v0.4.1/cluster_diagnosis.json",\n'
              '            "evidence/v0.4.1/cluster_before_after.json",\n'
              '            "evidence/v0.4.1/reference_review.json",\n'
              '            "evidence/v0.4.1/source_onboarding.json",\n'
              '            "evidence/v0.4.1/ux_clickthrough.md",\n'
              '            "evidence/v0.4.1/real_research_batch.json",')
s = s.replace('"scripts/v4_finalize.py",',
              '"scripts/v41_audit.py", "scripts/v41_live_test.py",\n'
              '            "scripts/v41_five_cases.py", "scripts/v41_search_bench.py",\n'
              '            "scripts/v41_repair_provenance.py", "scripts/v41_repair_tasks.py",\n'
              '            "scripts/v41_onboard_source.py", "scripts/v41_docs.py",\n'
              '            "scripts/v41_docs2.py", "scripts/v41_docs3.py",\n'
              '            "scripts/v4_finalize.py",')
s = s.replace('"backend/tests/test_research_v040.py",',
              '"backend/tests/test_research_v040.py",\n'
              '            "backend/tests/test_v041_state_machine.py",')
s = s.replace('"docs/v0.4/00_RELEASE_SUMMARY.md",',
              '"docs/v0.4.1/00_RELEASE_SUMMARY.md",\n'
              '            "docs/v0.4.1/01_SYSTEM_REALITY_AUDIT.md",\n'
              '            "docs/v0.4.1/02_DEFECTS_AND_FIXES.md",\n'
              '            "docs/v0.4.1/03_SEARCH_AND_CLUSTERING_QUALITY.md",\n'
              '            "docs/v0.4.1/04_FIVE_REAL_EVENT_CASES.md",\n'
              '            "docs/v0.4.1/05_AUTOMATED_RUNTIME_TEST.md",\n'
              '            "docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md",\n'
              '            "docs/v0.4.1/07_KNOWN_LIMITATIONS.md",\n'
              '            "docs/v0.4/00_RELEASE_SUMMARY.md",')
pkg.write_text(s, encoding="utf-8")

r = subprocess.run([sys.executable, "-X", "utf8", str(pkg)], cwd=str(ROOT),
                   capture_output=True, text=True, encoding="utf-8", errors="replace")
print(r.stdout[-500:])
print(r.stderr[-400:])

# ---------------- 4) 校验
zp = Path(r"E:\Work\search\information-workbench-v0.4.1.zip")
if zp.exists():
    z = zipfile.ZipFile(zp)
    names = z.namelist()
    print("entries:", len(names))
    print("docs v0.4.1:", len([n for n in names if "docs/v0.4.1/" in n]))
    print("evidence v0.4.1:", len([n for n in names if "evidence/v0.4.1/" in n]))
    print("snapshot in:", any("v0.4.1/db_snapshot_desensitized" in n for n in names))
    print(".env:", [n for n in names if n.endswith("/.env")][:3])
    leaks = [n for n in names
             if n.endswith((".py", ".md", ".json", ".ts", ".tsx", ".csv", ".txt"))
             and (b"sk-" + b"Fork7") in z.read(n)]
    print("secret leak:", leaks[:5])
    print("size MB:", round(zp.stat().st_size / 1048576, 1))
