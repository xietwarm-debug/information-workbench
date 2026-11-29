"""Audit harness 10: does the api_auth `query_key` token leak into probe_runs / API output?"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit10_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "a.db")
os.environ["IW_DATA_DIR"] = TMP
os.environ["AUDSRC_TOKEN"] = "SUPERSECRET-TOKEN-1234567890"

from app.internal.schema import create_all, ensure_defaults  # noqa: E402
create_all()
ensure_defaults()

from app.registry import adapters, probe_service  # noqa: E402
from app.registry.adapters.base import AdapterContext  # noqa: E402
from app.registry.fetch import HttpClient, RequestBudget, assert_safe_url  # noqa: E402

import http.server  # noqa: E402
import threading  # noqa: E402

SEEN = []


class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802
        SEEN.append(self.path)
        body = json.dumps({"items": [{"title": "t", "url": "https://x.example.com/a",
                                      "date": "2026-11-01", "id": "1"}]}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
threading.Thread(target=srv.serve_forever, daemon=True).start()
port = srv.server_address[1]

real = assert_safe_url
import app.registry.adapters.base as B  # noqa: E402


def loopback_only(url):
    from urllib.parse import urlsplit
    host = (urlsplit(url).hostname or "").lower()
    if host in ("127.0.0.1", "localhost"):
        from app.registry.fetch import DNSResult
        return DNSResult(host=host, ok=True, addresses=[host])
    return real(url)


import app.registry.fetch as F  # noqa: E402
F.assert_safe_url = loopback_only
B.assert_safe_url = loopback_only

ad = adapters.resolve_adapter("api_auth")
ctx = AdapterContext(
    source_id="src_eeeeeeeeeeeeeeee",
    endpoint_url="http://127.0.0.1:%d/api/items" % port,
    config={"auth_env": "AUDSRC_TOKEN", "auth_header": "X-Api-Key", "auth_scheme": None,
            "query_key": "api_key", "record_path": "items", "title_field": "title",
            "url_field": "url", "date_field": "date", "id_field": "id"},
    http=HttpClient(sleep=False, retries=0, min_interval=0),
    budget=RequestBudget(max_requests=3), max_items=5, kind="api_auth")
res = ad.probe(ctx)
print("adapter ok=%s reason=%s" % (res.ok, res.reason_code))
print("server saw path:", SEEN)
print("result.final_url :", res.final_url)
print("res.raw keys     :", list(res.raw))
print("token in final_url ?", "SUPERSECRET" in str(res.final_url))
srv.shutdown()

# now what the probe pipeline persists
text = json.dumps({"sources": [{
    "source_id": "src_eeeeeeeeeeeeeeee", "organization_id": "org_eeeeeeeeeeeeeeee",
    "publisher_id": "pub_eeeeeeeeeeeeeeee", "source_group_id": "src_eeeeeeeeeeeeeeee",
    "independence_key": "org_eeeeeeeeeeeeeeee", "display_name": "Auth source",
    "organization_name": "Auth Org", "publisher_name": "Auth Pub", "country": "US",
    "languages": ["en"], "domain_category": "ai_compute",
    "endpoint": "https://api.example.com/items", "endpoint_kind": "api_auth",
    "access_mode": "open", "status": "candidate", "publisher_role": "primary",
    "group_reason": "single", "evidence": ["https://example.com/"],
    "adapter": {"name": "json_generic", "config": {"auth_env": "AUDSRC_TOKEN",
                                                   "query_key": "api_key",
                                                   "record_path": "items",
                                                   "title_field": "title"}},
}]})
from app.db import session_scope  # noqa: E402
from app.registry import import_service  # noqa: E402

with session_scope() as s:
    r = import_service.run_dry_run(s, content=text, fmt="json", actor="audit")
with session_scope() as s:
    import_service.commit_batch(s, r["batch_id"])
print("imported:", r["batch_id"])
