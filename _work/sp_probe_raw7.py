# -*- coding: utf-8 -*-
"""第七轮：欧盟官方源候选取舍。"""
import json
import re
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def get(url, timeout=20, accept="*/*"):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": accept,
                                               "Accept-Language": "en-US,en;q=0.9"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.read(), r.headers.get("content-type", "")
    except Exception as e:  # noqa
        return getattr(e, "code", 0) or 0, b"", str(e)


tests = {
    "digital_strategy_html": "https://digital-strategy.ec.europa.eu/en/search?keys=AI%20Act",
    "data_europa_api": "https://data.europa.eu/api/hub/search/search?q=AI%20Act&limit=3",
    "eurlex_html": "https://eur-lex.europa.eu/legal-content/EN/TXT/HTML/?uri=CELEX:32024R1689",
    "ep_news": "https://www.europarl.europa.eu/news/en/search?q=AI+Act",
}
for k, u in tests.items():
    st, body, ct = get(u)
    print("%-22s status=%s len=%d ct=%s" % (k, st, len(body), ct[:40]))
    if k == "digital_strategy_html" and st == 200:
        h = body.decode("utf-8", "replace")
        hits = re.findall(r'<a[^>]+href="(/en/[^"#?]+)"[^>]*>(.*?)</a>', h, re.S)
        txt = [t for t in hits if re.sub("<[^>]+>", "", t[1]).strip()]
        print("   /en/ anchors:", len(hits), "with text:", len(txt))
        for u2, t2 in txt[:6]:
            print("     -", re.sub("<[^>]+>", "", t2).strip()[:60], "|", u2[:60])
    if k == "data_europa_api" and st == 200:
        try:
            d = json.loads(body)
            print("   keys:", list(d)[:8], "total:", d.get("result", {}).get("count"))
            for r in (d.get("result", {}).get("results") or [])[:3]:
                print("     -", (r.get("title") or {}).get("en", str(r.get("title")))[:60])
        except Exception as e:
            print("   json err", e, body[:200])
    if k == "ep_news" and st == 200:
        h = body.decode("utf-8", "replace")
        print("   anchors:", len(re.findall(r'<a[^>]+href="[^"]+"', h)), "title:", (re.search(r"<title>(.*?)</title>", h, re.S).group(1).strip()[:60] if "<title>" in h else "?"))
