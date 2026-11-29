# 03 产品体验与视觉设计系统规范（v0.5）

> **版本定位**：Information Workbench v0.5 是面向高密度研究与决策场景的**个人全球情报与主动研究工作台（Personal Global Intelligence & Research Workbench）**，绝非泛娱乐 RSS 阅读器或堆砌原始数据库字段的后台 CRUD 面板。  
> **审美北极星**：融合 **Linear** 的键盘驱动与利落秩序、**Readwise Reader** 的长文精读呼吸感，以及 **Palantir / Bloomberg** 的证据纪律与数据对齐精度。

---

## 一、设计哲学与四大铁律

1. **认知诚实优先（Epistemic Honesty Above All）**
   - 界面必须在 **0.3 秒视觉扫视内** 让用户区分：**「原文逐字核实的一手事实」**、**「独立多源交叉印证」**、**「单源单方主张」**、**「AI 模型归纳合成」**、**「历史补采/日期未载明材料」**、**「弱信号探索假设」** 与 **「存在冲突/已被证伪」**。
   - 严禁把同源通稿的二次编译计作多源印证；严禁在原网页缺失发布日期时用系统入库时间冒充发布日期；严禁将无公示单价的搜索调用渲染成“已确认 0 成本”。
2. **高信息密度而不拥挤（High Density Without Clutter）**
   - 用严格的字重对比、等宽数字（`tabular-nums whitespace-nowrap`）与语义微徽章取代臃肿的大号卡片留白和重复表头。
   - 主从双栏页面（`MasterDetailShell`）默认自动定位首条有效记录或展示结构化工作区总览，彻底消灭“右侧 65% 大白板”。
3. **零裸露开发者枚举（Zero Raw Developer Enums）**
   - 全站所有后端枚举值（事件状态、时间精度、主张状态、17 步证据链、研究状态机、端点健康度、v0.5 弱信号生命周期等）统一经由 `frontend/src/lib/labels.ts` 映射为精准中文术语与 7 大语义色调。
4. **双模式专业阅读质感（Obsidian Dark & Warm Paper Light）**
   - 同时支持长时间盯盘的深色黑曜石模式（`#0B0F17`）与深度精读的暖白纸张模式（`#F8FAFC`），配备细窄暗色自定义滚动条与可选衬线阅读模式（`Noto Serif SC`）。

---

## 二、核心用户工作流闭环（5 大端到端研究流）

```mermaid
flowchart LR
    A["1. 晨间情报分诊<br/>Morning Triage (/)"] --> B["2. 事件深度研判<br/>Event Deep-Dive (/events/:id)"]
    B --> C["3. 主动证据核验<br/>Active Verification (/research)"]
    B --> D["4. 弱信号与机会探索<br/>Weak Signal Lab (/signals)"]
    C --> B
    C --> D
    D --> E["5. 个人判断与知识沉淀<br/>Knowledge Archiving (/notes)"]
    B --> E
```

### 1. 晨间情报分诊（Morning Triage — `/` 今日情报）
- **目标**：每天早晨 5–10 分钟内看清过去 24 小时全球真正发生的高价值变化（`S / A` 级），不被历史补采（`BACKFILL`）或同源转载刷屏干扰。
- **关键交互**：
  - 顶栏一行展示核心漏斗计数（今日候选 → 准入入选 → 待深度核定 → 已分流历史补采），全部采用 `tabular-nums whitespace-nowrap`。
  - 列表每行即时呈现价值层级（`S/A`）、来源等级（`L1/L2`）、时间状态（`窗口内新发` / `实质内容更新`）与净化后的无乱码中英文标题。
  - 右侧窗格自动聚焦首条重大变化，支持 `J / K` 上下切换、一键转入事件档案或星标稍后精读。

### 2. 事件深度研判（Event Deep-Dive — `/events` 与 `/events/:id`）
- **目标**：将碎片报道还原为现实世界中的一次具体变化，厘清“谁在何时做了什么、哪些事实已获一手证实、哪些说法互相冲突”。
- **关键交互**：
  - 档案头部配置 **`SourceIndependenceStrip`**（并列展示 `文章数 · 原始材料 · 独立来源 · 核实证据` 四个梯度指标；当 `文章数 ≥ 2 × 独立来源` 时自动弹出同源转载折叠提示）与 **`TimeSemanticsBar`**（五维北京时间对照）。
  - 主体按认知确定性分层：**已确认事实**（每条带 `EpistemicBadge` + 原文 `#id` 穿透抽屉）→ **最新实质变化**（剔除转载）→ **多维时间线** → **争议与对立证据** → **实际影响 vs 潜在推断**。

### 3. 主动证据核验（Active Evidence Verification — `/research` 与 `/research/task/:id`）
- **目标**：发现事件存在“缺少一手原件 / 缺少准确时间 / 多源口径冲突”等证据缺口时，发起**有界（Bounded）**主动检索并逐条审计证据效力。
- **关键交互**：
  - 任意页面按下 `Ctrl+K` / `⌘K` 即可一键发起自由研究提问（`MANUAL`），或在事件页针对特定缺口（`GAP_FILL` / `PRIMARY_SOURCE` / `COUNTER_EVIDENCE`）立项。
  - 任务详情页完整透明披露：检索计划 → 已执行查询 → 结果采纳/剔除原因 → 17 步流水线状态 → `QuoteMatchBadge`（`原文逐字核实` / `跨语种核实` / `概述未核实`）。
  - 当 `effective_new_info === false` 时，置顶琥珀色诚实警示框，明确宣告“本次检索未发现实质新增证据”，绝不用大模型套话冒充研究成果。

### 4. 弱信号与机会探索（Weak Signal Exploration — `/signals`）
- **目标**：从“低媒体热度 + 高一手价值（`L1/L2`）+ 新兴实体或反常密度”中捕捉早期结构性变化与商业/技术机会假设。
- **关键交互**：
  - 弱信号严格佩戴琥珀金探索徽章（`WEAK_SIGNAL` / `HYPOTHESIS`），强制同屏并列展示**正向支撑证据数**、**反向证伪证据数（Counter-Evidence）**与**信号生命周期状态**（`初现线索` → `待交叉求证` → `持续观察中` → `信号持续增强` → `成型趋势候选` / `已被反例证伪`）。
  - 支持一键触发「反向证伪检索（`COUNTER_EVIDENCE`）」，主动寻找失败案例与反方数据，克制确认偏误。

### 5. 个人判断与知识沉淀（Knowledge Archiving — `/notes` 与导出）
- **目标**：将核实过的事实、原文引语与个人研判笔记沉淀为长期可检索的本地知识资产（Markdown / Obsidian Vault）。
- **关键交互**：
  - 严格隔离「系统/AI 生成区」与「用户手写研判区」，重新生成摘要或再次导出绝不覆盖人工笔记。
  - 导出文档完整保留原文链接、北京时间五维时间戳、证据核实等级与未解决缺口清单。

---

## 三、信息架构与全站 14 路由矩阵

通过左侧紧凑导航轨与全局命令面板（`CommandPalette.tsx`, `Ctrl+K` / `⌘K`），全站 14 个核心视图按四大职能域组织：

| 职能分组 | 路由路径 | 中文视图名称 | 核心职责 |
|---|---|---|---|
| **核心情报流** | `/` | 今日情报 | 晨间 S/A 级重大变化准入分诊与分栏精读 |
| **核心情报流** | `/events` | 事件中心 | 多源事件列表、状态筛选与待复核队列 |
| **核心情报流** | `/events/:id` | 事件档案详情 | 八段式事件档案、四维独立性漏斗、人工合并/拆分与主动补证 |
| **核心情报流** | `/signals` | 弱信号与机会探索 | v0.5 早期线索池、趋势假设检验与正反证据对照 |
| **核心情报流** | `/stream` | 全局信息流与检索 | 跨语种全文搜索（`?q=...`）、多维质量切片与主从对照阅读 |
| **核心情报流** | `/latest` | 最新入库列表 | 实时采集流与历史补采（`BACKFILL`）透明分流审阅 |
| **核心情报流** | `/home` | 每日简报档案 | 历日每日简报归档、结构化综述与导出 |
| **研究与验证** | `/research` | 主动研究工作台 | 研究任务队列、全局证据缺口大盘、通道健康与今日预算 |
| **研究与验证** | `/research/task/:id` | 研究任务详情 | 搜索计划、查询明细、17 步核验轨迹、成本台账与研究报告 |
| **研究与验证** | `/watch` | 关注与持续盯防 | 已关注事件的实质进展追踪与周期自动搜索控制 |
| **研究与验证** | `/topics` | 专题与监测规则 | 长期研究主题、包含/排除词包与机构领域绑定 |
| **信源与知识库** | `/sources` | 权威信源库 | Phase 1 机构/频道/端点三级目录、L1–L5 分级与订阅开关 |
| **信源与知识库** | `/sources/candidates` | 候选信源审阅接入 | 主动发现信源的渠道连通性验证证据审阅与一键批准入库 |
| **信源与知识库** | `/notes` | 收藏与研究笔记 | 个人批注、星标条目管理与 Obsidian Markdown 预览导出 |
| **工程与治理** | `/collect` | 采集与分析调度 | 订阅运行健康、L2/L3 队列速率、失败端点诊断与实测用量 |
| **工程与治理** | `/settings` | 系统与预算设置 | 搜索与模型凭据状态、预算上限护栏、数据库备份与单实例锁状态 |

> 注：此外支持单篇原文永久深链 `/article/:id`（可在命令面板输入 `#123` 直达）。

---

## 四、视觉设计令牌体系（Color, Typography & Spacing Tokens）

### 1. 双模式底色与表面层级（Dual-Mode Surface Palette）

| 语义令牌 | 暖白纸张模式（Light Paper） | 深色黑曜石模式（Dark Obsidian） | 用途规范 |
|---|---|---|---|
| `bg-canvas` | `#F8FAFC` (`slate-50`) | `#0B0F17` (`ink-950` / 深黑曜石) | 应用底层画布与右侧阅读区背景 |
| `bg-surface-1` | `#FFFFFF` (`white`) | `#111827` (`slate-900`) | 侧边栏、顶栏、列表容器与标准卡片 |
| `bg-surface-2` | `#F1F5F9` (`slate-100`) | `#1E293B` (`slate-800`) | 分段控制器底槽、悬浮高亮行、表头浅底 |
| `border-subtle` | `#E2E8F0` (`slate-200`) | `#1E293B` (`slate-800`) | 1px 工业级高清晰分割线与卡片描边 |
| `text-primary` | `#0F172A` (`slate-900`) | `#F8FAFC` (`slate-50`) | 主标题、核心结论与关键数字 |
| `text-secondary` | `#475569` (`slate-600`) | `#CBD5E1` (`slate-300`) | 摘要正文、主张描述、表格常规内容 |
| `text-muted` | `#64748B` (`slate-500`) | `#94A3B8` (`slate-400`) | 时间标签、辅助元数据、字段键名 |
| `scrollbar-thumb` | `#CBD5E1` (悬停 `#94A3B8`) | `#334155` (悬停 `#475569`) | 6px–8px 细窄滚动条，消除暗色模式下刺眼白边 |

### 2. 中西文混排与等宽数字排版规范（Typography Scale）

- **无衬线界面字体栈（UI Sans）**：
  `"Inter", -apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", "Microsoft YaHei UI", "Noto Sans SC", sans-serif`
- **沉浸长文阅读衬线栈（Reader Serif，原文精读可选切换）**：
  `"Noto Serif SC", "Source Han Serif SC", "Songti SC", Georgia, serif`
- **等宽数据与代码栈（Tabular Mono）**：
  `"JetBrains Mono", "SFMono-Regular", Consolas, monospace`，所有计数、评分、百分比、日期时间、预算 Credits 律强制附加 `font-variant-numeric: tabular-nums` 与 `whitespace-nowrap`。
- **字阶与行高纪律**：
  - 页面主标题：`17px / 24px` (`font-semibold tracking-tight`)
  - 详情阅读主标题：`18px–20px / 28px` (`font-semibold`)
  - 列表卡片标题：`13.5px–14px / 20px` (`font-medium`)
  - 常规工作台正文：`13px / 20px`；长文精读正文：`15px / 28px`
  - 元数据与徽章：`11px / 15px` (`text-2xs`)；紧凑角标与快捷键：`10px / 14px` (`text-3xs`)

### 3. 间距与布局栅格（Layout & Spacing）
- 左侧全局导航轨固定 `212px`，顶栏紧凑高度 `44px` (`h-11`)。
- 主从分栏页（如全局信息流、候选信源、收藏笔记）采用 `MasterDetailShell`：左栏固定 `380px–430px` 可独立滚动，右栏自适应填充剩余宽度并居中约束阅读行宽（`max-w-3xl`），确保每行中文字符控制在 `38–46` 字的最佳阅读舒适区。

---

## 五、七层认知视觉系统（Epistemic Visual System）

全站所有主张、引语、摘要与信号卡片统一遵循 7 层视觉编码（实现于 `EvidenceBadge.tsx` 与 `labels.ts`）：

| 层级 | 代码标识 | 中文标准标签 | 语义色调 | 视觉形态特征 | 触发条件与防伪规则 |
|---|---|---|---|---|---|
| **1** | `VERIFIED_PRIMARY` | **已核实一手证据** | `emerald`（翠绿） | 盾牌勾标 + 翠绿描边/实心强调 + 左侧 `3px` 翠绿竖条 | 源自一手材料且 `quote_verified = true`（定位原文字符区间）或 `DIRECTLY_SUPPORTED` |
| **2** | `CORROBORATED` | **独立多源印证** | `indigo`（靛青） | 双环交集图标 + 靛青徽章 + 独立源计数（`· N 独立源`） | `independent_source_count ≥ 2`；若少于 2 家独立机构，前端读路径强制降级为单源主张 |
| **3** | `SOURCE_CLAIM` | **单源主张** | `slate`（中性石板） | 单页文档图标 + 细描边无底色克制胶囊 | 仅有单一来源陈述，提醒读者不可当作定论 |
| **4** | `AI_SYNTHESIS` | **AI 归纳分析** | `violet`（紫罗兰） | 星芒图标 + 紫罗兰柔和底色区块（`EpistemicCallout`） | 所有由 LLM 生成的综述、影响推断与简报段落，绝不混同于原文正文 |
| **5** | `HISTORICAL` / `UNKNOWN_DATE` | **历史背景 / 日期未载明** | `slate`（暖灰归档） | 时钟图标 + 柔和石板灰标签 | `BACKFILL`、`HISTORICAL_EVIDENCE` 或 `published_at = null`（绝不伪装成今日突发） |
| **6** | `WEAK_SIGNAL` / `HYPOTHESIS` | **弱信号线索 / 机会假设** | `amber`（琥珀金） | 趋势折线图标 + 琥珀金实验徽章 + 置信度与反例角标 | v0.5 弱信号与机会假设，必须同步披露置信度与反向证据条数 |
| **7** | `DISPUTED` / `FALSIFIED` | **多源存在冲突 / 已被反例证伪** | `rose`（绯红） | 警示三角图标 + 绯红高亮徽章与冲突对照框 | 存在 `contradict_article_ids`、`DISPUTED`、`RETRACTED` 或弱信号被证伪 |

---

## 六、v0.4.1 基线 UI 缺陷根治对照表

| 序号 | v0.4.1 审计发现的典型缺陷 | v0.5 根治方案与落点文件 |
|---|---|---|
| 1 | 中文界面直接漏出 `MISSING_PRIMARY_SOURCE`、`PARTIALLY_RESOLVED`、`ACCEPT`、`NEEDS_ADAPTER` 等英文大写枚举 | `frontend/src/lib/labels.ts` 建立覆盖 15 类后端模型的全量中文字典与 `getEnumMeta()` 安全兜底，任何未知大写代码均不会裸露上屏 |
| 2 | 后端返回无时区后缀的 UTC 时间导致 `首次发现 12:12` 与 `04:09` 相差 8 小时混乱 | `frontend/src/lib/format.ts` 的 `parseBackendUtc()` 自动为无偏移时间戳补齐 `'Z'`，并统一通过 `Intl.DateTimeFormat` 锁定 `Asia/Shanghai` (`UTC+8`) 渲染 |
| 3 | 原网页缺失发布时间时显示生硬空串或误读入库时间 | `buildTimeSemantics()` 与 `TimeSemanticsBar` 严格区分 5 维时间语义，`UNKNOWN` 时统一展示 `日期未载明` |
| 4 | 标题与摘要出现 `&#038;`、`&quot;`、`**有界**`、`$\alpha$` 等 HTML 实体、Markdown 星号与 LaTeX 源码 | `format.ts` 提供 `decodeHtmlEntities()`、`stripInlineMarkdown()`、`cleanInlineLatex()` 及一体化 `cleanTitle()` |
| 5 | 窄列指标卡数字中途断行（如 `L3 70\n7`） | `MetricCard`、`SourceIndependenceStrip` 与 `TABULAR_NUM_CLASS` 全局强制 `tabular-nums whitespace-nowrap` |
| 6 | 无公示单价的搜索通道显示 `0.00 credits`，误导用户以为完全零成本 | `formatCredits()` / `formatUsd()` 检查 `confirmed === false` 时显式附加琥珀色 `费用待外部确认` 标签与悬浮审计说明 |
| 7 | 主从列表页进入时未选中条目，导致右侧 65% 屏幕面积大片空白 | `UIPrimitives.tsx` 的 `MasterDetailShell` 默认 `autoSelectFirst = true`，且在列表为空时渲染结构化工作区总览卡片 |

---

## 七、v0.5 基础库与通用组件清单（Stage C 交付契约）

供后续页面重构（Stage D）直接按契约复用的核心模块：

1. **`frontend/src/lib/labels.ts`**
   - 导出 `SemanticTone`、`EnumMeta`、`TONE_STYLES`；
   - 导出全量枚举元数据字典（`EPISTEMIC_TIER_META`、`EVENT_STATUS_META`、`EVENT_TYPE_META`、`TIME_STATE_META`、`TIME_PRECISION_META`、`CLAIM_STATUS_META`、`EVIDENCE_CLASS_META`、`QUOTE_MATCH_KIND_META`、`RESEARCH_TASK_STATUS_META`、`RESEARCH_TASK_TYPE_META`、`RESEARCH_MODE_META`、`SEARCH_DECISION_META`、`RESEARCH_GAP_TYPE_META`、`RESEARCH_GAP_STATUS_META`、`ENDPOINT_STATUS_META`、`CANDIDATE_STATUS_META`、`PROVIDER_STATUS_META`、`WEAK_SIGNAL_STATE_META`、`VALUE_TIER_META`、`SOURCE_TIER_META`、`CONTENT_KIND_META` 等）及对应 `*_LABEL` 字典与 `getEnumMeta()` 快捷查询器。
2. **`frontend/src/lib/format.ts`**
   - 导出 `parseBackendUtc`、`formatShanghaiDateTime`、`formatPrecisionDate`、`formatRelativeShanghai`、`buildTimeSemantics`；
   - 导出 `decodeHtmlEntities`、`cleanInlineLatex`、`stripInlineMarkdown`、`cleanTitle`、`cleanSummary`；
   - 导出 `TABULAR_NUM_CLASS`、`formatNumber`、`formatCompactCount`、`formatPercent`、`formatCredits`、`formatUsd`。
3. **`frontend/src/components/EvidenceBadge.tsx`**
   - 导出 `EpistemicBadge`（及别名 `EvidenceBadge`）、`deriveEpistemicLevel`、`QuoteMatchBadge`、`SourceIndependenceStrip`、`TimeSemanticsBar`、`EpistemicCallout`。
4. **`frontend/src/components/UIPrimitives.tsx`**
   - 导出 `PageHeader`、`MetricCard`、`SegmentedTabs`、`FilterChipBar`、`EmptyState`、`LoadingSkeleton`、`ErrorBanner`、`SlideDrawer`、`MasterDetailShell`。
5. **`frontend/src/components/CommandPalette.tsx`**
   - 导出 `CommandPalette`、`CommandPaletteTrigger`、`COMMAND_ROUTES`（支持 `Ctrl+K` / `⌘K` 14 路由跳转、`/stream?q=...` 快速搜索跳转、实体 ID 直达与一键自由研究立项）。

---

## 八、真实浏览器多轮渲染审查、迭代修复与前后截图归档（§10.6）

为彻底杜绝“仅改源码不看真实渲染”的交付盲区，本轮在真实后端（`127.0.0.1:8079` + 实时 SQLite + `cn:deepseek-v4-flash`）上开展了**三轮浏览器真实渲染巡检与视觉修复闭环**：

1. **基线取证（Before — `v0.4.1`）**：归档 13 张原始页面截图于 [evidence/v0.5/screenshots/before/](file:///e:/Work/search/information-workbench/evidence/v0.5/screenshots/before/)，记录 `MISSING_PRIMARY_SOURCE` 等英文大写枚举裸露、窄列数字折行、右侧大面积空白与 UTC 时间 8 小时偏差。
2. **首轮重构审查与 9 项细节打磨**：定位并修复 `TimeSemanticsBar` 右侧裁剪、`EventCenter` 状态下拉重复项、搜索通道与候选信源 `UNTESTED` 中文化、`EventDetail` 主张重复角标及 `Ctrl+K` 顶栏按钮文案截断。
3. **终验深度巡检与 6 项深水区交互收口**：
   - 将 `/signals` 右栏 6 按钮操作条独立成行，彻底消除 `1280x800` 下信号标题被挤压为窄列的问题；
   - 修复点击「机会假设抽屉 / 查看机会假设」立即弹出侧滑抽屉（`0ms` 即时响应）；
   - 在 `index.html` 与 `theme.ts` 补齐挂载首帧 `html.dark` 同步，确保顶栏与侧栏亮暗切换 100% 一致（真 `#0B0F17` 黑曜石深色画布）；
   - 对齐 `/research/task/:id` 的「有效核实证据」计数与 `quote_verified` 口径，移除裸露的 `(effective_new_info = false)` 开发表达式；
   - 修复 `/` 新发重要事件的「报道日」展示与 `/collect` 的 `官方接口 · DATACITE` 标签中文化。
4. **终验截图归档（After — `v0.5.0`）**：共归档 16 张经宿主验证（`BROWSER_HOST_FACTS`）的终验截图于 [evidence/v0.5/screenshots/after/](file:///e:/Work/search/information-workbench/evidence/v0.5/screenshots/after/)（涵盖 `1440x900` 与 `1280x800` 双视口、暖白纸张与深色黑曜石双主题、`Ctrl+K` 命令面板及机会假设定性推演抽屉），全会话 **0 条未捕获 JS 控制台错误、0 条失败 API 请求**。
