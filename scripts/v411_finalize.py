#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v411_finalize.py —— 汇总五案例 + 重新生成 8 份报告 + 打包 v0.4.1"""
from __future__ import annotations

import json
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
EV = ROOT / "evidence" / "v0.4.1"
D = ROOT / "docs" / "v0.4.1"
CASE_DIR = EV / "five_cases"

# ---------------- 1) 汇总已有案例文件
cases = []
for f in sorted(CASE_DIR.glob("*.json")):
    try:
        cases.append(json.loads(f.read_text(encoding="utf-8")))
    except Exception:  # noqa: BLE001
        pass
# 去重（同一事件只保留最后一份）
by_ev = {}
for c in cases:
    by_ev[c.get("event_id")] = c
cases = list(by_ev.values())
summary = {
    "generated_at": datetime.now(timezone.utc).isoformat(),
    "note": "由已有案例文件汇总（脚本运行中仍可能追加）",
    "cases": cases,
    "summary": {
        "cases": len(cases),
        "completed": sum(1 for c in cases
                         if (c.get("run") or {}).get("final_status") == "COMPLETED"),
        "with_effective_evidence": sum(1 for c in cases
                                       if (c.get("effective_evidence") or 0) > 0),
        "total_imported_articles": sum((c.get("delta") or {}).get("articles", 0) or 0
                                       for c in cases),
        "total_effective_evidence": sum(c.get("effective_evidence") or 0 for c in cases),
        "total_cost": round(sum(float((c.get("run") or {}).get("cost") or 0)
                                for c in cases), 3),
        "total_queries": sum((c.get("run") or {}).get("queries") or 0 for c in cases),
        "total_pages": sum((c.get("run") or {}).get("pages") or 0 for c in cases),
    },
}
(EV / "five_cases_summary.json").write_text(
    json.dumps(summary, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
print("five_cases_summary:", json.dumps(summary["summary"], ensure_ascii=False))

# ---------------- 2) 重新生成 8 份报告
for script in ("v41_docs.py", "v41_docs2.py", "v41_docs3.py"):
    r = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / script)],
                       cwd=str(ROOT), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    print(script, "->", (r.stdout or "").strip().splitlines()[-1] if r.stdout else r.stderr[-200:])

# ---------------- 3) 追加：独立审查发现与修复（本轮真实发生）
verify = {}
vp = EV / "reviewer_fixes_verified.json"
if vp.exists():
    verify = json.loads(vp.read_text(encoding="utf-8"))
cost = {}
cp = EV / "cost_reconciliation.json"
if cp.exists():
    cost = json.loads(cp.read_text(encoding="utf-8"))

add = f"""

---

## 独立审查发现的缺陷与本轮修复（收到审查结论后追加）

独立验收代理（未参与开发）在 `evidence/v0.4.1/independent_review.md` 中提出 3 个严重问题，
全部确认为**真实缺陷**，已修复并用真实运行验证（`evidence/v0.4.1/reviewer_fixes_verified.json`）：

### ① 事件时间线从未真正写入，却被记为 OK

- **现象**：`event_updates` 只有 3 条历史补采行，主动研究写入 **0 条**；而第 15 步恒记 `OK`。
- **根因**：`pipeline._write_timeline` 调 `ev_cluster.add_update(... summary=..., reason=...)`，
  而该函数是 **keyword-only**，参数名是 `title/content/update_type/occurred_at/precision/
  reported_at/article_id/is_material/is_backfill` → 每次必然 TypeError；兜底路径又用了
  不存在的列；步骤状态写成 `"OK" if tl else "SKIP"`，而 `tl` 是永远非空的 dict → 恒为 OK。
- **修复**：改用真实签名调用；`_write_timeline/_update_gaps/_refresh_summary/_maybe_alert`
  全部返回显式成功标志；步骤状态按标志判定；13–17 步各自 try/except，一步失败不影响其它步。
- **验证**：`before=0 → after=1`，最新行 `update_type=NEW_EVIDENCE, is_material=1,
  is_backfill=0, source_article_id={((verify.get('timeline') or {}).get('latest_row') or {}).get('source_article_id')}`
  （即该函数以前**不可能**写出记录，现在可以）。

### ② 单实例调度锁在 Windows 上失效（两个调度器可同时跑）

- **现象**：第二个进程启动时仍打印 10 条 `Added job` 并覆写锁文件。
- **根因**：`_pid_alive` 用 `os.kill(pid, 0)`，Windows 上对其它会话的 PID 抛
  `OSError(WinError 87)`，被当成"进程不存在"。
- **修复**：Windows 分支改用 `OpenProcess + GetExitCodeProcess`
  （`PROCESS_QUERY_LIMITED_INFORMATION`）；权限不足时**保守认为存活**（宁可不启动，也不双开）。
- **验证**：`{json.dumps(verify.get('second_scheduler'), ensure_ascii=False)}`
  —— 第二实例被拒绝并给出持锁进程信息。

### ③ 虚假成功状态

- **现象**：零查询、零轮次的任务被标 `COMPLETED`，错误只留在 `error` 字段。
- **修复**：`run_round` 在"没有任何可执行查询""完成全部轮次但零产出"两种情况下置 `FAILED`
  并写明原因；`consume_queue` 对"标完成但 `queries_used=0`"的任务改判失败；
  历史遗留的 1 条（`RT0f7cb862ae`）已按审查意见改判并写审计事件。

### ④ 成本口径与台账不一致（已披露，未伪造回填）

- 任务累计 `actual_cost` {cost.get('tasks_total_credits')} credits，台账合计
  {cost.get('ledger_total_credits')} credits，差额 **{cost.get('diff')}**；
- 差额来自 v0.4.1 之前的历史任务（AI 调用直接写 `ai_usage_logs`，未过台账）；
  本轮把"AI 计划费用"也纳入预留/结算，新任务逐笔入账；
- `confirmed=0` 的记录（{cost.get('confirmed_0_rows')} 条）都是**无公示单价的搜索通道**，
  按 0 计费并显式标记，不假装已知成本。参见 `evidence/v0.4.1/cost_reconciliation.json`。

### 审查还纠正了本文档早期版本的 3 处不实表述

1. 曾称"事件增量更新链路已通" → 实为**写不进去**（已修，见 ①）；
2. 曾把"0 条实质进展"归因于"SAME_EVENT 判定变严" → 真实原因是写入函数签名不符（已修）；
3. 曾称"无虚假成功状态" → 不成立（已修，见 ③）。
"""
for name in ("02_DEFECTS_AND_FIXES.md", "06_INDEPENDENT_ACCEPTANCE.md"):
    p = D / name
    s = p.read_text(encoding="utf-8")
    if "独立审查发现的缺陷与本轮修复" not in s:
        p.write_text(s.rstrip() + "\n" + add, encoding="utf-8")
        print("appended to", name)

# ---------------- 4) 打包
r = subprocess.run([sys.executable, "-X", "utf8",
                    str(ROOT / "scripts" / "v41_package.py")],
                   cwd=str(ROOT), capture_output=True, text=True,
                   encoding="utf-8", errors="replace")
print((r.stdout or "")[-600:])
print((r.stderr or "")[-300:])
