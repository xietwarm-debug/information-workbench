"""把 `adapter` / `alt_endpoints` / `endpoint_kind` 三个我新加的键也折进既有字段。

schema 契约是 52 字段（44 第一轮 + 7 扩展 + discovery_method_raw）。R2-01 的"派生端点"
信息不该改变字段集，因此：
  * `alt_endpoints` → 已有 `collection_endpoints`（保留全部候选端点，主端点放第一）；
  * `endpoint_kind` / `adapter` → 折进 `notes`（形如 `endpoint_kind=github_releases;adapter=github_releases`）。
"""
import json
import sys
from pathlib import Path

ROOT = Path(r"E:\Work\search\iw-v062")
sys.path.insert(0, str(ROOT / "research/v0.6.2/round2/scripts"))
import r2_schema as S  # noqa: E402

NORM = ROOT / "research/v0.6.2/round2/data/round2_normalized.json"
recs = json.loads(NORM.read_text(encoding="utf-8"))
allowed = set(S.R2_FIELDS)

fixed = 0
for r in recs:
    extra_alt = r.pop("alt_endpoints", None)
    kind = r.pop("endpoint_kind", None)
    adapter = r.pop("adapter", None)

    # 端点候选合并进 collection_endpoints（去重且保持顺序，主端点在首位）
    if extra_alt:
        eps = list(r.get("collection_endpoints") or [])
        for e in extra_alt:
            if e and e not in eps:
                eps.append(e)
        r["collection_endpoints"] = eps

    if kind or adapter:
        extra = "endpoint_kind=%s;adapter=%s" % (kind or "", adapter or "")
        prev = (r.get("notes") or "").strip()
        r["notes"] = (prev + "；" + extra) if prev else extra

    missing = allowed - set(r.keys())
    for k in missing:
        r[k] = None
    for k in list(set(r.keys()) - allowed):
        r.pop(k, None)
    fixed += 1

counts = {len(r) for r in recs}
print("records:", len(recs), "field counts:", counts,
      "all match schema:", counts == {52})
NORM.write_text(json.dumps(recs, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
