# 02 缺陷与修复（逐项：问题 → 根因 → 修复位置 → 验证方式 → 当前状态）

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
- **验证**：库中 `budget_ledger` **745** 条记录，可按任务/类型汇总；
  商业 API 无公示定价时 `confirmed=0`，AI 用实测 `usage.credit`（`confirmed=1`）。
- **状态**：**已实现并实际验证**。

## P0-5 "有效证据"口径错误

- **原有问题**：只要文章挂到了事件就算"证据"，导致"同主题相关材料""转载""无正文页面"
  都被统计为有效证据（v0.4 报的 21 条证据里只有 7 条标独立）。
- **修复位置**：`backend/app/research/pipeline.py` 定义 8 类证据
  （`NEW_FACT_EVIDENCE/INDEPENDENT_CORROBORATION/CONTRADICTING_EVIDENCE/CORRECTION_EVIDENCE/
  HISTORICAL_EVIDENCE/RELATED_MATERIAL/DUPLICATE_EVIDENCE/INSUFFICIENT_EVIDENCE`），
  只有前四类计入"有效新增证据"；每条证据必须带 `claim_id`、原文 `snippet`、判断理由、独立组。
- **验证**：库中证据判定 129 条，其中有效 **26** 条、独立 17 条。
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
  当前库中 `articles.search_result_id` 非空 **226** 篇。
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
  当前候选 63 个、VERIFIED 7 个、渠道记录 271 条。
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
  is_backfill=0, source_article_id=2242`
  （即该函数以前**不可能**写出记录，现在可以）。

### ② 单实例调度锁在 Windows 上失效（两个调度器可同时跑）

- **现象**：第二个进程启动时仍打印 10 条 `Added job` 并覆写锁文件。
- **根因**：`_pid_alive` 用 `os.kill(pid, 0)`，Windows 上对其它会话的 PID 抛
  `OSError(WinError 87)`，被当成"进程不存在"。
- **修复**：Windows 分支改用 `OpenProcess + GetExitCodeProcess`
  （`PROCESS_QUERY_LIMITED_INFORMATION`）；权限不足时**保守认为存活**（宁可不启动，也不双开）。
- **验证**：`{"running": false, "reason": "另一个进程已持有调度器锁（{'pid': 39564, 'started_at': '2026-11-28T11:10:42.797614+00:00', 'port': 8077}）", "jobs": 0}`
  —— 第二实例被拒绝并给出持锁进程信息。

### ③ 虚假成功状态

- **现象**：零查询、零轮次的任务被标 `COMPLETED`，错误只留在 `error` 字段。
- **修复**：`run_round` 在"没有任何可执行查询""完成全部轮次但零产出"两种情况下置 `FAILED`
  并写明原因；`consume_queue` 对"标完成但 `queries_used=0`"的任务改判失败；
  历史遗留的 1 条（`RT0f7cb862ae`）已按审查意见改判并写审计事件。

### ④ 成本口径与台账不一致（已披露，未伪造回填）

- 任务累计 `actual_cost` 34.03 credits，台账合计
  12.45 credits，差额 **21.58**；
- 差额来自 v0.4.1 之前的历史任务（AI 调用直接写 `ai_usage_logs`，未过台账）；
  本轮把"AI 计划费用"也纳入预留/结算，新任务逐笔入账；
- `confirmed=0` 的记录（244 条）都是**无公示单价的搜索通道**，
  按 0 计费并显式标记，不假装已知成本。参见 `evidence/v0.4.1/cost_reconciliation.json`。

### 审查还纠正了本文档早期版本的 3 处不实表述

1. 曾称"事件增量更新链路已通" → 实为**写不进去**（已修，见 ①）；
2. 曾把"0 条实质进展"归因于"SAME_EVENT 判定变严" → 真实原因是写入函数签名不符（已修）；
3. 曾称"无虚假成功状态" → 不成立（已修，见 ③）。


---

## 复核轮次（第二次独立复核）发现的问题与修复

独立审查代理在复核轮次（见 `evidence/v0.4.1/independent_review.md` 的复核小节）确认：
时间线写入 ✅、单实例锁 ✅、五案例 ✅、成本口径 ✅，但发现两个新问题，均已修复：

### ⑤ 「跑满轮次但零产出 → FAILED」是**不可达分支**

- **根因**：判定式里带了 `cur.get("queries_used")`，而这个值在**本轮开始时就已经累加**，
  所以 `produced` 恒为真 —— 分支写了但永远不会触发。实测：修复后仍出现
  "完成但零文章零证据"的任务。
- **修复**：`produced = bool(report["imported"] or report["evidence"] or report["results"])`。
- **验证**：`status_relabel.json` —— 真正"零查询零产出却完成"的任务现为 **0** 条；
  另有 18 条是"有搜索结果但全部被判为无新增"，
  它们保持 COMPLETED 是合理的（任务确实执行了检索与判定，`summary` 已写明"新增文章 0、新证据 0"），
  不算虚假成功。

### ⑥ 发布时间未知的材料**无法被识别为历史材料**（残余风险）

- **现象**：`EVENT_SEARCH` 文章 `published_at` 为空 232/232，
  `time_state` 全为 `UNKNOWN_DATE`，因此 `BACKFILL`/历史判定不可能命中；
  时间线又用 `reported_at=_now()` 写入，理论上存在"旧材料被当成今天进展"的风险。
- **修复**：`pipeline` 增加保守规则 —— 若发布时间未知**且**事件发生时间早于 180 天，
  则把证据分级降为 `HISTORICAL_EVIDENCE`（不写当日时间线），并记录
  "发布时间未知且事件较早 → 按历史材料处理"。当前库中 `HISTORICAL_EVIDENCE` 已有
  **0** 条。
- **仍未解决的**：`published_at` 提取依赖页面元数据（JSON-LD / meta / `<time>` / feed），
  很多站点（尤其 PDF、政府公报）都提取不到。要彻底解决需要正文内的日期解析，
  列入 v0.5；在那之前，本风险**已通过保守降级缓解但未消除**，如实记录。

### 口径统一（复核指出的"实质进展"数字不一致）

`event_updates` 全表 22 行，其中 `is_material=1` 共 22 行，
再细分：`is_backfill=0`（真实新增进展）**19** 行、
`is_backfill=1`（历史补采）3 行。
文档中凡称"实质进展"一律指 **19**（排除补采），涉及 13 个事件。
