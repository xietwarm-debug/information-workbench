"""
live_validate.py — Stage C：用 v0.6 验证工具对 Gemini 交付的 251 条来源做真实网络验证。

设计要点
--------
1. **不修改任何数据**：输入只读 `gemini_raw/02_SOURCE_REGISTRY.json`，输出写 `records/`。
2. **真实请求**：走 `se_v06.probe_candidate`（SSRF 守卫 + 主机限速 + 重试 + 体积上限），
   每源最多 2 次请求（端点 + 1 篇详情），另有 1 次 robots.txt。
3. **不绕过限制**：需要密钥/登录/审批的来源，按"未带凭据的真实请求"记录 401/403，
   结论写成 `requires_credential`，绝不伪造成功。
4. **五级判定照旧**：`lts_stable` 恒为 null（单次探测不能证明长期稳定）。

映射规则（Gemini → 我们的 Candidate）
------------------------------------
| Gemini collection_methods | 我们的 endpoint_kind |
|---|---|
| RSS | rss |
| ATOM | atom |
| REST_API / GRAPHQL_API | json_api |
| OPEN_DATA | open_data |
| PDF_DOCUMENT | pdf_doc |
| HTML_MONITOR | html_list |
| SITEMAP | sitemap |
| MANUAL_ONLY / MANUAL_SEARCH | manual_only（只做可达性，不解析） |

端点取 `collection_endpoints[0]`；若第一条是文档页（含 /docs、/documentation），
优先取看起来最像数据入口的那一条（规则见 `_pick_endpoint`）。

用法：
    $py research/v0.6.1/live_validate.py --limit 251 --concurrency 6
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V061 = Path(__file__).resolve().parent
REPO = V061.parents[1]
sys.path.insert(0, str(REPO / "research" / "v0.6" / "source_engineering" / "src"))

from se_v06.fetch import HttpClient  # noqa: E402
from se_v06.probe import Candidate, probe_candidate  # noqa: E402
from se_v06.report import load_records, summarize, write_csv  # noqa: E402

RAW = V061 / "gemini_raw" / "02_SOURCE_REGISTRY.json"
OUT_DIR = V061 / "records"

METHOD_TO_KIND = {
    "RSS": "rss",
    "ATOM": "atom",
    "REST_API": "json_api",
    "GRAPHQL_API": "json_api",
    "OPEN_DATA": "open_data",
    "PDF_DOCUMENT": "pdf_doc",
    "HTML_MONITOR": "html_list",
    "SITEMAP": "sitemap",
    "MANUAL_ONLY": "manual_only",
    "MANUAL_SEARCH": "manual_only",
}

DOMAIN_TO_CATEGORY = {
    "AI与计算技术": "ai_compute",
    "数学与基础科学": "research",
    "生命科学与医疗": "health",
    "经济与商业": "macro_econ",
    "金融与投资": "macro_econ",
    "政策与法律": "gov_policy",
    "工程与制造": "engineering",
    "能源与环境": "energy_env",
    "社会与人口": "social_pop",
    "职业与教育": "jobs_demand",
    "农业与食品": "engineering",
    "历史与文化": "other",
}

# USER_AGENT_REQUIRED 的来源按官方要求带可识别 UA（不是伪造，是遵守其文档）
RESEARCH_UA = ("InformationWorkbenchSourceResearch/0.6.1 "
               "(+https://github.com/xietwarm-debug/information-workbench; contact: repo issues)")


def _pick_endpoint(rec: dict) -> str:
    eps = [e for e in (rec.get("collection_endpoints") or []) if isinstance(e, str)]
    if not eps:
        return ""
    data_like = [e for e in eps
                 if not any(s in e.lower() for s in ("/docs", "-documentation", "/documentation"))]
    return (data_like or eps)[0]


def _kind_of(rec: dict) -> str:
    methods = [str(m).upper() for m in (rec.get("collection_methods") or [])]
    for m in methods:
        if m in METHOD_TO_KIND:
            return METHOD_TO_KIND[m]
    # 兜底：按端点特征猜（仅用于确定探测方式，不作为接入结论）
    ep = _pick_endpoint(rec).lower()
    if ep.endswith((".xml", ".rss", ".atom")):
        return "rss"
    if "api" in ep:
        return "json_api"
    return "html_list"


def build_candidate(rec: dict) -> Candidate:
    headers = {}
    if str(rec.get("authentication") or "").upper() == "USER_AGENT_REQUIRED":
        headers["User-Agent"] = RESEARCH_UA
    return Candidate(
        candidate_id=rec["source_id"],
        display_name=rec.get("name") or rec.get("original_name") or rec["source_id"],
        organization=rec.get("publisher_name") or "",
        publisher=rec.get("publisher_name") or "",
        country=(rec.get("country") or "GLOBAL")[:2].upper(),
        domain_category=DOMAIN_TO_CATEGORY.get(rec.get("domain") or "", "other"),
        endpoint=_pick_endpoint(rec),
        endpoint_kind=_kind_of(rec),
        languages=[l for l in (rec.get("languages") or []) if isinstance(l, str)][:4],
        access_note="%s / %s / %s" % (rec.get("authentication"), rec.get("access_cost"),
                                      rec.get("license")),
        evidence_urls=[u for u in (rec.get("verification_evidence_urls") or [])
                       if isinstance(u, str)][:3] or [rec.get("publication_url") or ""],
        http_headers=headers,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--min-interval", type=float, default=2.0)
    ap.add_argument("--out", default="records/gemini_live_probe.jsonl")
    ap.add_argument("--only-default-enabled", action="store_true")
    args = ap.parse_args(argv)

    recs = json.loads(RAW.read_text(encoding="utf-8-sig"))
    if args.only_default_enabled:
        recs = [r for r in recs if r.get("default_enabled") is True]
    if args.limit:
        recs = recs[: args.limit]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = V061 / args.out

    http = HttpClient(min_interval=args.min_interval, retries=2)
    print("[live] sources=%d concurrency=%d interval=%.1fs" %
          (len(recs), args.concurrency, args.min_interval), flush=True)
    done = 0
    with open(out_path, "w", encoding="utf-8") as fh, \
            ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futs = {pool.submit(probe_candidate, build_candidate(r), http, detail=True): r
                for r in recs}
        for fut in as_completed(futs):
            src = futs[fut]
            try:
                rec = fut.result()
            except Exception as exc:  # noqa: BLE001
                rec = {"candidate_id": src["source_id"], "display_name": src.get("name"),
                       "endpoint": _pick_endpoint(src),
                       "error": "%s: %s" % (type(exc).__name__, exc), "levels": {}}
            rec["gemini"] = {
                "source_type": src.get("source_type"),
                "authentication": src.get("authentication"),
                "access_cost": src.get("access_cost"),
                "license": src.get("license"),
                "quality_score": src.get("quality_score"),
                "quality_tier": src.get("quality_tier"),
                "verification_status": src.get("verification_status"),
                "default_enabled": src.get("default_enabled"),
                "collection_methods": src.get("collection_methods"),
                "publisher_id": src.get("publisher_id"),
                "organization_id": src.get("organization_id"),
                "source_group_id": src.get("source_group_id"),
                "domain": src.get("domain"),
            }
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            done += 1
            lv = rec.get("levels") or {}
            print("[%d/%d] %-42s http=%-5s fmt=%-9s L4=%-5s %s" % (
                done, len(recs), src["source_id"][:42],
                (rec.get("request") or {}).get("status"),
                (rec.get("detect") or {}).get("format"),
                lv.get("sample_parsed"),
                (rec.get("failure") or {}).get("reason", "")[:36]), flush=True)

    all_recs = load_records(out_path)
    summary = summarize(all_recs)
    (V061 / "records" / "gemini_live_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(all_recs, V061 / "records" / "gemini_live_results.csv")
    print("\n[summary]", json.dumps(summary["levels"], ensure_ascii=False))
    print("[stats] requests=%s retries=%s bytes=%s" %
          (http.stats["requests"], http.stats["retries"], http.stats["bytes"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
