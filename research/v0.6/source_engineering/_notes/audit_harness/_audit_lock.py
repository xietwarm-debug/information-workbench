"""Audit harness 5b: does a >30s import commit make concurrent writers fail?

Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_lock.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time

sys.path.insert(0, ".")
TMP = tempfile.mkdtemp(prefix="iw_audit5b_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "audit.db")
os.environ["IW_DATA_DIR"] = TMP

from app.internal.schema import create_all, ensure_defaults  # noqa: E402
create_all()
ensure_defaults()
from sqlalchemy import text  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.registry import import_service  # noqa: E402

ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"


def sid(i):
    n, out = i, []
    for _ in range(16):
        out.append(ALPHABET[n % 32])
        n //= 32
    return "src_" + "".join(out)


def payload(n):
    recs = [{
        "source_id": sid(i), "organization_id": "org_" + sid(i)[4:],
        "publisher_id": "pub_" + sid(i)[4:], "source_group_id": sid(i),
        "independence_key": "org_" + sid(i)[4:],
        "display_name": "Audit %07d" % i, "organization_name": "Org %07d" % i,
        "publisher_name": "Pub %07d" % i, "country": "US", "languages": ["en"],
        "domain_category": "ai_compute",
        "endpoint": "https://b%07d.example.com/f.xml" % i,
        "endpoint_kind": "rss", "access_mode": "open", "status": "candidate",
        "publisher_role": "primary", "group_reason": "single",
        "evidence": ["https://b%07d.example.com/" % i],
    } for i in range(n)]
    return json.dumps({"sources": recs}, ensure_ascii=False)


text_payload = payload(20000)
with session_scope() as s:
    res = import_service.run_dry_run(s, content=text_payload, fmt="json", actor="audit")
bid = res["batch_id"]

done = threading.Event()
stats = {"ok": 0, "fail": 0, "worst": 0.0, "elapsed": 0.0}


def long_commit():
    t0 = time.monotonic()
    try:
        with session_scope() as s:
            import_service.commit_batch(s, bid)
    finally:
        stats["elapsed"] = time.monotonic() - t0
        done.set()


th = threading.Thread(target=long_commit)
th.start()
i = 0
while not done.is_set() and i < 400:
    t0 = time.monotonic()
    try:
        with session_scope() as s:
            s.execute(text("UPDATE registry_sources SET notes='t' WHERE source_id="
                           "(SELECT source_id FROM registry_sources LIMIT 1)"))
        stats["ok"] += 1
        stats["worst"] = max(stats["worst"], time.monotonic() - t0)
    except Exception as exc:  # noqa: BLE001
        stats["fail"] += 1
        print("  concurrent writer FAILED after %.1fs: %s: %s"
              % (time.monotonic() - t0, type(exc).__name__, str(exc)[:120]))
    i += 1
    time.sleep(0.1)
th.join()
print("commit took %.1fs; concurrent small writes ok=%d fail=%d worst=%.2fs"
      % (stats["elapsed"], stats["ok"], stats["fail"], stats["worst"]))
