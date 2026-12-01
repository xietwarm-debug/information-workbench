"""
fetch.py —— 受控 HTTP 客户端（单一安全入口：限速 / 重试 / 逐跳 SSRF / robots / 请求预算 / 格式识别）

为什么单独成文件（architecture_v06 §3.1、§4.3）：
- 仓内原本有两套互不一致的取回实现（`collectors/http.py` 只看 header charset、无锁限速；
  `se_v06/fetch.py` 有 robots 与逐跳校验但用 requests）。v0.6 把**探测/注册中心侧**收敛到本文件
  一套：SSRF 校验只有 `assert_safe_url()` 一个入口，任何 URL（含每一跳重定向）都必须过它。
- 预算三层刹车：每源 `RequestBudget`（默认 3 次）→ 每源的 `HttpClient` 次数统计 →
  `DailyRequestBudget`（全局每日请求预算，跨进程持久化在 `app_settings`）。

安全红线（不得绕过）：
1. 只允许 http/https；
2. DNS 解析出的**每一个**地址都必须是公网地址，任一命中私有/保留网段即拒绝；
3. 每次重定向都重新做 1+2；
4. robots.txt 明确 Disallow 的路径不采集（取不到时按 allow 处理但记录状态）。

v0.6.1 加固（审计 P2-1 / 慢速吐字节 / MIME 混装）：
5. **IP 钉扎**：`pin_url()` 把"校验时解析出的 IP"直接作为连接目标（`https://<ip>/...` +
   `Host` 头 + TLS `sni_hostname`），彻底消除"校验一次、httpx 连接时再解析一次"的
   DNS TOCTOU 窗口；每一跳重定向都重新解析 + 重新钉扎；钉扎后连不上记
   `reason_code=PINNED_CONNECT_FAILED`；
6. **整体 deadline**（默认 30s，`guards.total_deadline_s()`）：在**每个流式分块**之间检查，
   持续慢速吐字节的服务器也不能把请求拖过 deadline，超时记 `reason_code=TIMEOUT_TOTAL`；
7. **MIME 白名单 + magic 交叉校验**：`guards.check_mime()` 只比对"声明 vs 实际"，
   不产生第二套格式结论（格式仍唯一定义在 `sniff_format()`）。

v0.6.2 Phase A 加固（独立审计 AUD-SEC-01/02、AUD-SCH-01 的 fetch 侧）：
8. **认证头按 origin 绑定**：`netguard.scoped_headers()` 以原始 URL 的 origin
   （scheme+host+port）为凭据作用域；跨源（含 HTTPS→HTTP 降级）的每一跳移除
   `Authorization` / `Cookie` / `Proxy-Authorization` 与 `extra_headers` 的凭据类键，
   同源保留。被摘掉的头记在 `FetchOutcome.auth_headers_dropped` 里（可审计）；
9. **统一有界读取器**：成功 / 错误（≥400）/ robots 三条路径共用 `netguard.read_bounded()`
   —— 分块 + 硬上限 + 每次分块之间检查整体 deadline + **有界解压**（压缩炸弹不会因为
   "压缩后很小"而绕过）；格式识别只看前 `MAX_PARSE_BYTES` 并留痕；
10. **按 attempt 计账 + 取消钩子**：每一次**真实请求发出前**原子扣减每源 `RequestBudget`
    与 `DailyRequestBudget`（重定向、重试、robots、详情、分页都算），预算耗尽返回
    `REQUEST_BUDGET` 且不发请求；`cancel_check()` 返回 True 时以 `CANCELLED` 停止
    （钩子只提供机制，暂停策略由调度侧决定）。
"""
from __future__ import annotations

import ipaddress
import json
import random
import re
import socket
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

import httpx

from ..config import settings
from . import guards, netguard

MAX_BODY_BYTES = 16 * 1024 * 1024      # 单响应体上限 16 MiB（超出即截断并记 truncated）
DEFAULT_TIMEOUT = (10.0, 30.0)         # (connect, read) —— 单次读超时，不等于整次取回上限
ALLOWED_SCHEMES = ("http", "https")

# v0.6.2（审计 AUD-SEC-02）：成功 / 错误 / robots 三条读取路径**共用** netguard.read_bounded
BODY_READER = "netguard.read_bounded"
MAX_ERROR_BODY_BYTES = 64 * 1024       # 错误响应体上限：与成功路径同一个读取器，只是上限更小
ROBOTS_MAX_BYTES = 512 * 1024          # robots.txt 上限（沿用 v0.6.1 的 512KB）
MAX_PARSE_BYTES = 4 * 1024 * 1024      # 解析阶段上限：格式/编码识别最多看 4 MiB 前缀

# 任何解析结果落进这些网段都视为 SSRF 风险（逐段移植 se_v06/safety.py:22-44）
_BLOCKED_NETS = [
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8", "10.0.0.0/8", "100.64.0.0/10", "127.0.0.0/8", "169.254.0.0/16",
        "172.16.0.0/12", "192.0.0.0/24", "192.0.2.0/24", "192.168.0.0/16", "198.18.0.0/15",
        "224.0.0.0/4", "240.0.0.0/4", "::/128", "::1/128", "fc00::/7", "fe80::/10",
        "ff00::/8", "64:ff9b::/96",
    )
]

# 单标签主机与内部后缀一律拒绝（补齐 research/providers.py:1816-1869 的规则）
BLOCKED_HOST_SUFFIXES = (".local", ".internal", ".test", ".localhost", ".home.arpa",
                         ".intranet", ".corp", ".lan")
BLOCKED_HOSTS = {"localhost", "metadata", "metadata.google.internal", "instance-data"}

TRANSIENT_STATUS = (408, 425, 429)      # 可重试的状态码（5xx 另行判断）


class UnsafeURLError(ValueError):
    """URL 未通过安全校验（协议非法 / 解析到内网 / 无解析结果）。"""


class BudgetExhausted(RuntimeError):
    """不是采集失败：调用方必须记 job.status=SKIPPED + detail.reason=REQUEST_BUDGET。"""

    def __init__(self, scope: str = "per_source", limit: int = 0):
        super().__init__("%s 请求预算已耗尽（上限 %d）" % (scope, limit))
        self.scope = scope
        self.limit = limit
        self.reason_code = "PROBE_BUDGET_EXCEEDED" if scope == "daily" else "REQUEST_BUDGET"


# ============================================================ 1. SSRF / DNS
@dataclass
class DNSResult:
    host: str
    ok: bool
    addresses: list[str] = field(default_factory=list)
    error: str | None = None
    elapsed_ms: int | None = None


def check_scheme(url: str) -> str:
    """协议与主机名合法性；不合法抛 UnsafeURLError。"""
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError("unsupported scheme: %r" % parts.scheme)
    host = (parts.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise UnsafeURLError("missing host in URL")
    if host in BLOCKED_HOSTS:
        raise UnsafeURLError("blocked host: %s" % host)
    if any(host.endswith(s) for s in BLOCKED_HOST_SUFFIXES):
        raise UnsafeURLError("blocked internal host suffix: %s" % host)
    if "." not in host and ":" not in host:
        raise UnsafeURLError("single-label host rejected: %s" % host)
    return host


def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    if addr.version == 6 and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if not (addr.is_global and not addr.is_multicast):
        return False
    for net in _BLOCKED_NETS:
        if addr.version == net.version and addr in net:
            return False
    return True


def resolve_host(host: str, timeout: float | None = None) -> DNSResult:
    """解析 A/AAAA 记录，返回全部地址（不缓存：DNS 可变是防 rebinding 的前提）。"""
    t0 = time.monotonic()
    try:
        infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        return DNSResult(host=host, ok=False, error="gaierror: %s" % exc,
                         elapsed_ms=int((time.monotonic() - t0) * 1000))
    except (UnicodeError, OSError) as exc:
        return DNSResult(host=host, ok=False, error="%s: %s" % (type(exc).__name__, exc),
                         elapsed_ms=int((time.monotonic() - t0) * 1000))
    addrs: list[str] = []
    for info in infos:
        ip = info[4][0]
        if ip not in addrs:
            addrs.append(ip)
    return DNSResult(host=host, ok=bool(addrs), addresses=addrs,
                     elapsed_ms=int((time.monotonic() - t0) * 1000))


def assert_safe_url(url: str) -> DNSResult:
    """
    协议 + 主机名 + DNS + 网段四重校验；任一步失败抛 UnsafeURLError。

    这是全链路**唯一**的 SSRF 入口：`HttpClient.get/head`、robots 取回、探测、调度器都调用它。
    生产代码不得替换本函数；单元测试若要与本地 http.server 联调，把 `registry.fetch.assert_safe_url`
    替换成"仅放行 loopback、其余仍按原实现拒绝"的桩（与
    `research/.../stage_f/run_local_http_benchmark.py:45-58` 同一做法），而不是放宽本实现。
    """
    host = check_scheme(url)
    dns = resolve_host(host)
    if not dns.ok:
        raise UnsafeURLError("dns resolution failed for %s: %s" % (host, dns.error))
    bad = [ip for ip in dns.addresses if not is_public_ip(ip)]
    if bad:
        raise UnsafeURLError("host %s resolves to non-public address(es): %s"
                             % (host, ", ".join(bad)))
    return dns


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


# ============================================================ 1b. IP 钉扎（消除 DNS TOCTOU）
REASON_PINNED_CONNECT_FAILED = "PINNED_CONNECT_FAILED"
REASON_TIMEOUT_TOTAL = "TIMEOUT_TOTAL"


@dataclass(frozen=True)
class PinnedTarget:
    """
    一次"已校验 → 钉扎"的连接目标（审计 P2-1）。

    字段含义：
      * `url`         逻辑 URL（含域名，用于日志/落库/审计）；
      * `request_url` 实际发出的 URL（主机部分是**已校验的 IP 字面量**），
        因此 httpx 连接时不会、也无法再解析一次域名 —— TOCTOU 窗口被物理消除；
      * `host_header` 仍然发原始域名的 `Host`，虚拟主机/反代行为不变；
      * `sni`         https 时用于 TLS SNI **与证书校验**（证书仍按域名验证）。
    """
    url: str
    scheme: str
    host: str
    ip: str
    port: int
    host_header: str
    request_url: str
    resolved: tuple[str, ...] = ()

    @property
    def sni(self) -> str | None:
        return self.host if self.scheme == "https" else None

    def as_dict(self) -> dict:
        return {"url": self.url, "host": self.host, "ip": self.ip, "port": self.port,
                "host_header": self.host_header, "resolved": list(self.resolved),
                "sni": self.sni}


def _ip_literal(ip: str) -> str:
    return "[%s]" % ip if ":" in ip else ip


def pin_url(url: str, *, prefer_ipv4: bool = True) -> PinnedTarget:
    """
    校验并**钉扎**：返回"必须连哪个 IP"的不可变目标（支持 IPv4 / IPv6）。

    设计约束（不得绕过）：
      * 校验只有一步：`assert_safe_url()`（协议/主机/全部解析地址公网）——本函数不复制
        任何 SSRF 规则，避免出现第二套判断；因此测试里替换 `assert_safe_url` 的桩
        依然对钉扎生效（生产实现一字未改）。
      * 钉扎用的 IP **就是** `assert_safe_url()` 返回的那一份 `DNSResult`，
        绝不再解析第二次 —— 这正是审计 P2-1 的修复点。
      * 同一主机可能同时有 A/AAAA：默认 IPv4 优先（与 httpx/requests 的默认行为一致，
        IPv6-only 站点自然回落到第一条 v6 地址），全部地址都已校验过，选哪个都安全。
    """
    dns = assert_safe_url(url)
    parts = urlsplit(url)
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower().rstrip(".")
    addrs = list(dns.addresses or [])
    if not addrs:
        raise UnsafeURLError("dns returned no address for %s" % host)
    ip = addrs[0]
    if prefer_ipv4:
        ip = next((a for a in addrs if ipaddress.ip_address(a).version == 4), addrs[0])
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as exc:                     # 非法端口（如 :99999）
        raise UnsafeURLError("bad port in url: %s" % exc) from exc
    default_port = (scheme == "https" and port == 443) or (scheme == "http" and port == 80)
    netloc = _ip_literal(ip) if default_port else "%s:%d" % (_ip_literal(ip), port)
    host_header = host if default_port else "%s:%d" % (host, port)
    request_url = urlunsplit((scheme, netloc, parts.path or "/", parts.query, ""))
    return PinnedTarget(url=url, scheme=scheme, host=host, ip=ip, port=port,
                        host_header=host_header, request_url=request_url,
                        resolved=tuple(addrs))


class _PinnedTransport(httpx.BaseTransport):
    """
    把连接固定到已校验 IP 的传输层。

    实现要点：
      * URL 的主机部分已是 IP 字面量 ⇒ httpcore 直接用该 IP 连接，不会再走 getaddrinfo；
      * `Host` 头由调用方显式给出（见 `PinnedTarget.host_header`），虚拟主机不受影响；
      * https 时通过 httpcore 的 `sni_hostname` 扩展注入域名：它同时作为 TLS SNI
        **和** 证书主机名校验依据（`httpcore/_sync/connection.py:107,151`），
        所以"连 IP"不等于"降级证书校验"。
    """

    def __init__(self, *, sni: str | None, verify: bool | dict | str = True):
        self._inner = httpx.HTTPTransport(verify=verify, retries=0, http2=False)
        self._sni = sni

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if self._sni:
            extensions = dict(request.extensions or {})
            extensions["sni_hostname"] = self._sni
            request.extensions = extensions
        return self._inner.handle_request(request)

    def close(self) -> None:              # pragma: no cover - 仅资源释放
        self._inner.close()


# ============================================================ 2. robots.txt
@dataclass
class RobotsVerdict:
    url: str
    robots_url: str | None = None
    status: str = "unknown"          # allowed | disallowed | unavailable | not-applicable
    robots_status_code: int | None = None
    crawl_delay: float | None = None
    note: str | None = None
    sitemaps: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {"url": self.url, "robots_url": self.robots_url, "status": self.status,
                "robots_status_code": self.robots_status_code, "crawl_delay": self.crawl_delay,
                "note": self.note, "sitemaps": self.sitemaps[:10]}


def check_robots(url: str, user_agent: str, http_get) -> RobotsVerdict:
    """
    http_get: 可调用对象 signature (url, timeout) -> (status_code, text_or_None)
    只做判断、不抛异常；调用方把结果写进 probe_runs.robots_status 与 registry_sources.legal。
    """
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES:
        return RobotsVerdict(url=url, status="not-applicable")
    robots_url = urljoin(origin_of(url), "/robots.txt")
    try:
        code, body = http_get(robots_url, timeout=10)
    except Exception as exc:  # noqa: BLE001 - 记录任何失败，不中断探测
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             note="%s: %s" % (type(exc).__name__, exc))
    if code is None:
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             note="no response")
    if code == 429:
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             robots_status_code=code, note="robots rate limited")
    if code >= 400:
        # 4xx：按 RFC 9309 视为无限制；5xx：视为暂时不可用。两种情况都记录状态码以便审计。
        verdict = "allowed" if code < 500 else "unavailable"
        return RobotsVerdict(url=url, robots_url=robots_url, status=verdict,
                             robots_status_code=code)
    try:
        rp = RobotFileParser()
        rp.parse((body or "").splitlines())
        allowed = rp.can_fetch(user_agent, url)
        try:
            delay = rp.crawl_delay(user_agent)
        except Exception:  # noqa: BLE001
            delay = None
        sitemaps = [m.group(1).strip() for m in
                    re.finditer(r"(?im)^\s*sitemap\s*:\s*(\S+)\s*$", body or "")][:10]
        return RobotsVerdict(url=url, robots_url=robots_url,
                             status="allowed" if allowed else "disallowed",
                             robots_status_code=code,
                             crawl_delay=float(delay) if delay else None, sitemaps=sitemaps)
    except Exception as exc:  # noqa: BLE001
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             robots_status_code=code, note="parse error: %s" % exc)


# ============================================================ 3. 格式/编码识别
FEED_CONTENT_TYPES = ("application/rss+xml", "application/atom+xml", "application/rdf+xml",
                      "application/x-rss+xml", "text/xml", "application/xml")
FORMAT_NAMES = ("rss", "atom", "rdf", "xml_other", "json", "html", "pdf", "csv", "text",
                "binary", "empty", "unknown")

_CHARSET_RE = re.compile(r"charset\s*=\s*\"?([\w\-:.]+)\"?", re.I)


@dataclass
class DetectResult:
    fmt: str
    encoding: str = ""
    encoding_source: str = ""
    charset_from_header: str | None = None
    evidence: list[str] = field(default_factory=list)
    mime: str = ""
    text_warning: str | None = None

    def as_dict(self) -> dict:
        return {"format": self.fmt, "mime": self.mime, "encoding": self.encoding,
                "evidence": self.evidence[:8], "warning": self.text_warning}


def charset_from_content_type(content_type: str) -> str | None:
    m = _CHARSET_RE.search(content_type or "")
    return m.group(1).lower() if m else None


def decode_bytes(data: bytes, content_type: str = "") -> DetectResult:
    """按 header → BOM → 正文 meta → charset_normalizer → utf-8(replace) 的顺序解码。"""
    ev: list[str] = []
    header_cs = charset_from_content_type(content_type)
    if header_cs:
        ev.append("charset_from_header=%s" % header_cs)
    for bom, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16-le"),
                      (b"\xfe\xff", "utf-16-be")):
        if data.startswith(bom):
            ev.append("bom=%s" % name)
            header_cs = header_cs or name

    text: str | None = None
    used = ""
    if header_cs:
        try:
            text = data.decode(header_cs, errors="replace")
            used = header_cs
            ev.append("decoded_with_header_charset")
        except (LookupError, UnicodeDecodeError):
            ev.append("header_charset_decode_failed")
    if text is None:
        m = re.search(rb"charset\s*=\s*[\"']?([\w\-:.]+)", data[:4096], re.I)
        if m:
            guess = m.group(1).decode("ascii", "ignore").lower()
            try:
                text = data.decode(guess, errors="replace")
                used = guess
                ev.append("decoded_with_meta_charset=%s" % guess)
            except (LookupError, UnicodeDecodeError):
                ev.append("meta_charset_decode_failed=%s" % guess)
    if text is None:
        try:
            from charset_normalizer import from_bytes
            best = from_bytes(data).best()
            if best is not None:
                text = str(best)
                used = best.encoding or "charset-normalizer"
                ev.append("decoded_with_charset_normalizer")
        except Exception as exc:  # noqa: BLE001
            ev.append("charset_normalizer_error=%s" % type(exc).__name__)
    if text is None:
        text = data.decode("utf-8", errors="replace")
        used = "utf-8-replace"
        ev.append("fallback_utf8_replace")

    det = DetectResult(fmt="unknown", encoding=used, encoding_source=",".join(ev),
                       charset_from_header=header_cs, evidence=ev,
                       mime=(content_type or "").split(";")[0].strip().lower())
    sample = text[:20000]
    if sample:
        cjk = sum(1 for ch in sample if "\u4e00" <= ch <= "\u9fff")
        repl = sample.count("\ufffd")
        if repl > max(20, len(sample) // 200):
            det.text_warning = "high_replacement_char_ratio=%d" % repl
        det.evidence.append("cjk_chars=%d/%d" % (cjk, len(sample)))
    return det


def sniff_format(data: bytes, content_type: str = "") -> DetectResult:
    """
    magic bytes → header mime → 正文特征；返回值直接进 probe_runs.observed_format。

    v0.6.2（AUD-SEC-02 "解析阶段限制资源"）：格式/编码识别只看前 `MAX_PARSE_BYTES`（4 MiB）。
    超限时**不**静默截断：`parse_truncated_bytes` 会写进 evidence，便于审计区分
    "真的只有这么长" 和 "解析器只看了前缀"。
    """
    parse_truncated = 0
    if len(data) > MAX_PARSE_BYTES:
        parse_truncated = len(data) - MAX_PARSE_BYTES
        data = data[:MAX_PARSE_BYTES]
    det = decode_bytes(data, content_type)
    if parse_truncated:
        det.evidence.append("parse_truncated_bytes=%d" % parse_truncated)
    mime = det.mime
    stripped = data
    for bom in (b"\xef\xbb\xbf", b"\xff\xfe", b"\xfe\xff"):
        if stripped.startswith(bom):
            stripped = stripped[len(bom):]
            break
    head = stripped[:2048].lstrip()
    lowered = head.lower()
    if not data:
        det.fmt = "empty"
        return det
    if data.startswith(b"%PDF-") or mime == "application/pdf":
        det.fmt = "pdf"
        det.evidence.append("magic=%PDF-" if data.startswith(b"%PDF-") else "mime=application/pdf")
        return det
    xml_like = (lowered.startswith(b"<?xml") or lowered.startswith(b"<rss")
                or lowered.startswith(b"<feed") or lowered.startswith(b"<rdf:rdf")
                or lowered.startswith(b"<urlset") or lowered.startswith(b"<sitemapindex")
                or mime in FEED_CONTENT_TYPES)
    if xml_like:
        text = _text_of(data, det)
        low = text[:4000].lower()
        if "<rss" in low or "<rdf:rdf" in low:
            det.fmt = "rdf" if "<rdf:rdf" in low else "rss"
            det.evidence.append("xml_root=rss/rdf")
        elif "<feed" in low and ("<entry" in low or "w3.org/2005/atom" in low):
            det.fmt = "atom"
            det.evidence.append("xml_root=atom:feed")
        else:
            det.fmt = "xml_other"
            det.evidence.append("xml_root=other")
        return det
    if mime in ("application/json", "application/ld+json") or head[:1] in (b"{", b"["):
        text = _text_of(data, det).lstrip()
        if text[:1] in ("{", "["):
            try:
                json.loads(text)
                det.fmt = "json"
                det.evidence.append("json_parse_ok")
                return det
            except Exception:  # noqa: BLE001
                det.evidence.append("json_parse_failed")
                if "json" in mime:
                    det.fmt = "json"
                    return det
    if b"<html" in lowered or b"<!doctype html" in lowered or mime in ("text/html",
                                                                      "application/xhtml+xml"):
        det.fmt = "html"
        det.evidence.append("html_marker")
        return det
    if mime in ("text/csv", "application/csv") or (head.count(b",") > 5 and head.count(b"\n") > 2
                                                  and not head.startswith(b"<")):
        det.fmt = "csv"
        det.evidence.append("csv_like")
        return det
    if mime.startswith("text/"):
        det.fmt = "text"
        det.evidence.append("mime=%s" % mime)
        return det
    sample = data[:4096]
    printable = sum(1 for b in sample if 32 <= b <= 126 or b in (9, 10, 13) or b >= 0x80)
    if sample and printable / len(sample) > 0.92:
        det.fmt = "text"
        det.evidence.append("printable_ratio=%.2f" % (printable / len(sample)))
        return det
    det.fmt = "binary"
    det.evidence.append("binary_ratio=%.2f" % (1 - printable / max(1, len(sample))))
    return det


def _text_of(data: bytes, det: DetectResult) -> str:
    try:
        return data.decode(det.encoding or "utf-8", errors="replace")
    except LookupError:
        return data.decode("utf-8", errors="replace")


def detect_api_auth_requirement(status: int | None, headers: dict, body: bytes) -> dict:
    """只看证据判断"该入口是否需要认证"，不猜。"""
    h = {k.lower(): v for k, v in (headers or {}).items()}
    text = body[:4096].decode("utf-8", "replace").lower() if body else ""
    out = {"requires_auth": False, "signals": []}
    if status in (401, 403, 451):
        out["requires_auth"] = True
        out["signals"].append("status=%s" % status)
    if "www-authenticate" in h:
        out["requires_auth"] = True
        out["signals"].append("www-authenticate=%s" % h["www-authenticate"][:120])
    for kw in ("api key", "apikey", "api_key", "access token", "unauthorized", "invalid key",
               "sign in to continue", "登录后", "需要登录", "无权限"):
        if kw in text:
            out["signals"].append("body_kw=%s" % kw)
            if kw in ("api key", "apikey", "api_key", "access token", "unauthorized",
                      "invalid key", "登录后", "需要登录"):
                out["requires_auth"] = True
    if status == 429:
        out["signals"].append("status=429")
        for hk in ("x-ratelimit-limit", "retry-after", "ratelimit-limit"):
            if hk in h:
                out["signals"].append("%s=%s" % (hk, h[hk][:60]))
    return out


# ============================================================ 4. 限速 / 预算
class HostRateLimiter:
    """按主机名的最小请求间隔限速器（线程安全，±15% 抖动避免多进程对齐）。"""

    def __init__(self, min_interval: float | None = None):
        self._default = float(min_interval if min_interval is not None
                              else getattr(settings, "registry_host_min_interval", 2.0))
        self._lock = threading.Lock()
        self._next_allowed: dict[str, float] = {}
        self._override: dict[str, float] = {}

    @property
    def min_interval(self) -> float:
        return self._default

    @min_interval.setter
    def min_interval(self, value: float) -> None:
        """robots.txt 的 crawl-delay 大于默认间隔时覆盖默认值（se_v06/probe.py:201-203）。"""
        self._default = max(0.0, float(value))

    def override_host(self, host: str, interval: float) -> None:
        with self._lock:
            self._override[host] = max(0.0, float(interval))

    def wait(self, host: str, *, min_interval: float | None = None,
             sleep: bool = True) -> float:
        """阻塞到该主机允许发请求，返回实际等待秒数。"""
        interval = float(min_interval) if min_interval is not None else \
            self._override.get(host, self._default)
        with self._lock:
            now = time.monotonic()
            nxt = self._next_allowed.get(host, 0.0)
            wait_s = max(0.0, nxt - now)
            jitter = wait_s * random.uniform(0.0, 0.15) if wait_s > 0 else 0.0
            self._next_allowed[host] = max(nxt, now) + wait_s + interval + jitter
        if wait_s > 0 and sleep:
            time.sleep(wait_s + jitter)
        return wait_s + jitter


@dataclass
class RequestBudget:
    """每源每轮最多 N 次 HTTP 请求（架构 §4.3：probe 默认 3、collect 默认 6、half_open 强制 1）。"""
    max_requests: int = 3
    used: int = 0
    scope: str = "per_source"

    def take(self, n: int = 1) -> None:
        if self.used + n > self.max_requests:
            raise BudgetExhausted(self.scope, self.max_requests)
        self.used += n

    @property
    def remaining(self) -> int:
        return max(0, self.max_requests - self.used)

    def as_dict(self) -> dict:
        return {"max_requests": self.max_requests, "used": self.used,
                "remaining": self.remaining}


_ATTEMPT_LOCK = threading.RLock()
_BUDGET_KEY = "registry_request_budget"


class DailyRequestBudget:
    """
    全局每日请求预算（跨进程持久化在 `app_settings`，DB 不可用时退化为进程内计数）。

    为什么需要它：200 源 × 每源 3 次 × 每轮 N 次 = 很容易一天打出几万请求，
    对"个人研究用途"是不可接受的对外压力。超出后调用方必须记 reason=PROBE_BUDGET_EXCEEDED
    并停下（不是"继续跑只是慢一点"）。
    """

    def __init__(self, limit: int | None = None, *, persist: bool = True,
                 now: datetime | None = None):
        self.limit = int(limit if limit is not None
                         else getattr(settings, "registry_probe_daily_budget", 5000))
        self.persist = bool(persist)
        self._lock = threading.Lock()
        self._date = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
        self._used = self._load()

    # ---- 持久化（失败即降级，绝不因为记账失败阻断采集）
    def _load(self) -> int:
        if not self.persist:
            return 0
        try:
            from ..db import raw_connect
            con = raw_connect()
            try:
                row = con.execute("SELECT value FROM app_settings WHERE key=?", (_BUDGET_KEY,)
                                  ).fetchone()
            finally:
                con.close()
            if not row:
                return 0
            data = json.loads(row[0]) if row[0] else {}
            return int(data.get("used", 0)) if data.get("date") == self._date else 0
        except Exception:  # noqa: BLE001
            return 0

    def _save(self) -> None:
        if not self.persist:
            return
        try:
            from ..db import raw_connect
            con = raw_connect()
            try:
                con.execute(
                    "INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,datetime('now')) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                    "updated_at=excluded.updated_at",
                    (_BUDGET_KEY, json.dumps({"date": self._date, "used": self._used})))
                con.commit()
            finally:
                con.close()
        except Exception:  # noqa: BLE001
            self.persist = False

    # ---- 计数
    @property
    def used(self) -> int:
        return self._used

    @property
    def remaining(self) -> int:
        return max(0, self.limit - self._used)

    def exhausted(self) -> bool:
        return self._used >= self.limit

    def take(self, n: int = 1) -> None:
        with self._lock:
            if not self.persist:
                if self._used + n > self.limit:
                    raise BudgetExhausted("daily", self.limit)
                self._used += n
                return
            from ..db import raw_connect
            con = raw_connect()
            try:
                con.execute("BEGIN IMMEDIATE")
                row = con.execute("SELECT value FROM app_settings WHERE key=?", (_BUDGET_KEY,)).fetchone()
                data = json.loads(row[0]) if row and row[0] else {}
                used = int(data.get("used", 0)) if data.get("date") == self._date else 0
                if used + n > self.limit:
                    raise BudgetExhausted("daily", self.limit)
                con.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,datetime('now')) ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                            (_BUDGET_KEY,json.dumps({"date":self._date,"used":used+n})))
                con.commit()
                self._used = used+n
            except BudgetExhausted:
                con.rollback()
                raise
            except Exception:
                con.rollback()
                raise BudgetExhausted("daily_unavailable", self.limit)
            finally:
                con.close()

    def snapshot(self) -> dict:
        return {"date": self._date, "limit": self.limit, "used": self._used,
                "remaining": self.remaining, "exhausted": self.exhausted()}

    def reset(self) -> None:
        with self._lock:
            self._used = 0
            self._save()


_DAILY_SHARED: dict[str, DailyRequestBudget] = {}
_DAILY_LOCK = threading.Lock()


def daily_budget(limit: int | None = None) -> DailyRequestBudget:
    """进程内共享的每日预算实例（同一天同一个对象，避免多线程各自记账）。"""
    key = "%s|%s" % (datetime.now(timezone.utc).strftime("%Y-%m-%d"), limit)
    with _DAILY_LOCK:
        bg = _DAILY_SHARED.get(key)
        if bg is None:
            bg = DailyRequestBudget(limit)
            _DAILY_SHARED.clear()
            _DAILY_SHARED[key] = bg
        return bg


# ============================================================ 5. HTTP 客户端
@dataclass
class FetchOutcome:
    """一次（含重定向链的）取回结果；字段即 probe_runs / 采集事实的一等公民。"""
    requested_url: str
    final_url: str = ""
    ok: bool = False
    status: int | None = None
    reason: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    content: bytes = b""
    content_type: str = ""
    elapsed_ms: int = 0
    total_ms: int = 0
    attempts: int = 0
    redirect_chain: list[dict] = field(default_factory=list)
    truncated: bool = False
    bytes_received: int = 0
    error_type: str | None = None
    error_message: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False
    waited_ms: int = 0
    reason_code: str | None = None
    # v0.6.1：钉扎证据 + MIME 结论（审计 P2-1 + 响应体/MIME 校验）
    pinned_ip: str | None = None
    resolved_ips: list[str] = field(default_factory=list)
    mime: dict = field(default_factory=dict)
    mime_ok: bool = True
    mime_issue: str | None = None
    # v0.6.2（AUD-SEC-01 / AUD-SEC-02）：跨源跳被摘掉的凭据头 + 有界读取证据
    auth_headers_dropped: list[str] = field(default_factory=list)
    content_encoding: str = ""
    raw_bytes: int = 0
    body_truncated_reason: str | None = None

    def as_record(self) -> dict:
        return {
            "requested_url": self.requested_url, "final_url": self.final_url, "ok": self.ok,
            "status": self.status, "reason": self.reason, "content_type": self.content_type,
            "elapsed_ms": self.elapsed_ms, "total_ms": self.total_ms, "attempts": self.attempts,
            "redirect_chain": self.redirect_chain, "truncated": self.truncated,
            "bytes_received": self.bytes_received, "error_type": self.error_type,
            "error_message": self.error_message, "etag": self.etag,
            "last_modified": self.last_modified, "not_modified": self.not_modified,
            "waited_ms": self.waited_ms, "reason_code": self.reason_code,
            "pinned_ip": self.pinned_ip, "resolved_ips": self.resolved_ips[:8],
            "mime": self.mime, "mime_ok": self.mime_ok, "mime_issue": self.mime_issue,
            "auth_headers_dropped": self.auth_headers_dropped,
            "content_encoding": self.content_encoding, "raw_bytes": self.raw_bytes,
            "body_truncated_reason": self.body_truncated_reason,
        }


@dataclass
class RequestContext:
    source_id: str
    budget: RequestBudget
    daily: object
    admission_fingerprint: str = ""
    task_id: str = ""
    request_type: str = "collect"
    cancel_check: object = None
    deadline_seconds: float = 30.0

    def client(self):
        return HttpClient(budget=self.budget, daily=self.daily,
                          cancel_check=self.cancel_check,
                          total_deadline_s=self.deadline_seconds)


class HttpClient:
    """
    带安全校验与礼貌限速的同步客户端（单机多线程足够）。

    - **手动跟随重定向**，每一跳都 `assert_safe_url`（不让 httpx 自动跟完再检查）；
    - **流式读取**，边读边累计大小，超上限即截断（记 truncated）而不是读完再比；
    - 重试只针对网络错误 / 429 / 5xx，最多 `retries` 次，指数退避；
    - `total_deadline_s` 是整体 wall-clock 上限（se_v06 §4.1 自认的缺口）。
    """

    def __init__(self, *, user_agent: str | None = None, min_interval: float | None = None,
                 timeout: tuple[float, float] = DEFAULT_TIMEOUT,
                 max_bytes: int = MAX_BODY_BYTES, max_redirects: int = 5, retries: int = 2,
                 total_deadline_s: float | None = None, verify_tls: bool = True,
                 daily: DailyRequestBudget | None = None, sleep: bool = True,
                 pin_dns: bool = True, budget: RequestBudget | None = None,
                 cancel_check=None):
        self.ua = user_agent or getattr(settings, "user_agent", "InformationWorkbench/0.6")
        self.limiter = HostRateLimiter(min_interval)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects
        self.retries = retries
        # 整体 deadline：默认取 guards 的 30s（单次 read timeout 不能当整体上限用）。
        self.total_deadline_s = float(guards.total_deadline_s()
                                      if total_deadline_s is None else total_deadline_s)
        self.verify_tls = verify_tls
        self.daily = daily
        self.sleep = sleep
        # IP 钉扎总开关（默认开）。关掉只允许在"本机 pipe/代理"这类无法钉扎的场景，
        # 且必须由调用方显式承担 TOCTOU 风险；生产路径不得关闭。
        self.pin_dns = bool(pin_dns)
        # v0.6.2（AUD-SCH-01）：每源请求预算 + 取消钩子。
        # 预算在**每一次真实请求发出前**原子扣减（1 次尝试 = 1 次计账：重定向、重试、
        # robots、详情、分页全部计入）；`cancel_check()` 返回 True 时以 CANCELLED 停止，
        # 不再发出新请求（调用方可以把它接成"认领后暂停"的检查点，策略由 Phase B 决定）。
        self.budget = budget
        self.cancel_check = cancel_check
        self._lock = threading.Lock()
        self.stats = {"requests": 0, "bytes": 0, "errors": 0, "retries": 0, "blocked": 0,
                      "attempts": 0, "budget_denied": 0}

    # ---- 内部工具
    def _client(self, pin: PinnedTarget | None = None) -> httpx.Client:
        headers = {"User-Agent": self.ua,
                   "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, "
                             "application/json;q=0.9, text/html;q=0.8, application/pdf;q=0.7, "
                             "*/*;q=0.5",
                   "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"}
        if pin is None:
            return httpx.Client(
                timeout=httpx.Timeout(self.timeout[1], connect=self.timeout[0]),
                follow_redirects=False, max_redirects=0, verify=self.verify_tls,
                headers=headers)
        # 钉扎路径：连接目标 = 已校验 IP，Host / SNI 仍是域名（证书仍按域名校验）。
        return httpx.Client(
            transport=_PinnedTransport(sni=pin.sni, verify=self.verify_tls),
            timeout=httpx.Timeout(self.timeout[1], connect=self.timeout[0]),
            follow_redirects=False, max_redirects=0, headers=headers)

    def _pin(self, url: str) -> PinnedTarget | None:
        """按开关钉扎；关闭钉扎时返回 None（调用方退回域名直连）。"""
        return pin_url(url) if self.pin_dns else None

    def _bump(self, key: str, n: int = 1) -> None:
        with self._lock:
            self.stats[key] = self.stats.get(key, 0) + n

    @property
    def budget_ref(self) -> RequestBudget | None:
        """
        每源预算句柄（**与 `self.budget` 是同一个对象**，只读别名）。

        为什么留这个别名：调度侧（Phase B）需要在"同一个对象"上核对
        `stats["attempts"]` 与预算扣减次数，并且要能在认领后把预算调到耗尽；
        别名让调用方从 client 上取句柄，而不必把预算对象另存一份（另存一份必然会漂移）。
        """
        return self.budget

    # ---- 取消 + 预算（v0.6.2：每一次真实请求之前调用，扣账与取消都发生在"发出前"）
    def _check_cancel(self, out: FetchOutcome) -> bool:
        """`cancel_check()` 返回 True → 停止，不发新请求（error_type/reason_code=CANCELLED）。"""
        if self.cancel_check is None:
            return False
        try:
            cancelled = bool(self.cancel_check())
        except Exception as exc:                      # noqa: BLE001
            # 钩子本身出错不能让采集"继续跑"：按未取消处理但留痕，避免静默吞掉检查点。
            self._bump("cancel_check_error")
            out.error_message = "cancel_check() 抛异常：%s: %s" % (type(exc).__name__,
                                                                   str(exc)[:120])
            cancelled = True
        if not cancelled:
            return False
        out.error_type = "CANCELLED"
        out.reason_code = "CANCELLED"
        out.error_message = "取消检查点返回 True：本轮不再发出新请求（已发请求允许读完）"
        return True

    def _charge_attempt(self, out: FetchOutcome, *, url: str) -> bool:
        """
        每次**真实发出**请求之前的原子扣账：每源 `RequestBudget` + 全量 `DailyRequestBudget`。

        为什么必须在循环内、发出前：审计 AUD-SCH-01 的缺陷正是"预算在 `get()` 循环外扣一次"，
        于是一次 `get` 里的 3 次真实请求只扣了 1 次；重试 / 重定向 / robots / 详情 / 分页
        都是真实请求，必须逐次计账。预算耗尽时**不发请求**并返回 REQUEST_BUDGET。
        """
        if self._check_cancel(out):
            return False
        try:
            with _ATTEMPT_LOCK:
                return self._charge_locked(out, url=url)
        except BudgetExhausted as exc:
            self._bump("budget_denied")
            out.error_type = "REQUEST_BUDGET"
            out.reason_code = exc.reason_code
            return False

    def _charge_locked(self, out, *, url):
        try:
            if self.budget is not None and self.budget.remaining < 1:
                raise BudgetExhausted(self.budget.scope, self.budget.max_requests)
            if self.daily is not None:
                self.daily.take(1)
            if self.budget is not None:
                self.budget.take(1)
            return True
        except BudgetExhausted as exc:
            self._bump("budget_denied")
            out.error_type = "REQUEST_BUDGET"
            out.error_message = "%s（未发出的请求：%s）" % (str(exc), url)
            out.reason_code = exc.reason_code
            return False

    def _take_daily(self, out: FetchOutcome) -> bool:
        """
        兼容入口：**只**扣一次每日预算（不含取消检查 / 每源预算），保留给历史调用点。

        新的取回路径必须用 `_charge_attempt()`（含取消检查 + 每源预算 + 每日预算），
        否则会重新落到审计 AUD-SCH-01 的"按 get 扣一次"旧口径。
        """
        if self.daily is None:
            return True
        try:
            self.daily.take(1)
            return True
        except BudgetExhausted as exc:
            self._bump("budget_denied")
            out.error_type = "REQUEST_BUDGET"
            out.error_message = str(exc)
            out.reason_code = exc.reason_code
            return False

    # ---- robots 取回（固定 512KB 上限 + 整体 deadline，与其它路径共用读取器）
    def get_text_probe(self, url: str, timeout: float = 10.0) -> tuple[int | None, str | None]:
        out = self.get(url)
        return out.status, out.content[:ROBOTS_MAX_BYTES].decode("utf-8", "replace") if out.content else None

    # ---- 主入口
    def get(self, url: str, *, etag: str | None = None, last_modified: str | None = None,
            extra_headers: dict | None = None, accept: str | None = None) -> FetchOutcome:
        out = FetchOutcome(requested_url=url)
        t_start = time.monotonic()
        try:
            if self.pin_dns:
                first_pin = self._pin(url)      # 校验 + 钉扎（SSRF 唯一入口，协议/主机/全部地址）
            else:
                # 审计 P1-1：关闭钉扎时**首跳也必须校验**。原实现 `self._pin()` 在
                # pin_dns=False 时直接返回 None，导致首跳完全没有 assert_safe_url——
                # 连 127.0.0.1:1 都会真的发起连接（实测返回 CONNECT 而非 SSRF_BLOCKED）。
                assert_safe_url(url)
                first_pin = None
        except UnsafeURLError as exc:
            out.error_type = "SSRF_BLOCKED"
            out.error_message = str(exc)
            out.reason_code = "BLOCKED"
            out.total_ms = int((time.monotonic() - t_start) * 1000)
            self._bump("blocked")
            return out
        # 预算与取消检查已下沉到循环内（每一次真实请求之前扣账，见 `_charge_attempt`）：
        # 审计 AUD-SCH-01 的"3 次请求只扣 1 次"就是因为这里在循环外扣一次。

        headers: dict[str, str] = dict(extra_headers or {})
        if accept:
            headers["Accept"] = accept
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        # v0.6.2（AUD-SEC-01）：凭据头的作用域**绑定到原始请求 origin**。
        # 每一跳都用 `netguard.scoped_headers()` 重新计算：跨源（scheme/host/port 任一变化，
        # 含 HTTPS→HTTP 降级）移除 Authorization / Cookie / Proxy-Authorization 及
        # extra_headers 里的凭据类键；同源保留。
        auth_origin = url

        current = url
        attempt = 0
        pin = first_pin
        while True:
            attempt += 1
            remaining = self.total_deadline_s - (time.monotonic() - t_start)
            if remaining <= 0:
                out.error_type = "TIMEOUT"
                out.error_message = "整体 wall-clock 超过 %.1fs" % self.total_deadline_s
                out.reason_code = REASON_TIMEOUT_TOTAL
                self._bump("errors")
                break
            host_now = urlsplit(current).hostname or ""
            out.waited_ms += int(self.limiter.wait(host_now, sleep=self.sleep) * 1000)
            remaining = self.total_deadline_s - (time.monotonic() - t_start)
            if remaining <= 0:
                out.error_type = "TIMEOUT"
                out.error_message = "整体 wall-clock 超过 %.1fs（含限速等待）" % self.total_deadline_s
                out.reason_code = REASON_TIMEOUT_TOTAL
                self._bump("errors")
                break
            if attempt > 1:
                # 重试与每一跳重定向都**重新解析 + 重新钉扎**（不允许复用上一次的解析结果）；
                # 未开启钉扎时仍保留逐跳 assert_safe_url，安全标准不因开关而降级。
                try:
                    if self.pin_dns:
                        pin = self._pin(current)
                    else:
                        assert_safe_url(current)
                        pin = None
                except UnsafeURLError as exc:
                    out.error_type = ("SSRF_BLOCKED_REDIRECT" if out.redirect_chain
                                      else "SSRF_BLOCKED")
                    out.error_message = str(exc)
                    out.reason_code = "BLOCKED"
                    out.status = None
                    self._bump("blocked")
                    break
            out.reason_code = None            # 上一轮失败的原因码不得粘到本轮结论上
            if pin is not None:
                out.pinned_ip = pin.ip
                out.resolved_ips = list(pin.resolved)
            # v0.6.2（AUD-SCH-01）：每一次**真实请求发出前**做取消检查 + 原子扣账。
            # 预算耗尽 / 取消 → 不发出请求，直接带着 REQUEST_BUDGET / CANCELLED 结束。
            if not self._charge_attempt(out, url=current):
                break
            target = pin.request_url if pin is not None else current
            send_headers, dropped = netguard.scoped_headers(headers, auth_origin=auth_origin,
                                                           request_url=current)
            if dropped:
                for _name in dropped:
                    if _name not in out.auth_headers_dropped:
                        out.auth_headers_dropped.append(_name)
                if out.redirect_chain:
                    out.redirect_chain[-1].setdefault("auth_headers_dropped", list(dropped))
            if pin is not None:
                send_headers["Host"] = pin.host_header
            # 单次 read timeout 只能是"本次剩余预算"与"配置读超时"的较小者，
            # 否则 30s 的读超时会突破整体 deadline（慢速吐字节场景的核心漏洞）。
            read_timeout = max(1.0, min(float(self.timeout[1]), remaining))
            t0 = time.monotonic()
            out.attempts += 1
            self._bump("attempts")        # 真实发出计数（Phase B 用它比对"请求数 == 扣账数"）
            try:
                with self._client(pin) as c:
                    with c.stream("GET", target, headers=send_headers,
                                  timeout=httpx.Timeout(read_timeout,
                                                        connect=min(float(self.timeout[0]),
                                                                    read_timeout))) as resp:
                        status = resp.status_code
                        out.elapsed_ms += int((time.monotonic() - t0) * 1000)
                        self._bump("requests")
                        location = resp.headers.get("location")
                        if status in (301, 302, 303, 307, 308) and location:
                            if len(out.redirect_chain) >= self.max_redirects:
                                out.error_type = "TOO_MANY_REDIRECTS"
                                out.error_message = "重定向超过 %d 跳" % self.max_redirects
                                out.status = status
                                break
                            nxt = urljoin(current, location)
                            out.redirect_chain.append({"from": current, "to": nxt,
                                                       "status": status})
                            # 注意：这里**不**预先 assert_safe_url，而是交给下一轮循环顶部的
                            # `_pin()` 做"校验 + 钉扎"。否则同一跳会解析两次 DNS，第二次的
                            # 结果才是连接目标 —— 那正是审计 P2-1 要消除的 TOCTOU 形态。
                            # `_pin()` 在发出任何请求之前执行，因此"被拒的重定向不发第二次请求"
                            # 这一既有安全性质不变（错误码仍是 SSRF_BLOCKED_REDIRECT）。
                            current = nxt
                            continue

                        out.status = status
                        out.reason = resp.reason_phrase
                        out.headers = {k.lower(): v for k, v in resp.headers.items()}
                        # final_url 记**逻辑 URL**（含域名），不用钉扎后的 IP URL：
                        # 落库/展示/漂移比较都必须看到真实目标，IP 只出现在 pinned_ip 里。
                        out.final_url = current
                        out.content_type = out.headers.get("content-type", "")
                        out.etag = out.headers.get("etag")
                        out.last_modified = out.headers.get("last-modified")

                        if status == 304:
                            out.not_modified = True
                            out.ok = True
                            break
                        if status >= 400:
                            out.ok = False
                            out.error_type = "HTTP_%d" % status
                            out.error_message = "%d %s" % (status, resp.reason_phrase)
                            # v0.6.2（AUD-SEC-02）：错误路径也走**同一个**有界读取器
                            # （分块 + 硬上限 + 分块间 deadline 检查）。原实现 `resp.read()`
                            # 先无限读完再切 64KB：max_bytes=1024 时仍会消费并保留 32768 字节。
                            err_read = netguard.read_bounded(
                                resp, max_bytes=min(MAX_ERROR_BODY_BYTES, self.max_bytes),
                                deadline_at=t_start + self.total_deadline_s)
                            out.content = err_read.body
                            out.bytes_received = err_read.bytes_out
                            out.raw_bytes = err_read.raw_bytes
                            out.content_encoding = err_read.encoding
                            out.truncated = err_read.truncated or err_read.deadline_hit
                            out.body_truncated_reason = (
                                "deadline" if err_read.deadline_hit else
                                "max_bytes" if err_read.truncated else None)
                            if err_read.deadline_hit:
                                out.reason_code = REASON_TIMEOUT_TOTAL
                                out.error_message += "（错误体读取命中整体 deadline %.1fs）" \
                                                     % self.total_deadline_s
                            self._bump("errors")
                            if (status in TRANSIENT_STATUS or 500 <= status < 600) \
                                    and attempt <= self.retries:
                                self._bump("retries")
                                if self.sleep:
                                    time.sleep(min(20.0, 1.5 * (2 ** (attempt - 1))))
                                continue
                            break

                        # v0.6.2（AUD-SEC-02）：成功路径与错误/robots 共用 `netguard.read_bounded`
                        # —— 分块 + 硬上限 + 每次分块之间检查整体 deadline + 有界解压。
                        body_read = netguard.read_bounded(
                            resp, max_bytes=self.max_bytes,
                            deadline_at=t_start + self.total_deadline_s)
                        body = body_read.body
                        out.content = body
                        out.bytes_received = body_read.bytes_out
                        out.raw_bytes = body_read.raw_bytes
                        out.content_encoding = body_read.encoding
                        out.truncated = body_read.truncated or body_read.deadline_hit
                        out.body_truncated_reason = (
                            "deadline" if body_read.deadline_hit else
                            "max_bytes" if body_read.truncated else None)
                        if body_read.deadline_hit:
                            out.ok = False
                            out.error_type = "TIMEOUT"
                            out.error_message = ("整体 wall-clock 超过 %.1fs：对端持续慢速吐字节，"
                                                 "已中断（已收 %d 字节）"
                                                 % (self.total_deadline_s, len(body)))
                            out.reason_code = REASON_TIMEOUT_TOTAL
                            self._bump("errors")
                            break
                        verdict = guards.check_mime(out.content_type, body=body)
                        out.mime = verdict.as_dict()
                        out.mime_ok = verdict.ok
                        out.mime_issue = verdict.issue
                        if verdict.issue and guards.mime_strict():
                            # 严格模式：MIME 白名单/magic 不匹配 → 不把内容交给解析器
                            out.ok = False
                            out.error_type = "PARSE"
                            out.reason_code = verdict.issue
                            out.error_message = ("Content-Type 与实际内容不一致（%s）：declared=%r "
                                                 "evidence=%s" % (verdict.issue, verdict.declared,
                                                                  ",".join(verdict.evidence[:3])))
                            self._bump("errors")
                            break
                        out.ok = True
                        self._bump("bytes", len(body))
                        break
            except (httpx.ConnectTimeout, httpx.ReadTimeout) as exc:
                is_connect = isinstance(exc, httpx.ConnectTimeout)
                out.error_type = "TIMEOUT_CONNECT" if is_connect else "TIMEOUT_READ"
                out.error_message = str(exc)[:400]
                if is_connect and out.pinned_ip:
                    # 钉扎后的连接失败要说清是"连不上被钉扎的 IP"，而不是笼统的网络错误
                    out.reason_code = REASON_PINNED_CONNECT_FAILED
            except httpx.HTTPError as exc:
                out.error_type = "CONNECT"
                out.error_message = "%s: %s" % (type(exc).__name__, str(exc)[:300])
                if out.pinned_ip:
                    out.reason_code = REASON_PINNED_CONNECT_FAILED
            # 传输层异常分支：按需重试
            out.status = None
            if attempt <= self.retries:
                self._bump("retries")
                if self.sleep:
                    time.sleep(min(20.0, 1.5 * (2 ** (attempt - 1))))
                continue
            self._bump("errors")
            break

        # 错误文本里可能带完整 URL（含查询串）：落库/日志前统一脱敏（审计 P1-5）
        out.error_message = guards.redact(out.error_message)
        out.total_ms = int((time.monotonic() - t_start) * 1000)
        return out

    def head(self, url: str) -> FetchOutcome:
        """HEAD 探测（部分站点不支持 HEAD，失败时由调用方回落 GET；同样走 IP 钉扎）。"""
        out = FetchOutcome(requested_url=url)
        try:
            pin = self._pin(url)
        except UnsafeURLError as exc:
            out.error_type = "SSRF_BLOCKED"
            out.error_message = str(exc)
            return out
        if pin is not None:
            out.pinned_ip = pin.ip
            out.resolved_ips = list(pin.resolved)
        self.limiter.wait(urlsplit(url).hostname or "", sleep=self.sleep)
        if not self._charge_attempt(out, url=url):
            return out
        out.attempts += 1
        t0 = time.monotonic()
        self._bump("attempts")
        try:
            headers = {"Host": pin.host_header} if pin is not None else None
            target = pin.request_url if pin is not None else url
            with self._client(pin) as c:
                r = c.head(target, headers=headers)
            self._bump("requests")
            out.status = r.status_code
            out.ok = r.status_code < 400
            out.headers = {k.lower(): v for k, v in r.headers.items()}
            out.content_type = out.headers.get("content-type", "")
            out.final_url = url
            out.etag = out.headers.get("etag")
            out.last_modified = out.headers.get("last-modified")
            verdict = guards.check_mime(out.content_type)     # HEAD 无 body，只做白名单
            out.mime = verdict.as_dict()
            out.mime_ok = verdict.ok
            out.mime_issue = verdict.issue
            if r.status_code >= 400:
                out.error_type = "HTTP_%d" % r.status_code
        except httpx.HTTPError as exc:
            out.error_type = type(exc).__name__
            out.error_message = str(exc)[:400]
            if out.pinned_ip:
                out.reason_code = REASON_PINNED_CONNECT_FAILED
        out.error_message = guards.redact(out.error_message)   # 审计 P1-5：日志/落库前脱敏
        out.elapsed_ms = int((time.monotonic() - t_start) * 1000)
        out.total_ms = out.elapsed_ms
        return out


def default_client(*, min_interval: float | None = None, daily: DailyRequestBudget | None = None,
                   retries: int = 2, sleep: bool = True,
                   total_deadline_s: float | None = None) -> HttpClient:
    """按配置造一个客户端（探测/采集/调度共用同一套参数来源）。"""
    return HttpClient(min_interval=min_interval, retries=retries, daily=daily, sleep=sleep,
                      total_deadline_s=total_deadline_s,
                      timeout=(float(getattr(settings, "http_timeout", 25)) * 0.4,
                               float(getattr(settings, "http_timeout", 25))),
                      max_bytes=int(getattr(settings, "max_response_bytes", MAX_BODY_BYTES)))
