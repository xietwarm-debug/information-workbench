# Information Workbench v0.4.2 核心缺陷修复报告 (`01_CORE_DEFECT_FIXES_REPORT.md`)

> 分支：`dev/v0.5` ｜ 数据库迁移版本：`0009_v042_core_fixes`

## 1. 修复总览

针对外部审查提出的 §7.1–§7.8 全部已知核心缺陷，以及 Stage A 全面代码与浏览器实测审计新增发现的 §7.9 可靠性、性能与安全问题，已完成源码级重构与真实 SQLite 并发/集成回归验证。

| 编号 | 缺陷模块 | 根因定位 | 核心修复方案 | 验证测试 | 状态 |
|---|---|---|---|---|---|
| **§7.1** | AI 证据原文核验缺失与 `text[:400]` 冒充片段 | `pipeline.py` 未校验 AI 返回的 `quote` 是否真实存在于正文，且空引文时直接截取 `(text or "")[:400]` 写入 `snippet`，多条主张仅挂接 `claim_ids[0]`。 | 新增 `research/quote_verifier.py`：支持 NFKC/空白/弯引号/全半角标点归一映射回精确字符区间 `(char_start, char_end)`；严格区分 `VERBATIM`、`TRANSLATION`（含跨语种量级换算与专名锚定）、`PARAPHRASE`、`UNVERIFIED`；严禁 `text[:400]` 兜底；未核实引文强制降级 `INSUFFICIENT_EVIDENCE` 且 `snippet=None`；每条核实主张生成独立 `EvidenceDiscovery` 记录。 | `test_v042_evidence_gaps_dates.py` (`test_quote_verifier_*`, `test_pipeline_multiple_verified_claims_*`) | **已实现并验证** |
| **§7.2** | 信息缺口按 `gap_type` 批量误标已解决 | `judge()` 提示词未传 `gap_id`；`_update_gaps()` 按 `gap_type in resolved_gaps` 批量将同类型所有缺口标为 `RESOLVED`，忽略 `still_missing` 与证据真伪。 | 提示词显式传入 `[gap_id=... \| type=...]`；要求按唯一 `gap_id` 返回解决依据与原文引文；无核实证据时零状态变更；当 `still_missing` 非空时最高仅允许标记 `PARTIALLY_RESOLVED`。 | `test_v042_evidence_gaps_dates.py` (`test_gap_resolution_by_exact_gap_id_*`) | **已实现并验证** |
| **§7.3** | `HISTORICAL_EVIDENCE` 状态落库不一致 | `pipeline.py` 仅修改局部变量 `eclass`，未同步更新 `j["evidence_class"]`，导致 `evidence_discoveries`、缺口更新与统计仍保存原始分类（库内 `HISTORICAL_EVIDENCE` 为 0，且存在 21 条 `NULL`）。 | 新增 `_compute_final_evidence_class()` 统一裁决并同步写回 `evidence_class` 与 `final_evidence_class`，贯穿证据表、事件文章关联、时间线、缺口、提醒与 `pipeline.stats()`；迁移 `0009` 幂等修复历史 `NULL` 记录。 | `test_v042_evidence_gaps_dates.py` (`test_historical_evidence_*`) | **已实现并验证** |
| **§7.4** | 原始材料身份未参与独立性判定与计数混用 | `_identity_in_event` 结果未被使用；`EventClaim.independent_support_count` 直接取 `len(support_article_ids)`；通稿识别仅限 4 个美通社域名。 | 扩展 `events/source_identity.py` 剥离中英文通讯社/新闻稿电头生成 `REPRINT:<sha1>`；同源材料强制 `is_independent=False` 并降级 `DUPLICATE_EVIDENCE`；用 `(material_key, publisher_key)` 二分图最大匹配计算真实独立支持源数；事件维护四维独立计数（`article_count`、`primary_material_count`、`independent_source_count`、`verified_evidence_count`）。 | `test_v042_evidence_gaps_dates.py` (`test_source_independence_*`) | **已实现并验证** |
| **§7.5** | 虚假成功、部分写入吞错与重试重复时间线 | 证据/主张/时间线写入异常被静默吞掉仍标 `DONE`/`COMPLETED`；`effective_new_info` 将重复/相关材料误判为有效新信息；`EventUpdate` 缺少重试幂等去重。 | 引入 `partial_failure` 与 `failed_steps` 全链路留痕；全部候选处理失败且零入库时强制标 `FAILED`；`EventUpdate` 按 `(event_id, source_article_id, update_type)` 幂等防重；无核实证据禁止写入实质进展；`effective_new_info` 严格限定有效证据分级。 | `test_v042_reliability_budget.py` & `test_v042_evidence_gaps_dates.py` | **已实现并验证** |
| **§7.6** | 运行中任务暂停/取消存在外部调用漏网 | 缺少 L2 分析前、事实写入前、摘要刷新前检查点；API 暂停/恢复/取消直接改列值（写回 `QUEUED` 且未释放预留预算）。 | 补齐全部 7 处 `tasks.checkpoint()`（`before_plan`、`before_search`、`before_hit`、`before_fetch`、`before_l2`、`before_judge`、`before_write_facts`、`before_summary`）；API 统一走状态机 `tasks.pause/resume/cancel`；通过多线程 `Event` 栅栏实测运行中暂停零后续请求。 | `test_v042_reliability_budget.py` (`test_running_task_pause_resume_and_cancel_mid_execution`) | **已实现并验证** |
| **§7.7** | 预算结算锁竞争、漏计失败费用与未知成本误标 | `settle()` 先释放内存锁再提交 SQLite `actual_cost`；缺少预留令牌与重启对账；`ai_plan` 与 `_run_l2` 未先预留任务预算；`AiCallError` 丢弃已耗费 `credits`；无定价搜索展示为已确认 0 成本。 | `budget.py` 全程持锁执行 `BEGIN IMMEDIATE` 原子结算 + `reservation_id` 幂等防双结 + 超支实记 + `reconcile_unsettled()` 重启回收 + 联动全局 `governor` 日额度；`AiCallError` 携带 `credits`；`summarise()` 明确区分 `CONFIRMED` 与 `PARTIAL_UNCONFIRMED`。 | `test_v042_reliability_budget.py` (8 线程竞争、幂等结算、异常扣费、崩溃恢复) | **已实现并验证** |
| **§7.8** | 主动搜索文章发布时间 0% 提取与未知时间污染 | `fetch_page()` 未返回原始 `html`；`loop.py` 丢弃 `Hit.published_at`；`ingest.py` 将无日期文章标为 `BACKFILL`；24h/简报流用 `created_at` 兜底混入未知时间材料。 | `fetch_page()` 保留 `html` 与 `Last-Modified`；`loop.py` 透传结构化日期；新增 8 级 `date_extractor.py`（API/Crossref/RSS → JSON-LD `@graph` → OG/Meta → `<time>` → 站点/电头/署名 → URL → `htmldate` 抗版权年误报 → 动态头过滤）；无日期统一标 `UNKNOWN_DATE` 并严禁进入今日实质变化/简报。 | `test_v042_evidence_gaps_dates.py` (`test_date_extractor_*`, `test_unknown_date_*`) | **已实现并验证** |
| **§7.9** | `/health` 阻塞、双字中文漏检、任务列表漏状态与路径穿越 | `/health` 每次全表扫描 58 张表并跑全库 `integrity_check`；`ACTIVE_STATUSES` 漏掉 `PENDING`/`RETRY_WAIT`；`<3` 字中文检索漏掉正文与多词组合；备份与导出未拦截 `..` 路径穿越。 | `/health` 改为轻量连接与文件 `stat`（`<15ms`，保留 `full=true` 深度检查）；补全 `ACTIVE_STATUSES` 与 `event_title`；重写双字/多词 CJK 混合检索；新增 `obsidian.resolve_export_dir` 与备份目录白名单校验。 | `test_v042_reliability_budget.py` | **已实现并验证** |

## 2. 数据库迁移与向后兼容

- Alembic 迁移脚本：[0009_v042_core_fixes.py](file:///e:/Work/search/information-workbench/backend/migrations/versions/0009_v042_core_fixes.py)
- 幂等启动保障：[schema.py](file:///e:/Work/search/information-workbench/backend/app/internal/schema.py) 中 `ensure_v042_columns()` 确保测试环境与既有 SQLite 运行库平滑升级，历史 `evidence_discoveries` 中 21 条 `NULL` 分类已安全回填为 `RELATED_MATERIAL`。
