"""Lead 侧快速概览：Gemini 251 条的结构分布（只读，不改数据）。"""
import json
from collections import Counter
from pathlib import Path

RAW = Path(r"E:\Work\search\information-workbench\research\v0.6.1\gemini_raw")
recs = json.loads((RAW / "02_SOURCE_REGISTRY.json").read_text(encoding="utf-8-sig"))
print("records:", len(recs))

for field in ("domain", "source_type", "authentication", "access_cost", "license",
              "quality_tier", "verification_status", "default_enabled"):
    c = Counter(str(r.get(field)) for r in recs)
    print("\n== %s ==" % field, dict(c.most_common(12)))

print("\n== collection_methods (flat) ==")
mc = Counter()
for r in recs:
    for m in r.get("collection_methods") or []:
        mc[m] += 1
print(dict(mc.most_common(15)))

print("\n== 唯一性 ==")
for f in ("source_id", "publisher_id", "organization_id", "source_group_id"):
    vals = [r.get(f) for r in recs]
    print(f, "distinct", len({v for v in vals if v}), "null", sum(1 for v in vals if not v))

print("\n== default_enabled=true ==")
en = [r for r in recs if r.get("default_enabled") is True]
print("count", len(en))
print(Counter(str(r.get("domain")) for r in en).most_common())
print("\nids:", [r["source_id"] for r in en][:60])

print("\n== 认证 vs 默认启用 ==")
auth_en = Counter((str(r.get("authentication")), bool(r.get("default_enabled"))) for r in recs)
for k, v in sorted(auth_en.items(), key=lambda x: -x[1]):
    print(k, v)

print("\n== 端点数量 ==")
ec = Counter(len(r.get("collection_endpoints") or []) for r in recs)
print(dict(sorted(ec.items())))
print("no endpoint:", sum(1 for r in recs if not (r.get("collection_endpoints"))) )
print("no publication_url:", sum(1 for r in recs if not r.get("publication_url")))
