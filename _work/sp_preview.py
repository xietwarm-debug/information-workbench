# -*- coding: utf-8 -*-
"""三组真实查询的可用性预演（先看清各源返回什么，再决定 samples 写法）。"""
import sys
sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import SearchRequest, SearchRouter  # noqa: E402

router = SearchRouter()
queries = [
    SearchRequest(query="欧盟 人工智能法案 实施时间", language="zh", max_results=5, purpose="TOPIC"),
    SearchRequest(query="EU AI Act implementation timeline official", language="en", max_results=5,
                  purpose="PRIMARY_SOURCE"),
    SearchRequest(query="site:gov.uk AI safety institute", language="en", max_results=5,
                  purpose="SOURCE_DISCOVERY", include_domains=["gov.uk"]),
]
for req in queries:
    print("\n===== %s (lang=%s) =====" % (req.query, req.language))
    for name in ("bing_html", "official_site", "crossref", "so360", "ddgs"):
        hits = router.search_provider(name, req)
        print(" -- %s: %d 条 (status=%s err=%s)" % (name, len(hits), router.provider(name).last_status,
                                                    router.provider(name).last_error))
        for h in hits[:4]:
            print("      *", h.title[:70], "|", h.url[:70], "|", h.published_at)
