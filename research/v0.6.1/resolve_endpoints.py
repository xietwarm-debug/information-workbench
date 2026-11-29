"""
resolve_endpoints.py — Stage C 补充：为"端点选择错误"的来源寻找**记录内已有的**候选端点并重测。

背景（实测证据）
----------------
对 251 条 Gemini 来源的第一次真实探测发现 62 条声明 `json_api` 实为 HTML，
其中大量是把「文档页 / 仓库主页 / API 说明页」当成了 API 端点，例如：
  - `https://github.com/meta-llama/llama-models`（仓库主页）→ 真实可采入口是 `releases.atom`
  - `https://docs.ted.europa.eu/api/latest/search.html`（文档）→ 记录里另有 `api_documentation_url`
本脚本**只从记录自身字段**派生候选端点（不猜密钥、不猜私有路径）：
  R1 GitHub 仓库页 → `releases.atom` / `tags.atom`
  R2 记录里其它 `collection_endpoints`
  R3 `api_documentation_url`（且路径像 API 基址）
  R4 已是 API 基址但缺查询串 → 不处理（不构造语义参数，避免"编造请求"）
每个候选都要真实请求、真实记录成败；全部失败则如实保留原结论。

用法：
    $py research/v0.6.1/resolve_endpoints.py --concurrency 5
输出：
    records/endpoint_candidates.json   每个源的候选清单与派生理由
    records/gemini_retry_probe.jsonl   候选端点的真实探测记录
    records/resolve_summary.json       提升统计
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

V = Path(__file__).resolve().parent
REPO = V.parents[1]
sys.path.insert(0, str(REPO / "research" / "v0.6" / "source_engineering" / "src"))

from se_v06.fetch import HttpClient  # noqa: E402
from se_v06.probe import Candidate, probe_candidate  # noqa: E402

RAW = V / "gemini_raw" / "02_SOURCE_REGISTRY.json"
FIRST = V / "records" / "gemini_live_probe.jsonl"
REC = V / "records"

GITHUB_REPO = re.compile(r"^https?://github\.com/([^/]+)/([^/?#]+)/?$")
API_BASE_HINT = re.compile(r"/(api|v\d+|rest|graphql|search|query|openapi|swagger)\b", re.I)
DOC_HINT = re.compile(r"(docs?|documentation|apidoc|help|guide|manual)", re.I)


def derive_candidates(rec: dict, failure: dict | None) -> list[dict]:
    """从记录自身派生候选端点：返回 [{url, rule, why}]。"""
    out: list[dict] = []
    seen: set[str] = set()

    def add(url: str, rule: str, why: str) -> None:
        if not url or url in seen:
            return
        seen.add(url)
        out.append({"url": url, "rule": rule, "why": why})

    eps = [e for e in (rec.get("collection_endpoints") or []) if isinstance(e, str)]
    primary = eps[0] if eps else ""
    m = GITHUB_REPO.match(primary or "")
    if m:
        base = "https://github.com/%s/%s" % (m.group(1), m.group(2))
        add(base + "/releases.atom", "R1_github_repo", "GitHub 仓库页 → releases.atom")
        add(base + "/tags.atom", "R1_github_repo", "GitHub 仓库页 → tags.atom")
        add(base + "/commits/main.atom", "R1_github_repo", "GitHub 仓库页 → commits.atom")

    for i, ep in enumerate(eps[1:], start=1):
        add(ep, "R2_alt_endpoint", "记录内的第 %d 个 collection_endpoints" % (i + 1))

    docu = rec.get("api_documentation_url")
    if isinstance(docu, str) and docu:
        if API_BASE_HINT.search(docu) and not DOC_HINT.search(docu.split("?")[0]) \
                and docu != primary:
            add(docu, "R3_api_doc", "记录里的 api_documentation_url 看起来是 API 基址")
        elif API_BASE_HINT.search(docu) and docu != primary and not re.search(r"\.html?$", docu):
            add(docu, "R3_api_doc", "记录里的 api_documentation_url 非文档页")

    if isinstance(rec.get("official_website"), str) and \
            rec["official_website"] != primary and out and len(out) <= 1:
        # 仅当已有候选为空且站点与端点不同域时，作为最后手段记录（不主动抓站点首页）
        pass
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--min-interval", type=float, default=2.0)
    ap.add_argument("--max-per-source", type=int, default=3)
    args = ap.parse_args(argv)

    raw = {r["source_id"]: r for r in json.loads(RAW.read_text(encoding="utf-8-sig"))}
    first = [json.loads(l) for l in FIRST.read_text(encoding="utf-8").splitlines() if l.strip()]

    # 只处理"没拿到样本"的来源（拿到样本的无需修正）
    targets = [r for r in first if not (r.get("levels") or {}).get("sample_obtained")]
    print("[resolve] 待修正来源 %d / %d" % (len(targets), len(first)), flush=True)

    plans: list[tuple[str, dict, list[dict]]] = []
    for r in targets:
        src = raw.get(r["candidate_id"])
        if not src:
            continue
        cands = derive_candidates(src, r.get("failure"))
        cands = [c for c in cands if c["url"] != r.get("endpoint")]
        if cands:
            plans.append((r["candidate_id"], src, cands[: args.max_per_source]))

    print("[resolve] 有可派生候选的来源 %d" % len(plans), flush=True)
    (REC / "endpoint_candidates.json").write_text(
        json.dumps([{"source_id": sid, "original_endpoint": raw[sid]["collection_endpoints"][0],
                     "candidates": cands} for sid, _, cands in plans],
                   ensure_ascii=False, indent=2), encoding="utf-8")

    http = HttpClient(min_interval=args.min_interval, retries=1)
    out_path = REC / "gemini_retry_probe.jsonl"
    improved: list[dict] = []
    tried = 0
    with open(out_path, "w", encoding="utf-8") as fh, \
            ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        jobs = []
        for sid, src, cands in plans:
            for c in cands:
                # 探测用 kind 只是"按什么方式解析"的提示，最终结论仍由实测格式决定
                k = "atom" if c["url"].endswith(".atom") else "json_api"
                cand = Candidate(candidate_id="%s@%s" % (sid, c["rule"]),
                                 display_name=src.get("name") or sid,
                                 organization=src.get("publisher_name") or "",
                                 publisher=src.get("publisher_name") or "",
                                 country=(src.get("country") or "GLOBAL")[:2].upper(),
                                 domain_category="other", endpoint=c["url"],
                                 endpoint_kind=k)
                jobs.append((sid, c, pool.submit(probe_candidate, cand, http, detail=False)))
        for sid, c, fut in jobs:
            tried += 1
            try:
                rec = fut.result()
            except Exception as exc:  # noqa: BLE001
                rec = {"candidate_id": sid, "endpoint": c["url"],
                       "error": "%s: %s" % (type(exc).__name__, exc), "levels": {}}
            rec["resolve"] = {"source_id": sid, "rule": c["rule"], "why": c["why"]}
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            if (rec.get("levels") or {}).get("sample_obtained"):
                improved.append({"source_id": sid, "rule": c["rule"], "endpoint": c["url"],
                                 "sample_parsed": (rec.get("levels") or {}).get("sample_parsed"),
                                 "format": (rec.get("detect") or {}).get("format")})
            print("  %-40s %-18s http=%-4s fmt=%-9s obtained=%s" % (
                sid, c["rule"], (rec.get("request") or {}).get("status"),
                (rec.get("detect") or {}).get("format"),
                (rec.get("levels") or {}).get("sample_obtained")), flush=True)

    summary = {"sources_targeted": len(plans), "candidates_tried": tried,
               "improved_sources": len({i["source_id"] for i in improved}),
               "improved_with_parse": len({i["source_id"] for i in improved
                                          if i["sample_parsed"]}),
               "improvements": improved,
               "requests": http.stats}
    (REC / "resolve_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                              encoding="utf-8")
    print("\n[resolve]", json.dumps({k: v for k, v in summary.items()
                                     if k != "improvements"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
