# -*- coding: utf-8 -*-
"""第六轮：marginalia 结果结构 + 欧盟官方检索端点候选。"""
import re
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.geturl()
    except Exception as e:  # noqa
        return getattr(e, "code", 0) or 0, b"", str(e)


st, body, final = get("https://marginalia-search.com/search?query=AI+safety")
h = body.decode("utf-8", "replace")
i = h.find("AI safety")
seg = h[max(0, i - 200): i + 2500] if i > 0 else h[:2000]
print("marginalia status=%s final=%s" % (st, final[:60]))
print(re.sub(r"\s+", " ", seg)[:1800])
print("=" * 70)

cands = {
    "digital_strategy": "https://digital-strategy.ec.europa.eu/en/search?keys=AI%20Act",
    "ec_search": "https://commission.europa.eu/search_en?keys=AI+Act",
    "eurlex_cellar": "https://eur-lex.europa.eu/legal-content/EN/TXT/?uri=CELEX:32024R1689",
    "eu_publications": "https://op.europa.eu/en/search-results?p_p_id=eu_europa_publications_portlet_search_execution_SearchExecutionPortlet&keywords=AI+Act",
    "europa_search": "https://european-union.europa.eu/search?keys=AI+Act",
}
for k, u in cands.items():
    st, body, final = get(u)
    h = body.decode("utf-8", "replace")
    print("%-16s status=%s len=%d final=%s" % (k, st, len(body), str(final)[:70]))
    print("   title:", (re.search(r"<title>(.*?)</title>", h, re.S).group(1).strip()[:80] if "<title>" in h else "?"))
