# -*- coding: utf-8 -*-
"""快速裸探测：确认哪些端点在本机网络下真的能通。只打印，不落盘。"""
import json
import os
import time
import urllib.request
import urllib.error
import urllib.parse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")


def raw_get(url, timeout=20, headers=None):
    h = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8"}
    if headers:
        h.update(headers)
    req = urllib.request.Request(url, headers=h)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = r.read(400000)
            return {"status": r.status, "len": len(body), "ms": int((time.time() - t0) * 1000),
                    "head": body[:400].decode("utf-8", "replace"), "err": None}
    except Exception as e:  # noqa
        return {"status": getattr(e, "code", 0) or 0, "len": 0,
                "ms": int((time.time() - t0) * 1000), "head": "", "err": "%s: %s" % (type(e).__name__, e)}


def main():
    env_keys = {k: ("set" if os.getenv(k) else "unset") for k in (
        "IW_SEARXNG_URL", "IW_BRAVE_API_KEY", "BRAVE_API_KEY", "IW_TAVILY_API_KEY",
        "TAVILY_API_KEY", "IW_EXA_API_KEY", "EXA_API_KEY", "IW_SERPER_API_KEY", "SERPER_API_KEY")}
    print("ENV:", json.dumps(env_keys, ensure_ascii=False))

    q = urllib.parse.quote("EU AI Act implementation timeline")
    tests = [
        ("ddg_html", "https://duckduckgo.com/html/?q=" + q),
        ("bing", "https://www.bing.com/search?q=" + q),
        ("searx.be", "https://searx.be/search?q=" + q + "&format=json"),
        ("gov.uk", "https://www.gov.uk/search/all?keywords=AI+safety"),
        ("arxiv", "https://arxiv.org/list/cs.AI/recent"),
        ("fedreg", "https://www.federalregister.gov/api/v1/documents.json?conditions[term]=AI&per_page=3"),
        ("jina", "https://r.jina.ai/https://www.gov.uk/"),
    ]
    for name, url in tests:
        r = raw_get(url)
        print("== %-10s status=%s len=%s ms=%s err=%s" % (name, r["status"], r["len"], r["ms"], r["err"]))
        print("   head:", r["head"][:180].replace("\n", " "))

    # ddgs 库
    try:
        from ddgs import DDGS
        t0 = time.time()
        with DDGS(timeout=20) as d:
            res = d.text("EU AI Act implementation timeline", max_results=5, region="us-en")
        print("== ddgs status=200 count=%d ms=%d" % (len(res), int((time.time() - t0) * 1000)))
        for x in res[:3]:
            print("   -", x.get("title", "")[:70], "|", x.get("href", "")[:80])
    except Exception as e:  # noqa
        print("== ddgs FAILED:", type(e).__name__, e)


main()
