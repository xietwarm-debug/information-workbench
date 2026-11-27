"""
http.py —— 统一 HTTP 客户端（安全边界 + 缓存头 + 限速 + 重试）

安全（任务书 §20）：
- 默认禁止访问私有网段 / 环回 / 链路本地 / 云元数据地址（SSRF 防护），重定向后再次校验；
- 限制响应大小，避免超大响应把内存打爆；
- 只允许 http/https；
- 不发送任何密钥（采集请求与 AI 请求使用不同的客户端）。
"""
from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import urlparse

import httpx

from ..config import settings

PRIVATE_HOSTS = {"localhost", "metadata.google.internal", "metadata", "instance-data"}


class FetchError(Exception):
    def __init__(self, error_type: str, message: str, http_status: int | None = None):
        super().__init__(message)
        self.error_type = error_type          # NETWORK / DNS / TIMEOUT / HTTP / TOO_LARGE / BLOCKED / PARSE
        self.message = message
        self.http_status = http_status


@dataclass
class FetchResult:
    url: str
    final_url: str
    status: int
    headers: Mapping[str, str]
    content: bytes
    from_cache: bool = False          # 304
    elapsed_ms: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def text(self) -> str:
        ct = (self.headers.get("content-type") or "").lower()
        enc = "utf-8"
        for part in ct.split(";"):
            part = part.strip()
            if part.startswith("charset="):
                enc = part.split("=", 1)[1].strip('"\' ')
        try:
            return self.content.decode(enc, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


def _is_blocked_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if not h:
        return True
    if h in PRIVATE_HOSTS:
        return True
    try:
        infos = socket.getaddrinfo(h, None)
    except socket.gaierror:
        raise FetchError("DNS", "域名解析失败: %s" % h)
    for info in infos:
        ip = info[4][0]
        try:
            addr = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if (addr.is_private or addr.is_loopback or addr.is_link_local
                or addr.is_reserved or addr.is_multicast or addr.is_unspecified):
            return True
    return False


def validate_url(url: str) -> str:
    p = urlparse(url)
    if p.scheme not in ("http", "https"):
        raise FetchError("BLOCKED", "只允许 http/https：%s" % url)
    if settings.block_private_networks and _is_blocked_host(p.hostname or ""):
        raise FetchError("BLOCKED", "目标是私有/本地地址，已按安全策略拒绝：%s" % p.hostname)
    return url


class Fetcher:
    """按域名限速的同步客户端（调度器是单机多线程，足够）

    安全要点（与 docs/09 一致）：
    - **手动跟随重定向**，每一跳都做一次 SSRF 校验（而不是让 httpx 自动跟完再检查）
    - **流式读取**，边读边累计大小，超过上限立即中断（而不是读完全量再比长度）
    """

    def __init__(self, timeout: int | None = None):
        self.timeout = timeout or settings.http_timeout
        self._last_hit: dict[str, float] = {}
        self.client = httpx.Client(
            timeout=self.timeout, follow_redirects=False, max_redirects=0,
            headers={"User-Agent": settings.user_agent,
                     "Accept": "application/rss+xml, application/atom+xml, application/xml, "
                               "application/json, text/html;q=0.8, */*;q=0.5",
                     "Accept-Language": "en,zh-CN;q=0.8,*;q=0.5"},
        )

    def close(self) -> None:
        self.client.close()

    def _throttle(self, host: str) -> None:
        gap = settings.per_domain_interval_sec
        last = self._last_hit.get(host, 0.0)
        wait = gap - (time.time() - last)
        if wait > 0:
            time.sleep(wait)
        self._last_hit[host] = time.time()

    def get(self, url: str, etag: str | None = None,
            last_modified: str | None = None) -> FetchResult:
        validate_url(url)
        host = urlparse(url).hostname or ""
        self._throttle(host)
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        t0 = time.time()
        current = url
        for _hop in range(6):                      # 最多 5 次重定向
            try:
                with self.client.stream("GET", current, headers=headers) as r:
                    if r.is_redirect and r.headers.get("location"):
                        nxt = str(httpx.URL(current).join(r.headers["location"]))
                        if settings.block_private_networks:
                            validate_url(nxt)      # 每一跳都校验，防止 302 到内网
                        current = nxt
                        continue
                    # 流式读取，超过上限立即中断
                    chunks, total = [], 0
                    for chunk in r.iter_bytes():
                        total += len(chunk)
                        if total > settings.max_response_bytes:
                            raise FetchError("TOO_LARGE", "响应超过 %d 字节上限"
                                             % settings.max_response_bytes)
                        chunks.append(chunk)
                    body = b"".join(chunks)
                    elapsed = int((time.time() - t0) * 1000)
                    return FetchResult(url=url, final_url=current, status=r.status_code,
                                       headers=dict(r.headers), content=body,
                                       from_cache=(r.status_code == 304), elapsed_ms=elapsed)
            except httpx.TimeoutException as e:
                raise FetchError("TIMEOUT", "请求超时：%s" % e)
            except httpx.HTTPError as e:
                raise FetchError("NETWORK", "网络错误：%s" % e)
        raise FetchError("NETWORK", "重定向次数过多（>5）：%s" % url)


_shared: Fetcher | None = None


def fetcher() -> Fetcher:
    global _shared
    if _shared is None:
        _shared = Fetcher()
    return _shared
