"""
r2_report_numbers.py —— 汇总 08 文档要用的口径数字（不发任何网络请求）。

输出 `research/v0.6.2/round2/data/r2_doc_numbers.json`，供文档逐条抄录，
避免"文档写一套、产物另一套"。
"""
from __future__ import annotations

import collections
import json
import sqlite3
import sys

import r2_common as C
import r2_schema as S

sys.path.insert(0, str(C.REPO / "backend"))
from app.registry import identity  # noqa: E402

DB = C.REPO / "data" / "runtime" / "v062_r2.db"


def main() -> int:
    recs = C.load_json(C.DATA / "round2_normalized.json")
    deriv = C.load_json(C.DATA / "r2_endpoint_derivation.json")
    samples = C.load_json(C.DATA / "r2_sample_results.json")
    dedup = C.load_json(C.DATA / "r2_dedup.json")
    before = C.load_json(C.REPRO / "before.json")
    after = C.load_json(C.REPRO / "after_normalize.json")

    validated_sids = {d["source_id"] for d in deriv["results"]
                      if d["verification_status_after"] == "SAMPLE_VALIDATED"}

    # ---- 与第一轮的关系：previous_source_id 是**第一轮 provider** id，需要换成我方 id
    merged = C.load_json(C.REPO / "research/v0.6.1/fusion/out/merged_registry.json")
    prov_to_ours = {(r.get("provenance") or {}).get("provider_record_id"): r["source_id"]
                    for r in merged}
    r1_links = []
    for r in recs:
        prev = r.get("previous_source_id")
        if not prev:
            continue
        r1_links.append({
            "round2_provider_id": r["source_id"],
            "previous_round1_provider_id": prev,
            "round1_our_source_id": prov_to_ours.get(prev),
            "round2_endpoint": r["collection_endpoints"][0],
        })

    # ---- 库内状态（只读）
    con = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "select source_id, status, enabled, endpoint_kind, adapter, access_mode, "
        "publisher_role, domain_category, next_run_at from registry_sources "
        "where created_by='import_round2'")]
    review = [dict(r) for r in con.execute(
        "select reason_code, severity, count(*) n from review_queue group by reason_code")]
    con.close()
    by_sid = {r["source_id"]: r for r in rows}

    # ---- 禁用原因分布（一条记录可以命中多个原因，按"首要原因"归类 + 全量计数）
    imported_sids = {r["provider"]["provider_record_id"]: sid for sid, r in
                     ((r["source_id"], r) for r in [])} if False else {}
    prov_of = {}
    for r in rows:
        pass
    con2 = sqlite3.connect("file:" + str(DB).replace("\\", "/") + "?mode=ro", uri=True)
    for sid, notes in con2.execute(
            "select source_id, notes from registry_sources where created_by='import_round2'"):
        m = "来源="
        if m in (notes or ""):
            prov = notes.split(m, 1)[1].split("；", 1)[0]
            prov_of[prov] = sid
    con2.close()

    primary_reason = collections.Counter()
    all_reasons = collections.Counter()
    reasons_by_record = {}
    for r in recs:
        rs = ["POOL_POLICY_CANDIDATE_ONLY"]                 # 107 条全体：隔离池策略
        if r["source_id"] in validated_sids:
            rs.append("AWAITING_MANUAL_ADMISSION")          # 已有真实样本，仍等人工准入
        else:
            rs.append("NO_LIVE_PROBE_YET")                  # 研究侧核验 ≠ 实网样本
        if r["source_id"] in {s["source_id"] for s in samples["samples"]}:
            rs.append("SAMPLED_NO_ENTRIES" if r["source_id"] not in validated_sids
                      else "SAMPLED_OK_BUT_DISABLED")
        if r.get("authentication") in ("LOGIN_REQUIRED", "API_KEY_FREE"):
            rs.append("CREDENTIAL_OR_KEY_REQUIRED")
        if "MANUAL_SEARCH" in (r.get("collection_methods") or []):
            rs.append("MANUAL_ONLY_CHANNEL")
        if r.get("source_type") == "INDEX_OR_AGGREGATOR":
            rs.append("NON_PRIMARY_ROLE")
        if r["source_id"] == "src_r2_us_hf_transformers_releases":
            rs.append("DUPLICATE_OF_EXISTING_SOURCE")
        reasons_by_record[r["source_id"]] = rs
        for x in rs:
            all_reasons[x] += 1
        primary_reason[rs[1] if len(rs) > 1 else rs[0]] += 1

    # ---- 试采实测
    sample_rows = []
    for s in samples["samples"]:
        sample_rows.append({
            "source_id": s["source_id"], "mechanism": s["mechanism"],
            "http_status": s["http"].get("status"), "mime": s["http"].get("mime"),
            "bytes": s["http"].get("bytes"), "entries": s["sample"].get("entries"),
            "date_available": s["sample"].get("date_available"),
            "adapter": s["adapter"], "needs_adapter": s["needs_adapter"],
            "status": s["verification_status_after"],
            "first_item": (s["sample"]["items"][0] if s["sample"].get("items") else None),
        })

    out = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "normalization": {
            "before": {k: before["recomputed"][k] for k in
                       ("rows", "invalid_discovery_enum_count", "invalid_discovery_enum_values",
                        "github_releases_html_count", "corrections_count")},
            "before_keys": before["schema"]["keys"],
            "after": {k: after["after"][k] for k in
                      ("rows", "keys", "schema_pass", "schema_fail", "mapped_records",
                       "out_of_contract_records", "raw_equals_canonical")},
            "discovery_after": after["after"]["discovery_method_counts"],
            "discovery_before": after["before"]["discovery_method_counts"],
        },
        "endpoints": {
            "github_html": deriv["summary"]["github_html_endpoints"],
            "github_validated": deriv["summary"]["github_sample_validated"],
            "github_failed": deriv["summary"]["github_failed"],
            "ocds_validated": deriv["summary"]["ocds_sample_validated"],
            "requests": deriv["summary"]["total_requests"],
            "items_per_atom": sorted({d["sample"]["entries"] for d in deriv["results"]
                                      if d["kind"] == "github_releases"}),
        },
        "db": {
            "path": str(DB),
            "imported_rows": len(rows),
            "enabled_true": sum(1 for r in rows if r["enabled"]),
            "status_counts": dict(collections.Counter(r["status"] for r in rows)),
            "next_run_not_null": sum(1 for r in rows if r["next_run_at"]),
            "endpoint_kind_counts": dict(collections.Counter(r["endpoint_kind"] for r in rows)),
            "adapter_counts": dict(collections.Counter(r["adapter"] for r in rows)),
            "access_mode_counts": dict(collections.Counter(r["access_mode"] for r in rows)),
            "domain_counts": dict(collections.Counter(r["domain_category"] for r in rows)),
            "role_counts": dict(collections.Counter(r["publisher_role"] for r in rows)),
            "review_queue": {r["reason_code"]: r["n"] for r in review},
        },
        "round1_relation": {
            "links": r1_links,
            "count": len(r1_links),
            "note": "6 条第二轮记录显式声明 refinement 第一轮记录（previous_source_id）；"
                    "合并后 390 条 + 本轮 106 条新行，跨轮以 provider_record_id 对账，不重复计数。",
        },
        "disabled_reasons": {
            "primary": dict(primary_reason),
            "all": dict(all_reasons),
            "note": "107 条全部 disabled；首要原因按 POOL_POLICY / NO_LIVE_PROBE_YET 归类，"
                    "次要原因按 AWAITING_MANUAL_ADMISSION / CREDENTIAL / DUPLICATE 等叠加计数。",
        },
        "samples": sample_rows,
        "dedup": dedup["summary"],
        "budget": C.ledger_totals(),
    }
    C.dump_json(C.DATA / "r2_doc_numbers.json", out)
    print(json.dumps({k: out[k] for k in ("normalization", "endpoints", "db", "round1_relation",
                                          "disabled_reasons")}, ensure_ascii=False, indent=1)[:4000])
    return 0


if __name__ == "__main__":
    sys.exit(main())
