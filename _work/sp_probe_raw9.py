# -*- coding: utf-8 -*-
"""测试欧盟官方 SPARQL（Cellar）能否做无凭据检索。"""
import json
import time
import urllib.parse
import urllib.request

UA = "InformationWorkbench/0.4 (+local research)"
sparql = """
PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>
SELECT DISTINCT ?work ?title ?date WHERE {
  ?work cdm:work_title ?title .
  ?work cdm:work_date_document ?date .
  FILTER(CONTAINS(LCASE(STR(?title)), "artificial intelligence act"))
  FILTER(LANG(?title) = "eng")
} ORDER BY DESC(?date) LIMIT 5
"""
url = ("https://publications.europa.eu/webapi/rdf/sparql?query="
       + urllib.parse.quote(sparql) + "&format=application%2Fsparql-results%2Bjson")
req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
t0 = time.time()
try:
    with urllib.request.urlopen(req, timeout=45) as r:
        body = r.read(200000)
        print("status=%s ms=%d len=%d" % (r.status, int((time.time() - t0) * 1000), len(body)))
        d = json.loads(body)
        rows = d["results"]["bindings"]
        print("rows=", len(rows))
        for x in rows[:5]:
            print("  -", x["title"]["value"][:70], "|", x["date"]["value"][:10], "|", x["work"]["value"][-40:])
except Exception as e:  # noqa
    print("FAILED %s ms=%d: %s" % (type(e).__name__, int((time.time() - t0) * 1000), e))
