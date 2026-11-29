"""Audit harness 11: cross-site (CSRF-style) reachability of the new write endpoints.

A `Content-Type: text/plain` POST is a CORS *simple request*: no preflight, so a malicious
web page can fire it at http://127.0.0.1:8077 even though it cannot read the response.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit11_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "a.db")
os.environ["IW_DATA_DIR"] = TMP
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_REGISTRY_SCHEDULER"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

rec = {"source_id": "src_ffffffffffffffff", "organization_id": "org_ffffffffffffffff",
       "publisher_id": "pub_ffffffffffffffff", "source_group_id": "src_ffffffffffffffff",
       "independence_key": "org_ffffffffffffffff", "display_name": "CSRF source",
       "organization_name": "CSRF Org", "publisher_name": "CSRF Pub", "country": "US",
       "languages": ["en"], "domain_category": "ai_compute",
       "endpoint": "https://csrf.example.com/feed.xml", "endpoint_kind": "rss",
       "access_mode": "open", "status": "candidate", "publisher_role": "primary",
       "group_reason": "single", "evidence": ["https://example.com/"]}
body = json.dumps({"sources": [rec]})

with TestClient(app) as c:
    print("--- simple-request (text/plain) POST, no CORS preflight ---")
    r = c.post("/api/v1/registry/import/dry-run", content=body,
               headers={"Content-Type": "text/plain",
                        "Origin": "https://evil.example"})
    print("  text/plain import/dry-run ->", r.status_code,
          str(r.json())[:120] if r.status_code < 500 else "500")
    r = c.post("/api/v1/registry/probe-batch", content=json.dumps({"limit": 1}),
               headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
    print("  text/plain probe-batch    ->", r.status_code)
    r = c.post("/api/v1/registry/sources/src_ffffffffffffffff/probe",
               headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
    print("  text/plain probe (POST)   ->", r.status_code)
    r = c.patch("/api/v1/registry/sources/src_ffffffffffffffff", content='{"notes":"pwn"}',
                headers={"Content-Type": "text/plain", "Origin": "https://evil.example"})
    print("  text/plain PATCH          ->", r.status_code)
    r = c.get("/api/v1/registry/export?format=csv")
    print("  GET export (readable cross-origin?)", r.status_code,
          "ACAO=", r.headers.get("access-control-allow-origin"))
    from app.db import session_scope
    from app.registry.models import ImportBatch
    with session_scope() as s:
        n = s.query(ImportBatch).count()
        print("  import_batches rows written by the cross-site POST:", n)
