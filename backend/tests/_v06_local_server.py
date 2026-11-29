"""
_v06_local_server.py —— v0.6 探测/健康/调度测试用的**本地** HTTP 服务器（绝不出网）

为什么自己造服务器而不是 mock `HttpClient`：
- 只有真实的 TCP + HTTP 才能验证"304 条件请求""重定向跳转""429/503 重试""robots 判定""PDF 二进制"
  这些**协议层**行为；用 mock 等于把被测代码换成自己的假设。
- 服务器只监听 127.0.0.1（随机端口），从不对外发起连接，因此测试不依赖外网。

SSRF 与测试的关系（README 级说明）：
`registry.fetch.assert_safe_url()` 按设计拒绝 127.0.0.0/8。测试要在本地联调，必须**只在本进程内**
把该符号替换成"仅放行 127.0.0.1、其余一律按原实现拒绝"的桩（生产实现一字未改）——
这与 `research/v0.6/source_engineering/experiments/stage_f/run_local_http_benchmark.py:45-58`
的做法完全一致，且桩自身仍拒绝 169.254.169.254 / 10.x / 非 loopback 主机。

服务器提供的固定路径（含故障注入与漂移开关）：
  /robots.txt                      robots（可用 srv.set_robots("disallow") 切换成禁止）
  /feed.xml?items=N                RSS 2.0（N 条目，带 ETag / Last-Modified / 304）
  /feed-malformed.xml              截断的 XML（bozo + 无条目）
  /feed-dates.xml?dates=none       条目全部缺日期（H7 日期字段消失）
  /drift/feed.xml                  漂移开关：mode=ok → RSS(40 条)；mode=html → HTML 列表
  /json/mapped.json                声明式映射可渲染的 JSON（data.items[4]）
  /json/hal.json                   HAL 风格（_links/_embedded，无记录数组）
  /html/list.html                  列表页（8 条同域带日期链接）
  /html/article.html               详情页（长正文，供正文瀑布）
  /html/short.html                 只有导航的短页
  /sitemap.xml                     urlset
  /doc.pdf                         2 页 PDF（未压缩内容流，内置兜底可解析）
  /gone                            HTTP 404
  /forbidden                       HTTP 403
  /auth                            HTTP 401 + WWW-Authenticate
  /rate-limited                    HTTP 429 + Retry-After
  /broken                          HTTP 503
  /redirect?to=/feed.xml           HTTP 302（用于验证逐跳 SSRF 复检）
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

HOST = "127.0.0.1"


# ---------------------------------------------------------------- PDF 生成
def make_pdf(pages: list[str]) -> bytes:
    """
    生成一个**合法**的多页 PDF（未压缩内容流、Helvetica、带正确 xref 偏移）。

    刻意不用现成库：本 venv 里没有任何 PDF 库（PyMuPDF/pdfminer/pypdf 全缺），
    而测试需要一个"真 PDF"来验证适配器的能力探测与内置兜底解析器。
    """
    objects: list[bytes] = []
    n_pages = len(pages)
    font_obj = 3 + 2 * n_pages            # 字体对象编号
    kids = " ".join("%d 0 R" % (3 + 2 * i) for i in range(n_pages))
    objects.append(b"<< /Type /Catalog /Pages 2 0 R >>")            # 1
    objects.append(("<< /Type /Pages /Kids [%s] /Count %d >>"
                    % (kids, n_pages)).encode())                    # 2
    for i, text in enumerate(pages):
        page_id = 3 + 2 * i
        content_id = page_id + 1
        objects.append(("<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
                        "/Contents %d 0 R /Resources << /Font << /F1 %d 0 R >> >> >>"
                        % (content_id, font_obj)).encode())
        stream = _pdf_content_stream(text)
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
    objects.append(b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % idx + body + b"\nendobj\n"
    xref_at = len(out)
    out += b"xref\n0 %d\n" % (len(objects) + 1)
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += b"%010d 00000 n \n" % off
    out += (b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objects) + 1, xref_at))
    return bytes(out)


def _pdf_content_stream(text: str) -> bytes:
    """把文本包成 `BT /F1 12 Tf 72 712 Td (…) Tj ET`；按行拆成多次 Tj。"""
    lines = [ln for ln in (text or "").splitlines() if ln.strip()] or ["(empty)"]
    parts = ["BT /F1 12 Tf 72 712 Td"]
    for i, line in enumerate(lines[:40]):
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        if i:
            parts.append("0 -16 Td")
        parts.append("(%s) Tj" % escaped)
    parts.append("ET")
    return ("\n".join(parts)).encode("latin-1", "replace")


# ---------------------------------------------------------------- 内容
def rss_body(items: int = 40, *, dates: bool = True) -> bytes:
    base = 1_780_000_000          # 固定 epoch（2026-05-12 左右），保证 pubDate 可解析且确定性
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:dc="http://purl.org/dc/elements/1.1/">', "<channel>",
           "<title>Local Test Feed</title>",
           "<link>http://127.0.0.1/feed.xml</link>",
           "<description>deterministic local fixture</description>",
           "<language>en</language>"]
    for i in range(items):
        out.append("<item>")
        out.append("<title>Local item %d</title>" % i)
        out.append("<link>http://127.0.0.1/article/%d</link>" % i)
        out.append('<guid isPermaLink="false">urn:local:%d</guid>' % i)
        if dates:
            out.append("<pubDate>%s</pubDate>"
                       % formatdate(base + i * 3600, usegmt=True))
        out.append("<description><![CDATA[Body of local item %d. %s]]></description>"
                   % (i, "lorem ipsum " * 40))
        out.append("</item>")
    out += ["</channel>", "</rss>"]
    return "\n".join(out).encode("utf-8")


def html_list_body(links: int = 8) -> bytes:
    rows = "\n".join(
        '<li><a href="/html/article-%d.html">Local article %d</a> <time>2026-11-0%d</time></li>'
        % (i, i, 1 + i % 9) for i in range(links))
    return ("<!doctype html><html><head><meta charset='utf-8'><title>Local list</title></head>"
            "<body><h1>Latest</h1><ul>%s</ul><p>Index page footer text.</p></body></html>"
            % rows).encode("utf-8")


def html_article_body(paragraphs: int = 12) -> bytes:
    paras = "\n".join("<p>Paragraph %d: %s</p>"
                      % (i, "This is a reasonably long paragraph of local fixture text "
                            "used to exercise the extraction chain. " * 4)
                      for i in range(paragraphs))
    return ("<!doctype html><html><head><meta charset='utf-8'>"
            "<title>Local article</title>"
            "<meta property='article:published_time' content='2026-11-05T08:00:00Z'>"
            "</head><body><nav>Home | Login | Subscribe</nav>"
            "<article><h1>Local article</h1>%s</article>"
            "<footer>Copyright 2026 local fixture</footer></body></html>" % paras).encode("utf-8")


def json_mapped_body() -> bytes:
    return json.dumps({
        "meta": {"page": 1},
        "data": {"items": [
            {"id": "r%d" % i, "headline": "Mapped record %d" % i,
             "published_at": "2026-11-%02dT09:00:00Z" % (1 + i),
             "link": "/html/article-%d.html" % i}
            for i in range(4)]},
    }, ensure_ascii=False).encode("utf-8")


def json_hal_body() -> bytes:
    """超媒体 API（HAL）：记录藏在 _embedded 里，没有可声明的记录数组。"""
    return json.dumps({
        "_links": {"self": {"href": "/json/hal.json"}},
        "_embedded": {"records": [
            {"_links": {"self": {"href": "/r/1"}}, "fields": {"a": "b"}},
        ]},
    }, ensure_ascii=False).encode()


def sitemap_body(entries: int = 5) -> bytes:
    urls = "\n".join("<url><loc>http://127.0.0.1/html/article-%d.html</loc>"
                     "<lastmod>2026-11-0%d</lastmod></url>" % (i, 1 + i % 9)
                     for i in range(entries))
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">%s</urlset>'
            % urls).encode("utf-8")


class _World:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.robots = "allow"          # allow | disallow | missing | slow
        self.drift = "ok"              # ok | html
        self.requests: list[dict] = []
        self.feed_items = 40

    def set(self, **kw) -> None:
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, v)

    def log(self, path: str, status: int) -> None:
        with self.lock:
            self.requests.append({"path": path, "status": status, "t": time.time()})

    def count(self, prefix: str = "") -> int:
        with self.lock:
            return sum(1 for r in self.requests if r["path"].startswith(prefix))

    def reset(self) -> None:
        with self.lock:
            self.requests.clear()
            self.robots = "allow"
            self.drift = "ok"


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "IW-LocalFixture/1.0"
    sys_version = ""
    world: _World = None  # type: ignore[assignment]

    def log_message(self, fmt, *args):  # noqa: ANN001,D102
        return

    # ---- 工具
    def _send(self, status: int, body: bytes, headers: dict | None = None) -> None:
        self.send_response(status)
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if body and status not in (204, 304):
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                pass

    def _serve(self, body: bytes, ctype: str, *, etag_ok: bool = True) -> None:
        etag = '"%s"' % hashlib.sha1(body).hexdigest()[:16]
        headers = {"Content-Type": ctype, "ETag": etag,
                   "Last-Modified": "Wed, 05 Nov 2026 08:00:00 GMT"}
        inm = self.headers.get("If-None-Match")
        if etag_ok and inm and inm.strip() == etag:
            self.world.log(urlsplit(self.path).path, 304)
            self._send(304, b"", {k: v for k, v in headers.items() if k != "Content-Type"})
            return
        self.world.log(urlsplit(self.path).path, 200)
        self._send(200, body, headers)

    # ---- GET
    def do_GET(self) -> None:  # noqa: N802
        parts = urlsplit(self.path)
        path = parts.path
        q = parse_qs(parts.query)
        w = self.world

        if path == "/robots.txt":
            mode = w.robots
            if mode == "missing":
                w.log(path, 404)
                self._send(404, b"not found", {"Content-Type": "text/plain"})
                return
            body = (b"User-agent: *\nDisallow: /\n" if mode == "disallow"
                    else b"User-agent: *\nAllow: /\n")
            w.log(path, 200)
            self._send(200, body, {"Content-Type": "text/plain; charset=utf-8"})
            return

        if path == "/feed.xml":
            items = int((q.get("items") or [w.feed_items])[0])
            self._serve(rss_body(items), "application/rss+xml; charset=utf-8")
            return
        if path == "/feed-malformed.xml":
            body = rss_body(3)[:220]          # 截断：bozo，且解析不出条目
            self._serve(body, "application/rss+xml; charset=utf-8", etag_ok=False)
            return
        if path == "/feed-dates.xml":
            self._serve(rss_body(6, dates=False), "application/rss+xml; charset=utf-8")
            return
        if path == "/drift/feed.xml":
            with w.lock:
                mode = w.drift
            if mode == "html":
                self._serve(html_list_body(4), "text/html; charset=utf-8", etag_ok=False)
            else:
                self._serve(rss_body(40), "application/rss+xml; charset=utf-8", etag_ok=False)
            return
        if path == "/json/mapped.json":
            self._serve(json_mapped_body(), "application/json; charset=utf-8")
            return
        if path == "/json/hal.json":
            self._serve(json_hal_body(), "application/hal+json; charset=utf-8")
            return
        if path == "/html/list.html":
            self._serve(html_list_body(8), "text/html; charset=utf-8")
            return
        if path in ("/html/article.html",) or path.startswith("/html/article-"):
            self._serve(html_article_body(), "text/html; charset=utf-8")
            return
        if path == "/html/short.html":
            self._serve(b"<!doctype html><html><body><nav>Home | Login</nav></body></html>",
                        "text/html; charset=utf-8")
            return
        if path == "/sitemap.xml":
            self._serve(sitemap_body(5), "application/xml; charset=utf-8")
            return
        if path == "/doc.pdf":
            self._serve(make_pdf(["Local fixture page one 2026-03-04 public notice",
                                 "Local fixture page two 2026-03-05 second page text"]),
                        "application/pdf")
            return
        if path == "/redirect":
            target = (q.get("to") or ["/feed.xml"])[0]
            w.log(path, 302)
            self._send(302, b"", {"Location": target})
            return
        if path == "/gone":
            w.log(path, 404)
            self._send(404, b"<html><body>404 gone</body></html>",
                       {"Content-Type": "text/html; charset=utf-8"})
            return
        if path == "/forbidden":
            w.log(path, 403)
            self._send(403, b"<html><body>403 forbidden</body></html>",
                       {"Content-Type": "text/html; charset=utf-8"})
            return
        if path == "/auth":
            w.log(path, 401)
            self._send(401, b"unauthorized", {"Content-Type": "text/plain",
                                              "WWW-Authenticate": 'Bearer realm="local"'})
            return
        if path == "/rate-limited":
            w.log(path, 429)
            self._send(429, b"slow down", {"Content-Type": "text/plain",
                                           "Retry-After": "3"})
            return
        if path == "/broken":
            w.log(path, 503)
            self._send(503, b"<html><body>503</body></html>",
                       {"Content-Type": "text/html; charset=utf-8"})
            return
        w.log(path, 404)
        self._send(404, b"not found", {"Content-Type": "text/plain"})


class _FastHTTPD(ThreadingHTTPServer):
    """跳过 server_bind 里的 getfqdn 反查（Windows 上会额外阻塞数百毫秒）。"""

    def server_bind(self) -> None:  # noqa: D102
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name = str(host)
        self.server_port = int(port)


class LocalServer:
    """随机端口、线程化的本地 fixture 服务器。"""

    def __init__(self) -> None:
        self.world = _World()
        handler = type("_H", (_Handler,), {"world": self.world})
        self.httpd = _FastHTTPD((HOST, 0), handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever,
                                       name="iw-local-fixture", daemon=True)

    # ---- 生命周期
    def start(self) -> "LocalServer":
        self.thread.start()
        return self

    def stop(self) -> None:
        try:
            self.httpd.shutdown()
            self.httpd.server_close()
        finally:
            self.thread.join(timeout=3.0)

    # ---- URL 助手
    def url(self, path: str) -> str:
        return "http://%s:%d%s" % (HOST, self.port, path)

    # ---- 控制面
    def set(self, **kw) -> None:
        self.world.set(**kw)

    def reset(self) -> None:
        self.world.reset()

    def hits(self, prefix: str = "") -> int:
        return self.world.count(prefix)
