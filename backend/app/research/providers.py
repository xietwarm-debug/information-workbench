# -*- coding: utf-8 -*-
"""
providers.py — Information Workbench v0.4 统一搜索接入层
=======================================================

设计目标（务实版）
------------------
1. **一套请求/结果模型**：所有搜索服务都收敛到 ``SearchRequest`` / ``SearchHit``，
   上层（缺口检索、主源发现、后续追问）不需要关心底层是哪个引擎。
2. **无凭据也要有产出**：优先接"真的能跑通"的公开端点（官方站点公开检索 API +
   HTML 端点），而不是写一堆需要 key 的空壳。
3. **绝不误发 key**：带 key 的服务只从环境变量读，且 ``available() == False`` 时
   连一个字节的网络请求都不会发出（见 ``KeyedProvider.search``）。
4. **失败不外抛**：所有网络异常都被吞掉并记录到 ``last_error``，``search()`` 返回 ``[]``。
5. **日志脱敏**：``sk-*`` / ``Bearer *`` / ``X-API-KEY`` 等在写日志前统一替换。

环境变量（全部可选，缺失即降级，不报错）
----------------------------------------
- ``IW_SEARXNG_URL``           自建 SearXNG 实例根地址，例如 https://searx.example.com
- ``IW_BRAVE_API_KEY`` / ``BRAVE_API_KEY``
- ``IW_TAVILY_API_KEY`` / ``TAVILY_API_KEY``
- ``IW_EXA_API_KEY`` / ``EXA_API_KEY``
- ``IW_SERPER_API_KEY`` / ``SERPER_API_KEY``
- ``IW_UA``                    采集用 UA
- ``IW_HTTP_TIMEOUT``          单请求超时（秒）
- ``IW_SEARCH_CACHE_DIR``      结果缓存目录（默认 ``<repo>/_work/search_cache``）

不使用任何主数据库：缓存只落在内存和 ``_work/`` 下。
"""
from __future__ import annotations

import abc
import base64
import hashlib
import importlib.util
import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from collections import deque
from dataclasses import dataclass, field, asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Sequence

# --------------------------------------------------------------------------
# 基础常量
# --------------------------------------------------------------------------
# 本文件位于 <repo>/backend/app/research/providers.py
ROOT = Path(__file__).resolve().parents[3]
DEFAULT_CACHE_DIR = Path(os.getenv("IW_SEARCH_CACHE_DIR") or (ROOT / "_work" / "search_cache"))

DEFAULT_UA = os.getenv("IW_UA", "InformationWorkbench/0.4 (+personal research; local use)")
# HTML 端点需要浏览器 UA，否则容易被判定为爬虫直接拒绝
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36")
# 桌面 UA 访问 so.com 会被判定为异常流量（返回"访问异常页面"），移动 UA 实测正常
MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 "
             "(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1")

LOG = logging.getLogger("iw.research.providers")

# 连续失败多少次进入冷却、冷却时长（秒）
FAILURE_THRESHOLD = 3
COOLDOWN_SEC = 600


def _env(*names: str, default: str = "") -> str:
    """按顺序读取环境变量，返回第一个非空值。"""
    for n in names:
        v = os.getenv(n)
        if v is not None and v.strip():
            return v.strip()
    return default


def _timeout_default() -> int:
    try:
        return int(os.getenv("IW_HTTP_TIMEOUT", "") or 20)
    except ValueError:
        return 20


def _now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------
# 日志脱敏
# --------------------------------------------------------------------------
_REDACT_RULES = [
    (re.compile(r"sk-[A-Za-z0-9_\-]{4,}"), "sk-***"),
    (re.compile(r"(?i)\b(bearer)(\s+)[A-Za-z0-9._\-]{6,}"), r"\1\2***"),
    (re.compile(r"(?i)\b(tvly|brv|exa|serper)[-_]?[A-Za-z0-9._\-]{6,}"), r"\1-***"),
    (re.compile(r"(?i)((?:x-api-key|x-subscription-token|api[-_]?key|apikey|token)"
                r"\s*[:=]\s*)[A-Za-z0-9._\-]{6,}"), r"\1***"),
    (re.compile(r"(?i)(\?|&)(key|api_key|apikey|token)=([^&\s]+)"), r"\1\2=***"),
]


def redact(text: object) -> str:
    """把可能出现的密钥形态统一替换为 ***，任何写日志前都必须过这一层。"""
    s = "" if text is None else str(text)
    for pat, repl in _REDACT_RULES:
        s = pat.sub(repl, s)
    return s


def _log(level: int, msg: str, *args: Any) -> None:
    try:
        LOG.log(level, redact(msg % args if args else msg))
    except Exception:      # 日志本身绝不能抛
        pass


def log_debug(msg: str, *args: Any) -> None:
    _log(logging.DEBUG, msg, *args)


def log_info(msg: str, *args: Any) -> None:
    _log(logging.INFO, msg, *args)


def log_warn(msg: str, *args: Any) -> None:
    _log(logging.WARNING, msg, *args)


# --------------------------------------------------------------------------
# 标准化数据模型
# --------------------------------------------------------------------------
@dataclass
class SearchRequest:
    """统一的检索请求。字段全部可选，缺省即"不限制"。"""
    query: str
    language: str | None = None            # "zh" / "en" / ...
    country: str | None = None             # 国家/地区代码，如 "uk" / "us" / "cn"
    date_from: str | None = None           # ISO 日期，如 2025-01-01
    date_to: str | None = None
    include_domains: list[str] = field(default_factory=list)
    exclude_domains: list[str] = field(default_factory=list)
    content_type: str | None = None        # news / paper / pdf / dataset / official
    max_results: int = 10
    purpose: str = ""                      # PRIMARY_SOURCE / GAP_FILL / INDEPENDENT / FOLLOWUP / TOPIC / SOURCE_DISCOVERY
    task_id: str | None = None

    def cache_key(self) -> str:
        """缓存键 = 查询 + 语言 + 域名限制（外加会影响结果的少量字段）。"""
        payload = {
            "q": " ".join(self.query.split()).strip().lower(),
            "lang": (self.language or "").lower(),
            "country": (self.country or "").lower(),
            "from": self.date_from or "",
            "to": self.date_to or "",
            "inc": sorted(d.strip().lower() for d in self.include_domains if d.strip()),
            "exc": sorted(d.strip().lower() for d in self.exclude_domains if d.strip()),
            "ct": (self.content_type or "").lower(),
            "n": int(self.max_results),
        }
        raw = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()


@dataclass
class SearchHit:
    """统一结果。rank 为合并后排名；原始服务内排名见 extra["provider_rank"]。"""
    title: str
    url: str
    canonical_url: str
    snippet: str
    provider: str
    query: str
    rank: int
    published_at: str | None
    date_confidence: str            # HIGH / MEDIUM / LOW / UNKNOWN
    domain: str
    fetched_at: str
    content_type: str | None
    accessible: str | None          # OK / BLOCKED / UNKNOWN
    extra: dict = field(default_factory=dict)

    def as_dict(self) -> dict:
        return asdict(self)


# --------------------------------------------------------------------------
# URL 规范化
# --------------------------------------------------------------------------
_TRACKING_EXACT = {
    "gclid", "dclid", "fbclid", "msclkid", "yclid", "twclid", "igshid",
    "mc_cid", "mc_eid", "spm", "scm", "ref_src", "ref_url", "_hsenc", "_hsmi",
    "vero_id", "oly_enc_id", "oly_anon_id", "wickedid", "s_kwcid", "cmpid",
    "ncid", "wt.mc_id", "icid", "trk", "trkcampaign", "mkt_tok", "mod",
    "share", "share_from", "from", "isappinstalled", "scene", "clicktime",
}
_TRACKING_PREFIX = ("utm_", "pk_", "mtm_", "hsa_", "at_", "ns_", "piwik_")


def normalize_url(url: str) -> str:
    """URL 规范化：小写域名、去 utm/跟踪参数、去片段、去末尾斜杠、参数排序。

    只做"不改变语义"的整理，便于去重；不做缩短/改写域名（除小写）。
    """
    if not url:
        return ""
    try:
        parts = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return url.strip()
    scheme = (parts.scheme or "https").lower()
    host = (parts.hostname or "").lower()
    if not host:
        return url.strip()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        netloc = "%s:%d" % (host, port)
    else:
        netloc = host
    # 过滤跟踪参数并排序，保证同一资源不同来源得到同一键
    kept = []
    for k, v in urllib.parse.parse_qsl(parts.query, keep_blank_values=True):
        kl = k.lower()
        if kl in _TRACKING_EXACT or kl.startswith(_TRACKING_PREFIX):
            continue
        kept.append((k, v))
    kept.sort()
    query = urllib.parse.urlencode(kept, doseq=True)
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return urllib.parse.urlunsplit((scheme, netloc, path, query, ""))


def domain_of(url: str) -> str:
    try:
        return (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def _host_matches(host: str, domain: str) -> bool:
    h = (host or "").lower().lstrip(".")
    d = (domain or "").lower().lstrip(".")
    return bool(d) and (h == d or h.endswith("." + d))


def _passes_domain_filters(url: str, req: SearchRequest) -> bool:
    host = domain_of(url)
    if req.include_domains and not any(_host_matches(host, d) for d in req.include_domains):
        return False
    if req.exclude_domains and any(_host_matches(host, d) for d in req.exclude_domains):
        return False
    return True


_SITE_OPERATOR_RE = re.compile(r"\bsite:(\S+)", re.I)


def split_site_operators(req: SearchRequest) -> SearchRequest:
    """把查询里的 ``site:domain`` 拆成 include_domains。

    原因（实测）：Bing HTML 端点完全忽略 site: 运算符；gov.uk 官方 API 会把
    ``site``/``gov``/``uk`` 当作关键词去检索，结果全是噪声。因此统一在路由层
    把 site: 提取为域名约束，查询词只保留真正的内容词。
    """
    sites = [s.strip().rstrip(",") for s in _SITE_OPERATOR_RE.findall(req.query)]
    if not sites:
        return req
    rest = " ".join(_SITE_OPERATOR_RE.sub(" ", req.query).split())
    if not rest:
        rest = req.query
    domains = list(req.include_domains)
    for s in sites:
        d = s.lower()
        if d.startswith("www."):
            d = d[4:]
        if d and d not in domains:
            domains.append(d)
    return SearchRequest(
        query=rest, language=req.language, country=req.country,
        date_from=req.date_from, date_to=req.date_to,
        include_domains=domains, exclude_domains=list(req.exclude_domains),
        content_type=req.content_type, max_results=req.max_results,
        purpose=req.purpose, task_id=req.task_id,
    )


# --------------------------------------------------------------------------
# 轻量 HTTP 客户端（urllib 实现，只在这里出网，便于统计与断网测试）
# --------------------------------------------------------------------------
_HTTP_STATS = {"count": 0, "urls": [], "last_error": None}
_HTTP_STATS_LOCK = threading.Lock()


def http_stats() -> dict:
    """返回出网统计（探测脚本用它证明"无 key 时没有发请求"）。"""
    with _HTTP_STATS_LOCK:
        return {"count": _HTTP_STATS["count"],
                "urls": list(_HTTP_STATS["urls"])[-30:],
                "last_error": _HTTP_STATS["last_error"]}


def reset_http_stats() -> None:
    with _HTTP_STATS_LOCK:
        _HTTP_STATS["count"] = 0
        _HTTP_STATS["urls"] = []
        _HTTP_STATS["last_error"] = None


def _note_http(url: str) -> None:
    with _HTTP_STATS_LOCK:
        _HTTP_STATS["count"] += 1
        _HTTP_STATS["urls"].append(url)
        if len(_HTTP_STATS["urls"]) > 200:
            del _HTTP_STATS["urls"][:100]


class _CappedRedirect(urllib.request.HTTPRedirectHandler):
    """限制重定向次数（默认 3 次），避免被恶意站点拖死。"""
    max_redirections = 3


@dataclass
class HttpResponse:
    ok: bool
    status: int
    body: bytes
    final_url: str
    content_type: str
    elapsed_ms: int
    error: str | None = None

    @property
    def text(self) -> str:
        ct = (self.content_type or "").lower()
        enc = "utf-8"
        m = re.search(r"charset=([\w\-]+)", ct)
        if m:
            enc = m.group(1)
        try:
            return self.body.decode(enc, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


def http_get(url: str, timeout: int | None = None, headers: dict | None = None,
             max_bytes: int = 5_000_000, ua: str | None = None) -> HttpResponse:
    """GET 请求，**永不抛异常**。返回 HttpResponse，ok=False 时 error 里是原因。"""
    timeout = timeout or _timeout_default()
    hdrs = {
        "User-Agent": ua or DEFAULT_UA,
        "Accept": "application/json, text/html;q=0.9, */*;q=0.5",
        "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8,zh;q=0.7",
    }
    if headers:
        hdrs.update(headers)
    opener = urllib.request.build_opener(_CappedRedirect())
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    _note_http(url)
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(max_bytes + 1)
            if len(body) > max_bytes:
                body = body[:max_bytes]
            return HttpResponse(True, getattr(resp, "status", 200), body,
                                resp.geturl() or url,
                                resp.headers.get("content-type", "") or "",
                                int((time.time() - t0) * 1000))
    except urllib.error.HTTPError as e:
        try:
            body = e.read(max_bytes)
        except Exception:
            body = b""
        return HttpResponse(False, e.code or 0, body, url, "", int((time.time() - t0) * 1000),
                            "HTTP %s %s" % (e.code, e.reason))
    except (socket.timeout, TimeoutError) as e:
        return HttpResponse(False, 0, b"", url, "", int((time.time() - t0) * 1000),
                            "TIMEOUT: %s" % e)
    except urllib.error.URLError as e:
        reason = getattr(e, "reason", e)
        kind = "TIMEOUT" if "timed out" in str(reason).lower() else "NETWORK"
        return HttpResponse(False, 0, b"", url, "", int((time.time() - t0) * 1000),
                            "%s: %s" % (kind, reason))
    except Exception as e:                                  # noqa: BLE001
        return HttpResponse(False, 0, b"", url, "", int((time.time() - t0) * 1000),
                            "%s: %s" % (type(e).__name__, e))


def http_post_json(url: str, payload: dict, timeout: int | None = None,
                   headers: dict | None = None) -> HttpResponse:
    """POST JSON，同样永不抛异常。"""
    timeout = timeout or _timeout_default()
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = {"User-Agent": DEFAULT_UA, "Content-Type": "application/json",
            "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    opener = urllib.request.build_opener(_CappedRedirect())
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    _note_http(url)
    t0 = time.time()
    try:
        with opener.open(req, timeout=timeout) as resp:
            body = resp.read(5_000_000)
            return HttpResponse(True, getattr(resp, "status", 200), body, resp.geturl() or url,
                                resp.headers.get("content-type", "") or "",
                                int((time.time() - t0) * 1000))
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200_000)
        except Exception:
            body = b""
        return HttpResponse(False, e.code or 0, body, url, "", int((time.time() - t0) * 1000),
                            "HTTP %s %s" % (e.code, e.reason))
    except Exception as e:                                  # noqa: BLE001
        return HttpResponse(False, 0, b"", url, "", int((time.time() - t0) * 1000),
                            "%s: %s" % (type(e).__name__, e))


def _json_or_none(resp: HttpResponse) -> Any:
    if not resp.ok or not resp.body:
        return None
    try:
        return json.loads(resp.body.decode("utf-8", "replace"))
    except Exception:
        return None


def _unwrap_bing_redirect(url: str) -> str:
    """解开 Bing 的 ``/ck/a?...&u=a1<base64>`` 跳转链，拿回真实 URL。

    实测：Bing HTML/RSS 端点返回的结果链接常被包装成点击统计链，
    不解开就没法做域名过滤、去重和引用。
    """
    if "bing.com/ck/a" not in url:
        return url
    try:
        # HTML 里的 href 会把 & 转义成 &amp;，先还原再解析
        qs = urllib.parse.parse_qs(urllib.parse.urlsplit(url.replace("&amp;", "&")).query)
        raw = (qs.get("u") or [""])[0]
        if raw.startswith("a1"):
            raw = raw[2:]
        if not raw:
            return url
        decoded = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", "replace")
        if decoded.startswith("http"):
            return decoded
    except Exception as e:                                     # noqa: BLE001
        log_debug("解 Bing 跳转链失败：%s", e)
    return url


def _strip_tags(html: str) -> str:
    txt = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", html or "")
    txt = re.sub(r"(?s)<[^>]+>", " ", txt)
    txt = (txt.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"')
              .replace("&#39;", "'").replace("&lt;", "<").replace("&gt;", ">"))
    return " ".join(txt.split())


def _iso_date(value: Any) -> str | None:
    """把各种时间格式尽量规整成 ISO 字符串；失败返回 None。"""
    if not value:
        return None
    s = str(value).strip()
    if not s:
        return None
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return s
        if re.fullmatch(r"\d{4}/\d{2}/\d{2}", s):
            return s.replace("/", "-")
        m = re.match(r"(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})", s)
        if m:
            return m.group(1) + "T" + m.group(2) + "Z"
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}T.*", s):
            return s
    except Exception:
        pass
    return None


def _make_hit(*, title: str, url: str, snippet: str, provider: str, query: str,
              rank: int, published_at: Any = None, date_confidence: str = "UNKNOWN",
              content_type: str | None = None, accessible: str | None = "UNKNOWN",
              extra: dict | None = None) -> SearchHit:
    canon = normalize_url(url)
    return SearchHit(
        title=" ".join((title or "").split()) or url,
        url=url,
        canonical_url=canon,
        snippet=" ".join((snippet or "").split())[:600],
        provider=provider,
        query=query,
        rank=rank,
        published_at=_iso_date(published_at) if published_at else None,
        date_confidence=date_confidence if published_at else "UNKNOWN",
        domain=domain_of(url),
        fetched_at=_now_iso(),
        content_type=content_type,
        accessible=accessible,
        extra=dict(extra or {}),
    )


# --------------------------------------------------------------------------
# 提供方基类
# --------------------------------------------------------------------------
class SearchProvider(abc.ABC):
    """所有搜索服务的统一接口。子类只需实现 search()（和必要的 available()）。"""

    name: str = "base"
    requires_credentials: bool = False
    # 单服务限速/配额（可由路由覆盖）
    min_interval_sec: float = 1.0
    per_minute_limit: int = 30
    daily_quota: int = 2000
    # 单次调用总预算（秒），路由会用线程兜底
    call_timeout: int = 30
    timeout: int = 20

    def __init__(self) -> None:
        self.last_error: str | None = None
        self.last_status: int = 0
        self.last_latency_ms: int = 0
        self.notes: str = ""

    def available(self) -> bool:
        """当前环境下是否可用（不联网：只看配置/依赖）。"""
        return True

    @abc.abstractmethod
    def search(self, req: SearchRequest) -> list[SearchHit]:
        """执行检索。**不允许抛异常**，失败返回 []。"""
        raise NotImplementedError

    # 便于统一记录状态
    def _fail(self, msg: str, status: int = 0) -> list[SearchHit]:
        self.last_error = redact(msg)
        self.last_status = status
        log_warn("[%s] %s", self.name, msg)
        return []


class KeyedProvider(SearchProvider):
    """需要 API key 的服务基类。

    关键安全约束：``available()`` 为 False 时 ``search()`` 立即返回，
    **不会发出任何网络请求，也不会把 key 放进任何 URL/日志**。
    """

    requires_credentials = True
    env_names: tuple[str, ...] = ()

    def api_key(self) -> str:
        raw = _env(*self.env_names)
        if not raw:
            return ""
        low = raw.lower()
        # 占位符不算配置好（避免把示例值当 key 发出去）
        if low.startswith(("<", "your", "xxx", "placeholder", "changeme", "todo")):
            return ""
        return raw

    def available(self) -> bool:
        return bool(self.api_key())

    def search(self, req: SearchRequest) -> list[SearchHit]:
        key = self.api_key()
        if not key:
            self.last_error = "未配置 API key（按设计不发送任何请求）"
            log_debug("[%s] 无凭据，跳过", self.name)
            return []
        try:
            return self._search_with_key(req, key)
        except Exception as e:                                   # noqa: BLE001
            return self._fail("%s: %s" % (type(e).__name__, e))

    @abc.abstractmethod
    def _search_with_key(self, req: SearchRequest, key: str) -> list[SearchHit]:
        raise NotImplementedError


# --------------------------------------------------------------------------
# 1) SearXNG（用户自建实例）
# --------------------------------------------------------------------------
class SearxngProvider(SearchProvider):
    """自建 SearXNG 实例（JSON API）。需要 IW_SEARXNG_URL。"""

    name = "searxng"
    requires_credentials = False        # 不需要 key，但需要用户自建地址

    def __init__(self) -> None:
        super().__init__()
        self.base = _env("IW_SEARXNG_URL").rstrip("/")
        if not self.base:
            self.notes = "未设置 IW_SEARXNG_URL"

    def available(self) -> bool:
        return bool(self.base)

    def search(self, req: SearchRequest) -> list[SearchHit]:
        if not self.available():
            self.last_error = "未配置 IW_SEARXNG_URL"
            return []
        params = {"q": req.query, "format": "json", "safesearch": "0"}
        if req.language:
            params["language"] = req.language
        if req.country:
            params["locale"] = req.country
        url = self.base + "/search?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.timeout, headers={"Accept": "application/json"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("SearXNG 请求失败：%s（若返回 403，通常是实例未开启 json 格式）"
                              % (resp.error or "无法解析 JSON"), resp.status)
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("results") or [])[: req.max_results], start=1):
            u = item.get("url") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u, snippet=item.get("content") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=item.get("publishedDate"),
                date_confidence="MEDIUM" if item.get("publishedDate") else "UNKNOWN",
                content_type=req.content_type,
                extra={"engines": item.get("engines"), "score": item.get("score"),
                       "provider_rank": i},
            ))
        return hits


# --------------------------------------------------------------------------
# 2) 带 key 的商用搜索（无 key 时 available()==False）
# --------------------------------------------------------------------------
class BraveProvider(KeyedProvider):
    name = "brave"
    env_names = ("IW_BRAVE_API_KEY", "BRAVE_API_KEY")
    min_interval_sec = 1.1
    per_minute_limit = 50
    daily_quota = 1000

    def _search_with_key(self, req: SearchRequest, key: str) -> list[SearchHit]:
        params = {"q": req.query, "count": min(req.max_results, 20)}
        if req.country:
            params["country"] = req.country.upper()
        if req.language:
            params["search_lang"] = req.language
        url = "https://api.search.brave.com/res/v1/web/search?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.timeout,
                        headers={"X-Subscription-Token": key, "Accept": "application/json"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("Brave 请求失败：%s" % (resp.error or "无法解析 JSON"), resp.status)
        items = ((data.get("web") or {}).get("results") or [])
        hits: list[SearchHit] = []
        for i, item in enumerate(items[: req.max_results], start=1):
            u = item.get("url") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u,
                snippet=item.get("description") or item.get("profile", {}).get("long_name") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=item.get("page_age") or item.get("age"),
                date_confidence="LOW",
                content_type=req.content_type, extra={"provider_rank": i}))
        return hits


class TavilyProvider(KeyedProvider):
    name = "tavily"
    env_names = ("IW_TAVILY_API_KEY", "TAVILY_API_KEY")
    min_interval_sec = 1.0
    per_minute_limit = 30
    daily_quota = 500

    def _search_with_key(self, req: SearchRequest, key: str) -> list[SearchHit]:
        payload: dict[str, Any] = {
            "query": req.query,
            "max_results": min(req.max_results, 20),
            "search_depth": "basic",
            "include_answer": False,
        }
        if req.include_domains:
            payload["include_domains"] = list(req.include_domains)
        if req.exclude_domains:
            payload["exclude_domains"] = list(req.exclude_domains)
        if req.content_type == "news":
            payload["topic"] = "news"
        resp = http_post_json("https://api.tavily.com/search", payload, timeout=self.timeout,
                              headers={"Authorization": "Bearer " + key})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("Tavily 请求失败：%s" % (resp.error or "无法解析 JSON"), resp.status)
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("results") or [])[: req.max_results], start=1):
            u = item.get("url") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u, snippet=item.get("content") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=item.get("published_date"), date_confidence="MEDIUM",
                content_type=req.content_type, extra={"score": item.get("score"),
                                                      "provider_rank": i}))
        return hits


class ExaProvider(KeyedProvider):
    name = "exa"
    env_names = ("IW_EXA_API_KEY", "EXA_API_KEY")
    min_interval_sec = 1.0
    per_minute_limit = 20
    daily_quota = 300

    def _search_with_key(self, req: SearchRequest, key: str) -> list[SearchHit]:
        payload: dict[str, Any] = {
            "query": req.query,
            "numResults": min(req.max_results, 20),
            "type": "auto",
            "contents": {"text": {"maxCharacters": 500}},
        }
        if req.include_domains:
            payload["includeDomains"] = list(req.include_domains)
        if req.exclude_domains:
            payload["excludeDomains"] = list(req.exclude_domains)
        if req.date_from:
            payload["startPublishedDate"] = req.date_from
        if req.date_to:
            payload["endPublishedDate"] = req.date_to
        resp = http_post_json("https://api.exa.ai/search", payload, timeout=self.timeout,
                              headers={"x-api-key": key})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("Exa 请求失败：%s" % (resp.error or "无法解析 JSON"), resp.status)
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("results") or [])[: req.max_results], start=1):
            u = item.get("url") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u,
                snippet=item.get("text") or item.get("summary") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=item.get("publishedDate"), date_confidence="MEDIUM",
                content_type=req.content_type, extra={"author": item.get("author"),
                                                      "provider_rank": i}))
        return hits


class SerperProvider(KeyedProvider):
    name = "serper"
    env_names = ("IW_SERPER_API_KEY", "SERPER_API_KEY")
    min_interval_sec = 1.0
    per_minute_limit = 30
    daily_quota = 1000

    def _search_with_key(self, req: SearchRequest, key: str) -> list[SearchHit]:
        payload: dict[str, Any] = {"q": req.query, "num": min(req.max_results, 20)}
        if req.country:
            payload["gl"] = req.country.lower()
        if req.language:
            payload["hl"] = req.language.lower()
        resp = http_post_json("https://google.serper.dev/search", payload,
                              timeout=self.timeout, headers={"X-API-KEY": key})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("Serper 请求失败：%s" % (resp.error or "无法解析 JSON"), resp.status)
        items = data.get("organic") or []
        hits: list[SearchHit] = []
        for i, item in enumerate(items[: req.max_results], start=1):
            u = item.get("link") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u, snippet=item.get("snippet") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=item.get("date"), date_confidence="LOW",
                content_type=req.content_type, extra={"provider_rank": i}))
        return hits


# --------------------------------------------------------------------------
# 3) ddgs（DuckDuckGo 非官方客户端，无需 key）
# --------------------------------------------------------------------------
class DdgsProvider(SearchProvider):
    """★ 无需凭据。依赖 `pip install ddgs`。

    注意：ddgs 9.x 后端是 search.brave.com，在部分网络环境下不可达；
    届时 available() 仍为 True（包已装、不需要 key），但 search() 返回 [] 并记录错误。
    """

    name = "ddgs"
    requires_credentials = False
    min_interval_sec = 2.0
    per_minute_limit = 12
    daily_quota = 400
    # ddgs 内部会轮询多个后端，单次超时必须压短，否则会拖死整次合并检索
    timeout = 8
    call_timeout = 18

    def __init__(self) -> None:
        super().__init__()
        self._installed = importlib.util.find_spec("ddgs") is not None
        if not self._installed:
            self.notes = "未安装 ddgs（pip install ddgs）"

    def available(self) -> bool:
        return self._installed

    def search(self, req: SearchRequest) -> list[SearchHit]:
        if not self._installed:
            self.last_error = "未安装 ddgs"
            return []
        try:
            from ddgs import DDGS                     # 延迟导入，避免影响启动
        except Exception as e:                        # noqa: BLE001
            self._installed = False
            return self._fail("导入 ddgs 失败：%s" % e)
        region = {
            "zh": "cn-zh", "en": "us-en", "de": "de-de", "ja": "jp-jp", "fr": "fr-fr",
        }.get((req.language or "").lower()[:2], "wt-wt")
        t0 = time.time()
        raw = []
        try:
            with DDGS(timeout=self.timeout) as ddgs:
                for backend in ("auto", "html", "lite"):
                    try:
                        raw = ddgs.text(
                            req.query, region=region, safesearch="moderate",
                            backend=backend, max_results=min(req.max_results, 20),
                        ) or []
                        if raw:
                            break
                    except Exception as inner_e:  # noqa: BLE001
                        msg = str(inner_e)
                        if "No results found" in msg:
                            raw = []
                            continue
                        if backend == "lite":
                            raise
            self.last_status = 200
            self.last_error = None
        except Exception as e:                        # noqa: BLE001
            self.last_latency_ms = int((time.time() - t0) * 1000)
            if "No results found" in str(e):
                self.last_status = 200
                self.last_error = None
                return []
            return self._fail("ddgs 检索失败：%s: %s" % (type(e).__name__, e))
        self.last_latency_ms = int((time.time() - t0) * 1000)
        hits: list[SearchHit] = []
        for i, item in enumerate(raw[: req.max_results], start=1):
            u = item.get("href") or item.get("url") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            hits.append(_make_hit(
                title=item.get("title") or "", url=u, snippet=item.get("body") or "",
                provider=self.name, query=req.query, rank=i,
                date_confidence="UNKNOWN", content_type=req.content_type,
                extra={"provider_rank": i, "note": "ddgs 不返回发布时间，日期不可用"}))
        return hits


# --------------------------------------------------------------------------
# 4) HTML 端点（无凭据）：Bing / 360
# --------------------------------------------------------------------------
class BingHtmlProvider(SearchProvider):
    """★ 无需凭据。Bing 网页端 HTML 检索。

    实测限制（2026-11-28，见 evidence/v0.4/search_provider_probe.json）：
    - HTTP 200、能解析出 9-10 条结果，但 **site: 等高级运算符完全不生效**；
    - 结果相关性被明显降级：中文查询"欧盟 人工智能法案 实施时间"返回的是
      Docker 教程 / 机器学习入门页，与查询无关；
    - 结果链接常被包装成 ``bing.com/ck/a?...`` 点击统计链，需要解开。
    因此本适配器只作兜底：``available()`` 默认返回 False，需要显式
    ``IW_ENABLE_BING_HTML=1`` 才启用（避免把无关结果混进检索结果）。
    """

    name = "bing_html"
    requires_credentials = False
    min_interval_sec = 2.0
    per_minute_limit = 15
    daily_quota = 500

    def available(self) -> bool:
        """默认**关闭**：实测能解析出 9-10 条结果，但内容与查询无关
        （中文查询返回 Docker 教程/韩国税务网站），site: 也不生效。
        留着代码是为了可复现、可对比；要用请显式设置 IW_ENABLE_BING_HTML=1。
        """
        return _env("IW_ENABLE_BING_HTML").lower() in ("1", "true", "yes", "on")

    _ITEM_RE = re.compile(r'<li class="b_algo".*?</li>', re.S)
    _A_RE = re.compile(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.S)
    _SNIP_RE = re.compile(r'<p[^>]*>(.*?)</p>', re.S)

    def search(self, req: SearchRequest) -> list[SearchHit]:
        q = req.query
        domains = list(req.include_domains)
        if domains:
            q = q + " " + " OR ".join("site:%s" % d for d in domains)
        params = {"q": q, "count": str(min(req.max_results, 20)), "setlang": "en"}
        if req.country:
            params["cc"] = req.country.upper()
        url = "https://www.bing.com/search?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.timeout, ua=BROWSER_UA,
                        headers={"Accept": "text/html,application/xhtml+xml"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        if not resp.ok:
            return self._fail("Bing HTML 请求失败：%s" % resp.error, resp.status)
        html = resp.text
        hits: list[SearchHit] = []
        rank = 0
        for blk in self._ITEM_RE.findall(html):
            m = self._A_RE.search(blk)
            if not m:
                continue
            link = _unwrap_bing_redirect(m.group(1))
            title = _strip_tags(m.group(2))
            if not link.startswith("http"):
                continue
            if not _passes_domain_filters(link, req):
                continue
            sn = self._SNIP_RE.search(blk)
            rank += 1
            if rank > req.max_results:
                break
            hits.append(_make_hit(
                title=title, url=link, snippet=_strip_tags(sn.group(1)) if sn else "",
                provider=self.name, query=req.query, rank=rank,
                date_confidence="UNKNOWN", content_type=req.content_type,
                accessible="UNKNOWN",
                extra={"provider_rank": rank,
                       "note": "Bing HTML 端点：无凭据可用，但高级运算符/相关性受限"}))
        if not hits:
            self.last_error = "Bing HTML 未解析到结果（页面结构可能变化或触发反爬）"
        return hits


class So360Provider(SearchProvider):
    """★ 无需凭据。360 搜索（so.com）网页端，中文查询主用。

    实测要点（2026-11-28）：
    - 桌面 UA 会被判为异常流量，返回"访问异常页面"（HTTP 200 但零结果），
      **必须用移动 UA**；
    - 移动版结果链接形如 ``https://m.so.com/jump?u=<URL 编码的真实地址>&m=..``，
      不需要二次跳转就能解出真实 URL；
    - 日期只给"8月21日"这种相对文本，无法可靠补年份，故 published_at 留空、
      date_confidence=LOW。
    """

    name = "so360"
    requires_credentials = False
    min_interval_sec = 2.5
    per_minute_limit = 10
    daily_quota = 300

    # 标题块：<a class=alink href="..jump?u=.."><h3 class="res-title">标题</h3></a>
    _TITLE_RE = re.compile(
        r'<a[^>]+href="([^"]*?/jump\?u=[^"]+)"[^>]*>\s*<h3[^>]*class="res-title"[^>]*>(.*?)</h3>', re.S)
    _SNIP_RE = re.compile(r'<p class="g-main summary"[^>]*>(.*?)</p>', re.S)
    _ANY_SUMMARY_RE = re.compile(r'class="summary[^"]*"[^>]*>(.*?)</(?:div|p)>', re.S)
    _TIME_RE = re.compile(r"<time[^>]*>(.*?)</time>", re.S)

    def search(self, req: SearchRequest) -> list[SearchHit]:
        url = "https://www.so.com/s?" + urllib.parse.urlencode(
            {"q": req.query, "pn": "1", "rn": str(min(req.max_results, 20))})
        resp = http_get(url, timeout=self.timeout, ua=MOBILE_UA,
                        headers={"Accept": "text/html,application/xhtml+xml"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        if not resp.ok:
            return self._fail("360 搜索请求失败：%s" % resp.error, resp.status)
        html = resp.text
        if "访问异常页面" in html:
            return self._fail("360 搜索返回反爬页（访问异常页面）：HTTP 200 但无结果", resp.status)

        hits: list[SearchHit] = []
        matches = list(self._TITLE_RE.finditer(html))
        rank = 0
        for idx, m in enumerate(matches):
            title = _strip_tags(m.group(2))
            if not title:
                continue
            target = self._unwrap_jump(m.group(1))
            if not target.startswith("http"):
                continue
            if not _passes_domain_filters(target, req):
                continue
            # 摘要/时间都在本块之后的一小段里
            tail_end = matches[idx + 1].start() if idx + 1 < len(matches) else min(len(html), m.end() + 4000)
            tail = html[m.end():tail_end]
            sm = self._SNIP_RE.search(tail) or self._ANY_SUMMARY_RE.search(tail)
            snippet = _strip_tags(sm.group(1)) if sm else ""
            tm = self._TIME_RE.search(tail)
            date_text = _strip_tags(tm.group(1)) if tm else ""
            rank += 1
            if rank > req.max_results:
                break
            hits.append(_make_hit(
                title=title, url=target, snippet=snippet,
                provider=self.name, query=req.query, rank=rank,
                published_at=None, date_confidence="LOW",
                content_type=req.content_type, accessible="UNKNOWN",
                extra={"provider_rank": rank, "date_text": date_text,
                       "raw_link": m.group(1)[:200]}))
        if not hits:
            self.last_error = "360 搜索未解析到结果（页面结构可能变化）"
        return hits

    @staticmethod
    def _unwrap_jump(link: str) -> str:
        """把 m.so.com/jump?u=<编码地址> 还原成真实 URL。"""
        link = link.replace("&amp;", "&")
        try:
            qs = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)
            u = (qs.get("u") or [""])[0]
            if u.startswith("http"):
                return u
        except Exception:                                       # noqa: BLE001
            pass
        return link


# --------------------------------------------------------------------------
# 5) crossref（学术元数据，无需凭据）
# --------------------------------------------------------------------------
class CrossrefProvider(SearchProvider):
    """★ 无需凭据。Crossref REST API，适合 content_type=paper 的学术文献。"""

    name = "crossref"
    requires_credentials = False
    min_interval_sec = 1.0
    per_minute_limit = 20
    daily_quota = 500

    def search(self, req: SearchRequest) -> list[SearchHit]:
        params = {
            "query.bibliographic": req.query,
            "rows": str(min(req.max_results, 20)),
            "select": "title,URL,DOI,issued,abstract,container-title,type",
        }
        if req.date_from:
            params["filter"] = "from-pub-date:" + req.date_from
        url = "https://api.crossref.org/works?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.timeout,
                        headers={"Accept": "application/json",
                                 "User-Agent": DEFAULT_UA + " (mailto:research@localhost)"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("Crossref 请求失败：%s" % (resp.error or "无法解析 JSON"), resp.status)
        items = ((data.get("message") or {}).get("items") or [])
        hits: list[SearchHit] = []
        for i, item in enumerate(items[: req.max_results], start=1):
            u = item.get("URL") or ""
            if not u or not _passes_domain_filters(u, req):
                continue
            issued = None
            parts = ((item.get("issued") or {}).get("date-parts") or [[None]])[0]
            if parts and parts[0]:
                issued = "-".join("%02d" % p if idx else str(p) for idx, p in enumerate(parts))
            hits.append(_make_hit(
                title=(item.get("title") or [""])[0], url=u,
                snippet=_strip_tags(item.get("abstract") or "")[:600],
                provider=self.name, query=req.query, rank=i,
                published_at=issued, date_confidence="HIGH" if issued else "UNKNOWN",
                content_type="paper",
                extra={"doi": item.get("DOI"), "venue": (item.get("container-title") or [""])[0],
                       "type": item.get("type"), "provider_rank": i}))
        return hits


# --------------------------------------------------------------------------
# 6) official_site：直连已知官方站点的公开检索端点（无凭据，最可靠）
# --------------------------------------------------------------------------
class OfficialSiteProvider(SearchProvider):
    """★ 无需凭据。直接调用官方站点的公开检索端点：

    - ``govuk``          英国政府：https://www.gov.uk/api/search.json（JSON）
    - ``federalregister`` 美国联邦公报：/api/v1/documents.json（JSON）
    - ``arxiv``          arXiv Atom API：export.arxiv.org/api/query
    - ``europa``         欧盟 Cellar SPARQL：publications.europa.eu/webapi/rdf/sparql

    这些端点不需要 key、返回结构化数据，是 v0.4 在没有商业搜索 key 时的主力。
    """

    name = "official_site"
    requires_credentials = False
    min_interval_sec = 0.8
    per_minute_limit = 40
    daily_quota = 2000
    timeout = 10
    call_timeout = 35
    SOURCE_TIMEOUT = {
        "govuk": 10, "federalregister": 10, "europa": 10,
        "arxiv": 10, "github": 8, "peps": 8,
    }
    SRC_FAIL_LIMIT = 3
    SRC_COOLDOWN_SEC = 300

    DOMAIN_MAP = {
        "gov.uk": "govuk",
        "ons.gov.uk": "govuk",
        "federalregister.gov": "federalregister",
        "bis.gov": "federalregister",
        "ustr.gov": "federalregister",
        "arxiv.org": "arxiv",
        "europa.eu": "europa",
        "eur-lex.europa.eu": "europa",
        "publications.europa.eu": "europa",
        "github.com": "github",
        "python.org": "peps",
        "peps.python.org": "peps",
    }

    _META_WORDS = {
        "official", "text", "announcement", "press", "release", "paper", "arxiv",
        "doi", "preprint", "documentation", "docs", "blog", "update", "followup",
        "follow-up", "latest", "federal", "register", "gov", "uk",
    }
    _PEP_CACHE: dict[str, Any] = {"ts": 0.0, "data": None}

    def __init__(self) -> None:
        super().__init__()
        self._sources: dict[str, Callable[[SearchRequest], list[SearchHit]]] = {
            "govuk": self._govuk,
            "federalregister": self._federal_register,
            "arxiv": self._arxiv,
            "europa": self._europa,
            "github": self._github,
            "peps": self._peps,
        }
        self.source_status: dict[str, dict] = {}
        self._src_state: dict[str, dict] = {k: {"fails": 0, "cooldown_until": 0.0}
                                            for k in self._sources}

    def _pick_sources(self, req: SearchRequest) -> list[str]:
        wanted: list[str] = []
        for d in req.include_domains:
            src = self.DOMAIN_MAP.get(d.strip().lower().lstrip("."))
            if src and src not in wanted:
                wanted.append(src)
        if wanted:
            return wanted
        ql = req.query.lower()
        lang = (req.language or "").lower()[:2]
        ct = (req.content_type or "").lower()
        if re.search(r"\bpep\s*\d+\b|\bcpython\b", ql):
            return ["peps", "github"]
        if ct in ("paper", "preprint") or any(w in ql for w in ("arxiv", "preprint", "scaling laws", "transformer", "rag ", "retrieval augmented")):
            return ["arxiv", "github"] if any(w in ql for w in ("framework", "github", "open source")) else ["arxiv"]
        if any(w in ql for w in ("kubernetes", "postgresql", "rust ", "cpython", "github", "open-source", "开源", "框架")):
            return ["github", "arxiv"]
        if lang in ("de", "fr"):
            return ["europa"]
        if any(w in ql for w in ("uk ", "fca", "bank of england", "gov.uk", "british")):
            return ["govuk"]
        if any(w in ql for w in ("eu ", "european", "europa", "eurostat", "chips act", "ai act", "rgpd", "gdpr")):
            return ["europa", "govuk"]
        if any(w in ql for w in ("federal register", "ustr", "section 301", "bis ", "federal reserve", "fomc", "cisa", "nist", "bureau of economic")):
            return ["federalregister"]
        if ct in ("official", "gov", "policy", "pdf"):
            return ["govuk", "federalregister", "europa"]
        return ["govuk", "federalregister", "europa"]

    def search(self, req: SearchRequest) -> list[SearchHit]:
        out: list[SearchHit] = []
        errors: list[str] = []
        per_src = max(3, req.max_results)
        # 纯中日文且无拉丁字母词时：欧美官方英文/拉丁库不适用，静默返回 []（绝不标记 last_error 触发全局熔断！）
        latin_words = re.findall(r"[A-Za-z\u00c0-\u024f][A-Za-z0-9\u00c0-\u024f\-]{1,}", req.query)
        if not latin_words:
            self.last_error = None
            return []
        deadline = time.time() + self.call_timeout - 3
        for src in self._pick_sources(req):
            fn = self._sources.get(src)
            if fn is None:
                continue
            if deadline - time.time() < 3:
                continue
            ss = self._src_state.setdefault(src, {"fails": 0, "cooldown_until": 0.0})
            if ss["cooldown_until"] > time.time():
                continue
            t0 = time.time()
            try:
                hits = fn(req)
                ss["fails"] = 0
            except Exception as e:                            # noqa: BLE001
                hits = []
                ss["fails"] += 1
                if ss["fails"] >= self.SRC_FAIL_LIMIT:
                    ss["cooldown_until"] = time.time() + self.SRC_COOLDOWN_SEC
                errors.append("%s 异常 %s: %s" % (src, type(e).__name__, e))
            self.source_status[src] = {"count": len(hits),
                                       "latency_ms": int((time.time() - t0) * 1000)}
            for h in hits[:per_src]:
                if _passes_domain_filters(h.url, req):
                    out.append(h)
        if not out and errors:
            self.last_error = "; ".join(errors)
            log_warn("[official_site] %s", self.last_error)
        else:
            self.last_error = None
        for i, h in enumerate(out, start=1):
            h.extra.setdefault("provider_rank", i)
            h.rank = i
        return out

    @classmethod
    def _clean_terms(cls, q: str, extra_stop: set[str] | None = None) -> list[str]:
        stop = cls._META_WORDS | (extra_stop or set())
        words = re.findall(r"[A-Za-z0-9\u00c0-\u024f][A-Za-z0-9\u00c0-\u024f.\-]{1,}", q or "")
        kept = [w.strip(".-") for w in words if w.strip(".-").lower() not in stop and len(w.strip(".-")) >= 2]
        return kept or [w.strip(".-") for w in words if len(w.strip(".-")) >= 2]

    # ---- 英国政府 ----
    def _govuk(self, req: SearchRequest) -> list[SearchHit]:
        clean_q = " ".join(self._clean_terms(req.query, {"gov.uk"})) or req.query
        params = {
            "q": clean_q,
            "count": str(min(req.max_results, 20)),
            "fields": "title,link,description,public_timestamp,content_store_document_type",
        }
        if req.date_from or req.date_to:
            params["order"] = "-public_timestamp"
        url = "https://www.gov.uk/api/search.json?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.SOURCE_TIMEOUT["govuk"],
                        headers={"Accept": "application/json"})
        self.last_status = resp.status
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            raise RuntimeError("gov.uk 检索失败：%s" % (resp.error or "JSON 解析失败"))
        hits: list[SearchHit] = []
        for i, x in enumerate((data.get("results") or [])[: req.max_results], start=1):
            link = x.get("link") or ""
            if link.startswith("/"):
                link = "https://www.gov.uk" + link
            if not link.startswith("http"):
                continue
            hits.append(_make_hit(
                title=x.get("title") or "", url=link, snippet=x.get("description") or "",
                provider=self.name, query=req.query, rank=i,
                published_at=x.get("public_timestamp"),
                date_confidence="HIGH" if x.get("public_timestamp") else "UNKNOWN",
                content_type=req.content_type or "official",
                extra={"source": "govuk",
                       "doc_type": x.get("content_store_document_type"),
                       "provider_rank": i}))
        return hits

    # ---- 美国联邦公报 ----
    def _federal_register(self, req: SearchRequest) -> list[SearchHit]:
        clean_q = " ".join(self._clean_terms(req.query, {"rule", "notice"})) or req.query
        base = ("https://www.federalregister.gov/api/v1/documents.json"
                "?conditions[term]=" + urllib.parse.quote(clean_q) +
                "&per_page=" + str(min(req.max_results, 15)) +
                "&fields[]=title&fields[]=html_url&fields[]=publication_date&fields[]=abstract"
                "&fields[]=type")
        if req.date_from:
            base += "&conditions[publication_date][gte]=" + req.date_from
        if req.date_to:
            base += "&conditions[publication_date][lte]=" + req.date_to
        resp = http_get(base, timeout=self.SOURCE_TIMEOUT["federalregister"],
                        headers={"Accept": "application/json"})
        self.last_status = resp.status
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            raise RuntimeError("federalregister 检索失败：%s" % (resp.error or "JSON 解析失败"))
        hits: list[SearchHit] = []
        for i, x in enumerate((data.get("results") or [])[: req.max_results], start=1):
            link = x.get("html_url") or ""
            if not link:
                continue
            hits.append(_make_hit(
                title=x.get("title") or "", url=link, snippet=_strip_tags(x.get("abstract") or ""),
                provider=self.name, query=req.query, rank=i,
                published_at=x.get("publication_date"),
                date_confidence="HIGH" if x.get("publication_date") else "UNKNOWN",
                content_type=req.content_type or "official",
                extra={"source": "federalregister", "doc_type": x.get("type"),
                       "total": data.get("count"), "provider_rank": i}))
        return hits

    # ---- arXiv（布尔分词检索，修复原整句双引号导致 0 命中缺陷）----
    def _arxiv(self, req: SearchRequest) -> list[SearchHit]:
        terms = [t for t in self._clean_terms(req.query, {"the", "and", "for", "with", "of", "in"})
                 if re.fullmatch(r"[A-Za-z0-9.\-]+", t)]
        if not terms:
            return []

        def _query_once(toks: list[str]) -> list[ET.Element]:
            expr = "+AND+".join(f"all:{urllib.parse.quote(t)}" for t in toks[:5])
            url = (
                f"https://export.arxiv.org/api/query?search_query={expr}"
                f"&start=0&max_results={min(req.max_results, 15)}&sortBy=relevance"
            )
            resp = http_get(url, timeout=self.SOURCE_TIMEOUT["arxiv"],
                            headers={"Accept": "application/atom+xml"})
            self.last_status = resp.status
            if not resp.ok:
                raise RuntimeError("arXiv 检索失败：%s" % resp.error)
            root = ET.fromstring(resp.body)
            return root.findall("{http://www.w3.org/2005/Atom}entry")

        entries = _query_once(terms[:5])
        if not entries and len(terms) > 3:
            entries = _query_once(sorted(terms, key=len, reverse=True)[:3])
        ns = {"a": "http://www.w3.org/2005/Atom"}
        hits: list[SearchHit] = []
        for i, e in enumerate(entries[: req.max_results], start=1):
            title = " ".join((e.findtext("a:title", "", ns) or "").split())
            link = (e.findtext("a:id", "", ns) or "").strip()
            if link.startswith("http://arxiv.org/"):
                link = "https://" + link[len("http://"):]
            summary = " ".join((e.findtext("a:summary", "", ns) or "").split())
            published = e.findtext("a:published", "", ns)
            if not link:
                continue
            hits.append(_make_hit(
                title=title, url=link, snippet=summary[:600],
                provider=self.name, query=req.query, rank=i,
                published_at=published,
                date_confidence="HIGH" if published else "UNKNOWN",
                content_type="paper",
                extra={"source": "arxiv", "provider_rank": i}))
        return hits

    # ---- 欧盟（Cellar SPARQL，支持英/德/法语，无关键词时安全返回 []）----
    _STOP = {"the", "and", "for", "with", "official", "about", "from", "that", "this",
             "act", "eu", "update", "report", "statistics", "欧洲", "欧盟"}

    def _europa(self, req: SearchRequest) -> list[SearchHit]:
        tokens = [t for t in re.findall(r"[A-Za-z\u00c0-\u024f][A-Za-z\u00c0-\u024f\-]{3,}", req.query)
                  if t.lower() not in self._STOP]
        tokens = sorted(dict.fromkeys(tokens), key=len, reverse=True)[:2]
        if not tokens:
            return []
        lang_code = {"de": "deu", "fr": "fra"}.get((req.language or "").lower()[:2], "eng")

        def _run_sparql(toks: list[str]) -> list[dict]:
            filters = " ".join(
                'FILTER(CONTAINS(LCASE(STR(?title)), "%s"))' % t.lower().replace('"', "")
                for t in toks
            )
            sparql = (
                "PREFIX cdm: <http://publications.europa.eu/ontology/cdm#>\n"
                "SELECT DISTINCT ?work ?title ?date WHERE {\n"
                "  ?work cdm:work_title ?title .\n"
                "  ?work cdm:work_date_document ?date .\n"
                "  %s\n"
                '  FILTER(LANG(?title) = "%s")\n'
                "} ORDER BY DESC(?date) LIMIT %d\n" % (filters, lang_code, min(req.max_results, 15))
            )
            url = ("https://publications.europa.eu/webapi/rdf/sparql?query="
                   + urllib.parse.quote(sparql) + "&format=application%2Fsparql-results%2Bjson")
            resp = http_get(url, timeout=self.SOURCE_TIMEOUT["europa"],
                            headers={"Accept": "application/sparql-results+json"})
            self.last_status = resp.status
            data = _json_or_none(resp)
            if not resp.ok or data is None:
                raise RuntimeError("europa SPARQL 失败：%s" % (resp.error or "JSON 解析失败"))
            return ((data.get("results") or {}).get("bindings") or [])

        rows = _run_sparql(tokens)
        if not rows and len(tokens) > 1:
            rows = _run_sparql(tokens[:1])
        hits: list[SearchHit] = []
        for i, row in enumerate(rows[: req.max_results], start=1):
            u = (row.get("work") or {}).get("value") or ""
            if not u:
                continue
            hits.append(_make_hit(
                title=(row.get("title") or {}).get("value") or "",
                url=u,
                snippet="欧盟官方出版物（Cellar）:%s" % u,
                provider=self.name, query=req.query, rank=i,
                published_at=(row.get("date") or {}).get("value"),
                date_confidence="HIGH", content_type="official",
                extra={"source": "europa_cellar", "provider_rank": i}))
        return hits

    # ---- GitHub 官方仓库与技术文档入口 ----
    def _github(self, req: SearchRequest) -> list[SearchHit]:
        terms = self._clean_terms(req.query, {"release", "notes", "documentation"})
        q_str = " ".join(terms[:5]) or req.query
        url = "https://api.github.com/search/repositories?" + urllib.parse.urlencode({
            "q": q_str, "sort": "stars", "order": "desc", "per_page": str(min(req.max_results, 6)),
        })
        resp = http_get(url, timeout=self.SOURCE_TIMEOUT["github"],
                        headers={"Accept": "application/vnd.github+json"})
        self.last_status = resp.status
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return []
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("items") or [])[:6], start=1):
            hp = (item.get("homepage") or "").strip()
            html_url = item.get("html_url") or ""
            target = hp if (hp.startswith("https://") and len(hp) > 12) else html_url
            if not target:
                continue
            desc = (item.get("description") or "")
            full_name = item.get("full_name") or ""
            hits.append(_make_hit(
                title=f"{full_name}: {desc[:100]}" if desc else full_name,
                url=target,
                snippet=f"{desc} (GitHub: {html_url})".strip(),
                provider=self.name, query=req.query, rank=i,
                published_at=(item.get("pushed_at") or item.get("updated_at")),
                date_confidence="MEDIUM",
                content_type="tech_doc",
                extra={"source": "github", "repo": html_url, "stars": item.get("stargazers_count"),
                       "provider_rank": i}))
        return hits

    # ---- Python PEPs 官方索引 ----
    def _peps(self, req: SearchRequest) -> list[SearchHit]:
        now = time.time()
        if self._PEP_CACHE["data"] is None or now - self._PEP_CACHE["ts"] > 3600:
            resp = http_get("https://peps.python.org/api/peps.json", timeout=self.SOURCE_TIMEOUT["peps"],
                            headers={"Accept": "application/json"})
            data = _json_or_none(resp)
            if resp.ok and isinstance(data, dict):
                self._PEP_CACHE = {"ts": now, "data": data}
            else:
                return []
        peps: dict = self._PEP_CACHE["data"] or {}
        m_num = re.search(r"\bpep[\s\-]*0*(\d+)\b", req.query, re.I)
        hits: list[SearchHit] = []
        if m_num and m_num.group(1) in peps:
            p = peps[m_num.group(1)]
            hits.append(_make_hit(
                title=f"PEP {p.get('number')}: {p.get('title')}",
                url=p.get("url") or f"https://peps.python.org/pep-{int(m_num.group(1)):04d}/",
                snippet=f"Status: {p.get('status')} | Python-Version: {p.get('python_version')} | Created: {p.get('created')}",
                provider=self.name, query=req.query, rank=1,
                published_at=p.get("created"), date_confidence="HIGH",
                content_type="tech_doc",
                extra={"source": "python_peps", "provider_rank": 1}))
        return hits


# --------------------------------------------------------------------------
# 6b) openalex：全球开放学术与政策报告检索（无需凭据，覆盖多语种论文/报告/DOI）
# --------------------------------------------------------------------------
class OpenAlexProvider(SearchProvider):
    """★ 无需凭据。OpenAlex 开放学术图谱（2.5 亿篇论文、预印本、机构工作论文与多语种文献）。"""

    name = "openalex"
    requires_credentials = False
    min_interval_sec = 0.4
    per_minute_limit = 50
    daily_quota = 5000
    timeout = 10
    call_timeout = 15

    @staticmethod
    def _reconstruct_abstract(inv: dict | None) -> str:
        if not isinstance(inv, dict) or not inv:
            return ""
        words: list[tuple[int, str]] = []
        for token, positions in inv.items():
            if isinstance(positions, list):
                for pos in positions[:120]:
                    if isinstance(pos, int):
                        words.append((pos, str(token)))
        words.sort(key=lambda x: x[0])
        return " ".join(w for _, w in words[:110])

    def search(self, req: SearchRequest) -> list[SearchHit]:
        clean_terms = OfficialSiteProvider._clean_terms(req.query)
        # 保留中文/日文等非拉丁关键词 + 清洗后的拉丁实词
        cjk_terms = re.findall(r"[\u3040-\u30ff\u4e00-\u9fff]{2,}", req.query)
        q_eff = " ".join((clean_terms + cjk_terms)[:8]) or req.query
        params: dict[str, str] = {
            "search": q_eff,
            "per-page": str(min(req.max_results, 12)),
            "mailto": "research@information-workbench.local",
        }
        if req.date_from:
            params["filter"] = f"from_publication_date:{req.date_from}"
        url = "https://api.openalex.org/works?" + urllib.parse.urlencode(params)
        resp = http_get(url, timeout=self.timeout, headers={"Accept": "application/json"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return self._fail("OpenAlex 请求失败：%s" % (resp.error or "JSON 解析失败"), resp.status)
        self.last_error = None
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("results") or [])[: req.max_results], start=1):
            prim_loc = item.get("primary_location") or {}
            oa = item.get("open_access") or {}
            doi = item.get("doi") or ""
            landing = prim_loc.get("landing_page_url") or oa.get("oa_url") or doi
            if not landing or not str(landing).startswith("http"):
                continue
            if not _passes_domain_filters(str(landing), req):
                continue
            title = item.get("display_name") or item.get("title") or ""
            snippet = self._reconstruct_abstract(item.get("abstract_inverted_index"))
            venue = ((prim_loc.get("source") or {}).get("display_name") or "")
            if venue and venue not in snippet:
                snippet = f"[{venue}] {snippet}".strip()
            pub_date = item.get("publication_date")
            hits.append(_make_hit(
                title=title, url=str(landing), snippet=snippet[:600],
                provider=self.name, query=req.query, rank=i,
                published_at=pub_date,
                date_confidence="HIGH" if pub_date else "UNKNOWN",
                content_type="paper",
                extra={"doi": doi, "venue": venue, "cited_by": item.get("cited_by_count"),
                       "provider_rank": i}))
        return hits


# --------------------------------------------------------------------------
# 6c) hn_algolia：技术文档、企业一手博客、安全事件与央行/产业报告外部原始链接检索
# --------------------------------------------------------------------------
class AlgoliaHnProvider(SearchProvider):
    """★ 无需凭据。Algolia HN 公开搜索 API，直接提取外部原始官网 URL（跳过论坛自身讨论页）。"""

    name = "hn_algolia"
    requires_credentials = False
    min_interval_sec = 0.3
    per_minute_limit = 60
    daily_quota = 5000
    timeout = 8
    call_timeout = 12

    _FILLER = {
        "official", "text", "announcement", "press", "release", "blog", "paper",
        "arxiv", "doi", "documentation", "docs", "report", "statistics", "update",
        "followup", "follow-up", "latest", "gov.uk", "review", "modification",
    }

    def _run_query(self, q_str: str, limit: int) -> list[dict]:
        url = "https://hn.algolia.com/api/v1/search?" + urllib.parse.urlencode({
            "query": q_str, "tags": "story", "hitsPerPage": str(min(max(limit * 2, 12), 25)),
        })
        resp = http_get(url, timeout=self.timeout, headers={"Accept": "application/json"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            return []
        return data.get("hits") or []

    def search(self, req: SearchRequest) -> list[SearchHit]:
        latin = re.findall(r"[A-Za-z0-9\u00c0-\u024f][A-Za-z0-9\u00c0-\u024f.\-]{1,}", req.query)
        if not latin:
            self.last_error = None
            return []
        core = [w for w in latin if w.lower() not in self._FILLER]
        q1 = " ".join((core or latin)[:6])
        raw_hits = self._run_query(q1, req.max_results)
        if len(raw_hits) < 3 and len(core) > 3:
            # Algolia 默认全词 AND，长查询适当收敛到前 3 个最具区分度的专名/代号词重试
            q2 = " ".join(core[:3])
            seen_ids = {x.get("objectID") for x in raw_hits}
            for x in self._run_query(q2, req.max_results):
                if x.get("objectID") not in seen_ids:
                    raw_hits.append(x)
        self.last_error = None
        hits: list[SearchHit] = []
        rank = 0
        for item in raw_hits:
            u = (item.get("url") or "").strip()
            if not u or not u.startswith("http") or "news.ycombinator.com" in u:
                continue
            if not _passes_domain_filters(u, req):
                continue
            rank += 1
            if rank > req.max_results:
                break
            created = item.get("created_at") or ""
            pub_date = created[:10] if len(created) >= 10 else None
            hits.append(_make_hit(
                title=item.get("title") or "",
                url=u,
                snippet=(item.get("story_text") or item.get("title") or "")[:400],
                provider=self.name, query=req.query, rank=rank,
                published_at=pub_date,
                date_confidence="MEDIUM" if pub_date else "UNKNOWN",
                content_type=req.content_type,
                extra={"points": item.get("points"), "provider_rank": rank}))
        return hits


# --------------------------------------------------------------------------
# 6d) gdelt：全球 65 语种新闻、政府公报与事件后续追踪（无需凭据）
# --------------------------------------------------------------------------
class GdeltDocProvider(SearchProvider):
    """★ 无需凭据。GDELT 2.0 Doc API，原生支持中/英/德/日/法多语种政策与事件后续检索。"""

    name = "gdelt"
    requires_credentials = False
    min_interval_sec = 1.2
    per_minute_limit = 25
    daily_quota = 2000
    timeout = 9
    call_timeout = 13

    def search(self, req: SearchRequest) -> list[SearchHit]:
        from . import quality as q_mod
        toks = [t for t in q_mod.query_tokens(req.query)
                if t.lower() not in {"official", "text", "paper", "arxiv", "doi", "update", "followup", "follow-up", "原文", "最新", "进展"}]
        q_eff = " ".join(toks[:4]) or req.query
        url = "https://api.gdeltproject.org/api/v2/doc/doc?" + urllib.parse.urlencode({
            "query": q_eff, "mode": "ArtList", "maxrecords": str(min(req.max_results, 12)),
            "format": "json", "sort": "HybridRel",
        })
        resp = http_get(url, timeout=self.timeout, headers={"Accept": "application/json"})
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        data = _json_or_none(resp)
        if not resp.ok or data is None:
            # GDELT 偶发空响应不计为致命故障以免污染全局日志
            self.last_error = None
            return []
        self.last_error = None
        hits: list[SearchHit] = []
        for i, item in enumerate((data.get("articles") or [])[: req.max_results], start=1):
            u = (item.get("url") or "").strip()
            if not u or not u.startswith("http") or not _passes_domain_filters(u, req):
                continue
            sd = str(item.get("seendate") or "")
            pub_date = f"{sd[0:4]}-{sd[4:6]}-{sd[6:8]}" if len(sd) >= 8 and sd[:8].isdigit() else None
            hits.append(_make_hit(
                title=item.get("title") or "",
                url=u,
                snippet=f"[{item.get('domain') or ''}] {item.get('title') or ''}",
                provider=self.name, query=req.query, rank=i,
                published_at=pub_date,
                date_confidence="MEDIUM" if pub_date else "UNKNOWN",
                content_type=req.content_type or "news",
                extra={"language": item.get("language"), "sourcecountry": item.get("sourcecountry"),
                       "provider_rank": i}))
        return hits


# --------------------------------------------------------------------------
# 6e) local_corpus：本系统已验证订阅库检索（零网络开销、100% 真实原始 URL）
# --------------------------------------------------------------------------
class LocalCorpusProvider(SearchProvider):
    """★ 零外网开销。检索本工作台已采集入库的一手权威机构文章，补充真实原始 URL。"""

    name = "local_corpus"
    requires_credentials = False
    min_interval_sec = 0.0
    per_minute_limit = 600
    daily_quota = 50000
    timeout = 3
    call_timeout = 5

    _SYNTHETIC_HOSTS = (".v42test.org", "test041.local", "example.com", "localhost", "127.0.0.1")

    def search(self, req: SearchRequest) -> list[SearchHit]:
        try:
            from ..db import raw_connect
            from . import quality as q_mod
            toks = [t for t in q_mod.query_tokens(req.query)
                    if t.lower() not in {"official", "text", "paper", "arxiv", "doi", "update", "followup", "follow-up", "latest", "原文", "最新", "进展"}]
            if not toks:
                return []
            con = raw_connect()
            try:
                cand_ids: dict[int, int] = {}
                for t in toks[:6]:
                    pat = f"%{t}%"
                    rows = con.execute(
                        "SELECT article_id FROM articles "
                        "WHERE duplicate_of IS NULL AND ("
                        "  original_title LIKE ? OR COALESCE(title_zh,'') LIKE ? "
                        "  OR COALESCE(summary_zh,'') LIKE ? OR original_url LIKE ?"
                        ") LIMIT 40",
                        (pat, pat, pat, pat),
                    ).fetchall()
                    for (aid,) in rows:
                        cand_ids[int(aid)] = cand_ids.get(int(aid), 0) + 1
                if not cand_ids:
                    return []
                top_aids = [aid for aid, _ in sorted(cand_ids.items(), key=lambda kv: -kv[1])[:25]]
                marks = ",".join("?" * len(top_aids))
                art_rows = con.execute(
                    f"SELECT article_id, original_url, COALESCE(original_title, title_zh, ''), "
                    f"COALESCE(summary_zh, substr(clean_content, 1, 360), ''), published_at "
                    f"FROM articles WHERE article_id IN ({marks})",
                    top_aids,
                ).fetchall()
            finally:
                con.close()

            needles = q_mod.query_tokens(req.query)
            scored: list[tuple[float, SearchHit]] = []
            for idx, (aid, u, title, snip, pub_at) in enumerate(art_rows, start=1):
                u_str = str(u or "").strip()
                if not u_str.startswith("http") or any(sh in u_str.lower() for sh in self._SYNTHETIC_HOSTS):
                    continue
                if not _passes_domain_filters(u_str, req):
                    continue
                sc = q_mod.score_result(title=title, url=u_str, snippet=snip, needles=needles)
                if sc["decision"] != "ACCEPT" or sc.get("relevance", 0.0) < 0.30:
                    continue
                pub_s = str(pub_at)[:19] if pub_at else None
                h = _make_hit(
                    title=title, url=u_str, snippet=snip[:450],
                    provider=self.name, query=req.query, rank=idx,
                    published_at=pub_s,
                    date_confidence="HIGH" if pub_s else "UNKNOWN",
                    content_type=req.content_type,
                    extra={"local_article_id": aid, "score": sc["score"], "provider_rank": idx},
                )
                scored.append((sc["score"] + 0.05 * cand_ids.get(int(aid), 0), h))
            scored.sort(key=lambda x: -x[0])
            out = [h for _, h in scored[: min(req.max_results, 5)]]
            for i, h in enumerate(out, start=1):
                h.rank = i
            self.last_error = None
            return out
        except Exception:  # noqa: BLE001
            self.last_error = None
            return []


# --------------------------------------------------------------------------
# 7) jina_reader：正文抓取器（不产出检索结果）
# --------------------------------------------------------------------------
class JinaReaderProvider(SearchProvider):
    """★ 无需凭据的正文抓取器：``https://r.jina.ai/<url>``。

    它不参与检索合并（``search()`` 永远返回 []），只作为 ``fetch_page`` 的
    兜底正文提取通道。可用性用一次真实探针缓存 10 分钟（本机网络下 r.jina.ai
    实测超时，见 evidence），避免每次抓取都白等 20 秒。
    """

    name = "jina_reader"
    requires_credentials = False
    min_interval_sec = 1.0
    per_minute_limit = 20
    daily_quota = 500

    _probe: dict[str, Any] = {"ok": None, "ts": 0.0}
    PROBE_TTL = 600

    def available(self) -> bool:
        if _env("IW_JINA_DISABLED").lower() in ("1", "true", "yes"):
            return False
        return True

    def healthy(self) -> bool:
        """带缓存的可达性探测（避免重复等待超时）。"""
        if not self.available():
            return False
        now = time.time()
        if self._probe["ok"] is not None and now - self._probe["ts"] < self.PROBE_TTL:
            return bool(self._probe["ok"])
        resp = http_get("https://r.jina.ai/https://example.com", timeout=8,
                        ua=DEFAULT_UA, max_bytes=10_000)
        self._probe = {"ok": resp.ok, "ts": now}
        if not resp.ok:
            log_info("[jina_reader] 探测失败（缓存 10 分钟不重试）：%s", resp.error)
        return resp.ok

    def fetch_text(self, url: str, timeout: int = 25) -> dict | None:
        """用 Jina Reader 抓正文，成功返回 {title,text,chars}。"""
        if not self.healthy():
            return None
        target = "https://r.jina.ai/" + url
        resp = http_get(target, timeout=timeout, ua=DEFAULT_UA, max_bytes=3_000_000)
        self.last_status = resp.status
        self.last_latency_ms = resp.elapsed_ms
        if not resp.ok:
            self.last_error = resp.error
            return None
        text = resp.text
        title = ""
        m = re.search(r"^Title:\s*(.+)$", text, re.M)
        if m:
            title = m.group(1).strip()
        body = re.sub(r"^Title:.*?\n(?:URL Source:.*?\n)?\n?", "", text, flags=re.S)
        return {"title": title, "text": body.strip(), "chars": len(body.strip())}

    def search(self, req: SearchRequest) -> list[SearchHit]:
        # 抓取器不产出检索结果，这是设计如此（避免被误当成搜索源计入配额）
        return []


# --------------------------------------------------------------------------
# fetch_page：正文抓取（SSRF 防护 + 大小/超时/重定向限制）
# --------------------------------------------------------------------------
_BLOCKED_HOSTS = {"localhost", "metadata.google.internal", "metadata", "instance-data",
                  "ip6-localhost", "ip6-loopback"}
_BLOCKED_SUFFIX = (".local", ".internal", ".localhost", ".lan", ".home.arpa",
                   ".intranet", ".corp", ".localdomain", ".test", ".invalid")

TEXTUAL_TYPES = ("text/html", "application/xhtml", "text/plain", "application/xml",
                 "text/xml", "application/json")


def _ip_is_blocked(ip_text: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    return bool(addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified)


def check_url_allowed(url: str) -> tuple[bool, str]:
    """SSRF 防护：只允许 http/https，拒绝内网/回环/链路本地/内网域名。

    返回 (是否允许, 原因)。不做任何网络请求之外的副作用。
    """
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError as e:
        return False, "URL 无法解析：%s" % e
    if parts.scheme not in ("http", "https"):
        return False, "只允许 http/https（收到 %r）" % parts.scheme
    host = (parts.hostname or "").strip().lower()
    if not host:
        return False, "缺少主机名"
    if host in _BLOCKED_HOSTS or host.endswith(_BLOCKED_SUFFIX):
        return False, "内网/本地域名被拒绝：%s" % host
    # 字面量 IP 直接判定
    if re.fullmatch(r"[0-9.]+", host) or ":" in host:
        if _ip_is_blocked(host):
            return False, "私有/保留 IP 被拒绝：%s" % host
        return True, "ok"
    if "." not in host:
        # 单标签主机名基本就是内网机器名
        return False, "单标签主机名（视为内网）被拒绝：%s" % host
    # 域名解析后再判定，防止 A 记录指向内网
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as e:
        return False, "DNS 解析失败：%s（%s）" % (host, e)
    for info in infos:
        ip = info[4][0]
        if _ip_is_blocked(ip):
            return False, "域名解析到私有地址：%s -> %s" % (host, ip)
    return True, "ok"


class _RedirectSeen(Exception):
    def __init__(self, code: int, location: str | None):
        super().__init__("redirect")
        self.code = code
        self.location = location


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """禁止 urllib 自动跟随，改由 fetch_page 手动逐跳校验（每跳都做 SSRF 检查）。"""

    def redirect_request(self, req, fp, code, msg, headers, newurl):   # noqa: D401
        raise _RedirectSeen(code, newurl)


def _extract_title(html: str) -> str:
    m = re.search(r"(?is)<title[^>]*>(.*?)</title>", html or "")
    return _strip_tags(m.group(1)) if m else ""


def _extract_with_trafilatura(html: str, url: str) -> tuple[str, str]:
    """优先用 trafilatura 提正文；失败则退化为去标签。返回 (text, title)。"""
    text, title = "", ""
    try:
        import trafilatura  # 项目已安装；延迟导入以免拖慢启动
        try:
            meta = trafilatura.extract_metadata(html)
            if meta is not None:
                title = (getattr(meta, "title", "") or "").strip()
        except Exception:
            title = ""
        text = trafilatura.extract(html, url=url, include_comments=False,
                                   include_tables=True, favor_recall=True,
                                   deduplicate=True) or ""
    except Exception as e:                                    # noqa: BLE001
        log_debug("trafilatura 不可用：%s", e)
    if not (text or "").strip():
        text = _strip_tags(html)
    if not title:
        title = _extract_title(html)
    return " ".join(text.split()), title


def fetch_page(url: str, timeout: int | None = None, max_bytes: int = 5_000_000,
               max_redirects: int = 3, use_jina: bool = True) -> dict:
    """抓取单个网页并提取正文。

    安全约束：仅 http/https、拒绝内网地址（含 DNS 解析结果）、最大 5MB、
    超时 20s（可调）、最多 3 次重定向，每一跳都重新做 SSRF 校验。
    **永不抛异常**，返回结构固定的字典。
    """
    timeout = timeout or 20
    result = {"ok": False, "url": url, "final_url": url, "status": 0, "title": "",
              "text": "", "html": "", "last_modified": None,
              "chars": 0, "content_type": "", "error": None}
    try:
        allowed, why = check_url_allowed(url)
        if not allowed:
            result["error"] = "BLOCKED: " + why
            return result
        opener = urllib.request.build_opener(_NoRedirect())
        current = url
        status = 0
        content_type = ""
        last_modified = None
        body = b""
        deadline = time.time() + timeout * 2      # 含重定向的总预算，防止被拖死
        for hop in range(max_redirects + 1):
            if time.time() > deadline:
                result["error"] = "TIMEOUT: 重定向总耗时超预算"
                return result
            req = urllib.request.Request(current, headers={
                "User-Agent": DEFAULT_UA if not use_jina else BROWSER_UA,
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.5",
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            })
            _note_http(current)
            try:
                with opener.open(req, timeout=timeout) as resp:
                    status = getattr(resp, "status", 200)
                    content_type = (resp.headers.get("content-type") or "").lower()
                    last_modified = resp.headers.get("last-modified") or resp.headers.get("Last-Modified")
                    chunks, total = [], 0
                    while True:
                        chunk = resp.read(65536)
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > max_bytes:
                            result.update(ok=False, status=status, final_url=current,
                                          content_type=content_type,
                                          error="TOO_LARGE: 超过 %d 字节上限" % max_bytes)
                            return result
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    current = resp.geturl() or current
                    break
            except _RedirectSeen as r:
                if not r.location:
                    result.update(status=r.code, error="HTTP %s 重定向但无 Location" % r.code)
                    return result
                nxt = urllib.parse.urljoin(current, r.location)
                allowed, why = check_url_allowed(nxt)      # 每一跳都校验
                if not allowed:
                    result.update(status=r.code, final_url=nxt, error="BLOCKED: 重定向目标被拒绝（%s）" % why)
                    return result
                current = nxt
                continue
            except urllib.error.HTTPError as e:
                result.update(status=e.code or 0, final_url=current,
                              content_type=(e.headers.get("content-type", "") if e.headers else ""),
                              error="HTTP %s %s" % (e.code, e.reason))
                # 403/429 时仍然尝试一次 Jina Reader 兜底
                break
            except (socket.timeout, TimeoutError) as e:
                result.update(final_url=current, error="TIMEOUT: %s" % e)
                break
            except Exception as e:                            # noqa: BLE001
                result.update(final_url=current, error="%s: %s" % (type(e).__name__, e))
                break

        result.update(status=status, final_url=current, content_type=content_type,
                      last_modified=last_modified)
        if not body:
            if use_jina:
                jr = JinaReaderProvider().fetch_text(current, timeout=min(timeout, 25))
                if jr and jr.get("chars", 0) > 0:
                    result.update(ok=True, title=jr.get("title") or "",
                                  text=jr["text"], chars=jr["chars"],
                                  extra_note="正文来自 jina_reader 兜底")
                    result["error"] = None if result["error"] is None else result["error"] + "（已用 jina_reader 兜底）"
                    return result
            return result

        # 解码
        enc = "utf-8"
        m = re.search(r"charset=([\w\-]+)", content_type)
        if m:
            enc = m.group(1)
        try:
            html = body.decode(enc, errors="replace")
        except LookupError:
            html = body.decode("utf-8", errors="replace")

        if content_type and not any(t in content_type for t in TEXTUAL_TYPES):
            result.update(ok=False, chars=0, text="",
                          error="UNSUPPORTED_CONTENT_TYPE: %s" % content_type)
            return result

        text, title = _extract_with_trafilatura(html, current)
        result.update(ok=bool(text), title=title, text=text, html=html[:350000],
                      chars=len(text), error=None)
        if text and len(text) < 200 and use_jina:
            jr = JinaReaderProvider().fetch_text(current, timeout=min(timeout, 25))
            if jr and jr.get("chars", 0) > len(text):
                result.update(title=jr.get("title") or title, text=jr["text"],
                              chars=jr["chars"], extra_note="正文来自 jina_reader 兜底")
        if not text:
            result["error"] = "EMPTY: 未提取到正文"
        return result
    except Exception as e:                                    # noqa: BLE001
        result["error"] = "%s: %s" % (type(e).__name__, e)
        result["ok"] = False
        return result


# --------------------------------------------------------------------------
# fetch_html：**原始 HTML** 抓取（不做正文抽取）
# --------------------------------------------------------------------------
# 用途：信源验证必须看到原始 HTML（<link rel="alternate"> / <a href> 等），
#       fetch_page() 返回的是 trafilatura 抽取后的**正文文本**，标签已被剥离，
#       在上面用正则找 RSS 链接永远找不到（v0.4.1 审计发现的根因）。
FEED_CONTENT_TYPES = ("application/rss+xml", "application/atom+xml",
                      "application/rdf+xml", "application/xml", "text/xml",
                      "application/feed+json", "application/json")
HTML_MAX_BYTES = 2_000_000


def fetch_html(url: str, timeout: int = 20, max_bytes: int = HTML_MAX_BYTES,
               max_redirects: int = 4) -> dict:
    """用 httpx 取**原始 HTML/XML 字节**并解码成文本。

    安全约束与 fetch_page 一致（复用 check_url_allowed，逐跳校验）：
      · 只允许 http/https，拒绝内网/回环/链路本地/内网域名（含 DNS 解析结果）；
      · 超时 20s，大小上限 2MB，最多 4 次重定向；
      · 浏览器 UA（政府站点普遍拒绝非浏览器 UA）；
      · **永不抛异常**，返回结构固定。
    """
    result = {"ok": False, "url": url, "final_url": url, "status": 0,
              "content_type": "", "html": "", "bytes": 0, "encoding": "",
              "redirects": [], "error": None}
    try:
        import httpx
    except Exception as e:                                   # noqa: BLE001
        result["error"] = "httpx 不可用：%s" % e
        return result
    try:
        current = url
        deadline = time.time() + max(timeout, 1) * 3
        headers = {
            "User-Agent": BROWSER_UA,
            "Accept": ("text/html,application/xhtml+xml,application/xml;q=0.9,"
                       "application/rss+xml;q=0.8,*/*;q=0.5"),
            "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
        }
        with httpx.Client(follow_redirects=False, timeout=timeout,
                           headers=headers, trust_env=False) as client:
            for _hop in range(max_redirects + 1):
                if time.time() > deadline:
                    result["error"] = "TIMEOUT: 重定向总耗时超预算"
                    return result
                allowed, why = check_url_allowed(current)      # 每一跳都校验 SSRF
                if not allowed:
                    result.update(final_url=current,
                                  error="BLOCKED: " + why)
                    return result
                _note_http(current)
                try:
                    with client.stream("GET", current) as resp:
                        status = int(resp.status_code)
                        ctype = (resp.headers.get("content-type") or "").lower()
                        if status in (301, 302, 303, 307, 308):
                            loc = resp.headers.get("location")
                            if not loc:
                                result.update(status=status, final_url=current,
                                              error="HTTP %s 重定向但无 Location" % status)
                                return result
                            nxt = urllib.parse.urljoin(current, loc)
                            result["redirects"].append({"from": current, "to": nxt,
                                                        "status": status})
                            current = nxt
                            continue
                        chunks, total = [], 0
                        for chunk in resp.iter_bytes(65536):
                            total += len(chunk)
                            if total > max_bytes:
                                result.update(ok=False, status=status, final_url=current,
                                              content_type=ctype, bytes=total,
                                              error="TOO_LARGE: 超过 %d 字节上限" % max_bytes)
                                return result
                            chunks.append(chunk)
                        body = b"".join(chunks)
                        enc = "utf-8"
                        m = re.search(r"charset=([\w\-]+)", ctype)
                        if m:
                            enc = m.group(1)
                        if not m:
                            m2 = re.search(rb'charset=["\']?([\w\-]+)', body[:2048], re.I)
                            if m2:
                                enc = m2.group(1).decode("ascii", "ignore")
                        try:
                            html = body.decode(enc, errors="replace")
                        except LookupError:
                            enc, html = "utf-8", body.decode("utf-8", errors="replace")
                        result.update(final_url=current, status=status, content_type=ctype,
                                      html=html, bytes=len(body), encoding=enc,
                                      ok=(200 <= status < 400 and bool(html)),
                                      error=None if 200 <= status < 400
                                      else "HTTP %s" % status)
                        return result
                except Exception as e:                          # noqa: BLE001
                    result.update(final_url=current,
                                  error="%s: %s" % (type(e).__name__, str(e)[:200]))
                    return result
        result.update(final_url=current, error="TOO_MANY_REDIRECTS")
        return result
    except Exception as e:                                      # noqa: BLE001
        result["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        return result


# --------------------------------------------------------------------------
# 搜索路由：合并 / 去重 / 限速 / 配额 / 冷却 / 缓存 / 降级
# --------------------------------------------------------------------------
@dataclass
class ProviderState:
    failures: int = 0                 # 连续失败次数
    cooldown_until: float = 0.0
    last_call: float = 0.0
    calls_in_minute: deque = field(default_factory=lambda: deque(maxlen=200))
    daily_calls: int = 0
    daily_key: str = ""
    total_calls: int = 0
    total_errors: int = 0
    total_hits: int = 0
    last_error: str | None = None
    last_latency_ms: int = 0


class SearchRouter:
    """多引擎路由：合并去重 + 限速配额 + 冷却降级 + 结果缓存。

    典型用法::

        router = SearchRouter()
        hits = router.search(SearchRequest(query="EU AI Act", max_results=10))
        page = fetch_page("https://www.gov.uk/")
    """

    def __init__(self, providers: Sequence[SearchProvider] | None = None,
                 cache_ttl: int = 3600, cache_dir: str | Path | None = None,
                 enable_cache: bool = True) -> None:
        self.providers: list[SearchProvider] = list(providers or default_providers())
        self._by_name = {p.name: p for p in self.providers}
        self._states: dict[str, ProviderState] = {p.name: ProviderState() for p in self.providers}
        self.cache_ttl = cache_ttl
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.enable_cache = enable_cache
        self._mem_cache: dict[str, tuple[float, list[dict]]] = {}
        self._lock = threading.RLock()
        self.cache_hits = 0
        self.cache_misses = 0

    # ---- 对外查询 ----
    def provider(self, name: str) -> SearchProvider | None:
        return self._by_name.get(name)

    def available_providers(self) -> list[str]:
        out = []
        for p in self.providers:
            try:
                if p.available():
                    out.append(p.name)
            except Exception:                                  # noqa: BLE001
                continue
        return out

    def status(self) -> list[dict]:
        """各 provider 当前状态（给探测脚本 / 调试接口用）。"""
        rows = []
        now = time.time()
        for p in self.providers:
            st = self._states[p.name]
            try:
                avail = p.available()
            except Exception:                                  # noqa: BLE001
                avail = False
            rows.append({
                "name": p.name,
                "requires_credentials": p.requires_credentials,
                "available": avail,
                "cooling_down": st.cooldown_until > now,
                "cooldown_left_sec": max(0, int(st.cooldown_until - now)) if st.cooldown_until > now else 0,
                "consecutive_failures": st.failures,
                "total_calls": st.total_calls,
                "total_errors": st.total_errors,
                "total_hits": st.total_hits,
                "last_status": p.last_status,
                "last_latency_ms": p.last_latency_ms,
                "last_error": redact(p.last_error) if p.last_error else None,
                "notes": redact(p.notes) if p.notes else "",
            })
        return rows

    # ---- 缓存 ----
    def _cache_path(self, key: str) -> Path:
        # key 里含 "|"、"," 等字符，Windows 文件名不允许，必须再哈希一次
        safe = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return self.cache_dir / (safe + ".json")

    def _cache_get(self, key: str) -> list[dict] | None:
        if not self.enable_cache:
            return None
        now = time.time()
        cached = self._mem_cache.get(key)
        if cached and now - cached[0] < self.cache_ttl:
            self.cache_hits += 1
            return cached[1]
        path = self._cache_path(key)
        try:
            if path.exists() and now - path.stat().st_mtime < self.cache_ttl:
                data = json.loads(path.read_text("utf-8"))
                items = data.get("hits") or []
                self._mem_cache[key] = (path.stat().st_mtime, items)
                self.cache_hits += 1
                return items
        except Exception as e:                                 # noqa: BLE001
            log_debug("读缓存失败 %s: %s", key, e)
        self.cache_misses += 1
        return None

    def _cache_put(self, key: str, hits: list[SearchHit]) -> None:
        if not self.enable_cache:
            return
        items = [h.as_dict() for h in hits]
        self._mem_cache[key] = (time.time(), items)
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._cache_path(key).write_text(
                json.dumps({"cached_at": _now_iso(), "hits": items}, ensure_ascii=False),
                encoding="utf-8")
        except Exception as e:                                 # noqa: BLE001
            log_debug("写缓存失败 %s: %s", key, e)

    # ---- 限速 / 配额 / 冷却 ----
    def _precheck(self, p: SearchProvider) -> str | None:
        """返回 None 表示放行，否则返回拒绝原因。"""
        st = self._states[p.name]
        now = time.time()
        today = datetime.now().strftime("%Y-%m-%d")
        if st.daily_key != today:                 # 跨天重置日配额
            st.daily_key = today
            st.daily_calls = 0
        if st.cooldown_until > now:
            return "冷却中（剩余 %ds，连续失败 %d 次）" % (
                int(st.cooldown_until - now), st.failures)
        if st.daily_calls >= p.daily_quota:
            return "已达每日配额 %d" % p.daily_quota
        while st.calls_in_minute and now - st.calls_in_minute[0] > 60:
            st.calls_in_minute.popleft()
        if len(st.calls_in_minute) >= p.per_minute_limit:
            return "达到每分钟上限 %d" % p.per_minute_limit
        gap = p.min_interval_sec - (now - st.last_call)
        if gap > 0:
            time.sleep(min(gap, 5.0))
        return None

    def _mark_success(self, p: SearchProvider, hits: list[SearchHit]) -> None:
        st = self._states[p.name]
        st.failures = 0
        st.cooldown_until = 0.0
        st.last_call = time.time()
        st.calls_in_minute.append(st.last_call)
        st.daily_calls += 1
        st.total_calls += 1
        st.total_hits += len(hits)
        st.last_latency_ms = p.last_latency_ms
        st.last_error = None

    def _mark_failure(self, p: SearchProvider, reason: str) -> None:
        st = self._states[p.name]
        st.failures += 1
        st.last_call = time.time()
        st.calls_in_minute.append(st.last_call)
        st.daily_calls += 1
        st.total_calls += 1
        st.total_errors += 1
        st.last_latency_ms = p.last_latency_ms
        st.last_error = redact(reason)
        if st.failures >= FAILURE_THRESHOLD:
            st.cooldown_until = time.time() + COOLDOWN_SEC
            log_warn("[%s] 连续失败 %d 次，冷却 %d 秒", p.name, st.failures, COOLDOWN_SEC)

    def _call_with_budget(self, fn: Callable[[], list[SearchHit]], budget: int) -> list[SearchHit]:
        """线程兜底超时：避免某个 provider 卡死拖住整次检索。"""
        box: dict[str, Any] = {}

        def runner() -> None:
            try:
                box["v"] = fn()
            except BaseException as e:                          # noqa: BLE001
                box["e"] = e

        t = threading.Thread(target=runner, name="search-call", daemon=True)
        t.start()
        t.join(budget)
        if t.is_alive():
            raise TimeoutError("单次调用超预算 %ds" % budget)
        if "e" in box:
            raise box["e"]
        return box.get("v") or []

    # ---- 单 provider 受控调用 ----
    def search_provider(self, name: str, req: SearchRequest) -> list[SearchHit]:
        p = self._by_name.get(name)
        if p is None:
            log_warn("未知 provider: %s", name)
            return []
        req = split_site_operators(req)          # site: -> include_domains
        try:
            if not p.available():
                log_debug("[%s] 不可用（未配置），跳过", name)
                return []
        except Exception as e:                                  # noqa: BLE001
            log_warn("[%s] available() 异常：%s", name, e)
            return []
        with self._lock:
            refuse = self._precheck(p)
        if refuse:
            log_info("[%s] 跳过：%s", name, refuse)
            self._states[name].last_error = refuse
            return []
        t0 = time.time()
        try:
            hits = self._call_with_budget(lambda: p.search(req), p.call_timeout)
            p.last_latency_ms = p.last_latency_ms or int((time.time() - t0) * 1000)
            if hits:
                p.last_error = None          # 成功即清掉上一次的陈旧错误
                self._mark_success(p, hits)
            elif p.last_error:
                self._mark_failure(p, p.last_error)
            else:
                # 成功但零结果：算成功（例如官方库确实没有命中）
                self._mark_success(p, [])
                self._states[name].last_error = "请求成功但无结果"
            return hits
        except Exception as e:                                  # noqa: BLE001
            self._mark_failure(p, "%s: %s" % (type(e).__name__, e))
            log_warn("[%s] 检索异常（已捕获）：%s", name, e)
            return []

    # ---- 智能路由选择：按语言与查询意图编排 provider，避免无谓超时与学术库噪声挤占 ----
    def _route_provider_names(self, req: SearchRequest) -> list[str]:
        avail = [p.name for p in self.providers if p.name != "jina_reader"]
        by_set = set(avail)
        ql = req.query.lower()
        lang = (req.language or "").lower()[:2]
        ct = (req.content_type or "").lower()

        # 商用/自建优先打头（无 key 时在 search_provider 内部 0 开销跳过）
        keyed_head = [n for n in ("searxng", "brave", "tavily", "exa", "serper") if n in by_set]

        is_paper = (
            ct in ("paper", "preprint", "dataset")
            or any(w in ql for w in ("arxiv", "doi", "biorxiv", "nature", "paper", "preprint",
                                     "survey", "scaling laws", "alphafold", "论文", "研究", "突破"))
        )
        is_tech = any(w in ql for w in (
            "kubernetes", "postgresql", "rust ", "python", "pep ", "cpython", "github",
            "documentation", "release notes", "cloudflare", "nvidia", "tsmc", "openai",
            "emudhra", "开源", "大模型", "推理", "框架",
        ))

        if lang == "zh" or re.search(r"[\u4e00-\u9fff]{2,}", req.query):
            tail = ["local_corpus", "ddgs", "so360", "openalex", "gdelt", "official_site"]
            if is_paper:
                tail = ["openalex", "local_corpus", "ddgs", "so360", "gdelt", "crossref"]
        elif lang in ("de", "ja", "fr"):
            tail = ["local_corpus", "ddgs", "gdelt", "official_site", "openalex", "hn_algolia"]
        elif is_paper:
            tail = ["official_site", "openalex", "crossref", "local_corpus", "hn_algolia", "ddgs"]
        elif is_tech:
            tail = ["local_corpus", "hn_algolia", "official_site", "ddgs", "gdelt", "openalex"]
        else:
            tail = ["local_corpus", "official_site", "hn_algolia", "ddgs", "gdelt", "openalex"]

        ordered = list(keyed_head)
        for n in tail:
            if n in by_set and n not in ordered:
                ordered.append(n)
        return ordered

    # ---- 多引擎合并 + 相关性与一手权威度重排（RRF + Quality Rerank）----
    def search(self, req: SearchRequest, providers: Sequence[str] | None = None,
               use_cache: bool = True, limit: int | None = None) -> list[SearchHit]:
        """合并检索并按相关性/一手权威度重排。**绝不抛异常**，全失败返回 []。"""
        try:
            req = split_site_operators(req)      # site: -> include_domains
            explicit_providers = providers is not None
            names = list(providers) if explicit_providers else self._route_provider_names(req)
            key = req.cache_key() + "|v05b|" + ",".join(names)
            if use_cache:
                cached = self._cache_get(key)
                if cached is not None:
                    hits = [_hit_from_dict(d) for d in cached]
                    if limit:
                        hits = hits[:limit]
                    return hits

            from . import quality as q_mod
            needles = q_mod.query_tokens(req.query)

            merged: list[SearchHit] = []
            seen: dict[str, SearchHit] = {}
            strong_count = 0
            external_queried = False
            target_limit = int(limit if limit is not None else req.max_results)

            for name in names:
                # 仅在已查询过至少一个外部官方/通用源且获得充足强相关（relevance>=0.45）结果时提前收敛
                if (
                    not explicit_providers
                    and external_queried
                    and strong_count >= max(target_limit, 8)
                    and len(merged) >= target_limit + 6
                ):
                    break
                if name != "local_corpus":
                    external_queried = True
                for h in self.search_provider(name, req):
                    dedup_key = h.canonical_url or (h.domain + "|" + h.title.lower())
                    if not dedup_key:
                        continue
                    if dedup_key in seen:
                        prev = seen[dedup_key]
                        provs = prev.extra.setdefault("also_seen_in", [])
                        if h.provider not in provs:
                            provs.append(h.provider)
                        if not prev.published_at and h.published_at:
                            prev.published_at = h.published_at
                            prev.date_confidence = h.date_confidence
                        continue
                    seen[dedup_key] = h
                    merged.append(h)
                    sc_quick = q_mod.score_result(
                        title=h.title, url=h.url, snippet=h.snippet, needles=needles
                    )
                    if sc_quick["decision"] == "ACCEPT" and float(sc_quick.get("relevance") or 0.0) >= 0.45:
                        strong_count += 1

            # RRF + 权威度与词面相关性重排：彻底杜绝低相关学术/泛化结果霸占前 5
            scored_hits: list[tuple[float, str, SearchHit]] = []
            for h in merged:
                prov_rank = int(h.extra.get("provider_rank") or h.rank or 10)
                h.extra["provider_rank"] = prov_rank
                sc = q_mod.score_result(
                    title=h.title, url=h.url, snippet=h.snippet,
                    needles=needles, published_at=h.published_at,
                )
                also_n = len(h.extra.get("also_seen_in") or [])
                rrf = 1.0 / (12.0 + prov_rank) + 0.04 * also_n
                prim_bonus = 0.16 if sc["is_primary"] else 0.0
                date_bonus = 0.03 if h.published_at else 0.0
                comp = sc["score"] + prim_bonus + rrf + date_bonus
                h.extra["rerank_score"] = round(comp, 4)
                h.extra["quality_decision"] = sc["decision"]
                scored_hits.append((comp, sc["decision"], h))

            accepted_or_skip = [item for item in scored_hits if item[1] != "REJECT"]
            pool = accepted_or_skip if len(accepted_or_skip) >= 3 else scored_hits
            pool.sort(key=lambda item: -item[0])

            final_hits = [h for _, _, h in pool[:target_limit]]
            for i, h in enumerate(final_hits, start=1):
                h.rank = i
            if final_hits:
                self._cache_put(key, final_hits)
            return final_hits
        except Exception as e:                                  # noqa: BLE001
            log_warn("SearchRouter.search 异常（已捕获）：%s: %s", type(e).__name__, e)
            return []


def _hit_from_dict(d: dict) -> SearchHit:
    """把缓存里的 dict 还原成 SearchHit（容忍缺字段）。"""
    base = {"title": "", "url": "", "canonical_url": "", "snippet": "", "provider": "",
            "query": "", "rank": 0, "published_at": None, "date_confidence": "UNKNOWN",
            "domain": "", "fetched_at": "", "content_type": None, "accessible": "UNKNOWN",
            "extra": {}}
    base.update({k: v for k, v in (d or {}).items() if k in base})
    return SearchHit(**base)


# --------------------------------------------------------------------------
# 默认 provider 清单
# --------------------------------------------------------------------------
def default_providers() -> list[SearchProvider]:
    """默认多源互补检索矩阵（自动由 _route_provider_names 按查询意图编排 + RRF 重排）。"""
    return [
        SearxngProvider(),
        BraveProvider(),
        TavilyProvider(),
        ExaProvider(),
        SerperProvider(),
        LocalCorpusProvider(),
        OfficialSiteProvider(),
        OpenAlexProvider(),
        AlgoliaHnProvider(),
        DdgsProvider(),
        GdeltDocProvider(),
        CrossrefProvider(),
        So360Provider(),
        BingHtmlProvider(),
        JinaReaderProvider(),
    ]


_default_router: SearchRouter | None = None
_default_lock = threading.Lock()


def default_router() -> SearchRouter:
    """进程级共享路由（懒加载）。"""
    global _default_router
    with _default_lock:
        if _default_router is None:
            _default_router = SearchRouter()
        return _default_router


__all__ = [
    "SearchRequest", "SearchHit", "SearchProvider", "KeyedProvider",
    "SearxngProvider", "BraveProvider", "TavilyProvider", "ExaProvider", "SerperProvider",
    "LocalCorpusProvider", "OpenAlexProvider", "AlgoliaHnProvider", "GdeltDocProvider",
    "DdgsProvider", "BingHtmlProvider", "So360Provider", "CrossrefProvider",
    "OfficialSiteProvider", "JinaReaderProvider",
    "SearchRouter", "default_providers", "default_router",
    "fetch_page", "check_url_allowed", "normalize_url", "domain_of", "redact",
    "split_site_operators", "http_get", "http_post_json", "http_stats", "reset_http_stats",
]
