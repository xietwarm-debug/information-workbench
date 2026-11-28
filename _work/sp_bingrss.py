# -*- coding: utf-8 -*-
"""Bing RSS 端点 + 中文 Bing 结构排查。"""
import re
import sys
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, BROWSER_UA  # noqa: E402

for label, q in (("en", "EU AI Act implementation timeline official"),
                 ("zh", "欧盟 人工智能法案 实施时间"),
                 ("site", "site:gov.uk AI safety institute")):
    for fmt in ("rss", "html"):
        params = {"q": q, "format": "rss"} if fmt == "rss" else {"q": q, "count": "10"}
        url = "https://www.bing.com/search?" + urllib.parse.urlencode(params)
        r = http_get(url, timeout=20, ua=BROWSER_UA)
        t = r.text
        n_item = t.count("<item>")
        n_algo = t.count('class="b_algo"')
        print("bing-%s-%s status=%s ms=%d len=%d item=%d algo=%d"
              % (label, fmt, r.status, r.elapsed_ms, len(r.body), n_item, n_algo))
        if fmt == "rss" and n_item:
            for m in re.finditer(r"<item>(.*?)</item>", t, re.S)[:0] if False else list(
                    re.finditer(r"<item>(.*?)</item>", t, re.S))[:3]:
                blk = m.group(1)
                ti = re.search(r"<title>(.*?)</title>", blk, re.S)
                li = re.search(r"<link>(.*?)</link>", blk, re.S)
                print("     -", (ti.group(1) if ti else "")[:60], "|", (li.group(1) if li else "")[:70])
