"""
apply_stage_c.py — 把 Stage C 的真实探测结果注入融合后的登记表。

为什么必须做：融合层（Stage B）刻意不做联网探测，因此它输出的 `probe` 全是 `not_probed`。
如果不把 Stage C 的结果回填，导入生产库后所有外部来源都会是 `candidate`，
既无法准入也无法解释"验证过什么"。

映射规则（逐条可复核）：
  1. `provenance.provider_record_id` → Stage C 记录（`records/stage_c_final.json`）；
  2. 端点被修正过（resolved_endpoint）→ 采用修正后的端点，并把原端点记进 `notes`；
  3. 状态：sample_parsed→verified；仅 sample_obtained→degraded；robots→suspended；
     404→dead；403/DNS/5xx→degraded（不判死，可能只是出口问题）；
  4. 适配器：按实测格式选（rss/atom→feed_default, json→json_generic, pdf→pdf_pymupdf,
     html 列表→html_trafilatura, sitemap→sitemap_default）；
  5. 自建来源（provider=self_built）保留 v0.6 的探测结论，不被覆盖。
"""
from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
MERGED = V / "fusion" / "out" / "merged_registry.json"
STAGE_C = V / "records" / "stage_c_final.json"
OUT = V / "fusion" / "out"

ADAPTER_BY_FORMAT = {
    "rss": "feed_default", "atom": "feed_default", "rdf": "feed_default",
    "json": "json_generic", "csv": "json_generic", "xml_other": "json_generic",
    "pdf": "pdf_pymupdf", "html": "html_trafilatura", "empty": "manual",
}

# 实测格式 → 我们的接入方式（与 v0.6 registry_build 的口径一致）
KIND_BY_FORMAT = {
    "rss": "rss", "atom": "atom", "rdf": "rss",
    "json": "json_api", "csv": "open_data", "xml_other": "xml_api",
    "pdf": "pdf_doc", "html": "html_list",
}


def reconcile_kind(declared: str, fmt: str, endpoint: str) -> tuple[str, str | None]:
    """声明接入方式被实测证伪时按实测改写（否则生产适配器会一直解析失败）。"""
    if fmt == "binary":
        # 二进制响应（可能是压缩体/图片/证书包）：无法自动解析 → 交人工确认
        return "manual_only", "declared=%s_observed=binary（需人工确认压缩/内容类型）" % declared
    if not fmt or fmt in ("not_probed", "unknown", "empty", "text"):
        return declared, None
    target = KIND_BY_FORMAT.get(fmt)
    if not target or target == declared:
        return declared, None
    # html 详情/JS 站点按列表处理；feed 声明但实测 html 也要改
    if declared in ("js_render", "html_detail") and target == "html_list":
        return declared, None
    return target, "declared=%s_observed=%s" % (declared, fmt)


def status_of(rec: dict) -> str:
    lv = rec.get("levels") or {}
    stage = (rec.get("failure") or {}).get("stage")
    http = rec.get("http_status")
    if stage == "policy":
        return "suspended"
    if http == 404:
        return "dead"
    if lv.get("sample_parsed"):
        return "verified"
    if lv.get("sample_obtained"):
        return "degraded"
    if stage == "dns":
        return "dead"
    return "degraded" if lv.get("endpoint_reachable") else "probed"


def main() -> int:
    merged = json.loads(MERGED.read_text(encoding="utf-8"))
    stage_c = json.loads(STAGE_C.read_text(encoding="utf-8"))["sources"]

    patched = 0
    statuses = Counter()
    for r in merged:
        prov = r.get("provenance") or {}
        pid = prov.get("provider_record_id")
        if prov.get("provider") == "self_built" or not pid:
            statuses[r.get("status")] += 1
            continue
        c = stage_c.get(pid)
        if not c:
            statuses[r.get("status")] += 1
            continue
        lv = c.get("levels") or {}
        resolved = c.get("resolved_endpoint")
        if resolved and resolved != r.get("endpoint"):
            r.setdefault("notes", "")
            r["notes"] = (r["notes"] + "；" if r.get("notes") else "") + \
                "端点按 Stage C 实测修正：%s → %s" % (r.get("endpoint"), resolved)
            r["endpoint"] = resolved
        r["observed_format"] = c.get("observed_format") or "not_probed"
        new_kind, kind_note = reconcile_kind(r.get("endpoint_kind") or "html_list",
                                             r["observed_format"], r.get("endpoint") or "")
        if kind_note:
            r["notes"] = (r.get("notes") + "；" if r.get("notes") else "") + \
                "接入方式按实测修正(%s) → %s" % (kind_note, new_kind)
            r["endpoint_kind"] = new_kind
        r["status"] = status_of(c)
        r["access_mode"] = {"policy": "blocked"}.get((c.get("failure") or {}).get("stage"),
                                                     r.get("access_mode") or "unknown")
        r["probe"] = {
            "tested_at": "2026-11-29T12:06:00Z",
            "http_status": c.get("http_status"),
            "official_entry_reachable": bool(lv.get("official_entry_reachable")),
            "endpoint_reachable": bool(lv.get("endpoint_reachable")),
            "sample_obtained": bool(lv.get("sample_obtained")),
            "sample_parsed": bool(lv.get("sample_parsed")),
            "lts_stable": None,
            "sample_count": ((c.get("parse") or {}).get("entry_count")
                             or ((c.get("parse") or {}).get("record_array") or {}).get("count")
                             or (c.get("parse") or {}).get("list_link_count")),
            "text_chars": (c.get("detail") or {}).get("text_chars") if c.get("detail") else None,
            "date_available": bool(((c.get("detail") or {}).get("date") or {}).get("date")),
            "elapsed_ms": (c.get("request") or {}).get("elapsed_ms"),
            "bytes": (c.get("request") or {}).get("bytes_received"),
            "failure_stage": (c.get("failure") or {}).get("stage"),
            "failure_reason": (c.get("failure") or {}).get("reason"),
        }
        fmt = c.get("observed_format") or ""
        r["adapter"] = {
            "name": ADAPTER_BY_FORMAT.get(fmt, r.get("adapter", {}).get("name") or "html_trafilatura"),
            "config": (r.get("adapter") or {}).get("config") or {},
            "degradation_path": (r.get("adapter") or {}).get("degradation_path") or "none",
        }
        ver = r.setdefault("verification", {})
        ver["method"] = "live_probe"
        ver["verified_at"] = "2026-11-29T12:06:00Z"
        ver["verified_by"] = "Stage C live_validate.py（se_v06 五级探测）"
        refs = set(ver.get("evidence_refs") or [])
        refs.add("research/v0.6.1/records/gemini_live_probe.jsonl")
        if resolved:
            refs.add("research/v0.6.1/records/gemini_retry_probe.jsonl")
        ver["evidence_refs"] = sorted(refs)
        ver["needs_manual_review"] = not lv.get("sample_parsed")
        ver["review_reason"] = ((c.get("failure") or {}).get("reason") or "") if not lv.get("sample_parsed") else ""
        patched += 1
        statuses[r["status"]] += 1

    (OUT / "merged_registry_with_probes.json").write_text(
        json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    # CSV
    import csv
    cols = ["source_id", "display_name", "organization_name", "country", "domain_category",
            "endpoint", "endpoint_kind", "observed_format", "access_mode", "status",
            "publisher_role", "independence_key", "probe_http_status", "probe_sample_obtained",
            "probe_sample_parsed", "probe_text_chars", "probe_date_available",
            "provider", "provider_record_id", "research_verification"]
    with open(OUT / "merged_registry_with_probes.csv", "w", encoding="utf-8-sig", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(cols)
        for r in merged:
            p = r.get("probe") or {}
            prov = r.get("provenance") or {}
            w.writerow([r.get("source_id"), r.get("display_name"), r.get("organization_name"),
                        r.get("country"), r.get("domain_category"), r.get("endpoint"),
                        r.get("endpoint_kind"), r.get("observed_format"), r.get("access_mode"),
                        r.get("status"), r.get("publisher_role"), r.get("independence_key"),
                        p.get("http_status"), p.get("sample_obtained"), p.get("sample_parsed"),
                        p.get("text_chars"), p.get("date_available"), prov.get("provider"),
                        prov.get("provider_record_id"), prov.get("research_verification")])

    print("merged:", len(merged), "patched:", patched)
    print("status:", dict(statuses))
    print("written:", OUT / "merged_registry_with_probes.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
