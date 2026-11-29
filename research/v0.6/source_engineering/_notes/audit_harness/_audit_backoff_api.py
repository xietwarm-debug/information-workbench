"""Which HTTP endpoints 500 once a source is in backoff (naive backoff_until)?"""
from __future__ import annotations

import json
import os
import sys
import tempfile

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit9_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "a.db")
os.environ["IW_DATA_DIR"] = TMP
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_REGISTRY_SCHEDULER"] = "false"

from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402

rec = {"source_id": "src_dddddddddddddddd", "organization_id": "org_dddddddddddddddd",
       "publisher_id": "pub_dddddddddddddddd", "source_group_id": "src_dddddddddddddddd",
       "independence_key": "org_dddddddddddddddd", "display_name": "Backoff repro",
       "organization_name": "Backoff Org", "publisher_name": "Backoff Pub",
       "country": "US", "languages": ["en"], "domain_category": "ai_compute",
       "endpoint": "https://nonexistent-host-audit.invalid/feed.xml", "endpoint_kind": "rss",
       "access_mode": "open", "status": "candidate", "publisher_role": "primary",
       "group_reason": "single", "evidence": ["https://example.com/"]}

with TestClient(app) as c:
    r = c.post("/api/v1/registry/import/dry-run",
               json={"content": json.dumps({"sources": [rec]}), "format": "json"})
    bid = r.json()["batch_id"]
    print("commit:", c.post("/api/v1/registry/import/%s/commit" % bid).status_code)
    print("list before probe:", c.get("/api/v1/registry/sources").status_code)
    print("probe (DNS failure -> transient -> backoff):",
          c.post("/api/v1/registry/sources/src_dddddddddddddddd/probe?force=true").status_code)
    for path in ("/api/v1/registry/sources",
                 "/api/v1/registry/sources/src_dddddddddddddddd",
                 "/api/v1/registry/sources/src_dddddddddddddddd/probes",
                 "/api/v1/registry/export?format=json",
                 "/api/v1/registry/health/overview",
                 "/api/v1/registry/independence/summary",
                 "/api/v1/registry/groups",
                 "/api/v1/registry/organizations"):
        resp = c.get(path)
        body = ""
        if resp.status_code >= 400:
            try:
                body = json.dumps(resp.json())[:120]
            except Exception:  # noqa: BLE001
                body = resp.text[:120]
        print("  %-52s %s %s" % (path, resp.status_code, body))
    from app.db import session_scope
    from app.registry.models import SourceHealth
    with session_scope() as s:
        h = s.get(SourceHealth, "src_dddddddddddddddd")
        print("  backoff_until in DB:", h.backoff_until, "| breaker:", h.breaker_state)
