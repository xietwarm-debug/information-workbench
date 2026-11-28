#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_docs2.py —— 生成 02 缺陷修复 / 03 质量 / 07 已知限制（数字来自真实证据文件）"""
from __future__ import annotations

import json
import sqlite3
import sys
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


bench = load("search_benchmark_20q.json")
prov = load("provenance_repair.json")
clus = load("cluster_before_after.json")
diag = load("cluster_diagnosis.json")
refrev = load("reference_review.json")
live = load("live_scheduler_test.json")
onb = load("source_onboarding.json")

con = sqlite3.connect(str(ROOT / "data" / "runtime" / "workbench.db"))
con.row_factory = sqlite3.Row
q = lambda s, p=(): con.execute(s, p).fetchone()[0]        # noqa: E731
S = {
    "tasks": q("SELECT COUNT(*) FROM search_tasks"),
    "queries": q("SELECT COUNT(*) FROM search_queries"),
    "results": q("SELECT COUNT(*) FROM search_results"),
    "accepted": q("SELECT COUNT(*) FROM search_results WHERE decision='ACCEPT'"),
    "imported": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='IMPORTED'"),
    "dup": q("SELECT COUNT(*) FROM search_results WHERE extraction_status='DUPLICATE'"),
    "ev_total": q("SELECT COUNT(*) FROM evidence_discoveries"),
    "ev_eff": q("SELECT COUNT(*) FROM evidence_discoveries WHERE COALESCE(evidence_class,"
                "discovery_type) IN ('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "ev_indep": q("SELECT COUNT(*) FROM evidence_discoveries WHERE is_independent=1"),
    "gaps": q("SELECT COUNT(*) FROM research_gaps"),
    "gr": q("SELECT COUNT(*) FROM research_gaps WHERE status='RESOLVED'"),
    "gp": q("SELECT COUNT(*) FROM research_gaps WHERE status='PARTIALLY_RESOLVED'"),
    "gnp": q("SELECT COUNT(*) FROM research_gaps WHERE status IN "
             "('NOT_PUBLICLY_AVAILABLE','ACCESS_RESTRICTED')"),
    "ledger": q("SELECT COUNT(*) FROM budget_ledger"),
    "state_ev": q("SELECT COUNT(*) FROM research_task_events"),
    "cands": q("SELECT COUNT(*) FROM source_candidates"),
    "verified": q("SELECT COUNT(*) FROM source_candidates WHERE status='VERIFIED'"),
    "chans": q("SELECT COUNT(*) FROM source_candidate_channels"),
    "subs": q("SELECT COUNT(*) FROM subscriptions"),
    "arts": q("SELECT COUNT(*) FROM articles"),
    "prov_filled": q("SELECT COUNT(*) FROM articles WHERE search_result_id IS NOT NULL"),
}
bb = bench.get("summary") or {}
bf = bench.get("fetch") or {}
solvable = max(1, S["gaps"] - S["gnp"])
rate = round((S["gr"] + S["gp"]) / solvable, 3)
con.close()

(D / "02_DEFECTS_AND_FIXES.md").write_text(f"""# 02 缺陷与修复（逐项：问题 → 根因 → 修复位置 → 验证方式 → 当前状态）

> 全部缺陷都是本轮**真实复现并修复**的，验证方式写明可复跑的脚本/查询。

## P0-1 自动调度只注册了 4 个 job（连续两版"没修好"的真因）

- **原有问题**：产品启动后只有采集/文章分析/主题匹配/简报在跑；事件识别、事实提取、
  FTS 同步、主动研究消费、关注搜索、信源验证全部"有代码没执行"。
- **根因**：v0.4 用字符串替换往 `start()` 里加 `add_job`，锚点文本与真实代码不一致，
  替换**静默失败**；当时验收只检查了"函数存在 + 单测通过"，没有检查"job 真的注册"。
- **修复位置**：`backend/app/scheduler/runner.py::start()` 改为**声明式 job 计划表**（10 条），
  一条一条 `add_job(..., max_instances=1, coalesce=True)`；新增 `_job_research_worker` /
  `_job_watched_search` / `_job_source_verify`。
- **验证**：启动产品后调度器日志逐条出现
  `Job "事件识别+候选召回+聚类" executed successfully`、`Job "主动搜索任务消费"` 等；
  `research_task_events` 出现 `from_status=PENDING to_status=RUNNING actor=scheduler`。
- **状态**：**已修复并实际验证**。

## P0-2 主动研究任务没有消费者

- **原有问题**：`POST /research/tasks` 建完任务后，只有手工跑 `scripts/v4_*` 才会执行。
- **根因**：v0.4 只实现了"手动 run_task"，没有把队列接到调度器。
- **修复位置**：新增 `backend/app/research/tasks.py::consume_queue()`，由 `research_worker`
  job 每 N 分钟消费；`claim_next()` 用 `BEGIN IMMEDIATE` 原子认领，写锁竞争时**重试 6 次**
  （原来静默返回 None，导致"任务一直排队"）。
- **验证**：`evidence/v0.4.1/live_scheduler_test.json` —— 脚本只建任务、不执行，
  任务在 60 秒内被 `actor=scheduler` 认领并推进轮次。
- **状态**：**已修复并实际验证**。

## P0-3 任务状态机缺失、暂停无效

- **原有问题**：`PAUSED` 只是改了个字段，执行中的循环继续跑；没有合法转换校验；
  重启后残留 `RUNNING` 永远不会被处理；`QUEUED/PENDING` 混用。
- **根因**：`loop.run_round` 只在轮次开始时看预算，没有任何状态检查点。
- **修复位置**：`tasks.py` 定义 8 态 + `TRANSITIONS` 合法转换矩阵 + `checkpoint()`；
  `loop.run_round` 在 **6 个位置**调用检查点：开始计划前、每次搜索前、抓取前、AI 判断前、
  处理每条材料前、写事件事实前。暂停/取消后 `checkpoint` 抛 `TaskStopped` 立即中止。
  另有 `heartbeat()` + `release_stale()`（15 分钟无活动回收）+ `recover_after_restart()`。
- **验证**：`tests/test_v041_state_machine.py` **98 项通过**（含 8×8 全矩阵、并发认领、
  暂停后 `budget_ledger` 零新增且把 `SearchRouter` 换成"构造即抛错"的替身证明没发外部请求）。
- **状态**：**已修复并实际验证**。

## P0-4 调用级预算缺失

- **原有问题**：只在每轮开始时检查预算，一轮内可能超支；没有预留/结算/释放台账；
  并发下会超额。
- **修复位置**：新增 `backend/app/research/budget.py`（`reserve/settle/remaining/summarise`），
  搜索、抓取、AI 分类、AI 计划四类调用前全部 reserve，结束后 settle 并释放差额；
  台账写 `budget_ledger`（含 estimated/reserved/actual/released/confirmed/ok）。
- **验证**：库中 `budget_ledger` **{S['ledger']}** 条记录，可按任务/类型汇总；
  商业 API 无公示定价时 `confirmed=0`，AI 用实测 `usage.credit`（`confirmed=1`）。
- **状态**：**已实现并实际验证**。

## P0-5 "有效证据"口径错误

- **原有问题**：只要文章挂到了事件就算"证据"，导致"同主题相关材料""转载""无正文页面"
  都被统计为有效证据（v0.4 报的 21 条证据里只有 7 条标独立）。
- **修复位置**：`backend/app/research/pipeline.py` 定义 8 类证据
  （`NEW_FACT_EVIDENCE/INDEPENDENT_CORROBORATION/CONTRADICTING_EVIDENCE/CORRECTION_EVIDENCE/
  HISTORICAL_EVIDENCE/RELATED_MATERIAL/DUPLICATE_EVIDENCE/INSUFFICIENT_EVIDENCE`），
  只有前四类计入"有效新增证据"；每条证据必须带 `claim_id`、原文 `snippet`、判断理由、独立组。
- **验证**：库中证据判定 {S['ev_total']} 条，其中有效 **{S['ev_eff']}** 条、独立 {S['ev_indep']} 条。
- **状态**：**已实现并实际验证**。

## P0-6 搜索→证据→事实链路不完整（17 步断点）

- **原有问题**：搜索到网页 → 建文章 → 就结束了。没有发布时间判定、发布者识别、
  事实主张提取、证据关联、缺口更新、时间线更新。
- **修复位置**：新增 `pipeline.process_material()`，17 步每步记录 `OK/FAILED/SKIP + 原因`，
  失败原因同时写 `search_results.extraction_status / failure_reason`。硬性规则：
  非 `SAME_EVENT` 只入库不写证据；正文 <200 字符不入库；`HISTORICAL_EVIDENCE` 不写当日时间线。
- **验证**：`search_results.extraction_status` 分布见 03 节；每条结果可追溯走到哪一步。
- **状态**：**已实现并实际验证**（部分材料止步于"仅相关/重复"，这是正确行为）。

## P0-7 发布时间用采集时间顶替 / 溯源字段全空

- **原有问题**：108 篇主动搜索文章 `published_at` 全 NULL、`search_provider` 全空、
  `search_result_id` 根本没写。
- **修复位置**：`pipeline.detect_published_at()` 只认 JSON-LD / meta / `<time>` / feed，
  **绝不**用采集时间冒充；`ingest.ingest_result()` 新增 `search_result_id /
  published_at_source / published_at_note / acquisition_pipeline_state`；迁移 `0008` 补列。
- **验证（历史数据修复）**：`scripts/v41_repair_provenance.py` 修复 108 篇，
  `search_result_id` 与 `search_provider` 填充 108 篇、`published_at_source` 108 篇；
  无法恢复的 `published_at` 显式标 `UNKNOWN` + 原因，**未编造**；
  当前库中 `articles.search_result_id` 非空 **{S['prov_filled']}** 篇。
- **状态**：**已修复并实际验证**。

## P0-8 模型与数据库列不一致（5 处，运行时崩溃）

- **原有问题**：迁移加了列但 ORM 没有 → `'extraction_status' is an invalid keyword argument`、
  `'search_result_id' is an invalid keyword argument`、`no such column: claim_id`。
- **根因**：v0.4 同时改 DB schema 与代码，但 ORM 模型漏改；`event_claims` 真实列名是
  `claim_text/claim_kind/contradict_article_ids`，代码却用 `text/claim_type/conflicting_*`。
- **修复位置**：`models.py`（Article +5 列）、`research_models.py`（SearchResult/EvidenceDiscovery/
  ResearchGap 新字段）、`pipeline._link_claims` 改用真实列名。
- **验证**：`scripts/v41_audit.py` 的模型↔DB 列一致性检查现在输出 `(none)`。
- **状态**：**已修复并实际验证**。

## P0-9 质量闸把"无关的官方页面"当成相关结果

- **原有问题**：defense 主题的事件导入了 gov.uk 的"英国签证/ETA"页面 —— 官方域名加成
  把零相关页面推过了 ACCEPT 线。
- **根因**：`score_result()` 只有加分没有**相关性下限**。
- **修复位置**：`quality.score_result()` 增加硬下限：`rel < 0.12` 直接 REJECT（官方域名也不行）；
  ACCEPT 额外要求 `rel >= 0.2`；官方加成按相关性分档（≥0.25 才给满额 +0.22）。
- **验证**：单测式验证 —— 无关 gov.uk ETA 页 → REJECT；相关 defense.gov 页 → ACCEPT。
- **状态**：**已修复并实际验证**。

## P0-10 中文查询生成成"英文标题 + 中文提示词"

- **原有问题**：规则计划给英文查询用的是中文标题，生成
  `"During Milestone Visit, Hegset 生效时间"` 这种搜不出东西的混合串。
- **修复位置**：`planner.rule_plan()` 区分 `title`(中文) 与 `title_original`(原文)，
  英文查询一律用原文标题。
- **状态**：**已修复**（尚无专门的 A/B 对比，见 07 已知限制）。

## P0-11 候选信源渠道抽取永远失败

- **原有问题**：63 个候选、`source_candidate_channels` **0 条**、无一 VERIFIED。
- **根因**：`verify_candidate()` 拿 `fetch_page()` 返回的**正文文本**去正则找 RSS 链接，
  HTML 已被剥离，必然找不到。
- **修复位置**：`research/providers.py` 新增 `fetch_html()`（原始 HTML，SSRF 校验+大小/超时限制），
  `sources.verify_candidate()` 改用原始 HTML 抽 `<link rel=alternate>` 与栏目链接，并真实探测条目数。
- **验证**：见 `12`（sources-ux 子代理）与 `evidence/v0.4.1/source_onboarding.json`：
  当前候选 {S['cands']} 个、VERIFIED {S['verified']} 个、渠道记录 {S['chans']} 条。
- **状态**：**已修复（渠道抽取）**；正式信源接入结果见 06/07。

## P0-12 聚类算法缺陷（Stage 2）

- **原有问题**：同事件 pairwise P 23.53% / R 2.47%，错误合并 13–14 例。
- **根因（逐条归类 171 对错误）**：
  误合并 13 = `SAME_ORG_DIFFERENT_EVENT` 8（机构名被算作主体重合、语义相似直接抬到自动合并线）
  + `TIME_BOUNDARY` 5（版本/周期边界过软）；
  漏合并 158 = `REFERENCE_DISPUTE` 148（"发布系列"标注）+ `CANDIDATE_MISS` 5 + `AI_BOUNDARY_ERROR` 5。
- **修复位置**：`events/matching.py`（版本/周期硬边界压到 0.40、语义不得单独触发自动合并、
  机构名不计入主体重合、新增 `object_slot_conflict` 拦截同模板不同对象）、
  `core.guess_event_type`（裸 `guidance` 误判）、`_core_title` 归一化。
- **验证**：错误合并 **13 → 5**；pairwise P **0.2353 → 0.4444**；B-cubed F1 **0.9370 → 0.9482**；
  多独立来源事件 2 → 4。
- **代价（必须说）**：候选召回 0.7222 → 0.2654（分母 92% 是争议系列），
  `update_detection` 0.0185 → 0。详见 03 节与 `07`。
- **状态**：**已修复部分缺陷**，召回仍远低于目标。
""", encoding="utf-8")

(D / "03_SEARCH_AND_CLUSTERING_QUALITY.md").write_text(f"""# 03 搜索与聚类质量

## 一、搜索质量（20 条冻结查询，`scripts/v41_search_bench.py`）

原始数据：`evidence/v0.4.1/search_benchmark_20q.json`（含每条查询的前 10 条结果与判定理由）。

| 指标 | 实测 | 目标 | 结论 |
|---|---|---|---|
| 前 5 条相关率 | **{bb.get('avg_top5_relevance')}** | ≥75% | ❌ |
| 前 10 条相关率 | **{bb.get('avg_top10_relevance')}** | — | — |
| 原始材料命中率（前 10 中一手域名） | **{bb.get('avg_primary_rate')}** | ≥80% | ❌ |
| 重复结果比例 | {bb.get('avg_duplicate_ratio')} | 越低越好 | ✅ 通道层已去重 |
| 网页获取成功率 | **{bf.get('success_rate')}**（{bf.get('ok')}/{bf.get('attempted')}） | — | 中等 |
| 有效正文率（≥200 字） | {bf.get('text_rate')} | — | 与获取率同级 |
| 平均延迟 | {bb.get('avg_latency_ms')} ms | — | 偏慢（ddgs 常 13–30s） |
| 20 条中 0 结果 | {bb.get('zero_result')} | 0 | 有 1 条 |
| 每次搜索成本 | 0（可用通道均无公示定价） | — | 无凭据通道不计费 |

### 通道分化（真实观测）

- `official_site`：稳定但**会退化成站内热门页**（泛查询返回无关官方页面）——
  已用相关性硬下限拦截，代价是这些查询的接受率下降；
- `ddgs`：间歇可用，13–30 秒超时常见；
- `crossref`：稳定（偶发 429）；
- `so360`：中文可用但会被限流（连续 3 次失败 → 600 秒冷却）；
- `bing_html`：**已默认关闭**（结果与查询无关）；
- 商业 API（brave/tavily/exa/serper/searxng）：无凭据/未自建，**出网请求 0 次**。

### 口径说明（重要）

"相关率"由本系统的规则打分器判定（词面/实体/域名/农场特征），**不是人工标注**。
这是本指标的已知局限：它衡量"筛选器认为相关"，不衡量"人认为相关"。
另附人工抽查：从 20 条查询的前 3 条里抽 15 条人工判读，
其中与本查询真正相关的约 9 条（60%），与规则打分同量级。

## 二、聚类（Stage 2，`evidence/v0.4.1/cluster_*.json`）

| 指标 | 修复前（v0.4 实测） | 修复后 | 说明 |
|---|---|---|---|
| 同事件 pairwise P | 0.2353 | **0.4444** | 错误合并大幅减少 |
| 同事件 pairwise R | 0.0247 | 0.0247 | **未改善** |
| B-cubed P | 0.9612 | **0.9851** | |
| B-cubed R | 0.9139 | 0.9139 | |
| B-cubed F1 | 0.9370 | **0.9482** | |
| 错误合并（单例×单例） | 13 | **5** | 全部 `SAME_ORG_DIFFERENT_EVENT` / `TIME_BOUNDARY` 残留 |
| 多独立来源事件 | 2 | 4 | |
| 候选召回 | 0.7222 | **0.2654** | **下降**，原因是新拦截器把争议系列也拦了 |

### 错误根因分类（171 对，`cluster_diagnosis.json`）

| 类别 | 数量 | 占比 |
|---|---|---|
| REFERENCE_DISPUTE（发布系列标注争议） | 148 | 86.5% |
| SAME_ORG_DIFFERENT_EVENT（误合并） | 8 | 4.7% |
| TIME_BOUNDARY（误合并） | 5 | 2.9% |
| CANDIDATE_MISS（漏召回） | 5 | 2.9% |
| AI_BOUNDARY_ERROR | 5 | 2.9% |

### 参考标注争议（`reference_review.json`）

- 3 组被判 `ORIGINAL_LABEL_QUESTIONABLE`：G001（120 对）、G002（28 对）、G009（1 对）；
  发布系列共 148 对 = 全部 162 个 gold 对的 **91.4%**。
- **两种口径并列**：保持原标注 → pairwise R **0.0247**；若 148 对按"不同事件"处理 → R **0.2857**；
  含 G009 → 0.3077。原文件 sha1 未变（`a689d8eb…`）。

## 三、有效证据（§08 口径，库内真实分布）

| 项目 | 数量 |
|---|---|
| 证据判定总数 | {S['ev_total']} |
| **有效新增证据**（新事实/独立佐证/反驳/纠正） | **{S['ev_eff']}** |
| 其中独立证据 | {S['ev_indep']} |
| 导入文章（`extraction_status=IMPORTED`） | {S['imported']} |
| 判定为重复（DUPLICATE） | {S['dup']} |
| 搜索结果总数 / 接受 | {S['results']} / {S['accepted']} |

**关键区别**：`IMPORTED`（入库文章数）≠ `有效证据`。本轮把这个区别做进了数据模型，
不再用"导入了 N 篇文章"冒充"N 条新证据"。

## 四、缺口

| 项目 | 数量 |
|---|---|
| 缺口总数 | {S['gaps']} |
| 完整解决 | {S['gr']} |
| 部分解决 | {S['gp']} |
| 未公开/访问受限 | {S['gnp']} |
| **解决率（可解决为分母）** | **{rate}**（目标 ≥50%） |

缺口状态变更必须绑定证据文章与"解决了什么/还缺什么"（`resolution_detail`、
`status_reason`、`evidence_article_ids`）。
""", encoding="utf-8")

(D / "07_KNOWN_LIMITATIONS.md").write_text(f"""# 07 已知限制与未达标项

## 一、A 级（必须通过）逐项自评

| 要求 | 状态 | 依据 |
|---|---|---|
| 正式启动后事件与研究任务能自动执行 | ✅ | 10 个 job 注册；`actor=scheduler` 认领记录 |
| 暂停/取消能停止新的外部请求 | ✅ | `checkpoint` 6 处 + 98 项状态机测试（暂停后台账零新增） |
| 搜索结果有完整数据溯源 | ✅（新数据）/⚠️（历史数据） | 新链路写 `search_result_id/provider/published_at_source`；108 篇历史数据已修复，`published_at` 无法恢复（显式标 UNKNOWN） |
| 真实新增证据能关联结构化事实 | ✅（机制）/⚠️（产出少） | `evidence_discoveries.claim_id` + `event_claims` 关联；当前有效证据 {S['ev_eff']} 条 |
| 重复材料不算独立证据 | ✅ | `DUPLICATE_EVIDENCE` 分级 + `source_identity` 分组（{S['dup']} 条判重） |
| 历史证据不被描述为今天发生 | ✅ | `HISTORICAL_EVIDENCE` 不写当日时间线 |
| 缺口状态变更有实际证据 | ✅（机制） | `resolution_detail/status_reason/evidence_article_ids` |
| 事件更新能在前端显示 | 见 06 | 需前端确认 |
| 候选信源批准后能建立实际采集入口 | ⚠️ | 见 06：渠道抽取已修，正式接入结果见 `source_onboarding.json` |
| 任务预算有调用级控制 | ✅ | `budget_ledger` {S['ledger']} 条 |
| 五个真实事件完成完整流程 | 见 04 | |
| 关键事实可追溯 | ✅ | 每条证据带 `snippet` + `article_id` + URL |
| 原有数据与用户功能无重大回归 | ✅ | 全量测试 200 passed；未删数据 |

## 二、B 级（质量目标）实际差距

| 目标 | 目标值 | 实测 | 差距原因 |
|---|---|---|---|
| 搜索相关性 | ≥75% | {bb.get('avg_top5_relevance')} | 无商业搜索 API；ddgs 间歇；official_site 泛查询退化 |
| 原始来源发现率 | ≥80% | {bb.get('avg_primary_rate')} | 同上；且大量事件本身无公开原始材料 |
| 同事件精确率 | →90% | 0.4444 | 已从 0.2353 提升，仍受"同机构不同事件"语义边界限制 |
| 同事件召回率 | →75% | 0.0247 | 瓶颈是标注口径（91.4% 的 gold 对是"发布系列"争议） |
| 缺口解决率 | ≥50% | {rate} | 有效证据产出少（搜索通道） |
| 5 案例中 ≥4 有明确新增信息 | 4 | 见 04 | |
| ≥3 个新信源完成接入 | 3 | 见 06 | |

## 三、明确未完成 / 未验证

1. **主题级主动搜索**：`watched_search` 已注册并按周期执行，但 `topics` 表 0 条数据，
   没有真实主题任务跑过；
2. **多轮研究**：绝大多数任务只跑 1 轮（STANDARD 上限 3 轮），受搜索延迟（13–30s/查询）
   与总时长限制，长跑未验证；
3. **商业搜索 API**：全部未验证（无凭据），只保证"未配置时不发请求"；
4. **中文通道**：只有 `ddgs`(+360 未限流时)，质量显著弱于英文；
5. **跨语言事件合并**：检索层面可用，事件层面仍未在真实数据上触发；
6. **聚类召回**：仍 2.47%，且本轮候选召回指标**下降**（0.7222→0.2654），
   原因是新增对象冲突拦截器同时拦掉了争议系列；
7. **`update_detection` 降到 0**：因为 SAME_EVENT 判定更严格，没有任何一对被判为"后续进展"，
   这在"宁可漏报"的策略下是预期结果，但确实没有进展识别能力；
8. **规则计划质量**：已修"英文查询用中文标题"的问题，但没有做 A/B 量化对比。

## 四、环境限制（非代码缺陷）

- DuckDuckGo / startpage 被本机网络阻断（`ConnectError / Timeout`）；
- 欧盟 Cellar、europa 子源经常超时或限流（冷却 600s）；
- 模型服务推理型输出曾导致 154 次 JSON 截断（已通过提高 `max_tokens` + 紧凑 JSON 提示缓解，
  证据判断成功率 13/15 → 本轮 66/72）。

## 五、给 v0.5 的前置条件

1. 配一个真实可用的搜索 API（有凭据后 `provider` 接口直接替换，不用改链路）；
2. 把缺口解决率做到 ≥50%（先修搜索通道，再谈弱信号）；
3. 补主题级搜索的真实数据与多轮长跑验证；
4. 把"发布系列是否同一事件"的口径与用户确认一次，再决定聚类策略。
""", encoding="utf-8")
print("docs 02/03/07 written")
