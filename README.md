# Information Workbench ｜ 个人全球情报与主动研究工作台

> **v0.6.0** ｜ 单机桌面 · 本地优先 · 一手原件优先 · 字符级原文核验 · 反确认偏误 · 信息源注册中心

**Information Workbench** 不是新闻聚合器、RSS 阅读器或热搜榜单，而是面向长期深度思考与决策的**个人全球信息基础设施**。它将全球 **1,171 家机构 / 2,832 个渠道 / 2,985 个入口**组织为可订阅、可聚类、可主动补证、可反向证伪、可沉淀为本地知识资产的研究闭环：

```
常驻一手采集 ─┐
              ├─→ 原始日期提取 & 材料指纹(DOI/arXiv/通稿去重) ─→ 多阶段事件聚类 & 四维独立计数
有界主动搜索 ─┘                       │                                        │
                                      ▼                                        ▼
                       v0.5 七重去偏置弱信号引擎                事件档案 · 字符级核实主张 · 缺口补证
                                      │                                        │
                       主动反向证伪核查 & 定性机会假设 ─────────→ Obsidian 保笔记知识归档
```

---

## 1. 30 秒快速启动（Windows 本地）

```powershell
cd information-workbench
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # 首次：安装依赖、初始化迁移、构建前端
powershell -ExecutionPolicy Bypass -File scripts\start.ps1     # 启动服务（默认 http://127.0.0.1:8077）
```

- Web 工作台：**http://127.0.0.1:8077**（任意页面按 `Ctrl+K` 唤起全局命令面板）
- OpenAPI 文档：**http://127.0.0.1:8077/api/docs**
- 默认仅监听 `127.0.0.1`，内置 Windows 进程级单实例调度锁与 SSRF 私网地址拦截。

---

## 2. v0.5.0（含 v0.4.2 核心修复）升级亮点

### 2.1 可信证据底座与运行可靠性重构（v0.4.2 核心修复）
- **AI 引文字符级原文核验（`quote_verifier.py`）**：彻底废除截取文章前 400 字冒充证据的做法；对每条主张执行 NFKC/标点归一精确字符偏移定位（`clean_content[char_start:char_end] == snippet`），严格区分 `VERBATIM`（逐字原文）、`TRANSLATION`（跨语种锚定翻译）、`PARAPHRASE`（概述，不计核实证据）与 `UNVERIFIED`（幻觉拦截）。
- **唯一 `gap_id` 精确缺口更新与历史证据一致性**：信息缺口严格按唯一 `gap_id` 更新，存在 `still_missing` 时最高仅标 `PARTIALLY_RESOLVED`；超过 30 天的 `HISTORICAL_EVIDENCE` 在证据表、时间线、缺口、提醒与统计全链路保持同一最终裁决。
- **二分图独立信源计数（`source_identity.py`）**：剥离中英文通讯社电头生成转载指纹，基于 `(material_key × publisher_key)` 最大二分图匹配维护事件四维梯度计数（**文章数 · 原始材料数 · 独立来源数 · 核实证据数**）。
- **运行中任务检查点与持锁原子预算台账（`budget.py`）**：补齐 7 处运行中 `checkpoint()`（`RUNNING` 状态下点击暂停/取消立即停止发起任何新外部请求）；预算结算全程持锁执行 `BEGIN IMMEDIATE` 原子落账，无单价外部通道显式标注 `PARTIAL_UNCONFIRMED`（费用待外部确认）。
- **8 级原始发布时间提取与未知时间隔离（`date_extractor.py`）**：按 API/Crossref/RSS → JSON-LD → OG/Meta → `<time>` → 电头/URL 逐级提取并记录时间精度；缺失原始日期的材料统一标为 `UNKNOWN_DATE`，严禁混入今日 24h 实质变化或弱信号时间序列。

### 2.2 多源智能搜索路由与多阶段事件聚类（Stage B）
- **免密多源搜索升级**：修复中文查询触发官方源误熔断问题，整合 `official_site`、`openalex`、`crossref`、`hn_algolia`、`ddgs`、`gdelt` 与 `local_corpus`，配合英文词边界相关性校验与 L1 权威域名 RRF 重排。在 10 类 36 条真实查询基准上，有结果查询达 **`36/36`**，独立客观权威域名命中率由 `11.11%` 提升至 **`77.78%`**。
- **事件聚类升级**：在保持冻结基准 `reference_events.json` 零改动前提下，融合多语言稠密向量、材料指纹、演习/安全事件专名锚点与七类关系裁判，冻结 335 篇基准同事件精确率由 `44.44%` 升至 **`99.36%`**、召回率由 `2.47%` 升至 **`95.68%`**（非系列子集 `G003–G009` 召回率 `50.00%` 如实并列披露）。

### 2.3 全站桌面研究工作台重设计（Stage C）
- **双色主题与高密度排版**：支持**浅色暖白纸张（Warm Paper）**与**深色黑曜石（Dark Obsidian `#0B0F17`）**双模式一键切换；全局等宽数字（`tabular-nums`）、7 层认知确定性徽章（`EpistemicBadge`）、`Ctrl+K` 全局命令面板与零裸露开发者枚举。

### 2.4 去偏置弱信号检测、主动反向证伪与定性机会实验室（Stage D — v0.5）
- **七重去偏置护盾**：强制要求跨机构二分图独立信源 `≥ 2` 且发布机构香农熵 `≥ 0.45`，前置剥离同源转载、单站刷屏、`BACKFILL` 补采、`UNKNOWN_DATE` 与 `EVENT_SEARCH` 主动搜索回声；样本不足时诚实弃权。
- **主动反向证伪（Anti-Confirmation Bias）**：每条弱信号自动扫描争议/撤回主张与独立外部局限反例，动态扣减抗压分直至降级为 `FALSIFIED`（已被反例证伪）。
- **纯定性机会假设抽屉**：基于正反证据提炼核心痛点、目标用户、现有方案、前置依赖与**明确证伪条件**，通过系统提示词与正则双重护栏**严禁伪造任何 TAM / ROI / CAGR 市场预测数字**。
- **历史时间窗口回放实证**：在 4 个冻结历史截止窗口上实现 **`0` 未来数据泄漏**与 **`100% (31/31)` 引文逐字偏移匹配**，提前捕捉到的「编码智能体沙盒」与「运行时漏洞优先级重排」信号均在隔离未来窗口获得 4 家独立机构跟进印证。

---

## 3. 后台自动调度（11 个常驻作业）

| 作业 ID | 默认周期 | 职责 |
|---|---|---|
| `collect_due` | 5 min | 到期订阅源采集与正文提取 |
| `ai_batch` | 10 min | L2 结构化分析与 S/A/B 候选 L3 深度评估 |
| `event_cluster` | 20 min | 新文章多阶段事件识别与归并 |
| `event_facts` | 30 min | 事件事实主张提取与四维计数刷新 |
| `research_worker` | 10 min | 有界主动研究队列消费（17 步可审计流水线） |
| `watched_search` | 180 min | 重点关注事件/专题周期巡检 |
| `source_verify` | 120 min | 候选信源连通性与 Feed 自动探测 |
| `weak_signals` | 180 min | **v0.5 去偏置弱信号扫描与本地反向证伪核验** |
| `fts_sync` | 60 min | FTS5 全文索引增量同步 |
| `topic_match` | 60 min | 自定义专题规则匹配 |
| `daily_brief` | 每日 08:10 | 事件级每日情报简报生成 |

---

## 4. 配置说明（`.env`）

复制 `.env.example` 为 `.env`（`.env` 已被 `.gitignore` 严格忽略，切勿提交真实密钥）：

| 环境变量 | 说明 |
|---|---|
| `IW_HOST` / `IW_PORT` | 默认 `127.0.0.1:8077`（仅本机监听） |
| `IW_AI_ENABLED` / `IW_AI_BASE_URL` / `IW_AI_API_KEY` | OpenAI 兼容模型服务端点与密钥（未配置时自动降级为纯规则模式） |
| `IW_AI_MODEL_CLASSIFY` / `SUMMARIZE` / `SCORE` / `BRIEF` | 分阶段运行时模型名称（如 `cn:deepseek-v4-flash`） |
| `IW_SERPER_API_KEY` / `IW_BRAVE_API_KEY` / `IW_TAVILY_API_KEY` / `IW_EXA_API_KEY` | 可选商业搜索 API 密钥（未配置时不发起请求，自动使用开放权威通道） |
| `IW_SEARXNG_URL` | 可选自托管 SearXNG 实例地址 |
| `IW_OBSIDIAN_DIR` | 事件档案、研究报告与弱信号 Markdown 导出目录（二次导出自动保留用户手写笔记） |

---

## 5. 测试与验证

```powershell
# 后端全量自动化测试（222 项）
.\.venv\Scripts\python.exe -m pytest backend\tests -q

# 前端类型检查与生产包构建
cd frontend && npm run build

# v0.5 弱信号历史回放与实时分离评测
.\.venv\Scripts\python.exe -X utf8 scripts\v05_signal_eval.py

# 真实运行链路 7 项端到端自检
.\.venv\Scripts\python.exe -X utf8 scripts\v05_live_acceptance.py
```

---

## 6. 文档导航（`docs/v0.5/`）

- [`00_DEVELOPMENT_SUMMARY.md`](docs/v0.5/00_DEVELOPMENT_SUMMARY.md)：五阶段开发总览与架构图
- [`01_CORE_DEFECT_FIXES_REPORT.md`](docs/v0.5/01_CORE_DEFECT_FIXES_REPORT.md)：v0.4.2 核心缺陷修复与门禁补充收口报告
- [`02_SEARCH_AND_CLUSTERING_BENCHMARK.md`](docs/v0.5/02_SEARCH_AND_CLUSTERING_BENCHMARK.md)：36 查询搜索基准与事件聚类双口径评测报告
- [`03_PRODUCT_AND_VISUAL_DESIGN.md`](docs/v0.5/03_PRODUCT_AND_VISUAL_DESIGN.md)：全站产品工作流、7 层认知视觉系统与浏览器渲染终验记录
- [`04_WEAK_SIGNAL_SYSTEM_DESIGN.md`](docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md)：v0.5 弱信号去偏置原理、反向证伪与历史回放验证报告
- [`05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md`](docs/v0.5/05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md)：真实运行链路 7 项端到端验收报告
- [`06_INDEPENDENT_AUDIT_REPORT.md`](docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md)：独立第三方终审报告
- [`07_KNOWN_ISSUES_AND_LIMITATIONS.md`](docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md)：已知限制与未达标子项诚实披露

License: MIT（见 [`LICENSE`](LICENSE)）
