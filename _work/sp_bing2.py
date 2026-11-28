# -*- coding: utf-8 -*-
"""验证 Bing 跳转链解包 + 360 是否恢复（换 UA / 移动 UA）。"""
import sys
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import (  # noqa: E402
    http_get, BROWSER_UA, SearchRequest, BingHtmlProvider, So360Provider,
)

p = BingHtmlProvider()
hits = p.search(SearchRequest(query="EU AI Act timeline", max_results=5))
print("bing hits=%d" % len(hits))
for h in hits:
    print("   -", h.title[:55], "|", h.url[:90])

for label, ua in [("browser", BROWSER_UA),
                  ("mobile", "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                             "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")]:
    url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": "欧盟 人工智能法案 实施时间", "rn": "10"})
    r = http_get(url, timeout=20, ua=ua)
    t = r.text
    print("360 %-7s status=%s h3=%d title=%s" % (label, r.status, t.count("<h3"),
          t.split("<title>")[1].split("</title>")[0][:30] if "<title>" in t else "?"))
