#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v4_real_research.py —— 真实事件主动研究批量执行 + 实验 B 数据（任务书 §28 实验 B）

对选定的 20 个真实事件：
  1) 识别缺口 → 2) 建任务（STANDARD） → 3) 跑一轮真实搜索+抓取+证据判断
  4) 记录：查询数、结果数、有效结果数、抓取成功数、导入文章、新增证据、缺口状态、花费
所有步骤都是真实网络请求与真实模型调用，没有 mock。
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.4"
sys.path.insert(0, str(ROOT / "backend"))

from app.db import raw_connect                                   # noqa: E402
from app.research import gaps as gaps_mod                        # noqa: E402
from app.research import loop as loop_mod                        # noqa: E402


def pick_events(limit: int) -> list[dict]:
    """挑选有研究价值的事件：多证据/高重要性/多领域，优先没有研究过的"""
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT e.event_id, e.title_zh, e.primary_domain, e.event_type,
                   e.global_importance, e.article_count, e.independent_source_count
            FROM events e
            WHERE COALESCE(e.merged_into,'') = ''
              AND NOT EXISTS (SELECT 1 FROM search_tasks t
                              WHERE t.target_event_id = e.event_id)
            ORDER BY (COALESCE(e.independent_source_count,0) >= 2) DESC,
                     COALESCE(e.article_count,0) DESC,
                     COALESCE(e.global_importance,0) DESC
            LIMIT ?""", (int(limit),)).fetchall()
        return [dict(r) for r in rows]
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--events", type=int, default=20)
    ap.add_argument("--rounds", type=int, default=1)
    ap.add_argument("--budget", type=float, default=0.8)
    ap.add_argument("--mode", default="STANDARD")
    a = ap.parse_args()
    EVID.mkdir(parents=True, exist_ok=True)

    evs = pick_events(a.events)
    print("selected events:", len(evs))
    report = {"started_at": datetime.now(timezone.utc).isoformat(),
              "mode": a.mode, "rounds": a.rounds, "items": [], "totals": {}}
    t0 = time.time()
    for i, e in enumerate(evs, 1):
        eid = e["event_id"]
        item = {"event_id": eid, "title": (e["title_zh"] or "")[:90],
                "domain": e["primary_domain"], "articles_before": e["article_count"],
                "sources_before": e["independent_source_count"]}
        try:
            n_gaps = loop_mod.ensure_gaps_for_event(eid)
            item["gaps_detected"] = n_gaps
            r = loop_mod.create_task(task_type="GAP_FILL", mode=a.mode, event_id=eid,
                                     budget=a.budget)
            tid = r["task_id"]
            item["task_id"] = tid
            run = loop_mod.run_task(tid, max_rounds=a.rounds)
            item["run"] = {k: run.get(k) for k in ("rounds", "status", "actual_cost",
                                                   "new_articles", "new_evidence")}
            detail = run.get("detail") or [{}]
            d0 = detail[0] if detail else {}
            item["queries"] = len(d0.get("queries") or [])
            item["results"] = d0.get("results")
            item["fetched"] = d0.get("fetched")
            item["imported"] = d0.get("imported")
            item["evidence"] = d0.get("evidence")
            item["plan_source"] = d0.get("plan_source")
            item["gaps_before"] = d0.get("gaps_before")
            item["gaps_after"] = d0.get("gaps_after")
            con = raw_connect()
            try:
                gs = con.execute("""SELECT status, COUNT(*) FROM research_gaps
                                    WHERE event_id = ? GROUP BY 1""", (eid,)).fetchall()
                item["gap_status_after"] = {k: v for k, v in gs}
            finally:
                con.close()
        except Exception as e2:  # noqa: BLE001
            item["error"] = str(e2)[:300]
        report["items"].append(item)
        print("%2d/%d %s gaps=%s q=%s res=%s fetch=%s imp=%s ev=%s cr=%s" % (
            i, len(evs), eid, item.get("gaps_detected"), item.get("queries"),
            item.get("results"), item.get("fetched"), item.get("imported"),
            item.get("evidence"), (item.get("run") or {}).get("actual_cost")), flush=True)

    it = report["items"]
    report["totals"] = {
        "events": len(it),
        "events_with_results": sum(1 for x in it if (x.get("results") or 0) > 0),
        "queries": sum(x.get("queries") or 0 for x in it),
        "results": sum(x.get("results") or 0 for x in it),
        "fetched": sum(x.get("fetched") or 0 for x in it),
        "imported": sum(x.get("imported") or 0 for x in it),
        "evidence": sum(x.get("evidence") or 0 for x in it),
        "gaps_detected": sum(x.get("gaps_detected") or 0 for x in it),
        "credits": round(sum((x.get("run") or {}).get("actual_cost") or 0 for x in it), 3),
        "elapsed_s": round(time.time() - t0, 1),
        "errors": sum(1 for x in it if x.get("error")),
    }
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    out = EVID / "real_research_batch.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n=== TOTALS ===")
    print(json.dumps(report["totals"], ensure_ascii=False))
    print("report:", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
