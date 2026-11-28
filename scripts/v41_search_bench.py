#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_search_bench.py —— Stage 1 搜索质量基准（20 条冻结真实查询）

指标（全部真实网络请求）：
  前5/前10 相关率、原始材料命中率、重复比例、抓取成功率、有效正文率、每次成本、稳定性
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "evidence" / "v0.4.1"
OUT.mkdir(parents=True, exist_ok=True)

from app.research import quality                     # noqa: E402
from app.research.providers import SearchRequest, SearchRouter   # noqa: E402

# 20 条冻结查询：覆盖 10 个场景（官方公告/政策原文/论文/统计/技术文档/独立评测/
# 后续进展/中文/英文/其他语言）
QUERIES = [
    ("official_announcement", "FCA AI Spotlight Observatory official announcement", "en"),
    ("official_announcement", "NVIDIA quarterly results press release", "en"),
    ("policy_text", "EU AI Act general purpose AI obligations official text", "en"),
    ("policy_text", "英国 FCA 人工智能 监管 政策 官方", "zh"),
    ("paper", "retrieval augmented generation survey arxiv", "en"),
    ("paper", "涌现约束 全球陆地碳汇 论文", "zh"),
    ("statistics", "UK public electric vehicle charging infrastructure statistics", "en"),
    ("statistics", "美国 消费者价格指数 2026 统计", "zh"),
    ("tech_doc", "Kubernetes 1.31 release notes API deprecation", "en"),
    ("tech_doc", "PostgreSQL 17 documentation logical replication", "en"),
    ("independent_review", "independent evaluation of AI safety institute methodology", "en"),
    ("independent_review", "Meta Llama independent benchmark review", "en"),
    ("followup", "OpenAI GPT-5 rollout update follow-up", "en"),
    ("followup", "欧盟 芯片法案 实施 最新进展", "zh"),
    ("zh_general", "鸿蒙 原生 应用 生态 进展", "zh"),
    ("zh_general", "中国 新能源汽车 出口 数据", "zh"),
    ("en_general", "Federal Reserve interest rate decision statement", "en"),
    ("en_general", "semiconductor export controls update", "en"),
    ("other_lang", "Bundesnetzagentur Strommarkt Daten 2026", "de"),
    ("other_lang", "日本 半導体 輸出 規制 最新", "ja"),
]


def main() -> int:
    router = SearchRouter()
    res = {"started_at": datetime.now(timezone.utc).isoformat(),
           "providers_available": {p.name: p.available() for p in router.providers},
           "items": []}
    for scene, q, lang in QUERIES:
        t0 = time.time()
        hits, err = [], None
        try:
            hits = router.search(SearchRequest(query=q,
                                               language=("zh" if lang == "zh" else "en"),
                                               max_results=10, purpose="BENCH",
                                               task_id=None)) or []
        except Exception as e:  # noqa: BLE001
            err = str(e)[:200]
        lat = int((time.time() - t0) * 1000)
        needles = quality.query_tokens(q)
        rows = []
        for i, h in enumerate(hits[:10]):
            sc = quality.score_result(title=getattr(h, "title", None),
                                      url=getattr(h, "url", ""),
                                      snippet=getattr(h, "snippet", None),
                                      needles=needles)
            rows.append({"rank": i + 1, "title": (getattr(h, "title", "") or "")[:120],
                         "url": getattr(h, "url", "")[:200],
                         "provider": getattr(h, "provider", None),
                         "score": sc["score"], "decision": sc["decision"],
                         "reasons": sc["reasons"][:3],
                         "is_primary": sc["is_primary"], "domain": sc["domain"]})
        top5 = rows[:5]
        top10 = rows[:10]
        rel5 = sum(1 for r in top5 if r["decision"] == "ACCEPT")
        rel10 = sum(1 for r in top10 if r["decision"] == "ACCEPT")
        prim = sum(1 for r in top10 if r["is_primary"])
        urls = [r["url"] for r in top10]
        dup = len(urls) - len(set(urls))
        item = {"scene": scene, "query": q, "language": lang, "latency_ms": lat,
                "returned": len(hits), "error": err,
                "top5_relevant": rel5, "top5_rate": round(rel5 / max(1, len(top5)), 3),
                "top10_relevant": rel10,
                "top10_rate": round(rel10 / max(1, len(top10)), 3),
                "primary_hits": prim,
                "primary_rate": round(prim / max(1, len(top10)), 3),
                "duplicate_ratio": round(dup / max(1, len(top10)), 3),
                "providers_used": sorted({r["provider"] for r in top10
                                          if r["provider"]}),
                "results": rows}
        res["items"].append(item)
        print("%-24s ret=%2d rel@5=%d rel@10=%2d prim=%d %5dms %s"
              % (scene, len(hits), rel5, rel10, prim, lat, (err or "")[:40]), flush=True)

    ok = [i for i in res["items"] if not i["error"] and i["returned"] > 0]
    def _avg(key, items):
        return round(sum(i[key] for i in items) / max(1, len(items)), 4)
    res["summary"] = {
        "queries": len(res["items"]), "queries_with_results": len(ok),
        "avg_top5_relevance": _avg("top5_rate", ok),
        "avg_top10_relevance": _avg("top10_rate", ok),
        "avg_primary_rate": _avg("primary_rate", ok),
        "avg_duplicate_ratio": _avg("duplicate_ratio", ok),
        "avg_latency_ms": int(sum(i["latency_ms"] for i in ok) / max(1, len(ok))),
        "errors": sum(1 for i in res["items"] if i["error"]),
        "zero_result": sum(1 for i in res["items"] if i["returned"] == 0),
        "cost_usd": 0.0,
        "cost_note": "无凭据通道均无公示单价，实际计费 0；若用商业 API 需按各自定价另计",
    }

    # 抓取成功率（对每条查询的第一条 ACCEPT 结果做真实抓取）
    from app.research.providers import fetch_page
    fetched = attempted = oktext = 0
    details = []
    for it in res["items"]:
        acc = [r for r in it["results"] if r["decision"] == "ACCEPT"]
        if not acc:
            continue
        attempted += 1
        try:
            pg = fetch_page(acc[0]["url"])
        except Exception as e:  # noqa: BLE001
            pg = {"ok": False, "error": str(e)[:100]}
        okk = bool(pg.get("ok"))
        fetched += 1 if okk else 0
        chars = pg.get("chars") or 0
        oktext += 1 if chars >= 200 else 0
        details.append({"query": it["query"], "url": acc[0]["url"][:150],
                        "ok": okk, "chars": chars, "error": pg.get("error")})
    res["fetch"] = {"attempted": attempted, "ok": fetched, "text_ok": oktext,
                    "success_rate": round(fetched / max(1, attempted), 3),
                    "text_rate": round(oktext / max(1, attempted), 3),
                    "details": details}
    res["finished_at"] = datetime.now(timezone.utc).isoformat()
    (OUT / "search_benchmark_20q.json").write_text(
        json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nSUMMARY:", json.dumps(res["summary"], ensure_ascii=False))
    print("FETCH:", json.dumps({k: v for k, v in res["fetch"].items() if k != "details"},
                               ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
