"""
netguard.py —— v0.6.2 取回侧安全基元（**单一实现**，由 `fetch.HttpClient` 复用）

两件事各自只有一份实现，成功 / 错误 / robots 三条读取路径共用同一份代码：

1. **认证头按 origin 绑定**（审计 AUD-SEC-01）
   `scoped_headers()` 以"原始请求 URL 的 origin"为凭据作用域（scheme + host + port 三元组，
   端口取默认端口归一化）。重定向到**另一个 origin** 时——包括 HTTPS→HTTP 降级、
   host 变化、端口变化——一律移除 `Authorization` / `Cookie` / `Proxy-Authorization`
   以及 `extra_headers` 里的凭据类键（名字或值形态判定）；**同源保留**。
   同源判定用三元组而不是字符串前缀，避免 `https://a.example.evil/` 这类"前缀相同"绕过。

2. **有界流式读取**（审计 AUD-SEC-02）
   `read_bounded()`：分块读取 + **硬上限**（原始字节上限 + 解压输出上限）
   + **每次分块之间检查整体 deadline**；gzip/deflate 由本模块用
   `zlib.decompressobj(..., max_length)` 有界解压，不再让 httpx 一次性展开整个压缩体
   （8 MiB 全零 gzip 只有 ~8 KB，解压峰值曾是 `max_bytes` 的 2000 倍）。
   未识别的编码（br / zstd 等）不解压，按不透明字节同样受上限约束，并留痕。

本文件不 import `fetch`（避免循环依赖），也不产生任何第二套 SSRF 规则：
主机地址安全仍然只有 `fetch.assert_safe_url()` 一个入口。
"""
from __future__ import annotations

import re
import time
import zlib
from dataclasses import dataclass
from urllib.parse import urlsplit

# ============================================================ 1. 认证头按 origin 绑定
# 绝对必须移除的三个头（RFC 9110 定义的凭据载体）
CREDENTIAL_HEADERS = frozenset({"authorization", "cookie", "proxy-authorization"})

# 头**名**里出现这些词即视为凭据类（x-api-key / api-key / x-auth-token / x-amz-security-token /
# x-csrf-token / x-session-token / x-signature / authorization …）。跨源一律不带。
_CRED_NAME_RE = re.compile(
    r"(?:^|[-_])(?:authorization|auth|token|apikey|key|secret|session|cookie|credential|"
    r"credentials|signature|sig|bearer|passwd|password)(?:$|[-_])")
# 值形如 `Bearer xxx` / `Basic xxx` 的头同样按凭据处理（自定义头名也拦得住）
_CRED_VALUE_RE = re.compile(r"^\s*(?:bearer|basic|digest|negotiate|token)\s+\S+", re.IGNORECASE)

# 明确的"非凭据"头：即使名字里带 key/auth 字样也不在跨源时删除（判定主干的出口）
SAFE_HEADER_ALLOWLIST = frozenset({
    "accept", "accept-encoding", "accept-language", "content-type", "content-length",
    "host", "user-agent", "if-none-match", "if-modified-since", "cache-control", "pragma",
    "range", "referer", "connection", "te", "upgrade-insecure-requests",
})


def is_credential_header(name: str, value: str = "") -> bool:
    """头是否属于"不得跨源携带的凭据类"（名字规则 + 值形态规则）。"""
    key = (name or "").strip().lower()
    if not key:
        return False
    if key in CREDENTIAL_HEADERS:
        return True
    if key in SAFE_HEADER_ALLOWLIST:
        return False
    if _CRED_NAME_RE.search(key):
        return True
    return bool(_CRED_VALUE_RE.match(str(value or "")))


def origin_of_url(url: str) -> tuple[str, str, int]:
    """origin = (scheme, host, port)；端口缺省按 scheme 归一化（http=80 / https=443）。"""
    parts = urlsplit(str(url or ""))
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower().rstrip(".")
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None:
        port = 443 if scheme == "https" else 80 if scheme == "http" else 0
    return scheme, host, int(port)


def same_origin(a: str, b: str) -> bool:
    return origin_of_url(a) == origin_of_url(b)


def scoped_headers(headers: dict, *, auth_origin: str,
                   request_url: str) -> tuple[dict, list[str]]:
    """
    返回 (本次真实请求应当发送的头, 被移除的凭据类头名)。

    凭据作用域 = `auth_origin`（一次取回的**原始** URL）。`request_url` 是当前这一跳
    （逻辑 URL，不是钉扎后的 IP URL）。两者 origin 不同 → 移除凭据类头；
    scheme 从 https 变成 http 也必然落在"不同 origin"，因此降级同样被覆盖。
    """
    current = dict(headers or {})
    if same_origin(auth_origin, request_url):
        return current, []
    kept: dict = {}
    dropped: list[str] = []
    for name, value in current.items():
        if is_credential_header(name, value):
            dropped.append(str(name))
            continue
        kept[name] = value
    return kept, dropped


# ============================================================ 2. 有界流式读取
DEFAULT_CHUNK_SIZE = 32 * 1024
_ENCODED_WRAPPERS = ("gzip", "x-gzip", "deflate")


@dataclass
class ReadResult:
    """一次响应体读取的事实（成功 / 错误 / robots 三条路径共用同一结构）。"""
    body: bytes = b""
    raw_bytes: int = 0          # 实际从 socket 消费的原始字节（压缩前的字节数）
    bytes_out: int = 0          # 交给调用方的字节数（≤ 上限）
    decoded_total: int = 0      # 解压器实际产出的字节（含因上限被丢弃的尾部）→ 炸弹证据
    truncated: bool = False     # 命中字节上限
    deadline_hit: bool = False  # 命中整体 deadline
    encoding: str = ""
    encoding_unsupported: bool = False
    chunks: int = 0
    decode_error: str | None = None

    def as_dict(self) -> dict:
        return {"raw_bytes": self.raw_bytes, "bytes_out": self.bytes_out,
                "decoded_total": self.decoded_total, "truncated": self.truncated,
                "deadline_hit": self.deadline_hit, "encoding": self.encoding,
                "encoding_unsupported": self.encoding_unsupported, "chunks": self.chunks,
                "decode_error": self.decode_error}


class _BoundedDecoder:
    """按 Content-Encoding 有界解压：每次最多产出调用方给的 room 字节。"""

    def __init__(self, encoding: str) -> None:
        self.encoding = encoding
        self.error: str | None = None
        self.unsupported = False
        self._d = None
        self._raw_fallback_tried = False
        self._prefix = bytearray()          # 仅 deflate 回退需要重放已收压缩字节
        if encoding in ("gzip", "x-gzip"):
            self._d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        elif encoding == "deflate":
            self._d = zlib.decompressobj()   # zlib 包装；失败时回退 raw deflate
        else:
            self.unsupported = True

    def decode(self, chunk: bytes, room: int) -> bytes:
        if self._d is None or room <= 0:
            return b""
        if self.encoding == "deflate" and not self._raw_fallback_tried:
            self._prefix += chunk
        out = bytearray()
        pending = chunk
        for _ in range(64):                  # 防御性上限：单块内最多 64 次喂料
            if not pending or room <= 0:
                break
            try:
                piece = self._d.decompress(pending, room)
            except zlib.error as exc:
                if (self.encoding == "deflate" and not self._raw_fallback_tried
                        and not out):
                    # 服务器发的是 raw deflate（无 zlib 头）：换一个解压器重放
                    self._raw_fallback_tried = True
                    self._d = zlib.decompressobj(-zlib.MAX_WBITS)
                    pending = bytes(self._prefix)
                    self._prefix = bytearray()
                    continue
                self.error = "%s: %s" % (type(exc).__name__, str(exc)[:120])
                return bytes(out)
            out += piece
            room -= len(piece)
            tail = self._d.unconsumed_tail
            if not tail:
                break
            pending = tail
        if self.encoding == "deflate" and not self.error:
            self._prefix = bytearray()       # 解压成功后不再需要重放缓冲
        return bytes(out)

    def flush(self, room: int) -> bytes:
        if self._d is None or room <= 0:
            return b""
        try:
            return self._d.flush(room)
        except Exception:                    # noqa: BLE001 - 收尾失败不影响已读证据
            return b""


def read_bounded(resp, *, max_bytes: int, deadline_at: float | None = None,
                 clock=None, chunk_size: int | None = None,
                 max_raw_bytes: int | None = None) -> ReadResult:
    """
    统一的有界读取器：**任何**状态码、任何编码都走这里。

    约束（不得放宽）：
      * 输出上限 `max_bytes`（硬上限，超出即截断并记 `truncated`）；
      * 原始字节上限 `max_raw_bytes`（默认等于 `max_bytes`）——压缩炸弹不会因为
        "压缩后很小"而绕过，因为解压输出另有上限；
      * 每**分块之间**检查 `deadline_at`（monotonic 绝对时刻），持续慢速吐字节的
        服务器不能把请求拖过整体 deadline；
      * 解压只通过 `zlib.decompressobj(..., max_length)` 有界进行，绝不 `read()` 整块。

    为什么 `chunk_size` 默认是 `None`：httpx 的 `iter_raw(chunk_size=N)` 会先把原始流
    **攒满 N 字节**再交出来。慢速吐字节的服务器（每 0.1s 1 字节）因此永远不会触发分块间
    deadline 检查——实测 1.0s 的 deadline 被拖到 4.0s 才结束。`None` 表示"来多少给多少"，
    这才让"每个分块之间检查 deadline"真正成立。
    """
    clock = clock or time.monotonic
    cap = max(0, int(max_bytes))
    raw_cap = int(max_raw_bytes) if max_raw_bytes else cap
    res = ReadResult()
    encoding = (resp.headers.get("content-encoding") or "").strip().lower()
    res.encoding = encoding
    dec = None
    if encoding and encoding != "identity":
        candidate = _BoundedDecoder(encoding)
        if candidate.unsupported:
            res.encoding_unsupported = True       # 未知编码：不假装解压，按不透明字节受上限
        else:
            dec = candidate
    out = bytearray()
    try:
        for chunk in resp.iter_raw(chunk_size):
            if not chunk:
                continue
            res.chunks += 1
            res.raw_bytes += len(chunk)
            if dec is not None:
                piece = dec.decode(chunk, max(0, cap - len(out)))
                out += piece
                res.decoded_total += len(piece)
                if dec.error:
                    res.decode_error = dec.error
                    break
            else:
                out += chunk[: max(0, cap - len(out))]
            if len(out) >= cap:
                res.truncated = True
                break
            if res.raw_bytes >= raw_cap:
                res.truncated = True
                break
            if deadline_at is not None and clock() > deadline_at:
                res.deadline_hit = True
                break
    except Exception as exc:                     # noqa: BLE001 - 保留已读证据，不吞掉原因
        res.decode_error = res.decode_error or "%s: %s" % (type(exc).__name__, str(exc)[:160])
    if dec is not None and not res.truncated and not res.deadline_hit and not res.decode_error:
        tail = dec.flush(max(0, cap - len(out)))
        out += tail
        res.decoded_total += len(tail)
    res.body = bytes(out[:cap])
    res.bytes_out = len(res.body)
    return res
