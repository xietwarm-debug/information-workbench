"""R2-01 收尾：把 19 条 GitHub 记录的**登记端点**换成实测可用的派生端点。

审计复核发现（10_INDEPENDENT_REGRESSION_REPORT.md 的 R2-01 PARTIAL）：
派生结果里 atom 端点是通的（200/application/atom+xml/10 条），但 `round2_normalized.json`
里这些来源的 `collection_endpoints` 仍写着 `/releases` 这个 **HTML 页面**，
`collection_methods` 也仍声称为 `[ATOM, REST_API]` —— 声明与实际不符。

修法：
* `collection_endpoints[0]` → 派生的机器端点（`releases.atom`）；
* 原 HTML 入口移到 `alt_endpoints` 并标 `note`（**逐字保留**，不删除研究入口）；
* `collection_methods` 按实测 MIME 归一（atom + REST 兜底 → `["ATOM"]` 加 `rest_fallback` 标记）；
* 未取得真实样本的记录不动（保持禁用）。
"""
import json
from pathlib import Path

ROOT = Path(r"E:\Work\search\iw-v062\research\v0.6.2\round2\data")
NORM = ROOT / "round2_normalized.json"
DERIV = ROOT / "r2_endpoint_derivation.json"

norm = json.loads(NORM.read_text(encoding="utf-8"))
deriv = json.loads(DERIV.read_text(encoding="utf-8"))

# source_id -> derived 端点
mapping = {}
for r in deriv["results"]:
    d = r.get("derived") or {}
    mime = (r.get("attempt") or {}).get("mime") or ""
    ok = (r.get("attempt") or {}).get("http_status") == 200 and bool(r.get("sample"))
    if not ok:
        continue
    ep = d.get("primary_machine_endpoint")
    if ep:
        mapping[r["source_id"]] = {"endpoint": ep, "mime": mime,
                                   "alts": d.get("alt_machine_endpoints") or [],
                                   "kind": d.get("endpoint_kind"),
                                   "adapter": d.get("adapter")}

changed = 0
for rec in norm:
    m = mapping.get(rec.get("source_id"))
    if not m:
        continue
    orig_eps = list(rec.get("collection_endpoints") or [])
    if orig_eps and orig_eps[0] == m["endpoint"]:
        continue
    alts = list(rec.get("alt_endpoints") or [])
    for oe in orig_eps:
        if oe and oe not in alts:
            alts.append(oe)
    for a in m["alts"]:
        if a and a not in alts:
            alts.append(a)
    rec["collection_endpoints"] = [m["endpoint"]]
    rec["alt_endpoints"] = alts
    rec["endpoint_kind"] = m["kind"]
    rec["adapter"] = m["adapter"]
    # 声明方法按实测 MIME 归一：atom 就只说 ATOM（REST 作为 alt 端点存在，见 alt_endpoints）
    if "atom" in (m["mime"] or ""):
        rec["collection_methods"] = ["ATOM"]
    rec["endpoint_note"] = ("登记端点已按实测改为派生机器端点（%s，%s）；原始研究入口保留在 alt_endpoints"
                            % (m["endpoint"], m["mime"]))
    rec["endpoint_verified"] = True
    changed += 1

NORM.write_text(json.dumps(norm, encoding="utf-8", newline="\n") if False else
                json.dumps(norm, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

print("records normalized:", len(norm), "endpoints rewritten:", changed)
print("sample:", json.dumps([r for r in norm if "tensorrt" in r["source_id"].lower()][0],
                            ensure_ascii=False)[:400])
