# -*- coding: utf-8 -*-
"""检查 searx 公共实例：JSON 是否开启、HTML 是否能解析出结果；顺带复测 r.jina.ai。"""
import re
import sys
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, BROWSER_UA, DEFAULT_UA  # noqa: E402

q = "EU AI Act implementation timeline official"
Q = urllib.parse.quote(q)
for host in ("https://searx.be", "https://baresearch.org"):
    rj = http_get(host + "/search?q=" + Q + "&format=json", timeout=20, ua=BROWSER_UA)
    print("%-22s json: status=%s len=%d head=%s" % (host, rj.status, len(rj.body),
                                                    rj.text[:90].replace("\n", " ")))
    rh = http_get(host + "/search?q=" + Q, timeout=20, ua=BROWSER_UA)
    t = rh.text
    print("   html: status=%s len=%d article=%d result-link=%d title=%s"
          % (rh.status, len(t), t.count("<article"), t.count('class="result'), 
             (t.split("<title>")[1].split("</title>")[0][:50] if "<title>" in t else "?")))

r = http_get("https://r.jina.ai/https://www.gov.uk/", timeout=25, ua=DEFAULT_UA)
print("jina: status=%s len=%d head=%s" % (r.status, len(r.body), r.text[:160].replace("\n", " ")))
