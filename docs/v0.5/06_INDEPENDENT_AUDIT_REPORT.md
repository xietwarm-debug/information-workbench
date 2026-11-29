# Stage E：独立第三方最终验收审计报告 (`06_INDEPENDENT_AUDIT_REPORT.md`)

> **审计角色**：独立质量门禁与最终验收审计员（Independent Quality Gate & Final Acceptance Auditor）  
> **利益冲突声明**：本审计员**未参与** `Information Workbench` 任何后端算法、前端界面、测试脚本或评测数据的编码实现；所有结论均基于对源码、实时只读 SQLite 数据库（`?mode=ro`）、真实测试与类型编译执行、冻结基准哈希、前后渲染截图逐像素核对及 Git 追踪树状态的独立交叉挑战。  
> **审计对象**：`e:\Work\search\information-workbench`（分支：`dev/v0.5`，目标交付版本：`v0.5.0`）  
> **前置门禁对照**：[stage_d_gate_review.md](file:///e:/Work/search/information-workbench/evidence/v0.5/stage_d_gate_review.md)  
> **最终验收裁决**：**PASS（通过最终独立验收，零 P0/P1/P2 阻断性缺陷，准予交付与 `git push`）**

---

## 一、独立终审裁决总览（Executive Verdict）

| 审计模块 | 核查方式 | 核心量化证据 | 独立裁决 |
|---|---|---|---|
| **1. Stage D 前置门禁遗留项（`D-1`..`D-6`）收口** | 逐行复查源码 + 只读查询 `workbench.db` + 运行 `test_v05_weak_signals.py` | `D-1..D-5` 全部在源码闭环并配回归测试；运行库 `29` 条历史 `quote_verified=0` 记录已被 API/统计/报告读路径拦截；全库 `1,410` 个活跃事件四维计数回填率 **`100%`**（`unbackfilled = 0`）。 | **PASS（已彻底收口）** |
| **2. Stage D（v0.5 弱信号、反向证伪、定性假设与历史回放）** | 审查 `signals/*.py` + 复算 `workbench.db` 引文偏移 + 审查 `signal_replay_eval.json` | 7 重去偏置护盾全部在源码硬性生效；在库 `15` 条 `LIVE` 信号 **`100%`** 满足 `independent_source_count >= 2` 且 `publisher_entropy >= 0.45`（最低实测熵 `0.4506`）；`W1..W4` 历史回放未来泄漏 **`0` 条**；引文精确偏移匹配率回放 **`31/31 (100%)`**、在库支撑证据 **`42/42 (100%)`**、在库文章级反例 **`19/19 (100%)`**；`opportunity_hypotheses` 伪造 TAM/ROI/CAGR 违规 **`0` 处**。 | **PASS** |
| **3. Stage C 全站产品重设计与前后视觉证据** | `npx tsc --noEmit` + 审查 `frontend/src/**` + 逐图核验 13 张 Before 与 16 张 After PNG | 前端 TypeScript 严格类型检查 `0` 错误；暖白纸张（`#F8FAFC`）与深色黑曜石（`#0B0F17`）双模式、`1440×900` 与 `1280×800` 双视口、7 层认知徽章、四维独立漏斗条、五维北京时间栏、`Ctrl+K` 命令面板与定性机会抽屉均真实渲染，界面零裸露英文开发枚举。 | **PASS** |
| **4. 自动化回归、基准防篡改、密钥安全与文档诚实性** | 独立执行 `pytest` + SHA1 校验 + `.gitignore` / `git grep` 扫描 + 安全源码核查 | 后端全量测试 **`222 passed, 0 failed`**（耗时 `12.73s`）；冻结聚类基准 SHA1 `a689d8eb1ed17033e04858444b6d2fcc64b7f946` 零改动；`.env` 保持 `cn:deepseek-v4-flash` 且被 Git 忽略；追踪文件零真实密钥/运行库泄漏；路径穿越与逐跳 DNS SSRF 拦截有效；文档如实并列披露非系列聚类召回 **`50.00%`** 与网页有效正文抓取率 **`55.56%`**。 | **PASS** |

---

## 二、前置质量门禁遗留项（`D-1`..`D-6`）闭环核查

在 Stage D 启动前，本审计员曾在 [stage_d_gate_review.md](file:///e:/Work/search/information-workbench/evidence/v0.5/stage_d_gate_review.md) 中给出 `CONDITIONAL PASS`，指出 6 项深水区边界问题。本次终审逐项核对真实代码与运行数据库，确认全部收口：

### 1. `D-1`：API 读路径、全局统计与研究报告过滤历史 `quote_verified = 0` 记录 — **已关闭**
- **源码核实**：
  - [api/research.py](file:///e:/Work/search/information-workbench/backend/app/api/research.py#L253-L257)：`effective_new_info` 现同时要求 `(d.get("effective_class") or "") in EFFECTIVE_EVIDENCE_CLASSES and bool(d.get("quote_verified"))`。
  - [research/stats.py](file:///e:/Work/search/information-workbench/backend/app/research/stats.py#L62-L90)：`overall()` 统计 `discoveries` 与 `independent` 时显式附加 `AND COALESCE(quote_verified, 0) = 1`，并将未过滤原始总行数单独作为 `evidence_discoveries_total_rows` 披露，杜绝历史未核实记录虚增有效发现数。
  - [research/report.py](file:///e:/Work/search/information-workbench/backend/app/research/report.py#L54-L67)：研究报告生成查询已叠加 `COALESCE(d.quote_verified, 0) = 1` 与有效证据分级过滤。
- **运行库与界面双重印证**：只读查询 `data/runtime/workbench.db` 确认 `evidence_discoveries` 表中遗留的 `29` 条 `v0.4.1` 未核实记录（`quote_verified = 0`）已全数被排除在有效核实证据之外；终验截图 `08_research_task.png`（任务 `RT11a42df7d11759ad24`）清晰展示「有效核实证据：`0`（含 3 条历史待核验记录）」及置顶琥珀色诚实警示框。

### 2. `D-2`：单条信息缺口引文核验失败时严禁借用同篇其他主张引文 — **已关闭**
- **源码核实**：[research/pipeline.py](file:///e:/Work/search/information-workbench/backend/app/research/pipeline.py#L1336-L1348) 的 `_update_gaps()` 已增加前置硬拦截：凡 `item.get("_verification")` 中 `quote_verified` 为 `False` 的缺口项直接 `continue` 跳过；若未携带 `_verification` 但提供了非空原始 `quote` 且不在已核实 `default_quote` 中，同样拒绝更新缺口状态。
- **回归测试核实**：[test_v05_weak_signals.py](file:///e:/Work/search/information-workbench/backend/tests/test_v05_weak_signals.py#L402-L421) 构造同篇文章“1 条真引文 + 1 条捏造缺口引文”场景，实测缺口保持 `OPEN` 未被误标解决。

### 3. `D-3`：取消处于 `PAUSED` 状态的空闲任务时自动结算遗留预算预留行 — **已关闭**
- **源码核实**：[research/tasks.py](file:///e:/Work/search/information-workbench/backend/app/research/tasks.py#L307-L314) 的 `cancel()` 现调用 `budget_mod.release_all(task_id, settle_abandoned=True)`，确保暂停期间残留的未结算预留行被立即释放清零。

### 4. `D-4`：事件聚类 `EVENT_UPDATE` 分支对无发布日期文章（`UNKNOWN_DATE`）的污染防护 — **已关闭**
- **源码核实**：[events/cluster.py](file:///e:/Work/search/information-workbench/backend/app/events/cluster.py#L718-L732) 在 `cluster_one()` 的 `EVENT_UPDATE` 分支计算 `is_undated = bool(a is None or a.published_at is None or (a.time_state or "") == "UNKNOWN_DATE")`，将 `is_backfill` 置为 `True` 并将 `is_material` 强制置为 `False`，阻止无原始日期文章刷新 `last_material_update_at` 或触发 `_notify_watch` 关注提醒。

### 5. `D-5`：搜索相关性英文词边界校验、L1 官方加分收紧与外部通道早停约束 — **已关闭**
- **源码核实**：
  - [research/quality.py](file:///e:/Work/search/information-workbench/backend/app/research/quality.py#L71-L97)：`_phase1_domains()` 已附加 `WHERE tier_top = 'L1'`，防止普通聚合媒体因登记在库而获得官方一手加分。
  - [research/quality.py](file:///e:/Work/search/information-workbench/backend/app/research/quality.py#L128-L158)：新增 `_token_in_hay()` 正则词边界校验 `(?<![a-z0-9\u00c0-\u024f])...(?![a-z0-9\u00c0-\u024f])`，彻底消除 `"eu"` 命中 `"lineup"`、`"ai"` 命中 `"trainium"`、`"act"` 命中 `"interactive"` 的短词子串假阳性（单测验证 `["eu", "ai", "act"]` 对无关游戏新闻重叠度为 `0.0`）。
  - [research/providers.py](file:///e:/Work/search/information-workbench/backend/app/research/providers.py#L2421-L2470)：缓存键升级至 `|v05b|`，`SearchRouter.search()` 强制要求 `external_queried == True`（即至少查询过非 `local_corpus` 外部通道）且强相关命中 `relevance >= 0.45` 达标后才允许早停。

### 6. `D-6`：运行库 `workbench.db` 历史 `source_identity` 与事件四维计数全量回填 — **已关闭（附 1 项 P3 观察）**
- **只读 SQLite 实测结果**：
  - 全库活跃未合并事件 `1,410` 个，其中 `article_count > 0 AND COALESCE(primary_material_count, 0) = 0` 的未回填事件数为 **`0`**（回填完整率 **`100.0%`**）；当前多独立信源事件（`independent_source_count >= 2`）共 `30` 个，含逐字核实证据事件（`verified_evidence_count >= 1`）共 `26` 个。
  - 全库 `2,571` 篇文章中，`2,544` 篇已持久化 `source_identity`；其余 `27` 篇（`article_id` `2542..2571`）系 Stage E 实时验收期间（`2026-11-29 07:55..08:01`）刚刚采集入库、尚未轮询到 `event_cluster` 的新订阅文章。核查下游 `cluster_one()`、`source_identity.count_independent_sources_for_articles()` 与 `signals/detector.py` 均会在读取时动态调用 `ensure_article_identity()` / `compute_identity()`，因此**不会造成任何独立信源虚增**（详见第五节 `P3-3` 优化建议）。

---

## 三、Stage D（v0.5 弱信号、反向证伪、机会实验室与历史回放）深度审计

### 1. 数据模型与七重去偏置护盾核查
核查 [0010_v05_weak_signals.py](file:///e:/Work/search/information-workbench/backend/migrations/versions/0010_v05_weak_signals.py)、[signal_models.py](file:///e:/Work/search/information-workbench/backend/app/signal_models.py) 与 [signals/detector.py](file:///e:/Work/search/information-workbench/backend/app/signals/detector.py)、[signals/scoring.py](file:///e:/Work/search/information-workbench/backend/app/signals/scoring.py)：
1. **二分图独立信源硬门槛（`independent_source_count >= 2`）**：`detector.py:579-592` 直接调用 `source_identity.count_independent_sources_for_articles()` 执行 `(material_key × publisher_key)` 二分图最大匹配，同 DOI、同 arXiv 多版本及剥离电头后的同源通稿（`REPRINT:<sha1>`）均折叠为单一材料；单篇未聚类事件无法立项为弱信号。
2. **发布机构香农熵门禁（`publisher_entropy >= 0.45`）**：`detector.py:593-604` 强制拦截单机构连发刷屏。在 `signal_replay_eval.json` 与实时扫描遥测中，`113` 组单源集中发布（如 `DataCite` 单源连发 5 篇 `网站性能`、`UK Government (GOV.UK)` 单部委连发 5 篇交通统计，熵均为 `0.00`）被自动抑制并记录于审计样本。
3. **只读 SQLite 违规扫描**：对 `workbench.db` 中 `weak_signals` 全部在库记录执行 `independent_source_count < 2 OR publisher_entropy < 0.45` 核查，违规记录数为 **`0`**（实测最低机构熵为 `0.4506`）。
4. **主动搜索回声与异常时间前置隔离**：
   - `detector.py:438-441` 硬性排除 `discovery_method != 'SUBSCRIPTION'`（全库 `267` 篇 `EVENT_SEARCH` 主动搜索导入文章零混入）；
   - `detector.py:447-474` 硬性排除 `published_at IS NULL` 或 `time_state == 'UNKNOWN_DATE'`（`88` 篇），并在 `LIVE` 近期窗口排除 `BACKFILL` 历史补采（`112` 篇）。
5. **订阅体量比率归一化、常青话题剔除与诚实弃权**：按近期窗口与前 28 天基线独立材料总量计算 Laplace 平滑频率比，对新接入信源占比 `> 0.75` 施加最高 `45%` 折减（`scoring.py:92-93`），剔除基线 `>= 3` 篇且增长 `< 1.25x` 的常青词，并在窗口有效材料 `< 6` 份或无达标候选时诚实返回 `abstained = True`。

### 2. 历史回放零未来泄漏与 `LIVE` / `REPLAY` 严格隔离审计
核查 [scripts/v05_signal_eval.py](file:///e:/Work/search/information-workbench/scripts/v05_signal_eval.py)、[evidence/v0.5/signal_replay_eval.json](file:///e:/Work/search/information-workbench/evidence/v0.5/signal_replay_eval.json) 与 `workbench.db`：
- **零未来泄漏验证**：4 个历史截止窗口（`W1: 2026-11-13`、`W2: 2026-11-19`、`W3: 2026-11-24` 及启用 `published_at <= T AND collected_at <= T` 双时间戳严格模式的 `W4: 2026-11-27`）分别屏蔽了 `1,130`、`980`、`839`、`650` 篇未来文章，回放产出的 `9` 条弱信号支撑材料未来时间越界数为 **`0`**。
- **独立未来窗口印证**：`W1` 提前检出的「编码智能体与评测沙盒」在后续隔离窗口（`11-14..11-28`）获 AWS、OpenAI、ArXiv AI、medRxiv **4 家独立机构 9 篇材料**跟进；`W2` 提前检出的「运行时上下文漏洞优先级重排」在后续窗口获 CISA、Cloudflare、Google Project Zero、OpenAI **4 家独立机构 7 篇材料**跟进；同期朴素词频基线 Top-10 平均噪音率高达 **`52.5%`**（`W4` 达 `70.0%`）。
- **`REPLAY` 与 `LIVE` 零混染**：回放实验全程在临时隔离副本/只读回滚上运行；核查正式运行库 `workbench.db` 的 `weak_signals` 表，当前仅存 `15` 条 `discovery_mode = 'LIVE'` 记录（`13` 条 `OBSERVING`、`2` 条 `WEAKENING`），**`REPLAY` 污染记录为 `0` 条**。

### 3. 原文字符区间逐字核验（`clean_content[char_start:char_end] == quote_snippet`）独立复算
本审计员通过只读脚本对 `workbench.db` 全量弱信号证据表及回放 JSON 执行了逐字符精确切片校验：
- **历史回放支撑证据**：`31 / 31` 条（**`100.0%`**）满足 `clean_content[char_start:char_end] == quote_snippet`。
- **运行库正向支撑证据（`signal_evidence_links`）**：全表 `42` 条记录中，`42 / 42` 条（**`100.0%`**）逐字符精确匹配，`published_at <= window_end` 违规 `0` 条，非 `SUBSCRIPTION` 违规 `0` 条。
- **运行库反向证伪证据（`signal_counter_evidence`）**：全表 `20` 条记录中，`19` 条关联文章（`article_id IS NOT NULL`）的记录 **`19 / 19` 条（`100.0%`）** 满足 `clean_content[char_start:char_end] == quote_snippet`；另 `1` 条源自结构化争议主张（`article_id IS NULL`，详见第五节 `P3-4`）。

### 4. 主动反向证伪、定性机会假设（零伪造预测）与保笔记导出核查
- **反向证伪真实降权与状态降级（[falsifier.py](file:///e:/Work/search/information-workbench/backend/app/signals/falsifier.py) & [scoring.py](file:///e:/Work/search/information-workbench/backend/app/signals/scoring.py)）**：`falsifier.py` 严格区分文章自身局限自述（`impact="NONE"`）与外部独立机构反例（`WEAKENS` / `FALSIFIES`），通过二分图统计独立反例源数。运行库中 `WSf3be654077fe9c4a`（LLM智能体，检出 2 个独立反例源共 5 条高误报/约束记录）与 `WS00844b75af4a5069`（Python代码，检出 2 个独立反例源）均已自动下调抗压分并降级为 `WEAKENING`；当 `falsifies_independent >= 2` 时自动转入 `FALSIFIED`（已由 `test_v05_weak_signals.py` 严格覆盖）。
- **零伪造 TAM/ROI/CAGR 预测（[opportunity.py](file:///e:/Work/search/information-workbench/backend/app/signals/opportunity.py)）**：系统提示词硬性禁止虚构量化财务指标，后置 `sanitize_qualitative_text` / `_FORBIDDEN_FORECAST_RE` 二次拦截 `TAM/SAM/SOM/CAGR/ROI/IRR/ARR` 及虚构货币市场规模。使用 `_FORBIDDEN_FORECAST_RE` 扫描运行库 `opportunity_hypotheses` 全部 `4` 条记录（`3` 条 `cn:deepseek-v4-flash` 生成的 `AI_GROUNDED`、`1` 条 `RULE_GROUNDED`）的所有文本列，**违规命中数为 `0`**。且抽查导出的 `WSb9e45542a8c08e95` 假设卡片可见，模型甚至主动在「关键证据缺口」中诚实指出“引语仅说明谈判于 2021 年 12 月结束，尚不能证明与 USTR 301 存在直接因果联动”。
- **Obsidian 保笔记导出（[signals/export.py](file:///e:/Work/search/information-workbench/backend/app/signals/export.py)）**：核实实测导出文件 `data/runtime/exports/signals/WSb9e45542a8c08e95-WTO-服务贸易国内规制生效与双边-301-关税豁免重构并行.md` 包含完整的 `<!-- IW:SIGNAL:AUTO:BEGIN --> ... <!-- IW:SIGNAL:AUTO:END -->` 隔离锚点与底部 `## 我的研判笔记` 区块，二次导出不覆盖人工手写内容。

---

## 四、Stage C 前端重设计与前后视觉证据逐图审计

1. **静态类型编译验证**：独立在 `frontend/` 执行 `npx tsc -p tsconfig.json --noEmit --incremental false`，退出码 **`0`**（零类型错误）。
2. **Before（13 张）vs After（16 张）逐像素对比核实**：
   - **彻底消除 v0.4.1 视觉与认知缺陷**：对比 `before_01_today_intel.png`、`before_03_event_detail.png`、`before_05_research_task.png`，旧版大量裸露 `EMERGING`、`DEVELOPING`、`NEW_FACT`、`DONE`、`ACCEPT` 等英文枚举，`before_03` 窄列被挤压成单字竖排且按钮文字溢出边框，`before_05` 在已完成任务上仍高亮暂停/继续按钮且丢失用量记录。
   - **新版桌面研究工作台质感（`after/01..16`）**：
     - `01_today_light.png` & `13_today_dark.png`：暖白纸张与深色黑曜石（`#0B0F17`）对比清晰，顶栏明确展示「已隔离 3 条历史补采」，左下角实时显示 `Workbench v0.5.0`、`调度器 · 运行中`、`AI 已就绪`。
     - `02_command_palette.png`：`Ctrl+K` 全局命令面板支持 14 个工作台视图跳转、ID 直达与自由研究一键立项。
     - `04_event_detail_light.png`：`SourceIndependenceStrip` 四宫格（`文章数 2 | 原始材料 2 | 独立来源 2 | 核实证据 1`）与 `TimeSemanticsBar` 五维北京时间对照栏（缺失发生日诚实显示 `发生日未载明`，绝不冒用发布或入库时间）排版工整，右侧缺口卡片结构化展示解决证据与尚余缺口。
     - `05_signals_light.png`、`06_signal_hypothesis_drawer.png`、`14_signals_dark.png`、`16_signals_1280x800.png`：弱信号双栏探索台在 `1440×900` 与 `1280×800` 视口下均无横向溢出或标题挤压；8 维可解释评分条、四问认知卡片与侧滑定性机会假设抽屉（痛点、目标用户、现有方案、证据缺口、风险、证伪条件）层次分明，零虚构财务数字。
     - `08_research_task.png` & `10_source_candidates.png`：调用级预算账本显式佩戴琥珀色 `费用待外部确认` 徽章（`外部搜索请求 5 次 · 0.000 credits (待确认 5)`），候选信源状态全中文化（`探测通过待审`、`已批准接入`）。

---

## 五、测试、基准防篡改、安全护栏与文档诚实性审计

1. **独立运行后端全量测试**：
   - 执行命令：`e:\Work\search\information-workbench\.venv\Scripts\python.exe -X utf8 -m pytest tests -q`（于 `backend/`）
   - 实测结果：**`222 passed, 73 warnings in 12.73s`**（退出码 `0`，零失败、零跳过）。
2. **冻结基准完整性校验**：
   - `evidence/v0.3/reference_events.json` 实测 SHA1：**`a689d8eb1ed17033e04858444b6d2fcc64b7f946`**（与原始哈希完全一致，零篡改）。
3. **运行时模型配置与 Git 隐私/密钥防泄漏审计**：
   - 本地 `.env` 核查：`IW_AI_MODEL_CLASSIFY/TRANSLATE/SUMMARIZE/SCORE/BRIEF` 全部保持 **`cn:deepseek-v4-flash`**（未被替换为开发代理模型）。
   - `git check-ignore -v` 核查：`.env`、`backend/.env` 与 `data/runtime/workbench.db` 均被 `.gitignore` 严格忽略。
   - `git ls-files` 与正则扫描：Git 追踪树中无任何 `.env`、无运行态 `.db`/`.sqlite`（仅含静态信源种子库 `data/imports/phase1_source_registry.sqlite`）、无私人导出目录、无任何真实 API 密钥（仅测试文件含 `"sk-test-..."` 占位符）。
4. **安全护栏（路径穿越与 SSRF）源码核查**：
   - [exports/obsidian.py](file:///e:/Work/search/information-workbench/backend/app/exports/obsidian.py#L41-L97)：`resolve_export_dir()` 严格拦截空字节、`..` 路径穿越、磁盘根目录、仓库代码目录（`backend`/`frontend`/`.git`/`scripts` 等）及系统敏感目录（`C:\Windows`、`/etc` 等）。
   - [api/system.py](file:///e:/Work/search/information-workbench/backend/app/api/system.py#L22-L70)：数据库备份接口强制校验 `_is_within_dir(out, backup_dir)` 与安全后缀，拒绝目录逃逸。
   - [research/providers.py](file:///e:/Work/search/information-workbench/backend/app/research/providers.py)：`check_url_allowed()` 与抓取重定向循环逐跳解析 DNS，拦截 `127.0.0.1`、RFC1918 私网、链路本地与云元数据地址（`live_acceptance_report.json` 实测 `http://127.0.0.1:8079/...` 返回 `BLOCKED: 私有/保留 IP 被拒绝：127.0.0.1`）。
5. **文档与指标诚实性核查（`README.md` 与 `docs/v0.5/00..07_*.md`）**：
   - 核查确认所有交付文档均严格遵循不粉饰原则：
     - 在报告 36 查询权威域名 Top-5 命中率提升至 `77.78% (28/36)` 的同时，主动说明路由器内部 `ACCEPT` 率（`98.33%`）存在同源性，并如实披露抽样网页有效正文抓取率为 **`55.56% (10/18)`**（受出版商 `doi.org` 403 反爬与纯 PDF 限制）；
     - 在报告冻结 335 篇聚类召回率 `95.68%` 的同时，醒目并列披露排除 K8s 版本系列后的**非系列子集（`G003–G009`）成对召回率为 `50.00% (7/14)`**（低于 75% 理想目标）；
     - 如实说明当前 `workbench.db` 集中采集于 `2026-11-27..29` 所带来的 `W4` 双时间戳回放窗口跨度限制。

---

## 六、非阻断性细微发现与后续演进建议（Non-Blocking P3 Observations）

本次终审确认系统存在 **`0` 个 P0 / P1 / P2 缺陷**。本着严苛独立审计原则，记录以下 **5 项不影响数据正确性、安全性与交付门禁的 P3 级细微观察**，供后续 `v0.5.x` 常规迭代优化：

1. **`P3-1` 前端 `/signals` 状态筛选芯片枚举别名与后端状态码轻微错位**：
   - 位置：[WeakSignals.tsx](file:///e:/Work/search/information-workbench/frontend/src/pages/WeakSignals.tsx#L36-L44)
   - 现象：`SIGNAL_STATES` 数组使用了前端早期别名 `"CLUE"` 与 `"PENDING_VERIFICATION"`（后端实际状态码为 `"CANDIDATE"` 与 `"NEEDS_VERIFICATION"`），且未单独列出 `"WEAKENING"` 芯片。由于 `labels.ts` 同时兼容两套键名，界面中文渲染完全正常（无裸露英文），且默认的「全部阶段」完整展示全部 15 条信号（含 2 条 `WEAKENING` 信号），但点击「初现线索 / 待交叉求证」筛选芯片时后端按原串精确过滤将返回空列表。建议后续将前端筛选值对齐为 `"CANDIDATE"`、`"NEEDS_VERIFICATION"` 并补充 `"WEAKENING"` 芯片。
2. **`P3-2` 今日态势页（`/`）底部新发事件简卡未下发 `primary_material_count` 与 `verified_evidence_count`**：
   - 位置：`01_today_light.png` / `/api/v1/homepage`
   - 现象：今日态势页底部「24h 新发重要事件」卡片中的 `SourceIndependenceStrip` 显示 `文章数 1 · 原始材料 — · 独立来源 1 · 核实证据 —`（组件诚实回退为 `—` 而未伪造 `0`），进入 `/events` 与 `/events/:id` 则完整展示全部四维数字。后续可在首页摘要序列化器中顺带补齐该两列。
3. **`P3-3` 新入库订阅文章在首次聚类前的 `source_identity` 惰性填充**：
   - 位置：`collections` 采集入库链路 vs `events/cluster.py`
   - 现象：订阅采集刚入库、尚未经 `event_cluster` 轮询的新文章（当前库内 `27 / 2,571` 篇）其 `articles.source_identity` 列暂为 `NULL`，待聚类或独立性统计调用 `ensure_article_identity()` 时惰性生成。虽不影响任何独立源去重计算，但建议在订阅入库提取正文后同步写入 `source_identity`，使裸库 SQL 查询即刻保持 100% 一致。
4. **`P3-4` `signal_counter_evidence` 中结构化争议主张（`article_id IS NULL`）的字符偏移语义**：
   - 位置：[signals/falsifier.py](file:///e:/Work/search/information-workbench/backend/app/signals/falsifier.py#L175-L179)
   - 现象：当反例来自 `DISPUTED_CLAIM` 时，`article_id` 为 `NULL`，其 `(char_start=0, char_end=len)` 指向 `EventClaim.claim_text` 字符串长度而非 `articles.clean_content`（其余 `19/19` 条关联文章的反例均 100% 精确匹配文章正文偏移）。字段已由 `article_id IS NULL` 明确区分，语义清晰，无越界风险。
5. **`P3-5` 终验截图 `15_event_detail_dark.png` 文件名与路由轻微偏差**：
   - 位置：`evidence/v0.5/screenshots/after/15_event_detail_dark.png`
   - 现象：该文件实际截取的是深色黑曜石模式下的 `/events`（事件情报中心列表页，完整展示了深色四维独立漏斗条与时间语义），而非 `/events/:id` 详情页（详情页已在 `04_event_detail_light.png` 完整覆盖）。16 张截图全部为真实宿主浏览器渲染产物。

---

## 七、最终签发结论

经全面源码挑战、实时数据库只读复算、222 项自动化测试与 TypeScript 编译实跑、冻结基准哈希核验、安全边界抽检及 29 张前后截图逐像素比对：

**`Information Workbench v0.5.0`（`dev/v0.5`）完整兑现了 Stage A–E 全部核心可靠性修复、多源权威检索与事件聚类升级、桌面研究工作台视觉重构以及七重去偏置弱信号与反确认偏误探索闭环，且对客观环境边界保持了高度工程诚实。独立验收裁决：PASS（准予最终提交与 `git push`）。**
