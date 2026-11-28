"""v43_relabel.py —— 按新口径改判"零产出却完成"的历史任务，并核查崩溃是否复发"""
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
DB = ROOT / "data" / "runtime" / "workbench.db"
sys.path.insert(0, str(ROOT / "backend"))
from app.research import tasks as T                 # noqa: E402

now = datetime.now(timezone.utc).replace(tzinfo=None)
con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row

rows = [dict(r) for r in con.execute("""
    SELECT t.task_id, t.queries_used, t.new_articles, t.new_evidence,
           (SELECT COUNT(*) FROM search_results r WHERE r.task_id = t.task_id) AS results
    FROM search_tasks t
    WHERE t.status = 'COMPLETED'
      AND COALESCE(t.new_articles,0) = 0
      AND COALESCE(t.new_evidence,0) = 0
      AND (SELECT COUNT(*) FROM search_results r WHERE r.task_id = t.task_id) = 0
""")]
print("零产出的 COMPLETED:", len(rows))
for r in rows:
    T.set_status(r["task_id"], T.FAILED,
                 reason=("历史遗留：完成但零结果/零文章/零证据（独立复核后按新口径改判）"
                         " queries=%s" % r["queries_used"]),
                 actor="v41_repair", force=True)

# 零文章但有结果（被规则/证据判定拒绝）→ 保持 COMPLETED，但标注
soft = [dict(r) for r in con.execute("""
    SELECT t.task_id, t.queries_used,
           (SELECT COUNT(*) FROM search_results r WHERE r.task_id = t.task_id) AS results
    FROM search_tasks t WHERE t.status='COMPLETED' AND COALESCE(t.new_articles,0)=0
""")]
print("完成但未导入文章（有结果）:", len(soft))

# 崩溃是否复发（按状态事件时间判断）
last_fix = "2026-11-28 12:40:00"
rec = [dict(r) for r in con.execute(
    "SELECT task_id, reason, at FROM research_task_events "
    "WHERE reason LIKE '%int%iterable%' ORDER BY id DESC LIMIT 10")]
after = [r for r in rec if str(r["at"]) > last_fix]
print("int 崩溃记录总数:", len(rec), "| 修复后新增:", len(after))
for r in rec[:5]:
    print("  ", r["at"], r["task_id"][:14], (r["reason"] or "")[:60])

status = {r[0]: r[1] for r in con.execute(
    "SELECT status, COUNT(*) FROM search_tasks GROUP BY 1")}
con.close()
out = {"relabelled": len(rows), "completed_without_articles": len(soft),
       "int_crash_total": len(rec), "int_crash_after_fix": len(after),
       "tasks_by_status": status, "generated_at": now.isoformat()}
(ROOT / "evidence" / "v0.4.1" / "status_relabel.json").write_text(
    json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
print(json.dumps(out, ensure_ascii=False))
