"""Audit harness 4: 50 MB-ish JSON import — memory/time behaviour, guard checkpoints.

Uses a throw-away SQLite DB (IW_DB_PATH) so the live workbench.db is never touched.
Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_import.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time

sys.path.insert(0, ".")

TMP = tempfile.mkdtemp(prefix="iw_audit_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "audit.db")
os.environ["IW_DATA_DIR"] = TMP
os.environ["IW_REGISTRY_ENABLED"] = "1"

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


def main() -> None:
    from app.internal.schema import create_all, ensure_defaults
    create_all()
    ensure_defaults()
    from app.db import session_scope
    from app.registry import import_service

    # --- synthesise a ~50 MB JSON payload of unique, valid-ish source records
    n = 22000
    recs = []
    for i in range(n):
        recs.append({
            "display_name": "Audit Source %06d 这是一条用于压测的名称填充为了撑大体积" % i,
            "organization_name": "Audit Org %06d" % i,
            "publisher_name": "Audit Publisher %06d" % i,
            "endpoint": "https://example%06d.example.com/feed.xml" % i,
            "endpoint_kind": "rss",
            "status": "candidate",
            "access_mode": "open",
            "domain_category": "audit",
            "notes": "audit filler " * 20,
        })
    payload = json.dumps({"sources": recs}, ensure_ascii=False)
    size_mb = len(payload.encode("utf-8")) / 1048576
    print("payload: %d records, %.1f MiB of JSON, %d MiB python objects" %
          (n, size_mb, 0))
    del recs

    base = rss_mb()
    print("rss baseline %.1f MiB" % base)

    t0 = time.monotonic()
    with session_scope() as s:
        res = import_service.run_dry_run(s, content=payload, fmt="json", mode="merge",
                                        actor="audit", filename="audit50mb.json")
    t1 = time.monotonic()
    after_dry = rss_mb()
    print("dry-run: %.1fs  rss %.1f (+%.1f MiB)  summary=%s"
          % (t1 - t0, after_dry, after_dry - base, res["summary"]))
    batch_id = res["batch_id"]

    t0 = time.monotonic()
    with session_scope() as s:
        cres = import_service.commit_batch(s, batch_id)
    t1 = time.monotonic()
    after_commit = rss_mb()
    print("commit : %.1fs  rss %.1f (+%.1f MiB)  %s"
          % (t1 - t0, after_commit, after_commit - base, cres))

    # what actually landed in the DB (payload is stored per batch)
    import sqlite3
    con = sqlite3.connect(os.environ["IW_DB_PATH"])
    try:
        rows = con.execute("SELECT batch_id, length(payload) FROM import_batches").fetchall()
        print("import_batches rows: %d, payload column bytes: %s"
              % (len(rows), [r[1] for r in rows]))
        cnt = con.execute("SELECT count(*) FROM registry_sources").fetchone()[0]
        print("registry_sources rows after import: %d" % cnt)
    finally:
        con.close()

    # idempotency: re-run the same payload, then re-commit the same batch
    t0 = time.monotonic()
    with session_scope() as s:
        res2 = import_service.run_dry_run(s, content=payload, fmt="json", mode="merge",
                                         actor="audit", filename="audit50mb.json")
    print("re-dry-run: %.1fs counts=%s" % (time.monotonic() - t0, res2["summary"]))
    try:
        with session_scope() as s:
            print("re-commit same batch ->", import_service.commit_batch(s, batch_id))
    except Exception as exc:  # noqa: BLE001
        print("re-commit same batch -> refused: %s: %s" % (type(exc).__name__,
                                                           str(exc)[:120]))
    print("final registry_sources:", _count(os.environ["IW_DB_PATH"]))


def _count(path):
    import sqlite3
    con = sqlite3.connect(path)
    try:
        return con.execute("SELECT count(*) FROM registry_sources").fetchone()[0]
    finally:
        con.close()


if __name__ == "__main__":
    main()
