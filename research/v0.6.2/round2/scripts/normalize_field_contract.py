"""把 R2 归一化记录恢复成"统一 52 字段"（schema 契约），端点派生信息折进既有字段。

上一版我在记录里加了 `endpoint_note` / `endpoint_verified` 两个新键 → 字段数 52→57，
把 `test_v062_round2.py::test_schema_is_52_fields_and_round1_compatible` 打破。
按 R2-02 的验收（"107 条均通过统一 schema 校验"），**不能靠改测试**，
所以把这两条信息折进既有的 `notes` 字段，保持字段集不变。
"""
import json
from pathlib import Path

NORM = Path(r"E:\Work\search\iw-v062\research\v0.6.2\round2\data\round2_normalized.json")
recs = json.loads(NORM.read_text(encoding="utf-8"))

# 1) 收集"基准字段集"：取第一条不含临时键的记录
base_keys = None
for r in recs:
    ks = set(r.keys()) - {"endpoint_note", "endpoint_verified"}
    if base_keys is None or len(ks) > len(base_keys):
        base_keys = ks
print("base field count:", len(base_keys))

# 2) 折进 notes、删掉临时键、对齐字段集
for r in recs:
    note = r.pop("endpoint_note", None)
    verified = r.pop("endpoint_verified", None)
    if note:
        prev = (r.get("notes") or "").strip()
        add = note + ("（端到端样本已实测）" if verified else "")
        r["notes"] = (prev + "；" + add) if prev else add
    missing = base_keys - set(r.keys())
    for k in missing:
        r[k] = None
    extra = set(r.keys()) - base_keys
    for k in extra:
        r.pop(k, None)

counts = {len(r.keys()) for r in recs}
print("field counts after:", counts)
NORM.write_text(json.dumps(recs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print("written")
