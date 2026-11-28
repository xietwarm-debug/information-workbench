# -*- coding: utf-8 -*-
"""验收检查：两份 evidence 文件的结构与关键数字 + 端到端可用性。"""
import json
import sys
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))

from app.research.providers import SearchRequest, SearchRouter, fetch_page  # noqa: E402

probe = json.loads((ROOT / "evidence/v0.4/search_provider_probe.json").read_text("utf-8"))
print("probe keys:", list(probe))
print("summary:", json.dumps(probe["summary"], ensure_ascii=False)[:900])
print("\n记录条目数:", len(probe["results"]))
for r in probe["results"]:
    print("  %-28s kind=%-16s avail=%-5s status=%-4s count=%-3s %6dms err=%s"
          % (r["name"], r["kind"], r["available_without_key"], r["http_status"],
             r["results_count"], r["latency_ms"], (r["error"] or "")[:50]))
print("\nfetch_page 记录:")
for f in probe["fetch_page"]:
    print("  %-28s ok=%-5s status=%-4s chars=%-6d %s" % (f["label"], f["ok"], f["status"],
                                                         f["chars"], (f["error"] or "")[:40]))

samples = json.loads((ROOT / "evidence/v0.4/search_samples.json").read_text("utf-8"))
print("\nsamples queries:", [(q["id"], q["query"]) for q in samples["queries"]])
for q in samples["queries"]:
    print("[%s] merged=%d" % (q["id"], q["merged"]["results_count"]))
    for p in q["providers"]:
        print("   %-14s %d 条 attempts=%s" % (p["provider"], p["results_count"],
                                              [(a["results"], a["latency_ms"]) for a in p["attempts"]]))
    for h in q["merged"]["hits"][:3]:
        print("     *", h["title"][:60], "|", h["url"][:70], "|", h["provider"])
print("supplementary(360 复测):", samples["supplementary"]["results_count"],
      samples["supplementary"]["error"])
print("page_fetches:", [(f["status"], f["chars"]) for f in samples["page_fetches"]])

# 端到端最小验证
print("\n== 端到端验证 ==")
router = SearchRouter()
hits = router.search(SearchRequest(query="EU AI Act implementation timeline",
                                   language="en", max_results=6, purpose="GAP_FILL"))
print("router.search ->", len(hits), "条")
for h in hits[:6]:
    print("   -", h.rank, h.provider, "|", h.title[:50], "|", h.canonical_url[:60])
r = fetch_page("https://www.gov.uk/")
print("fetch_page(gov.uk): ok=%s chars=%d title=%s" % (r["ok"], r["chars"], r["title"]))
print("router status:", [(s["name"], s["available"], s["total_calls"]) for s in router.status()])
