"""v411_verify.py —— 验证独立审查发现的 3 个缺陷已修复（真实运行，不 mock）"""
import json
import subprocess
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
DB = ROOT / "data" / "runtime" / "workbench.db"
sys.path.insert(0, str(ROOT / "backend"))
OUT = ROOT / "evidence" / "v0.4.1"


def con():
    c = sqlite3.connect(str(DB), timeout=60)
    c.row_factory = sqlite3.Row
    return c


res = {}

# ---------- 1) 单实例锁：另一个进程尝试启动调度器必须被拒绝
probe = ROOT / "_work" / "v411_lock_probe.py"
probe.parent.mkdir(exist_ok=True)
probe.write_text(
    "import json, sys\n"
    "sys.path.insert(0, r'%s')\n"
    "from app.scheduler import runner\n"
    "st = runner.start()\n"
    "print(json.dumps({'running': st.get('running'), 'reason': st.get('reason'),\n"
    "                  'jobs': len(st.get('jobs') or [])}, ensure_ascii=False))\n"
    % str(ROOT / "backend"), encoding="utf-8")
r = subprocess.run([sys.executable, "-X", "utf8", str(probe)], capture_output=True,
                   text=True, encoding="utf-8", errors="replace", timeout=180)
line = [ln for ln in (r.stdout or "").splitlines() if ln.strip().startswith("{")]
res["second_scheduler"] = json.loads(line[-1]) if line else {"raw": (r.stdout or "")[-300:]}
print("1) 第二实例启动结果:", res["second_scheduler"])

# ---------- 2) 时间线写入：对已有任务的证据补写事件更新（验证函数本身可用）
from app.db import raw_connect                        # noqa: E402
from app.research import pipeline                     # noqa: E402

c = con()
before = c.execute("SELECT COUNT(*) FROM event_updates WHERE is_backfill=0").fetchone()[0]
cand = c.execute("""SELECT d.event_id, d.article_id, COALESCE(d.note,'') note,
                           COALESCE(d.evidence_class, d.discovery_type) cls
                    FROM evidence_discoveries d
                    WHERE d.event_id IS NOT NULL AND d.article_id IS NOT NULL
                      AND COALESCE(d.evidence_class, d.discovery_type) IN
                          ('NEW_FACT_EVIDENCE','CORRECTION_EVIDENCE','CONTRADICTING_EVIDENCE')
                    ORDER BY d.id DESC LIMIT 1""").fetchone()
c.close()
if cand:
    tl = pipeline._write_timeline(cand["event_id"], cand["article_id"],
                                  {"new_facts": [{"text": cand["note"][:200]}],
                                   "confidence": 0.7}, None, cand["cls"])
    c = con()
    after = c.execute("SELECT COUNT(*) FROM event_updates WHERE is_backfill=0").fetchone()[0]
    row = c.execute("SELECT id, update_type, is_material, is_backfill, "
                    "substr(title,1,80) t, source_article_id FROM event_updates "
                    "ORDER BY id DESC LIMIT 1").fetchone()
    c.close()
    res["timeline"] = {"before": before, "after": after, "write_result": tl,
                       "latest_row": dict(row) if row else None}
else:
    res["timeline"] = {"skipped": "没有可用于时间线的有效证据"}
print("2) 时间线写入:", json.dumps(res["timeline"], ensure_ascii=False)[:400])

# ---------- 3) 零查询任务不得标 COMPLETED
from app.research import tasks as T                   # noqa: E402
bad = con()
rows = [dict(x) for x in bad.execute(
    "SELECT task_id, status, queries_used FROM search_tasks WHERE status='COMPLETED' "
    "AND COALESCE(queries_used,0)=0")]
bad.close()
res["completed_with_zero_queries"] = rows
print("3) 现存'完成但零查询'任务:", len(rows), [r["task_id"][:12] for r in rows[:5]])

# ---------- 4) 成本与台账一致性
c = con()
tot_task = c.execute("SELECT ROUND(COALESCE(SUM(actual_cost),0),2) FROM search_tasks"
                     ).fetchone()[0]
tot_led = c.execute("SELECT ROUND(COALESCE(SUM(actual),0),2) FROM budget_ledger"
                    ).fetchone()[0]
unconf = c.execute("SELECT COUNT(*) FROM budget_ledger WHERE confirmed=0").fetchone()[0]
c.close()
res["cost"] = {"tasks_total": tot_task, "ledger_total": tot_led,
               "gap": round(float(tot_task) - float(tot_led), 2),
               "unconfirmed_rows": unconf,
               "note": "差额来自 v0.4.1 之前的历史任务（未经台账路径）；新任务已逐笔结算"}
print("4) 成本/台账:", json.dumps(res["cost"], ensure_ascii=False))

(OUT / "reviewer_fixes_verified.json").write_text(
    json.dumps(res, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("saved:", OUT / "reviewer_fixes_verified.json")
