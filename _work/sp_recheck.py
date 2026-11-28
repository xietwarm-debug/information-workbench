# -*- coding: utf-8 -*-
"""复测 360（是否有反爬/限流）与 europa SPARQL 的耗时。"""
import sys
import time
import urllib.parse

sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
from app.research.providers import http_get, BROWSER_UA, SearchRequest  # noqa: E402

q = "欧盟 人工智能法案 实施时间"
for attempt in (1, 2):
    url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": q, "rn": "10"})
    r = http_get(url, timeout=20, ua=BROWSER_UA, headers={"Accept": "text/html"})
    h = r.text
    print("360 try%d status=%s ms=%d len=%d h3=%d link=%d title=%s"
          % (attempt, r.status, r.elapsed_ms, len(r.body), h.count("<h3"),
             h.count("so.com/link"), (h.split("<title>")[1].split("</title>")[0][:60] if "<title>" in h else "?")))
    time.sleep(4)

# 英文查询
for attempt in (1,):
    url = "https://www.so.com/s?" + urllib.parse.urlencode({"q": "EU AI Act implementation timeline", "rn": "10"})
    r = http_get(url, timeout=20, ua=BROWSER_UA)
    print("360 EN status=%s h3=%d" % (r.status, r.text.count("<h3")))

# europa SPARQL 计时（去掉 ORDER BY 试试）
for label, order in (("with-order", " ORDER BY DESC(?date)"), ("no-order", "")):
    sparql = ("PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>\n"
              "SELECT DISTINCT ?work ?title ?date WHERE {\n"
              "  ?work cdm:work_title ?title .\n"
              "  ?work cdm:work_date_document ?date .\n"
              '  FILTER(CONTAINS(LCASE(STR(?title)), "implementation"))\n'
              '  FILTER(CONTAINS(LCASE(STR(?title)), "timeline"))\n'
              '  FILTER(LANG(?title) = "eng")\n'
              "}%s LIMIT 5\n" % order)
    url = ("https://publications.europa.eu/webapi/rdf/sparql?query=" + urllib.parse.quote(sparql)
           + "&format=application%2Fsparql-results%2Bjson")
    t0 = time.time()
    r = http_get(url, timeout=60, headers={"Accept": "application/sparql-results+json"})
    import json
    n = 0
    if r.ok:
        try:
            n = len(json.loads(r.body)["results"]["bindings"])
        except Exception:
            n = -1
    print("europa %-10s status=%s ms=%d rows=%d err=%s" % (label, r.status, int((time.time() - t0) * 1000), n, r.error))
