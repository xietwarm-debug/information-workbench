"""Audit harness 7: v0.5 endpoint regression + end-to-end SSRF-as-a-service attempt
through the real HTTP API (TestClient), on a throw-away DB.

Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_api.py
"""
from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit7_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "audit.db")
os.environ["IW_DATA_DIR"] = TMP
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_REGISTRY_SCHEDULER"] = "false"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

V05 = ["/api/v1", "/api/v1/health", "/api/v1/home", "/api/v1/articles", "/api/v1/publishers",
       "/api/v1/endpoints", "/api/v1/channels", "/api/v1/subscriptions", "/api/v1/events",
       "/api/v1/topics", "/api/v1/signals", "/api/v1/briefs", "/api/v1/jobs",
       "/api/v1/settings", "/api/v1/quality/distribution", "/api/v1/collections",
       "/api/v1/research/overview"]
V06 = ["/api/v1/registry/sources", "/api/v1/registry/health/overview",
       "/api/v1/registry/health/drift", "/api/v1/registry/organizations",
       "/api/v1/registry/independence/summary", "/api/v1/registry/groups",
       "/api/v1/registry/review", "/api/v1/registry/review/summary",
       "/api/v1/registry/export?format=json", "/api/v1/registry/import/batches",
       "/api/v1/registry/probe-batch"]

with TestClient(app) as c:
    print("=== v0.5 endpoints ===")
    for path in V05:
        r = c.get(path)
        print("  %-32s %s" % (path, r.status_code))
    print("=== v0.6 endpoints ===")
    for path in V06:
        r = c.get(path)
        print("  %-32s %s" % (path, r.status_code))

    print("\n=== SSRF-as-a-service: create a source pointing at internal targets ===")
    from app.db import session_scope
    from app.registry import import_service

    payload = {"sources": [
        {"source_id": "src_aaaaaaaaaaaaaaaa", "organization_id": "org_aaaaaaaaaaaaaaaa",
         "publisher_id": "pub_aaaaaaaaaaaaaaaa", "source_group_id": "src_aaaaaaaaaaaaaaaa",
         "independence_key": "org_aaaaaaaaaaaaaaaa", "display_name": "Loopback probe",
         "organization_name": "Loopback Org", "publisher_name": "Loopback Pub",
         "country": "US", "languages": ["en"], "domain_category": "ai_compute",
         "endpoint": "http://127.0.0.1:9/internal-admin", "endpoint_kind": "rss",
         "access_mode": "open", "status": "candidate", "publisher_role": "primary",
         "group_reason": "single", "evidence": ["https://example.com/"]},
        {"source_id": "src_bbbbbbbbbbbbbbbb", "organization_id": "org_bbbbbbbbbbbbbbbb",
         "publisher_id": "pub_bbbbbbbbbbbbbbbb", "source_group_id": "src_bbbbbbbbbbbbbbbb",
         "independence_key": "org_bbbbbbbbbbbbbbbb", "display_name": "Metadata probe",
         "organization_name": "Metadata Org", "publisher_name": "Metadata Pub",
         "country": "US", "languages": ["en"], "domain_category": "ai_compute",
         "endpoint": "http://169.254.169.254/latest/meta-data/iam/",
         "endpoint_kind": "json_api", "access_mode": "open", "status": "candidate",
         "publisher_role": "primary", "group_reason": "single",
         "evidence": ["https://example.com/"]},
    ]}
    import json as _json
    r = c.post("/api/v1/registry/import/dry-run",
               json={"content": _json.dumps(payload), "format": "json", "mode": "merge"})
    print("  dry-run:", r.status_code, (r.json().get("summary") or {}))
    if r.status_code == 200:
        bid = r.json()["batch_id"]
        r2 = c.post("/api/v1/registry/import/%s/commit" % bid)
        print("  commit :", r2.status_code, r2.json())

    for sid in ("src_aaaaaaaaaaaaaaaa", "src_bbbbbbbbbbbbbbbb"):
        p = c.post("/api/v1/registry/sources/%s/probe?force=true" % sid)
        body = p.json()
        res = body.get("result") or {}
        print("  probe %-22s -> %s failure=%s" % (sid, p.status_code, res.get("failure")))

    print("\n=== export / import path traversal probes ===")
    e = c.get("/api/v1/registry/export?format=csv")
    print("  export csv:", e.status_code, e.headers.get("content-disposition"))
    for name in ("../../evil.json", "..\\..\\evil.csv", "/etc/passwd", "a" * 400 + ".json"):
        r = c.post("/api/v1/registry/import/dry-run",
                   files={"file": (name, b'{"sources": []}', "application/json")})
        print("  upload filename=%-24r -> %s %s" % (name[:24], r.status_code,
                                                    str(r.json())[:80]))

    print("\n=== bad input fuzz on filters ===")
    for q in ("' OR 1=1--", "%", "_", "'; DROP TABLE registry_sources;--"):
        r = c.get("/api/v1/registry/sources", params={"q": q})
        print("  q=%-28r -> %s total=%s" % (q, r.status_code,
                                            (r.json() or {}).get("total")))
    r = c.get("/api/v1/registry/sources", params={"sort": "x;DROP TABLE"})
    print("  bad sort ->", r.status_code, str(r.json())[:80])
    r = c.patch("/api/v1/registry/sources/src_aaaaaaaaaaaaaaaa",
                json={"publisher_role": "root'; DROP TABLE x;--"})
    print("  bad publisher_role ->", r.status_code, str(r.json())[:100])
    r = c.patch("/api/v1/registry/sources/src_aaaaaaaaaaaaaaaa", json={"status": "verified"})
    print("  illegal status jump ->", r.status_code, str(r.json())[:120])
