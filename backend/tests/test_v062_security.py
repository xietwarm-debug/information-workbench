"""
test_v062_security.py —— v0.6.2 Phase A 安全缺陷的回归测试（全部本地回环，绝不出网）

覆盖独立审计（baseline e7a4ead）的三条安全缺陷 + 调度侧缺陷的 fetch 一半：

| 缺陷 | 反例（修复前 → 修复后） | 本文件对应用例 |
|---|---|---|
| AUD-SEC-01 跨源重定向保留认证头 | 第二跳收到 Authorization/Cookie/X-Api-Key → 全部移除；同源仍保留 | `test_sec01_*` |
| AUD-SEC-02 错误响应绕过体积上限与总 deadline | 404 存 32768B（max_bytes=1024）→ 1024B；500 慢流 4.0s → 1.0s；gzip 8MiB 解压 → 4KiB | `test_sec02_*` |
| AUD-SEC-03 采集路径绕过 JS 全局禁用、无子请求守卫 | 全局 false 时 collect 仍渲染私网 URL → 零导航 + `JS_RENDER_DISABLED`；守卫拦截 file:/data:/跨源/私网 | `test_sec03_*` |
| AUD-SCH-01 请求预算漏算重试/重定向 | 预算=1 + 两次 302 发出 3 次请求只扣 1 → 只发 1 次并返回 REQUEST_BUDGET；`cancel_check` 拦第二次 | `test_sch01_*` |

本地化方式（与 `tests/_v06_local_server.py`、`tests/test_v06_1_security.py` 一致）：
只把 `registry.fetch.assert_safe_url` 替换成"仅放行 127.0.0.1 / 127.0.0.2、其余仍按
`fetch.is_public_ip()` 拒绝"的桩；生产实现一字未改，SSRF 规则没有第二份。

Playwright 未安装，渲染守卫用**假 Playwright 模块 + 模拟 page** 验证"装配/拦截/失败关闭"
逻辑（明确标注：这不是真实浏览器端到端验收，见 `_install_fake_playwright` 文档）。
"""
from __future__ import annotations

import gzip
import sys
import threading
import time
import types
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from app.registry import fetch as fetch_mod
from app.registry import guards, netguard
from app.registry.adapters import js_render
from app.registry.adapters.base import AdapterContext
from app.registry.fetch import BudgetExhausted, DNSResult, RequestBudget, UnsafeURLError

_LOCAL_IPS = {"127.0.0.1", "127.0.0.2"}
FAKE_TOKEN = "FAKE-AUDIT-TOKEN"
FAKE_COOKIE = "sid=FAKE-AUDIT-COOKIE"
FAKE_KEY = "FAKE-AUDIT-KEY"


# ============================================================ 本地 fixture 服务器
class _World:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict] = []
        self.flaky_left = 2

    def log(self, path: str, **kw) -> None:
        with self.lock:
            self.requests.append({"path": path, **kw})

    def snapshot(self) -> list[dict]:
        with self.lock:
            return list(self.requests)

    def count(self, prefix: str = "") -> int:
        with self.lock:
            return sum(1 for r in self.requests if r["path"].startswith(prefix))


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IW-V062Fixture/1.0"
    sys_version = ""
    world: _World = None        # type: ignore[assignment]

    def log_message(self, fmt, *args):      # noqa: ANN001,D102
        return

    def _send(self, status: int, body: bytes, headers: dict | None = None) -> None:
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except OSError:                 # 客户端按上限/deadline 主动断开是预期行为
                pass

    def do_GET(self) -> None:               # noqa: N802
        path, _, query = self.path.partition("?")
        w = self.world
        w.log(path, host=self.headers.get("Host") or "",
              authorization=self.headers.get("Authorization"),
              cookie=self.headers.get("Cookie"),
              api_key=self.headers.get("X-Api-Key"))
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n",
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/robots-big.txt":
            self._send(200, b"User-agent: *\n" + b"Disallow: /x\n" * (1024 * 1024 // 12),
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path in ("/ok.txt", "/hop2"):
            self._send(200, ("host=%s path=%s" % (self.headers.get("Host"), path)).encode(),
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/big":
            self._send(200, b"b" * 5000,
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/r1":
            self._send(302, b"", {"Location": "/r2"})
            return
        if path == "/r2":
            self._send(302, b"", {"Location": "/hop2"})
            return
        if path == "/cross":
            target = query.partition("to=")[2] or "/ok.txt"
            self._send(302, b"", {"Location": target})
            return
        if path == "/err404-big":
            self._send(404, b"x" * 32768, {"Content-Type": "text/plain; charset=utf-8"})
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
            self._send(200, gzip.compress(b"0" * (8 * 1024 * 1024), 9),
                       {"Content-Type": "text/plain; charset=utf-8",
                        "Content-Encoding": "gzip"})
            return
        if path == "/flaky":
            with w.lock:
                left = w.flaky_left
                w.flaky_left = max(0, w.flaky_left - 1)
            if left > 0:
                self._send(503, b"busy", {"Content-Type": "text/plain"})
            else:
                self._send(200, b"recovered", {"Content-Type": "text/plain"})
            return
        if path == "/page.html":
            self._send(200, (b"<!doctype html><html><head><title>t</title></head><body>"
                             b"<h1>Ranked list</h1>"
                             b"<ul><li><a href=\"/a1.html\">Article one 2026-11-01</a></li>"
                             b"<li><a href=\"/a2.html\">Article two 2026-11-02</a></li></ul>"
                             b"<img src=\"/pixel.png\"></body></html>"),
                       {"Content-Type": "text/html; charset=utf-8"})
            return
        self._send(404, b"not found", {"Content-Type": "text/plain"})

    do_HEAD = do_GET                        # 简化：HEAD 复用 GET（本文件不测 HEAD 语义）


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
    def __init__(self, bind_ip: str) -> None:
        self.world = _World()
        handler = type("_H", (_Handler,), {"world": self.world})
        self.httpd = _FastHTTPD((bind_ip, 0), handler)
        self.httpd.daemon_threads = True
        self.ip = bind_ip
        self.port = self.httpd.server_address[1]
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

    def url(self, path: str, host: str | None = None) -> str:
        return "http://%s:%d%s" % (host or self.ip, self.port, path)

    def hits(self, prefix: str = "") -> int:
        return self.world.count(prefix)


class _FakeDNS:
    """域名 → 地址（只放行本机回环 fixture，其余仍按生产 `is_public_ip` 拒绝）。"""

    def __init__(self) -> None:
        self.table: dict[str, str] = {}
        self.calls: list[str] = []

    def add(self, host: str, ip: str) -> None:
        self.table[host] = ip

    def __call__(self, url: str) -> DNSResult:
        host = fetch_mod.check_scheme(url)
        self.calls.append(host)
        ip = self.table.get(host)
        if ip is None:
            raise UnsafeURLError("dns resolution failed for %s (fixture)" % host)
        if ip not in _LOCAL_IPS and not fetch_mod.is_public_ip(ip):
            raise UnsafeURLError("host %s resolves to non-public address(es): %s" % (host, ip))
        return DNSResult(host=host, ok=True, addresses=[ip], elapsed_ms=0)


@pytest.fixture(scope="module")
def local():
    a = _Server("127.0.0.1").start()
    b = _Server("127.0.0.2").start()
    try:
        yield a, b
    finally:
        a.stop()
        b.stop()


@pytest.fixture()
def dns(local, monkeypatch):
    fake = _FakeDNS()
    monkeypatch.setattr(fetch_mod, "assert_safe_url", fake)
    fake.add("origin.v062.example", "127.0.0.1")
    fake.add("other.v062.example", "127.0.0.2")
    fake.add("internal.v062.example", "10.0.0.5")        # 私网：必须被拒
    fake.add("downgrade.v062.example", "93.184.216.34")  # 公网字面量：供 MockTransport 用例
    return fake


def _client(**kw) -> fetch_mod.HttpClient:
    kw.setdefault("sleep", False)
    kw.setdefault("retries", 0)
    kw.setdefault("min_interval", 0.0)
    return fetch_mod.HttpClient(**kw)


# ============================================================ AUD-SEC-01
def test_sec01_cross_host_redirect_drops_credentials(local, dns):
    """反例转绿：跨主机 302 的第二跳**不得**收到 Authorization/Cookie/X-Api-Key。"""
    a, b = local
    before = len(b.world.snapshot())
    out = _client().get(a.url("/cross?to=%s" % b.url("/ok.txt", host="other.v062.example"),
                              host="origin.v062.example"),
                        extra_headers={"Authorization": "Bearer %s" % FAKE_TOKEN,
                                       "Cookie": FAKE_COOKIE, "X-Api-Key": FAKE_KEY})
    assert out.ok, out.error_message
    assert out.final_url == b.url("/ok.txt", host="other.v062.example")
    hop2 = b.world.snapshot()[before:]
    assert hop2, "第二跳必须真的发生过（否则用例没有证明力）"
    assert hop2[0]["authorization"] is None, "跨源跳泄漏了 Authorization"
    assert hop2[0]["cookie"] is None, "跨源跳泄漏了 Cookie"
    assert hop2[0]["api_key"] is None, "跨源跳泄漏了 extra_headers 里的凭据头"
    assert {"Authorization", "Cookie", "X-Api-Key"} <= set(out.auth_headers_dropped)
    assert out.redirect_chain[-1]["auth_headers_dropped"] == ["Authorization", "Cookie",
                                                             "X-Api-Key"]


def test_sec01_same_origin_redirect_keeps_credentials(local, dns):
    """相邻正例不回归：同源 302（1→2 跳）每一跳都必须继续携带认证头。"""
    a, _b = local
    n0 = len(a.world.snapshot())
    out = _client().get(a.url("/r1", host="origin.v062.example"),
                        extra_headers={"Authorization": "Bearer %s" % FAKE_TOKEN,
                                       "Cookie": FAKE_COOKIE, "X-Api-Key": FAKE_KEY})
    assert out.ok, out.error_message
    hops = a.world.snapshot()[n0:]
    assert [h["path"] for h in hops] == ["/r1", "/r2", "/hop2"]
    for hop in hops:
        assert hop["authorization"] == "Bearer %s" % FAKE_TOKEN, hop
        assert hop["cookie"] == FAKE_COOKIE, hop
        assert hop["api_key"] == FAKE_KEY, hop
    assert out.auth_headers_dropped == []


def test_sec01_https_downgrade_drops_credentials(dns):
    """HTTPS→HTTP 降级（同主机不同 scheme）同样属于跨源：凭据必须被移除。"""
    import httpx

    seen: list[dict] = []

    def handler(req):
        seen.append({"url": str(req.url),
                     "authorization": req.headers.get("authorization"),
                     "cookie": req.headers.get("cookie"),
                     "api_key": req.headers.get("x-api-key")})
        if len(seen) == 1:
            return httpx.Response(302, headers={
                "location": "http://downgrade.v062.example/ok"})
        return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})

    client = _client()
    client._client = lambda pin=None: httpx.Client(transport=httpx.MockTransport(handler))
    out = client.get("https://downgrade.v062.example/start",
                     extra_headers={"Authorization": "Bearer %s" % FAKE_TOKEN,
                                    "Cookie": FAKE_COOKIE, "X-Api-Key": FAKE_KEY})
    assert len(seen) == 2 and out.ok
    assert seen[0]["authorization"] == "Bearer %s" % FAKE_TOKEN      # 首跳保留
    assert seen[1]["authorization"] is None, "降级跳泄漏了 Authorization"
    assert seen[1]["cookie"] is None
    assert seen[1]["api_key"] is None
    assert "Authorization" in out.auth_headers_dropped


def test_sec01_credential_header_matcher_units():
    """判定单元：凭据类头的名字/值规则 + origin 三元组归一化。"""
    for name in ("Authorization", "Cookie", "Proxy-Authorization", "X-Api-Key", "api-key",
                 "X-Auth-Token", "X-Amz-Security-Token", "X-CSRF-Token", "X-Session-Token"):
        assert netguard.is_credential_header(name), name
    for name, value in (("Accept", "text/html"), ("User-Agent", "InformationWorkbench/0.6"),
                        ("If-None-Match", '"abc"'), ("X-Request-Id", "req-1"),
                        ("Host", "a.example")):
        assert not netguard.is_credential_header(name, value), name
    assert netguard.is_credential_header("X-Custom-Cred", "Bearer abc123")

    assert netguard.origin_of_url("https://A.example/x") == ("https", "a.example", 443)
    assert netguard.origin_of_url("http://a.example:80/x") == ("http", "a.example", 80)
    assert netguard.origin_of_url("https://a.example:443/x") == ("https", "a.example", 443)
    assert not netguard.same_origin("https://a.example/x", "http://a.example/x")
    assert not netguard.same_origin("https://a.example/x", "https://a.example:8443/x")
    assert not netguard.same_origin("https://a.example/x", "https://a.example.evil/x")

    kept, dropped = netguard.scoped_headers(
        {"Authorization": "Bearer t", "Accept": "text/html"}, auth_origin="https://a.example/x",
        request_url="https://a.example/y")
    assert dropped == [] and kept["Authorization"] == "Bearer t"


# ============================================================ AUD-SEC-02
def test_sec02_error_body_respects_max_bytes(local, dns):
    """反例转绿：404 大响应体在 max_bytes=1024 下只保留 1024 字节（原来 32768）。"""
    a, _b = local
    out = _client(max_bytes=1024).get(a.url("/err404-big", host="origin.v062.example"))
    assert out.error_type == "HTTP_404"
    assert out.bytes_received <= 1024, out.bytes_received
    assert len(out.content) == 1024
    assert out.truncated is True
    assert out.body_truncated_reason == "max_bytes"


def test_sec02_error_body_stream_is_bounded(dns):
    """错误体读取必须**限量消费**：32768 字节的流只能被读到上限附近。"""
    import httpx

    class _Stream(httpx.SyncByteStream):
        consumed = 0

        def __iter__(self):
            for _ in range(64):
                _Stream.consumed += 512
                yield b"x" * 512

    client = _client(max_bytes=1024)
    client._client = lambda pin=None: httpx.Client(
        transport=httpx.MockTransport(lambda req: httpx.Response(404, stream=_Stream())))
    out = client.get("http://origin.v062.example/error")
    assert len(out.content) == 1024
    assert _Stream.consumed <= 2 * 1024, "错误路径仍在把流读完：%d" % _Stream.consumed


def test_sec02_slow_error_stream_respects_total_deadline(local, dns):
    """反例转绿：500 慢速吐字节（40×0.1s=4.0s）必须在 1.0s deadline 附近中断。"""
    a, _b = local
    t0 = time.monotonic()
    out = _client(max_bytes=1024, total_deadline_s=1.0).get(
        a.url("/slow500", host="origin.v062.example"))
    elapsed = time.monotonic() - t0
    assert out.error_type == "HTTP_500"
    assert out.reason_code == "TIMEOUT_TOTAL", out.error_message
    assert out.truncated is True
    assert elapsed < 2.5, "错误路径耗时 %.2fs，仍被慢速流拖过 deadline" % elapsed


def test_sec02_gzip_bomb_output_is_bounded(local, dns):
    """压缩响应：8 MiB 解压输出在 max_bytes=4096 下只能产出 4096 字节，原始字节也不放大。"""
    a, _b = local
    out = _client(max_bytes=4096).get(a.url("/gzip-big", host="origin.v062.example"))
    assert out.ok, out.error_message
    assert out.content_encoding == "gzip"
    assert out.content == b"0" * 4096
    assert out.bytes_received == 4096
    assert out.truncated is True
    assert out.raw_bytes < 64 * 1024, "压缩流本身也不应被无限消费：%d" % out.raw_bytes


def test_sec02_robots_uses_the_same_bounded_reader(local, dns):
    """robots 路径共用同一个读取器：1 MiB robots.txt 只保留 512 KiB。"""
    a, _b = local
    code, text = _client().get_text_probe(a.url("/robots-big.txt", host="origin.v062.example"))
    assert code == 200
    assert 0 < len(text or "") <= 512 * 1024
    assert fetch_mod.BODY_READER == "netguard.read_bounded"


def test_sec02_success_full_body_is_not_truncated(local, dns):
    """相邻正例不回归：正常 200 的完整响应体照常读入，不误判截断。"""
    a, _b = local
    out = _client(max_bytes=1024 * 1024).get(a.url("/big", host="origin.v062.example"))
    assert out.ok and out.content == b"b" * 5000
    assert out.truncated is False
    assert out.bytes_received == 5000


def test_sec02_read_bounded_units():
    """读取器单元：未知编码不假装解压、raw deflate 能解、deadline 可打断。"""

    class _Resp:
        def __init__(self, chunks, headers):
            self.headers = headers
            self._chunks = list(chunks)

        def iter_raw(self, chunk_size=None):
            for c in self._chunks:
                yield c

    # 1) 未知编码（br）：按不透明字节处理，仍受上限约束并留痕
    r = netguard.read_bounded(_Resp([b"y" * 500], {"content-encoding": "br"}), max_bytes=100)
    assert r.body == b"y" * 100 and r.truncated and r.encoding_unsupported

    # 2) raw deflate（无 zlib 头）：必须能解出来，而不是直接失败
    co = zlib.compressobj(9, zlib.DEFLATED, -zlib.MAX_WBITS)
    raw = co.compress(b"deflate-ok" * 100) + co.flush()
    r = netguard.read_bounded(_Resp([raw], {"content-encoding": "deflate"}), max_bytes=4096)
    assert r.body == b"deflate-ok" * 100 and r.decode_error is None

    # 3) deadline：时钟越过后立刻停（不再消费后续分块）
    ticks = iter([0.0, 0.0, 5.0, 10.0, 15.0])

    def clock():
        return next(ticks, 99.0)

    r = netguard.read_bounded(_Resp([b"a", b"b", b"c", b"d"], {}), max_bytes=1000,
                              deadline_at=1.0, clock=clock)
    assert r.deadline_hit is True and r.raw_bytes < 4


# ============================================================ AUD-SEC-03
def _record_render(monkeypatch) -> list[str]:
    calls: list[str] = []

    def _fake_render(url, **kw):
        calls.append(url)
        return js_render.RenderOutcome(False, error="test-instrumented renderer")

    monkeypatch.setattr(js_render, "render", _fake_render)
    monkeypatch.setattr(js_render, "playwright_available", lambda: True)
    return calls


def test_sec03_collect_honors_global_switch_zero_navigation(monkeypatch):
    """反例转绿：全局 false + 局部 enabled=true 时，collect 路径**零导航**。"""
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "false")
    calls = _record_render(monkeypatch)
    ctx = AdapterContext(source_id="v062", endpoint_url="http://127.0.0.1/private",
                         config={"enabled": True}, http=None, budget=RequestBudget(3))
    res = js_render.ADAPTER.collect(ctx)
    assert calls == [], "全局关闭时仍把私网 URL 交给渲染器：%s" % calls
    assert res.ok is False
    assert res.reason_code == "JS_RENDER_DISABLED"
    assert res.raw["js_render"]["navigations"] == 0
    assert res.raw["js_render"]["routed"] is False
    assert any(i["code"] == "JS_RENDER_DISABLED" for i in res.issues)


def test_sec03_renderer_itself_refuses_when_disabled(monkeypatch):
    """门禁下沉：直接调用 `render()` 也必须零导航（不依赖 probe/适配器）。"""
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "false")
    monkeypatch.setattr(js_render, "playwright_available", lambda: True)
    launched: list[str] = []
    monkeypatch.setattr(js_render, "_launch_and_render",
                        lambda url, **kw: (launched.append(url) or js_render.RenderOutcome(
                            True, html="<html></html>")))
    out = js_render.render("http://127.0.0.1/private")
    assert out.ok is False
    assert out.reason_code == "JS_RENDER_DISABLED"
    assert out.navigations == 0
    assert launched == [], "全局关闭时仍然启动了浏览器：%s" % launched


def test_sec03_private_main_document_blocked_before_navigation(monkeypatch, local, dns):
    """主文档 SSRF：私网主机在**导航之前**被拒绝（零导航）。"""
    a, _b = local
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "true")
    monkeypatch.setattr(js_render, "playwright_available", lambda: True)
    launched: list[str] = []
    monkeypatch.setattr(js_render, "_launch_and_render",
                        lambda url, **kw: (launched.append(url) or js_render.RenderOutcome(
                            True, html="<html></html>")))
    out = js_render.render("http://internal.v062.example:%d/page.html" % a.port)
    assert out.ok is False
    assert out.reason_code == "JS_RENDER_SSRF_BLOCKED"
    assert out.navigations == 0 and launched == []

    ctx = AdapterContext(source_id="v062", endpoint_url="http://internal.v062.example:%d/x"
                         % a.port, config={"enabled": True}, http=None, budget=RequestBudget(2))
    res = js_render.ADAPTER.collect(ctx)
    assert res.ok is False
    assert res.reason_code == "JS_RENDER_SSRF_BLOCKED"
    assert launched == []


def test_sec03_route_decision_blocks_disguised_subresources(local, dns):
    """守卫判定：伪装子资源（file:/data:/blob:/私网/跨源）全部 abort，同源放行并留钉扎证据。"""
    a, b = local
    origin = a.url("", host="origin.v062.example").rstrip("/")
    budget = guards.SubrequestBudget(limit=3)

    cases = [
        ("file:///etc/passwd", guards.REASON_SCHEME),
        ("data:text/html,<h1>x</h1>", guards.REASON_SCHEME),
        ("blob:http://origin.v062.example/1", guards.REASON_SCHEME),
        ("ftp://origin.v062.example/f", guards.REASON_SCHEME),
        (b.url("/pixel.png", host="other.v062.example"), guards.REASON_NOT_SAME_ORIGIN),
    ]
    for url, reason in cases:
        dec = js_render.route_decision(url, allowed_origin=origin, budget=budget)
        assert dec["action"] == guards.ACTION_ABORT and dec["reason"] == reason, dec

    # 已在白名单内的主机，但解析到内网 IP → SSRF 拒绝（不放过"白名单 + 私网"组合）
    dec = js_render.route_decision("http://internal.v062.example/pixel.png",
                                   allowed_origin=origin, budget=budget,
                                   allowed_hosts=("internal.v062.example",))
    assert dec["action"] == guards.ACTION_ABORT and dec["reason"] == guards.REASON_SSRF, dec

    # 同源：放行 + 记录校验时解析出的 IP
    ok = js_render.route_decision(origin + "/pixel.png", allowed_origin=origin, budget=budget)
    assert ok["action"] == guards.ACTION_ALLOW and ok["pinned_ip"] == "127.0.0.1", ok

    # 子请求预算：新预算 3 次用完后第 4 次必须 abort
    tight = guards.SubrequestBudget(limit=3)
    for i in range(3):
        assert js_render.route_decision(origin + "/s%d.png" % i, allowed_origin=origin,
                                        budget=tight)["action"] == guards.ACTION_ALLOW
    over = js_render.route_decision(origin + "/s9.png", allowed_origin=origin, budget=tight)
    assert over["action"] == guards.ACTION_ABORT and over["reason"] == guards.REASON_LIMIT


class _FakeRequest:
    def __init__(self, url: str, redirected_from: Any = None) -> None:
        self.url = url
        self.redirected_from = redirected_from


class _FakeRoute:
    def __init__(self, page: "_FakePage", request: _FakeRequest) -> None:
        self.page = page
        self.request = request

    def abort(self) -> None:
        self.page.aborted.append(self.request.url)

    def continue_(self) -> None:
        self.page.continued.append(self.request.url)


class _FakePage:
    """
    模拟 Chromium 侧的 route 事件序列（**不是真实浏览器**，见模块 docstring）。

    真实浏览器只会做两件事：对每个请求（主文档 + 重定向每一跳 + 子资源）触发一次
    route handler，并按 handler 的决定 abort/continue。这里照这个契约回放，
    用于验证"守卫是否真的接线并拦截"。
    """

    def __init__(self, html: str, *, dispatch: list[tuple[str, Any]] | None = None) -> None:
        self.html = html
        self.handlers: list[Any] = []
        self.aborted: list[str] = []
        self.continued: list[str] = []
        self.dispatch = dispatch

    def route(self, pattern: str, handler) -> None:      # noqa: ANN001
        self.handlers.append(handler)

    def goto(self, url: str, timeout: int | None = None, wait_until: str | None = None) -> None:
        for request in (self.dispatch or []):
            for handler in self.handlers:
                handler(_FakeRoute(self, request), request)

    def content(self) -> str:
        return self.html


def _install_fake_playwright(monkeypatch, page: _FakePage) -> list[dict]:
    """注入假 Playwright 模块：记录 launch 参数，返回给定 page。"""
    launches: list[dict] = []

    class _Browser:
        def new_page(self, user_agent=None):        # noqa: ANN001
            return page

        def close(self) -> None:
            return

    class _Chromium:
        def launch(self, **kw):
            launches.append(kw)
            return _Browser()

    class _Ctx:
        chromium = _Chromium()

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    mod = types.ModuleType("playwright.sync_api")
    mod.sync_playwright = lambda: _Ctx()
    pkg = types.ModuleType("playwright")
    pkg.sync_api = mod
    monkeypatch.setitem(sys.modules, "playwright", pkg)
    monkeypatch.setitem(sys.modules, "playwright.sync_api", mod)
    monkeypatch.setattr(js_render, "playwright_available", lambda: True)
    return launches


def test_sec03_guard_blocks_subresources_and_records_pin(monkeypatch, local, dns):
    """装配层：page.route 必须被装上，且伪装子资源被 abort、被拦截记录进结果。"""
    a, b = local
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "true")
    origin = a.url("", host="origin.v062.example").rstrip("/")
    page = _FakePage("<html><body>ok</body></html>", dispatch=[
        _FakeRequest(origin + "/page.html"),
        _FakeRequest(origin + "/pixel.png"),                       # 同源：放行
        _FakeRequest(b.url("/hidden.png", host="other.v062.example")),  # 跨源：拦截
        _FakeRequest("http://internal.v062.example/pixel.png"),     # 私网：拦截
        _FakeRequest("data:text/html,<h1>x</h1>"),                  # data:：拦截
        _FakeRequest("file:///etc/passwd"),                         # file:：拦截
        _FakeRequest(b.url("/hop", host="other.v062.example"),
                     redirected_from=_FakeRequest(origin + "/page.html")),  # 跨源重定向
    ])
    launches = _install_fake_playwright(monkeypatch, page)

    # 允许 internal.v062.example 作跨源白名单：它解析到 10.0.0.5，应被 SSRF 判定拦下
    out = js_render.render(origin + "/page.html",
                           allowed_hosts=("internal.v062.example",))
    assert out.ok is True, out.error
    assert out.guard_installed is True and out.guard_verified is True
    assert out.subrequests == 7
    reasons = [x["reason"] for x in out.blocked]
    assert guards.REASON_NOT_SAME_ORIGIN in reasons
    assert guards.REASON_SSRF in reasons, reasons
    assert reasons.count(guards.REASON_SCHEME) == 2
    assert out.redirect_hops == 1
    asserts_continued = [u for u in page.continued if u.endswith("/pixel.png")
                        and u.startswith(origin)]
    assert asserts_continued, "同源子资源必须被放行"
    assert launches and "host-resolver-rules" in str(launches[0].get("args")), \
        "主文档域名应尽力钉扎到已校验 IP"


def test_sec03_unverified_guard_result_is_discarded(monkeypatch, local, dns):
    """守卫没有真正被调用过（route 未生效）→ 渲染结果必须被丢弃（fail-closed）。"""
    a, _b = local
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "true")
    origin = a.url("", host="origin.v062.example").rstrip("/")
    page = _FakePage("<html><body>content that must NOT be used</body></html>",
                     dispatch=None)               # route 装上但一次都不触发
    _install_fake_playwright(monkeypatch, page)
    out = js_render.render(origin + "/page.html")
    assert out.ok is False
    assert out.reason_code == "JS_GUARD_UNVERIFIED"
    assert out.html == ""


def test_sec03_legit_render_path_still_works(monkeypatch, local, dns):
    """相邻正例不回归：全局开启 + 守卫到位时，合法渲染结果照常解析出链接。"""
    a, _b = local
    monkeypatch.setenv("IW_REGISTRY_JS_RENDER", "true")
    origin = a.url("", host="origin.v062.example").rstrip("/")
    html = ("<!doctype html><html><head><title>t</title></head><body><h1>Ranked list</h1>"
            "<ul><li><a href=\"/a1.html\">Article one</a> <time>2026-11-01</time></li>"
            "<li><a href=\"/a2.html\">Article two</a> <time>2026-11-02</time></li></ul>"
            "<p>%s</p></body></html>" % ("Long body sentence for extraction. " * 40))
    page = _FakePage(html, dispatch=[_FakeRequest(origin + "/page.html"),
                                     _FakeRequest(origin + "/pixel.png")])
    _install_fake_playwright(monkeypatch, page)

    ctx = AdapterContext(source_id="v062", endpoint_url=origin + "/page.html",
                         config={"enabled": True}, http=None, budget=RequestBudget(3))
    res = js_render.ADAPTER.collect(ctx)
    assert res.ok is True, res.error_message
    assert res.sample_count >= 2
    assert res.raw["js_guard"]["guard_verified"] is True
    assert res.raw["js_guard"]["subrequests"] == 2
    assert res.levels["sample_obtained"] is True
    assert ctx.budget.used == 1


# ============================================================ AUD-SCH-01（fetch 侧）
def test_sch01_budget_one_two_redirects_sends_single_request(local, dns):
    """反例转绿：预算=1 + 连续两次 302 → 只发出 1 次请求，返回 REQUEST_BUDGET。"""
    a, _b = local
    budget = RequestBudget(max_requests=1)
    daily = fetch_mod.DailyRequestBudget(limit=1000, persist=False)
    client = _client(budget=budget, daily=daily)
    n0 = a.hits("/")

    out = client.get(a.url("/r1", host="origin.v062.example"))

    assert a.hits("/") - n0 == 1, "预算=1 时真实请求数必须恰好 1"
    assert budget.used == 1 and daily.used == 1
    assert out.reason_code == "REQUEST_BUDGET"
    assert out.error_type == "REQUEST_BUDGET"
    assert client.stats["attempts"] == 1
    assert client.stats["budget_denied"] == 1


def test_sch01_daily_budget_counts_every_attempt(local, dns):
    """每次真实请求都计账：一次 get 内 2 次 302 = 3 次请求 → 每日预算扣 3。"""
    a, _b = local
    daily = fetch_mod.DailyRequestBudget(limit=1000, persist=False)
    client = _client(daily=daily)
    out = client.get(a.url("/r1", host="origin.v062.example"))
    assert out.ok and len(out.redirect_chain) == 2
    assert daily.used == 3
    assert client.stats["attempts"] == 3


def test_sch01_retry_attempts_are_charged(local, dns):
    """重试同样逐次计账：503,503,200 → 3 次尝试 = 3 次扣账。"""
    a, _b = local
    a.world.flaky_left = 2
    daily = fetch_mod.DailyRequestBudget(limit=1000, persist=False)
    budget = RequestBudget(max_requests=10)
    client = _client(daily=daily, budget=budget, retries=2)
    out = client.get(a.url("/flaky", host="origin.v062.example"))
    assert out.ok, out.error_message
    assert out.attempts == 3
    assert daily.used == 3 and budget.used == 3
    assert client.stats["attempts"] == 3


def test_sch01_cancel_check_stops_before_next_request(local, dns):
    """cancel_check 在第二次请求前变 True → 只发出 1 次请求，以 CANCELLED 结束。"""
    a, _b = local
    daily = fetch_mod.DailyRequestBudget(limit=1000, persist=False)
    budget = RequestBudget(max_requests=10)
    calls = {"n": 0}

    def cancel() -> bool:
        calls["n"] += 1
        return calls["n"] > 1

    client = _client(daily=daily, budget=budget, cancel_check=cancel)
    n0 = a.hits("/")
    out = client.get(a.url("/r1", host="origin.v062.example"))
    assert a.hits("/") - n0 == 1, "取消后不得再发请求"
    assert out.error_type == "CANCELLED" and out.reason_code == "CANCELLED"
    assert client.stats["attempts"] == 1
    assert daily.used == 1 and budget.used == 1
    assert calls["n"] >= 2


def test_sch01_cancel_check_before_first_request_sends_nothing(local, dns):
    """第一次检查就取消 → 一次请求都不发。"""
    a, _b = local
    client = _client(cancel_check=lambda: True)
    n0 = a.hits("/")
    out = client.get(a.url("/ok.txt", host="origin.v062.example"))
    assert a.hits("/") - n0 == 0
    assert out.reason_code == "CANCELLED"
    assert client.stats["attempts"] == 0


def test_sch01_robots_request_is_charged(local, dns):
    """robots.txt 取回也是真实请求：共享每源预算与每日预算。"""
    a, _b = local
    daily = fetch_mod.DailyRequestBudget(limit=1000, persist=False)
    budget = RequestBudget(max_requests=1)
    client = _client(daily=daily, budget=budget)
    code, text = client.get_text_probe(a.url("/robots.txt", host="origin.v062.example"))
    assert code == 200 and "User-agent" in (text or "")
    assert budget.used == 1 and daily.used == 1

    # 预算已耗尽：第二次连请求都不发
    n0 = a.hits("/robots")
    code2, text2 = client.get_text_probe(a.url("/robots.txt", host="origin.v062.example"))
    assert (code2, text2) == (None, None)
    assert a.hits("/robots") == n0
    assert client.stats["budget_denied"] >= 1


def test_sch01_budget_exhaustion_emits_no_request(local, dns):
    """预算=0：任何请求都不发出，直接 REQUEST_BUDGET（不消耗网络）。"""
    a, _b = local
    client = _client(budget=RequestBudget(max_requests=0))
    n0 = a.hits("/")
    out = client.get(a.url("/ok.txt", host="origin.v062.example"))
    assert a.hits("/") - n0 == 0
    assert out.reason_code == "REQUEST_BUDGET"
    with pytest.raises(BudgetExhausted):
        RequestBudget(max_requests=0).take(1)
