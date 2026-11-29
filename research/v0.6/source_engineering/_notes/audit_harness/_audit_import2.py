"""Audit harness 4b: ~50 MB JSON import 鈥?dry-run + commit memory/time + idempotency.

Throw-away DB (IW_DB_PATH). Run: PYTHONPATH=. ..\\.venv\\Scripts\\python.exe tests\\_audit_import2.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time

sys.path.insert(0, ".")

TMP = tempfile.mkdtemp(prefix="iw_audit2_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "audit.db")
os.environ["IW_DATA_DIR"] = TMP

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


ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"


def sid(i: int) -> str:
    """src_ + 16 chars from base32 alphabet."""
    n = i
    out = []
    for _ in range(16):
        out.append(ALPHABET[n % 32])
        n //= 32
    return "src_" + "".join(out)


def build(n: int, filler: int) -> bytes:
    recs = []
    note = "audit filler " * (filler // 13)
    for i in range(n):
        recs.append({
            "source_id": sid(i),
            "organization_id": "org_" + sid(i)[4:],
            "publisher_id": "pub_" + sid(i)[4:],
            "source_group_id": sid(i),
            "independence_key": "org_" + sid(i)[4:],
            "display_name": "Audit Source %07d" % i,
            "organization_name": "Audit Org %07d" % i,
            "publisher_name": "Audit Pub %07d" % i,
            "country": "US",
            "languages": ["en"],
            "domain_category": "ai_compute",
            "endpoint": "https://audit%07d.example.com/feed.xml" % i,
            "endpoint_kind": "rss",
            "access_mode": "open",
            "status": "candidate",
            "publisher_role": "primary",
            "group_reason": "single",
            "evidence": ["https://audit%07d.example.com/" % i],
            "notes": note,
        })
    return json.dumps({"sources": recs}, ensure_ascii=False).encode("utf-8")


def main() -> None:
    from app.internal.schema import create_all, ensure_defaults
    create_all()
    ensure_defaults()
    from app.db import session_scope
    from app.registry import import_service

    n, filler = 20000, 2400
    payload = build(n, filler)
    print("payload: %d records, %.1f MiB JSON" % (n, len(payload) / 1048576))
    base = rss_mb()
    print("rss baseline %.1f MiB" % base)

    text = payload.decode("utf-8")
    t0 = time.monotonic()
    with session_scope() as s:
        res = import_service.run_dry_run(s, content=text, fmt="json", mode="merge",
                                         actor="audit", filename="audit50mb.json")
    t1 = time.monotonic()
    print("dry-run %.1fs rss %.1f (+%.1f) summary=%s"
          % (t1 - t0, rss_mb(), rss_mb() - base,
             {k: res["summary"][k] for k in ("total", "valid", "errors", "new", "skipped")}))
    batch_id = res["batch_id"]

    t0 = time.monotonic()
    with session_scope() as s:
        cres = import_service.commit_batch(s, batch_id)
    t1 = time.monotonic()
    print("commit  %.1fs rss %.1f (+%.1f) created=%s updated=%s skipped=%s review_queued=%s"
          % (t1 - t0, rss_mb(), rss_mb() - base, cres["created"], cres["updated"],
             cres["skipped"], cres["review_queued"]))

    import sqlite3
    path = os.environ["IW_DB_PATH"]
    con = sqlite3.connect(path)
    try:
        for t in ("registry_sources", "organizations", "source_groups", "import_batches",
                  "review_queue", "source_health"):
            print("  %-18s %s" % (t, con.execute("SELECT count(*) FROM %s" % t).fetchone()[0]))
        print("  import_batches.payload bytes:",
              con.execute("SELECT length(payload) FROM import_batches").fetchall())
        print("  db file bytes:", os.path.getsize(path))
    finally:
        con.close()

    # re-commit the same batch (status guard)
    try:
        with session_scope() as s:
            print("re-commit same batch ->", import_service.commit_batch(s, batch_id))
    except Exception as exc:  # noqa: BLE001
        print("re-commit same batch -> refused: %s: %s"
              % (type(exc).__name__, str(exc)[:100]))

    # same file imported again => all skip?
    t0 = time.monotonic()
    with session_scope() as s:
        res2 = import_service.run_dry_run(s, content=text, fmt="json", mode="merge",
                                         actor="audit", filename="audit50mb.json")
    print("re-dry-run %.1fs counts(present in library; they are NOT next to it)=%s"
          % (time.monotonic() - t0,
             {k: res2["summary"][k] for k in ("new", "updated", "skipped")}))


if __name__ == "__main__":
    main()
