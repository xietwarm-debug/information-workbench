"""DEP-01 before-evidence: 空库安装后的注册中心/身份计数（只读）。"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

OUT = Path(r"E:\Work\search\iw-v062\research\v0.6.2\records\deploy_repro")


def counts(db: str) -> dict:
    con = sqlite3.connect(db)
    tabs = {r[0] for r in con.execute("select name from sqlite_master where type='table'")}
    out = {"db": db, "tables": len(tabs)}
    for t in ("registry_sources", "organizations", "source_groups", "source_group_members",
              "registry_channels", "publisher", "channel", "endpoint", "articles",
              "subscriptions", "import_batches", "source_health"):
        out[t] = con.execute("select count(*) from " + t).fetchone()[0] if t in tabs else None
    out["alembic_version"] = (con.execute("select version_num from alembic_version").fetchone()[0]
                             if "alembic_version" in tabs else None)
    out["quick_check"] = con.execute("pragma quick_check").fetchone()[0]
    con.close()
    return out


if __name__ == "__main__":
    out_name = "dep01_before_counts.json"
    argv = sys.argv[1:]
    if argv and argv[0].startswith("--out="):
        out_name = argv[0].split("=", 1)[1]
        argv = argv[1:]
    dbs = argv or [
        r"E:\Work\search\iw-v062\data\runtime\v062_deploy_empty.db",
        r"E:\Work\search\iw-v062\data\runtime\workbench.db",
    ]
    res = {"note": "DEP-01 计数证据（只读 SQL 复算）",
           "dbs": [counts(d) for d in dbs]}
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / out_name).write_text(
        json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
