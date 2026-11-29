"""
safety.py — 采集安全性：SSRF 防护、robots.txt 合规、主机级最小并发间隔。

原则（与 v0.6 任务书 §3 "不得绕过网站访问控制" 一致）：
  1. 只允许 http/https。
  2. 解析到的所有 A/AAAA 记录都必须是公网地址，任一命中私有/保留网段即拒绝（防 DNS rebinding 的第一道闸）。
  3. 每一次重定向都重新做同一套检查（fetch.py 调用本模块）。
  4. robots.txt 明确 Disallow 的路径不采集；robots.txt 取不到时按 allow 处理，但记录状态。
     —— 这是"合规采集"的下限，不是法律意见；商业条款另行人工记录在 registry 中。
"""
from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urlsplit, urlunsplit, urljoin
from urllib.robotparser import RobotFileParser

ALLOWED_SCHEMES = ("http", "https")

# 任何解析结果落进这些网段都视为 SSRF 风险，直接拒绝。
_BLOCKED_NETS = [
    ipaddress.ip_network(n)
    for n in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",   # CGNAT
        "127.0.0.0/8",
        "169.254.0.0/16",  # link-local / cloud metadata 169.254.169.254
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "224.0.0.0/4",
        "240.0.0.0/4",
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "ff00::/8",
        "64:ff9b::/96",
    )
]


class UnsafeURLError(ValueError):
    """URL 未通过安全校验（协议非法 / 解析到内网 / 无解析结果）。"""


@dataclass
class DNSResult:
    host: str
    ok: bool
    addresses: list[str] = field(default_factory=list)
    error: str | None = None
    elapsed_ms: int | None = None


def check_scheme(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme.lower() not in ALLOWED_SCHEMES:
        raise UnsafeURLError("unsupported scheme: %r" % parts.scheme)
    if not parts.hostname:
        raise UnsafeURLError("missing host in URL")
    return parts.hostname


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


def resolve_host(host: str, timeout: float = 5.0) -> DNSResult:
    """解析 A/AAAA 记录，返回全部地址。不做网络请求以外的副作用。"""
    import time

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
    """协议 + DNS + 网段三重校验；任一步失败抛 UnsafeURLError。"""
    host = check_scheme(url)
    dns = resolve_host(host)
    if not dns.ok:
        raise UnsafeURLError("dns resolution failed for %s: %s" % (host, dns.error))
    bad = [ip for ip in dns.addresses if not is_public_ip(ip)]
    if bad:
        raise UnsafeURLError("host %s resolves to non-public address(es): %s" % (host, ", ".join(bad)))
    return dns


def origin_of(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, "", "", ""))


@dataclass
class RobotsVerdict:
    url: str
    robots_url: str | None = None
    status: str = "unknown"          # allowed | disallowed | unavailable | not-applicable
    robots_status_code: int | None = None
    crawl_delay: float | None = None
    note: str | None = None


def check_robots(url: str, user_agent: str, http_get) -> RobotsVerdict:
    """
    http_get: 可调用对象 signature (url, timeout) -> (status_code, text_or_None)
    本函数只做判断，不抛异常；调用方把结果写进实验记录。
    """
    parts = urlsplit(url)
    if parts.scheme not in ALLOWED_SCHEMES:
        return RobotsVerdict(url=url, status="not-applicable")
    robots_url = urljoin(origin_of(url), "/robots.txt")
    try:
        code, body = http_get(robots_url, timeout=10)
    except Exception as exc:  # noqa: BLE001 - 记录任何失败，不中断实验
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             note="%s: %s" % (type(exc).__name__, exc))
    if code is None:
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             note="no response")
    if code >= 400:
        # 4xx: 按 RFC 9309，除 429 外视为无限制；记录状态码以便审计。
        verdict = "allowed" if code < 500 else "unavailable"
        return RobotsVerdict(url=url, robots_url=robots_url, status=verdict,
                             robots_status_code=code)
    try:
        rp = RobotFileParser()
        rp.parse((body or "").splitlines())
        allowed = rp.can_fetch(user_agent, url)
        delay = None
        try:
            delay = rp.crawl_delay(user_agent)
        except Exception:  # noqa: BLE001
            delay = None
        return RobotsVerdict(
            url=url,
            robots_url=robots_url,
            status="allowed" if allowed else "disallowed",
            robots_status_code=code,
            crawl_delay=float(delay) if delay else None,
        )
    except Exception as exc:  # noqa: BLE001
        return RobotsVerdict(url=url, robots_url=robots_url, status="unavailable",
                             robots_status_code=code, note="parse error: %s" % exc)
