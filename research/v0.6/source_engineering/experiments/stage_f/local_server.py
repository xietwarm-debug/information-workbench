"""
local_server.py — Stage F 的本地测试服务器（唯一允许承受负载的目标）。

设计约定
--------
1. 只监听 127.0.0.0/8（多主机 = 多 loopback IP，同一端口），绝不对外发起请求。
2. 可以伺服 N 个互不相同的路径：/src/<i>/feed.xml ，i = 0..N-1（N 可到 500+）。
   另加 /robots.txt、/ctl/*（控制面）。
3. 行为"真实"之处：
   - RSS 2.0，条目 GUID 确定性（同一 item 跨轮次稳定，新条目插入头部）；
   - 强 ETag + Last-Modified，支持 If-None-Match / If-Modified-Since -> 304；
   - 可配置固定延迟 + 抖动；
   - 按概率注入 429 / 503（确定性：由 (src, 每次请求序号) 派生）；
   - 按概率注入畸形 XML（截断）；
   - 内容形态漂移（feed -> HTML）、条目塌陷、日期字段消失、正文长度突变；
   - 每次请求写一行 JSONL 日志（供后续断言/审计）。
4. 漂移/故障模式可按 src 在**运行时**用 /ctl/set 切换，用来做"检测延迟"实验。

用法（手工）
------------
    python local_server.py --sources 500 --hosts 4 --latency-ms 20
    python local_server.py --sources 48 --latency-ms 5 --log ../records/drift_server_log.jsonl

编程使用
--------
    from local_server import LocalServerCluster
    srv = LocalServerCluster(sources=500, host_count=8, latency_ms=5)
    srv.start(); urls = srv.feed_urls(500); srv.stop()
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import threading
import time
from dataclasses import dataclass, field
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Iterable
from urllib.parse import parse_qs, urlsplit

# ---------------------------------------------------------------- 常量/默认值
DEFAULT_ITEMS = 40
MODES = (
    "ok",            # 正常 feed
    "shape_html",    # 形态漂移：feed -> HTML 列表页
    "collapse",      # 条目塌陷：40 -> 0
    "nodate",        # 日期字段消失
    "bodyshift",     # 正文长度突变（x4）
    "truncated",     # 畸形 XML（截断）
    "garbage",       # 非 XML 二进制垃圾
    "streak_429",    # 连续 429（count 次后恢复）
    "streak_503",    # 连续 503（count 次后恢复）
    "redirect",      # 302 一跳到同一路径的 ?r=1
)
# 一次性注入（不是形态漂移，是故障），用 count 控制次数
_FAULT_MODES = ("streak_429", "streak_503")


@dataclass
class SourceSpec:
    """一个合成源的可配置参数（默认值由 seed 派生，保证可复现）。"""

    idx: int
    items: int = DEFAULT_ITEMS
    target_bytes: int = 24_000       # 目标响应体大小（用 description 填充逼近）
    refresh_s: float = 1800.0        # 内容版本推进周期（"发布时间间隔"）
    latency_ms: float = 10.0
    jitter_ms: float = 2.0
    p429: float = 0.0
    p503: float = 0.0
    p_malformed: float = 0.0
    mode: str = "ok"
    mode_count: int = 0              # streak/redirect 用；-1 = 永久


class World:
    """所有源共享的可变状态 + 请求日志。线程安全。"""

    def __init__(self, *, sources: int, seed: int = 7, log_path: str | None = None,
                 latency_ms: float = 10.0, jitter_ms: float = 2.0,
                 p429: float = 0.0, p503: float = 0.0, p_malformed: float = 0.0,
                 items: int = DEFAULT_ITEMS, refresh_s: float = 1800.0,
                 target_bytes: int = 24_000):
        self.sources = sources
        self.seed = seed
        self.lock = threading.Lock()
        self.log_path = log_path
        self._log_fh = open(log_path, "a", encoding="utf-8") if log_path else None
        self.req_seq: dict[int, int] = {}
        self.specs: dict[int, SourceSpec] = {}
        rng = random.Random(seed)
        for i in range(sources):
            self.specs[i] = SourceSpec(
                idx=i,
                items=items,
                target_bytes=int(target_bytes * rng.uniform(0.6, 1.6)),
                refresh_s=refresh_s,
                latency_ms=latency_ms + rng.uniform(-0.3, 0.6) * latency_ms,
                jitter_ms=jitter_ms,
                p429=p429, p503=p503, p_malformed=p_malformed,
            )
        self.started = time.time()
        # 统计
        self.counters = {"total": 0, "304": 0, "200": 0, "4xx": 0, "5xx": 0, "other": 0,
                         "bytes": 0, "by_mode": {}}

    # ------------------------------------------------------------- 控制面
    def set_mode(self, idx: int, mode: str, count: int = 0) -> dict:
        if mode not in MODES:
            return {"ok": False, "error": "unknown mode %r" % mode}
        if idx not in self.specs:
            return {"ok": False, "error": "unknown source %d" % idx}
        with self.lock:
            self.specs[idx].mode = mode
            self.specs[idx].mode_count = count if mode in _FAULT_MODES or mode == "redirect" else 0
        return {"ok": True, "src": idx, "mode": mode, "count": count}

    def reset(self) -> dict:
        with self.lock:
            for s in self.specs.values():
                s.mode = "ok"
                s.mode_count = 0
                s.items = self.specs[0].items
            self.counters = {"total": 0, "304": 0, "200": 0, "4xx": 0, "5xx": 0, "other": 0,
                             "bytes": 0, "by_mode": {}}
        return {"ok": True}

    def snapshot(self) -> dict:
        with self.lock:
            modes: dict[str, int] = {}
            for s in self.specs.values():
                modes[s.mode] = modes.get(s.mode, 0) + 1
            return {"sources": self.sources, "seed": self.seed, "uptime_s": round(time.time() - self.started, 3),
                    "counters": dict(self.counters), "modes": modes}

    # ------------------------------------------------------------- 请求日志
    def log(self, rec: dict) -> None:
        with self.lock:
            if self._log_fh is None:
                if not self.log_path:
                    return
                self._log_fh = open(self.log_path, "a", encoding="utf-8")
            self._log_fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            self._log_fh.flush()

    def bump(self, status: int, nbytes: int, mode: str) -> None:
        with self.lock:
            self.counters["total"] += 1
            self.counters["bytes"] += nbytes
            if status == 304:
                self.counters["304"] += 1
            elif status == 200:
                self.counters["200"] += 1
            elif 400 <= status < 500:
                self.counters["4xx"] += 1
            elif 500 <= status < 600:
                self.counters["5xx"] += 1
            else:
                self.counters["other"] += 1
            self.counters["by_mode"][mode] = self.counters["by_mode"].get(mode, 0) + 1

    def next_seq(self, idx: int) -> int:
        with self.lock:
            n = self.req_seq.get(idx, 0) + 1
            self.req_seq[idx] = n
            return n

    def close(self) -> None:
        if self._log_fh is not None:
            self._log_fh.close()
            self._log_fh = None


# ---------------------------------------------------------------- 内容生成
def _pad(s: str, n: int) -> str:
    if n <= len(s):
        return s[:n]
    reps = (n - len(s)) // max(1, len(s)) + 1
    return (s * reps)[:n]


def _item_guid(src: int, n: int) -> str:
    return "urn:se06:src%d:item%d" % (src, n)


def build_feed(spec: SourceSpec, revision: int, *, now: float | None = None) -> tuple[bytes, float]:
    """构造确定性的 RSS 2.0；返回 (body_bytes, last_modified_epoch)。

    条目身份：第 p 条 = 全局序号 g = revision * 1 + i（新条目插到头部，旧的仍在）。
    pubDate 由 refresh_s 反推，保证"发布时间"序列单调、可校验。
    """
    now = now if now is not None else time.time()
    n_items = spec.items if spec.mode != "collapse" else 0
    per_desc = max(120, int(spec.target_bytes / max(1, n_items or 1)))
    if spec.mode == "bodyshift":
        per_desc = per_desc * 4
    stamp = formatdate(now, usegmt=True)
    out: list[str] = []
    out.append('<?xml version="1.0" encoding="UTF-8"?>')
    out.append('<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">')
    out.append("<channel>")
    out.append("<title>StageF Synthetic Source %d</title>" % spec.idx)
    out.append("<link>http://127.0.0.1/src/%d/</link>" % spec.idx)
    out.append("<description>deterministic synthetic feed for scheduler experiments</description>")
    out.append("<language>en</language>")
    out.append("<lastBuildDate>%s</lastBuildDate>" % stamp)
    out.append("<ttl>30</ttl>")
    for i in range(n_items):
        g = revision - i  # 头部是最新
        pub = now - (spec.refresh_s * i)
        out.append("<item>")
        out.append("<title>Item %d of source %d (rev %d)</title>" % (g, spec.idx, revision))
        out.append("<link>http://127.0.0.1/src/%d/article/%d</link>" % (spec.idx, g))
        out.append('<guid isPermaLink="false">%s</guid>' % _item_guid(spec.idx, g))
        if spec.mode != "nodate":
            out.append("<pubDate>%s</pubDate>" % formatdate(pub, usegmt=True))
            out.append("<dc:date>%s</dc:date>" % time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(pub)))
        body = _pad("Body for item %d: deterministic lorem ipsum dolor sit amet, "
                    "consectetur adipiscing elit, sed do eiusmod tempor incididunt ut labore. " % g,
                    per_desc)
        out.append("<description><![CDATA[%s]]></description>" % body)
        out.append("</item>")
    out.append("</channel>")
    out.append("</rss>")
    body = "\n".join(out).encode("utf-8")
    if spec.mode == "truncated":
        body = body[: max(200, int(len(body) * 0.6))]
    if spec.mode == "garbage":
        body = bytes(random.Random(spec.idx * 977 + revision).getrandbits(8) for _ in range(4096))
    return body, now


def build_html(spec: SourceSpec, revision: int, now: float) -> bytes:
    """形态漂移：原本的 feed 变成 HTML 列表页（解析器应报"无条目/非 feed"）。"""
    rows = "\n".join(
        '<li><a href="/src/%d/article/%d">Item %d of source %d</a> <time>%s</time></li>'
        % (spec.idx, revision - i, revision - i, spec.idx,
           time.strftime("%Y-%m-%d", time.gmtime(now - spec.refresh_s * i)))
        for i in range(min(spec.items, 12))
    )
    html = ("<!doctype html><html><head><meta charset='utf-8'>"
            "<title>Source %d — latest</title></head><body>"
            "<h1>Latest items</h1><ul>%s</ul>"
            "<footer>This page replaced the RSS feed after a site redesign.</footer>"
            "</body></html>" % (spec.idx, rows))
    return html.encode("utf-8")


# ---------------------------------------------------------------- HTTP 处理器
_PATH_RE = re.compile(r"^/src/(\d+)/(feed\.xml|feed\.[a-z]+)$")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "StageF-LocalServer/1.0"
    sys_version = ""

    # 注入点（由 make_cluster 赋值）
    world: World = None  # type: ignore[assignment]
    host_key: str = ""

    # -------------------------------------------------------------- 工具
    def log_message(self, fmt: str, *args) -> None:  # 静音 stderr
        return

    def _send(self, status: int, body: bytes, headers: dict[str, str] | None = None) -> int:
        self.send_response(status)
        hdrs = dict(headers or {})
        for k, v in hdrs.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and status not in (204, 304):
            try:
                self.wfile.write(body)
            except Exception:  # noqa: BLE001 - 客户端提前断开不算错误
                pass
        return len(body)

    def _json(self, obj: dict, status: int = 200) -> int:
        return self._send(status, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                          {"Content-Type": "application/json; charset=utf-8"})

    # -------------------------------------------------------------- GET
    def do_GET(self) -> None:  # noqa: N802
        t0 = time.monotonic()
        parts = urlsplit(self.path)
        q = parse_qs(parts.query)

        if parts.path == "/robots.txt":
            body = b"User-agent: *\nAllow: /\n"
            n = self._send(200, body, {"Content-Type": "text/plain; charset=utf-8"})
            self.world.log({"t": time.time(), "kind": "robots", "status": 200, "bytes": n,
                            "host": self.host_key, "path": parts.path,
                            "latency_ms": round((time.monotonic() - t0) * 1000, 3)})
            return

        if parts.path.startswith("/ctl/"):
            self._control(parts.path, q)
            return

        m = _PATH_RE.match(parts.path)
        if not m:
            n = self._send(404, b"not found", {"Content-Type": "text/plain"})
            self.world.log({"t": time.time(), "kind": "404path", "status": 404, "bytes": n,
                            "host": self.host_key, "path": parts.path,
                            "latency_ms": round((time.monotonic() - t0) * 1000, 3)})
            return

        idx = int(m.group(1))
        spec = self.world.specs.get(idx)
        if spec is None:
            n = self._send(404, b"unknown source", {"Content-Type": "text/plain"})
            self.world.log({"t": time.time(), "kind": "404src", "status": 404, "bytes": n,
                            "host": self.host_key, "path": parts.path, "src": idx,
                            "latency_ms": round((time.monotonic() - t0) * 1000, 3)})
            return

        seq = self.world.next_seq(idx)
        # ---- 1) 固定延迟 + 抖动（模拟真实网络/服务端处理）
        lat_s = (spec.latency_ms + random.uniform(0.0, spec.jitter_ms)) / 1000.0
        # 长尾：0.5% 概率追加 200~600ms（真实站点偶发慢请求）
        if random.Random(idx * 31 + seq).random() < 0.005:
            lat_s += random.uniform(0.2, 0.6)
        time.sleep(lat_s)

        # ---- 2) 当前模式（读一次，避免中途变化造成不一致）
        # count 语义 = "还要再返回多少次该故障"；减到 0 的下一次请求回到 ok。
        with self.world.lock:
            mode = spec.mode
            if mode in _FAULT_MODES:
                if spec.mode_count > 0:
                    spec.mode_count -= 1
                else:
                    spec.mode = "ok"
                    mode = "ok"

        inm = self.headers.get("If-None-Match")
        ims = self.headers.get("If-Modified-Since")
        now = time.time()
        revision = int((now - self.world.started) / max(1.0, spec.refresh_s))
        base_headers = {"Cache-Control": "public, max-age=60",
                        "X-StageF-Host": self.host_key, "X-StageF-Mode": mode}

        # ---- 3) 故障注入（确定性：由 (idx, seq) 派生，便于复现）
        # redirect 模式：模拟"永久 302 跳到规范 URL"的站点（真实 bench 里确实存在跳转链）。
        # 带 ?r=1 的请求直接伺服正常内容，因此跳转链长度恒为 1。
        if mode == "redirect" and "r" not in q:
            loc = "%s://%s%s?r=1" % (urlsplit(self.path).scheme or "http", self.headers.get("Host", ""), parts.path)
            n = self._send(302, b"", {"Location": loc, **base_headers})
            self.world.bump(302, n, mode)
            self._logreq(idx, seq, 302, n, mode, base_headers, inm, ims, lat_s, t0)
            return

        frng = random.Random(idx * 100003 + seq * 7 + self.world.seed)
        status = 200
        if mode == "streak_503":
            status = 503
        elif mode == "streak_429":
            status = 429
        elif frng.random() < spec.p503:
            status = 503
        elif frng.random() < spec.p429:
            status = 429

        if 500 <= status < 600:
            body = b"<html><body><h1>503 Service Unavailable</h1></body></html>"
            hdr = {"Content-Type": "text/html; charset=utf-8", "Retry-After": "2", **base_headers}
            n = self._send(status, body, hdr)
            self.world.bump(status, n, mode)
            self._logreq(idx, seq, status, n, mode, hdr, inm, ims, lat_s, t0)
            return
        if status == 429:
            body = b"<html><body><h1>429 Too Many Requests</h1></body></html>"
            hdr = {"Content-Type": "text/html; charset=utf-8", "Retry-After": "1", **base_headers}
            n = self._send(status, body, hdr)
            self.world.bump(status, n, mode)
            self._logreq(idx, seq, status, n, mode, hdr, inm, ims, lat_s, t0)
            return

        # ---- 4) 正常/漂移内容
        # 内容锚点：版本推进边界。同一 revision 内内容逐字节稳定 -> ETag 稳定 -> 304 可用。
        anchor = self.world.started + revision * max(1.0, spec.refresh_s)
        malformed = spec.mode == "truncated" or spec.mode == "garbage" or (frng.random() < spec.p_malformed)
        if mode == "shape_html":
            body = build_html(spec, revision, anchor)
            ctype = "text/html; charset=utf-8"
        else:
            eff = spec
            if malformed and mode == "ok":
                eff = SourceSpec(**{**spec.__dict__, "mode": "truncated"})
            body, lm_epoch = build_feed(eff, revision, now=anchor)
            ctype = "application/rss+xml; charset=utf-8"
        last_mod_epoch = int(now - ((now - self.world.started) % max(1.0, spec.refresh_s)))
        etag = '"%s"' % hashlib.sha1(body).hexdigest()[:20]
        hdr = {"Content-Type": ctype,
               "ETag": etag,
               "Last-Modified": formatdate(last_mod_epoch, usegmt=True),
               **base_headers}

        # ---- 5) 条件请求 -> 304
        not_modified = False
        if inm and inm.strip() == etag:
            not_modified = True
        elif ims and not inm:
            try:
                from email.utils import parsedate_to_datetime
                if parsedate_to_datetime(ims).timestamp() >= last_mod_epoch:
                    not_modified = True
            except Exception:  # noqa: BLE001
                not_modified = False

        if not_modified:
            n = self._send(304, b"", {k: v for k, v in hdr.items() if k != "Content-Type"})
            self.world.bump(304, 0, mode)
            self._logreq(idx, seq, 304, 0, mode, hdr, inm, ims, lat_s, t0, saved=len(body), body_len=len(body))
            return

        n = self._send(200, body, hdr)
        self.world.bump(200, n, mode)
        self._logreq(idx, seq, 200, n, mode, hdr, inm, ims, lat_s, t0, body_len=len(body))

    # -------------------------------------------------------------- 日志/控制
    def _logreq(self, idx: int, seq: int, status: int, n: int, mode: str, hdr: dict,
                inm, ims, lat_s: float, t0: float, saved: int = 0, body_len: int = 0) -> None:
        self.world.log({
            "t": time.time(),
            "mono": round(time.monotonic(), 6),
            "kind": "feed",
            "src": idx,
            "seq": seq,
            "host": self.host_key,
            "path": urlsplit(self.path).path,
            "status": status,
            "bytes": n,
            "body_len": body_len,
            "saved_bytes": saved,
            "mode": mode,
            "etag": hdr.get("ETag"),
            "inm": inm,
            "ims": ims,
            "not_modified": status == 304,
            "server_latency_ms": round(lat_s * 1000, 3),
            "handler_ms": round((time.monotonic() - t0) * 1000, 3),
            "thread": threading.current_thread().name,
        })

    def _control(self, path: str, q: dict) -> None:
        if path == "/ctl/stats":
            self._json(self.world.snapshot())
            return
        if path == "/ctl/state":
            with self.world.lock:
                st = {str(i): {"mode": s.mode, "count": s.mode_count, "items": s.items}
                      for i, s in self.world.specs.items()}
            self._json({"sources": st})
            return
        if path == "/ctl/set":
            try:
                idx = int(q.get("src", ["-1"])[0])
                mode = q.get("mode", ["ok"])[0]
                count = int(q.get("count", ["0"])[0])
            except Exception as exc:  # noqa: BLE001
                self._json({"ok": False, "error": str(exc)}, 400)
                return
            self._json(self.world.set_mode(idx, mode, count))
            return
        if path == "/ctl/reset":
            self._json(self.world.reset())
            return
        if path == "/ctl/health":
            self._json({"ok": True, "host": self.host_key})
            return
        self._json({"ok": False, "error": "unknown control endpoint"}, 404)

    def do_HEAD(self) -> None:  # noqa: N802
        m = _PATH_RE.match(urlsplit(self.path).path)
        if not m:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml; charset=utf-8")
        self.send_header("Content-Length", "0")
        self.end_headers()


# ---------------------------------------------------------------- 集群封装
class _FastHTTPD(ThreadingHTTPServer):
    """跳过 HTTPServer.server_bind() 里的 socket.getfqdn() 反向解析。

    多 loopback 主机（500 个 127.0.0.x）时，getfqdn 每个地址都会做一次反查等待，
    实测会让 start() 卡几分钟 —— 这是我们自己造服务器时的坑，不是被测系统的问题。
    """

    def server_bind(self) -> None:  # noqa: D102
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


def loopback_host(i: int) -> str:
    """第 i 个 loopback 主机（0 基）：127.0.0.1 .. 127.0.0.250, 127.0.1.1 .. 。"""
    if i < 250:
        return "127.0.0.%d" % (i + 1)
    return "127.0.%d.%d" % (1 + (i - 250) // 250, 1 + (i - 250) % 250)


class LocalServerCluster:
    """在多个 loopback IP 上起同一个端口的一组 ThreadingHTTPServer。"""

    def __init__(self, *, sources: int = 50, host_count: int = 1, port: int = 0,
                 seed: int = 7, log_path: str | None = None, latency_ms: float = 10.0,
                 jitter_ms: float = 2.0, p429: float = 0.0, p503: float = 0.0,
                 p_malformed: float = 0.0, items: int = DEFAULT_ITEMS,
                 refresh_s: float = 1800.0, target_bytes: int = 24_000):
        self.world = World(sources=sources, seed=seed, log_path=log_path, latency_ms=latency_ms,
                           jitter_ms=jitter_ms, p429=p429, p503=p503, p_malformed=p_malformed,
                           items=items, refresh_s=refresh_s, target_bytes=target_bytes)
        self.host_count = max(1, int(host_count))
        self.port = port
        self.servers: list[ThreadingHTTPServer] = []
        self.threads: list[threading.Thread] = []
        self.hosts: list[str] = []

    # ---- 生命周期
    def start(self) -> "LocalServerCluster":
        Handler.world = self.world
        # 先在第一台主机上取一个空闲端口，再让其余主机用同一端口
        for i in range(self.host_count):
            host = loopback_host(i)

            class _H(Handler):
                host_key = host  # type: ignore[misc]

            srv = _FastHTTPD((host, self.port), _H, bind_and_activate=False)
            srv.daemon_threads = True
            srv.allow_reuse_address = True
            try:
                srv.server_bind()
                srv.server_activate()
            except OSError:
                srv.server_close()
                # 端口被占：第一台主机重新取随机端口，已起的全部重建（保持端口一致）
                if i == 0:
                    raise
                return self._restart_on_ephemeral(i, host)
            self.servers.append(srv)
            self.hosts.append(host)
            if self.port == 0:
                self.port = srv.server_address[1]
            # poll_interval 调小：stop() 里 shutdown() 是逐个等待服务线程退出，
            # 500 个主机时默认 0.5s 轮询会让关闭变成几分钟。
            t = threading.Thread(target=srv.serve_forever, name="srv-%s" % host,
                                 kwargs={"poll_interval": 0.02}, daemon=True)
            t.start()
            self.threads.append(t)
        return self

    def _restart_on_ephemeral(self, i: int, host: str) -> "LocalServerCluster":
        self.stop()
        self.port = 0
        self.servers, self.threads, self.hosts = [], [], []
        return self.start()

    def stop(self) -> None:
        for srv in self.servers:
            try:
                srv.shutdown()
                srv.server_close()
            except Exception:  # noqa: BLE001
                pass
        for t in self.threads:
            t.join(timeout=2.0)
        self.servers, self.threads = [], []
        self.world.close()

    # ---- URL 映射
    def base(self, idx: int) -> str:
        host = self.hosts[idx % len(self.hosts)]
        return "http://%s:%d" % (host, self.port)

    def feed_url(self, idx: int) -> str:
        return "%s/src/%d/feed.xml" % (self.base(idx), idx)

    def feed_urls(self, n: int) -> list[str]:
        return [self.feed_url(i) for i in range(n)]

    # ---- 控制面（直接改内存，供同进程实验使用，等价于 /ctl/set）
    def set_mode(self, idx: int, mode: str, count: int = 0) -> dict:
        return self.world.set_mode(idx, mode, count)

    def stats(self) -> dict:
        return self.world.snapshot()


def make_cluster(sources: int = 50, host_count: int = 1, **kw) -> LocalServerCluster:
    return LocalServerCluster(sources=sources, host_count=host_count, **kw).start()


def main(argv: Iterable[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stage F local synthetic HTTP source server")
    ap.add_argument("--sources", type=int, default=50, help="伺服的不同路径数（源数）")
    ap.add_argument("--hosts", type=int, default=1, help="loopback 主机数（127.0.0.1..N）")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--latency-ms", type=float, default=10.0)
    ap.add_argument("--jitter-ms", type=float, default=2.0)
    ap.add_argument("--p429", type=float, default=0.0)
    ap.add_argument("--p503", type=float, default=0.0)
    ap.add_argument("--p-malformed", type=float, default=0.0)
    ap.add_argument("--items", type=int, default=DEFAULT_ITEMS)
    ap.add_argument("--refresh-s", type=float, default=1800.0)
    ap.add_argument("--target-bytes", type=int, default=24_000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--log", default=None)
    args = ap.parse_args(list(argv) if argv is not None else None)

    srv = LocalServerCluster(sources=args.sources, host_count=args.hosts, port=args.port,
                             seed=args.seed, log_path=args.log, latency_ms=args.latency_ms,
                             jitter_ms=args.jitter_ms, p429=args.p429, p503=args.p503,
                             p_malformed=args.p_malformed, items=args.items,
                             refresh_s=args.refresh_s, target_bytes=args.target_bytes).start()
    print("serving %d sources on %d host(s), port %d" % (args.sources, args.hosts, srv.port))
    for i in (0, 1, args.sources - 1):
        print("  ", srv.feed_url(i))
    print("control: http://%s:%d/ctl/stats" % (srv.hosts[0], srv.port))
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\nstats:", json.dumps(srv.stats()["counters"], ensure_ascii=False))
        srv.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
