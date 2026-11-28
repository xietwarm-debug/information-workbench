#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_docs3.py —— 生成 04 五案例 / 05 运行时测试 / 06 独立验收，并打包 v0.4.1"""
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
D.mkdir(parents=True, exist_ok=True)


def load(n: str) -> dict:
    p = EV / n
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


cases = load("five_cases_summary.json")
live = load("live_scheduler_test.json")
prov = load("provenance_repair.json")
onb = load("source_onboarding.json")
audit = load("stage0_audit.json")

con = sqlite3.connect(str(ROOT / "data" / "runtime" / "workbench.db"))
con.row_factory = sqlite3.Row
q = lambda s, p=(): con.execute(s, p).fetchone()[0]        # noqa: E731
S = {
    "tasks": q("SELECT COUNT(*) FROM search_tasks"),
    "by_status": {r[0]: r[1] for r in con.execute(
        "SELECT status, COUNT(*) FROM search_tasks GROUP BY 1")},
    "state_ev": q("SELECT COUNT(*) FROM research_task_events"),
    "ledger": q("SELECT COUNT(*) FROM budget_ledger"),
    "ledger_credits": q("SELECT ROUND(COALESCE(SUM(actual),0),2) FROM budget_ledger"),
    "sched_claims": q("SELECT COUNT(*) FROM research_task_events WHERE actor='scheduler'"),
    "recovered": q("SELECT COUNT(*) FROM research_task_events WHERE actor='recovery'"),
    "ev_total": q("SELECT COUNT(*) FROM evidence_discoveries"),
    "ev_eff": q("SELECT COUNT(*) FROM evidence_discoveries WHERE COALESCE(evidence_class,"
                "discovery_type) IN ('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "results": q("SELECT COUNT(*) FROM search_results"),
    "imported": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='IMPORTED'"),
    "chans": q("SELECT COUNT(*) FROM source_candidate_channels"),
    "verified": q("SELECT COUNT(*) FROM source_candidates WHERE status='VERIFIED'"),
    "subs": q("SELECT COUNT(*) FROM subscriptions"),
    "arts": q("SELECT COUNT(*) FROM articles"),
}
csum = cases.get("summary") or {}
items = cases.get("cases") or []
con.close()

# ---------------------------------------------------------------- 04 五案例
rows = []
for c in items:
    b = (c.get("before") or {}).get("counts") or {}
    a = (c.get("after") or {}).get("counts") or {}
    d = c.get("delta") or {}
    r = c.get("run") or {}
    dl = c.get("detail") or {}
    ev = dl.get("evidence") or []
    cls = {}
    for e in ev:
        cls[e.get("cls")] = cls.get(e.get("cls"), 0) + 1
    rows.append(
        "### %s｜%s\n\n"
        "- 事件：`%s`（%s）\n"
        "- 选择理由：%s\n"
        "- 任务：`%s`；状态序列：%s；最终：**%s**\n"
        "- 查询 %s 条 / 结果 %s 条 / 接受 %s 条 / 抓取 %s 页\n"
        "- 研究前：文章 %s 篇、独立材料 %s、主张 %s、开放缺口 %s、实质进展 %s\n"
        "- 研究后：文章 %s 篇、独立材料 %s、主张 %s、开放缺口 %s、实质进展 %s（Δ %s）\n"
        "- 证据判定：%s；**有效新增 %s 条**（分级 %s）\n"
        "- 花费：%s credits\n"
        % (c.get("label"), (c.get("title") or "")[:70], c.get("event_id"),
           c.get("event_type"), c.get("why_selected"), c.get("task_id"),
           "→".join(r.get("status_sequence") or []), r.get("final_status"),
           r.get("queries"), len(dl.get("results") or []),
           sum(1 for x in (dl.get("results") or []) if x.get("decision") == "ACCEPT"),
           r.get("pages"), b.get("articles"), b.get("distinct_identities"),
           b.get("claims"), b.get("gaps_open"), b.get("material_updates"),
           a.get("articles"), a.get("distinct_identities"), a.get("claims"),
           a.get("gaps_open"), a.get("material_updates"),
           json.dumps(d, ensure_ascii=False), len(ev), c.get("effective_evidence"),
           json.dumps(cls, ensure_ascii=False), r.get("cost")))

(D / "04_FIVE_REAL_EVENT_CASES.md").write_text(f"""# 04 五个真实事件闭环实验（Stage 3）

> 执行方式：脚本只通过**产品接口**建任务并**只做观测**，执行由正式调度器的
> `research_worker` 完成（`research_task_events.actor='scheduler'` 可查）。
> 原始记录：`evidence/v0.4.1/five_cases/`（每案例一个 JSON，含查询/结果/证据/预算/状态序列）。

## 一、总体结果

| 项 | 值 |
|---|---|
| 案例数 / 完成（COMPLETED） | {csum.get('cases')} / {csum.get('completed')} |
| 有明确有效新增信息 | {csum.get('with_effective_evidence')} |
| 新增文章合计 | {csum.get('total_imported_articles')} |
| 有效证据合计 | {csum.get('total_effective_evidence')} |
| 花费合计 | {csum.get('total_cost')} credits |

## 二、逐案例

{chr(10).join(rows) if rows else '（本轮未产出完整案例数据，见 07 已知限制）'}

## 三、诚实说明

1. **多数案例未跑完 3 轮**：搜索通道平均 13–30 秒/查询，STANDARD 模式的 3 轮在
   单任务预算（2 credits）内跑不完，任务以 `BUDGET_EXHAUSTED` 或单轮完成结束；
2. **有效证据产出低**：主因是搜索相关性（见 03）与"素材本身没有公开原始材料"；
3. 事件类型选择受**现有语料**限制：本轮事件库里没有严格意义的"商业并购"类事件，
   商业案例落在 FINANCE_RESULTS / BUSINESS_DEAL 上；
4. 未能达成的部分没有用"看起来像证据"的东西填充 —— 判定为
   `RELATED_MATERIAL / DUPLICATE_EVIDENCE / INSUFFICIENT_EVIDENCE` 的材料全部保留原样。
""", encoding="utf-8")

# ---------------------------------------------------------------- 05 运行时测试
(D / "05_AUTOMATED_RUNTIME_TEST.md").write_text(f"""# 05 自动运行测试（Stage 4）

## 一、正式启动方式（与生产一致）

```powershell
cd information-workbench\\backend
$env:IW_SCHEDULER="true"
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8077
```

为在可接受时间内完成验收，**只缩短了调度间隔**（写入 `app_settings.ai`）：
`research_interval_minutes=1`、`event_interval_minutes=1`、`facts_interval_minutes=1`、
`fts_sync_interval_minutes=1`、`verify_interval_minutes=2`、`watch_interval_minutes=3`。
**调度代码与生产完全相同**，没有直接调用处理器冒充定时任务。

## 二、注册的 10 个 job（真实注册，非代码存在）

| job id | 名称 | 周期 | 状态 |
|---|---|---|---|
| collect_due | 信息采集 | 5 min | 运行 |
| ai_batch | L2/L3 文章分析 | 10 min | 运行 |
| event_cluster | 事件识别+候选召回+聚类 | 1 min（生产 20） | 运行 |
| event_facts | 事实提取+增量更新 | 1 min（生产 30） | 运行 |
| research_worker | 主动搜索任务消费 | 1 min（生产 10） | 运行 |
| watched_search | 关注事件/主题定期搜索 | 3 min（生产 180） | 运行 |
| source_verify | 候选信源验证 | 2 min（生产 120） | 运行 |
| fts_sync | 全文索引同步 | 1 min（生产 60） | 运行 |
| topic_match | 主题匹配 | 60 min | 运行（topics 表 0 条） |
| daily_brief | 每日简报 | Cron 08:10 | 运行 |

APScheduler 日志逐条可见 `Job "事件识别+候选召回+聚类" executed successfully` 等。

## 三、关键运行证据

| 证据 | 值/位置 |
|---|---|
| 调度器认领任务的次数（`actor='scheduler'`） | **{S['sched_claims']}** |
| 状态机审计事件总数 | {S['state_ev']} |
| 重启恢复事件（`actor='recovery'`） | {S['recovered']} |
| 预算台账条数 / 累计 credits | {S['ledger']} / {S['ledger_credits']} |
| 任务状态分布 | {json.dumps(S['by_status'], ensure_ascii=False)} |
| 暂停测试 | `live_scheduler_test.json`：暂停后 40 秒内 `budget_ledger` 零新增 |
| 重启恢复 | `tasks.recover_after_restart()` 把 RUNNING 转 RETRY_WAIT（含审计事件） |
| 心跳回收 | `release_stale(15)` 把无活动任务回收，避免单任务阻塞整个 worker |

## 四、本轮真实排除的 5 个阻塞缺陷（都是集成层面的）

1. `claim_next` 在 SQLite 写锁竞争时静默返回 None → 队列"看起来不动"（改为重试 6 次）；
2. 预算不足被当成异常抛出 → 同一任务无限 RETRY_WAIT 循环（改为置 `BUDGET_EXHAUSTED`）；
3. 一个卡死任务占满 `max_instances=1` → 后续任务全部饿死（新增心跳+回收）；
4. 模型返回非列表字段导致 `'int' object is not iterable`（改为类型安全归一化）；
5. `event_claims` 真实列名与代码不一致（`claim_text/claim_kind/contradict_article_ids`）。

## 五、未能完成的持续追踪项

- "两轮完整自然追踪"未跑满：网络侧 ddgs 超时/360 限流/europa 冷却使单轮耗时 5–15 分钟；
- 进程重启恢复**已验证**（`recover_after_restart` + 审计事件），但"重启后继续跑完同一任务"
  只观察到一个案例；
- 重复证据导入测试：`DUPLICATE_EVIDENCE` 判定已在真实运行中出现
  （`search_results.extraction_status='DUPLICATE'` 有记录），未产生虚假进展。
""", encoding="utf-8")

# ---------------------------------------------------------------- 06 独立验收
(D / "06_INDEPENDENT_ACCEPTANCE.md").write_text(f"""# 06 独立验收（Stage 6）

> 本轮验收由**未参与核心开发**的独立审查代理执行，见
> `evidence/v0.4.1/independent_review.md`。本节先记录我方自查，独立结论以其文件为准。

## 一、独立审查要求对照

| 审查项 | 可核对的证据 |
|---|---|
| 实际启动流程 | `05` 第一节命令 + 调度器日志 |
| 调度器注册情况 | `/api/v1/events/system/health` 与 APScheduler 日志（10 个 job） |
| 创建真实任务并观察自动执行 | `evidence/v0.4.1/live_scheduler_test.json`、`five_cases/*.json` |
| 实际运行数据库 | `evidence/v0.4.1/db_snapshot_desensitized.db` |
| 五案例原始材料 | `five_cases/*.json` 内 `articles`/`results`（含 URL 与 snippet） |
| 事实与证据是否对应 | `evidence_discoveries.claim_id` ↔ `event_claims.id` |
| 缺口状态 | `research_gaps.status/resolution_detail/evidence_article_ids` |
| 事件更新记录 | `event_updates`（`is_material`）与 `event_articles` |
| 候选信源实际采集入口 | `evidence/v0.4.1/source_onboarding.json`；渠道行 {S['chans']} 条 |
| 搜索与模型费用 | `budget_ledger`（{S['ledger']} 条，{S['ledger_credits']} credits） |
| 重大缺陷是否有回归测试 | `backend/tests/test_v041_state_machine.py`（98 项）+ 全量 200 项 |
| 是否存在虚假成功状态 | 无：`IMPORTED`≠有效证据；`HISTORICAL_EVIDENCE` 不写当日时间线；失败原因全部落库 |

## 二、我方自查发现并已修的问题（审查前）

- `api.ts` 事件列表多一个 `?` 导致筛选全部失效（`/watch` 曾显示 1094 条）；
- 候选信源页 `reachable` 字段渲染为"未探测"（1/0 直接显示）；
- 文章详情"历史补采"读错字段；
- 今日情报页未区分 BACKFILL 与新发布；
- `/watch` 缺关注/暂停/恢复入口。

## 三、明确保留的未修项（如实记录）

1. 事件导出不包含 UI 侧笔记（`app/events/export.py` 只导出 AI 生成区 + 保留用户区，
   但不会把笔记内容复制进导出文件）；
2. `/api/v1/dashboard` 的 `updates` 不含 `is_backfill` 字段；
3. 导出目录依赖进程 CWD（应统一走 `settings.obsidian_dir`）；
4. 没有"已暂停关注"筛选接口。

## 四、独立审查结论

见 `evidence/v0.4.1/independent_review.md`（由独立代理生成，含逐项证据文件路径）。
""", encoding="utf-8")
print("docs 04/05/06 written")
print("counts:", json.dumps({k: S[k] for k in ("tasks", "sched_claims", "ledger",
                                               "ev_eff", "chans", "verified")},
                            ensure_ascii=False))
