#!/usr/bin/env python
"""
sec_repro.py —— v0.6.2 Phase A 安全缺陷**复现**脚本（AUD-SEC-01 / 02 / 03 + AUD-SCH-01 fetch 侧）

纪律：
- 只用**本机回环**（127.0.0.1 / 127.0.0.2 两个真实 socket 服务器）+ `httpx.MockTransport`
  模拟"跨源跳转 / 压缩响应"等无法在本机拓扑里直接造出的形状；从不连接外网，不读真实凭据。
- 一律使用**假令牌**：`Bearer FAKE-AUDIT-TOKEN` / `Cookie: sid=FAKE-AUDIT-COOKIE`。
- 脚本**不做断言**：它把 before / after 的观测值都写进
  `research/v0.6.2/records/sec_repro/<DEFECT>.json`，由回归测试
  `backend/tests/test_v062_security.py` 对 after 值做硬断言。

用法（在仓库根目录，PYTHONPATH 指向 backend）：
    $env:PYTHONPATH = "backend"
    & $py research/v0.6.2/experiments/sec_repro.py --label before
    & $py research/v0.6.2/experiments/sec_repro.py --label after

输出（每个缺陷一份，含 before 与 after 两段 + 结论）：
    records/sec_repro/AUD-SEC-01.json
    records/sec_repro/AUD-SEC-02.json
    records/sec_repro/AUD-SEC-03.json
    records/sec_repro/AUD-SCH-01.partial.json
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]          # <repo>
# 允许把"被测后端"指到别处：录制 before 证据时指向基线副本
# （审计材料里 `docs/audit/v0.6.1/` 是 baseline 的完整克隆，只读使用，不写 .pyc）。
BACKEND = Path(os.environ.get("IW_REPRO_BACKEND") or (ROOT / "backend"))
OUT_DIR = ROOT / "research" / "v0.6.2" / "records" / "sec_repro"
sys.path.insert(0, str(BACKEND))

FAKE_TOKEN = "FAKE-AUDIT-TOKEN"
FAKE_COOKIE = "sid=FAKE-AUDIT-COOKIE"
FAKE_API_KEY = "FAKE-AUDIT-KEY"


@contextmanager
def _reader_probe():
    """记录 `netguard.read_bounded()` 的每次产出（after 版本才有；before 版本为空列表）。"""
    log: list[dict] = []
    try:
        from app.registry import netguard as _ng
    except Exception:                        # noqa: BLE001
        yield log
        return
    orig = getattr(_ng, "read_bounded", None)
    if orig is None:
        yield log
        return

    def _wrapped(*a_, **kw):
        rr = orig(*a_, **kw)
        try:
            log.append(rr.as_dict())
        except Exception:                    # noqa: BLE001
            pass
        return rr

    _ng.read_bounded = _wrapped
    try:
        yield log
    finally:
        _ng.read_bounded = orig


# ============================================================ 本地回环 fixture
class _World:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.written: dict[str, int] = {}

    def log(self, **kw) -> None:
        with self.lock:
            self.requests.append(kw)

    def note_written(self, path: str, n: int) -> None:
        with self.lock:
            self.written[path] = self.written.get(path, 0) + int(n)

    def snapshot(self) -> list[dict]:
        with self.lock:
            return list(self.requests)

    def count(self, prefix: str = "") -> int:
        with self.lock:
            return sum(1 for r in self.requests if str(r.get("path", "")).startswith(prefix))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IW-V062SecRepro/1.0"
    sys_version = ""
    world: _World = None                     # type: ignore[assignment]
    label: str = ""

    def log_message(self, fmt, *args):       # noqa: ANN001,D102
        return

    # ---- 发送工具
    def _send(self, status: int, body: bytes, headers: dict | None = None) -> None:
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            view = memoryview(body)
            written = 0
            try:
                for off in range(0, len(body), 64 * 1024):
                    piece = view[off:off + 64 * 1024]
                    self.wfile.write(piece)
                    written += len(piece)
            except OSError:
                pass                          # 客户端按上限/截止主动断开是预期行为
            finally:
                self.world.note_written(self.path.split("?")[0], written)

    def do_GET(self) -> None:                # noqa: N802
        path = self.path.split("?")[0]
        self.world.log(label=self.label, path=path, host=self.headers.get("Host") or "",
                       authorization=self.headers.get("Authorization"),
                       cookie=self.headers.get("Cookie"),
                       x_api_key=self.headers.get("X-Api-Key"))
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n",
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/robots-big.txt":
            body = (b"User-agent: *\n" + b"Disallow: /x\n" * (1024 * 1024 // 12))
            self._send(200, body, {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path in ("/ok.txt", "/hop2"):
            self._send(200, ("host=%s path=%s" % (self.headers.get("Host"), path)).encode(),
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/r2":
            # /r1 -> /r2 -> /hop2：一跳 get 里 2 次 302 = 3 次真实请求（审计 AUD-SCH-01 的形状）
            self._send(302, b"", {"Location": "/hop2"})
            return
        if path in ("/r1", "/redirect"):
            to = self.path.partition("to=")[2].split("&")[0]
            if not to:
                to = "/r2"
            self._send(302, b"", {"Location": to})
            return
        if path == "/page.html":
            # 伪装子资源：页面里塞内网/回环/data:/file: 子请求
            html = (b"<!doctype html><html><body><h1>fixture</h1>"
                    b"<img src=\"/pixel.png\"><img src=\"http://127.0.0.1:1/private.png\">"
                    b"<script>fetch('http://other.repro.example/hidden.json')</script>"
                    b"</body></html>")
            self._send(200, html, {"Content-Type": "text/html; charset=utf-8"})
            return
        if path == "/err404-big":
            self._send(404, b"x" * 32768, {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/err404-huge":
            # 4 MiB 错误体：socket 缓冲区吞不下，服务器侧写入量能反映客户端是否提前断开
            self._send(404, b"y" * (4 * 1024 * 1024),
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/slow500":
            self.send_response(500)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for _ in range(40):
                    self.wfile.write(b"1\r\nx\r\n")
                    self.wfile.flush()
                    time.sleep(0.1)
                self.wfile.write(b"0\r\n\r\n")
            except OSError:
                return
            return
        if path == "/gzip-big":
            body = gzip.compress(b"0" * (8 * 1024 * 1024), 9)
            self._send(200, body, {"Content-Type": "text/plain; charset=utf-8",
                                   "Content-Encoding": "gzip", "X-Repro-Count": "1"})
            return
        self._send(404, b"not found", {"Content-Type": "text/plain"})


class _FastHTTPD(ThreadingHTTPServer):
    def handle_error(self, request, client_address) -> None:   # noqa: ANN001,D102
        exc = sys.exc_info()[1]
        if isinstance(exc, OSError):
            return
        super().handle_error(request, client_address)

    def server_bind(self) -> None:
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


class _Server:
    def __init__(self, bind_ip: str, label: str) -> None:
        self.world = _World()
        handler = type("_H", (_Handler,), {"world": self.world, "label": label})
        self.httpd = _FastHTTPD((bind_ip, 0), handler)
        self.httpd.daemon_threads = True
        self.ip = bind_ip
        self.port = self.httpd.server_address[1]
        self.label = label
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def start(self) -> "_Server":
        self.thread.start()
        return self

    def stop(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        finally:
            self.thread.join(timeout=3.0)


# ============================================================ 被测模块
def _load():
    import httpx
    from app.registry import fetch, guards
    from app.registry.adapters import base as adapters_base
    from app.registry.adapters import js_render
    from app.registry.adapters.base import AdapterContext
    return httpx, fetch, guards, adapters_base, js_render, AdapterContext


# ---- 测试用假 DNS：把 *.repro.example 指到回环（只替换 assert_safe_url，生产实现未改）
def _install_fake_dns(fetch, table: dict[str, str]) -> dict:
    state = {"calls": []}

    def fake_assert(url: str):
        host = fetch.check_scheme(url)
        state["calls"].append(host)
        ip = table.get(host)
        if ip is None:
            raise fetch.UnsafeURLError("nxdomain(repro fixture): %s" % host)
        if ip not in ("127.0.0.1", "127.0.0.2") and not fetch.is_public_ip(ip):
            raise fetch.UnsafeURLError("non-public address: %s" % ip)
        return fetch.DNSResult(host=host, ok=True, addresses=[ip], elapsed_ms=0)

    fetch.assert_safe_url = fake_assert
    return state


def _client(fetch, **kw):
    kw.setdefault("sleep", False)
    kw.setdefault("retries", 0)
    kw.setdefault("min_interval", 0.0)
    return fetch.HttpClient(**kw)


def _try_kw(fetch, kw: dict):
    """返回 (client, supported)；kwargs 不被接受时退回旧签名的最小客户端。"""
    try:
        return fetch.HttpClient(**{"sleep": False, "retries": 0, "min_interval": 0.0, **kw}), True
    except TypeError:
        base = {"sleep": False, "retries": 0, "min_interval": 0.0}
        base = {k: v for k, v in kw.items() if k in ("max_bytes", "total_deadline_s")}
        base.update({"sleep": False, "retries": 0, "min_interval": 0.0})
        return fetch.HttpClient(**base), False


# ============================================================ AUD-SEC-01
def repro_sec01(a: _Server, b: _Server) -> dict:
    httpx, fetch, guards, _ab, _js, _ctx = _load()
    table = {"origin.repro.example": "127.0.0.1", "other.repro.example": "127.0.0.2",
             "downgrade.repro.example": "93.184.216.34"}
    _install_fake_dns(fetch, table)
    headers = {"Authorization": "Bearer %s" % FAKE_TOKEN, "Cookie": FAKE_COOKIE,
               "X-Api-Key": FAKE_API_KEY, "Accept": "text/plain"}
    out = {}

    # (a) 跨主机 302：第二跳（127.0.0.2 / other.repro.example）是否仍收到认证头
    before_b = len(b.world.snapshot())
    c = _client(fetch)
    target = "http://other.repro.example:%d/ok.txt" % b.port
    r = c.get("http://origin.repro.example:%d/redirect?to=%s" % (a.port, target),
              extra_headers=dict(headers))
    hop2 = [x for x in b.world.snapshot()[before_b:]]
    out["cross_host"] = {
        "url": target, "ok": r.ok, "final_url": r.final_url,
        "hop1_headers": {k: v for k, v in
                         (a.world.snapshot()[-1].items() if a.world.snapshot() else [])
                         if k in ("authorization", "cookie", "x_api_key")},
        "hop1_requests": len(a.world.snapshot()),
        "hop2_requests": len(hop2),
        "hop2_received": [{k: x.get(k) for k in ("authorization", "cookie", "x_api_key")}
                          for x in hop2],
        "authorization_leaked": bool(hop2 and hop2[0].get("authorization")),
        "cookie_leaked": bool(hop2 and hop2[0].get("cookie")),
        "api_key_leaked": bool(hop2 and hop2[0].get("x_api_key")),
        "auth_headers_dropped": list(getattr(r, "auth_headers_dropped", []) or []),
    }

    # (b) 同源 302（同 scheme+host+port）：认证头必须保留
    n_before = len(a.world.snapshot())
    r2 = c.get("http://origin.repro.example:%d/r1" % a.port, extra_headers=dict(headers))
    same_hops = a.world.snapshot()[n_before:]
    out["same_host"] = {
        "ok": r2.ok, "redirect_chain": len(r2.redirect_chain),
        "received": [{k: x.get(k) for k in ("path", "authorization", "cookie", "x_api_key")}
                     for x in same_hops],
        "authorization_kept": bool(same_hops and all(x.get("authorization") for x in same_hops)),
        "cookie_kept": bool(same_hops and all(x.get("cookie") for x in same_hops)),
        "auth_headers_dropped": list(getattr(r2, "auth_headers_dropped", []) or []),
    }

    # (c) HTTPS → HTTP 降级（同主机不同 scheme）：用 MockTransport 造，避免自签证书
    seen: list[dict] = []

    def handler(req):
        seen.append({"url": str(req.url),
                     "authorization": req.headers.get("authorization"),
                     "cookie": req.headers.get("cookie"),
                     "x_api_key": req.headers.get("x-api-key")})
        if len(seen) == 1:
            return httpx.Response(302, headers={"location": "http://downgrade.repro.example/ok"})
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    c2 = _client(fetch)
    real_client = c2._client
    c2._client = lambda pin=None: httpx.Client(transport=httpx.MockTransport(handler))
    try:
        r3 = c2.get("https://downgrade.repro.example/start", extra_headers=dict(headers))
    finally:
        c2._client = real_client
    out["https_downgrade"] = {
        "requests": seen, "ok": r3.ok,
        "hop2_authorization": seen[1]["authorization"] if len(seen) > 1 else None,
        "authorization_leaked": bool(len(seen) > 1 and seen[1]["authorization"]),
        "auth_headers_dropped": list(getattr(r3, "auth_headers_dropped", []) or []),
    }
    out["severity_claim"] = "跨源/降级跳仍携带 Authorization+Cookie+X-Api-Key（审计 AUD-SEC-01）"
    return out


# ============================================================ AUD-SEC-02
def repro_sec02(a: _Server, b: _Server) -> dict:
    httpx, fetch, guards, _ab, _js, _ctx = _load()
    _install_fake_dns(fetch, {"origin.repro.example": "127.0.0.1",
                              "other.repro.example": "127.0.0.2"})
    out = {"reader_impl": getattr(fetch, "BODY_READER", "httpx.iter_bytes（无统一读取器）")}

    # (a) 404 + 分块流（512B × 64 = 32768B），max_bytes=1024：读取器实际消费多少
    class _Stream(httpx.SyncByteStream):
        consumed = 0

        def __iter__(self):
            for _ in range(64):
                _Stream.consumed += 512
                yield b"x" * 512

    s = _Stream()
    c = _client(fetch, max_bytes=1024)
    real_client = c._client
    c._client = lambda pin=None: httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(404, stream=s)))
    try:
        r = c.get("http://origin.repro.example/error")
    finally:
        c._client = real_client
    out["error_404_mock"] = {"configured_max_bytes": 1024, "offered_bytes": 32768,
                             "stream_consumed": _Stream.consumed,
                             "stored_bytes": len(r.content), "truncated": r.truncated,
                             "error_type": r.error_type}

    # (b) 真实回环 404 大响应体
    c = _client(fetch, max_bytes=1024)
    r = c.get("http://origin.repro.example:%d/err404-big" % a.port)
    out["error_404_loopback"] = {"configured_max_bytes": 1024, "server_body_bytes": 32768,
                                 "stored_bytes": len(r.content), "truncated": r.truncated,
                                 "error_type": r.error_type}

    # (b2) 4 MiB 错误体：服务器实际写出多少（提前断开 = 客户端没有读完）
    c = _client(fetch, max_bytes=1024)
    r = c.get("http://origin.repro.example:%d/err404-huge" % a.port)
    time.sleep(0.35)                          # 让服务器线程把 BrokenPipe 记下来
    out["error_404_huge"] = {"configured_max_bytes": 1024,
                             "server_body_bytes": 4 * 1024 * 1024,
                             "server_bytes_written": a.world.written.get("/err404-huge", 0),
                             "stored_bytes": len(r.content), "truncated": r.truncated,
                             "raw_bytes_consumed": getattr(r, "raw_bytes", 0)}

    # (c) 500 慢速吐字节（40 × 0.1s）：错误路径是否受整体 deadline 约束
    c = _client(fetch, max_bytes=1024, total_deadline_s=1.0)
    t0 = time.monotonic()
    r = c.get("http://origin.repro.example:%d/slow500" % a.port)
    out["error_500_slow"] = {"total_deadline_s": 1.0, "elapsed_s": round(time.monotonic() - t0, 2),
                             "stored_bytes": len(r.content), "error_type": r.error_type,
                             "reason_code": r.reason_code, "truncated": r.truncated}

    # (d) gzip 压缩炸弹（8MiB 解压后）：解压输出是否受 max_bytes 约束
    counter = {"bytes": 0}
    orig_iter_bytes = httpx.Response.iter_bytes

    def counting_iter_bytes(self, chunk_size=None):
        for ch in orig_iter_bytes(self, chunk_size):
            if (self.headers.get("x-repro-count") or "") == "1":
                counter["bytes"] += len(ch)
            yield ch

    # after 版本走 netguard.read_bounded：包一层记录它实际产出的字节数（炸弹证据）
    read_log: list[dict] = []
    httpx.Response.iter_bytes = counting_iter_bytes
    try:
        with _reader_probe() as read_log:
            c = _client(fetch, max_bytes=4096)
            r = c.get("http://origin.repro.example:%d/gzip-big" % a.port)
    finally:
        httpx.Response.iter_bytes = orig_iter_bytes
    out["gzip_bomb"] = {"configured_max_bytes": 4096,
                        "decompressed_source_bytes": 8 * 1024 * 1024,
                        "decompressed_bytes_pulled": counter["bytes"],
                        "stored_bytes": len(r.content), "truncated": r.truncated,
                        "content_encoding": getattr(r, "content_encoding", "") or
                                            (r.headers.get("content-encoding") or ""),
                        "raw_bytes_consumed": getattr(r, "raw_bytes", 0),
                        "reader_result": read_log[-1] if read_log else None}

    # (e) robots 路径（1MiB robots.txt）：是否共享同一个有界读取器
    c = _client(fetch, max_bytes=1024)
    with _reader_probe() as rlog:
        code, text = c.get_text_probe("http://origin.repro.example:%d/robots-big.txt" % a.port)
    out["robots_big"] = {"status": code, "returned_chars": len(text or ""),
                         "server_body_bytes": 1024 * 1024,
                         "reader_result": rlog[-1] if rlog else None}

    out["severity_claim"] = ("错误/压缩/robots 路径不共享有界读取器：max_bytes=1024 时"
                             "仍完整消费并保留 32768 字节；解压输出无独立上限")
    return out


# ============================================================ AUD-SEC-03
def repro_sec03(a: _Server, b: _Server) -> dict:
    _httpx, fetch, guards, _ab, js_render, AdapterContext = _load()
    _install_fake_dns(fetch, {"origin.repro.example": "127.0.0.1",
                              "other.repro.example": "127.0.0.2"})
    out = {"global_enabled_env": os.environ.get("IW_REGISTRY_JS_RENDER"),
           "js_render_enabled": guards.js_render_enabled(),
           "renderer_has_page_route": "page.route" in Path(js_render.__file__).read_text(
               encoding="utf-8")}

    # (a) 全局 false + 局部 enabled=true：collect 路径是否仍调用渲染
    rendered: list[str] = []
    orig_render = js_render.render

    def fake_render(url, **kw):
        rendered.append(url)
        return js_render.RenderOutcome(False, error="repro intercepted renderer")

    orig_avail = js_render.playwright_available
    js_render.playwright_available = lambda: True
    js_render.render = fake_render
    try:
        ctx = AdapterContext(source_id="repro", endpoint_url="http://127.0.0.1/private",
                             config={"enabled": True}, http=_client(fetch),
                             budget=fetch.RequestBudget(3))
        res = js_render.ADAPTER.collect(ctx)
    finally:
        js_render.render = orig_render
        js_render.playwright_available = orig_avail
    out["collect_with_global_off"] = {
        "render_called": rendered, "render_calls": len(rendered),
        "collect_ok": res.ok, "reason_code": res.reason_code,
        "error_type": res.error_type, "private_url_reached_renderer": bool(rendered),
    }

    # (b) 直接调用渲染器（不经适配器）：全局关闭时是否零导航
    launched: list[dict] = []
    orig_launch = getattr(js_render, "_launch_and_render", None)

    def fake_launch(url, **kw):
        launched.append({"url": url, "kw": {k: str(v)[:60] for k, v in kw.items()}})
        return js_render.RenderOutcome(True, html="<html><body>fake</body></html>")

    js_render.playwright_available = lambda: True
    if orig_launch is not None:
        js_render._launch_and_render = fake_launch
    try:
        direct = js_render.render("http://127.0.0.1/private")
    finally:
        js_render.playwright_available = orig_avail
        if orig_launch is not None:
            js_render._launch_and_render = orig_launch
    out["render_with_global_off"] = {
        "ok": direct.ok, "error": (direct.error or "")[:120],
        "reason_code": getattr(direct, "reason_code", None),
        "launch_calls": len(launched), "navigations": len(launched),
        "navigations_recorded": [x["url"] for x in launched],
    }

    # (c) 子请求守卫的判定能力（守卫是否存在/可用）
    decisions = {}
    if hasattr(js_render, "route_decision"):
        origin = "http://origin.repro.example:%d" % a.port
        budget = guards.SubrequestBudget(limit=2)
        for name, u in (("file", "file:///etc/passwd"),
                        ("data", "data:text/html,<h1>x</h1>"),
                        ("private_ip", "http://127.0.0.1:1/private.png"),
                        ("cross_origin", "http://other.repro.example:%d/x" % b.port),
                        ("same_origin", origin + "/pixel.png")):
            decisions[name] = js_render.route_decision(u, allowed_origin=origin, budget=budget)
        out["route_decisions"] = decisions
    else:
        out["route_decisions"] = {"implemented": False,
                                  "note": "渲染器内无 page.route/route_decision 接线"}

    out["severity_claim"] = ("IW_REGISTRY_JS_RENDER=false 只在 probe_service 检查；"
                             "collect 路径仍把 http://127.0.0.1/private 交给渲染器，且无 page.route 守卫")
    return out


# ============================================================ AUD-SCH-01（fetch 侧）
def repro_sch01(a: _Server, b: _Server) -> dict:
    httpx, fetch, guards, _ab, _js, _ctx = _load()
    _install_fake_dns(fetch, {"origin.repro.example": "127.0.0.1",
                              "other.repro.example": "127.0.0.2"})
    out = {}

    # (a) 预算=1 + 连续两次 302：真实发出几次 / 预算扣几次
    daily = fetch.DailyRequestBudget(limit=1000, persist=False)
    budget = fetch.RequestBudget(max_requests=1)
    client, supports_budget = _try_kw(fetch, {"budget": budget, "daily": daily})
    n0 = a.world.count("/")
    r = client.get("http://origin.repro.example:%d/r1" % a.port)
    out["budget_1_two_redirects"] = {
        "client_accepts_budget_kwarg": supports_budget,
        "configured_budget": 1, "real_requests_sent": a.world.count("/") - n0,
        "daily_used": daily.used, "per_source_budget_used": budget.used,
        "stats": dict(getattr(client, "stats", {})),
        "redirect_chain": len(r.redirect_chain), "ok": r.ok,
        "reason_code": r.reason_code, "error_type": r.error_type,
    }

    # (b) 每日预算：一次 get 内 3 次真实请求（2 跳 + 200）扣几次
    daily2 = fetch.DailyRequestBudget(limit=1000, persist=False)
    client2 = _client(fetch, daily=daily2)
    r2 = client2.get("http://origin.repro.example:%d/r1" % a.port)
    out["daily_per_attempt"] = {"real_requests": len(r2.redirect_chain) + 1,
                                "daily_used": daily2.used,
                                "stats": dict(getattr(client2, "stats", {}))}

    # (c) cancel_check：第二次请求前变 True 时是否还能拦住
    calls = {"n": 0}

    def cancel():
        calls["n"] += 1
        return calls["n"] > 1

    client3, supports_cancel = _try_kw(fetch, {"cancel_check": cancel})
    n0 = a.world.count("/")
    r3 = client3.get("http://origin.repro.example:%d/r1" % a.port)
    out["cancel_check"] = {"client_accepts_cancel_check": supports_cancel,
                           "cancel_calls": calls["n"],
                           "real_requests_sent": a.world.count("/") - n0,
                           "reason_code": r3.reason_code, "error_type": r3.error_type,
                           "stats": dict(getattr(client3, "stats", {}))}

    out["severity_claim"] = ("daily.take(1) 在 get 循环外：一次 get 内 3 次真实请求只扣 1；"
                             "RequestBudget 未按 attempt 扣减；无 cancel_check 钩子")
    return out


# ============================================================ 主流程
def _git_head() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=str(ROOT),
                                       text=True).strip()
    except Exception:                       # noqa: BLE001
        return "unknown"


def _merge(path: Path, label: str, payload: dict) -> dict:
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:                   # noqa: BLE001
            data = {}
    data.setdefault("schema", "iw.v062.sec_repro/1")
    data[label] = payload
    data["git_head"] = _git_head()
    data["labels_recorded"] = sorted(k for k in ("before", "after") if k in data)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", choices=("before", "after"), required=True)
    args = ap.parse_args()

    os.environ.setdefault("IW_REGISTRY_JS_RENDER", "false")
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    a = _Server("127.0.0.1", "A").start()
    b = _Server("127.0.0.2", "B").start()
    results: dict[str, dict] = {}
    try:
        for key, fn in (("AUD-SEC-01", repro_sec01), ("AUD-SEC-02", repro_sec02),
                        ("AUD-SEC-03", repro_sec03), ("AUD-SCH-01.partial", repro_sch01)):
            try:
                results[key] = fn(a, b)
            except Exception:                # noqa: BLE001
                results[key] = {"error": traceback.format_exc()[-1500:]}
    finally:
        a.stop()
        b.stop()

    for key, payload in results.items():
        data = _merge(OUT_DIR / ("%s.json" % key), args.label, payload)
        print("== %s [%s] -> %s" % (key, args.label, OUT_DIR / ("%s.json" % key)))
        print(json.dumps(payload, ensure_ascii=False, indent=2)[:2600])
        if len(data.get("labels_recorded", [])) < 2:
            print("   （仍缺另一个 label 的记录）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
