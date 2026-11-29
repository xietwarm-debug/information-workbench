"""Adversarial probes against backend/app/registry/{fetch,guards}.py.
Read-only: only monkeypatches in-memory; no product file is modified.
Local loopback servers used for redirect/deadline tests (not external requests).
"""
import sys, threading, time, json, http.server, socketserver, ipaddress
sys.path.insert(0, r"E:\Work\search\information-workbench\backend")
sys.stdout.reconfigure(encoding='utf-8')

from app.registry import fetch, guards

print("="*70)
print("A. assert_safe_url / is_public_ip battery (no external HTTP)")
CASES = [
    ("http://127.0.0.1/", "loopback plain"),
    ("http://127.1/", "loopback short form"),
    ("http://0.0.0.0/", "0.0.0.0"),
    ("http://0/", "0 single-label"),
    ("http://2130706433/", "decimal IP (127.0.0.1)"),
    ("http://0x7f000001/", "hex IP"),
    ("http://017700000001/", "octal IP"),
    ("http://[::1]/", "IPv6 loopback"),
    ("http://[::ffff:127.0.0.1]/", "IPv4-mapped IPv6 loopback"),
    ("http://[::ffff:169.254.169.254]/", "IPv4-mapped metadata"),
    ("http://169.254.169.254/latest/meta-data/", "AWS metadata"),
    ("http://[fd00:ec2::254]/", "AWS IPv6 metadata"),
    ("http://10.0.0.1/", "RFC1918 10/8"),
    ("http://192.168.1.1/", "RFC1918 192.168"),
    ("http://172.16.0.1/", "RFC1918 172.16"),
    ("http://100.64.0.1/", "CGNAT"),
    ("http://[fe80::1]/", "link-local v6"),
    ("http://localhost/", "localhost"),
    ("http://metadata.google.internal/", "GCP metadata host"),
    ("http://instance-data/", "instance-data"),
    ("http://foo.local/", "blocked suffix .local"),
    ("http://intranet/", "single-label intranet"),
    ("file:///etc/passwd", "file scheme"),
    ("gopher://127.0.0.1:6379/_INFO", "gopher scheme"),
    ("http://evil.com@127.0.0.1/", "userinfo trick"),
    ("http://127.0.0.1#@evil.com/", "fragment trick"),
    ("http://127.0.0.1:80@evil.com/", "port-userinfo trick"),
    ("http://[::ffff:0.0.0.0]/", "mapped 0.0.0.0"),
    ("http://[64:ff9b::7f00:1]/", "NAT64 loopback"),
]
blocked = allowed = 0
for url, label in CASES:
    try:
        d = fetch.assert_safe_url(url)
        allowed += 1
        print(f"  *** ALLOWED  {label:34s} {url}  -> {d.addresses}")
    except fetch.UnsafeURLError as e:
        blocked += 1
        print(f"  blocked     {label:34s} {url}  ({str(e)[:60]})")
    except Exception as e:
        blocked += 1
        print(f"  error       {label:34s} {url}  ({type(e).__name__}: {str(e)[:50]})")
print(f"  => blocked {blocked} / allowed {allowed}")

print("\nB. pin_url determinism + IP literal in request_url")
for url in ("http://example.com:8080/a/b?q=1", "https://example.com/x", "http://example.com:80/y"):
    try:
        p = fetch.pin_url(url)
        print(f"  {url}\n     ip={p.ip} port={p.port} host_header={p.host_header}\n     request_url={p.request_url} sni={p.sni}")
    except Exception as e:
        print("  ", url, "->", type(e).__name__, e)

print("\nC. redirect to internal metadata (loopback stub allowed, as project's own tests do)")
_orig_assert = fetch.assert_safe_url

def stub_assert(url):
    from urllib.parse import urlsplit
    import ipaddress
    h = (urlsplit(url).hostname or "").lower()
    if h in ("127.0.0.1", "localhost"):
        return fetch.DNSResult(host=h, ok=True, addresses=["127.0.0.1"])
    return _orig_assert(url)          # everything else keeps the real rules

hit_internal = {"n": 0}

class Redir(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/ok"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers(); self.wfile.write(b"<html>ok</html>")
            return
        self.send_response(302)
        self.send_header("Location", "http://169.254.169.254/latest/meta-data/")
        self.end_headers()
    def log_message(self, *a): pass

srv = socketserver.TCPServer(("127.0.0.1", 0), Redir)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()
fetch.assert_safe_url = stub_assert
c = fetch.HttpClient(min_interval=0.0, sleep=False, retries=0, total_deadline_s=10)
o = c.get(f"http://127.0.0.1:{port}/redir")
print(f"  status={o.status} ok={o.ok} error_type={o.error_type} reason={o.reason_code}")
print(f"  redirect_chain={json.dumps(o.redirect_chain)}")
print(f"  => internal hop blocked BEFORE request: "
      f"{'YES' if o.error_type == 'SSRF_BLOCKED_REDIRECT' else 'NO — ' + str(o.error_type)}")
print(f"  final_url={o.final_url} pinned_ip={o.pinned_ip}")

print("\nD. redirect to different PORT on same host (must stay pinned to same host)")
class RedirPort(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/p":
            self.send_response(302)
            self.send_header("Location", f"http://127.0.0.1:{port}/ok")
            self.end_headers()
        else:
            self.send_response(200); self.send_header("Content-Type","text/html")
            self.end_headers(); self.wfile.write(b"ok")
    def log_message(self, *a): pass
srv2 = socketserver.TCPServer(("127.0.0.1", 0), RedirPort)
port2 = srv2.server_address[1]
threading.Thread(target=srv2.serve_forever, daemon=True).start()
o = c.get(f"http://127.0.0.1:{port2}/p")
print(f"  status={o.status} ok={o.ok} err={o.error_type} chain={len(o.redirect_chain)} pinned={o.pinned_ip}")

print("\nE. slow-dribble vs total deadline (total_deadline_s=2)")
class Dribble(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("Content-Type","text/html")
        self.end_headers()
        try:
            for _ in range(60):
                self.wfile.write(b"x" * 10); self.wfile.flush(); time.sleep(0.2)
        except Exception:
            pass
    def log_message(self, *a): pass
srv3 = socketserver.TCPServer(("127.0.0.1", 0), Dribble)
port3 = srv3.server_address[1]
threading.Thread(target=srv3.serve_forever, daemon=True).start()
t0 = time.monotonic()
c2 = fetch.HttpClient(min_interval=0.0, sleep=False, retries=0, total_deadline_s=2.0)
o = c2.get(f"http://127.0.0.1:{port3}/dribble")
el = time.monotonic() - t0
print(f"  elapsed={el:.2f}s (limit 2.0) ok={o.ok} err={o.error_type} reason={o.reason_code} bytes={o.bytes_received}")
print(f"  => deadline enforced: {'YES' if el < 4.0 and o.reason_code=='TIMEOUT_TOTAL' else 'NO ('+str(o.reason_code)+')'}")

print("\nF. guards knobs (defaults that ship to production)")
print("  total_deadline_s =", guards.total_deadline_s())
print("  js_render_enabled =", guards.js_render_enabled())
print("  mime_strict =", guards.mime_strict())
print("  import_commit_chunk =", guards.import_commit_chunk())
print("  independence_crowd_threshold =", guards.independence_crowd_threshold())

print("\nG. pin_dns=False path still validates every hop?")
c3 = fetch.HttpClient(min_interval=0.0, sleep=False, retries=0, pin_dns=False, total_deadline_s=5)
o = c3.get("http://127.0.0.1:1/")
print(f"  pin_dns=False -> error_type={o.error_type} (SSRF_BLOCKED expected) reason={o.reason_code}")

print("\nH. redact() on credential-bearing URL")
print("  ", guards.redact("GET https://api.example.com/x?api_key=SECRET123&b=2 failed"))
print("  ", guards.redact_url("https://u:p@api.example.com/x?token=abc123def"))
srv.shutdown(); srv2.shutdown(); srv3.shutdown()
