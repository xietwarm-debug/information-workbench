from __future__ import annotations
import json
import sqlite3

DB = r"E:\Work\search\iw-v062\data\runtime\workbench.db"
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
print("== import_batches")
cols = [r[1] for r in con.execute("pragma table_info(import_batches)")]
print(cols)
for r in con.execute("select * from import_batches order by rowid"):
    d = dict(r)
    for k in list(d):
        if isinstance(d[k], str) and len(d[k]) > 120:
            d[k] = d[k][:120] + "..."
    print(d)
print()
print("== sample notes of registry_sources (provenance)")
for r in con.execute("select source_id, notes, created_at, created_by from registry_sources limit 5"):
    print(dict(r))
print()
MR = r"E:\Work\search\iw-v062\research\v0.6.1\fusion\out\merged_registry.json"
data = json.load(open(MR, encoding="utf-8"))
print(type(data), (list(data)[:10] if isinstance(data, dict) else len(data)))
if isinstance(data, dict):
    for k, v in data.items():
        print(k, type(v), (len(v) if hasattr(v, "__len__") else v))
