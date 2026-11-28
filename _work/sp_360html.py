# -*- coding: utf-8 -*-
"""看清 360 移动版结果块的 HTML 结构。"""
import re
import sys
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, MOBILE_UA  # noqa: E402

url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": "欧盟 人工智能法案 实施时间", "rn": "10"})
r = http_get(url, timeout=20, ua=MOBILE_UA)
t = r.text
idxs = [m.start() for m in re.finditer(r"<h3", t)][:3]
for i in idxs:
    print("-----")
    print(t[i - 300:i + 700].replace("\n", " ")[:1000])
print("### link 形态:", len(re.findall(r"so\.com/link", t)), "| 直接 http 链接:",
      len(re.findall(r'href="(https?://(?!www\.so\.com)[^"]+)"', t)))
