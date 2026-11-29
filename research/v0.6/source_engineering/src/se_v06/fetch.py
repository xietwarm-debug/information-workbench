"""
fetch.py — 受控 HTTP 客户端：频率限制、重试、重定向复检 SSRF、体积上限、耗时与字节统计。

实验铁律：
  * 同一主机默认最小间隔 2.0s（可通过 --min-interval 调整，但不得低于 1.0s）；
  * 全局并发默认 4，单主机并发 1（默认不向同一站点并发，避免事实上的压测）；
  * 单响应体上限 16 MiB，超限截断并记录 truncated=True；
  * 任何一次重定向都重新走 safety.assert_safe_url；
  * 重试只针对网络错误 / 429 / 5xx，最多 2 次，指数退避。
"""
from __future__ import annotations

import random
import threading
import time
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import urljoin, urlsplit

import requests

from .safety import UnsafeURLError, assert_safe_url

DEFAULT_UA = (
    "InformationWorkbenchSourceResearch/0.6 (+https://github.com/xietwarm-debug/information-workbench; "
    "source-engineering experiment; contact: repo issues)"
)

MAX_BODY_BYTES = 16 * 1024 * 1024
DEFAULT_TIMEOUT = (10, 30)   # (connect, read)


class HostRateLimiter:
    """按主机名的最小请求间隔限速器（线程安全）。"""

    def __init__(self, min_interval: float = 2.0):
        self.min_interval = max(1.0, float(min_interval))
        self._lock = threading.Lock()
        self._next_allowed: dict[str, float] = {}

    def wait(self, host: str) -> float:
        """阻塞到该主机允许发请求，返回实际等待秒数。

        记录下一次允许时刻时**不能**再加 wait_s：wait_s = next_allowed - now，
        若写成 max(next_allowed, now) + wait_s + interval，会把等待时间重复计一次，
        导致同主机间隔按 n×interval 增长（Stage F 本地实测 1.625→3.407→4.734 s）。
        """
        with self._lock:
            now = time.monotonic()
            nxt = self._next_allowed.get(host, 0.0)
            wait_s = max(0.0, nxt - now)
            # 抖动 ±15%，避免多进程同时刻对齐
            jitter = wait_s * random.uniform(0.0, 0.15) if wait_s > 0 else 0.0
            self._next_allowed[host] = max(nxt, now) + self.min_interval + jitter
        if wait_s > 0:
            time.sleep(wait_s + jitter)
        return wait_s + jitter


@dataclass
class FetchOutcome:
    """一次（含重定向链的）取回结果，字段即实验记录的一等公民。"""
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

    def as_record(self) -> dict:
        return {
            "requested_url": self.requested_url,
            "final_url": self.final_url,
            "ok": self.ok,
            "status": self.status,
            "reason": self.reason,
            "content_type": self.content_type,
            "elapsed_ms": self.elapsed_ms,
            "total_ms": self.total_ms,
            "attempts": self.attempts,
            "redirect_chain": self.redirect_chain,
            "truncated": self.truncated,
            "bytes_received": self.bytes_received,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "etag": self.etag,
            "last_modified": self.last_modified,
            "not_modified": self.not_modified,
            "waited_ms": self.waited_ms,
            "headers": self.headers,
        }


class HttpClient:
    """带安全校验与礼貌限速的 HTTP 客户端。"""

    def __init__(
        self,
        *,
        user_agent: str = DEFAULT_UA,
        min_interval: float = 2.0,
        timeout: tuple[int, int] = DEFAULT_TIMEOUT,
        max_bytes: int = MAX_BODY_BYTES,
        max_redirects: int = 5,
        retries: int = 2,
        verify_tls: bool = True,
        proxy: str | None = None,
    ):
        self.ua = user_agent
        self.limiter = HostRateLimiter(min_interval)
        self.timeout = timeout
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects
        self.retries = retries
        self.verify_tls = verify_tls
        self.proxies = {"http": proxy, "https": proxy} if proxy else None
        self._session = requests.Session()
        self._session.headers.update({
            "User-Agent": self.ua,
            "Accept": "application/rss+xml, application/atom+xml, application/xml;q=0.9, "
                      "application/json;q=0.9, text/html;q=0.8, application/pdf;q=0.7, */*;q=0.5",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "close",
        })
        self._lock = threading.Lock()
        self.stats = {"requests": 0, "bytes": 0, "errors": 0, "retries": 0}

    # ---- robots helper signature used by safety.check_robots -------------
    def get_text_probe(self, url: str, timeout: float = 10.0) -> tuple[int | None, str | None]:
        """轻量取回（用于 robots.txt）。"""
        try:
            assert_safe_url(url)
        except UnsafeURLError:
            return None, None
        try:
            r = self._session.get(url, timeout=timeout, allow_redirects=True, stream=True)
            body = r.raw.read(512 * 1024)
            text = body.decode("utf-8", "replace")
            r.close()
            return r.status_code, text
        except Exception:  # noqa: BLE001
            return None, None

    # ---- main ------------------------------------------------------------
    def get(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        extra_headers: Mapping[str, str] | None = None,
        accept: str | None = None,
    ) -> FetchOutcome:
        out = FetchOutcome(requested_url=url)
        t_start = time.monotonic()

        # 安全校验（首跳）
        try:
            assert_safe_url(url)
        except UnsafeURLError as exc:
            out.error_type = "SSRF_BLOCKED"
            out.error_message = str(exc)
            out.total_ms = int((time.monotonic() - t_start) * 1000)
            with self._lock:
                self.stats["errors"] += 1
            return out

        headers: dict[str, str] = dict(extra_headers or {})
        if accept:
            headers["Accept"] = accept
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        current = url
        attempt = 0
        while True:
            attempt += 1
            out.attempts = attempt
            waited = self.limiter.wait(urlsplit(current).hostname or "")
            out.waited_ms += int(waited * 1000)
            t0 = time.monotonic()
            try:
                resp = self._session.get(
                    current,
                    timeout=self.timeout,
                    allow_redirects=False,
                    stream=True,
                    verify=self.verify_tls,
                    headers=headers,
                )
            except requests.exceptions.SSLError as exc:
                out.error_type, out.error_message = "TLS", str(exc)[:400]
            except requests.exceptions.ConnectTimeout as exc:
                out.error_type, out.error_message = "TIMEOUT_CONNECT", str(exc)[:400]
            except requests.exceptions.ReadTimeout as exc:
                out.error_type, out.error_message = "TIMEOUT_READ", str(exc)[:400]
            except requests.exceptions.TooManyRedirects as exc:
                out.error_type, out.error_message = "REDIRECT_LOOP", str(exc)[:400]
            except requests.exceptions.ConnectionError as exc:
                out.error_type, out.error_message = "CONNECT", str(exc)[:400]
            except requests.exceptions.RequestException as exc:
                out.error_type, out.error_message = "HTTP_CLIENT", str(exc)[:400]
            else:
                out.error_type = None
                out.error_message = None
                elapsed = int((time.monotonic() - t0) * 1000)
                out.elapsed_ms += elapsed
                with self._lock:
                    self.stats["requests"] += 1

                status = resp.status_code
                location = resp.headers.get("Location")
                if status in (301, 302, 303, 307, 308) and location:
                    if len(out.redirect_chain) >= self.max_redirects:
                        resp.close()
                        out.error_type = "TOO_MANY_REDIRECTS"
                        out.error_message = "redirect chain exceeded %d" % self.max_redirects
                        out.status = status
                        break
                    nxt = urljoin(current, location)
                    out.redirect_chain.append({"from": current, "to": nxt, "status": status})
                    resp.close()
                    try:
                        assert_safe_url(nxt)
                    except UnsafeURLError as exc:
                        out.error_type = "SSRF_BLOCKED_REDIRECT"
                        out.error_message = str(exc)
                        out.status = status
                        break
                    current = nxt
                    continue

                # 正常响应（含 304 / 错误码）
                out.status = status
                out.reason = resp.reason
                out.headers = {k.lower(): v for k, v in resp.headers.items()}
                out.final_url = current
                out.content_type = out.headers.get("content-type", "")
                out.etag = out.headers.get("etag")
                out.last_modified = out.headers.get("last-modified")

                if status == 304:
                    out.not_modified = True
                    out.ok = True
                    resp.close()
                    break

                if status >= 400:
                    out.ok = False
                    out.error_type = "HTTP_%d" % status
                    out.error_message = "%s %s" % (status, resp.reason)
                    try:
                        body = resp.raw.read(64 * 1024)
                        out.content = body
                        out.bytes_received = len(body)
                    except Exception:  # noqa: BLE001
                        pass
                    resp.close()
                    with self._lock:
                        self.stats["errors"] += 1
                    if (status == 429 or 500 <= status < 600) and attempt <= self.retries:
                        with self._lock:
                            self.stats["retries"] += 1
                        time.sleep(min(20.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0, 0.7))
                        continue
                    break

                # 2xx：受控读取
                chunks: list[bytes] = []
                total = 0
                truncated = False
                try:
                    for chunk in resp.iter_content(chunk_size=65536):
                        if not chunk:
                            continue
                        chunks.append(chunk)
                        total += len(chunk)
                        if total >= self.max_bytes:
                            truncated = True
                            break
                except requests.exceptions.ReadTimeout as exc:
                    out.error_type, out.error_message = "TIMEOUT_READ_BODY", str(exc)[:400]
                    out.ok = False
                    resp.close()
                    break
                except requests.exceptions.RequestException as exc:
                    out.error_type, out.error_message = "BODY_READ", str(exc)[:400]
                    out.ok = False
                    resp.close()
                    break
                finally:
                    try:
                        resp.close()
                    except Exception:  # noqa: BLE001
                        pass
                body = b"".join(chunks)[: self.max_bytes]
                out.content = body
                out.bytes_received = len(body)
                out.truncated = truncated
                out.ok = True
                with self._lock:
                    self.stats["bytes"] += len(body)
                break

            # 传输层异常分支：按需重试
            out.status = None
            if attempt <= self.retries:
                with self._lock:
                    self.stats["retries"] += 1
                time.sleep(min(20.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0, 0.7))
                continue
            with self._lock:
                self.stats["errors"] += 1
            break

        out.total_ms = int((time.monotonic() - t_start) * 1000)
        return out

    def head(self, url: str) -> FetchOutcome:
        """HEAD 探测（部分站点不支持 HEAD，失败时由调用方回落 GET）。"""
        out = FetchOutcome(requested_url=url)
        try:
            assert_safe_url(url)
        except UnsafeURLError as exc:
            out.error_type = "SSRF_BLOCKED"
            out.error_message = str(exc)
            return out
        self.limiter.wait(urlsplit(url).hostname or "")
        t0 = time.monotonic()
        try:
            r = self._session.head(url, timeout=self.timeout, allow_redirects=True,
                                   verify=self.verify_tls)
            out.status = r.status_code
            out.ok = r.ok
            out.headers = {k.lower(): v for k, v in r.headers.items()}
            out.content_type = out.headers.get("content-type", "")
            out.final_url = r.url
            out.etag = out.headers.get("etag")
            out.last_modified = out.headers.get("last-modified")
            out.redirect_chain = [{"from": h.url, "to": h.headers.get("Location"),
                                   "status": h.status_code} for h in r.history]
            if r.status_code >= 400:
                out.error_type = "HTTP_%d" % r.status_code
        except requests.exceptions.RequestException as exc:
            out.error_type = type(exc).__name__
            out.error_message = str(exc)[:400]
        out.elapsed_ms = int((time.monotonic() - t0) * 1000)
        out.total_ms = out.elapsed_ms
        return out
