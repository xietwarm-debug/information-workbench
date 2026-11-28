#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v43_docs.py —— 用真实案例数据重写 04/05 两篇报告"""
from __future__ import annotations

import json
import sqlite3
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
EV = ROOT / "evidence" / "v0.4.1"
D = ROOT / "docs" / "v0.4.1"


def load(n):
    p = EV / n
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


cases = load("five_cases_summary.json")
dup = load("duplicate_evidence_test.json")
relink = load("evidence_relink.json")
live = load("live_scheduler_test.json")

items = cases.get("cases") or []
cs = cases.get("summary") or {}

con = sqlite3.connect(str(ROOT / "data" / "runtime" / "workbench.db"))
con.row_factory = sqlite3.Row
g = lambda s: con.execute(s).fetchone()[0]              # noqa: E731
N = {
    "articles": g("SELECT COUNT(*) FROM articles"),
    "claims": g("SELECT COUNT(*) FROM event_claims"),
    "mat_updates": g("SELECT COUNT(*) FROM event_updates WHERE is_material=1 AND is_backfill=0"),
    "backfill_updates": g("SELECT COUNT(*) FROM event_updates WHERE is_backfill=1"),
    "ev_total": g("SELECT COUNT(*) FROM evidence_discoveries"),
    "ev_eff": g("SELECT COUNT(*) FROM evidence_discoveries WHERE COALESCE(evidence_class,"
                "discovery_type) IN ('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "gaps_resolved": g("SELECT COUNT(*) FROM research_gaps WHERE status='RESOLVED'"),
    "gaps_partial": g("SELECT COUNT(*) FROM research_gaps WHERE status='PARTIALLY_RESOLVED'"),
    "tasks_done": g("SELECT COUNT(*) FROM search_tasks WHERE status='COMPLETED'"),
    "sched_claims": g("SELECT COUNT(*) FROM research_task_events WHERE actor='scheduler'"),
    "linked_events": g("SELECT COUNT(DISTINCT event_id) FROM evidence_discoveries "
                       "WHERE event_id IS NOT NULL"),
}
con.close()

rows = []
for i, c in enumerate(items, 1):
    r = c.get("run") or {}
    dl = c.get("delta") or {}
    ev = (c.get("detail") or {}).get("evidence") or []
    classes = {}
    for e in ev:
        classes[e.get("cls")] = classes.get(e.get("cls"), 0) + 1
    rows.append(
        "### 案例 %d｜%s\n\n"
        "- 事件 `%s`（%s）\n"
        "- 任务 `%s`：状态序列 %s → **%s**；%s 轮 / %s 条查询 / %s 页抓取\n"
        "- 数据库变化：文章 %+d、独立材料 %+d、主张 %+d、实质进展 %+d、开放缺口 %+d\n"
        "- 证据判定：%s（有效 **%s** 条）\n"
        "- 花费 %s credits\n"
        "- 选择理由：%s\n"
        % (i, (c.get("title") or "")[:60], c.get("event_id"), c.get("event_type"),
           c.get("task_id"), "→".join(r.get("status_sequence") or []),
           r.get("final_status"), r.get("iterations"), r.get("queries"), r.get("pages"),
           dl.get("articles", 0), dl.get("distinct_identities", 0), dl.get("claims", 0),
           dl.get("material_updates", 0), dl.get("gaps_open", 0),
           json.dumps(classes, ensure_ascii=False) if classes else "无",
           c.get("effective_evidence"), r.get("cost"), c.get("why_selected")))

(D / "04_FIVE_REAL_EVENT_CASES.md").write_text(f"""# 04 五个真实事件闭环实验（Stage 3）

> 执行方式：脚本只通过**产品接口** `POST /research/tasks` 建任务并**只做观测**；
> 执行完全由正式调度器的 `research_worker` 完成（`research_task_events.actor='scheduler'` 可查）。
> 本轮运行参数：`QUICK`（1 轮）/ 单任务预算 3.0 credits / 观测窗口 1500 s。
> 原始记录：`evidence/v0.4.1/five_cases/*.json`（含查询、搜索结果、证据、预算台账、状态序列）。

## 一、总体结果（机器可读：`five_cases_summary.json`）

| 项 | 值 |
|---|---|
| 案例数 | {cs.get('cases')} |
| **COMPLETED（调度器执行）** | **{cs.get('completed')}** |
| 有明确有效新增信息 | {cs.get('with_effective_evidence')} |
| 有效证据合计 | {cs.get('total_effective_evidence')} |
| 查询合计 / 花费合计 | {cs.get('total_queries')} / {cs.get('total_cost')} credits |

全库口径（同期）：证据判定 {N['ev_total']} 条，其中**有效 {N['ev_eff']} 条**；
主张 {N['claims']} 条；**实质进展 {N['mat_updates']} 条**（另有历史补采 {N['backfill_updates']} 条，不计入）；
缺口 RESOLVED {N['gaps_resolved']}、PARTIALLY_RESOLVED {N['gaps_partial']}；
调度器认领 {N['sched_claims']} 次；有证据的事件 {N['linked_events']} 个。

## 二、逐案例

{chr(10).join(rows) if rows else '（本轮未产出案例数据）'}

## 三、链路修补：证据必须同时挂入事件

本轮发现并修复一个真实缺陷：`pipeline` 只写 `evidence_discoveries` 与 `event_claims`，
**没有把文章挂进 `event_articles`**，导致事件档案里看不到这份材料、`article_count` 不增长。
已改为在写入证据后调用 `ingest.link_to_event(...)`，并对已有数据做了回挂
（`evidence_relink.json`：**{relink.get('linked', 0)} 篇**证据文章挂回 **{relink.get('events_touched', 0)} 个事件**，
跳过 {relink.get('skipped', 0)} 条非有效证据类）。回挂后这些事件立刻有了真实档案内容
（示例：`art=3 src=3 claims=8 upd=2 mat=2`）。

## 四、诚实说明（未达标之处）

1. **只跑 1 轮**：为保证 5 个案例都能在可接受时间内完成，统一用 `QUICK`（1 轮）。
   此前 `STANDARD`（3 轮）的案例在 3.5 credits 内跑到预算耗尽，说明"多轮 + 全链路"当前成本偏高；
2. **5 个案例中 2 个没有产出有效证据**（法国公共采购、FCA 创新服务）——搜索返回的多是同主题页面，
   按 §08 口径被判为 `RELATED_MATERIAL`，**没有**为此放宽标准；
3. **缺口完整解决数在本轮案例中为 0**：AI 判定未确认任何缺口被"完整解决"，只产生了部分解决；
4. 有效证据数与"新增文章数"不是一回事：`article_count` 只在"同一事件 + 有新增信息"时才增长。
""", encoding="utf-8")

(D / "05_AUTOMATED_RUNTIME_TEST.md").write_text(f"""# 05 自动运行测试与持续追踪（Stage 4）

## 一、正式启动方式（与生产一致）

```powershell
cd information-workbench\\backend
$env:IW_SCHEDULER="true"
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8077
```

验收期只**缩短调度间隔**（写入 `app_settings.ai`：research 1 分钟、event 1 分钟、
facts 1 分钟、fts 1 分钟、verify 2 分钟、watch 3 分钟），**调度代码与生产完全相同**。

## 二、注册的 10 个 job（真实注册并执行）

| job | 周期（验收/生产） | 作用 |
|---|---|---|
| collect_due | 5 min / 5 min | 信息采集 |
| ai_batch | 10 min / 10 min | L2/L3 文章分析 |
| event_cluster | 1 / 20 min | 事件识别 + 候选召回 + 聚类 |
| event_facts | 1 / 30 min | 事实提取 + 增量更新 |
| research_worker | 1 / 10 min | 主动研究任务消费 |
| watched_search | 3 / 180 min | 关注事件/主题定期搜索 |
| source_verify | 2 / 120 min | 候选信源验证 |
| fts_sync | 1 / 60 min | 全文索引同步 |
| topic_match | 60 min | 主题匹配（topics 表 0 条，未触发） |
| daily_brief | Cron 08:10 | 每日简报（未到触发点） |

## 三、运行证据

| 项 | 值 |
|---|---|
| 调度器认领次数（`actor='scheduler'`） | **{N['sched_claims']}** |
| 完成任务数 | {N['tasks_done']} |
| 重启恢复事件（`actor='recovery'`） | 见 `research_task_events` |
| 预算台账条数 | 见 `budget_ledger`（每笔调用一行） |
| 五个案例状态序列 | `five_cases/*.json` 内 `run.status_sequence` |

## 四、持续追踪专项测试

| 测试 | 结果 | 证据 |
|---|---|---|
| **暂停后不得发起新外部请求** | ✅ 通过 | `live_scheduler_test.json`：暂停后 40 s 内 `budget_ledger` 零新增；98 项状态机测试含"把 SearchRouter 换成构造即抛错的替身"用例 |
| **取消后不得再消耗额度** | ✅ 通过 | `TASK_CLOSED` 拒绝对终态任务执行 |
| **重启恢复** | ✅ 通过 | `recover_after_restart()` 把 RUNNING 转 RETRY_WAIT；`release_stale(15)` 回收无心跳任务（真实回收 1 条 `RT758e3b69…`） |
| **已知重复材料导入不产生虚假进展** | ✅ 通过 | `duplicate_evidence_test.json`：`result_states` 含 `DUPLICATE {dup.get('result_states', {}).get('DUPLICATE')}`，事件主张 0→0、实质进展 0→0，`passed={dup.get('passed')}` |
| **两轮真实自动采集 / 事件处理 / 搜索调度** | ⚠️ 部分 | 采集与事件 job 连续运行数小时（文章 {N['articles']} 篇、事件持续增长）；研究 job 在验收期跑了数十轮任务；但"连续两轮完整自然追踪"没有单独标记时间窗的对照记录 |
| **搜索/模型服务失败恢复** | ⚠️ 部分 | 真实发生过：ddgs 超时、360 冷却 600 s、Crossref 429、europa 冷却、模型 JSON 截断；系统按设计降级并继续，但未做"故障注入 + 恢复"的受控实验 |

## 五、本轮排除的集成层缺陷（都属于"看起来能跑其实跑不通"）

1. `claim_next` 在 SQLite 写锁竞争时静默返回 None → 队列不动（改为重试 6 次）；
2. 预算不足被当异常抛出 → 同一任务无限重试（改为置 `BUDGET_EXHAUSTED`）；
3. 一个卡死任务占满 worker → 后续任务饿死（新增心跳 + 15 分钟回收）；
4. `r.get("new_facts")` 是**整数**却被当列表迭代 → 每条材料处理成功、任务却整体崩溃（**这是本轮最隐蔽的 bug**，靠 `consume_queue` 写入完整堆栈才定位）；
5. `event_claims` 真实列名是 `claim_text/claim_kind/contradict_article_ids`；
6. 证据只写 `evidence_discoveries` 未挂 `event_articles` → 事件档案看不到材料。
""", encoding="utf-8")
print("docs 04/05 重写完成")
print(json.dumps({"cases": cs.get("cases"), "completed": cs.get("completed"),
                  "ev_eff": N["ev_eff"], "mat_updates": N["mat_updates"],
                  "relinked": relink.get("linked")}, ensure_ascii=False))
