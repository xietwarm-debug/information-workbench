#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4_rerun_same_events.py —— 用"修正后的通道组合"重跑同一批 20 个事件

背景：首轮批量误用了 bing_html（该 provider 已被判定"能解析但与查询无关"并默认关闭）。
本脚本对同一批事件重跑，输出 real_research_batch_v2.json，用于对照。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.4"
sys.path.insert(0, str(ROOT / "backend"))

from app.db import raw_connect                       # noqa: E402
from app.research import loop as loop_mod            # noqa: E402


def one(e: dict, budget: float) -> dict:
    eid = e["event_id"]
    item = {"event_id": eid, "title": (e.get("title") or "")[:80],
            "gaps_detected": None}
    try:
        item["gaps_detected"] = loop_mod.ensure_gaps_for_event(eid)
        r = loop_mod.create_task(task_type="GAP_FILL", mode="QUICK", event_id=eid,
                                 budget=budget,
                                 params={"rerun": "channel-fix-v2"})
        tid = r["task_id"]
        item["task_id"] = tid
        run = loop_mod.run_task(tid, max_rounds=1)
        d = (run.get("detail") or [{}])[0]
        item.update({"queries": len(d.get("queries") or []), "results": d.get("results"),
                     "fetched": d.get("fetched"), "imported": d.get("imported"),
                     "evidence": d.get("evidence"), "plan_source": d.get("plan_source"),
                     "cost": (run or {}).get("actual_cost"),
                     "status": (run or {}).get("status"),
                     "query_list": [q["query"] for q in (d.get("queries") or [])][:5]})
    except Exception as ex:  # noqa: BLE001
        item["error"] = str(ex)[:300]
    return item


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--pick", type=int, default=0,
                    help=">0 时改为重新挑选 N 个高价值事件（不依赖上一批 JSON）")
    ap.add_argument("--budget", type=float, default=1.0)
    a = ap.parse_args()
    if a.pick:
        con = raw_connect()
        try:
            evs = [dict(r) for r in con.execute(
                "SELECT e.event_id, e.title_zh AS title FROM events e "
                "WHERE COALESCE(e.merged_into,'')='' "
                "ORDER BY (COALESCE(e.independent_source_count,0)>=2) DESC, "
                "COALESCE(e.article_count,0) DESC, "
                "COALESCE(e.global_importance,0) DESC LIMIT ?", (int(a.pick),)).fetchall()]
        finally:
            con.close()
    else:
        prev = json.loads((EVID / "real_research_batch.json").read_text(encoding="utf-8"))
        evs = [{"event_id": x["event_id"], "title": x.get("title")}
               for x in prev.get("items", [])]
    print("re-running", len(evs), "events with corrected providers", flush=True)
    t0 = time.time()
    items = []
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        for it in pool.map(lambda e: one(e, a.budget), evs):
            items.append(it)
            print("%2d %s q=%s res=%s fetch=%s imp=%s ev=%s cr=%s %s" % (
                len(items), it["event_id"][:10], it.get("queries"), it.get("results"),
                it.get("fetched"), it.get("imported"), it.get("evidence"),
                it.get("cost"), (it.get("error") or "")[:40]), flush=True)
    ok = [x for x in items if not x.get("error")]
    totals = {"events": len(items), "events_completed": len(ok),
              "events_with_results": sum(1 for x in ok if (x.get("results") or 0) > 0),
              "events_with_evidence": sum(1 for x in ok if (x.get("evidence") or 0) > 0),
              "queries": sum(x.get("queries") or 0 for x in ok),
              "results": sum(x.get("results") or 0 for x in ok),
              "fetched": sum(x.get("fetched") or 0 for x in ok),
              "imported": sum(x.get("imported") or 0 for x in ok),
              "evidence": sum(x.get("evidence") or 0 for x in ok),
              "gaps_detected": sum(x.get("gaps_detected") or 0 for x in ok),
              "credits": round(sum(x.get("cost") or 0 for x in ok), 3),
              "elapsed_s": round(time.time() - t0, 1)}
    out = {"started_at": datetime.now(timezone.utc).isoformat(),
           "note": "通道修正后重跑（bing_html 关闭，ddgs/official_site/crossref 为主）",
           "items": items, "totals": totals}
    (EVID / ("real_research_batch_v2.json" if not a.pick
            else "real_research_batch_v2_%d.json" % a.pick)).write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\nTOTALS:", json.dumps(totals, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
