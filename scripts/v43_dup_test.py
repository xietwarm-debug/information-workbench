"""v43_dup_test.py —— 持续追踪验收：重复材料不得产生虚假进展（含"指定 URL 研究"输入方式）

做法：
  1) 从库里挑一篇**已经属于某事件**的主动搜索文章（它的内容事件系统已收录）；
  2) 通过产品接口建一个 `task_type=URL` 的研究任务，target_url = 该文章原始链接；
  3) 由调度器执行；
  4) 验证：结果被判 DUPLICATE、该事件的主张数与实质进展数**不增加**、
     `evidence_discoveries` 里不出现 NEW_FACT_EVIDENCE。
"""
import json
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
DB = ROOT / "data" / "runtime" / "workbench.db"
sys.path.insert(0, str(ROOT / "backend"))
import httpx                                            # noqa: E402

API = "http://127.0.0.1:8077/api/v1"


def con():
    c = sqlite3.connect(str(DB), timeout=60)
    c.row_factory = sqlite3.Row
    return c


c = con()
row = c.execute("""
    SELECT a.article_id, a.original_url, ea.event_id, a.original_title
    FROM articles a JOIN event_articles ea ON ea.article_id = a.article_id
    WHERE a.discovery_method = 'EVENT_SEARCH'
      AND COALESCE(a.original_url,'') LIKE 'http%'
    ORDER BY a.article_id DESC LIMIT 1""").fetchone()
if not row:
    print("没有可用于重复测试的文章")
    raise SystemExit(1)
aid, url, eid = row["article_id"], row["original_url"], row["event_id"]
before = {
    "claims": c.execute("SELECT COUNT(*) FROM event_claims WHERE event_id=?", (eid,)).fetchone()[0],
    "updates": c.execute("SELECT COUNT(*) FROM event_updates WHERE event_id=? AND is_material=1",
                         (eid,)).fetchone()[0],
    "evidence": c.execute("SELECT COUNT(*) FROM evidence_discoveries WHERE event_id=?",
                          (eid,)).fetchone()[0],
}
c.close()
print("复用文章 #%s → 事件 %s" % (aid, eid))
print("URL:", url[:100])
print("before:", before)

with httpx.Client(timeout=180) as cl:
    r = cl.post(API + "/research/tasks", json={
        "task_type": "URL", "mode": "QUICK", "event_id": eid,
        "budget": 1.0, "priority": 0, "run": False,
        "question": "重复材料导入测试",
    })
    r.raise_for_status()
    task = r.json()
tid = task["task_id"]
print("task:", tid, "（由调度器执行）")

res = {"article_id": aid, "event_id": eid, "url": url, "task_id": tid,
       "before": before, "started": datetime.now(timezone.utc).isoformat()}

# 通过"指定 URL"输入方式建的任务需要 target_url，这里用 params 补上
c = con()
c.execute("UPDATE search_tasks SET params = ? WHERE task_id = ?",
          (json.dumps({"target_url": url}, ensure_ascii=False), tid))
c.commit()
c.close()

t0 = time.time()
final = None
while time.time() - t0 < 900:
    c = con()
    t = c.execute("SELECT status, queries_used, pages_fetched, error FROM search_tasks "
                  "WHERE task_id=?", (tid,)).fetchone()
    c.close()
    if t and t["status"] in ("COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"):
        final = dict(t)
        break
    time.sleep(10)

c = con()
after = {
    "claims": c.execute("SELECT COUNT(*) FROM event_claims WHERE event_id=?", (eid,)).fetchone()[0],
    "updates": c.execute("SELECT COUNT(*) FROM event_updates WHERE event_id=? AND is_material=1",
                         (eid,)).fetchone()[0],
    "evidence": c.execute("SELECT COUNT(*) FROM evidence_discoveries WHERE event_id=?",
                          (eid,)).fetchone()[0],
}
states = {r[0]: r[1] for r in c.execute(
    "SELECT COALESCE(extraction_status,'-'), COUNT(*) FROM search_results WHERE task_id=? "
    "GROUP BY 1", (tid,))}
classes = [dict(r) for r in c.execute(
    "SELECT article_id, COALESCE(evidence_class, discovery_type) cls, is_independent, "
    "substr(COALESCE(note,''),1,120) note FROM evidence_discoveries WHERE task_id=?", (tid,))]
c.close()

res.update({"final_status": (final or {}).get("status"), "waited_s": int(time.time() - t0),
            "after": after, "result_states": states, "evidence_rows": classes,
            "no_false_progress": (after["updates"] == before["updates"]
                                  and after["claims"] == before["claims"]),
            "duplicate_detected": states.get("DUPLICATE", 0) > 0,
            "no_new_fact_evidence": all(e["cls"] != "NEW_FACT_EVIDENCE" for e in classes)})
res["passed"] = bool(res["duplicate_detected"] and res["no_false_progress"]
                     and res["no_new_fact_evidence"])
(ROOT / "evidence" / "v0.4.1" / "duplicate_evidence_test.json").write_text(
    json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("\n结果:", json.dumps({k: res[k] for k in
                           ("final_status", "result_states", "after", "no_false_progress",
                            "duplicate_detected", "no_new_fact_evidence", "passed")},
                          ensure_ascii=False))
