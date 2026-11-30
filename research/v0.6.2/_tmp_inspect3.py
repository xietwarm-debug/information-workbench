import sqlite3, json, os, sys
ROOT = r"E:\Work\search\iw-v062"
p = ROOT + r"\research\v0.6.1\fusion\out\merged_registry_with_probes.json"
d = json.load(open(p, encoding="utf-8"))
print("records:", len(d))
print("keys:", sorted(d[0].keys()))
print(json.dumps({k: d[0][k] for k in ("source_id","organization_id","publisher_id","source_group_id","independence_key","publisher_role","group_reason","publisher_name","organization_name","endpoint") if k in d[0]}, ensure_ascii=False, indent=1))
for r in d:
    if r.get("publisher_name") in ("Alibaba Cloud", "World Bank", "Papers with Code", "Cell Press", "The Lancet"):
        print(json.dumps({k: r.get(k) for k in ("source_id","organization_id","publisher_id","publisher_name","organization_name","source_group_id","publisher_role","group_reason","endpoint","notes")}, ensure_ascii=False))
