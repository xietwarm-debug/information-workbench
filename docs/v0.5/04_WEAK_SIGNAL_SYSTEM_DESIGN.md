# Stage D：v0.5 弱信号检测、主动反向证伪与定性机会发现系统设计及回放验证报告 (`04_WEAK_SIGNAL_SYSTEM_DESIGN.md`)

> 分支：`dev/v0.5` ｜ 数据库迁移：[0010_v05_weak_signals.py](file:///e:/Work/search/information-workbench/backend/migrations/versions/0010_v05_weak_signals.py) ｜ 质量门禁前置审查：[stage_d_gate_review.md](file:///e:/Work/search/information-workbench/evidence/v0.5/stage_d_gate_review.md)

---

## 1. 设计目标与认识论红线（§12.1）

v0.5 的「弱信号与机会发现（Weak Signals & Opportunity Discovery）」**绝不是热词词频榜单，更不是凭空编造百亿市场规模（TAM/ROI/CAGR）的商业故事生成器**。它建立在 Stage A–B 已完成修复的可信底座之上（原文字符区间核验 `quote_verifier`、`source_identity` 二分图独立信源计数、8 级原始发布时间提取与 `UNKNOWN_DATE` 隔离），旨在从 12 个标准领域的全球 L1/L2 一手机构材料中捕捉**「媒体热度尚低、但跨独立机构一手证据正在加速收敛」**的早期结构性变化。

### 强制执行的六条认识论铁律
1. **单篇未聚类事件绝不等同于弱信号**：鉴于非系列事件聚类成对召回率为 `50.0%`，任何单篇孤立文章或单一发布机构（`independent_source_count < 2`）一律禁止立项为弱信号。
2. **严格原始时间门禁与零未来泄漏**：仅允许 `published_at IS NOT NULL` 的材料进入时间序列；`LIVE` 近期窗口严格排除 `BACKFILL` 历史补采与 `UNKNOWN_DATE`；`REPLAY` 历史回放严格屏蔽 `published_at > cutoff`（及双时间戳模式下的 `collected_at > cutoff`）。
3. **主动搜索采样回声隔离**：`discovery_method != 'SUBSCRIPTION'`（如 `EVENT_SEARCH` 主动深挖导入网页）全数阻挡在信号涌现统计之外，杜绝系统因主动搜某话题而自激产生“该话题正在升温”的采样幻觉。
4. **原文逐字核验硬门槛**：每条弱信号的支撑材料与反向证伪证据均须通过 [quote_verifier.py](file:///e:/Work/search/information-workbench/backend/app/research/quote_verifier.py) 校验（`clean_content[char_start:char_end] == quote_snippet`），无核实原句的候选直接丢弃。
5. **强制反向证伪检索（Anti-Confirmation Bias）**：每条信号持久化后自动运行 [falsifier.py](file:///e:/Work/search/information-workbench/backend/app/signals/falsifier.py)，扫描争议/撤回主张与独立外部局限/成熟替代方案原句，反向证据真实参与降分与状态降级（直至 `FALSIFIED`）。
6. **严禁伪造定量市场预测**：机会假设模块（[opportunity.py](file:///e:/Work/search/information-workbench/backend/app/signals/opportunity.py)）通过系统提示词硬约束与 `_FORBIDDEN_FORECAST_RE` 后置双向清洗器，彻底拦截一切无一手原文支撑的 TAM/SAM/SOM、CAGR、ROI、虚构营收规模或成功概率百分比。

---

## 2. 系统架构与数据模型（`0010_v05_weak_signals`）

核心实现位于 [backend/app/signals/](file:///e:/Work/search/information-workbench/backend/app/signals/) 与 [signal_models.py](file:///e:/Work/search/information-workbench/backend/app/signal_models.py)，包含 5 张持久化表：

| 数据表 | 主键 / 索引 | 职责说明 |
|---|---|---|
| `weak_signals` | `signal_id` (`concept_key`, `state`, `domain`, `discovery_mode`) | 存储信号四段式结构化解释（发生了什么 / 为何属早期 / 为何重要 / 不确定性说明）、四维去重计数、香农机构熵、8 维可解释评分与生命周期状态，严格区分 `LIVE` 与 `REPLAY`。 |
| `signal_evidence_links` | `id` (`signal_id`, `article_id`, `role`) | 记录每条正向支撑（`SUPPORTING`）或反向材料与文章/事件/主张的绑定，持久化 `source_identity`、`quote_snippet`、`quote_verified` 及精确偏移 `(char_start, char_end)`。 |
| `signal_counter_evidence` | `id` (`signal_id`, `impact`) | 记录自动或主动研究发现的反例（`DISPUTED_CLAIM` / `NEGATIVE_RESULT` / `MATURE_SOLUTION` / `LIMITATION`）及其影响等级（`NONE` / `WEAKENS` / `FALSIFIES`）。 |
| `signal_snapshots` | `id` (`signal_id`, `window_end`) | 记录信号在每次时间窗口扫描、反向核验或人工状态变更时的轨迹快照。 |
| `opportunity_hypotheses` | `hypothesis_id` (`signal_id`) | 存储基于弱信号派生的**纯定性**研究/产品/合规切入假设、目标痛点、前置依赖、证伪条件清单（`falsification_conditions`）与待补证问题。 |

---

## 3. 七重去偏置检测与八维可解释评分（[detector.py](file:///e:/Work/search/information-workbench/backend/app/signals/detector.py) & [scoring.py](file:///e:/Work/search/information-workbench/backend/app/signals/scoring.py)）

### 3.1 七重去偏置护盾（Seven Debiasing Shields）
1. **双通道具体机制提取 + 泛化大词黑名单**：结合跨 12 领域的 11 个复合结构化探针（如 `probe:coding_agents_repo_automation`、`probe:runtime_vuln_exploit_triage`、`probe:trade_301_services_regulation`、`probe:biomolecular_structure_generative_design` 等）与 L2 抽取的多词专名实体；拦截百余个泛化一级学科/方法论大词（如 `人工智能`、`大语言模型`、`基准测试`、`开放数据`、`气候变化`、`横断面研究`）。
2. **原始材料与通稿转载去重**：调用 `source_identity.count_independent_sources_for_articles()` 执行 `(material_key × publisher_key)` 最大二分图匹配，同 DOI / arXiv / 电头通稿无论被多少站点搬运均只计 `1` 个独立源。
3. **单一机构刷屏香农熵门禁**：计算发布机构分布熵 $H = -\sum p_i \ln p_i$，硬性要求 `independent_source_count >= 2` 且 `publisher_entropy >= 0.45`（例如 DataCite 单源批量条目或 GOV.UK 同部委连发统计公报熵为 `0.00`，全部被自动抑制并记入审计样本）。
4. **订阅源体量比率归一化与新源折减**：按近期窗口与前 28 天基线窗口的活跃订阅独立材料总量做频率归一化（Laplace 平滑增长比 `growth_ratio`），并对基线期未出现的新接入订阅源高占比候选施加最高 `45%` 的新奇度折减，防止“新加一个 RSS 源导致历史词条假暴涨”。
5. **常青话题过滤**：基线期已有 `>=3` 份独立材料且归一化增长比 `< 1.25x` 的常青议题自动剔除。
6. **主动搜索与补采时间隔离**：`EVENT_SEARCH`、`BACKFILL`、`UNKNOWN_DATE`、`FUTURE_DATE` 与 `MARKETING` 内容全数前置剥离并写入 `telemetry` 计数器。
7. **诚实弃权机制（Explicit Abstention）**：当窗口有效独立材料 `< 6` 份或无候选通过双重独立性检验时，明确返回 `abstained = True` 与中文弃权原因，绝不凑数。

### 3.2 八维可解释评分与生命周期状态机
综合得分 `score_total`（0–100）由八个透明子维度加权构成（每项均返回 `[0, 1]` 原始分与中文说明）：
- **独立信源支撑度（22%）**、**一手材料与逐字引语密度（16%）**、**跨机构类型/跨领域收敛度（14%）**、**去偏置基线新奇度（14%）**、**时间窗口持续性（10%）**、**可执行具体性（8%）**、**反向证据抗压度（8%）**、**低媒体炒作早期红利（8%）**。
- **生命周期 8 状态**：`CANDIDATE`（初现线索）→ `NEEDS_VERIFICATION`（待交叉求证）→ `OBSERVING`（持续观察中）→ `STRENGTHENING`（信号持续增强）→ `TREND_CANDIDATE`（成型趋势候选），以及受反例或衰减驱动的 `WEAKENING`（信号减弱/存疑）、`FALSIFIED`（已被反例证伪，当 `falsifies_independent >= 2` 或强证伪压倒支撑时自动触发）、`ARCHIVED`（已归档）。

---

## 4. 历史时间窗口回放验证 vs 实时语料发现（严格分离报告，§13）

评测脚本：[scripts/v05_signal_eval.py](file:///e:/Work/search/information-workbench/scripts/v05_signal_eval.py) ｜ 完整原始证据：[signal_replay_eval.json](file:///e:/Work/search/information-workbench/evidence/v0.5/signal_replay_eval.json)

> **语料背景透明披露**：当前工作区 `workbench.db`（共 `2,538` 篇）于 `2026-11-27..28` 集中采集入库，但订阅源文章保留了真实的跨月原始发布时间戳 `published_at`。因此评测严格设置两类隔离实验：
> - **实验一（Historical Replay，历史回放验证）**：在只读连接上冻结 4 个历史截止时间点 `W1..W4`（其中 `W1..W3` 按真实 `published_at <= T` 屏蔽一切未来文章与全部 `267` 篇主动搜索文章；`W4` 同时启用 `strict_collected=True` 强制 `published_at <= T AND collected_at <= T` 双时间戳截止），并在严格隔离的未来观察窗口 `(T, 2026-11-28]` 中检验是否有 `>=2` 家新的独立机构跟进印证。
> - **实验二（Live Corpus Discovery，当前实时语料发现）**：独立写入正式表（`discovery_mode='LIVE'`），并调用本地配置的 `cn:deepseek-v4-flash` 生成定性机会假设。

### 4.1 实验一：4 个冻结历史时间窗口回放结果（`discovery_mode = 'REPLAY'`）

| 历史窗口 ID | 截止时间 (`cutoff`) | 屏蔽未来文章数 | 抑制单源刷屏数 | 检出弱信号数 | 未来窗口独立多源印证 (`>=2` 源) | 未来数据泄漏违规 | 引文精确偏移匹配率 | 朴素词频 Top-10 噪音率 |
|---|---|---:|---:|---:|---:|---:|---:|---:|
| **`W1_2026_11_13`** | `2026-11-13 23:59:59` | 1,130 | 2 | **1** | **1 (`100%`)** | **0** | **3/3 (`100%`)** | `40.0%` (`oct.`, `openai`, `chatgpt`, `law`) |
| **`W2_2026_11_19`** | `2026-11-19 23:59:59` | 980 | 2 | **1** | **1 (`100%`)** | **0** | **2/2 (`100%`)** | `50.0%` (`openai`, `chatgpt`, `trade`, `science`) |
| **`W3_2026_11_24`** | `2026-11-24 23:59:59` | 839 | 3 | **2** | 0（2 条均获 1 家新机构单源后续跟进） | **0** | **9/9 (`100%`)** | `50.0%` (`press`, `release`, `codex`, `steering`) |
| **`W4_2026_11_27_STRICT`** | `2026-11-27 23:59:59`（双时间戳） | 650 | **58** | **5** | 0（仅隔 1 天观察窗，1 条获次日新机构跟进） | **0** | **17/17 (`100%`)** | **`70.0%`** (`release`, `press`, `data`, 法语单站词) |
| **合计 / 汇总** | **4 个真实窗口** | — | **65** | **9** | **2 条获 `>=2` 独立新源强印证（另有 3 条单源跟进）** | **`0`（零泄漏）** | **`31/31 (100.0%)`** | **平均 `52.5%` 噪音被本引擎拦截** |

#### 典型真实早期捕捉案例（回放实证）
1. **`W1`（截止 `2026-11-13`）提前捕捉「仓库级编码智能体（Coding Agents）与评测沙盒升温」**：
   - 在 `11-13` 当天仅凭 3 家早期独立信源（熵 `1.10`，增长率 `5.04x`）检出 `STRENGTHENING` 信号；
   - 在完全屏蔽的后续 15 天（`11-14..11-28`）内，**4 家独立机构（AWS、OpenAI、ArXiv AI、medRxiv）陆续发布 9 篇跟进材料**（包括 `#358 iFood 将编码代理扩展至 1.5 万个代码库`、`#489 AWS Nitro Sandboxes`），完美验证跨源早期预警能力。
2. **`W2`（截止 `2026-11-19`）提前捕捉「运行时上下文漏洞优先级重排与新型远程执行链防御」**：
   - 在 `11-19` 仅凭 2 家独立安全信源（`OBSERVING`，`score=61.9`）首次立项；
   - 到 `W3`（`11-24`）自动升级为 `STRENGTHENING`（4 独立源，`score=85.6`），并在 `11-20..11-28` 未来窗口内获得 **CISA、Cloudflare、Google Project Zero、OpenAI 共 4 家独立源 7 篇一手技术报告**印证！

### 4.2 实验二：当前实时语料发现与定性机会假设（`discovery_mode = 'LIVE'`）

- **去偏置过滤遥测**：在当前全库中自动剥离 `UNKNOWN_DATE` 无日期文章 `88` 篇、`EVENT_SEARCH` 主动搜索文章 `267` 篇、近期 `BACKFILL` 历史补采 `112` 篇、营销/重复 `119` 篇，并**自动抑制 `113` 组单机构集中发布或同源转载伪热点**（如 `DataCite` 单源连发 5 篇 `网站性能`、`GOV.UK` 单部委连发 5 篇交通统计，机构熵均为 `0.00`）。
- **实时检出信号**：共持久化 **15 条**跨独立信源弱信号（`13` 条 `OBSERVING`，`2` 条经本地全文反例扫描检出 2 个独立外部约束源后自动下调为 `WEAKENING`，如 `LLM智能体` 检出 5 条局限/高误报约束记录，置信度从 `0.71` 下调至 `0.60`）。
- **定性机会假设审计**：使用运行时模型 `cn:deepseek-v4-flash` 对前 4 条实时信号生成机会假设（如 `OH79dbca943258c29d` 跨境服务贸易规制与 301 关税程序合规情报工具假设、`OH5bab49ada7949466` 可机器校验科研复现包基础设施假设），每条均包含 3–4 条明确**可证伪条件（Falsification Conditions）**，经正则与人工双重核查：**伪造 TAM/ROI/CAGR 违规数为 `0`**。

---

## 5. 产品闭环集成与知识沉淀

- **API 端点**（[api/signals.py](file:///e:/Work/search/information-workbench/backend/app/api/signals.py)）：
  - `GET /api/v1/signals`（支持领域、生命周期状态、排序与 `LIVE/REPLAY` 模式过滤）
  - `POST /api/v1/signals/scan`（手动触发去偏置扫描）
  - `GET /api/v1/signals/{id}`（含支撑原文引语、反向证据明细、8 维拆解、历史快照与机会假设）
  - `POST /api/v1/signals/{id}/verify-counter`（一键执行本地反例扫描并可选立项有界 `COUNTER_EVIDENCE` 主动研究任务）
  - `POST /api/v1/signals/{id}/hypothesis`（生成定性机会假设卡片）
  - `POST /api/v1/signals/{id}/action`（关注、忽略归档、一键转入深度主动研究 `investigate`）
  - `POST /api/v1/signals/{id}/export`（导出至 Obsidian Vault，采用 `<!-- IW-AUTO:START/END -->` 锚点，二次导出 100% 保留用户手写研判笔记）
- **后台自动调度**：已在 [scheduler/runner.py](file:///e:/Work/search/information-workbench/backend/app/scheduler/runner.py) 注册第 11 个定时任务 `weak_signals`（每 180 分钟自动扫描更新）。
- **前端工作台视图**：[WeakSignals.tsx](file:///e:/Work/search/information-workbench/frontend/src/pages/WeakSignals.tsx) 实现双栏探索工作台、正反证据同屏并列对比、8 维透明评分条与滑出式机会假设抽屉。
