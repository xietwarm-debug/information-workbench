#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v05_search_bench.py —— Stage B 搜索能力冻结评测（36 条真实查询 × 10 类场景）

支持 `--tag before` 与 `--tag after` 输出独立证据文件，完全基于真实网络请求与真实网页抓取。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.research import quality  # noqa: E402
from app.research.providers import SearchRequest, SearchRouter, fetch_page  # noqa: E402

QUERIES_PATH = ROOT / "evidence" / "v0.5" / "search_benchmark_queries_36.json"
OUT_DIR = ROOT / "evidence" / "v0.5"


def _domain_matches(url: str, expected_domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    for d in expected_domains:
        d = d.lower().strip(".")
        if host == d or host.endswith("." + d):
            return True
    return False


def run_benchmark(tag: str, do_fetch: bool = True) -> dict:
    spec = json.loads(QUERIES_PATH.read_text(encoding="utf-8"))
    q_sha1 = hashlib.sha1(QUERIES_PATH.read_bytes()).hexdigest().upper()
    queries = spec["queries"]

    router = SearchRouter()
    res = {
        "schema": "search_benchmark_result/v0.5",
        "tag": tag,
        "queries_file": str(QUERIES_PATH.relative_to(ROOT)).replace("\\", "/"),
        "queries_sha1": q_sha1,
        "started_at": datetime.now(timezone.utc).isoformat(),
        "providers_available": {p.name: bool(p.available()) for p in router.providers},
        "items": [],
    }

    by_cat: dict[str, list[dict]] = defaultdict(list)

    for qobj in queries:
        qid = qobj["id"]
        cat = qobj["category"]
        q = qobj["query"]
        lang = qobj["language"]
        expected_doms = qobj.get("expected_primary_domains") or []

        t0 = time.time()
        hits, err = [], None
        try:
            hits = router.search(
                SearchRequest(
                    query=q,
                    language=lang,
                    max_results=10,
                    purpose="BENCH",
                    task_id=None,
                )
            ) or []
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {str(e)[:200]}"
        lat = int((time.time() - t0) * 1000)

        needles = quality.query_tokens(q)
        rows = []
        for idx, h in enumerate(hits[:10]):
            url = getattr(h, "url", "") or ""
            title = getattr(h, "title", None)
            snippet = getattr(h, "snippet", None)
            sc = quality.score_result(title=title, url=url, snippet=snippet, needles=needles)
            exp_hit = _domain_matches(url, expected_doms)
            is_primary = bool(sc["is_primary"] or getattr(h, "is_primary", False) or exp_hit)
            rows.append({
                "rank": idx + 1,
                "title": (title or "")[:140],
                "url": url[:240],
                "provider": getattr(h, "provider", None),
                "published_at": getattr(h, "published_at", None),
                "date_confidence": getattr(h, "date_confidence", "UNKNOWN"),
                "score": sc["score"],
                "decision": sc["decision"],
                "is_primary": is_primary,
                "expected_domain_hit": exp_hit,
                "domain": sc["domain"],
            })

        top5 = rows[:5]
        top10 = rows[:10]
        rel5 = sum(1 for r in top5 if r["decision"] == "ACCEPT" or r["expected_domain_hit"])
        rel10 = sum(1 for r in top10 if r["decision"] == "ACCEPT" or r["expected_domain_hit"])
        prim5 = sum(1 for r in top5 if r["is_primary"])
        prim10 = sum(1 for r in top10 if r["is_primary"])
        exp10 = sum(1 for r in top10 if r["expected_domain_hit"])
        dated10 = sum(1 for r in top10 if r.get("published_at"))
        urls = [r["url"] for r in top10 if r["url"]]
        dup = len(urls) - len(set(urls))

        item = {
            "id": qid,
            "category": cat,
            "language": lang,
            "query": q,
            "latency_ms": lat,
            "returned": len(hits),
            "error": err,
            "top5_relevant": rel5,
            "top5_rate": round(rel5 / 5.0, 4) if top5 else 0.0,
            "top10_relevant": rel10,
            "top10_rate": round(rel10 / max(1, len(top10)), 4) if top10 else 0.0,
            "primary_top5": prim5,
            "primary_hits": prim10,
            "primary_rate": round(prim10 / max(1, len(top10)), 4) if top10 else 0.0,
            "primary_any_top5": prim5 > 0,
            "expected_domain_hits": exp10,
            "dated_hits": dated10,
            "duplicate_ratio": round(dup / max(1, len(top10)), 4) if top10 else 0.0,
            "providers_used": sorted({r["provider"] for r in top10 if r["provider"]}),
            "results": rows,
        }
        res["items"].append(item)
        by_cat[cat].append(item)
        print(
            f"[{qid}] {cat:<23} lang={lang:<2} ret={len(hits):2d} "
            f"rel@5={rel5}/5 prim@10={prim10:2d} exp={exp10:2d} date={dated10:2d} {lat:5d}ms {err or ''}",
            flush=True,
        )

    all_items = res["items"]
    non_empty = [i for i in all_items if not i["error"] and i["returned"] > 0]

    def _avg(key: str, pool: list[dict]) -> float:
        return round(sum(float(i[key]) for i in pool) / max(1, len(pool)), 4)

    cat_summary = {}
    for cat, items in by_cat.items():
        cat_summary[cat] = {
            "count": len(items),
            "non_empty": sum(1 for x in items if x["returned"] > 0),
            "avg_top5_rate_all": _avg("top5_rate", items),
            "avg_primary_rate_all": _avg("primary_rate", items),
            "primary_any_top5_rate": round(
                sum(1 for x in items if x["primary_any_top5"]) / max(1, len(items)), 4
            ),
        }

    res["summary"] = {
        "total_queries": len(all_items),
        "queries_with_results": len(non_empty),
        "zero_result_queries": sum(1 for i in all_items if i["returned"] == 0),
        "error_queries": sum(1 for i in all_items if i["error"]),
        # 全量分母（含 0 结果查询，绝不粉饰）
        "avg_top5_relevance_all": _avg("top5_rate", all_items),
        "avg_top10_relevance_all": _avg("top10_rate", all_items),
        "avg_primary_rate_all": _avg("primary_rate", all_items),
        "primary_hit_in_top5_query_rate": round(
            sum(1 for i in all_items if i["primary_any_top5"]) / max(1, len(all_items)), 4
        ),
        "dated_hit_ratio": round(
            sum(i["dated_hits"] for i in all_items) / max(1, sum(len(i["results"]) for i in all_items)), 4
        ),
        # 非空查询分母（与 v0.4.1 口径可比）
        "avg_top5_relevance_nonempty": _avg("top5_rate", non_empty),
        "avg_primary_rate_nonempty": _avg("primary_rate", non_empty),
        "avg_duplicate_ratio": _avg("duplicate_ratio", non_empty),
        "avg_latency_ms": int(sum(i["latency_ms"] for i in all_items) / max(1, len(all_items))),
        "by_category": cat_summary,
    }

    if do_fetch:
        attempted = fetched_ok = text_ok = html_present = 0
        fetch_details = []
        for it in all_items[:18]:  # 抽样前18条或每类代表URL做真实网页抓取验证，控制外网负载
            cand = [r for r in it["results"] if r["decision"] == "ACCEPT" or r["is_primary"]]
            if not cand:
                continue
            target = cand[0]
            attempted += 1
            pg = fetch_page(target["url"], timeout=15)
            ok_flag = bool(pg.get("ok"))
            chars = int(pg.get("chars") or 0)
            has_html = bool(pg.get("html"))
            fetched_ok += 1 if ok_flag else 0
            text_ok += 1 if chars >= 200 else 0
            html_present += 1 if has_html else 0
            fetch_details.append({
                "id": it["id"],
                "url": target["url"][:180],
                "ok": ok_flag,
                "chars": chars,
                "has_html": has_html,
                "error": pg.get("error"),
            })
        res["fetch_probe"] = {
            "attempted": attempted,
            "ok": fetched_ok,
            "text_ge_200": text_ok,
            "html_retained": html_present,
            "success_rate": round(fetched_ok / max(1, attempted), 4),
            "valid_body_rate": round(text_ok / max(1, attempted), 4),
            "details": fetch_details,
        }

    res["finished_at"] = datetime.now(timezone.utc).isoformat()
    out_file = OUT_DIR / f"search_benchmark_36q_{tag}.json"
    out_file.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("\n=== SUMMARY ===", json.dumps(res["summary"], ensure_ascii=False, indent=2))
    if "fetch_probe" in res:
        fp = {k: v for k, v in res["fetch_probe"].items() if k != "details"}
        print("=== FETCH ===", json.dumps(fp, ensure_ascii=False))
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="before", choices=["before", "after", "probe"])
    ap.add_argument("--no-fetch", action="store_true")
    args = ap.parse_args()
    run_benchmark(args.tag, do_fetch=not args.no_fetch)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
