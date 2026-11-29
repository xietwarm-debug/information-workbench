"""Audit harness 2b: response-size caps and PDF decompression amplification.

Loopback is allowed via the documented stub (every other guard check stays live).
Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_net2b.py
"""
from __future__ import annotations

import http.server
import sys
import threading
import time

sys.path.insert(0, ".")

import ctypes  # noqa: E402
import ctypes.wintypes as wt  # noqa: E402


class PMC(ctypes.Structure):
    _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.GetCurrentProcess.restype = ctypes.c_void_p
_k32.K32GetProcessMemoryInfo.argtypes = [ctypes.c_void_p, ctypes.POINTER(PMC), wt.DWORD]
_k32.K32GetProcessMemoryInfo.restype = ctypes.c_int


def rss_mb() -> float:
    p = PMC()
    p.cb = ctypes.sizeof(PMC)
    _k32.K32GetProcessMemoryInfo(_k32.GetCurrentProcess(), ctypes.byref(p), p.cb)
    return p.WorkingSetSize / 1048576.0


SIZE = 120 * 1024 * 1024


class Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):  # noqa: N802
        if self.path.startswith("/robots.txt"):
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(SIZE))
            self.end_headers()
            try:
                self.wfile.write(b"#" + b"A" * (SIZE - 1))
            except Exception:  # noqa: BLE001
                pass
            return
        if self.path.startswith("/big"):
            chunk = b"<html>" + b"x" * (65536 - 13) + b"</html>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(SIZE))
            self.end_headers()
            try:
                for _ in range(SIZE // len(chunk)):
                    self.wfile.write(chunk)
            except Exception:  # noqa: BLE001
                pass
            return
        body = b"ok"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]

    from app.registry import fetch as F
    import app.registry.adapters.base as B

    real = F.assert_safe_url

    def loopback_only(url: str):
        from urllib.parse import urlsplit
        host = (urlsplit(url).hostname or "").lower()
        if host in ("127.0.0.1", "localhost"):
            return F.DNSResult(host=host, ok=True, addresses=[host])
        return real(url)

    F.assert_safe_url = loopback_only
    B.assert_safe_url = loopback_only
    try:
        c = F.HttpClient(sleep=False, retries=0, min_interval=0)
        print("server serves %d MiB for both /robots.txt and /big\n" % (SIZE // 1048576))

        print("=== robots.txt fetch (get_text_probe): documented cap = 512 KiB ===")
        base = rss_mb()
        t0 = time.monotonic()
        code, body = c.get_text_probe("http://127.0.0.1:%d/robots.txt" % port, timeout=60)
        dt = time.monotonic() - t0
        peak = rss_mb()
        print("  code=%s returned_len=%d rss_before=%.1f after=%.1f delta=+%.1f MiB %.1fs"
              % (code, len(body or ""), base, peak, peak - base, dt))

        print("\n=== normal GET: streaming truncation ===")
        base = rss_mb()
        t0 = time.monotonic()
        out = c.get("http://127.0.0.1:%d/big" % port)
        dt = time.monotonic() - t0
        peak = rss_mb()
        print("  bytes=%d truncated=%s rss delta=+%.1f MiB %.1fs (max_bytes=%d)"
              % (out.bytes_received, out.truncated, peak - base, dt, c.max_bytes))

        print("\n=== PDF builtin extractor: zlib amplification ===")
        import zlib
        from app.registry.adapters.pdf import extract_pdf_text
        target = 80 * 1024 * 1024
        raw = b"(Tj) " * (target // 5)
        comp = zlib.compress(raw, 9)
        del raw
        pdf = (b"%PDF-1.4\n1 0 obj\n<< /Type /Page >>\nstream\n" + comp
               + b"\nendstream\nendobj\ntrailer\n%%EOF\n")
        print("  pdf_size=%d compressed_stream=%d expands_to=%d MiB (ratio %.0fx)"
              % (len(pdf), len(comp), target // 1048576, target / max(1, len(comp))))
        base = rss_mb()
        t0 = time.monotonic()
        res = extract_pdf_text(pdf, max_pages=8)
        dt = time.monotonic() - t0
        peak = rss_mb()
        print("  ok=%s extractor=%s chars=%s rss delta=+%.1f MiB cpu=%.1fs"
              % (res.ok, res.extractor, res.chars, peak - base, dt))
        print("  NOTE max_bytes=16MiB => worst case single stream expansion ~1000x => ~16 GiB")
    finally:
        F.assert_safe_url = real
        B.assert_safe_url = real
        srv.shutdown()
