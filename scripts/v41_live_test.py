"""v41_live_test.py —— 真实调度器 + 真实暂停/恢复 验收测试（不 mock，不用专项处理器）"""
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
DB = ROOT / "data" / "runtime" / "workbench.db"
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "evidence" / "v0.4.1"
OUT.mkdir(parents=True, exist_ok=True)

from app.research import loop, tasks            # noqa: E402


def con():
    c = sqlite3.connect(str(DB), timeout=30)
    c.row_factory = sqlite3.Row
    return c


# 选一个有明确官方来源、跨语言的事件
c = con()
ev = c.execute("""SELECT e.event_id, e.title_zh FROM events e
                  WHERE COALESCE(e.merged_into,'')='' AND e.article_count>=2
                  ORDER BY e.independent_source_count DESC LIMIT 1""").fetchone()
c.close()
print("event:", ev["event_id"], ev["title_zh"])

r = loop.create_task(task_type="GAP_FILL", mode="STANDARD", event_id=ev["event_id"],
                     budget=1.5)
tid = r["task_id"]
print("task:", tid, "status:", r["status"])
log = {"task_id": tid, "event_id": ev["event_id"], "event_title": ev["title_zh"],
       "timeline": [], "started": datetime.now(timezone.utc).isoformat()}


def snap(tag):
    c = con()
    t = c.execute("SELECT status, queries_used, pages_fetched, new_articles, "
                  "new_evidence, actual_cost, current_iteration FROM search_tasks "
                  "WHERE task_id = ?", (tid,)).fetchone()
    led = c.execute("SELECT COUNT(*) FROM budget_ledger WHERE task_id = ?", (tid,)).fetchone()[0]
    c.close()
    row = {"at": datetime.now(timezone.utc).isoformat(), "tag": tag,
           "status": t["status"], "queries": t["queries_used"], "pages": t["pages_fetched"],
           "articles": t["new_articles"], "evidence": t["new_evidence"],
           "cost": round(t["actual_cost"] or 0, 3), "ledger_rows": led}
    log["timeline"].append(row)
    print("  [%s] status=%s q=%s pages=%s art=%s ev=%s cost=%s ledger=%s"
          % (tag, row["status"], row["queries"], row["pages"], row["articles"],
             row["evidence"], row["cost"], row["ledger_rows"]))
    return row


print("\n--- 等待调度器自动认领（最多 150s，不允许手动调用处理器）---")
claimed = False
for i in range(30):
    time.sleep(5)
    c = con()
    st = c.execute("SELECT status FROM search_tasks WHERE task_id = ?", (tid,)).fetchone()[0]
    c.close()
    if tasks.norm(st) == "RUNNING":
        claimed = True
        print("  调度器已认领（第 %ds）" % ((i + 1) * 5))
        break
log["claimed_by_scheduler"] = claimed
before = snap("claimed")

# 让它跑一会儿产生真实外部请求，然后暂停
time.sleep(35)
tasks.pause(tid, "验收：测试暂停")
paused = snap("paused")
print("--- 暂停后观察 40s：不得再有新的外部请求 ---")
time.sleep(40)
after = snap("after_pause_wait")
log["no_new_external_calls_while_paused"] = (
    after["ledger_rows"] == paused["ledger_rows"])
log["pause_test_passed"] = bool(log["no_new_external_calls_while_paused"])

# 恢复
tasks.resume(tid)
print("--- 已恢复，等待下一轮认领 ---")
resumed = snap("resumed")
for i in range(24):
    time.sleep(5)
    c = con()
    st = c.execute("SELECT status FROM search_tasks WHERE task_id = ?", (tid,)).fetchone()[0]
    c.close()
    if tasks.norm(st) in ("RUNNING", "COMPLETED", "BUDGET_EXHAUSTED"):
        break
final = snap("final")
log["finished_at"] = datetime.now(timezone.utc).isoformat()

c = con()
log["state_events"] = [dict(x) for x in c.execute(
    "SELECT from_status, to_status, actor, reason FROM research_task_events "
    "WHERE task_id = ? ORDER BY id", (tid,))]
log["budget_by_kind"] = [dict(x) for x in c.execute(
    "SELECT kind, COUNT(*) calls, ROUND(SUM(estimated),3) est, ROUND(SUM(actual),3) act, "
    "SUM(confirmed) conf, SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) failed "
    "FROM budget_ledger WHERE task_id = ? GROUP BY kind", (tid,))]
log["evidence"] = [dict(x) for x in c.execute(
    "SELECT article_id, COALESCE(evidence_class, discovery_type) cls, is_independent, "
    "judged_by, substr(COALESCE(note,''),1,160) note FROM evidence_discoveries "
    "WHERE task_id = ?", (tid,))]
log["articles"] = [dict(x) for x in c.execute(
    "SELECT article_id, substr(original_title,1,90) title, published_at, "
    "published_at_source, search_provider, search_result_id, extraction_status "
    "FROM articles WHERE search_task_id = ?", (tid,))]
c.close()

(OUT / "live_scheduler_test.json").write_text(
    json.dumps(log, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("\n=== 结果 ===")
print("claimed_by_scheduler:", claimed)
print("pause stopped external calls:", log["pause_test_passed"])
print("final:", final)
print("evidence rows:", len(log["evidence"]))
print("saved:", OUT / "live_scheduler_test.json")
