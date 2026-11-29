"""Audit harness 5: concurrency - write-lock contention, double commit, double claim,
concurrent status PATCH. Throw-away DB. Run with PYTHONPATH=. from backend/.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import traceback

sys.path.insert(0, ".")

TMP = tempfile.mkdtemp(prefix="iw_audit5_")
os.environ["IW_DB_PATH"] = os.path.join(TMP, "audit.db")
os.environ["IW_DATA_DIR"] = TMP

from app.internal.schema import create_all, ensure_defaults  # noqa: E402
create_all()
ensure_defaults()

from app.db import session_scope  # noqa: E402
from app.registry import health_service, import_service, service  # noqa: E402
from app.registry.models import RegistrySource  # noqa: E402

ALPHABET = "abcdefghijklmnopqrstuvwxyz234567"


def sid(i, prefix="src_"):
    n, out = i, []
    for _ in range(16):
        out.append(ALPHABET[n % 32])
        n //= 32
    return prefix + "".join(out)


def payload(n):
    recs = []
    for i in range(n):
        recs.append({
            "source_id": sid(i), "organization_id": "org_" + sid(i)[4:],
            "publisher_id": "pub_" + sid(i)[4:], "source_group_id": sid(i),
            "independence_key": "org_" + sid(i)[4:],
            "display_name": "Audit %07d" % i, "organization_name": "Org %07d" % i,
            "publisher_name": "Pub %07d" % i, "country": "US", "languages": ["en"],
            "domain_category": "ai_compute",
            "endpoint": "https://a%07d.example.com/f.xml" % i,
            "endpoint_kind": "rss", "access_mode": "open", "status": "candidate",
            "publisher_role": "primary", "group_reason": "single",
            "evidence": ["https://a%07d.example.com/" % i],
        })
    return json.dumps({"sources": recs}, ensure_ascii=False)


def t1_write_lock_contention():
    print("=== T1: does a long import commit block other writers? ===")
    text = payload(6000)
    with session_scope() as s:
        res = import_service.run_dry_run(s, content=text, fmt="json", actor="audit")
    bid = res["batch_id"]

    done = threading.Event()

    def long_commit():
        try:
            with session_scope() as s:
                import_service.commit_batch(s, bid)
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        finally:
            done.set()

    th = threading.Thread(target=long_commit)
    th.start()
    time.sleep(1.0)
    worst = 0.0
    failures = 0
    n = 0
    while not done.is_set() and n < 40:
        t0 = time.monotonic()
        try:
            with session_scope() as s:
                row = s.execute(
                    __import__("sqlalchemy").text(
                        "UPDATE registry_sources SET notes='touch' WHERE source_id="
                        "(SELECT source_id FROM registry_sources LIMIT 1)")).rowcount
            dt = time.monotonic() - t0
            worst = max(worst, dt)
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print("   writer #%d FAILED after %.1fs: %s: %s"
                  % (n, time.monotonic() - t0, type(exc).__name__, str(exc)[:90]))
        n += 1
        time.sleep(0.2)
    th.join()
    print("   small writes attempted=%d failures=%d worst_latency=%.2fs" % (n, failures, worst))


def t2_double_commit():
    print("\n=== T2: two concurrent commits of the SAME batch ===")
    text = payload(300)
    with session_scope() as s:
        res = import_service.run_dry_run(s, content=text, fmt="json", actor="audit")
    bid = res["batch_id"]
    results = []

    def go(tag):
        try:
            with session_scope() as s:
                r = import_service.commit_batch(s, bid)
            results.append((tag, "committed", r["created"], r["skipped"]))
        except Exception as exc:  # noqa: BLE001
            results.append((tag, "error", type(exc).__name__, str(exc)[:120]))

    ths = [threading.Thread(target=go, args=(i,)) for i in range(2)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    for r in results:
        print("   ", r)
    import sqlite3
    con = sqlite3.connect(os.environ["IW_DB_PATH"])
    try:
        print("    registry_sources rows =",
              con.execute("SELECT count(*) FROM registry_sources").fetchone()[0])
    finally:
        con.close()


def t3_double_claim():
    print("\n=== T3: two workers claim concurrently (double-claim?) ===")
    # make 40 sources due right now
    with session_scope() as s:
        rows = s.execute(__import__("sqlalchemy").text(
            "SELECT source_id FROM registry_sources LIMIT 40")).fetchall()
    ids = [r[0] for r in rows]
    with session_scope() as s:
        for i in ids:
            r = s.get(RegistrySource, i)
            r.status = "verified"
            r.enabled = True
            r.next_run_at = None
            r.claimed_at = None
    got = {}

    def worker(name):
        claimed = health_service.claim_due(10, now=None, worker_id=name)
        got[name] = set(claimed)

    ths = [threading.Thread(target=worker, args=("w%d" % i,)) for i in range(4)]
    [t.start() for t in ths]
    [t.join() for t in ths]
    sets = list(got.values())
    overlap = set()
    for i in range(len(sets)):
        for j in range(i + 1, len(sets)):
            overlap |= (sets[i] & sets[j])
    print("    per-worker claims:", {k: len(v) for k, v in got.items()},
          "total unique:", len(set().union(*sets)), "overlap:", len(overlap))
    health_service.release_claim(list(set().union(*sets)))


def t4_status_race():
    print("\n=== T4: two concurrent PATCHes on the same source ===")
    with session_scope() as s:
        row = s.execute(__import__("sqlalchemy").text(
            "SELECT source_id, status FROM registry_sources LIMIT 1")).fetchone()
    source_id, st = row[0], row[1]
    print("    source=%s starts status=%s" % (source_id, st))
    targets = ["dead", "suspended"]
    out = []

    def patch(target):
        try:
            with session_scope() as s:
                r = s.get(RegistrySource, source_id)
                before = r.status
                if service.can_transition(before, target):
                    service.transition(s, r, target, reason_code="manual_patch",
                                       reason="audit", actor="audit")
                    out.append((target, before, "ok"))
                else:
                    out.append((target, before, "refused"))
        except Exception as exc:  # noqa: BLE001
            out.append((target, "-", "%s: %s" % (type(exc).__name__, str(exc)[:80])))

    ths = [threading.Thread(target=patch, args=(t,)) for t in targets]
    [t.start() for t in ths]
    [t.join() for t in ths]
    for o in out:
        print("   ", o)
    with session_scope() as s:
        print("    final status =", s.get(RegistrySource, source_id).status)


if __name__ == "__main__":
    t1_write_lock_contention()
    t2_double_commit()
    t3_double_claim()
    t4_status_race()
