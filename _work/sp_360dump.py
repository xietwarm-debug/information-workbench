# -*- coding: utf-8 -*-
"""把 360 移动版 h3 片段写入 _work/sp_360snip.txt 便于人工查看结构。"""
import re
import sys
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, MOBILE_UA  # noqa: E402

url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": "欧盟 人工智能法案 实施时间", "rn": "10"})
r = http_get(url, timeout=20, ua=MOBILE_UA)
t = r.text
open(r"E:\Work\search\information-workbench\_work\sp_360page.html", "w", encoding="utf-8").write(t)
out = []
for m in list(re.finditer(r"<h3", t))[:4]:
    i = m.start()
    out.append("----- offset %d -----\n%s\n" % (i, re.sub(r"\s+", " ", t[i - 200:i + 900])))
open(r"E:\Work\search\information-workbench\_work\sp_360snip.txt", "w", encoding="utf-8").write("\n".join(out))
print("written", len(t))
