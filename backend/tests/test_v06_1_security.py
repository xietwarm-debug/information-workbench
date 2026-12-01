"""
test_v06_1_security.py —— v0.6.1 加固的离线回归（全部本地 http.server，绝不出网）

覆盖 9 项工单里可在本机证明的部分：
  1. IP 钉扎：DNS 两次解析返回不同地址时不连未校验地址；重定向逐跳重新解析+钉扎；
     SSRF 内网拒绝；钉扎后连不上 → `PINNED_CONNECT_FAILED`
  2. 整体 deadline：持续慢速吐字节的服务器不能把请求拖过 deadline → `TIMEOUT_TOTAL`
  3. MIME：白名单 + magic 交叉校验（json→html、pdf 无魔数），且 probe 层不产生两套格式结论
  4. JS 渲染：默认禁用（`JS_RENDER_DISABLED`），`route_guard()` 对 file:/data:/跨源/内网/
     子请求数上限的拦截判定
  5. 脱敏：`guards.redact*` 覆盖 final_url / headers / error_message / payload / 日志；
     写入含 `Authorization: Bearer …` 的探测记录后，DB 里搜不到明文
  6. 分批短事务：2000 条导入的 chunk 数、单事务最长耗时 + 并发写成功率与耗时
  7. 独立性口径：只把 primary 计入独立机构；索引误判 → `INDEX_AS_PUBLISHER_SUSPECT`；
     膨胀 → `INDEPENDENCE_KEY_CROWDED`
  8. 弱信号污染前置报告 `guards.assert_signal_safety()`

SSRF 与测试的关系：本文件的 `_FakeDNS` 只负责把"域名 → 地址序列"喂给**生产实现**的
`assert_safe_url` 桩（生产代码一字未改）。桩自身仍按 `fetch.is_public_ip()` 规则拒绝
非公网地址，只额外放行本机两个回环地址（127.0.0.1 / 127.0.0.2）用于本地 fixture，
这与 `tests/_v06_local_server.py` 的既有做法一致。
"""
from __future__ import annotations

import json
import os
import socket
import threading
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db import raw_connect, session_scope
from app.registry import fetch as fetch_mod
from app.registry import guards, identity, import_service, probe_service, service
from app.registry.fetch import DNSResult, UnsafeURLError

ROOT = Path(__file__).resolve().parents[2]
SEED_CSV = ROOT / "docs" / "v0.6" / "source_engineering" / "08_VALIDATED_EXPERIMENTAL_SOURCES.csv"

# 本机测试允许的"公网替身"（仍是 loopback，只在本进程桩里放行）
_LOCAL_IPS = {"127.0.0.1", "127.0.0.2"}
_SECRET = "SUPERSECRET-TOKEN-1234567890"


@pytest.fixture(scope="module", autouse=True)
def isolated_security_db(db, tmp_path_factory):
    """Security cases must run alone and cannot inherit another module's data."""
    from sqlalchemy.orm import sessionmaker
    from app import db as db_module
    from app.config import settings
    from app.internal import schema
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "db_path", tmp_path_factory.mktemp("security_module") / "security.db")
        engine = db_module._make_engine()
        patch.setattr(db_module, "engine", engine)
        patch.setattr(db_module, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
        patch.setattr(schema, "engine", engine)
        schema.create_all()
        schema.ensure_defaults()
        try:
            yield
        finally:
            engine.dispose()


# ============================================================ 本地 fixture 服务器
class _World:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict] = []

    def log(self, path: str, host: str, status: int) -> None:
        with self.lock:
            self.requests.append({"path": path, "host": host, "status": status,
                                  "t": time.time()})

    def count(self, prefix: str = "") -> int:
        with self.lock:
            return sum(1 for r in self.requests if r["path"].startswith(prefix))

    def hosts(self) -> list[str]:
        with self.lock:
            return [r["host"] for r in self.requests]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IW-V061Fixture/1.0"
    sys_version = ""
    world: _World = None        # type: ignore[assignment]

    def log_message(self, fmt, *args):  # noqa: ANN001,D102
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
            except OSError:      # BrokenPipe / ConnectionReset / ConnectionAborted
                pass

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?")[0]
        host = self.headers.get("Host") or ""
        w = self.world
        w.log(path, host, 200)
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n",
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/ok.txt":
            self._send(200, ("host=%s path=%s" % (host, path)).encode(),
                       {"Content-Type": "text/plain; charset=utf-8"})
            return
        if path == "/redirect":
            to = self.path.partition("to=")[2] or "/ok.txt"
            w.log(path, host, 302)
            self._send(302, b"", {"Location": to})
            return
        if path == "/drip":
            # 持续慢速吐字节：每 0.15s 一个字节，30 字节封顶（≈4.5s）
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            try:
                for _ in range(30):
                    self.wfile.write(b"1\r\na\r\n")
                    self.wfile.flush()
                    time.sleep(0.15)
                self.wfile.write(b"0\r\n\r\n")
            except OSError:      # 客户端按 deadline 主动断开是预期行为，不是测试失败
                return
            return
        if path == "/json-as-html":
            self._send(200, b"<!doctype html><html><body>not json at all</body></html>",
                       {"Content-Type": "application/json; charset=utf-8"})
            return
        if path == "/pdf-no-magic":
            self._send(200, b"this is definitely not a pdf", {"Content-Type": "application/pdf"})
            return
        if path == "/real.pdf":
            self._send(200, b"%PDF-1.4\n%fake body\n", {"Content-Type": "application/pdf"})
            return
        if path == "/flash":
            self._send(200, b"FWS", {"Content-Type": "application/x-shockwave-flash"})
            return
        self._send(404, b"not found", {"Content-Type": "text/plain"})


class _FastHTTPD(ThreadingHTTPServer):
    """跳过 server_bind 里的 getfqdn 反查（Windows 上会额外阻塞数百毫秒）。"""

    def handle_error(self, request, client_address) -> None:
        """连接被对端中断（deadline 用例主动断开）不是测试失败，静默忽略 OSError。"""
        import sys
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

    def url(self, path: str) -> str:
        return "http://%s:%d%s" % (self.ip, self.port, path)

    def hits(self, prefix: str = "") -> int:
        return self.world.count(prefix)


class _FakeDNS:
    """
    测试用 DNS：域名 → 地址序列。第 n 次解析返回第 n 个地址（用尽后停在最后一个）。

    只替换 `fetch.assert_safe_url`（生产代码不变）：它照旧做协议/主机检查与
    "非公网地址拒绝"，仅额外允许 `_LOCAL_IPS` 里的 loopback fixture 地址通过。
    记录每次解析调用，从而可以断言"一次取回只解析一次"（TOCTOU 窗口关闭）。
    """

    def __init__(self) -> None:
        self.table: dict[str, list[str]] = {}
        self.calls: list[str] = []

    def add(self, host: str, *addresses: str) -> None:
        self.table[host] = list(addresses)

    def calls_for(self, host: str) -> int:
        return self.calls.count(host)

    def new_request(self) -> None:
        """
        标记"新的一次取回"：清空调用计数，让 rebinding 剧本从第一个答案重新开始。

        为什么测试需要它：生产语义是**每次取回**重新解析一次（第一答案 = 校验目标、
        第二答案 = 攻击者）。同一用例里连发多个请求时必须显式归零，否则第二个请求会
        拿到"攻击者答案"——那是对**下一次取回**的正确行为，不是本次取回被改指。
        """
        self.calls.clear()

    def __call__(self, url: str) -> DNSResult:
        host = fetch_mod.check_scheme(url)          # 生产实现：协议/单标签/内部后缀
        self.calls.append(host)
        answers = self.table.get(host)
        if not answers:
            raise UnsafeURLError("dns resolution failed for %s" % host)
        n = max(0, self.calls_for(host) - 1)
        ip = answers[min(n, len(answers) - 1)]
        if ip not in _LOCAL_IPS and not fetch_mod.is_public_ip(ip):
            raise UnsafeURLError("host %s resolves to non-public address(es): %s" % (host, ip))
        return DNSResult(host=host, ok=True, addresses=[ip], elapsed_ms=0)


@pytest.fixture(scope="module")
def local():
    """两个本地服务器：A=127.0.0.1（被校验方）B=127.0.0.2（攻击者/第二跳）。"""
    a = _Server("127.0.0.1").start()
    b = _Server("127.0.0.2").start()
    real_assert = fetch_mod.assert_safe_url
    try:
        yield a, b
    finally:
        fetch_mod.assert_safe_url = real_assert
        a.stop()
        b.stop()


@pytest.fixture()
def dns(local, monkeypatch):
    """按用例注入 DNS 表；用例结束自动还原 `fetch.assert_safe_url` 与 probe 的解析函数。"""
    fake = _FakeDNS()
    monkeypatch.setattr(fetch_mod, "assert_safe_url", fake)
    fake.add("feed.rebind.example", "127.0.0.1", "127.0.0.2")
    fake.add("hop2.rebind.example", "127.0.0.2", "127.0.0.1")
    # 稳定域名：probe 一次会打多次（robots/入口/详情），rebinding 剧本必须显式归零，
    # 否则第二个请求就会拿到"攻击者答案"（那是下一次取回的正确行为，会干扰断言）。
    fake.add("stable.rebind.example", "127.0.0.1")
    fake.add("internal.rebind.example", "10.0.0.5")
    fake.add("metadata.rebind.example", "169.254.169.254")
    fake.add("dead.rebind.example", "127.0.0.2")

    def _resolve(host: str, timeout: float | None = None) -> DNSResult:
        """probe 的 L1 直接调 `resolve_host()`，这里让它与上面同一张 DNS 表。"""
        answers = fake.table.get((host or "").lower())
        if not answers:
            return DNSResult(host=host, ok=False, error="nxdomain(fixture)")
        return DNSResult(host=host, ok=True, addresses=[answers[0]], elapsed_ms=0)

    monkeypatch.setattr(probe_service, "resolve_host", _resolve)
    return fake


def _client(**kw) -> fetch_mod.HttpClient:
    kw.setdefault("sleep", False)
    kw.setdefault("retries", 0)
    kw.setdefault("min_interval", 0.0)
    return fetch_mod.HttpClient(**kw)


# ============================================================ 1. IP 钉扎
def test_resolve_pinning_never_connects_to_unvalidated_ip(local, dns):
    """
    DNS 在两次解析之间换地址（rebinding）时，必须只连**校验时那个 IP**。

    `feed.rebind.example` 的第二次解析结果就是攻击者地址 127.0.0.2（server B），
    但钉扎后 httpx 根本不会再去解析：连接目标就是校验得到的 127.0.0.1。
    """
    a, b = local
    before_b = b.hits()
    out = _client().get("http://feed.rebind.example:%d/ok.txt" % a.port)

    assert out.ok, out.error_message
    assert out.pinned_ip == "127.0.0.1"
    assert out.resolved_ips == ["127.0.0.1"]
    assert dns.calls_for("feed.rebind.example") == 1, "一次取回只允许解析一次（否则就是 TOCTOU）"
    assert dns.table["feed.rebind.example"][1] == "127.0.0.2", "反事实：第二次解析就是攻击者"
    assert b.hits() == before_b, "攻击者地址一次都不许被连接"
    assert "host=feed.rebind.example:%d" % a.port in out.content.decode(), "Host 头必须保留域名"


def test_ipv6_and_host_header_shape():
    """`pin_url()` 的 IPv4/IPv6 字面量与 Host 头构造（纯函数，不联网）。"""
    real = fetch_mod.assert_safe_url
    try:
        fetch_mod.assert_safe_url = lambda url: DNSResult(
            host="v6.example", ok=True, addresses=["2001:4860:4860::8888"])
        pin6 = fetch_mod.pin_url("https://v6.example:8443/path?q=1")
        assert pin6.ip == "2001:4860:4860::8888"
        assert pin6.request_url == "https://[2001:4860:4860::8888]:8443/path?q=1"
        assert pin6.host_header == "v6.example:8443"
        assert pin6.sni == "v6.example", "https 必须带 SNI（证书仍按域名校验）"

        fetch_mod.assert_safe_url = lambda url: DNSResult(
            host="dual.example", ok=True, addresses=["2001:db8::1", "93.184.216.34"])
        pin4 = fetch_mod.pin_url("http://dual.example/x")
        assert pin4.ip == "93.184.216.34", "A/AAAA 并存时默认 IPv4 优先"
        assert pin4.request_url == "http://93.184.216.34/x"
        assert pin4.sni is None
    finally:
        fetch_mod.assert_safe_url = real


def test_redirect_chain_repins_each_hop(local, dns):
    """重定向逐跳重新解析+钉扎：第二跳真的连到**第二跳自己的**地址。"""
    a, b = local
    before_b = b.hits()
    out = _client().get(
        "http://feed.rebind.example:%d/redirect?to=http://hop2.rebind.example:%d/ok.txt"
        % (a.port, b.port))
    assert out.ok, out.error_message
    assert len(out.redirect_chain) == 1
    assert out.pinned_ip == "127.0.0.2", "最后一段应钉在第二跳解析出的地址"
    assert out.final_url == "http://hop2.rebind.example:%d/ok.txt" % b.port, "final_url 记逻辑 URL"
    assert b.hits() > before_b
    assert any("hop2.rebind.example" in h for h in b.world.hosts())
    assert dns.calls_for("hop2.rebind.example") == 1, "第二跳也只解析一次"


def test_redirect_to_internal_address_is_blocked_before_connecting(local, dns):
    """重定向到内网/元数据地址：第二跳**不发请求**就拒绝。"""
    a, b = local
    for target in ("http://internal.rebind.example/ok.txt",
                   "http://metadata.rebind.example/latest/meta-data/"):
        dns.new_request()
        before_b = b.hits()
        out = _client().get("http://feed.rebind.example:%d/redirect?to=%s" % (a.port, target))
        assert out.error_type == "SSRF_BLOCKED_REDIRECT", (target, out.error_type)
        assert out.reason_code == "BLOCKED"
        assert b.hits() == before_b, "被拒的重定向不得发出第二跳请求"
        assert out.redirect_chain and out.redirect_chain[-1]["to"] == target


def test_pinned_connect_failed_reason_code(dns):
    """钉扎后连不上（端口无人监听）→ 明确的 `PINNED_CONNECT_FAILED`。"""
    s = socket.socket()
    s.bind(("127.0.0.2", 0))
    port = s.getsockname()[1]
    s.close()                                   # 立刻释放：该端口必无可连服务
    out = _client().get("http://dead.rebind.example:%d/ok.txt" % port)
    assert out.ok is False
    assert out.pinned_ip == "127.0.0.2"
    assert out.reason_code == "PINNED_CONNECT_FAILED", out.error_message


# ============================================================ 2. 整体 deadline
def test_total_deadline_stops_slow_drip(local, dns):
    """持续慢速吐字节的服务器：请求必须在 deadline 附近结束，而不是被读完（≈4.5s）。"""
    a, _b = local
    client = _client(total_deadline_s=1.5, timeout=(2.0, 30.0))
    t0 = time.monotonic()
    out = client.get("http://feed.rebind.example:%d/drip" % a.port)
    elapsed = time.monotonic() - t0
    assert out.ok is False
    assert out.reason_code == "TIMEOUT_TOTAL", out.error_message
    assert out.error_type == "TIMEOUT"
    assert elapsed < 4.0, "整体耗时 %.2fs 必须远小于把 30 字节读完的 4.5s" % elapsed
    assert out.truncated is True
    assert out.total_ms <= 4000


def test_total_deadline_default_is_thirty_seconds():
    assert guards.total_deadline_s() == 30.0
    assert _client().total_deadline_s == 30.0
    assert fetch_mod.HttpClient(total_deadline_s=2.0).total_deadline_s == 2.0


# ============================================================ 3. MIME
def test_mime_json_declared_but_html_body(local, dns):
    a, _b = local
    dns.new_request()
    out = _client().get("http://feed.rebind.example:%d/json-as-html" % a.port)
    assert out.ok is True, "非严格模式仍可读（留痕而不是硬失败）"
    assert out.mime_issue == "MIME_MISMATCH"
    assert out.mime["declared"] == "application/json"
    assert out.mime_ok is False
    assert "magic=html" in " ".join(out.mime["evidence"])


def test_mime_pdf_without_magic_bytes(local, dns):
    a, _b = local
    dns.new_request()
    bad = _client().get("http://feed.rebind.example:%d/pdf-no-magic" % a.port)
    assert bad.mime_issue == "MIME_MAGIC_MISMATCH", bad.mime
    dns.new_request()
    good = _client().get("http://feed.rebind.example:%d/real.pdf" % a.port)
    assert good.mime_ok is True and good.mime_issue is None, good.mime


def test_mime_allowlist_and_strict_mode(local, dns, monkeypatch):
    a, _b = local
    dns.new_request()
    flash = _client().get("http://feed.rebind.example:%d/flash" % a.port)
    assert flash.mime_issue == "MIME_NOT_ALLOWED"
    assert flash.ok is True, "白名单未命中默认只留痕，不改变传输层结论"

    monkeypatch.setenv("IW_REGISTRY_MIME_STRICT", "true")
    dns.new_request()
    strict = _client().get("http://feed.rebind.example:%d/json-as-html" % a.port)
    assert strict.ok is False
    assert strict.reason_code == "MIME_MISMATCH"
    assert strict.error_type == "PARSE"
    assert strict.content, "证据必须保留（否则无法复核）"


def test_probe_keeps_single_format_conclusion(local, dns, v061_sources):
    """probe 层：MIME 不匹配只留痕，不产生第二套矛盾的格式结论。"""
    a, _b = local
    sid = v061_sources(endpoint="http://stable.rebind.example:%d/json-as-html" % a.port,
                       kind="json_api", org_key="mime", source_suffix="mime")
    res = probe_service.probe_source(sid, force=True)
    rec = res["result"]
    assert rec["mime_mismatch"] is True
    assert rec["mime"]["declared"] == "application/json"
    # 格式结论只有一个来源（sniff_format），mime 检查只做比对
    assert rec["observed_format"] == "html"
    assert rec["mime"]["sniffed_format"] == "html"
    assert rec["levels"]["sample_parsed"] is False, "声明与内容不符时不得声称已解析"
    assert "MIME_MISMATCH" in {i["code"] for i in rec["issues"]}


# ============================================================ 4. JS 渲染
def test_js_render_is_disabled_by_default():
    assert guards.js_render_enabled() is False
    assert os.environ.get("IW_REGISTRY_JS_RENDER") in (None, "false")


def test_probe_refuses_js_render_when_disabled(local, dns, v061_sources):
    a, _b = local
    sid = v061_sources(endpoint="http://stable.rebind.example:%d/ok.txt" % a.port,
                       kind="js_render", org_key="jsr", source_suffix="jsr")
    before = a.hits("/ok.txt")
    res = probe_service.probe_source(sid, force=True)
    rec = res["result"]
    assert rec["reason_code"] == "JS_RENDER_DISABLED"
    assert rec["js_render"]["enabled"] is False
    assert rec["failure"]["stage"] == "policy"
    assert a.hits("/ok.txt") == before, "禁用时不得取目标页面（不渲染也不假装渲染）"
    assert any(i["code"] == "JS_RENDER_DISABLED" for i in rec["issues"])


def test_route_guard_blocks_dangerous_subrequests(local, dns):
    """启用渲染前必须具备的子请求守卫（route_guard 不依赖 Playwright 是否安装）。"""
    a, b = local
    origin = "http://feed.rebind.example:%d" % a.port
    budget = guards.SubrequestBudget(limit=2)

    for bad in ("file:///etc/passwd", "data:text/html,<h1>x</h1>", "blob:http://x/1",
                "ftp://feed.rebind.example/f"):
        d = guards.route_guard(bad, allowed_origin=origin, budget=budget)
        assert d["action"] == "abort" and d["reason"] == guards.REASON_SCHEME, bad

    cross = guards.route_guard("http://hop2.rebind.example:%d/x" % b.port,
                               allowed_origin=origin, budget=budget)
    assert cross["reason"] == guards.REASON_NOT_SAME_ORIGIN

    same = guards.route_guard("%s/ok.txt" % origin, allowed_origin=origin, budget=budget)
    assert same["action"] == "allow", same
    assert budget.used == 1

    assert guards.route_guard("%s/ok.txt?2" % origin, allowed_origin=origin,
                              budget=budget)["action"] == "allow"
    over = guards.route_guard("%s/ok.txt?3" % origin, allowed_origin=origin, budget=budget)
    assert over["action"] == "abort" and over["reason"] == guards.REASON_LIMIT

    ssrf = guards.route_guard("http://internal.rebind.example/ok.txt",
                              allowed_origin=origin,
                              allowed_hosts=["internal.rebind.example"],
                              budget=guards.SubrequestBudget(9))
    assert ssrf["action"] == "abort" and ssrf["reason"] == guards.REASON_SSRF


# ============================================================ 5. 脱敏
def test_redact_covers_url_headers_text_and_objects():
    url = "https://api.example.com/v1?api_key=%s&page=2" % _SECRET
    assert _SECRET not in guards.redact_url(url)
    assert "page=2" in guards.redact_url(url)

    headers = guards.redact_headers({"Authorization": "Bearer %s" % _SECRET,
                                     "Cookie": "sid=%s" % _SECRET,
                                     "X-Api-Key": _SECRET, "Content-Type": "text/html"})
    assert all(_SECRET not in v for v in headers.values())
    assert headers["content-type"] == "text/html"

    blob = ("trace: Authorization: Bearer %s at https://x.example/a?token=%s"
            % (_SECRET, _SECRET))
    assert _SECRET not in guards.redact(blob)

    obj = guards.redact_obj({"final_url": "https://x.example/a?access_token=%s" % _SECRET,
                             "headers": {"authorization": "Bearer %s" % _SECRET},
                             "error_message": "Bearer %s rejected" % _SECRET,
                             "nested": [{"cookie": "a=%s" % _SECRET}]})
    assert _SECRET not in json.dumps(obj)


def test_probe_record_secret_is_unsearchable_in_db(local, dns, v061_sources):
    """写入含 `Authorization: Bearer xxx` 的探测记录后，库里（全列扫描）搜不到 xxx。"""
    a, _b = local
    sid = v061_sources(endpoint="http://stable.rebind.example:%d/ok.txt" % a.port,
                       kind="html_detail", org_key="secret", source_suffix="secret")
    record = {
        "probe_id": identity.make_id("probe", "v061-secret"),
        "source_id": sid,
        "tested_at": service.iso_z(datetime.now(timezone.utc)),
        "http_status": 200,
        "final_url": "https://api.example.com/v1?api_key=%s" % _SECRET,
        "headers": {"authorization": "Bearer %s" % _SECRET,
                    "cookie": "sid=%s" % _SECRET,
                    "content-type": "text/html"},
        "error_message": "upstream rejected Bearer %s" % _SECRET,
        "failure": {"stage": "http", "reason": "AUTH_REQUIRED",
                    "detail": "Authorization: Bearer %s" % _SECRET},
        "levels": {"endpoint_reachable": True},
    }
    issues = [{"code": "AUTH_REQUIRED", "severity": "warning", "field": "endpoint",
               "message": "Bearer %s rejected" % _SECRET}]
    run_id = probe_service.persist_probe(sid, record, issues, run_kind="manual")
    assert run_id

    con = raw_connect()
    try:
        for table, column in (("probe_runs", "final_url"), ("probe_runs", "record"),
                              ("probe_runs", "failure_detail"),
                              ("probe_issues", "message"), ("probe_issues", "evidence_ref")):
            rows = con.execute('SELECT "%s" FROM %s' % (column, table)).fetchall()
            for (value,) in rows:
                assert _SECRET not in str(value), "%s.%s 泄漏了凭据" % (table, column)
        dump = con.execute("SELECT group_concat(record) FROM probe_runs").fetchone()[0]
        assert _SECRET not in str(dump)
    finally:
        con.close()
    assert _SECRET not in guards.redact("GET %s -> 401" % record["final_url"])


def test_import_payload_redacts_real_secret_and_blocks_commit():
    """真实凭据出现在导入文件里 → error（commit 拒绝）+ payload 已脱敏。"""
    real_key = "a1b2c3d4e5f6g7h8i9j0KLMNOP"
    rec = {
        "source_id": identity.make_id("source", "v061-secret-import"),
        "organization_id": identity.make_id("organization", "v061-secret-import"),
        "publisher_id": identity.make_id("publisher", "v061-secret-import"),
        "organization_name": "Secret Org", "publisher_name": "Secret Pub",
        "display_name": "Secret source", "endpoint_kind": "json_api",
        "endpoint": "https://api.secret.v061.example/items?api_key=%s" % real_key,
        "access_mode": "open", "status": "candidate", "publisher_role": "primary",
        "independence_key": identity.make_id("organization", "v061-secret-import"),
        "evidence": ["https://api.secret.v061.example/"],
    }
    with session_scope() as s:
        out = import_service.run_dry_run(s, content=json.dumps({"sources": [rec]}),
                                        fmt="json", mode="merge")
        batch_ref = out["batch_id"]
        assert "SECRET_IN_ENDPOINT" in {i["code"] for i in out["issues"]}
        batch = import_service.resolve_batch(s, batch_ref)
        assert real_key not in json.dumps(batch.payload), "payload 里不得留明文凭据"
        with pytest.raises(import_service.ImportError_) as exc:
            import_service.commit_batch(s, batch_ref)
        assert exc.value.code == "IMPORT_SCHEMA_ERROR"
    with session_scope() as s:
        s.execute(text("DELETE FROM import_batches WHERE batch_id=:b"), {"b": batch_ref})


# ============================================================ 6. 分批短事务
def _bulk_records(n: int, prefix: str) -> list[dict]:
    """按 08 交付物的列结构合成 n 条合法的源记录（id 用身份原语复算，清理时可重建）。"""
    tmpl = import_service.load_records(SEED_CSV.read_text(encoding="utf-8-sig"), "csv")[0]
    recs = []
    for i in range(n):
        k = "%s%05d" % (prefix, i)
        r = dict(tmpl)
        r.update({
            "source_id": identity.make_id("source", k),
            "organization_id": identity.make_id("organization", k),
            "publisher_id": identity.make_id("publisher", k),
            "channel_id": identity.make_id("channel", k),
            "source_group_id": identity.make_id("group", k),
            "independence_key": identity.make_id("organization", k),
            "organization_name": "Org %s" % k, "publisher_name": "Pub %s" % k,
            "display_name": "Source %s" % k,
            "endpoint": "https://%s.v061.example/feed.xml" % k,
            "status": "candidate",
            "evidence": ["https://%s.v061.example/" % k],
        })
        r.pop("probe", None)
        r.pop("verification", None)
        recs.append(r)
    return recs


def test_chunked_commit_keeps_write_lock_short_and_allows_concurrent_writer():
    """2000 条导入：10 个分片、单事务最长耗时受控；另一线程同时写库成功率 100%。"""
    recs = _bulk_records(2000, "v061bulk")
    with session_scope() as s:
        dry = import_service.run_dry_run(s, content=json.dumps({"sources": recs}),
                                        fmt="json", mode="merge")
        batch_ref = dry["batch_id"]
    assert dry["summary"]["valid"] == 2000
    assert dry["summary"]["errors"] == 0

    stop = threading.Event()
    stats = {"ok": 0, "fail": 0, "max_ms": 0, "errors": []}

    def writer() -> None:                       # 独立原始连接（等价于采集/复核线程）
        con = raw_connect()
        try:
            i = 0
            while not stop.is_set():
                t0 = time.monotonic()
                try:
                    con.execute(
                        "INSERT INTO import_batches(batch_id,mode,source_kind,input_ref,"
                        "status,started_at) VALUES(?,?,?,?,?,datetime('now'))",
                        (identity.make_id("import", "v061w", str(i)), "dry_run", "json",
                         "concurrent-writer", "dry_run"))
                    con.commit()
                    stats["ok"] += 1
                except Exception as exc:        # noqa: BLE001
                    stats["fail"] += 1
                    stats["errors"].append("%s: %s" % (type(exc).__name__, str(exc)[:80]))
                stats["max_ms"] = max(stats["max_ms"], int((time.monotonic() - t0) * 1000))
                i += 1
                time.sleep(0.02)
        finally:
            con.close()

    th = threading.Thread(target=writer, daemon=True)
    th.start()
    t0 = time.monotonic()
    try:
        with session_scope() as s:
            res = import_service.commit_batch(s, batch_ref, enqueue_reviews=False)
        commit_ms = int((time.monotonic() - t0) * 1000)
    finally:
        stop.set()
        th.join(timeout=10)

    print("\n[v0.6.1] 2000 条导入：commit=%dms chunks=%d max_chunk_ms=%d；"
          "并发写 ok=%d fail=%d max_wait=%dms"
          % (commit_ms, res["chunks"], res["max_chunk_ms"], stats["ok"], stats["fail"],
             stats["max_ms"]))
    assert res["status"] == "committed"
    assert res["created"] == 2000
    assert res["chunks"] == 10 and res["chunk_size"] == 200
    assert res["max_chunk_ms"] < 2000, "单个分片事务不得长时间持写锁"
    assert stats["fail"] == 0, stats["errors"][:3]
    assert stats["ok"] >= 3, "并发写者必须真的写成过（否则测试没有证明力）"
    assert stats["max_ms"] < 2000, "并发写单次等待必须收敛到一个分片量级（实测 ~0.4-0.8s）"

    with session_scope() as s:
        row = import_service.resolve_batch(s, batch_ref)
        progress = (row.diff_summary or {}).get("commit_progress") or {}
        assert progress["done"] == 2000 and progress["chunks"] == 10

    # 清理（不留痕到其它测试文件的计数断言里）
    _cleanup_bulk(2000, "v061bulk")
    with session_scope() as s:
        s.execute(text("DELETE FROM import_batches WHERE batch_id=:b"), {"b": batch_ref})
        s.execute(text("DELETE FROM import_batches WHERE input_ref='concurrent-writer'"))


def test_second_commit_is_rejected():
    """分批提交不削弱幂等/并发守卫：第二次 commit 仍是 409。"""
    recs = _bulk_records(3, "v061twice")
    with session_scope() as s:
        dry = import_service.run_dry_run(s, content=json.dumps({"sources": recs}),
                                        fmt="json", mode="merge")
        batch_ref = dry["batch_id"]
        first = import_service.commit_batch(s, batch_ref, enqueue_reviews=False)
        assert first["status"] == "committed"
        with pytest.raises(import_service.ImportError_) as exc:
            import_service.commit_batch(s, batch_ref)
        assert exc.value.code == "IMPORT_ALREADY_COMMITTED"
    _cleanup_bulk(3, "v061twice")
    with session_scope() as s:
        s.execute(text("DELETE FROM import_batches WHERE batch_id=:b"), {"b": batch_ref})


# ============================================================ 7. 独立性口径
def _review_max_id(session) -> int:
    """当前复核队列最大 id（用于"只留我这条、别影响别的用例"的精确清理）。"""
    from app.registry.models import ReviewQueueItem
    value = session.query(text("COALESCE(MAX(id), 0)")).select_from(ReviewQueueItem).scalar()
    return int(value or 0)


@pytest.fixture()
def v061_sources(db):
    """建源工厂（全部用可复算 id，测完统一清理，不污染其它文件的计数断言）。"""
    created: list[str] = []

    def _make(*, role: str = "primary", endpoint: str, independence_key: str | None = None,
              org_key: str, status: str = "probed", kind: str = "rss",
              source_suffix: str) -> str:
        sid = identity.make_id("source", "v061", source_suffix)
        oid = identity.make_id("organization", "v061", org_key)
        independence_key = independence_key or oid
        with session_scope() as s:
            org = service.ensure_organization(s, organization_id=oid,
                                              display_name="v0.6.1 %s" % org_key,
                                              endpoint=endpoint)
            from app.registry.models import RegistrySource
            row = RegistrySource(
                source_id=sid, organization_id=org.organization_id,
                publisher_key=identity.make_id("publisher", "v061", org_key),
                publisher_name="v0.6.1 pub %s" % org_key,
                independence_key=independence_key, role=role, publisher_role=role,
                display_name="v0.6.1 %s" % source_suffix,
                endpoint=endpoint, endpoint_url_key=identity.url_key(endpoint) or endpoint,
                endpoint_kind=kind, adapter="feed_default", access_mode="open",
                status=status, priority_class=10, poll_interval_minutes=60,
                enabled=True, max_items=60, request_budget_per_run=6, soft_deleted=False)
            s.add(row)
            s.flush()
            service.record_initial_status(s, sid, status)
            service.ensure_health(s, sid)
        created.append(sid)
        return sid

    yield _make

    with session_scope() as s:
        for sid in created:
            for table in ("probe_issues", "probe_runs", "source_drift_events", "source_health",
                          "source_status_history", "registry_channels", "source_group_members",
                          "review_queue"):
                try:
                    s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
                except Exception:      # noqa: BLE001 - 表/列不存在即跳过
                    pass
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        s.execute(text("DELETE FROM review_queue WHERE subject_type='group' "
                       "AND subject_id LIKE 'v061%'"))
        s.execute(text("DELETE FROM organizations WHERE organization_id LIKE 'org_%' "
                       "AND display_name LIKE 'v0.6.1 %' "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=organizations.organization_id)"))


def test_independence_summary_counts_only_primary(v061_sources):
    """`independence_summary` 只把 publisher_role='primary' 计入独立机构。"""
    v061_sources(role="primary", independence_key="v061-indep-a", org_key="indep-a",
                 endpoint="https://a.v061.example/feed.xml", source_suffix="indep-a")
    idx_sid = v061_sources(role="index", independence_key="v061-indep-idx",
                           org_key="indep-idx", endpoint="https://api.crossref.org/works",
                           source_suffix="indep-idx")
    with session_scope() as s:
        summary = service.independence_summary(s)
    # 索引角色只进 total/by_role/role_sources，不进 primary 分母
    assert summary["by_role"]["index"] >= 1
    assert summary["index_role_sources"] >= 1
    assert summary["primary_only_organization_count"] >= 1
    assert summary["primary_only_organization_count"] <= summary["organization_count"]
    assert summary["independence_threshold_source_count"] == 3
    # 已正确标成 index 的索引入口**不是**误判 suspect（误判只针对"声明 primary"的）
    assert idx_sid not in {x["source_id"] for x in summary["index_as_publisher_suspects"]}


def test_index_used_as_publisher_is_flagged(v061_sources):
    """声明 primary 但入口是书目索引库 → `INDEX_AS_PUBLISHER_SUSPECT` 复核项。"""
    sid = v061_sources(role="primary", independence_key="v061-idx-suspect",
                       org_key="idx-suspect",
                       endpoint="https://api.crossref.org/works?query=ai",
                       source_suffix="idx-suspect")
    with session_scope() as s:
        suspects = service.index_as_publisher_suspects(s)
        before = _review_max_id(s)
        assert any(x["source_id"] == sid and x["matched_index_domain"] == "crossref.org"
                   for x in suspects)
        queued = service.enqueue_independence_reviews(s)
        assert queued["index_as_publisher_suspect"] >= 1
        from app.registry.models import ReviewQueueItem
        codes = {r.reason_code for r in s.query(ReviewQueueItem).filter(
            ReviewQueueItem.subject_id == sid).all()}
        assert "INDEX_AS_PUBLISHER_SUSPECT" in codes
        # 精确清理：只删本用例新增的复核项（不依赖其它模块留下的队列状态）
        s.execute(text("DELETE FROM review_queue WHERE id > :i"), {"i": before})


def test_crowded_independence_key_is_flagged(v061_sources):
    """同一 independence_key 的源数 > 3 → `INDEPENDENCE_KEY_CROWDED` 复核项。"""
    key = "v061-indep-crowd"
    ids = [v061_sources(role="primary", independence_key=key, org_key="crowd",
                        endpoint="https://crowd%d.v061.example/feed.xml" % i,
                        source_suffix="crowd-%d" % i) for i in range(5)]
    with session_scope() as s:
        before = _review_max_id(s)
        crowded = service.independence_key_crowding(s)
        assert any(c["independence_key"] == key and c["sources"] == 5 for c in crowded)
        queued = service.enqueue_independence_reviews(s)
        assert queued["independence_key_crowded"] >= 1
        from app.registry.models import ReviewQueueItem
        rows = s.query(ReviewQueueItem).filter(ReviewQueueItem.subject_id == key).all()
        assert {r.reason_code for r in rows} == {"INDEPENDENCE_KEY_CROWDED"}
        assert all(r.subject_type == "group" for r in rows)
        s.execute(text("DELETE FROM review_queue WHERE id > :i"), {"i": before})
    assert len(ids) == 5


# ============================================================ 8. 弱信号污染前置报告
def test_assert_signal_safety_reports_inflation_risk():
    records = [
        # 同一 key + 同组 + 同域：四个入口只算 1 个独立信号
        {"source_id": "src_a1", "publisher_role": "primary", "independence_key": "grp_same",
         "organization_id": "org_same", "source_group_id": "grp_same",
         "endpoint": "https://www.agency.gov/news.rss"},
        {"source_id": "src_a2", "publisher_role": "primary", "independence_key": "grp_same",
         "organization_id": "org_same", "source_group_id": "grp_same",
         "endpoint": "https://www.agency.gov/press.rss"},
        {"source_id": "src_a3", "publisher_role": "primary", "independence_key": "grp_same",
         "organization_id": "org_same", "source_group_id": "grp_same",
         "endpoint": "https://www.agency.gov/pdf.rss"},
        {"source_id": "src_a4", "publisher_role": "primary", "independence_key": "grp_same",
         "organization_id": "org_same", "source_group_id": "grp_same",
         "endpoint": "https://www.agency.gov/api.json"},
        # 索引库被声明成 primary：必须单独拎出来
        {"source_id": "src_b1", "publisher_role": "primary", "independence_key": "grp_idx",
         "organization_id": "org_idx", "endpoint": "https://www.ncbi.nlm.nih.gov/feed"},
        # 非 primary：不计入独立性
        {"source_id": "src_c1", "publisher_role": "index", "independence_key": "grp_idx2",
         "organization_id": "org_idx2", "endpoint": "https://doaj.org/api"},
        # 真正新增的独立机构
        {"source_id": "src_d1", "publisher_role": "primary", "independence_key": "grp_new",
         "organization_id": "org_new", "endpoint": "https://new.example.org/feed.xml"},
    ]
    report = guards.assert_signal_safety(records, threshold=3)
    assert report["sources"] == 7
    assert report["eligible_primary"] == 5, "index 角色被排除，索引域判为 suspect 也排除"
    assert len(report["excluded_non_primary"]) == 1
    assert [x["source_id"] for x in report["index_as_publisher"]] == ["src_b1"]
    assert report["index_as_publisher"][0]["matched_index_domain"] == "ncbi.nlm.nih.gov"
    same = [r for r in report["by_independence_key"] if r["independence_key"] == "grp_same"][0]
    assert same["sources"] == 4 and same["crowded"] is True
    assert same["same_group"] is True and same["same_org"] is True and same["same_domain"] is True
    assert any(c["registrable_domain"] == "agency.gov" for c in report["same_domain_clusters"])
    assert report["projected_independent_keys"] == 2      # grp_same(4 源) + grp_new(1 源)
    assert report["projected_independent_gain"] == 2
    assert report["risk_level"] == "high" and report["blocking"] is True
    assert any("索引库" in r for r in report["reasons"])

    # 已有 key 传入时：增益只算"新增 key"
    again = guards.assert_signal_safety(records, threshold=3, existing_keys=["grp_same"])
    assert again["projected_independent_gain"] == 1

    # 干净的一批：低风险、不阻断
    clean = guards.assert_signal_safety(
        [{"source_id": "src_x", "publisher_role": "primary",
          "independence_key": "grp_clean", "endpoint": "https://clean.example.org/feed"}])
    assert clean["risk_level"] == "low" and clean["blocking"] is False


# ============================================================ 清理助手
def _cleanup_bulk(n: int, prefix: str) -> None:
    """按可复算 id 清理 `_bulk_records()` 造出来的行。"""
    ids = [identity.make_id("source", "%s%05d" % (prefix, i)) for i in range(n)]
    orgs = [identity.make_id("organization", "%s%05d" % (prefix, i)) for i in range(n)]
    groups = [identity.make_id("group", "%s%05d" % (prefix, i)) for i in range(n)]
    with session_scope() as s:
        for sid in ids:
            for table in ("probe_issues", "probe_runs", "source_health",
                          "source_status_history", "registry_channels", "source_group_members"):
                try:
                    s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
                except Exception:      # noqa: BLE001
                    pass
            s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        for gid in groups:
            s.execute(text("DELETE FROM source_group_members WHERE group_id=:g"), {"g": gid})
            s.execute(text("DELETE FROM source_groups WHERE group_id=:g"), {"g": gid})
        for oid in orgs:
            s.execute(text("DELETE FROM organizations WHERE organization_id=:o "
                           "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                           "WHERE organization_id=:o)"), {"o": oid})
