from __future__ import annotations
import json

MR = r"E:\Work\search\iw-v062\research\v0.6.1\fusion\out\merged_registry.json"
data = json.load(open(MR, encoding="utf-8"))
print(len(data))
r = data[0]
print(json.dumps(r, ensure_ascii=False, indent=1)[:4000])
print("---- all keys union")
keys = sorted({k for rec in data for k in rec})
print(keys)
print("---- dup source_id?", len(data) - len({rec.get("source_id") for rec in data}))
print("---- orgs", len({rec.get("organization_id") for rec in data}))
print("---- groups", len({rec.get("source_group_id") for rec in data}))
