# -*- coding: utf-8 -*-
"""中文查询可用性复测：bing 中文、360 冷却后重试。"""
import re
import sys
import time
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, BROWSER_UA  # noqa: E402

q = "欧盟 人工智能法案 实施时间"

print("等待 90 秒，观察 360 限流是否恢复 ...")
time.sleep(90)

url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": q, "rn": "10"})
r = http_get(url, timeout=20, ua=BROWSER_UA)
h = r.text
print("360-zh status=%s h3=%d title=%s" % (r.status, h.count("<h3"),
      h.split("<title>")[1].split("</title>")[0][:40] if "<title>" in h else "?"))
for m in re.finditer(r'<h3[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', h, re.S):
    t = re.sub("<[^>]+>", "", m.group(2)).strip()
    print("   -", t[:50])

url = "https://www.bing.com/search?" + urllib.parse.urlencode({"q": q, "count": "10"})
r = http_get(url, timeout=20, ua=BROWSER_UA)
h = r.text
items = re.findall(r'<li class="b_algo".*?</li>', h, re.S)
print("bing-zh status=%s items=%d" % (r.status, len(items)))
for blk in items[:6]:
    m = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', blk, re.S)
    if m:
        print("   -", re.sub("<[^>]+>", "", m.group(2)).strip()[:50], "|", m.group(1)[:70])
