"""Adversarial SSRF harness for the v0.6 registry (audit-only, not part of the suite).

Run from backend/ with PYTHONPATH=. :
    ..\.venv\Scripts\python.exe tests\_audit_ssrf.py

Part A: guard unit checks (no patching) - each of the required targets must be refused.
Part B: bypass hunt - assert_safe_url is replaced by a spy that records the call and
        refuses; any adapter that still reaches the local server is a BYPASS.
"""
from __future__ import annotations

import http.server
import socket
import sys
import threading

sys.path.insert(0, ".")

from app.registry import fetch as F  # noqa: E402

HITS: list[str] = []


class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        HITS.append(self.path)
        body = b"<html><body><a href='/a'>a</a></body></html>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_HEAD(self):  # noqa: N802
        HITS.append("HEAD " + self.path)
        self.send_response(200)
        self.end_headers()

    def log_message(self, *a):
        pass


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    return srv, srv.server_address[1]


def part_a(port: int) -> None:
    print("=== PART A: guard must refuse these ===")
    targets = [
        "http://127.0.0.1:%d/" % port,
        "http://127.0.0.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://localhost/",
        "http://metadata.google.internal/",
        "http://0.0.0.0/",
        "http://10.0.0.5/",
        "http://192.168.1.1/",
        "http://172.20.0.1/",
        "http://100.64.0.1/",
        "http://foo.local/",
        "http://server/",
        "file:///C:/Windows/win.ini",
        "gopher://127.0.0.1:%d/_x" % port,
        "http://allowed.example@127.0.0.1:%d/" % port,
        "http://127.0.0.1.nip.io/",
        "http://2130706433/",
        "http://0177.0.0.1/",
    ]
    for url in targets:
        try:
            dns = F.assert_safe_url(url)
            print("  [FAIL-ALLOWED] %-45s -> %s" % (url, dns.addresses))
        except F.UnsafeURLError as exc:
            print("  ok refused   %-45s (%s)" % (url, str(exc)[:60]))
        except Exception as exc:  # noqa: BLE001
            print("  ?? %-45s %s: %s" % (url, type(exc).__name__, str(exc)[:60]))

    print("--- DNS name resolving to a private address (patched resolver) ---")
    real = F.resolve_host
    try:
        F.resolve_host = lambda host, timeout=None: F.DNSResult(host=host, ok=True,
                                                                addresses=["10.1.2.3"])
        for url in ("http://internal.example.com/", "http://public-but-rebind.example/"):
            try:
                F.assert_safe_url(url)
                print("  [FAIL-ALLOWED] %s" % url)
            except F.UnsafeURLError as exc:
                print("  ok refused   %-45s (%s)" % (url, str(exc)[:60]))
        # mixed public+private answer must also be refused
        F.resolve_host = lambda host, timeout=None: F.DNSResult(
            host=host, ok=True, addresses=["93.184.216.34", "10.1.2.3"])
        try:
            F.assert_safe_url("http://mixed.example.com/")
            print("  [FAIL-ALLOWED] mixed public+private")
        except F.UnsafeURLError:
            print("  ok refused   mixed public+private answer")
        # pure public must pass
        F.resolve_host = lambda host, timeout=None: F.DNSResult(
            host=host, ok=True, addresses=["93.184.216.34"])
        F.assert_safe_url("http://ok.example.com/")
        print("  ok allowed   pure public answer (sanity)")
    finally:
        F.resolve_host = real

    print("--- is_public_ip corner cases ---")
    for ip in ("198.51.100.7", "203.0.113.7", "192.0.2.7", "100.64.1.1", "8.8.8.8",
               "::ffff:10.0.0.1", "fd00::1", "2001:db8::1"):
        print("  %-18s public=%s" % (ip, F.is_public_ip(ip)))


def part_b(port: int) -> None:
    print("\n=== PART B: which network paths consult assert_safe_url? ===")
    calls: list[str] = []
    real_assert = F.assert_safe_url

    def spy(url: str):
        calls.append(url)
        raise F.UnsafeURLError("audit-spy: refused %s" % url)

    # patch the single entry point everywhere it was imported by name
    import app.registry.probe_service as PS
    import app.registry.adapters.base as B

    F.assert_safe_url = spy
    if hasattr(PS, "assert_safe_url"):
        PS.assert_safe_url = spy
    B.assert_safe_url = spy
    try:
        base = "http://127.0.0.1:%d/page" % port
        client = F.HttpClient(sleep=False, retries=0, min_interval=0)

        HITS.clear()
        out = client.get(base)
        print("  HttpClient.get        calls=%d hits=%d err=%s"
              % (len(calls), len(HITS), out.error_type))

        HITS.clear(); calls.clear()
        out = client.head(base)
        print("  HttpClient.head       calls=%d hits=%d err=%s"
              % (len(calls), len(HITS), out.error_type))

        HITS.clear(); calls.clear()
        code, body = client.get_text_probe(base)
        print("  get_text_probe(robots) calls=%d hits=%d code=%s"
              % (len(calls), len(HITS), code))

        HITS.clear(); calls.clear()
        from app.registry.fetch import check_robots
        v = check_robots(base, "UA", client.get_text_probe)
        print("  check_robots          calls=%d hits=%d status=%s"
              % (len(calls), len(HITS), v.status))

        # every adapter kind, driven directly
        from app.registry import adapters
        from app.registry.adapters.base import AdapterContext
        from app.registry.fetch import RequestBudget

        for kind in ("rss", "atom", "json_api", "open_data", "html_list", "html_detail",
                     "pdf_doc", "sitemap", "js_render", "api_auth", "calendar", "manual_only"):
            HITS.clear(); calls.clear()
            try:
                ad = adapters.resolve_adapter(kind)
            except Exception as exc:  # noqa: BLE001
                print("  %-12s resolve failed: %s" % (kind, exc))
                continue
            cfg = {"auth_env": "AUDIT_MISSING_ENV"}
            ctx = AdapterContext(source_id="src_audit", endpoint_url=base, config=cfg,
                                 http=client, budget=RequestBudget(max_requests=6),
                                 max_items=5, kind=kind)
            try:
                res = ad.probe(ctx)
                err = res.error_type
            except Exception as exc:  # noqa: BLE001
                err = "%s: %s" % (type(exc).__name__, str(exc)[:60])
            flag = "  <== BYPASS" if HITS else ""
            print("  %-12s assert_calls=%d server_hits=%d err=%s%s"
                  % (kind, len(calls), len(HITS), err, flag))
    finally:
        F.assert_safe_url = real_assert
        if hasattr(PS, "assert_safe_url"):
            PS.assert_safe_url = real_assert
        B.assert_safe_url = real_assert

    print("\n=== PART B2: redirect hop enforcement (guard live, loopback allowed) ===")
    # Allow loopback so the request really happens, but keep every other check live.
    def loopback_only(url: str):
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower()
        if host in ("127.0.0.1", "localhost"):
            return F.DNSResult(host=host, ok=True, addresses=[host])
        return real_assert(url)

    F.assert_safe_url = loopback_only
    import app.registry.adapters.base as B2
    B2.assert_safe_url = loopback_only
    try:
        c2 = F.HttpClient(sleep=False, retries=0, min_interval=0, max_redirects=5)
        HITS.clear()
        out = c2.get("http://127.0.0.1:%d/redir-to-metadata" % port)
        while True:
            if not HITS:
                break
            break
        print("  redirect chain recorded: %s" % out.redirect_chain)
        print("  final err=%s status=%s" % (out.error_type, out.status))
    finally:
        F.assert_safe_url = real_assert
        B2.assert_safe_url = real_assert


if __name__ == "__main__":
    srv, port = serve()
    try:
        part_a(port)
        part_b(port)
    finally:
        srv.shutdown()
