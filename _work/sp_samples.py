# -*- coding: utf-8 -*-
"""用真实可用的服务跑 3 组查询，把原始结果写入 evidence/v0.4/search_samples.json。

- 每个查询用**独立 router**，避免上一组查询的失败把后续查询的 provider 打进冷却
  （冷却机制本身在 probes/multi-query 场景下是正确行为，这里为了拿到每组查询的
   干净基线而刻意隔离，并在文件里写明）。
- ddgs / so360 波动大：有限次重试，每次尝试都记录。
- 站点定向查询：Bing 实测忽略 site:，改用 official_site（gov.uk API），并记录归一化结果。
"""
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))

from app.research.providers import (  # noqa: E402
    SearchRequest, SearchRouter, fetch_page, split_site_operators, So360Provider,
)

OUT = ROOT / "evidence" / "v0.4" / "search_samples.json"
OUT.parent.mkdir(parents=True, exist_ok=True)

QUERIES = [
    {"id": "zh_eu_ai_act", "query": "欧盟 人工智能法案 实施时间", "language": "zh",
     "purpose": "TOPIC", "max_results": 8,
     "note": "中文查询：检验中文引擎（360 / ddgs）与学术库 crossref"},
    {"id": "en_eu_ai_act", "query": "EU AI Act implementation timeline official",
     "language": "en", "purpose": "PRIMARY_SOURCE", "max_results": 8,
     "note": "英文查询：优先官方来源（gov.uk / 联邦公报 / arXiv / 欧盟）"},
    {"id": "site_govuk_aisi", "query": "site:gov.uk AI safety institute",
     "language": "en", "purpose": "SOURCE_DISCOVERY", "max_results": 8,
     "note": "站点定向：Bing 忽略 site:（实测），改用 official_site + site: 归一化"},
]

PROVIDERS = ["ddgs", "so360", "bing_html", "crossref", "official_site"]
FLAKY = {"ddgs", "so360"}
MAX_ATTEMPTS = {"ddgs": 2, "so360": 3}
GAP = 40

result = {
    "version": "v0.4",
    "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    "notes": [
        "每组查询使用独立 SearchRouter 实例，隔离冷却状态，保证基线干净。",
        "ddgs / so360 在无凭据下可用性与本机网络强相关，重试次数已记录。",
    ],
    "queries": [],
}

for spec in QUERIES:
    router = SearchRouter(enable_cache=False)
    req = SearchRequest(query=spec["query"], language=spec["language"],
                        max_results=spec["max_results"], purpose=spec["purpose"])
    prepared = split_site_operators(req)
    entry = {
        "id": spec["id"], "query": spec["query"], "language": spec["language"],
        "purpose": spec["purpose"], "max_results": spec["max_results"],
        "note": spec["note"],
        "normalized_query": prepared.query,
        "include_domains_from_site_operator": prepared.include_domains,
        "available_providers_at_start": router.available_providers(),
        "providers": [],
        "merged": None,
    }
    print("\n===== %s | %s =====" % (spec["id"], spec["query"]))
    for name in PROVIDERS:
        p = router.provider(name)
        if p is None:
            continue
        if not p.available():
            entry["providers"].append({
                "provider": name, "requires_credentials": p.requires_credentials,
                "available": False, "attempts": [], "results_count": 0, "hits": [],
                "note": "未启用/未配置（available()=False），未发送任何请求",
            })
            print("  %-14s 未启用（available()=False），跳过" % name)
            continue
        attempts, hits = [], []
        for attempt in range(1, MAX_ATTEMPTS.get(name, 1) + 1):
            t0 = time.time()
            hits = router.search_provider(name, req)
            ms = int((time.time() - t0) * 1000)
            attempts.append({"attempt": attempt, "results": len(hits), "latency_ms": ms,
                             "http_status": p.last_status, "error": p.last_error})
            print("  %-14s attempt%d: %2d 条 %6dms status=%s %s"
                  % (name, attempt, len(hits), ms, p.last_status, (p.last_error or "")[:70]))
            if hits or name not in FLAKY:
                break
            if attempt < MAX_ATTEMPTS.get(name, 1):
                time.sleep(GAP)
        entry["providers"].append({
            "provider": name, "requires_credentials": p.requires_credentials,
            "available": p.available(), "attempts": attempts,
            "results_count": len(hits), "hits": [h.as_dict() for h in hits],
        })

    # 合并检索：结果不满额时再试一次（ddgs 波动会直接体现在合并结果里）
    merged_attempts = []
    merged = []
    for attempt in range(1, 3):
        t0 = time.time()
        merged = router.search(req, providers=PROVIDERS, use_cache=False,
                               limit=spec["max_results"] * 2)
        ms = int((time.time() - t0) * 1000)
        merged_attempts.append({"attempt": attempt, "results": len(merged), "latency_ms": ms})
        print("  merged attempt%d: %d 条 (%dms)" % (attempt, len(merged), ms))
        if len(merged) >= spec["max_results"] or attempt == 2:
            break
        time.sleep(15)
    entry["merged"] = {"latency_ms": merged_attempts[-1]["latency_ms"],
                       "results_count": len(merged),
                       "attempts": merged_attempts,
                       "hits": [h.as_dict() for h in merged]}
    result["queries"].append(entry)

# ---- 抽样抓正文：优先抓官方/学术的真实页面
print("\n== fetch_page 抽样 ==")
fetches, seen = [], set()
priority = ["official_site", "crossref", "so360", "ddgs", "bing_html"]
candidates = []
for entry in result["queries"]:
    for prov in entry["providers"]:
        if prov["provider"] in priority:
            for h in prov["hits"]:
                candidates.append((priority.index(prov["provider"]), entry["query"], h))
candidates.sort(key=lambda x: x[0])
for _, query, h in candidates:
    if len(fetches) >= 8:
        break
    if h["canonical_url"] in seen or h["domain"].endswith("bing.com"):
        continue
    seen.add(h["canonical_url"])
    r = fetch_page(h["url"], timeout=25)
    fetches.append({"query": query, "source_provider": h["provider"], "url": h["url"],
                    "final_url": r["final_url"], "ok": r["ok"], "status": r["status"],
                    "chars": r["chars"], "title": r["title"][:150], "error": r["error"],
                    "text_head": r["text"][:300]})
    print("  %-58s ok=%-5s chars=%-6d %s" % (h["url"][:58], r["ok"], r["chars"],
                                             (r["error"] or "")[:40]))
result["page_fetches"] = fetches

# ---- 补充观测：360 单独复测（说明限流波动，不是"一直可用"）
print("\n== 360 单独复测（冷却后）==")
time.sleep(60)
p360 = So360Provider()
t0 = time.time()
hits360 = p360.search(SearchRequest(query="欧盟 人工智能法案 实施时间", language="zh",
                                    max_results=8))
result["supplementary"] = {
    "name": "so360_retest",
    "note": "在样本采集后单独复测，用于说明 360 的限流波动（有时 8 条、有时反爬页零结果）",
    "latency_ms": int((time.time() - t0) * 1000),
    "http_status": p360.last_status,
    "results_count": len(hits360),
    "error": p360.last_error,
    "hits": [h.as_dict() for h in hits360],
}
print("  360 复测: %d 条 %dms err=%s" % (len(hits360), result["supplementary"]["latency_ms"],
                                        p360.last_error))
for h in hits360[:8]:
    print("     -", h.title[:60], "|", h.url[:70])

OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
print("\n写出:", OUT)

print("\n== 汇总 ==")
for entry in result["queries"]:
    print("[%s] %s" % (entry["id"], entry["query"]))
    for prov in entry["providers"]:
        lat = [a["latency_ms"] for a in prov["attempts"]]
        print("   %-14s 结果=%d 尝试=%d 延迟=%s" % (prov["provider"], prov["results_count"],
                                                  len(prov["attempts"]), lat))
    print("   merged         结果=%d 延迟=%dms" % (entry["merged"]["results_count"],
                                                 entry["merged"]["latency_ms"]))
