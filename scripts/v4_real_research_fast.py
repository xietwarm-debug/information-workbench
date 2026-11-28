#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4_real_research_fast.py —— 并行版真实研究批量（3 并发，单事件硬超时）"""
from __future__ import annotations

import argparse
import json
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.4"
sys.path.insert(0, str(ROOT / "backend"))

from app.db import raw_connect                                # noqa: E402
from app.research import loop as loop_mod                     # noqa: E402

_lock = threading.Lock()


def pick(limit: int) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute("""
            SELECT e.event_id, e.title_zh, e.primary_domain, e.article_count,
                   e.independent_source_count
            FROM events e WHERE COALESCE(e.merged_into,'')=''
              AND NOT EXISTS (SELECT 1 FROM search_tasks t
                              WHERE t.target_event_id = e.event_id AND t.status='COMPLETED')
            ORDER BY (COALESCE(e.independent_source_count,0)>=2) DESC,
                     COALESCE(e.article_count,0) DESC,
                     COALESCE(e.global_importance,0) DESC LIMIT ?""",
            (int(limit),)).fetchall()]
    finally:
        con.close()


def one(e: dict, budget: float, deadline: float) -> dict:
    eid = e["event_id"]
    item = {"event_id": eid, "title": (e["title_zh"] or "")[:80],
            "domain": e["primary_domain"], "articles_before": e["article_count"],
            "sources_before": e["independent_source_count"]}
    if time.time() > deadline:
        item["error"] = "GLOBAL_TIMEOUT"
        return item
    try:
        item["gaps_detected"] = loop_mod.ensure_gaps_for_event(eid)
        r = loop_mod.create_task(task_type="GAP_FILL", mode="QUICK", event_id=eid,
                                 budget=budget)
        tid = r["task_id"]
        item["task_id"] = tid
        run = loop_mod.run_task(tid, max_rounds=1)
        d = (run.get("detail") or [{}])[0]
        item.update({"queries": len(d.get("queries") or []), "results": d.get("results"),
                     "fetched": d.get("fetched"), "imported": d.get("imported"),
                     "evidence": d.get("evidence"), "plan_source": d.get("plan_source"),
                     "cost": (run or {}).get("actual_cost"),
                     "status": (run or {}).get("status")})
        con = raw_connect()
        try:
            gs = con.execute("SELECT status, COUNT(*) FROM research_gaps WHERE event_id = ? "
                             "GROUP BY 1", (eid,)).fetchall()
            item["gap_status_after"] = {k: v for k, v in gs}
        finally:
            con.close()
    except Exception as ex:  # noqa: BLE001
        item["error"] = str(ex)[:300]
    return item


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=20)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--budget", type=float, default=0.8)
    ap.add_argument("--minutes", type=float, default=20)
    a = ap.parse_args()
    evs = pick(a.events)
    print("selected:", len(evs), flush=True)
    deadline = time.time() + a.minutes * 60
    items: list[dict] = []
    t0 = time.time()
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for it in pool.map(lambda e: one(e, a.budget, deadline), evs):
            items.append(it)
            print("%2d/%d %s q=%s res=%s fetch=%s imp=%s ev=%s cr=%s %s" % (
                len(items), len(evs), it["event_id"][:10], it.get("queries"),
                it.get("results"), it.get("fetched"), it.get("imported"),
                it.get("evidence"), it.get("cost"), it.get("error", "")[:40]), flush=True)
    ok = [x for x in items if not x.get("error")]
    totals = {
        "events": len(items), "events_completed": len(ok),
        "events_with_results": sum(1 for x in ok if (x.get("results") or 0) > 0),
        "events_with_evidence": sum(1 for x in ok if (x.get("evidence") or 0) > 0),
        "queries": sum(x.get("queries") or 0 for x in ok),
        "results": sum(x.get("results") or 0 for x in ok),
        "fetched": sum(x.get("fetched") or 0 for x in ok),
        "imported": sum(x.get("imported") or 0 for x in ok),
        "evidence": sum(x.get("evidence") or 0 for x in ok),
        "gaps_detected": sum(x.get("gaps_detected") or 0 for x in ok),
        "credits": round(sum(x.get("cost") or 0 for x in ok), 3),
        "elapsed_s": round(time.time() - t0, 1),
    }
    out = {"started_at": datetime.now(timezone.utc).isoformat(),
           "mode": "QUICK/1 round", "workers": a.workers, "items": items,
           "totals": totals}
    (EVID / "real_research_batch.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nTOTALS:", json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
