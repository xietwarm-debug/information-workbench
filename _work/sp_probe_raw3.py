# -*- coding: utf-8 -*-
"""第三轮：验证可用端点的解析质量（bing / baidu / ecosia / so360 / marginalia / gov.uk API）。"""
import json
import time
import urllib.parse
import urllib.request
import re
from html import unescape

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def get(url, timeout=20, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7"}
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
        sn = re.search(r'<p[^>]*>(.*?)</p>', blk, re.S)
        out.append((unescape(re.sub("<[^>]+>", "", a.group(2))).strip(), a.group(1),
                    unescape(re.sub("<[^>]+>", "", sn.group(1))).strip()[:120] if sn else ""))
    return out


def parse_ecosia(html):
    out = []
    for m in re.finditer(r'<a[^>]+class="[^"]*result__link[^"]*"[^>]*href="([^"]+)"', html):
        out.append(m.group(1))
    return out


def parse_baidu(html):
    out = []
    for m in re.finditer(r'<h3[^>]*>.*?<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html, re.S):
        t = unescape(re.sub("<[^>]+>", "", m.group(2))).strip()
        if t:
            out.append((t, m.group(1)))
    return out


q_en = urllib.parse.quote("EU AI Act implementation timeline official")
q_zh = urllib.parse.quote("欧盟 人工智能法案 实施时间")

st, body, ms, err = get("https://www.bing.com/search?q=" + q_en + "&count=10")
html = body.decode("utf-8", "replace")
r = parse_bing(html)
print("bing status=%s ms=%s err=%s parsed=%d" % (st, ms, err, len(r)))
for t, u, s in r[:4]:
    print("   -", t[:70], "|", u[:70], "|", s[:60])

st, body, ms, err = get("https://www.bing.com/search?q=" + urllib.parse.quote("site:gov.uk AI safety institute"))
r2 = parse_bing(body.decode("utf-8", "replace"))
print("bing site: status=%s parsed=%d" % (st, len(r2)))
for t, u, s in r2[:4]:
    print("   -", t[:70], "|", u[:70])

st, body, ms, err = get("https://www.baidu.com/s?wd=" + q_zh + "&rn=10")
r3 = parse_baidu(body.decode("utf-8", "replace"))
print("baidu status=%s ms=%s parsed=%d" % (st, ms, len(r3)))
for t, u in r3[:4]:
    print("   -", t[:60], "|", u[:70])

st, body, ms, err = get("https://www.so.com/s?q=" + q_zh)
print("so360 status=%s ms=%s len=%d h3count=%d" % (st, ms, len(body), body.count(b"<h3")))

st, body, ms, err = get("https://www.ecosia.org/search?q=" + q_en)
print("ecosia status=%s ms=%s linkcount=%d" % (st, ms, len(parse_ecosia(body.decode("utf-8", "replace")))))

st, body, ms, err = get("https://search.marginalia.nu/search?query=" + q_en)
print("marginalia status=%s ms=%s hrefcount=%d" % (st, ms, body.count(b'href="http')))

# gov.uk 官方检索 JSON API：这是 official_site 的主力
st, body, ms, err = get("https://www.gov.uk/api/search.json?q=" + urllib.parse.quote("AI safety institute") + "&count=5")
print("govuk api status=%s ms=%s err=%s" % (st, ms, err))
if st == 200:
    d = json.loads(body)
    print("   total=%s results=%d" % (d.get("total"), len(d.get("results", []))))
    for x in d.get("results", [])[:3]:
        print("   -", x.get("title", "")[:60], "|", x.get("link", "")[:60], "|", x.get("public_timestamp"))
