"""
build_inputs_digest.py — 把真实输入的可引用统计固化成工件 out/stage_f_inputs_digest.json。

报告里每一个"实测"数字都必须能指到这个文件（及其上游 bench_run1.jsonl 的 sha256/行数）。
"""
from __future__ import annotations

import hashlib
import json
import os
import statistics
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SE_ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
BENCH = os.path.join(SE_ROOT, "records", "bench_run1.jsonl")
CANDS = os.path.join(SE_ROOT, "sources", "candidates_v06.json")
OUT = os.path.join(HERE, "out", "stage_f_inputs_digest.json")


def pct(vals, p):
    if not vals:
        return None
    v = sorted(vals)
    return v[min(len(v) - 1, max(0, int(round(p * (len(v) - 1)))))]


def main() -> int:
    raw = open(BENCH, "rb").read()
    rows = [json.loads(l) for l in raw.decode("utf-8", "replace").splitlines() if l.strip()]
    crows = json.load(open(CANDS, encoding="utf-8"))["sources"]

    def rq(r):
        return r.get("request") or {}

    att = [r for r in rows if rq(r).get("status") is not None]
    ok = [r for r in rows if rq(r).get("ok")]
    lat = [rq(r)["elapsed_ms"] for r in ok if isinstance(rq(r).get("elapsed_ms"), (int, float))]
    byt = [rq(r)["bytes_received"] for r in ok if isinstance(rq(r).get("bytes_received"), (int, float))]
    et = [r for r in ok if rq(r).get("etag")]
    lm = [r for r in ok if rq(r).get("last_modified")]
    red = [r for r in att if rq(r).get("redirect_chain")]
    statuses = Counter(rq(r).get("status") for r in rows)

    # 解析质量：条目数/日期覆盖率（用于 §3 的节奏证据与 §6 的漂移基线口径）
    parsed = [r for r in rows if (r.get("parse") or {}).get("items")]
    item_counts = [len(r["parse"]["items"]) for r in parsed]
    date_cov = [(r["parse"].get("date_field_coverage") or {}).get("with_any_date")
                for r in parsed]
    date_cov = [x for x in date_cov if isinstance(x, (int, float))]

    digest = {
        "schema": "se_v06.stage_f.inputs_digest/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "bench": {
            "path": "research/v0.6/source_engineering/records/bench_run1.jsonl",
            "sha256": hashlib.sha256(raw).hexdigest(),
            "records": len(rows),
            "attempted": len(att),
            "ok": len(ok),
            "not_attempted_robots_or_manual": len(rows) - len(att),
            "status_counts": {str(k): v for k, v in sorted(statuses.items(), key=lambda x: str(x[0]))},
            "hard_fail_4xx_or_other": sum(1 for r in att
                                          if isinstance(rq(r).get("status"), int)
                                          and rq(r).get("status") >= 400
                                          and rq(r).get("status") != 429),
            "flaky_429_or_5xx": sum(1 for r in att if rq(r).get("status") == 429
                                    or (isinstance(rq(r).get("status"), int)
                                        and 500 <= rq(r)["status"] < 600)),
            "latency_ms": {"n": len(lat), "min": min(lat), "p50": statistics.median(lat),
                           "p95": pct(lat, 0.95), "max": max(lat),
                           "mean": round(statistics.mean(lat), 1)},
            "bytes_received": {"n": len(byt), "min": min(byt), "p50": statistics.median(byt),
                               "p95": pct(byt, 0.95), "max": max(byt),
                               "mean": round(statistics.mean(byt), 0)},
            "etag_present": len(et),
            "etag_share_of_ok": round(len(et) / len(ok), 4) if ok else 0.0,
            "last_modified_present": len(lm),
            "last_modified_share_of_ok": round(len(lm) / len(ok), 4) if ok else 0.0,
            "etag_or_last_modified_share_of_ok": round(
                len({r["candidate_id"] for r in et} | {r["candidate_id"] for r in lm}) / len(ok), 4)
            if ok else 0.0,
            "with_redirect_chain": len(red),
            "redirect_hops_max": max((len(rq(r)["redirect_chain"]) for r in red), default=0),
            "parsed_records": len(parsed),
            "items_per_parsed_feed": {"n": len(item_counts),
                                      "p50": statistics.median(item_counts) if item_counts else None,
                                      "p95": pct(item_counts, 0.95)},
            "date_coverage_p50": statistics.median(date_cov) if date_cov else None,
            "endpoint_kind_expected": dict(Counter(r.get("endpoint_kind_expected") for r in rows)),
            "domain_category": dict(Counter(r.get("domain_category") for r in rows)),
        },
        "candidates": {
            "path": "research/v0.6/source_engineering/sources/candidates_v06.json",
            "records": len(crows),
            "endpoint_kind": dict(Counter(c.get("endpoint_kind") for c in crows)),
            "domain_category": dict(Counter(c.get("domain_category") for c in crows)),
            "note": ("registry 里没有 filings / job board 两个类别 → 报告 §3 明确标注"
                     "这两类建议无实测更新信号支撑"),
        },
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump(digest, fh, ensure_ascii=False, indent=2)
    print(json.dumps(digest["bench"], ensure_ascii=False, indent=1)[:2600])
    print("\nwrote", OUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
