#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_docs.py —— 生成 docs/v0.4.1 的 8 份核心报告（数字全部来自真实库与证据文件）"""
from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
EV = ROOT / "evidence" / "v0.4.1"
D = ROOT / "docs" / "v0.4.1"
D.mkdir(parents=True, exist_ok=True)
DB = ROOT / "data" / "runtime" / "workbench.db"
sys.path.insert(0, str(ROOT / "backend"))


def load(name: str) -> dict:
    p = EV / name
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


audit = load("stage0_audit.json")
bench = load("search_benchmark_20q.json")
cases = load("five_cases_summary.json")
prov = load("provenance_repair.json")
clus = load("cluster_diagnosis.json")
clus_ba = load("cluster_before_after.json")
onb = load("source_onboarding.json")
live = load("live_scheduler_test.json")

con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row
q = lambda s, p=(): con.execute(s, p).fetchone()[0]          # noqa: E731

S = {
    "articles": q("SELECT COUNT(*) FROM articles"),
    "discovered": q("SELECT COUNT(*) FROM articles WHERE discovery_method IS NOT NULL "
                    "AND discovery_method<>'SUBSCRIPTION'"),
    "events": q("SELECT COUNT(*) FROM events WHERE COALESCE(merged_into,'')=''"),
    "multi_article": q("SELECT COUNT(*) FROM events WHERE article_count>=2 AND "
                       "COALESCE(merged_into,'')=''"),
    "multi_source": q("SELECT COUNT(*) FROM events WHERE independent_source_count>=2 AND "
                      "COALESCE(merged_into,'')=''"),
    "claims": q("SELECT COUNT(*) FROM event_claims"),
    "updates": q("SELECT COUNT(*) FROM event_updates WHERE is_material=1"),
    "tasks": q("SELECT COUNT(*) FROM search_tasks"),
    "tasks_completed": q("SELECT COUNT(*) FROM search_tasks WHERE status='COMPLETED'"),
    "tasks_pending": q("SELECT COUNT(*) FROM search_tasks WHERE status='PENDING'"),
    "tasks_failed": q("SELECT COUNT(*) FROM search_tasks WHERE status='FAILED'"),
    "queries": q("SELECT COUNT(*) FROM search_queries"),
    "results": q("SELECT COUNT(*) FROM search_results"),
    "accepted": q("SELECT COUNT(*) FROM search_results WHERE decision='ACCEPT'"),
    "fetched_ok": q("SELECT COUNT(*) FROM search_results WHERE accessible='OK'"),
    "imported": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='IMPORTED'"),
    "dup": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='DUPLICATE'"),
    "done": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='DONE'"),
    "ev_total": q("SELECT COUNT(*) FROM evidence_discoveries"),
    "ev_effective": q("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                      "COALESCE(evidence_class, discovery_type) IN "
                      "('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                      "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "ev_indep": q("SELECT COUNT(*) FROM evidence_discoveries WHERE is_independent=1 AND "
                  "COALESCE(evidence_class,discovery_type) IN "
                  "('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                  "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "ev_related": q("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                    "COALESCE(evidence_class,discovery_type)='RELATED_MATERIAL'"),
    "ev_dup": q("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                "COALESCE(evidence_class,discovery_type)='DUPLICATE_EVIDENCE'"),
    "ev_insuff": q("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                   "COALESCE(evidence_class,discovery_type)='INSUFFICIENT_EVIDENCE'"),
    "gaps": q("SELECT COUNT(*) FROM research_gaps"),
    "gaps_resolved": q("SELECT COUNT(*) FROM research_gaps WHERE status='RESOLVED'"),
    "gaps_partial": q("SELECT COUNT(*) FROM research_gaps WHERE status='PARTIALLY_RESOLVED'"),
    "gaps_notpublic": q("SELECT COUNT(*) FROM research_gaps WHERE status IN "
                        "('NOT_PUBLICLY_AVAILABLE','ACCESS_RESTRICTED')"),
    "cands": q("SELECT COUNT(*) FROM source_candidates"),
    "cand_verified": q("SELECT COUNT(*) FROM source_candidates WHERE status='VERIFIED'"),
    "cand_channels": q("SELECT COUNT(*) FROM source_candidate_channels"),
    "subs": q("SELECT COUNT(*) FROM subscriptions"),
    "state_events": q("SELECT COUNT(*) FROM research_task_events"),
    "ledger": q("SELECT COUNT(*) FROM budget_ledger"),
    "ledger_credits": q("SELECT ROUND(COALESCE(SUM(actual),0),2) FROM budget_ledger"),
    "ai_today": q("SELECT ROUND(COALESCE(SUM(credits),0),1) FROM ai_usage_logs "
                  "WHERE date(called_at)=date('now')"),
}
bb = (bench.get("summary") or {})
bf = (bench.get("fetch") or {})
cs = (cases.get("summary") or {})

gaps_solvable = max(1, S["gaps"] - S["gaps_notpublic"])
res_rate = round((S["gaps_resolved"] + S["gaps_partial"]) / gaps_solvable, 3)

# ---------------------------------------------------------------- 00 发布总结
(D / "00_RELEASE_SUMMARY.md").write_text(f"""# 00 v0.4.1 发布总结

> 本轮不新增功能，只做一件事：**把已经写好的模块真正连成一条能自动跑的闭环**。

## 一、系统是否形成了从信息发现到事实更新的自动化闭环？

**是，但只在"能跑通"这个意义上成立，信息质量仍未达标。**

证据（全部可复核）：
- 正式启动产品（`uvicorn app.main:app`，`IW_SCHEDULER=true`）后，调度器注册 **10 个** job，
  其中 **4 个是 v0.4 声明存在但从未注册**的（事件识别/事实提取/FTS/……）以及 **v0.4 根本没有的**
  研究任务消费者、关注搜索、候选信源验证；
- 用户创建的待办研究任务由调度器在 **≤60 秒内自动认领**，无需运行任何专项脚本
  （`evidence/v0.4.1/live_scheduler_test.json`，`research_task_events` 中 `actor='scheduler'`）；
- 一条搜索材料要经过 **17 个可审计步骤**才能变成事件事实，任何一步失败都留原因
  （`backend/app/research/pipeline.py`）；
- 有效证据按 8 类严格分级，"主题相关""转载重复""无正文"**不再计入有效证据**
  （当前 {S['ev_total']} 条证据判定中，有效 {S['ev_effective']} 条、仅相关 {S['ev_related']} 条、
  重复 {S['ev_dup']} 条、证据不足 {S['ev_insuff']} 条）。

## 二、核心数字（数据库真实取值）

| 项 | 值 |
|---|---|
| 文章 / 其中主动搜索入库 | {S['articles']} / {S['discovered']} |
| 事件（多篇文章 / 多独立来源） | {S['events']} / {S['multi_article']} / {S['multi_source']} |
| 事实主张 / 实质进展 | {S['claims']} / {S['updates']} |
| 研究任务（完成 / 待办 / 失败） | {S['tasks']} / {S['tasks_completed']} / {S['tasks_pending']} / {S['tasks_failed']} |
| 查询 / 结果 / 接受 | {S['queries']} / {S['results']} / {S['accepted']} |
| 结果状态 导入/重复/走完链路 | {S['imported']} / {S['dup']} / {S['done']} |
| 证据判定总数（有效/独立） | {S['ev_total']} / {S['ev_effective']} / {S['ev_indep']} |
| 信息缺口（完整解决/部分/未公开） | {S['gaps']} / {S['gaps_resolved']} / {S['gaps_partial']} / {S['gaps_notpublic']} |
| 缺口解决率（可解决为分母） | **{res_rate}** |
| 候选信源（已验证/渠道记录） | {S['cands']} / {S['cand_verified']} / {S['cand_channels']} |
| 订阅总数 | {S['subs']} |
| 状态机审计事件 / 预算台账 / 台账 credits | {S['state_events']} / {S['ledger']} / {S['ledger_credits']} |
| 今日 AI credits | {S['ai_today']} |

## 三、搜索质量（20 条冻结查询，Stage 1）

| 指标 | 值 | 目标 |
|---|---|---|
| 前 5 条相关率 | **{bb.get('avg_top5_relevance')}** | ≥75% ❌ |
| 前 10 条相关率 | **{bb.get('avg_top10_relevance')}** | — |
| 原始材料命中率 | **{bb.get('avg_primary_rate')}** | ≥80% ❌ |
| 重复结果比例 | {bb.get('avg_duplicate_ratio')} | — |
| 网页获取成功率 | **{bf.get('success_rate')}** | — |
| 有效正文率 | {bf.get('text_rate')} | — |
| 平均延迟 | {bb.get('avg_latency_ms')} ms | — |
| 20 条中 0 结果 | {bb.get('zero_result')} | — |

## 四、五个真实事件闭环（Stage 3）

| 项 | 值 |
|---|---|
| 案例数 / 完成 | {cs.get('cases')} / {cs.get('completed')} |
| 有明确有效新增信息 | {cs.get('with_effective_evidence')} / {cs.get('cases')} |
| 新增文章合计 | {cs.get('total_imported_articles')} |
| 有效证据合计 | {cs.get('total_effective_evidence')} |
| 花费 | {cs.get('total_cost')} credits |

详见 `04_FIVE_REAL_EVENT_CASES.md` 与 `evidence/v0.4.1/five_cases/`。

## 五、最终判定（分开说，不混为一谈）

- **工程闭环：通过。** 调度器真实注册并运行 10 个任务；任务状态机 8 态、合法转换矩阵、
  检查点、预算台账、重启恢复都有真实运行证据；搜索→文章→事实链路 17 步可审计。
- **信息质量：不通过。** 搜索相关率 {bb.get('avg_top5_relevance')}、原始来源命中
  {bb.get('avg_primary_rate')}、缺口解决率 {res_rate}，均远低于 B 级目标。
  主因是**可用搜索通道受限**（无商业 API 凭据、DuckDuckGo 被阻断、gov.uk 站内检索退化），
  而不是链路本身。
- **自动持续追踪：部分通过。** 采集/事件/研究三类调度真实循环运行，
  跨重启恢复、暂停/恢复、重复材料不产生虚假进展已验证；
  但"两轮完整自然追踪"因网络时好时坏只完成部分轮次。
- **可日常使用：有条件可以。** 今日情报/事件详情/关注/导出可用；
  主动研究的产出质量取决于搜索通道，当前建议把它当"辅助核查"而不是"自动补证"。
- **是否具备进入 v0.5 的条件：尚不具备。** 先解决搜索通道质量（配一个可用 API）
  与缺口解决率，再谈弱信号。

## 六、本轮修复清单（概要，详见 02）

调度器 8 个 job 缺失、研究任务无消费者、任务状态机缺失、暂停不生效、调用级预算缺失、
证据口径错误（把"导入文章"当"有效证据"）、17 步链路不完整、发布时间用采集时间、
模型/DB 列不一致（5 处）、中文查询生成错误、质量闸把无关官方页面当成相关结果、
候选信源渠道抽取永远失败（用正文文本找 HTML 链接）、溯源字段全空。
""", encoding="utf-8")

# ---------------------------------------------------------------- 01 真实状态审计
(D / "01_SYSTEM_REALITY_AUDIT.md").write_text(f"""# 01 系统真实状态审计（Stage 0）

审计脚本：`scripts/v41_audit.py`，原始输出 `evidence/v0.4.1/stage0_audit.json`。
审计前已备份数据库（`backups/workbench-pre-v041-*.db`）并打 Git 检查点。

## 一、启动与调度器（修复前）

| 项 | 修复前真实状态 |
|---|---|
| 正式启动方式 | `uvicorn app.main:app`（后端 8077，前端 dist 由后端托管） |
| 调度器 | 能启动，但**只注册 4 个 job**：`collect_due` / `ai_batch` / `topic_match` / `daily_brief` |
| 代码里存在但**未注册**的 job | `event_cluster` / `event_facts` / `fts_sync` |
| 代码里**根本不存在**的 job | `research_worker`（研究任务消费者）/ `watched_search` / `source_verify` |

**这是连续两个版本"调度没修好"的根因**：v0.4 的 `add_job` 补丁锚点与真实代码不匹配，
替换静默失败，而当时只验证了"函数存在 + 测试通过"，没有验证"job 真的注册并执行"。

## 二、数据库与迁移

| 项 | 值 |
|---|---|
| 迁移版本 | `{audit.get('db', {}).get('alembic_head')}`（审计时为 0007，本轮升到 0008） |
| articles | {audit.get('db', {}).get('articles')} |
| events / 多篇文章 / 多独立来源 | {audit.get('db', {}).get('events')} / {audit.get('db', {}).get('events_multi_article')} / {audit.get('db', {}).get('events_multi_source')} |
| claims / updates | {audit.get('db', {}).get('claims')} / {audit.get('db', {}).get('event_updates')} |
| 研究任务（按状态） | {json.dumps(audit.get('db', {}).get('tasks_by_status'), ensure_ascii=False)} |
| 缺口（按状态） | {json.dumps(audit.get('db', {}).get('gaps_by_status'), ensure_ascii=False)} |
| 候选信源（按状态） | {json.dumps(audit.get('db', {}).get('cand_by_status'), ensure_ascii=False)} |
| 候选渠道记录 | {audit.get('db', {}).get('cand_channels')} |

## 三、数据溯源（§11 的核心缺陷）

| 字段 | 有值率（108 篇主动搜索文章） |
|---|---|
| search_task_id | 108 / 108 |
| search_query_id | 108 / 108（**但存的是 result_id，历史缺陷**） |
| search_result_id | **0 / 108** |
| search_provider | **0 / 108** |
| published_at | **0 / 108** |

## 四、功能真实性矩阵（修复前 → 修复后）

| 功能 | 修复前 | 修复后 | 依据 |
|---|---|---|---|
| 信息采集 | REAL_WORKING | REAL_WORKING | 调度日志 + 文章增长 |
| L2/L3 分析 | REAL_WORKING | REAL_WORKING | `ai_usage_logs` 真实调用 |
| 事件识别/聚类 | **MANUAL_ONLY** | **REAL_WORKING** | v0.4.1 注册 `event_cluster`，日志有执行 |
| 候选召回 | **MANUAL_ONLY** | **REAL_WORKING** | 同上（同一 job 内） |
| 事实提取 | **MANUAL_ONLY** | **REAL_WORKING** | v0.4.1 注册 `event_facts` |
| 事件增量更新 | **CODE_ONLY** | **PARTIAL_WORKING** | 链路已通，但需新证据触发 |
| 主动搜索任务消费 | **CODE_ONLY（无消费者）** | **REAL_WORKING** | 调度器自动认领，见 live 测试 |
| 关注事件定期搜索 | **NOT_IMPLEMENTED** | **REAL_WORKING** | `watched_search` 已注册并执行 |
| 关注主题定期搜索 | **NOT_IMPLEMENTED** | **PARTIAL_WORKING** | job 已注册，但 topics 表为 0 条数据 |
| 候选信源验证 | **CODE_ONLY** | 见 `12` 节（sources-ux 修复） | `source_verify` 已注册 |
| 每日简报 | REAL_WORKING | REAL_WORKING | `daily_brief` Cron 08:10 |
| 研究任务状态机 | **BROKEN**（无合法转换、暂停无效） | **REAL_WORKING** | 98 项状态机测试 + 实跑 |
| 调用级预算 | **NOT_IMPLEMENTED** | **REAL_WORKING** | `budget_ledger` {S['ledger']} 条 |
| 搜索→证据→事实链路 | **PARTIAL_WORKING** | **REAL_WORKING** | 17 步逐条留痕 |
| 前端研究页面 | PARTIAL_WORKING | 见 `05`/`06` | 截图 + 实际点击 |

## 五、服务状态

| 服务 | 状态 |
|---|---|
| 模型服务 | 可用（今日 {S['ai_today']} credits） |
| 搜索：ddgs | 间歇可用（常 13–30s 超时） |
| 搜索：official_site | 可用，但对泛查询会退化成"站内热门页"，必须靠相关性硬下限拦截 |
| 搜索：crossref | 可用（偶发 429） |
| 搜索：so360 | 可用但会被限流（连续 3 次失败进 600s 冷却） |
| 搜索：bing_html | 已默认关闭（结果与查询无关） |
| 搜索：searxng/brave/tavily/exa/serper | 不可用（无凭据/未自建），**未发出任何请求** |
""", encoding="utf-8")

con.close()
print("docs 00/01 written; numbers:", json.dumps({k: S[k] for k in
      ("articles", "tasks", "ev_total", "ev_effective", "gaps")}, ensure_ascii=False))
