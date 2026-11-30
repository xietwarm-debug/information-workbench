"""
r2_repro_check.py —— 先复算、后动库（任务书纪律 1）。

审计方给了三组"缺陷数字"，工程侧在改任何东西之前必须自己算一遍：
  * 52 条 discovery_method 越界（30 B_VALUE_CHAIN + 20 C_INSTITUTION_NETWORK + 2 D_EVENT_BACKTRACE）
  * 19 条 GitHub `/{owner}/{repo}/releases` HTML 入口
  * 25 条第一轮修订建议（04_PREVIOUS_REGISTRY_CORRECTIONS.json）

复算输入**不读审计结论**，只读原始交付物：
  - 压缩包内的 `02_NEW_SOURCE_REGISTRY.json`（真值，51 键 × 107 行）
  - `round2_09_IMPLEMENTATION_HANDOFF.md` 的正则抽取枚举白名单（契约真值）
  - `round2_04_PREVIOUS_REGISTRY_CORRECTIONS.json`
审计的 `round2_recomputed.json` 只作为**对拍目标**，用于判定"我方复算 == 审计复算"。

输出：`research/v0.6.2/records/r2_repro/before.json`（含逐条 ID 清单，便于逐条核对）
"""
from __future__ import annotations

import collections
import re
import sys

import r2_common as C

CANON_FALLBACK = ("A_CITATION_CHAIN", "B_SUPPLY_CHAIN", "C_INSTITUTIONAL_NETWORK",
                  "D_EVENT_BACKTRACK", "E_MULTILINGUAL", "F_INTERFACE_DISCOVERY",
                  "G_REVERSE_VERIFICATION")

GH_RELEASES = re.compile(r"^https?://github\.com/([^/]+)/([^/]+)/releases/?$", re.I)


def handoff_enum() -> tuple[list[str], str]:
    """从交接文档正文抽取 discovery_method 的枚举白名单（契约真值，不用我方常量）。"""
    txt = C.UP_HANDOFF.read_text(encoding="utf-8", errors="replace")
    tokens = re.findall(r"\b([A-G]_[A-Z_]{4,})\b", txt)
    order: list[str] = []
    for t in tokens:
        if t not in order:
            order.append(t)
    return order, "regex:[A-G]_[A-Z_]{4,} over 09_IMPLEMENTATION_HANDOFF.md"


def main() -> int:
    C.ensure_unzipped()
    zip_rows = C.load_json(C.UNZIP_DIR / "02_NEW_SOURCE_REGISTRY.json")
    review_rows = C.load_json(C.UP_REVIEW)
    audit = C.load_json(C.UP_RECOMPUTED)
    corr = C.load_json(C.UP_CORRECTIONS)

    enum_doc, enum_src = handoff_enum()
    keys = sorted({k for r in zip_rows for k in r})

    # ---- 1. discovery_method 越界
    invalid = [r for r in zip_rows if r.get("discovery_method") not in enum_doc]
    invalid_vals = collections.Counter(r.get("discovery_method") for r in invalid)
    # ---- 2. GitHub releases HTML 入口
    gh_hits: list[dict] = []
    for r in zip_rows:
        for u in (r.get("collection_endpoints") or []) + [r.get("publication_url") or ""]:
            m = GH_RELEASES.match(u or "")
            if m:
                gh_hits.append({"source_id": r["source_id"], "url": u,
                                "owner": m.group(1), "repo": m.group(2)})
                break
    # ---- 3. 第一轮修订建议
    corrections = corr.get("corrections") or []
    corr_types = collections.Counter(c.get("issue_type") for c in corrections)

    audit_invalid = set(audit.get("invalid_discovery_enum") or [])
    audit_gh = set(audit.get("github_releases_html_endpoints") or [])
    mine_invalid = {r["source_id"] for r in invalid}
    mine_gh = {h["source_id"] for h in gh_hits}

    verify = {
        "rows_107": len(zip_rows) == 107,
        "keys_51": len(keys) == 51,
        "review_copy_rows_match": len(review_rows) == len(zip_rows),
        "invalid_52": len(invalid) == 52,
        "invalid_ids_match_audit": mine_invalid == audit_invalid,
        "invalid_value_split_match":
            dict(invalid_vals) == {"B_VALUE_CHAIN": 30, "C_INSTITUTION_NETWORK": 20,
                                   "D_EVENT_BACKTRACE": 2},
        "github_19": len(gh_hits) == 19,
        "github_ids_match_audit": mine_gh == audit_gh,
        "corrections_25": len(corrections) == 25,
        "corrections_match_audit": len(corrections) == audit.get("corrections_count"),
        "all_enabled_false": all(r.get("default_enabled") is False for r in zip_rows),
    }
    out = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(timespec="seconds"),
        "upstream": {
            "zip": str(C.UP_ZIP),
            "zip_sha256": C.zip_sha256(),
            "audit_reported_zip_sha256": audit.get("zip_sha256"),
            "zip_sha256_match": C.zip_sha256() == audit.get("zip_sha256"),
            "review_copy": str(C.UP_REVIEW),
            "review_copy_sha256": C.sha256_file(C.UP_REVIEW),
            "records_json_sha256": C.sha256_file(C.UNZIP_DIR / "02_NEW_SOURCE_REGISTRY.json"),
        },
        "schema": {"keys": len(keys), "key_list": keys,
                   "discovery_enum_from_handoff": enum_doc, "enum_source": enum_src},
        "recomputed": {
            "rows": len(zip_rows),
            "invalid_discovery_enum_count": len(invalid),
            "invalid_discovery_enum_values": dict(invalid_vals),
            "invalid_discovery_enum_ids": sorted(mine_invalid),
            "github_releases_html_count": len(gh_hits),
            "github_releases_html": sorted(gh_hits, key=lambda h: h["source_id"]),
            "corrections_count": len(corrections),
            "corrections_by_issue_type": dict(corr_types),
            "discovery_method_all_values": dict(collections.Counter(
                r.get("discovery_method") for r in zip_rows)),
            "default_enabled_true": sum(1 for r in zip_rows if r.get("default_enabled") is not False),
        },
        "audit_reported": {
            "rows": audit.get("rows"), "keys": audit.get("keys"),
            "invalid_discovery_enum_count": len(audit_invalid),
            "github_releases_html_count": len(audit_gh),
            "corrections_count": audit.get("corrections_count"),
            "discovery_values": audit.get("discovery_values"),
        },
        "verification": verify,
        "verdict": "MATCH" if all(verify.values()) else "MISMATCH",
    }
    C.dump_json(C.REPRO / "before.json", out)

    print("[repro] rows=%d keys=%d invalid=%d github_html=%d corrections=%d -> %s"
          % (len(zip_rows), len(keys), len(invalid), len(gh_hits), len(corrections),
             out["verdict"]))
    for k, v in verify.items():
        print("   %-32s %s" % (k, "OK" if v else "FAIL"))
    print("[repro] written:", (C.REPRO / "before.json"))
    return 0 if out["verdict"] == "MATCH" else 1


if __name__ == "__main__":
    sys.exit(main())
