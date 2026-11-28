# -*- coding: utf-8 -*-
"""第四轮：bing site: 语法是否生效、crossref/openalex/arxiv 复测、sogou 结构。"""
import json
import re
import time
import urllib.parse
import urllib.request
from html import unescape

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def get(url, timeout=25, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), int((time.time() - t0) * 1000), None
    except Exception as e:  # noqa
        return getattr(e, "code", 0) or 0, b"", int((time.time() - t0) * 1000), str(e)


def parse_bing(html):
    out = []
    for m in re.finditer(r'<li class="b_algo".*?</li>', html, re.S):
        blk = m.group(0)
        a = re.search(r'<h2><a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
        if not a:
            continue
        out.append((unescape(re.sub("<[^>]+>", "", a.group(2))).strip(), a.group(1)))
    return out


for q in ["site:gov.uk AI safety institute",
          "site:gov.uk \"AI safety institute\"",
          "EU AI Act implementation timeline official"]:
    st, body, ms, err = get("https://www.bing.com/search?q=" + urllib.parse.quote(q) + "&count=10&setlang=en")
    rs = parse_bing(body.decode("utf-8", "replace"))
    gov = [u for _, u in rs if "gov.uk" in u]
    print("bing q=%r status=%s parsed=%d gov.uk_hits=%d" % (q[:40], st, len(rs), len(gov)))
    for t, u in rs[:5]:
        print("     -", t[:60], "|", u[:80])

# crossref
st, body, ms, err = get("https://api.crossref.org/works?query.bibliographic="
                        + urllib.parse.quote("EU AI Act implementation timeline") + "&rows=5&select=title,URL,DOI,issued")
print("crossref status=%s ms=%s err=%s" % (st, ms, err))
if st == 200:
    d = json.loads(body)
    print("   total=%s" % d["message"].get("total-results"))
    for it in d["message"]["items"][:3]:
        print("   -", (it.get("title") or [""])[0][:60], "|", it.get("URL", "")[:60])

# openalex 带 mailto
st, body, ms, err = get("https://api.openalex.org/works?search=AI%20Act&per-page=3&mailto=research@example.org")
print("openalex(mailto) status=%s ms=%s err=%s" % (st, ms, err))
if st == 200:
    d = json.loads(body)
    for w in d.get("results", [])[:3]:
        print("   -", (w.get("title") or "")[:60], "|", w.get("doi"))

# arxiv export api 复测（arxiv 有速率限制，稍等）
time.sleep(3)
st, body, ms, err = get("https://export.arxiv.org/api/query?search_query=all:electron&max_results=2")
print("arxiv api status=%s ms=%s err=%s len=%s" % (st, ms, err, len(body)))

# sogou
st, body, ms, err = get("https://www.sogou.com/web?query=" + urllib.parse.quote("欧盟 人工智能法案 实施时间"))
print("sogou status=%s ms=%s len=%d vrwrap=%d h3=%d" % (st, ms, len(body), body.count(b"vrwrap"), body.count(b"<h3")))

# 360 解析
st, body, ms, err = get("https://www.so.com/s?q=" + urllib.parse.quote("欧盟 人工智能法案 实施时间"))
html = body.decode("utf-8", "replace")
res = re.findall(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S)
print("so360 status=%s parsed=%d" % (st, len(res)))
for u, t in res[:4]:
    print("     -", unescape(re.sub("<[^>]+>", "", t)).strip()[:50], "|", u[:70])
