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


# A task-local bridge prevents parallel collectors sharing another source's budget.
from contextvars import ContextVar
from contextlib import contextmanager
_request_client = ContextVar("collector_request_client", default=None)

@contextmanager
def request_scope(context):
    client = context.client()
    token = _request_client.set(client)
    try:
        yield client
    finally:
        _request_client.reset(token)

class ControlledFetcher:
    def __init__(self, client): self.client = client
    def get(self, url, etag=None, last_modified=None):
        out = self.client.get(url, etag=etag, last_modified=last_modified)
        if out.status is None or out.error_type in ("CANCELLED", "REQUEST_BUDGET"):
            raise FetchError(out.error_type or "NETWORK", out.error_message or "request refused", out.status)
        return FetchResult(url=url, final_url=out.final_url or url, status=out.status,
                           headers=out.headers, content=out.content,
                           from_cache=out.not_modified, elapsed_ms=out.total_ms)

def fetcher():
    client = _request_client.get()
    if client is None:
        raise FetchError("BLOCKED", "Collection requires an admitted request context")
    return ControlledFetcher(client)
