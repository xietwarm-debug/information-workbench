"""Adversarial harness 2: per-hop redirect enforcement, robots body cap, pdf bomb,
daily-budget behaviour. Audit-only.
"""
from __future__ import annotations

import http.server
import sys
import threading

sys.path.insert(0, ".")

from app.registry import fetch as F  # noqa: E402

HITS: list[str] = []


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def _redirect(self, target: str, code: int = 302):
        self.send_response(code)
        self.send_header("Location", target)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):  # noqa: N802
        HITS.append(self.path)
        p = self.path
        if p.startswith("/hop1"):
            self._redirect("http://169.254.169.254/latest/meta-data/")
        elif p.startswith("/hop2"):
            self._redirect("/hop3")
        elif p.startswith("/hop3"):
            self._redirect("http://10.0.0.5/internal")
        elif p.startswith("/hop4"):
            self._redirect("file:///C:/Windows/win.ini")
        elif p.startswith("/hop5"):
            self._redirect("//127.0.0.1:9/relative")
        elif p.startswith("/robots.txt"):
            body = b"#" + b"A" * (120 * 1024 * 1024)      # 200 MiB robots
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except Exception:  # noqa: BLE001
                pass
        elif p.startswith("/big"):
            size = 120 * 1024 * 1024
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            chunk = b"<html>" + b"x" * (1024 * 1024 - 12) + b"</html>"
            try:
                for _ in range(size // len(chunk)):
                    self.wfile.write(chunk)
            except Exception:  # noqa: BLE001
                pass
        else:
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    def log_message(self, *a):
        pass


def serve():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


def rss_kb():
    import ctypes
    import ctypes.wintypes as wt

    class PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    pmc = PMC()
    pmc.cb = ctypes.sizeof(PMC)
    ctypes.windll.kernel32.K32GetProcessMemoryInfo(
        ctypes.windll.kernel32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb)
    return pmc.WorkingSetSize // 1024


if __name__ == "__main__":
    srv, port = serve()
    real = F.assert_safe_url

    def loopback_only(url: str):
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower()
        if host in ("127.0.0.1", "localhost"):
            return F.DNSResult(host=host, ok=True, addresses=[host])
        return real(url)

    F.assert_safe_url = loopback_only
    import app.registry.adapters.base as B
    B.assert_safe_url = loopback_only
    import app.registry.probe_service as PS
    PS.assert_safe_url = loopback_only
    try:
        print("=== per-hop redirect enforcement (loopback allowed, real guard elsewhere) ===")
        c = F.HttpClient(sleep=False, retries=0, min_interval=0, max_redirects=5)
        for path, label in (("/hop1", "public -> 169.254.169.254"),
                            ("/hop2", "public -> public -> 10.0.0.5"),
                            ("/hop4", "public -> file://"),
                            ("/hop5", "public -> protocol-relative 127.0.0.1:9")):
            HITS.clear()
            out = c.get("http://127.0.0.1:%d%s" % (port, path))
            print("  %-34s status=%s err=%s chain=%s server_hits=%d"
                  % (label, out.status, out.error_type,
                     [(h["status"], h["to"][:40]) for h in out.redirect_chain], len(HITS)))

        print("\n=== robots fetch: response size cap? (server offers 200 MiB) ===")
        try:
            import resource  # noqa: F401
        except Exception:  # noqa: BLE001
            pass
        before = rss_kb()
        code, body = c.get_text_probe("http://127.0.0.1:%d/robots.txt" % port, timeout=60)
        after = rss_kb()
        print("  robots code=%s body_len=%s rss_delta=%d KiB  (documented cap: 512 KiB)"
              % (code, len(body) if body else None, after - before))

        print("\n=== main GET: streaming cap honoured? (server offers 200 MiB) ===")
        before = rss_kb()
        out = c.get("http://127.0.0.1:%d/big" % port)
        after = rss_kb()
        print("  bytes=%d truncated=%s rss_delta=%d KiB (max_bytes=%d)"
              % (out.bytes_received, out.truncated, after - before, c.max_bytes))

        print("\n=== PDF builtin extractor: zlib decompression amplification ===")
        import zlib
        from app.registry.adapters.pdf import extract_pdf_text
        raw_text = b"(Tj) " * (40 * 1024 * 1024 // 5)     # ~40 MiB of text objects
        comp = zlib.compress(raw_text, 9)
        pdf = (b"%PDF-1.4\n1 0 obj\n<< /Type /Page >>\nstream\n" + comp
               + b"\nendstream\nendobj\ntrailer\n%%EOF\n")
        print("  crafted pdf bytes=%d compressed=%d -> expands to %d bytes"
              % (len(pdf), len(comp), len(raw_text)))
        before = rss_kb()
        import time
        t0 = time.monotonic()
        res = extract_pdf_text(pdf, max_pages=8)
        dt = time.monotonic() - t0
        after = rss_kb()
        print("  extract ok=%s extractor=%s chars=%s rss_delta=%d KiB in %.2fs"
              % (res.ok, res.extractor, res.chars, after - before, dt))
    finally:
        F.assert_safe_url = real
        B.assert_safe_url = real
        PS.assert_safe_url = real
        srv.shutdown()
