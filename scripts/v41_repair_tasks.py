#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v41_repair_tasks.py —— 清理历史残留的 RUNNING / QUEUED 研究任务（v0.4.1 审计修复）

背景
----
v0.4.1 之前任务状态机没有真正的执行权：进程退出后 `search_tasks` 里会残留
`RUNNING`（没有终态、也没有心跳）与 `QUEUED`（v0.4.1 已改名 `PENDING`）记录，
调度器既不会重试也不会回收，前端就永远显示"进行中"。

修复规则
--------
1) `RUNNING` 且 `started_at` 距今超过 2 小时（默认，可用 --hours 调）：
   视为进程中断残留 → 用 `app.research.tasks.set_status()` 转到 `RETRY_WAIT`
   （该函数会写 `research_task_events` 审计事件，actor=脚本名）。
   补充判据（这轮实测必须的）：`RUNNING` 但连续 --orphan-minutes（默认 15）分钟
   没有任何 `budget_ledger` / `research_task_events` 活动 —— 活着的工作者每次
   SEARCH/FETCH/AI 调用都会记账，静默这么久只能是认领它的进程已经死了；
   这类任务不会自己结束、也不会被自动重试，同样转 `RETRY_WAIT`。
   `started_at` 为空 / 无法解析的 RUNNING 不做猜测，只记录在报告里等人工判断。
2) `QUEUED` → `PENDING`（v0.4.1 统一状态名）。
   注意：`tasks.set_status()` 内部有 `norm()`，会把 QUEUED 归一成 PENDING，
   于是 from==to 直接走 noop、**不会真正改库**，所以这里用一条显式 UPDATE，
   并自己补写一条 `research_task_events`（from_status=QUEUED, to_status=PENDING）。
3) `RETRY_WAIT` 额外给一个冷却窗口（默认 30 分钟），避免刚修好就被调度器立刻
   重新认领、重复烧钱。

⚠ 时钟域：库内 `started_at` / `at` 等全部是 **UTC（naive）**。拿本地时间
（Asia/Shanghai，UTC+8）直接去减 `started_at` 会凭空多出 8 小时，把"刚刚开始
跑的任务"误判成"8 小时前的残留"。本脚本一律按 UTC 比较。

用法
----
    python -X utf8 scripts/v41_repair_tasks.py
    python -X utf8 scripts/v41_repair_tasks.py --dry-run
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "runtime" / "workbench.db"
DEFAULT_OUT = ROOT / "evidence" / "v0.4.1" / "task_repair.json"
ACTOR = "v41_repair"


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _parse_dt(v) -> datetime | None:
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.replace(tzinfo=None) if v.tzinfo else v
    s = str(v).strip()
    if not s:
        return None
    s = s.replace("T", " ").replace("Z", "")
    for fmt, n in (("%Y-%m-%d %H:%M:%S.%f", 26), ("%Y-%m-%d %H:%M:%S", 19),
                   ("%Y-%m-%d %H:%M", 16), ("%Y-%m-%d", 10)):
        try:
            return datetime.strptime(s[:n], fmt)
        except ValueError:
            continue
    try:
        return datetime.fromisoformat(s)
    except Exception:  # noqa: BLE001
        return None


def main() -> int:
    ap = argparse.ArgumentParser(description="v0.4.1 任务状态残留修复")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--hours", type=float, default=2.0,
                    help="RUNNING 超过多少小时算残留（默认 2，任务书阈值；库内时间为 UTC）")
    ap.add_argument("--orphan-minutes", type=float, default=15.0,
                    help="RUNNING 静默多少分钟（无 budget_ledger/审计事件活动）判为孤儿"
                         "（默认 15；0 表示关闭该判据）")
    ap.add_argument("--cooldown-minutes", type=float, default=30.0,
                    help="转 RETRY_WAIT 后的冷却时间（默认 30 分钟，0 表示不设）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    db_path = Path(args.db)
    if not db_path.exists():
        print("[FATAL] 数据库不存在：%s" % db_path)
        return 2
    # 必须在 import app.* 之前设好，config 在导入期就读环境变量
    os.environ["IW_DB_PATH"] = str(db_path)
    os.environ.setdefault("IW_SCHEDULER", "false")
    sys.path.insert(0, str(ROOT / "backend"))

    from app.research import tasks as tasks_mod   # noqa: PLC0415

    started_at = _now()
    tasks_mod.ensure_indexes()

    con = sqlite3.connect(str(db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.isolation_level = None

    def snapshot() -> dict[str, int]:
        return {r[0]: r[1] for r in con.execute(
            "SELECT status, COUNT(*) FROM search_tasks GROUP BY 1 ORDER BY 1")}

    before = snapshot()
    rows = [dict(r) for r in con.execute(
        "SELECT task_id, status, started_at, created_at, attempts, next_run_at "
        "FROM search_tasks WHERE status IN ('RUNNING','QUEUED','RETRY_WAIT') "
        "ORDER BY created_at")]
    events_before = int(con.execute("SELECT COUNT(*) FROM research_task_events")
                        .fetchone()[0])

    stale_running, orphan_running, fresh_running, unknown_running = [], [], [], []
    for r in rows:
        if r["status"] != "RUNNING":
            continue
        st = _parse_dt(r["started_at"])
        if st is None:
            unknown_running.append({**r, "reason": "STARTED_AT_MISSING_OR_UNPARSABLE"})
            continue
        age_h = (started_at - st).total_seconds() / 3600.0
        # 活性证据：预算台账与审计事件是执行中的副作用，活着的工作者一定会留下记录
        led = con.execute("SELECT MAX(at), COUNT(*) FROM budget_ledger WHERE task_id = ?",
                          (r["task_id"],)).fetchone()
        ev = con.execute("SELECT MAX(at) FROM research_task_events WHERE task_id = ?",
                         (r["task_id"],)).fetchone()
        last_at = max([x for x in (_parse_dt(led[0]), _parse_dt(ev[0]), st)
                       if x is not None])
        idle_min = (started_at - last_at).total_seconds() / 60.0
        item = {**r, "started_at_parsed": st.isoformat(sep=" "),
                "age_hours": round(age_h, 2),
                "last_activity_at": last_at.isoformat(sep=" "),
                "idle_minutes": round(idle_min, 1),
                "ledger_rows": int(led[1] or 0)}
        # 判定 1（任务书阈值）：启动超过 N 小时
        # 判定 2（孤儿）：超过 orphan_minutes 没有任何预算台账/审计事件活动
        #        —— 活着的工作者每次搜索/抓取/AI 调用都会写 budget_ledger，静默这么久
        #           不可能还在跑（进程已死，不会自己结束也不会重试）
        if age_h > args.hours:
            item["rule"] = "STALE_BY_AGE"
            stale_running.append(item)
        elif args.orphan_minutes > 0 and idle_min > args.orphan_minutes:
            item["rule"] = "ORPHAN_NO_ACTIVITY"
            orphan_running.append(item)
        else:
            fresh_running.append(item)

    to_convert = stale_running + orphan_running
    converted, failed = [], []
    for item in to_convert:
        tid = item["task_id"]
        reason = ("历史残留 RUNNING（%s）：started_at=%s，最近活动=%s（静默 %.0f 分钟），"
                  "无终态、无心跳，转重试等待（v0.4.1 修复；阈值 started_at>%.1fh 或 静默>%.0fmin）"
                  % (item["rule"], item["started_at"], item["last_activity_at"],
                     item["idle_minutes"], args.hours, args.orphan_minutes))
        if args.dry_run:
            converted.append({**item, "to": "RETRY_WAIT", "applied": False,
                              "reason_text": reason[:380]})
            continue
        # 落地前再核一次：避免把刚刚复活（被别的 worker 认领/写台账）的任务按旧快照改掉
        cur_led = con.execute("SELECT MAX(at) FROM budget_ledger WHERE task_id = ?",
                              (tid,)).fetchone()
        cur_ev = con.execute("SELECT MAX(at) FROM research_task_events WHERE task_id = ?",
                             (tid,)).fetchone()
        fresh_times = [x for x in (_parse_dt(cur_led[0]), _parse_dt(cur_ev[0]))
                       if x is not None]
        if fresh_times and (started_at - max(fresh_times)).total_seconds() / 60.0 \
                < args.orphan_minutes:
            item = {**item, "skipped": "ACTIVITY_DETECTED_BEFORE_WRITE"}
            fresh_running.append(item)
            continue
        res = tasks_mod.set_status(tid, tasks_mod.RETRY_WAIT, reason=reason, actor=ACTOR)
        rec = {**item, "to": "RETRY_WAIT", "set_status": res,
               "reason_text": reason[:380]}
        if not res.get("ok"):
            failed.append(rec)
            continue
        # set_status 只改状态/时间戳，不排下一次执行时间；给个冷却窗口防止立刻被重新认领
        if args.cooldown_minutes > 0:
            nxt = (started_at + timedelta(minutes=args.cooldown_minutes)).isoformat(sep=" ")
            con.execute("UPDATE search_tasks SET next_run_at = ? WHERE task_id = ?",
                        (nxt, tid))
            rec["next_run_at"] = nxt
        converted.append(rec)

    renamed = []
    for r in [x for x in rows if x["status"] == "QUEUED"]:
        tid = r["task_id"]
        reason = "历史状态名 QUEUED → PENDING（v0.4.1 状态机统一命名）"
        if args.dry_run:
            renamed.append({**r, "to": "PENDING", "applied": False})
            continue
        con.execute("BEGIN IMMEDIATE")
        try:
            cur = con.execute(
                "UPDATE search_tasks SET status = 'PENDING' "
                "WHERE task_id = ? AND status = 'QUEUED'", (tid,))
            if cur.rowcount:
                con.execute(
                    "INSERT INTO research_task_events(task_id, from_status, to_status, "
                    "reason, actor, at) VALUES(?,?,?,?,?,?)",
                    (tid, "QUEUED", "PENDING", reason[:380], ACTOR,
                     started_at.isoformat(sep=" ")))
            con.execute("COMMIT")
            renamed.append({**r, "to": "PENDING", "applied": bool(cur.rowcount)})
        except Exception as e:  # noqa: BLE001
            con.execute("ROLLBACK")
            failed.append({**r, "to": "PENDING", "error": str(e)[:200]})

    after = snapshot()
    events_after = int(con.execute("SELECT COUNT(*) FROM research_task_events")
                       .fetchone()[0])
    # 校验：残留是否清零（RETRY_WAIT 属于"已回收、等重试"，不是残留）
    post = {
        "RUNNING": int(con.execute("SELECT COUNT(*) FROM search_tasks "
                                   "WHERE status='RUNNING'").fetchone()[0]),
        "QUEUED": int(con.execute("SELECT COUNT(*) FROM search_tasks "
                                  "WHERE status='QUEUED'").fetchone()[0]),
        "PENDING": int(con.execute("SELECT COUNT(*) FROM search_tasks "
                                   "WHERE status='PENDING'").fetchone()[0]),
        "RETRY_WAIT": int(con.execute("SELECT COUNT(*) FROM search_tasks "
                                      "WHERE status='RETRY_WAIT'").fetchone()[0]),
    }
    audit_rows = [dict(r) for r in con.execute(
        "SELECT task_id, from_status, to_status, actor, at FROM research_task_events "
        "WHERE actor = ? ORDER BY id", (ACTOR,))]
    # 所有运行批次都能从审计事件里还原（重复跑一次也是 0 变更，但历史留痕不会丢）
    runs_from_events: list[dict] = []
    for at in sorted({r["at"] for r in audit_rows}):
        grp = [r for r in audit_rows if r["at"] == at]
        runs_from_events.append({
            "run_at": at,
            "running_to_retry_wait": sum(1 for r in grp if r["to_status"] == "RETRY_WAIT"),
            "queued_to_pending": sum(1 for r in grp if r["to_status"] == "PENDING"),
            "task_ids": [r["task_id"] for r in grp],
        })
    con.close()

    report = {
        "generated_at": started_at.isoformat() + "Z",
        "script": "scripts/v41_repair_tasks.py",
        "version": "v0.4.1",
        "dry_run": bool(args.dry_run),
        "db": str(db_path),
        "policy": {
            "running_stale_hours": args.hours,
            "running_orphan_minutes": args.orphan_minutes,
            "retry_wait_cooldown_minutes": args.cooldown_minutes,
            "queued_rename_target": "PENDING",
            "actor": ACTOR,
            "clock": ("库内所有时间戳都是 UTC（naive），本脚本一律按 UTC 比较；"
                      "不要拿本地时间直接减 started_at，否则 09:02Z 会被当成 8 小时前"),
        },
        "before": before,
        "after": after,
        "post_check": post,
        "running_total": len([x for x in rows if x["status"] == "RUNNING"]),
        "running_stale_by_age": len(stale_running),
        "running_orphan_no_activity": len(orphan_running),
        "running_kept_alive": [dict(x) for x in fresh_running],
        "running_unknown_started_at": unknown_running,
        "converted_to_retry_wait": converted,
        "queued_renamed_to_pending": renamed,
        "failures": failed,
        "events_written_total": events_after - events_before,
        "events_by_script_actor": audit_rows,
        "runs_from_events": runs_from_events,
        "notes": [
            ("tasks.set_status 内部 norm() 把 QUEUED 归一成 PENDING，所以 QUEUED→PENDING "
             "走 set_status 只会 noop、库里的值不会变；本脚本改用显式 UPDATE + 手写审计事件。"),
            ("set_status 只写状态与时间戳，不排 next_run_at；为了不让调度器在一个周期内"
             "又把同一批任务重新认领（重复失败/重复花钱），脚本补写 next_run_at 冷却窗口。"),
            ("RUNNING 但 started_at 为空的任务无法判断是不是残留，按“不猜”原则原样保留并记录。"),
            ("孤儿判据（ORPHAN_NO_ACTIVITY）：活着的工作者每次 SEARCH/FETCH/AI 调用都会写 "
             "budget_ledger、每次状态变更都会写 research_task_events；RUNNING 却连续 "
             "N 分钟一条都没有，说明认领它的进程已经死了（这类任务永远不会自己结束，"
             "也不会被自动重试）。落地前还会再查一次最新活动，避免误伤别的 worker 刚复活的任务。"),
        ],
        "audit_scope_note": ("Stage 0 审计快照记录 RUNNING=5 / QUEUED=23（合计 28 条残留）；"
                             "修复前实际分布见 before——这期间有调度器在实时消费，"
                             "QUEUED 被认领后落到 RETRY_WAIT，所以 28 条的集合没变、"
                             "状态分布在变（这也是为什么脚本落地前要复核活跃度）。"),
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                        encoding="utf-8")

    print("=" * 72)
    print("v0.4.1 任务状态残留修复%s" % ("（dry-run，未写库）" if args.dry_run else ""))
    print("=" * 72)
    print("修复前:", before)
    print("修复后:", after)
    print("RUNNING 总数=%d  超 %.1fh=%d  孤儿(静默>%.0fmin)=%d  仍在跑(保留)=%d  started_at 缺失=%d"
          % (report["running_total"], args.hours, len(stale_running),
             args.orphan_minutes, len(orphan_running), len(fresh_running),
             len(unknown_running)))
    print("RUNNING→RETRY_WAIT: %d 条" % len(converted))
    for c in converted:
        print("   %-22s 规则=%-18s started=%s 最近活动=%s 静默=%.0fmin%s"
              % (c.get("task_id"), c.get("rule"), c.get("started_at"),
                 c.get("last_activity_at"), c.get("idle_minutes") or 0,
                 ("  next_run_at=" + str(c.get("next_run_at"))) if c.get("next_run_at") else ""))
    for k in fresh_running:
        print("   保留 %-19s started=%s 最近活动=%s 静默=%.0fmin"
              % (k.get("task_id"), k.get("started_at"), k.get("last_activity_at"),
                 k.get("idle_minutes") or 0))
    print("QUEUED→PENDING: %d 条（dry-run 时为待改条数 %d）"
          % (len([r for r in renamed if r.get("applied")]), len(renamed)))
    print("失败: %d 条 %s" % (len(failed), failed if failed else ""))
    print("research_task_events 新增: %d 条（actor=%s 累计: %d）"
          % (report["events_written_total"], ACTOR, len(audit_rows)))
    if runs_from_events:
        print("历史批次（从审计事件还原）:")
        for r in runs_from_events:
            print("   %s  RUNNING→RETRY_WAIT=%d  QUEUED→PENDING=%d"
                  % (r["run_at"], r["running_to_retry_wait"], r["queued_to_pending"]))
    print("复检:", post)
    print("证据文件: %s" % out_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
