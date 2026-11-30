"""
r2_dedup.py —— 与现有 390 条来源做「端点 / 域名 / 机构」三重匹配，重复项只**建议**进人工队列。

为什么不做自动合并（这是 v0.6.1 审计后的硬纪律）：
* 端点相同 ≠ 同一来源（同一 URL 可以既是镜像入口又是转载入口，落哪个 group 决定独立性计数）；
* 域名相同 ≠ 同机构（`greenhouse.io` 同时承载 OpenAI 与 Anthropic 的招聘板，v0.6 models.py
  就是为此把 `UNIQUE(canonical_domain)` 降级成普通索引）；
* 机构相同 ≠ 重复（同一机构的公告页与统计库是两个互补材料流，合并会直接少算跨源验证）。
因此本脚本只输出**证据 + 建议**，落 `review_queue` 的 reason_code 固定为
`R2_DUPLICATE_CANDIDATE`，由人工裁决；脚本本身不写 registry_sources 的 group/soft_deleted。

读库走 `IW_DB_PATH`（默认 data/runtime/v062_r2.db），**只读**打开，绝不碰 workbench.db。
"""
from __future__ import annotations

import collections
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

import r2_common as C

REPO = C.REPO
sys.path.insert(0, str(REPO / "backend"))

from app.registry import identity  # noqa: E402  —— 复用注册中心的规范化/ID 原语

DEFAULT_DB = REPO / "data" / "runtime" / "v062_r2.db"


def db_path() -> Path:
    p = Path(os.environ.get("IW_DB_PATH") or DEFAULT_DB)
    if p.name == "workbench.db":
        raise SystemExit("拒绝在 workbench.db 上做任何写/读分析：请设置 IW_DB_PATH 指向 v062_r2.db")
    return p


def load_existing(path: Path) -> list[dict]:
    """
    只装载**非本轮**的既有来源。

    为什么必须排除 `created_by='import_round2'`：去重是"第二轮 vs 已有 390 条"的问题，
    如果把本轮自己导入的 106 行也算进"既有"，107 条会全部匹配到自己（自我匹配），
    结论从"39 条命中"退化成"107 条命中"，去重证据就废了。脚本可重复运行（幂等）。
    """
    con = sqlite3.connect("file:" + str(path).replace("\\", "/") + "?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "select source_id, display_name, endpoint, endpoint_kind, organization_id, "
        "source_group_id, publisher_key, status, enabled, domain_category, created_by "
        "from registry_sources where soft_deleted = 0 "
        "and coalesce(created_by, '') <> 'import_round2'")]
    orgs = {r["organization_id"]: dict(r) for r in con.execute(
        "select organization_id, display_name, canonical_domain, extra_domains from organizations")}
    con.close()
    return rows, orgs


def main() -> int:
    path = db_path()
    existing, orgs = load_existing(path)
    records = C.load_json(C.DATA / "round2_normalized.json")
    deriv = C.load_json(C.DATA / "r2_endpoint_derivation.json")
    derived_by_sid = {d["source_id"]: d for d in deriv["results"]}

    # 现有库索引（一次建好，避免 107 × 390 的字符串比对）
    by_urlkey: dict[str, list[dict]] = collections.defaultdict(list)
    by_domain: dict[str, list[dict]] = collections.defaultdict(list)
    by_org: dict[str, list[dict]] = collections.defaultdict(list)
    for r in existing:
        try:
            by_urlkey[identity.url_key(r["endpoint"])].append(r)
        except Exception:  # noqa: BLE001
            pass
        h = identity.host_of(r["endpoint"] or "")
        if h:
            by_domain[identity.registrable_domain(h)].append(r)
        if r.get("organization_id"):
            by_org[r["organization_id"]].append(r)

    findings = []
    r2_endpoint_dups = []
    r2_seen: dict[str, str] = {}
    for rec in records:
        sid = rec["source_id"]
        eps = list(rec.get("collection_endpoints") or [])
        d = derived_by_sid.get(sid)
        machine_eps = []
        if d:
            machine_eps = [d["derived"]["primary_machine_endpoint"].replace("{iso8601}", "")
                           .replace("{cursor}", "")] + list(d["derived"]["alt_machine_endpoints"])
        hits: dict[str, dict] = {}
        # ---- 1) 端点级（url_key 全等）
        for u in eps + [m for m in machine_eps if m.startswith("http")]:
            k = identity.url_key(u)
            for ex in by_urlkey.get(k, []):
                hits.setdefault(ex["source_id"], {"endpoint": [], "domain": [], "org": []})["endpoint"].append(u)
            if k in r2_seen and r2_seen[k] != sid:
                r2_endpoint_dups.append({"a": r2_seen[k], "b": sid, "url": u})
            r2_seen.setdefault(k, sid)
        # ---- 2) 域名级（registrable domain）
        for u in eps:
            h = identity.host_of(u)
            if not h:
                continue
            for ex in by_domain.get(identity.registrable_domain(h), []):
                hits.setdefault(ex["source_id"], {"endpoint": [], "domain": [], "org": []})["domain"].append(u)
        # ---- 3) 机构级（用我方 ID 派生规则算一遍，再比对库内 organization_id）
        org_id = identity.organization_id_for(rec.get("publisher_name") or rec.get("name") or "",
                                             rec.get("official_website") or "")
        for ex in by_org.get(org_id, []):
            hits.setdefault(ex["source_id"], {"endpoint": [], "domain": [], "org": []})["org"].append(org_id)
        if hits:
            ex_by_id = {r["source_id"]: r for r in existing}
            enriched = []
            for ex_sid, m in hits.items():
                ex = ex_by_id[ex_sid]
                kinds = [k for k, v in m.items() if v]
                enriched.append({
                    "existing_source_id": ex_sid,
                    "existing_display_name": ex["display_name"],
                    "existing_endpoint": ex["endpoint"],
                    "existing_status": ex["status"],
                    "existing_enabled": bool(ex["enabled"]),
                    "match_kinds": kinds,
                    "triple_match": len(kinds) == 3,
                    "evidence": {k: v[:3] for k, v in m.items()},
                })
            enriched.sort(key=lambda x: (-len(x["match_kinds"]), x["existing_source_id"]))
            findings.append({
                "source_id": sid,
                "name": rec.get("name"),
                "publisher_name": rec.get("publisher_name"),
                "derived_organization_id": org_id,
                "endpoints": eps,
                "machine_endpoints": machine_eps,
                "candidates": enriched,
                "recommendation": ("REVIEW_QUEUE_MERGE_SUGGESTION" if any(c["triple_match"] for c in enriched)
                                   else "REVIEW_QUEUE_BOUNDARY_CHECK"),
                "auto_merge": False,
            })

    kinds = collections.Counter()
    for f in findings:
        for c in f["candidates"]:
            for k in c["match_kinds"]:
                kinds[k] += 1
    out = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "db": str(path),
        "existing": {"registry_sources": len(existing), "organizations": len(orgs)},
        "round2_records": len(records),
        "summary": {
            "records_with_any_match": len(findings),
            "triple_match_records": sum(1 for f in findings if any(c["triple_match"] for c in f["candidates"])),
            "endpoint_match_pairs": kinds["endpoint"],
            "domain_match_pairs": kinds["domain"],
            "org_match_pairs": kinds["org"],
            "internal_endpoint_dups": len(r2_endpoint_dups),
            "auto_merged": 0,
            "policy": "重复项一律进人工队列（R2_DUPLICATE_CANDIDATE），脚本不做自动合并",
        },
        "internal_endpoint_dups": r2_endpoint_dups,
        "findings": findings,
    }
    C.dump_json(C.DATA / "r2_dedup.json", out)
    print("[dedup] existing=%d round2=%d with_any_match=%d triple=%d (endpoint=%d domain=%d org=%d) internal_dups=%d"
          % (len(existing), len(records), out["summary"]["records_with_any_match"],
             out["summary"]["triple_match_records"], kinds["endpoint"], kinds["domain"],
             kinds["org"], len(r2_endpoint_dups)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
