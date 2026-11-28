#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
queue_drain.py —— 在预算内消化 AI 待分析队列（v0.2.3）

特点：
- **优先级驱动的持续调度**：用户关注/收藏 → 近期发布（NEW/UPDATED）→ 高价值层级 → 最新
  历史补采超过 `IW_AI_BACKFILL_DAYS`（默认 30 天）不再排队，避免无差别分析旧内容；
- **预算闸**：本次运行的 credit 上限 + 全局日上限双保险，接近上限自动停；
- **不空转**：每轮都从 SQL 重新取队列（不是拿一份旧列表循环），
  若"队列非空但本轮 0 条可处理"，记为 STALL 并停止，便于发现排序/缓存/失败导致的停滞；
- **失败隔离**：单条失败只记账不中断；连续失败过多（默认 8 次）暂停本轮，避免烧钱；
- 全程记录每篇的 credits / 时延 / 结果 / 错误，输出 `evidence/v0.2.3/queue_drain_<label>.json`。

用法：
  python scripts/queue_drain.py --max-articles 500 --workers 3 --label drain500
  python scripts/queue_drain.py --max-articles 50 --l2-only
  python scripts/queue_drain.py --budget-credits 60 --max-minutes 20
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.analysis import pipeline                              # noqa: E402
from app.analysis.client import usage_snapshot                  # noqa: E402
from app.db import session_scope                                # noqa: E402
from app.models import Article                                  # noqa: E402
from app.services.settings_service import ai_runtime_config     # noqa: E402

OUT = ROOT / "evidence" / "v0.2.3"
_lock = threading.Lock()


def _titles(ids: list[int]) -> dict[int, str]:
    if not ids:
        return {}
    with session_scope() as s:
        rows = s.execute(
            Article.__table__.select().where(Article.article_id.in_(ids))).fetchall()
        return {r.article_id: (r.original_title or "")[:90] for r in rows}


def stall_decision(picked: int, backlog: int) -> tuple[str | None, str]:
    """本轮取不到作业时该判定什么（纯函数，便于测试）

    返回 (stop_reason, message)。stop_reason 为 None 表示继续跑。

    v0.2.3 的 bug：先写 `if not l2 and not l3: stop_reason='queue_empty'; break`，
    紧接着又写 `if not l2 and not l3 and count_queue()>0: STALL` —— 第二段永远不可达，
    于是"队列非空却取不到"会被误报成"队列已空"，停滞检测形同虚设。
    """
    if picked > 0:
        return None, ""
    if backlog > 0:
        return "STALL", ("队列非空（%d 条）但本轮取不到作业：可能是优先级/缓存失效/"
                         "补采保护/僵死 RUNNING 挡住了全部候选" % backlog)
    return "queue_empty", "队列已空（确实没有待处理项）"


def run(args) -> dict:
    cfg = ai_runtime_config()
    if not (cfg["configured"] and cfg["enabled"]):
        return {"error": "AI_NOT_CONFIGURED_OR_DISABLED"}
    OUT.mkdir(parents=True, exist_ok=True)
    released = pipeline.release_stale_running(args.stale_minutes)

    usage0 = usage_snapshot()
    remaining = float(usage0.get("remaining_credits") or 0)
    budget = min(args.budget_credits, remaining) if args.budget_credits else remaining
    budget = max(0.0, budget - args.reserve_credits)      # 预留一点，别把当日额度用干

    report: dict = {
        "label": args.label, "started_at": datetime.now(timezone.utc).isoformat(),
        "policy": {
            "workers": args.workers, "max_articles": args.max_articles,
            "budget_credits": round(budget, 2), "reserve_credits": args.reserve_credits,
            "backfill_days_guard": pipeline.backfill_days(),
            "models": cfg["models"], "prompt_version": pipeline.prompts.PROMPT_VERSION,
            "released_stale_running": released,
            "priority": "用户关注/收藏 > NEW/UPDATED > S>A>B>C>U>D > 发布时间新",
        },
        "usage_before": usage0,
        "queue_before": pipeline.queue_status(),
        "cycles": [], "items": [], "stalls": [], "stop_reason": None,
    }

    spent = 0.0
    processed = 0
    ok = fail = skip = partial = 0
    l3_done = 0
    cycle = 0
    t_start = time.time()
    consecutive_fail = 0

    while True:
        cycle += 1
        if args.max_minutes and (time.time() - t_start) / 60.0 >= args.max_minutes:
            report["stop_reason"] = "max_minutes"
            break
        if spent >= budget:
            report["stop_reason"] = "budget_exhausted"
            break
        if args.max_articles and processed >= args.max_articles:
            report["stop_reason"] = "max_articles"
            break

        room = args.max_articles - processed if args.max_articles else args.batch
        batch = max(1, min(args.batch, room))
        # 每轮都重新查队列（SQL 层已排除缓存有效项）→ 不会因为旧列表而停滞
        l2_ids = [] if args.l3_only else pipeline.pick_l2_queue(batch)
        l3_ids = [] if args.l2_only else pipeline.pick_l3_queue(max(1, batch // 2))
        if not l2_ids and not l3_ids:
            # 关键：先判断"是不是真的空了"。
            # v0.2.3 的写法是 `if not l2 and not l3: stop_reason='queue_empty'; break`
            # 紧接着又写 `if not l2 and not l3 and count_queue()>0: STALL` —— 第二段永远不可达，
            # 于是"队列非空却取不到"会被误报为"队列已空"，停滞检测形同虚设。
            backlog = pipeline.count_queue(2) + pipeline.count_queue(3)
            reason, msg = stall_decision(0, backlog)
            if reason == "STALL":
                report["stalls"].append({
                    "cycle": cycle, "reason": "queue_nonempty_but_pick_returned_0",
                    "backlog": backlog, "hint": msg})
            report["stop_reason"] = reason
            print("停止：%s —— %s" % (reason, msg))
            break

        jobs = [(aid, 2) for aid in l2_ids] + [(aid, 3) for aid in l3_ids]
        cyc = {"cycle": cycle, "picked": len(jobs), "ok": 0, "fail": 0, "skip": 0,
               "credits": 0.0, "started": datetime.now(timezone.utc).isoformat()}
        t_cyc = time.time()

        def _one(job):
            aid, level = job
            t0 = time.time()
            r = pipeline.analyze_article(aid, level=level)
            return {"article_id": aid, "level": level, "result": r,
                    "elapsed_ms": int((time.time() - t0) * 1000)}

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
            for out in ex.map(_one, jobs):
                r = out["result"]
                credits = float(r.get("credits") or 0.0)
                spent += credits
                processed += 1
                cyc["credits"] += credits
                rec = {"article_id": out["article_id"], "level": out["level"],
                       "ok": bool(r.get("ok")), "skipped": bool(r.get("skipped")),
                       "credits": round(credits, 4), "elapsed_ms": out["elapsed_ms"],
                       "reason": r.get("reason"), "message": (r.get("message") or "")[:160],
                       "stages": {k: {"ok": v.get("ok"), "skipped": v.get("skipped"),
                                      "reason": (v.get("reason") or "")[:80]}
                                  for k, v in (r.get("stages") or {}).items()}}
                with _lock:
                    report["items"].append(rec)
                if not r.get("ok"):
                    fail += 1
                    cyc["fail"] += 1
                    consecutive_fail += 1
                elif r.get("did_work"):
                    ok += 1
                    cyc["ok"] += 1
                    consecutive_fail = 0
                    if r.get("partial_failure"):
                        partial += 1
                    deep = (r.get("stages") or {}).get("deep") or {}
                    if deep.get("ok") and not deep.get("skipped"):
                        l3_done += 1
                else:
                    skip += 1
                    cyc["skip"] += 1

        cyc["elapsed_s"] = round(time.time() - t_cyc, 1)
        cyc["rate_per_min"] = round(60.0 * (cyc["ok"] + cyc["fail"]) /
                                    max(0.001, cyc["elapsed_s"]), 2)
        cyc["credits"] = round(cyc["credits"], 4)
        report["cycles"].append(cyc)
        print("cycle %-3d picked=%-3d ok=%-3d fail=%-2d skip=%-2d credits=%-7.2f %.1fs (%.1f/min)"
              % (cycle, cyc["picked"], cyc["ok"], cyc["fail"], cyc["skip"],
                 cyc["credits"], cyc["elapsed_s"], cyc["rate_per_min"]))

        if consecutive_fail >= args.max_consecutive_fail:
            report["stop_reason"] = "too_many_consecutive_failures"
            break
        if cyc["picked"] and cyc["ok"] == 0 and cyc["fail"] == 0:
            report["stalls"].append({"cycle": cycle, "reason": "all_skipped_no_progress"})
            report["stop_reason"] = "STALL"
            break

    elapsed = time.time() - t_start
    usage1 = usage_snapshot()
    report.update({
        "finished_at": datetime.now(timezone.utc).isoformat(),
        "elapsed_s": round(elapsed, 1),
        "processed": processed, "ok": ok, "failed": fail, "skipped": skip, "partial": partial,
        "l3_completed": l3_done,
        "credits_spent": round(spent, 4),
        "rate_per_min": round(60.0 * processed / max(0.001, elapsed), 2),
        "success_rate_pct": (round(100.0 * ok / (ok + fail), 1) if (ok + fail) else None),
        "latency_ms_p50": (int(statistics.median([i["elapsed_ms"] for i in report["items"]]))
                           if report["items"] else None),
        "usage_after": usage1,
        "queue_after": pipeline.queue_status(),
    })
    path = OUT / ("queue_drain_%s.json" % args.label)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
    print("\n=== 汇总 ===")
    print("处理 %d 条：ok=%d fail=%d skip=%d（L3 完成 %d）"
          % (processed, ok, fail, skip, l3_done))
    print("花费 %.2f credits（%.1f 秒，%.1f 条/分，成功率 %s%%）"
          % (spent, elapsed, report["rate_per_min"], report["success_rate_pct"]))
    print("停止原因：%s；停滞事件：%s" % (report["stop_reason"], report["stalls"] or "无"))
    print("队列：L2=%s L3=%s（处理后）"
          % (report["queue_after"]["l2_queue"], report["queue_after"]["l3_queue"]))
    print("报告：", path)
    return report


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default=datetime.now().strftime("%H%M%S"))
    ap.add_argument("--max-articles", type=int, default=0)
    ap.add_argument("--budget-credits", type=float, default=0.0)
    ap.add_argument("--reserve-credits", type=float, default=20.0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--batch", type=int, default=6)
    ap.add_argument("--max-minutes", type=float, default=0)
    ap.add_argument("--max-consecutive-fail", type=int, default=8)
    ap.add_argument("--stale-minutes", type=int, default=0,
                    help="启动时把超过 N 分钟未更新的 RUNNING 回收为 PENDING（0=默认 15 分钟）")
    ap.add_argument("--l2-only", action="store_true")
    ap.add_argument("--l3-only", action="store_true")
    a = ap.parse_args()
    a.stale_minutes = a.stale_minutes or None
    r = run(a)
    return 0 if not r.get("error") else 2


if __name__ == "__main__":
    raise SystemExit(main())
