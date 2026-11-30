"""临时探针：读取运行库结构（只读）。"""
from __future__ import annotations
import json
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else r"E:\Work\search\iw-v062\data\runtime\workbench.db"
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
tabs = [r[0] for r in con.execute("select name from sqlite_master where type='table' order by name")]
print("tables", len(tabs))
for t in ["registry_sources", "organizations", "source_groups", "source_group_members",
          "registry_channels", "publisher", "articles", "subscriptions", "import_batches",
          "source_identities", "domain_taxonomy", "source_health"]:
    if t in tabs:
        print(t, con.execute("select count(*) from " + t).fetchone()[0])
print("alembic", con.execute("select version_num from alembic_version").fetchall() if "alembic_version" in tabs else None)
print()
for t in ("registry_sources", "organizations", "source_groups"):
    if t not in tabs:
        continue
    cols = [r[1] for r in con.execute("pragma table_info(%s)" % t)]
    print("==", t, cols)
    for r in con.execute("select * from %s limit 2" % t):
        print(dict(r))
    print()
