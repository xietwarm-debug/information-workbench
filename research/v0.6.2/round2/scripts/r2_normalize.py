"""
r2_normalize.py —— R2-02：把 107 条 provider 记录规范化到 v0.6.2 统一 schema。

三步，顺序不能换：

1. **保原始**：先把上游 51 个键逐字复制进新对象的同名键（不裁剪、不重命名、不落空）。
2. **规范化 discovery_method**：走 `r2_schema.normalize_discovery_method`，原值写进
   `discovery_method_raw`。这样 `discovery_method` 恒等于 7 个契约值之一，
   `discovery_method_raw` 恒等于 provider 原字节，两个问题（"能否统一校验"与
   "能不能回滚"）被拆成两个字段，互不干扰。
3. **统一 schema 校验**：`validate_record`。107 条必须 107 通过；任何一条失败即
   非零退出，且把失败明细写进 evidence —— 不做"部分通过也入库"。

产物：
  data/round2_normalized.json          —— 107 × 52 的规范记录（唯一入库真值）
  data/discovery_method_mapping.json    —— 别名表 + 逐值命中数 + 依据
  records/r2_repro/after_normalize.json —— 前后对比统计（供 08 文档与测试引用）
"""
from __future__ import annotations

import collections
import sys
from datetime import datetime, timezone

import r2_common as C
import r2_schema as S


def build(rec: dict) -> tuple[dict, dict]:
    """返回 (规范记录, 该条映射事实)。"""
    canonical, raw, mapped = S.normalize_discovery_method(rec.get("discovery_method"),
                                                          rec.get("source_id"))
    out: dict = {}
    for f in S.ROUND1_FIELDS + S.ROUND2_EXT_FIELDS:
        if f == "discovery_method":
            out[f] = canonical
        elif f in rec:
            out[f] = rec[f]
        else:                       # 缺字段不伪造：留 None，交给 schema 报错
            out[f] = None
    out[S.R2_RAW_FIELD] = raw if isinstance(raw, str) else ("" if raw is None else str(raw))
    fact = {"source_id": rec.get("source_id"), "raw": raw, "canonical": canonical,
            "mapped": mapped}
    return out, fact


def main() -> int:
    C.ensure_unzipped()
    raw_records = C.load_json(C.UNZIP_DIR / "02_NEW_SOURCE_REGISTRY.json")
    before = C.load_json(C.C.REPRO / "before.json") if False else C.load_json(C.REPRO / "before.json")

    normalized: list[dict] = []
    facts: list[dict] = []
    failures: list[dict] = []
    for rec in raw_records:
        try:
            out, fact = build(rec)
        except S.DiscoveryMethodError as e:
            failures.append({"source_id": rec.get("source_id"), "stage": "discovery_method",
                             "error": str(e)})
            continue
        errs = S.validate_record(out)
        if errs:
            failures.append({"source_id": rec.get("source_id"), "stage": "schema",
                             "errors": [{"path": p, "message": m} for p, m in errs]})
            continue
        normalized.append(out)
        facts.append(fact)

    # ---- 统计
    mapping_counts = collections.Counter(f["raw"] for f in facts if f["mapped"])
    before_counts = collections.Counter(r.get("discovery_method") for r in raw_records)
    after_counts = collections.Counter(r["discovery_method"] for r in normalized)
    key_union_raw = sorted({k for r in raw_records for k in r})

    stats = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "upstream": {"zip_sha256": C.zip_sha256(),
                     "records_json_sha256": C.sha256_file(C.UNZIP_DIR / "02_NEW_SOURCE_REGISTRY.json")},
        "before": {
            "rows": len(raw_records),
            "keys": len(key_union_raw),
            "key_list": key_union_raw,
            "discovery_method_counts": dict(before_counts),
            "distinct_values": len(before_counts),
            "values_in_contract": sorted(v for v in before_counts if v in S.CANONICAL_DISCOVERY),
            "values_out_of_contract": sorted(v for v in before_counts if v not in S.CANONICAL_DISCOVERY),
            "out_of_contract_records": sum(n for v, n in before_counts.items()
                                           if v not in S.CANONICAL_DISCOVERY),
        },
        "after": {
            "rows": len(normalized),
            "keys": len({k for r in normalized for k in r}),
            "key_list": list(S.R2_FIELDS),
            "discovery_method_counts": dict(after_counts),
            "distinct_values": len(after_counts),
            "values_out_of_contract": sorted(v for v in after_counts if v not in S.CANONICAL_DISCOVERY),
            "out_of_contract_records": sum(n for v, n in after_counts.items()
                                           if v not in S.CANONICAL_DISCOVERY),
            "schema_pass": len(normalized),
            "schema_fail": len(failures),
            "mapped_records": sum(1 for f in facts if f["mapped"]),
            "raw_preserved_records": sum(1 for r in normalized
                                         if r[S.R2_RAW_FIELD] is not None),
            "raw_equals_canonical": sum(1 for r in normalized
                                        if r[S.R2_RAW_FIELD] == r["discovery_method"]),
        },
        "round1_compat": {
            "round1_fields": len(S.ROUND1_FIELDS),
            "round2_ext_fields": S.ROUND2_EXT_FIELDS,
            "raw_field": S.R2_RAW_FIELD,
            "total": len(S.R2_FIELDS),
            "round1_fields_all_present": all(
                all(f in r for r in normalized) for f in S.ROUND1_FIELDS),
            "no_extraneous_fields": all(set(r) == set(S.R2_FIELDS) for r in normalized),
        },
        "mapping_table": [
            {"provider_value": k, "canonical_value": v, "records": mapping_counts.get(k, 0),
             "rationale": S.DISCOVERY_ALIAS_RATIONALE[k]}
            for k, v in S.DISCOVERY_ALIASES.items()
        ],
        "failures": failures,
        "verdict": ("PASS" if not failures and len(normalized) == len(raw_records)
                    and after_counts and all(v in S.CANONICAL_DISCOVERY for v in after_counts)
                    else "FAIL"),
    }

    C.dump_json(C.DATA / "round2_normalized.json", normalized)
    C.dump_json(C.DATA / "discovery_method_mapping.json", {
        "schema_version": "v0.6.2/round2",
        "contract_source": "round2_09_IMPLEMENTATION_HANDOFF.md §2",
        "canonical_values": list(S.CANONICAL_DISCOVERY),
        "aliases": S.DISCOVERY_ALIASES,
        "rationale": S.DISCOVERY_ALIAS_RATIONALE,
        "unknown_policy": "raise DiscoveryMethodError（不静默丢弃、不默认兜底）",
        "observed_counts": dict(mapping_counts),
        "total_mapped": sum(mapping_counts.values()),
    })
    C.dump_json(C.REPRO / "after_normalize.json", stats)

    print("[normalize] before rows=%d keys=%d out_of_contract=%d"
          % (stats["before"]["rows"], stats["before"]["keys"],
             stats["before"]["out_of_contract_records"]))
    print("[normalize] after  rows=%d keys=%d out_of_contract=%d schema_fail=%d"
          % (stats["after"]["rows"], stats["after"]["keys"],
             stats["after"]["out_of_contract_records"], stats["after"]["schema_fail"]))
    print("[normalize] mapped=%d  raw==canonical=%d"
          % (stats["after"]["mapped_records"], stats["after"]["raw_equals_canonical"]))
    for f in failures[:5]:
        print("   FAIL", f)
    print("[normalize] verdict:", stats["verdict"])
    return 0 if stats["verdict"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
