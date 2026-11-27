# 03 信息价值体系（Information Quality System）

> 目标（任务书 §05）：让系统能区分 **世界正在发生的重要变化 / 值得研究的发现 / 例行公告 / 噪声**，
> 并且**未分析的内容不得被伪装成重要情报**。全部判断可解释，规则先跑、AI 后补。

---

## 1. 两个独立维度：内容类型 × 知识领域

### 1.1 内容类型（12 种，`articles.content_kind`）

| code | 中文 | 典型信号 |
|---|---|---|
| `MAJOR_EVENT` | 重大事件与变化 | 宣布/决定/批准/生效/签署/停火/辞职/收购 |
| `POLICY` | 政策及监管变化 | 政策/法规/征求意见/新规/export control/关税/反垄断 |
| `ECON_DATA` | 经济统计与重要数据 | 同比/环比/GDP/CPI/PMI/利率/basis points |
| `SCIENCE` | 科学突破与重要研究 | 首次/突破/临床试验/phase 3/疗效/结构解析 |
| `TECH_RELEASE` | 新技术及产品发布 | 发布/推出/开源/unveils/introduces/now available |
| `BUSINESS` | 企业及产业动态 | 财报/营收/融资/IPO/裁员/扩产/合作 |
| `PAPER` | 专业研究论文 | arxiv/doi/preprint/期刊（也由 API 通道直接判定） |
| `DATASET` | 科研数据集 | dataset/数据下载/zenodo/datacite |
| `ROUTINE` | 例行公告 | 月度/周报/年报/统计公报；**纯"新闻稿"标题默认归此类** |
| `EVENT_PROMO` | 活动预告 | webinar/报名/研讨会/峰会 |
| `MARKETING` | 营销与公关 | sponsored/优惠/限时/推广 |
| `OTHER` | 其他 | 未命中足够强的类型信号 |

**判定方式**：加权打分（标题命中权重 3、正文命中权重 1），阈值 ≥3 才认定，否则 `OTHER`。
采集通道是强先验：`api:arxiv/biorxiv/hal → PAPER`、`api:datacite/zenodo → DATASET`、
`api:clinicaltrials → SCIENCE`。URL 命中预印本也直接判 PAPER。

### 1.2 知识领域（12 大领域，与内容类型**完全独立**）

- `articles.primary_domain` = **内容判定**领域（关键词打分，标题权重 3）
- `articles.secondary_domains` = 最多 2 个次领域
- `articles.publisher_domain` / `channel_domain` = 机构/渠道领域（**只作参考**）
- `articles.domain_method` ∈ `content / inherited / unknown`；`domain_confidence` 0–1
- `articles.topic_tags` = 具体主题词（如 "semiconductor / export control"）

**实测（1 535 条真实文章，最终版规则）**：

| 指标 | 数值 |
|---|---|
| 内容判定（`domain_method=content`） | **930 / 1 535 = 60.6%** |
| 回退继承机构领域（`inherited`，低置信 0.25） | 605 = 39.4% |
| 与机构领域相同 | 1 381 / 1 535 = 90.0% |

> 机构领域以 **+3.0 的先验权重**参与打分（不是替代）。
> 曾经试过 +6.0：准确率 54.0%，但 98.5% 的文章领域又变回"等于机构领域"，
> 等于把"内容判定"退化成"继承"——违反本节要求，因此最终取 +3.0（准确率 52.5%，内容判定 58.2%）。

> v0.2.0 的 `primary_domain` 直接来自渠道/机构（继承率 100%）。
> 现在 3/4 的文章领域由内容决定，且每条都记录判定方式与置信度 —— 不会再出现
> "MIT 的医学论文被算作教育"这种系统性错误（测试 `test_domain_from_content_not_publisher` 覆盖）。


> **统计时点说明**：本文数字取自 2026-11-27 23:5x ~ 2026-11-28 00:15 的数据库快照。
> 期间又跑了一轮真实采集（+40 条），因此最新全库为 **1 575 条**：
> 层级 `A 58 · B 539 · C 667 · D 4 · U 307 · S 0`；内容类型
> `OTHER 952 · PAPER 166 · ROUTINE 130 · DATASET 115 · TECH_RELEASE 81 · ECON_DATA 54 ·
> POLICY 35 · BUSINESS 28 · EVENT_PROMO 6 · SCIENCE 5 · MARKETING 2 · MAJOR_EVENT 1`；
> 时间状态 `BACKFILL 1 106 · NEW 320 · UPDATED 54 · UNKNOWN_DATE 81 · FUTURE_DATE 14`。
> 比例类指标（准确率/提取率）不随这 40 条显著变化；**引用时以各文档标注的 n 为准**。

## 2. 价值分层 S/A/B/C/D/U

| 层 | 含义 | 硬门槛（同时满足） |
|---|---|---|
| **S** 重大变化 | 可能改变较大范围环境 | 全球重要性 ≥76、影响范围 ≥70、完整性 ≥45、置信度 ≥0.55 |
| **A** 重要信息 | 值得主动阅读 | 全球重要性 ≥62、影响范围 ≥55、完整性 ≥32、置信度 ≥0.45 |
| **B** 专业价值 | 对特定行业/主题有价值 | 领域重要性 ≥58 或 全球重要性 ≥50 |
| **C** 常规更新 | 例行报告/常规数据/一般论文 | 全球重要性 ≥34 |
| **D** 低价值噪声 | 重复/营销/低密度 | 营销类且影响 <55，或低于 C |
| **U** 尚未判断 | 未分析或证据不足 | 正文缺失且完整性 <25 / 置信度 <0.35 / 时间未知 |

**特殊规则（防"论文/数据集占屏"）**：`PAPER / DATASET / ROUTINE` **默认封顶 B**，
只有同时满足"全球重要性 ≥72 且新颖性 ≥65 且有突破类信号"才允许升到 A。
反过来，官方公告也**不天然高价值**：例行公告只会是 C。

**实测分布（1 535 条）**：
- 内容类型：`OTHER 952 · PAPER 144 · ROUTINE 130 · DATASET 97 · TECH_RELEASE 81 · ECON_DATA 54 ·
  POLICY 35 · BUSINESS 28 · EVENT_PROMO 6 · SCIENCE 5 · MARKETING 2 · MAJOR_EVENT 1`
- 价值层级：`C 650 · B 522 · U 301 · A 58 · D 4 · **S 0**`
- 近 24h 新发布（NEW+UPDATED，350 条）：`B 236 · C 64 · A 26 · U 24`
- 同时满足"层级 S/A + 重要性≥62 + 置信度≥0.5 + 完整性≥35"的：**26 条**，
  再叠加同机构≤2/同领域≤3/同事件一条与窗口过滤后，首页最终呈现 4–6 条。

**关于 S = 0**：S 需要同时满足"全球重要性≥76 + 影响范围≥70 + 完整性≥45 + 置信度≥0.55"。
纯规则打分下没有任何一条达到 —— 这是**如实结果**，不是 bug；
真正的 S 级判断（例如"这项政策会改变整个行业规则"）需要语义理解（AI）。
规则版宁可一条 S 都不给，也不放宽门槛制造假 S。

## 3. 多维评分（不是一个总分）

| 维度 | 含义 | 主要信号 |
|---|---|---|
| `impact_scope` 影响范围 | 影响多大范围 | 内容类型、机构权威性、全局性措辞 |
| `novelty` 新颖性 | 是否有新变化 | 类型、首次/新、补采降权、同事件报道数 |
| `evidence_value` 证据价值 | 一手性与可核查性 | 来源等级 L1、可核数字数量、是否有附件/数据 |
| `long_term_impact` 长期影响 | 是否改变规则/结构 | 政策/科研/标准、时间跨度词（2030/战略/制度） |
| `uniqueness` 独特性 | 是否重复 | 关联组大小、类型、正文长度 |
| `completeness` 完整性 | 信息是否够 | 正文字数、数字数量、提取状态 |
| `confidence` 判断置信度 | 判断本身的可信度 | 来源等级 + 数字 + 正文 + 时间是否已知 |

两组汇总口径**分开保存**：

- **全球重要性** `global_importance = 0.32×影响 + 0.22×新颖 + 0.16×证据 + 0.20×长期 + 0.10×独特`
- **专业领域重要性** `domain_importance = 0.30×证据 + 0.25×新颖 + 0.25×完整性 + 0.20×长期`
- **用户相关性** 由"关注主题命中"计算（`topic_matches`），不混进全球重要性

> 一篇小众但扎实的论文：`global_importance` 低、`domain_importance` 高 → 落在 B，
> 出现在"专业研究"筛选与主题流里，但**不进首页**。这正是 §05 要求的分工。

## 4. 首页准入机制（`value.homepage_gate`）

```
候选 = 发布时间落在窗口内 且 未删除 且 非 FILTERED
  ↓ 时间状态：BACKFILL → 拒绝（历史补采不进今日情报）
  ↓            UNKNOWN_DATE / FUTURE_DATE / DATE_CONFLICT → 进"尚待判断"区
  ↓ 层级：只接受 S / A；U → 进"尚待判断"区（不冒充重要）
  ↓ 门槛：global_importance ≥ 62、confidence ≥ 0.5、completeness ≥ 35
  ↓ 配额：同机构 ≤2、同领域 ≤3、总条数 ≤10、同一 relation_group 只取 1 条
  ↓ 结果为 0 时返回 empty_reason，允许首页为空，不硬凑
```

实测（2026-11-27 窗口）：候选 220 → 选中 **5** 条，拒绝 121 条，待判断 87 条。
拒绝原因分布：`层级不足 111 / 同机构占比超限 1 …`。
独立评测复核：首页前 10 条里**参考判为"值得读(≥B)"的比例 75–83%**（两次读数）。
**少于 10 条是设计允许的结果**，页面会解释"没有达到 S/A 级门槛的信息"。

## 5. 降级内容去哪了

被首页拒绝 ≠ 被删除。所有内容仍在：
- 「最新信息」页的 `quality` 快捷筛选：全部 / 高价值 / 一手 / 专业研究 / 历史补采 / 尚待分析 / 常规更新
- 每个条目都带 `value_tier / content_kind / time_state / global_importance / rule_confidence`
- 详情页展示 `value.detail.reasons`（打分理由）与 `time.time_state_reason`

## 6. 权重可调

`app_settings.scoring_weights`（设置页可改）影响：AI 深度评分的七维加权与"最终总分"，
但**不改变 S/A/B/C/D/U 的硬门槛**（门槛是产品语义，不应被权重调参绕过）。
