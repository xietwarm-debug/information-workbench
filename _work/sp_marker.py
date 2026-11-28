# -*- coding: utf-8 -*-
"""确认 HTML 结果块的计数标记（gov.uk 检索页 / arXiv 列表页）。"""
import sys
sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, BROWSER_UA  # noqa: E402

tests = {
    "govuk_search": "https://www.gov.uk/search/all?keywords=AI+safety",
    "arxiv_list": "https://arxiv.org/list/cs.AI/recent",
    "bing": "https://www.bing.com/search?q=AI+safety",
}
pats = ["gem-c-document-list__item", 'class="gem-c-document-list', "govuk-search-result",
        'class="finder-result', "arxiv.org/abs/", '<li class="arxiv-result', 'class="b_algo"',
        "result__a"]
for name, url in tests.items():
    r = http_get(url, timeout=20, ua=BROWSER_UA, max_bytes=1_500_000)
    print("== %s status=%s len=%d" % (name, r.status, len(r.body)))
    for p in pats:
        c = r.text.count(p)
        if c:
            print("   %-32s x%d" % (p, c))
