# CHANGELOG

## v0.6.1 — 2026-11-29

> 主题：**把外部研究成果变成可运行、可追溯的采集能力** —— 251 条外部来源 → 真实验证 51% 可用 →
> 融合去重成 390 条统一登记表 → 首批启用 10 个已证实来源 → 真实采到 187 条新材料并走完事件与弱信号链路。
> 分支 `dev/v0.6.1`（基于 `dev/v0.6`），未合并 main。

### 交付质量审计（Stage A）
- 逐项复核外部交付 10 份文件 / 251 条记录 / 44 字段：**JSON↔CSV 11,044 单元 0 差异**（唯一可无条件采信的属性）。
- 查实系统性缺陷：`09_IMPLEMENTATION_HANDOFF.md` 是 `00` 的复制件（行重合 92%，无任何 DDL/映射）；
  `source_group_id` 是**主题关联**而非同源转载（37 个多记录组中 24 组跨 publisher、14 组跨国家）；
  质量分 8 项分量 7 项饱和（88% ≥80 分、32.3% S 级但 `SAMPLE_VALIDATED=0`）；
  4 条用第三方站（apis.io）冒充官方；83/251 `source_id` 不合规。**未发现伪造数据。**

### 数据融合（Stage B）
- 141 + 251 = 392 → **390**（跨库端点完全相同仅 1 对）；`self_built` 140 / `gemini` 188 / `merged` 62。
- 44 个字段逐字段映射（25 个有损，全部落 `provider_payload` 原文），**0 字段静默丢失、0 条无法映射**。
- 424 条身份冲突（`org_us_gov` 一组织挂 34 个 publisher 等）→ 95 行人工审核队列。
- 独立性口径：拒绝采用上游 `source_group_id`/`organization_id`，降级为 `provider_group_hint`。

### 真实网络验证（Stage C）
- **251 条全部发起真实请求**：L1 89.6% / L2 77.3% / L3 66.5% / **L4 51.0%**（128 条）。
- 端点修正实验：从记录自身派生候选端点（GitHub `releases.atom`、备用端点、API 基址），
  **19 条被修正（15 条达 L4）**，L4 由 113 提升到 128。
- 9 条 robots 禁止、22 条 403、5 条 DNS 失效——一律如实记录，不绕过。

### 适配器补齐（Stage D）
- 新增 `sdmx`（SDMX-JSON / SDMX-ML 2.1 → 数据点：value/unit/period/status，真实 ECB+Eurostat+World Bank 样本）、
  `github_releases`（atom 优先、REST 兜底、prerelease 不猜）、`changelog_diff`（指纹三态差分）。
- `json_generic` 补 7 处缺口；`html` 支持 8+ 种日期格式与编码链；声明 kind 13 → 16。

### 安全与质量门禁（Stage E）
- **IP 钉扎**消除 DNS TOCTOU（每跳+每次重试重新解析，Host/SNI 保留）；总 deadline 30s；MIME 白名单+magic 校验。
- 统一 `redact()`；导入分批短事务（2000 条 → 10 片、最长 0.45s）；JS 渲染默认禁用（零请求）。
- 独立性守卫：`INDEX_AS_PUBLISHER_SUSPECT`（实测 13 条）、`INDEPENDENCE_KEY_CROWDED`、`assert_signal_safety`。
- **修复 v0.6 遗留缺陷**：`registry_sources.enabled` 服务端默认 1 导致导入即全开（实测 390/390），
  现改为显式 `False` + `enable_batch.py --reset` 归零。

### 材料入库（Stage G 关键修复）
- 新增 `registry/ingest_bridge.py`：适配器条目 → `articles` + `material_links`，复用 v0.5 的
  去重语义（canonical URL / 内容哈希 / 近似重复），逐条 SAVEPOINT，记录 `registry_source_id`/provider 溯源。
- **修复"入库但不可用"隐蔽缺陷**：Atom 无 `<content>`、RSS 无摘要时正文长度为 0，下游聚类直接跳过；
  增加受预算约束的详情页兜底（同一 HttpClient，SSRF/限速/预算不变）。

### 分批准入与端到端验收（Stage F/G）
- 核心订阅候选 **50**（Tier1 10 + Tier2 40），全部 `status=verified` + primary + 结构化或有日期列表；
  **默认全关，首批只开 10 个**（含 4 个外部交付源）。
- 真实采集：10 源 → 9 成功 1 需映射 → **187 条新材料**、227 条 `material_links`、
  `published_at` 缺失 0、185 条标 `BACKFILL`（不进实时热点）。
- 事件聚类 38 篇 → 38 事件；弱信号 20 候选 → **新增 0、更新 20**（未制造虚假热点）。
- 追加验证：暂停来源零新增请求；失败 → 熔断 open/退避 12h → 成功一次即恢复计数与熔断。
- 测试：后端 **355 passed**（新增 55 例）、研究工具 **50 passed**、浏览器验收 **5/5 PASS**。

### 已知限制
见 `docs/v0.6.1/08_KNOWN_LIMITATIONS.md`：单次探测≠长期稳定（`lts_stable` 恒 null）、
只启用 10 个源（规模结论仍来自仿真）、正文覆盖 52/187、SDMX 3.0 未实现、无账号体系仅限本机。

## v0.6.0 — 2026-11-29

> 主题：**从"订阅采集"升级为"信息源注册中心"** —— 六层来源身份、程序化来源验证、批量导入与人工复核、
> 采集适配器栈、健康与漂移监测、按 `next_run_at` 的调度 v2，以及 141 个官方渠道的真实采集基准。
> 研究与生产同仓分目录：`research/v0.6/source_engineering/`（实验）与 `backend/ frontend/`（生产）。

### 信息源数据工程（研究，12 份报告 + 可运行工具）
- **来源验证工具箱 `se_v06`（14 模块、50 个离线单测）**：SSRF/robots 合规、受控 HTTP（限速·重试·ETag·体积上限）、
  格式与编码识别、RSS/Atom/JSON/XML/Sitemap/HTML/PDF 解析、八级日期瀑布、指纹去重、六层身份与 ID 规则、五级探测流水线。
- **141 个官方渠道实测**（10 领域、12 种接入机制，三轮迭代）：入口可达 133/141、端点可用 105/141、
  样本可解析 **75/141（53.19%）**；按接入方式 rss 73.17%、atom 75%、json_api 38.30%、html_list 50%。
- **正文提取横向对比（35 篇冻结语料，含 JS 渲染与 PDF）**：trafilatura 修复后可用率 0.833 / 完整度 0.689 / 精确度 0.929；
  发现并修复 3 个自身实现缺陷（BOM 识别、限速器重复计时、trafilatura YAML 元数据头污染 29/31 篇）。
- **来源身份与独立性**：141 源 → 122 发布主体 → 109 机构 → 127 分组；按 primary 角色计 **89 个独立机构**，
  naive 口径会虚高 **1.58×**（索引库/镜像/多入口）。
- **调度与容量仿真（本地 loopback，无外网压测）**：200 源现状设计 p95 陈旧度 361 分钟、漏采 11.2%、48 小时内 47 源被永久停用；
  推荐方案 p95 53–116 分钟、漏采 0.58–2.6%、零永久停用。

### 生产：信源注册中心（后端）
- 新增迁移 `0011_v06_registry` / `0012_v06_publisher_role` / `0013_v06_drift_events`（12 张新表 + `publishers` 加列），
  全部幂等，真库副本实测连跑两次第二次 `applied 0`、数据行数不变。
- `backend/app/registry/`：`identity`（URL 规范化/稳定 ID/独立性/质量六维）、`service`（状态机+审计）、
  `import_service`（JSON/CSV dry-run→提交，幂等）、`review_service`、`probe_service`（五级探测+三重刹车）、
  `health_service`（失败连击/退避/熔断/6 类漂移）、`adapters/`（feed/json/sitemap/html/pdf/js_render/api_auth/manual + 降级路径）。
- `scheduler/registry_runner.py`：per-source `next_run_at` 优先级认领，取代 v0.5 的 `12/tick + sorted(ep_id)`；
  200 源 20 tick 实测全部认领、饥饿 0。同时修复 v0.5 遗留：`log` 未定义（4 处 NameError 掩盖真因）、`recover_after_restart` 未接入。
- 新 API 18 个端点（`/api/v1/registry/*`）：列表/详情/治理补丁/探测/批量探测/健康/漂移/独立性/分组/机构/导入/复核/导出。
  既有 v0.5 API 与数据模型零改动。
- 测试：`pytest backend/tests -q` → **292 passed**（新增 68 个 v0.6 用例，全本地 loopback，不访问外网）。

### 生产：信源管理页面（前端）
- 新增 5 个路由：`/sources/registry`、`/sources/registry/:source_id`、`/sources/import`、`/sources/health`、`/sources/review`，
  全部沿用 v0.5 设计系统（token、原语、表格/筛选范式），未重设计既有页面。
- 全中文化枚举字典 17 张（issue code / drift kind / role / tier / 领域 / 接入方式 …），`tsc -b` 0 错、
  `vite build` 通过、浏览器验收 5/5 PASS（真实 141 源数据）。

### 文档
- `docs/v0.6/source_engineering/00–11`：系统审计、方法学、采集基准、提取对比、身份治理、调度基准、登记表 Schema 与数据、
  适配器推荐、生产集成交接、已知限制。
- `docs/v0.6/ANTIGRAVITY_UI_HANDOFF.md`：路由/组件/设计系统/页面流程/截图/已知问题/优化优先级/后端禁区/验收要求。
- `docs/v0.6/ui_screenshots/`：7 张 1366×900 全页截图。

## v0.5.0 — 2026-11-29

> 主题：**v0.4.2 可信证据与并发预算核心修复 + 搜索与事件聚类升级 + 全站桌面工作台重设计 + v0.5 去偏置弱信号与机会发现**。

### 核心缺陷修复（v0.4.2 底座加固）
- **AI 证据原文字符级核验（`research/quote_verifier.py`）**：彻底移除 `text[:400]` 截断兜底；支持 NFKC/空白/标点归一精确字符偏移定位（`article_text[char_start:char_end] == snippet`），区分 `VERBATIM`、`TRANSLATION`、`PARAPHRASE`、`UNVERIFIED`；关键数字不一致或无法定位的引文一律拦截并降级 `INSUFFICIENT_EVIDENCE`，每条核实主张独立写入 `EvidenceDiscovery`。
- **信息缺口唯一 `gap_id` 更新**：废除按 `gap_type` 批量更新；存在 `still_missing` 时封顶 `PARTIALLY_RESOLVED`；单条缺口自身引语未过核验时严禁借用同篇其他主张引语蒙混过关。
- **`HISTORICAL_EVIDENCE` 全链路统一裁决**：超过 30 天材料统一写入 `evidence_class = final_evidence_class = 'HISTORICAL_EVIDENCE'`，贯穿证据表、事件文章、时间线、缺口、提醒与统计报表。
- **原始材料身份与二分图独立信源计数（`events/source_identity.py`）**：剥离中英文通讯社电头生成 `REPRINT:<sha1>`，修正参考文献 DOI 误提取；用 `(material_key × publisher_key)` 最大二分图匹配维护事件四维独立计数（`article_count`、`primary_material_count`、`independent_source_count`、`verified_evidence_count`），并对运行库全量回填。
- **部分失败显式追踪与运行中暂停/取消检查点**：补齐 7 处运行中 `tasks.checkpoint()`，经真实运行线程栅栏测试验证暂停后零后续外部请求；`EventUpdate` 幂等去重。
- **原子预算台账（`research/budget.py`）**：全程持 `RLock` 执行 `BEGIN IMMEDIATE` 原子结算、预留令牌防重复结算、`AiCallError` 携带已消耗 `credits`、重启未结算回收 `reconcile_unsettled()`，无单价搜索通道诚实标记 `PARTIAL_UNCONFIRMED`。
- **8 级原始发布时间提取与未知时间保护（`research/date_extractor.py`）**：保留抓取原始 HTML 与 `Last-Modified`（不冒充发布时间），缺失发布时间统一标 `UNKNOWN_DATE` 并在今日情报、简报、事件聚类进展与弱信号序列中全程隔离。
- **性能与安全加固**：`/api/v1/health` 延迟由 `>1.5s` 降至 `<60ms`；修复双字中文全文检索；拦截 Obsidian 导出与数据库备份 `..` 路径穿越。

### 搜索与事件聚类升级（Stage B）
- 新增 36 条跨 10 类真实场景冻结搜索基准；修复中文查询触发 `OfficialSiteProvider` 全局熔断与 `_arxiv` 过严引号；新增免密 `OpenAlex`、`Algolia HN`、`GDELT`、`LocalCorpus` 通道，加入英文词边界相关性校验与 L1 权威度 RRF 重排（客观目标权威域名 Top-5 命中率 `11.11% → 77.78%`）。
- 保持冻结聚类基准 `reference_events.json` 零修改，升级混合召回与七类关系边界判据（冻结 335 篇成对精确率 `44.44% → 99.36%`、召回率 `2.47% → 95.68%`；非系列子集召回率 `50.00%` 并列披露）。

### 全站产品体验与前端重设计（Stage C）
- 重构全站 14 个视图，落地浅色暖白纸张与深色黑曜石（`#0B0F17`）双主题、7 层认知徽章体系、四维独立性漏斗条、五维北京时间条、`Ctrl+K` 全局命令面板与零裸露开发者枚举，并通过多轮真实浏览器双视口（`1440×900`、`1280×800`）视觉审查闭环。

### 新增：v0.5 弱信号与机会发现实验室（Stage D）
- 新增迁移 `0010_v05_weak_signals`（5 张表）与第 11 个后台调度任务 `weak_signals`。
- 实现七重去偏置弱信号检测器（跨机构独立源 `≥ 2`、发布机构香农熵 `≥ 0.45`、活跃源体量归一化、隔离转载/补采/主动搜索回声及样本不足诚实弃权）与 8 维可解释评分。
- 实现主动反向证伪引擎（`signals/falsifier.py`）、零 TAM/ROI 伪造的定性机会假设推演抽屉（`signals/opportunity.py`）及保笔记 Obsidian 导出（`signals/export.py`）。
- 完成 4 个历史截止时间窗口回放验证（`0` 未来泄漏，`31/31` 引文逐字匹配）与全量 **`222 passed`** 回归验证。

## v0.4.1 — 2026-11-28

> 主题：**系统集成与真实运行验收**。不新增业务模块，只把已有能力连成闭环，并接受独立第三方验收。

### 修复（全部经独立审查确认并复核）
- **自动调度只注册 4 个 job** → 改为声明式 10 个 job（新增研究任务消费、关注搜索、信源验证）；
  根因是 v0.4 的字符串替换锚点不匹配、静默失败。
- **事件时间线从未写入却记 OK** → `add_update` 为 keyword-only 签名，代码传了不存在的 `summary/reason`；
  兜底使用了不存在的列；步骤状态写死为恒真。改真实签名 + 13–17 步各自独立失败 + 显式成功标志。
- **Windows 单实例锁失效（可双开调度器）** → `os.kill(pid,0)` 抛 WinError 87 被当作进程不存在；
  改用 `OpenProcess + GetExitCodeProcess`。
- **`'int' object is not iterable` 反复杀死任务** → `new_facts` 是"计数(int)"却被当列表迭代；
  改用 `new_fact_items`，并让单条材料异常不再终止整个任务。
- **零产出仍标 COMPLETED** → 判定式包含轮次开始就已累加的 `queries_used`，分支不可达。
- **证据只写证据表、未挂 `event_articles`** → 事件档案看不到材料；写入后统一 `link_to_event`。
- **候选信源渠道抽取用正文文本找 HTML 链接** → 新增 `fetch_html()`，渠道记录 0 → 271。
- **模型与数据库列不一致 5 处**（`search_result_id` / `extraction_status` / `claim_text` 等）。
- **质量闸把无关官方页面当相关结果** → 增加相关性硬下限（`rel < 0.12` 即使官方域名也拒绝）。

### 新增
- `research/tasks.py`：8 状态机 + 合法转换矩阵 + 6 个检查点 + 心跳/回收/重启恢复。
- `research/budget.py`：调用级预算（reserve/settle/release）+ `budget_ledger` 台账。
- `research/pipeline.py`：17 步材料处理链 + 8 类证据分级。
- 迁移 `0008_v041`：任务状态审计、预算台账、证据分级、溯源字段。
- 实测基准：`evidence/v0.4.1/search_benchmark_20q.json`（20 条冻结查询）。

### 数据（验收时点）
- 事实主张 124 → 744；时间线新增进展 0 → 19；有效证据 1 → 28；缺口完整解决 0 → 39。
- 聚类错误合并 13 → 5，同事件精确率 0.2353 → 0.4444；召回率仍 0.0247（标注口径争议，已并列两套口径）。

## v0.4 — 2026-11-28

> 主题：**主动情报获取与证据补全**。从"被动聚合"升级为"有界主动研究"。

### 新增
- 统一搜索接口与 11 个 provider 适配器（searxng/brave/tavily/exa/serper/ddgs/bing_html/
  so360/crossref/official_site/jina_reader），支持限速、配额、冷却、缓存、脱敏。
- 信息缺口识别（11 类）、AI 搜索计划生成（含规则兜底）、有界研究循环（轮次/查询/页数/预算硬上限）。
- 证据判断与分级、缺口状态机、研究报告与 Obsidian 导出、候选信源发现与验证。
- 前端：主动研究首页、任务详情、候选信源；事件详情新增"证据完整性"与"主动研究"入口。

### 修复（v0.3 遗留）
- 中文 FTS 索引真正生效（`fts_with_title_zh` 2 → 677，`欧盟` 检索 0 → 3 条）。
- 聚类评测口径（B-cubed 纳入全部 335 篇；错误合并拆三类；进展识别与同事件判定分离）。
- 证据独立性：按 DOI / arXiv / 转载组计数，同一原始材料只算一个独立来源。
- 语义召回接入主流程并可安全降级。

## v0.3.0 — 2026-11-28

> 主题：**从文章聚合升级为事件驱动的信息工作台**。新增事件识别、跨信源聚类、事件档案、
> 时间线、事实与证据、持续追踪、事件级简报与 Obsidian 归档；同时修掉 v0.2.3 遗留的
> 5 个稳定性缺陷（调度吞吐、停滞检测不可达、预算并发、补采窗口、模型熔断）。

### 新增：事件系统
- 13 张新表（迁移 `0006_events`，**纯新增，不改旧表**）：events / event_articles /
  event_updates / event_claims / entities / event_entities / event_relations /
  event_watchlist / event_history / clustering_jobs / user_event_state /
  event_embeddings / ai_service_state
- 五阶段聚类：资格判断 → 事件种子（复用 L2，零成本）→ 四路召回 → 可解释打分 → AI 边界判断
- 6 类判定：SAME_EVENT / EVENT_UPDATE / RELATED_EVENT / SAME_TOPIC_ONLY / UNRELATED / UNCERTAIN
- 两条高精度规则短路：标题几乎一致（≥0.90）、批量发布（同发布者+同类型+3 天+标题≥0.60）、
  版本系列（同发布者+同版本号+14 天）
- 时间窗口按事件类型动态（产品 45 天 … 科研 900 天）
- 事实主张 7 态（DIRECTLY_SUPPORTED / CORROBORATED / SOURCE_CLAIM / DISPUTED /
  INSUFFICIENT_EVIDENCE / CORRECTED / RETRACTED），转载不计独立证据
- 事件状态机 7 态 + 实质变化检测 11 类 contribution_type（转载/补采不触发提醒）
- 事件重要性独立计算（前 3 篇均值 + 证据加分 + 进展加分，**不取文章最大值**）
- 人工干预：合并/拆分/增删证据/改标题锁定/撤销，全部写 `event_history`
- 多语言语义检索：`embedding.py`（MiniLM 多语言 384 维，CPU 7.4ms/条，跨语言 top1 0.450→0.930）
- 事件级简报 6 板块 + Obsidian 事件档案导出（**不覆盖用户手写笔记**）
- 前端：今日情报（事件优先）、事件中心、事件详情（三栏研究工作台）、关注与更新中心
- v0.4 交接契约：`GET /events/{id}/gaps`、`POST /events/{id}/import-evidence`

### 修复（v0.2.3 遗留）
- **停滞检测不可达分支**：`queue_drain.py` 先 `queue_empty; break` 再判 `STALL`，第二段永远不可执行
  → 抽出 `stall_decision()` 纯函数并加回归测试
- **调度吞吐写死**：`auto_run(6,3)` 每 15 分钟 → 9 个参数全部可配置 + `adaptive_plan()` 按积压/
  健康度/预算动态调节（不盲目提高并发）
- **并发预算越过上限**：新增 `governor.acquire_slot()`（已花费 + 在途预留 + 预估 > 上限即拒绝）
- **补采窗口写死 30 天**：改为 `IW_AI_BACKFILL_DAYS` 可配置 + 测试
- **模型服务无熔断**：新增连续失败检测/自动暂停/指数退避冷却/试探恢复/手动恢复/7 类失败统计

### 测试
- 新增 `backend/tests/test_events_v030.py`（25 项）：停滞判据、补采配置、失败分类、熔断、
  预算预留、自适应批次、日期不编造、类型推断、时间窗、跨类型降权、批量规则、事件落地、
  同事件合并、转载不产生进展、补采不算进展、重要性非最大值、人工锁定、合并/拆分/撤销、
  增删文章、关注未读、档案八段、导出保留记、简报去重、API 契约
- 全量：**82 passed**


## v0.2.3 — 2026-11-28

> 主题：**运行稳定性专项**。不新增产品功能、不重新选型、不动信源；只让"自动采集→分析→筛选→展示"
> 这条链路真的能连续跑下去。

### 修复（都是真实缺陷）
- **队列饥饿（P0）**：`pick_l2_queue` / `pick_l3_queue` 原来先取 `limit*8` 行、再在 Python 里过滤掉
  已完成的行。排序靠前的位置一旦被"已完成且缓存有效"的文章占满，队列就返回空 ——
  明明有待分析的文章却排不上。现在**在 SQL 里就排除缓存有效项**，再排序取前 N；
  `count_queue()` 用 COUNT 给出真实队列长度（旧实现的 `len(pick(1000))` 会被这个上限截断）。
- **缓存失效不全（P0）**：v0.2.2 只比较 `content_hash/prompt_version/model`，但
  ① 分析期间正文被更新时，DONE 记录写的是**分析后**的哈希 → 下次误判为"缓存命中"；
  ② 因"层级不够"被 SKIPPED 的 L3，层级升到 S/A/B 后不会重跑。
  现在哈希在进入 RUNNING 时快照，SKIPPED 记录也参与失效判定。
- **失败被算成成功（P0）**：`analyze_article()` 里 `result["ok"]` 初始化为 True，非致命的
  `CALL_FAILED` 不会改它，于是调用方把失败计入"已完成"。现在 `ok` 由各阶段结果推导，
  并新增 `did_work` / `ran_stages` / `failed_stages` / `partial_failure` 供上层准确计数。
- **成本重复记账（P0）**：`chat_json` 在解析 JSON **之前**就写了 `ok=True` 的账，解析失败后又写一条
  `ok=False` —— 同一次调用被记两遍。现在先解析、再落账，一次尝试只有一条记录。
- **失败调用费用遗漏（P0）**：`_today_usage_full()` 只统计 `ok=True` 的行，而模型返回了内容却被截断
  的调用**是真扣 credit 的**。实测这部分有 **40.11 credits / 96 次**完全没进预算 → 预算被低估。
  现在 tokens/credits 统计全部调用，并把 `failed_credits_today` 单列。
- **预算闸只在入口检查（P1）**：重试循环可能把当日额度打穿。现在每次尝试前都复查预算。
- **`article_analysis` 成本累加（P1）**：`+=` 会让重跑一次就把花费记两遍。现在按阶段表的
  DONE 记录**对齐**（求和而不是累加）。
- **僵死 RUNNING 卡队列（P1）**：进程被强杀后 stage 停在 RUNNING，10–15 分钟内不会被重取。
  新增 `release_stale_running()`（调度器每轮自愈 + drain 启动时回收），SQL 条件也允许回收。
- **API Key 发送范围（P0，安全）**：v0.2.2 仍会向"本机 4 个候选端口"依次探测并携带凭据。
  现在**只发往用户配置的 `IW_AI_BASE_URL` 这一个地址**，取消候选列表；
  要探测别的地址必须显式 `--base`，非本机还要 `--allow-remote`。

### 新增
- `GET /api/v1/analysis/status`：队列深度（L2/L3/合计）、缓存失效条数、覆盖率、
  吞吐（条/小时）、10 分钟粒度调用速率序列、今日/24h 成功率、credits 消耗与剩余、
  平均每调用成本、失败次数与失败已花费、24h 失败原因 Top5、模型与提示词版本。
- 前端「系统状态」的 AI 区块升级为**AI 运行状态**面板（含速率条形图与失败原因列表）。
- `scripts/queue_drain.py`：预算内持续消化队列，优先级驱动（关注/收藏 → 近期发布 → 高价值层级 → 最新），
  过旧补采不排队；带停滞检测（队列非空但取不到 → 记 STALL 并停止）与失败熔断。
- 队列优先级与补采保护：`BACKFILL` 超过 30 天（`IW_AI_BACKFILL_DAYS`）默认不排队，
  但用户收藏或命中关注主题的仍然处理。

### 测试
- 新增 `backend/tests/test_stability_v023.py`（12 项）：队列饥饿、缓存失效矩阵、失败不计成功、
  失败计费、单次尝试单条账、预算闸、单地址凭据、状态接口契约、优先级与补采保护、僵死回收。
- 全量：**57 passed**。


## v0.2.2 — 2026-11-28

> 主题：**AI 真正接通 + 质量验收**。不新增产品功能，只做接通、修复与验收。

### 安全修复
- **`scripts/ai_eval.py` 凭据外发风险**：v0.2.1 的候选地址里含 `https://api.openai.com/v1`，
  一旦配置密钥，探测会把 `Authorization: Bearer` 发给第三方主机。
  v0.2.2 改为**本机/私网白名单**：只有 loopback/私网地址携带凭据；远程地址必须显式 `--allow-remote`，
  并在输出里记录 `credentials_sent_to` / `credentials_withheld`。
  `scripts/ai_setup.py` 采用同一策略，且**不会**把密钥写进日志或报告。

### AI 接通
- 本地 OpenAI 兼容反代（`IW_AI_BASE_URL=http://127.0.0.1:7863/v1`）接通，凭据只从 `.env` 读取
- `scripts/ai_setup.py`：探测本机模型清单、打开数据库 `ai.enabled`、设置 credits 预算
- **真实成本记账**：每次调用记录反代返回的 `usage.credit`（`ai_usage_logs.credits`），
  并有 `IW_AI_DAILY_CREDIT_LIMIT` 硬闸（默认 500）
- 适配**推理型模型**：自动放大输出预算、空输出重试、非法 JSON 重试、`reasoning_content` 与答案分离

### 调度与阶段分离
- 新增 `article_analysis_stage` 表：L2（基础）与 L3（深度）**各自**记录
  status / model / prompt_version / content_hash / tokens / credits / latency / error
- **修复 L3 饥饿**：v0.2.1 里 L2 完成会把 `processing_status` 改成 `ANALYZED`，
  L3 的候选选择条件永远选不到 → 深度分析实际上从未自动执行。
  现在 `pick_l2_queue()` / `pick_l3_queue()` 分开选，调度器 `auto_run()` 先补 L2 再对 S/A/B 做 L3
- L2/L3 缓存键分别为 (stage, content_hash, prompt_version, model)，换 L3 模型不会让 L2 失效

### AI 结果保护
- `articles.ai_verified` / `ai_verified_at` / `ai_fields_locked`：AI 写入后锁定字段
- 规则重评估（`reprocess` / `/quality/reassess`）**不再覆盖**被锁定的字段
  （content_kind / value_tier / primary_domain / secondary_domains / topic_tags /
  global_importance / domain_importance / title_zh / summary_zh）

### 评测与验收
- `scripts/ai_benchmark.py`：用**现有 200 条冻结评测集**逐条跑真实模型，
  报告每项指标的**真实分母**，支持多模型对比、断点续跑、每模型独立原始文件
- `scripts/ai_audit.py`：逐条核查 AI 输出的**原文依据**（数字可归因、引用可逐字核对）
- 新增 `backend/tests/test_ai_v022.py`（9 项）：凭据安全、阶段缓存独立、队列不饥饿、
  AI 锁定不被覆盖

### 迁移
- `0005_ai_stages`：`article_analysis_stage` 新表；`articles` +4 列；`ai_usage_logs` +2 列


## v0.2.1 — 2026-11-28

### 新增（信息质量）
- **价值分层 S/A/B/C/D/U**：硬门槛 + 多维评分（影响范围/新颖性/证据价值/长期影响/独特性/完整性/置信度），
  论文与数据集默认封顶 B，例行公告只会是 C
- **首页准入门槛**：`GET /api/v1/home` 取代按时间取前 10；含同机构 ≤2、同领域 ≤3、同事件一条、
  不足 10 条不硬凑、未分析内容进"尚待判断"区
- **12 种内容类型**（与领域完全独立）+ **内容驱动领域判定**（三字段并存：内容/机构/渠道）
- **时间模型 6 状态** + 7 个时间字段分离；历史补采不进今日情报
- **语言识别 v2**：脚本 + 停用词打分，记录 method 与 confidence，不再默认 en
- **分层 AI 流水线**：L2 一次调用完成分类+中文标题+摘要+关键事实，L3 仅对 S/A/B 候选；
  缓存键 = content_hash + prompt_version + model + level
- 质量 API：`/quality/distribution`、`/quality/reassess`；文章列表新增
  `quality` 快捷筛选、`value_tier` / `content_kind` / `time_state` 过滤与 `sort=global`

### 修复
- **历史简报窗口错误**：`build_brief(day=...)` 之前内部仍用 now-24h；现按本地自然日窗口，
  支持时区（默认 Asia/Shanghai），并标注 `rebuild_from_backfill`
- 语言被 feed 元数据/机构国家覆盖 → 只看标题与正文
- 分类继承机构领域 → 改为内容判定 + 置信度 + 回退标记
- `_collector_of` 误用 `adapter_hint` 自由文本 → 改为读订阅上的真实适配器名

### 采集与信源
- 学术 API 全部加上时间窗与条数上限（datacite/zenodo/hal/arxiv/biorxiv/clinicaltrials）
- 停用 4 个零产出且失败的订阅（记录保留，可恢复）
- 新增 10 个实测通过的信源（LoC、UN Population、Pew×2、worldsteel、CB Insights、JETRO×3、US Chamber）
- 12 个领域现在都有实际订阅与内容

### 迁移
- `0003_value_time_lang`（articles +15 列 / article_analysis +5 列）
- `0004_domain_method`（domain_method / domain_confidence / topic_tags）

### 测试
- 新增 `backend/tests/test_quality.py`（15 项）与 `test_api_v021.py`（6 项）
- 全量：**35 passed**

### 未验证
- AI 真实模型调用（本地反代需密钥，环境无凭据）
- Docker 镜像实际构建（本机无 Docker）


## v0.2.0 — 2026-11-27

### 新增（v0.2）
- AI 处理流水线：分类 / 中文标题 / 结构化摘要 / 七维重要性评分 / 简报叙事（OpenAI 兼容接口）
- 成本与预算控制：分任务模型、日 token 与费用上限、用量日志、失败不落假数据
- 每日情报简报：四块结构 + 规则版（无密钥）+ AI 增强版 + Markdown 导出
- 关注主题：包含/排除关键词 + 领域/地区/信源限制 + 命中原因
- 收藏与阅读状态：收藏 / 稍后读 / 已读 / 未读 / 不感兴趣 / 标签
- 笔记与 Obsidian 导出：稳定文件名、不覆盖已有笔记、默认只导出摘要
- 系统设置页：AI 预算、评分权重、采集参数、主题、备份

### 新增（v0.1）
- Phase 1 信源库导入（1 170 机构 / 2 830 渠道 / 2 983 入口，幂等 + 三方核对）
- 采集引擎：RSS/Atom、6 个 API 适配器、6 个配置化网页列表适配器
- 调度：APScheduler + 单实例锁 + 到期判定 + 连续失败自动暂停
- 正文提取：feed 全文 → trafilatura → meta 描述 → 标注缺失
- 三层去重：精确 / 近似 / 跨信源相关组（只标记不删除）
- 信息流、详情阅读、全文搜索（FTS5 trigram，中文子串可用）
- 采集管理与健康状态（10 类运行时状态，与 Phase 1 验证状态分离）
- 前端 7 个页面（React + TS + Vite + Tailwind + TanStack Query）

### 修复（开发过程中）
- SQLite 并发写 `database is locked` → 写锁 + 采集分两阶段（无锁网络 / 加锁入库）
- 近似去重"与自己比较"导致全部条目被判重复 → 增加 `exclude_id`
- FTS5 在写事务内同步失败 → 改为事务提交后同步
- `alembic_version` 被隐式事务回滚导致基线重复执行 → env.py 显式 commit
- ClinicalTrials 空 `pageToken` 返回 400 → 空值不传
- HAL API 字段返回 list 导致解析异常 → 统一类型归一
- 中文检索：`unicode61` 无法命中中日子串 → 改用 `trigram`
- 规则初筛把"只有标题的一手公告"误删 → 改为保留并标注正文缺失
- `alembic.ini` 含中文导致 Windows 下 configparser 解码失败 → 改为纯 ASCII

### 已知未验证
- AI 真实模型调用（无密钥）
- Docker Compose 实际构建运行（本机无 Docker）

## v0.1.0 — 2026-11-27
首个可用版本（见上"新增（v0.1）"）。
