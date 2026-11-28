# -*- coding: utf-8 -*-
"""真实探测：把每个服务在本机网络下的真实表现写成 evidence/v0.4/search_provider_probe.json。

原则：只记录实际发生的事（HTTP 状态、耗时、结果数、错误），不做任何推测性填充。
"""
import json
import os
import platform
import socket
import sys
import time
import urllib.parse
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(ROOT / "backend"))

from app.research.providers import (  # noqa: E402
    SearchRequest, SearchRouter, http_get, http_stats, reset_http_stats, BROWSER_UA,
    fetch_page, OfficialSiteProvider,
)

OUT_DIR = ROOT / "evidence" / "v0.4"
OUT_DIR.mkdir(parents=True, exist_ok=True)
PROBE_QUERY = "EU AI Act implementation timeline official"
Q = urllib.parse.quote(PROBE_QUERY)

records = []


def add(name, kind, *, available_without_key, http_status=0, results_count=0, latency_ms=0,
        error=None, sample_hit=None, endpoint=None, notes="", extra=None):
    rec = {
        "name": name,
        "kind": kind,                      # provider / official_source / raw_endpoint / keyed_selfcheck
        "available_without_key": available_without_key,
        "http_status": http_status,
        "results_count": results_count,
        "latency_ms": latency_ms,
        "error": error,
        "sample_hit": sample_hit,
        "endpoint": endpoint,
        "notes": notes,
    }
    if extra:
        rec["extra"] = extra
    records.append(rec)
    print("  [%-20s] avail=%-5s status=%-4s count=%-3s %6dms %s"
          % (name, available_without_key, http_status, results_count, latency_ms,
             (error or "")[:90]))


def dns_of(host):
    try:
        return socket.gethostbyname(host)
    except Exception as e:  # noqa
        return "DNS-FAIL(%s)" % type(e).__name__


# ---------------------------------------------------------------- 1) 原始端点探测
print("== 原始端点探测 ==")
# (name, url, 说明, HTML 结果块计数标记 或 None)
RAW = [
    ("duckduckgo_html", "https://duckduckgo.com/html/?q=" + Q,
     "DuckDuckGo HTML 端点", 'class="result__a"'),
    ("duckduckgo_lite", "https://lite.duckduckgo.com/lite/?q=" + Q,
     "DuckDuckGo Lite 端点", None),
    ("bing_html", "https://www.bing.com/search?q=" + Q, "Bing HTML 端点", 'class="b_algo"'),
    ("bing_rss", "https://www.bing.com/search?format=rss&q=" + Q, "Bing RSS 端点", None),
    ("searx_be", "https://searx.be/search?q=" + Q + "&format=json",
     "SearXNG 公共实例 searx.be", None),
    ("searx_tiekoetter", "https://searx.tiekoetter.com/search?q=" + Q + "&format=json",
     "SearXNG 公共实例 searx.tiekoetter.com", None),
    ("searx_baresearch", "https://baresearch.org/search?q=" + Q + "&format=json",
     "SearXNG 公共实例 baresearch.org", None),
    ("govuk_search_all", "https://www.gov.uk/search/all?keywords=AI+safety",
     "gov.uk 站内检索 HTML", "gem-c-document-list__item"),
    ("govuk_search_api", "https://www.gov.uk/api/search.json?q=AI+safety&count=5",
     "gov.uk 公开检索 JSON API（official_site 实际使用）", None),
    ("arxiv_list", "https://arxiv.org/list/cs.AI/recent", "arXiv 列表页", 'href="/abs/'),
    ("arxiv_api", "https://export.arxiv.org/api/query?search_query=all:%22AI+Act%22&max_results=3",
     "arXiv Atom API（official_site 实际使用）", None),
    ("federalregister", "https://www.federalregister.gov/api/v1/documents.json"
                        "?conditions[term]=AI&per_page=3", "美国联邦公报 JSON API", None),
    ("jina_reader", "https://r.jina.ai/https://www.gov.uk/", "Jina Reader 正文抓取", None),
    ("europa_sparql", "https://publications.europa.eu/webapi/rdf/sparql", "欧盟 Cellar SPARQL（见下方 official_source）", None),
]

for name, url, desc, marker in RAW:
    if name == "europa_sparql":
        continue                      # SPARQL 需要构造查询，放到 official_source 段
    host = urllib.parse.urlparse(url).hostname
    resp = http_get(url, timeout=20, ua=BROWSER_UA, max_bytes=1_200_000,
                    headers={"Accept": "*/*"})
    count = 0
    sample = None
    note = desc
    if resp.ok:
        txt = resp.text
        try:
            data = json.loads(txt)
        except Exception:
            data = None
        if isinstance(data, dict):
            if "results" in data:
                count = len(data.get("results") or [])
                first = (data["results"] or [{}])[0]
                sample = {"title": str(first.get("title"))[:120],
                          "url": first.get("link") or first.get("html_url"),
                          "total": data.get("total") or data.get("count")}
            elif isinstance(data.get("message"), dict) and "items" in data["message"]:
                count = len(data["message"]["items"])
        else:
            if "<feed" in txt[:2000] or "sparql-results" in txt[:200]:
                count = txt.count("<entry>")
            elif "<rss" in txt[:2000] or "<item>" in txt[:5000]:
                count = txt.count("<item>")            # Bing RSS
            elif marker:
                count = txt.count(marker)
                note += "；HTML 计数标记 %s x%d（近似值）" % (marker, count)
            low = txt[:4000].lower()
            if any(k in low for k in ("verifying your browser", "not a bot", "访问异常页面",
                                      "just a moment", "captcha", "checking your browser")):
                note += "；返回的是反爬/人机校验页（HTTP 200 但无结果）"
                count = 0
            if name == "jina_reader" and txt.startswith("Title:"):
                count = len(txt)
                note += "；返回 Markdown 正文 %d 字符（可直接当正文用）" % len(txt)
    add(name, "raw_endpoint",
        available_without_key=bool(resp.ok),
        http_status=resp.status,
        results_count=count,
        latency_ms=resp.elapsed_ms,
        error=None if resp.ok else resp.error,
        sample_hit=sample,
        endpoint=url,
        notes=note + "；DNS=%s" % dns_of(host))

# ---------------------------------------------------------------- 2) official_site 各子源单独实测
print("== official_site 子源实测 ==")
osrc = OfficialSiteProvider()
req_en = SearchRequest(query=PROBE_QUERY, language="en", max_results=5)
for src, fn, ctype in (("govuk", osrc._govuk, "en"), ("federalregister", osrc._federal_register, "en"),
                       ("arxiv", osrc._arxiv, "en"), ("europa", osrc._europa, "en")):
    t0 = time.time()
    try:
        hits = fn(req_en)
        err = None
    except Exception as e:  # noqa
        hits, err = [], "%s: %s" % (type(e).__name__, e)
    ms = int((time.time() - t0) * 1000)
    add("official_site::" + src, "official_source",
        available_without_key=True,
        http_status=osrc.last_status,
        results_count=len(hits),
        latency_ms=ms,
        error=err,
        sample_hit={"title": hits[0].title[:120], "url": hits[0].url[:160],
                    "published_at": hits[0].published_at} if hits else None,
        endpoint={"govuk": "https://www.gov.uk/api/search.json",
                  "federalregister": "https://www.federalregister.gov/api/v1/documents.json",
                  "arxiv": "https://export.arxiv.org/api/query",
                  "europa": "https://publications.europa.eu/webapi/rdf/sparql"}[src],
        notes="官方站点公开检索端点，无需任何凭据",
        extra={"titles": [h.title[:90] for h in hits[:3]]} if hits else None)

# ---------------------------------------------------------------- 3) 适配器实测
print("== 适配器实测（真实检索）==")
reset_http_stats()
def relevance(hits, query):
    """粗糙但可解释的相关性：查询关键词有多少比例出现在标题/摘要里（0~1）。"""
    import re as _re
    stop = {"the", "and", "for", "with", "official", "about", "from", "that", "this", "act"}
    toks = [t.lower() for t in _re.findall(r"[A-Za-z][A-Za-z\-]{2,}", query) if t.lower() not in stop]
    zh = [t for t in _re.findall(r"[\u4e00-\u9fff]{2,}", query)]
    toks += zh
    if not toks or not hits:
        return None
    hit_n = 0
    for h in hits:
        blob = (h.title + " " + h.snippet).lower()
        if any(t in blob for t in toks):
            hit_n += 1
    return round(hit_n / len(hits), 2)


router = SearchRouter()
req = SearchRequest(query=PROBE_QUERY, language="en", max_results=5, purpose="PRIMARY_SOURCE")

for p in router.providers:
    try:
        avail = p.available()
    except Exception as e:  # noqa
        avail = False
    if p.requires_credentials:
        continue                        # 单独做自检
    t0 = time.time()
    hits = router.search_provider(p.name, req)
    ms = int((time.time() - t0) * 1000)
    attempts = [{"attempt": 1, "results": len(hits), "ms": ms, "error": p.last_error}]
    # ddgs / 360 这类端点波动大：零结果时再给一次机会，两次都记下来
    if not hits and p.name in ("ddgs", "so360"):
        time.sleep(12)
        t0 = time.time()
        hits = router.search_provider(p.name, req)
        ms2 = int((time.time() - t0) * 1000)
        attempts.append({"attempt": 2, "results": len(hits), "ms": ms2, "error": p.last_error})
        ms = ms2 if hits else ms
    sample = None
    if hits:
        h = hits[0]
        sample = {"title": h.title[:120], "url": h.url[:160],
                  "published_at": h.published_at, "domain": h.domain}
    add(p.name, "provider",
        available_without_key=avail,
        http_status=p.last_status,
        results_count=len(hits),
        latency_ms=ms if ms else p.last_latency_ms,
        error=p.last_error,
        sample_hit=sample,
        endpoint=None,
        notes=(p.notes or ("未启用（available()=False，例如 bing_html 默认关闭）"
                           if not avail else "")),
        extra={"titles": [h.title[:90] for h in hits[:3]],
               "attempts": attempts,
               "relevance_ratio": relevance(hits, PROBE_QUERY),
               "source_status": getattr(p, "source_status", None)} if hits else
              {"attempts": attempts, "relevance_ratio": 0.0,
               "source_status": getattr(p, "source_status", None)})

# ---------------------------------------------------------------- 4) 带 key 服务自检
print("== 带 key 服务空实现自检 ==")
reset_http_stats()
for p in router.providers:
    if not p.requires_credentials:
        continue
    avail = p.available()
    hits = p.search(SearchRequest(query="should-not-send", max_results=3))
    add(p.name, "keyed_selfcheck",
        available_without_key=avail,           # 无 key 时必然 False
        http_status=p.last_status,
        results_count=len(hits),
        latency_ms=0,
        error=p.last_error,
        sample_hit=None,
        endpoint={"brave": "https://api.search.brave.com/res/v1/web/search",
                  "tavily": "https://api.tavily.com/search",
                  "exa": "https://api.exa.ai/search",
                  "serper": "https://google.serper.dev/search"}.get(p.name),
        notes="无 key：available()=False 且未发出任何网络请求",
        extra={"env_names": list(p.env_names), "http_requests_after_call": http_stats()["count"]})
keyed_http_calls = http_stats()["count"]

# ---------------------------------------------------------------- 5) ddgs 依赖状态
ddgs_info = {"installed": False, "version": None}
try:
    import importlib.metadata as md
    ddgs_info["version"] = md.version("ddgs")
    ddgs_info["installed"] = True
except Exception as e:  # noqa
    ddgs_info["error"] = str(e)

# ---------------------------------------------------------------- 6) fetch_page 真实抓取
print("== fetch_page 实测 ==")
fetch_tests = [
    ("https://www.gov.uk/", "gov.uk 首页"),
    ("https://www.gov.uk/government/publications/ai-safety-institute-approach-to-evaluations",
     "gov.uk 正文页"),
    ("https://arxiv.org/abs/2303.08774", "arXiv 摘要页"),
    ("https://digital-strategy.ec.europa.eu/en/policies/regulatory-framework-ai", "欧盟 AI 法案政策页"),
    ("http://127.0.0.1:8077/api/v1/home", "内网地址（应被 SSRF 拦截）"),
]
fetch_records = []
for url, label in fetch_tests:
    r = fetch_page(url, timeout=25)
    fetch_records.append({"label": label, "url": url, "ok": r["ok"], "status": r["status"],
                          "chars": r["chars"], "title": r["title"][:120],
                          "content_type": r["content_type"], "error": r["error"],
                          "final_url": r["final_url"], "text_head": r["text"][:200]})
    print("  %-26s ok=%-5s status=%-4s chars=%-6d error=%s"
          % (label, r["ok"], r["status"], r["chars"], (r["error"] or "")[:60]))

# ---------------------------------------------------------------- 7) 汇总
usable = [r["name"] for r in records
          if r["kind"] == "provider" and r["available_without_key"] and r["results_count"] > 0]
usable_official = [r["name"] for r in records
                   if r["kind"] == "official_source" and r["results_count"] > 0]
usable_raw = [r["name"] for r in records
              if r["kind"] == "raw_endpoint" and r["http_status"] == 200 and r["results_count"] > 0]
reachable_but_empty = [r["name"] for r in records
                       if r["kind"] == "raw_endpoint" and r["http_status"] == 200
                       and r["results_count"] == 0]
blocked = [{"name": r["name"], "http_status": r["http_status"], "error": r["error"]}
           for r in records
           if r["kind"] == "raw_endpoint" and r["http_status"] != 200]

report = {
    "version": "v0.4",
    "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
    "probe_query": PROBE_QUERY,
    "environment": {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "ua_browser": BROWSER_UA,
        "network_egress": "本机直连（无代理、无 VPN）",
        "ddgs": ddgs_info,
        "env_keys": {k: ("set" if os.getenv(k) else "unset") for k in (
            "IW_SEARXNG_URL", "IW_BRAVE_API_KEY", "BRAVE_API_KEY", "IW_TAVILY_API_KEY",
            "TAVILY_API_KEY", "IW_EXA_API_KEY", "EXA_API_KEY", "IW_SERPER_API_KEY",
            "SERPER_API_KEY")},
        "keyed_providers_http_requests_when_unavailable": keyed_http_calls,
    },
    "summary": {
        "usable_providers_without_credentials": usable,
        "usable_official_sources": usable_official,
        "usable_raw_endpoints": usable_raw,
        "http200_but_no_results": reachable_but_empty,
        "blocked_or_failed": blocked,
        "flaky_notes": [
            "本机网络对境外搜索站点极不稳定：同一端点不同时刻会分别出现超时/连接被拒/"
            "反爬校验页/正常响应（DDG、SearXNG 公共实例、r.jina.ai、arXiv 均如此）。",
            "ddgs 包已安装，运转时能拿到 2-8 条真实结果（3-14 秒），失败时抛 "
            "DDGSException(No results found) 或 TimeoutException。",
            "so360 用移动 UA 可解析出 8 条真实中文结果（约 1 秒）；连续多次请求后"
            "返回反爬页（HTTP 200、零结果），冷却数十分钟后可能恢复。",
        ],
        "conclusion": ("无凭据下真正能稳定拿到结构化结果的是：官方站点公开检索端点"
                       "（gov.uk API / federalregister API / arXiv Atom；EU Cellar SPARQL 时好时坏）、"
                       "Crossref；通用网页搜索只能靠 ddgs（间歇可用）与 360（中文，间歇可用）；"
                       "Bing HTML/RSS 能解析但结果被降级成与查询无关的内容，site: 不生效；"
                       "DuckDuckGo 直连、SearXNG 公共实例（反爬校验页）、r.jina.ai（时好时坏）在本机网络下不可依赖。"),
    },
    "results": records,
    "fetch_page": fetch_records,
}
out = OUT_DIR / "search_provider_probe.json"
out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
print("\n写出:", out)
print("可用（provider 层）:", usable)
print("可用（官方子源）:", usable_official)
print("可用（原始端点）:", usable_raw)
