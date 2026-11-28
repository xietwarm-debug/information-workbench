# -*- coding: utf-8 -*-
"""第二轮：扩大候选端点，找出在本机网络真正可达的搜索源。"""
import json
import socket
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def raw_get(url, timeout=15, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(300000)
            return {"status": r.status, "len": len(body), "ms": int((time.time() - t0) * 1000),
                    "body": body, "err": None}
    except Exception as e:  # noqa
        return {"status": getattr(e, "code", 0) or 0, "len": 0,
                "ms": int((time.time() - t0) * 1000), "body": b"", "err": "%s: %s" % (type(e).__name__, e)}


def dns(host):
    try:
        return socket.gethostbyname(host)
    except Exception as e:  # noqa
        return "DNS-FAIL(%s)" % type(e).__name__


q = urllib.parse.quote("EU AI Act implementation timeline")
q_zh = urllib.parse.quote("欧盟 人工智能法案 实施时间")

cands = [
    ("ddg_lite", "https://lite.duckduckgo.com/lite/?q=" + q),
    ("ddg_html_alt", "https://html.duckduckgo.com/html/?q=" + q),
    ("mojeek", "https://www.mojeek.com/search?q=" + q),
    ("ecosia", "https://www.ecosia.org/search?q=" + q),
    ("startpage", "https://www.startpage.com/sp/search?query=" + q),
    ("marginalia", "https://search.marginalia.nu/search?query=" + q),
    ("baidu", "https://www.baidu.com/s?wd=" + q_zh),
    ("sogou", "https://www.sogou.com/web?query=" + q_zh),
    ("so360", "https://www.so.com/s?q=" + q_zh),
    ("yandex", "https://yandex.com/search/?text=" + q),
    ("searx_tiekoetter", "https://searx.tiekoetter.com/search?q=" + q + "&format=json"),
    ("searx_baresearch", "https://baresearch.org/search?q=" + q + "&format=json"),
    ("searx_opnxng", "https://opnxng.com/search?q=" + q + "&format=json"),
    ("searx_priv_au", "https://priv.au/search?q=" + q + "&format=json"),
    ("searx_inetol", "https://search.inetol.net/search?q=" + q + "&format=json"),
    ("openalex", "https://api.openalex.org/works?search=AI%20Act&per-page=3"),
    ("crossref", "https://api.crossref.org/works?query=AI+Act&rows=3"),
    ("arxiv_api", "https://export.arxiv.org/api/query?search_query=all:%22AI%20Act%22&max_results=3"),
    ("europa_news", "https://www.europa.eu/search?q=" + q),
    ("eurlex", "https://eur-lex.europa.eu/search.html?text=" + q),
    ("jina_retry", "https://r.jina.ai/https://www.gov.uk/"),
    ("gov_uk_search_json", "https://www.gov.uk/api/search.json?q=AI+safety&count=3"),
]

for name, url in cands:
    host = urllib.parse.urlparse(url).hostname
    r = raw_get(url, timeout=20 if name == "jina_retry" else 15)
    print("== %-20s %-26s ip=%-16s status=%s len=%s ms=%s err=%s"
          % (name, host, dns(host), r["status"], r["len"], r["ms"], r["err"]))
    if r["body"]:
        print("   head:", r["body"][:150].decode("utf-8", "replace").replace("\n", " "))
