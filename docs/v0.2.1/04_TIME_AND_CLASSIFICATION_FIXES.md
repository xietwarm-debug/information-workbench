# 04 时间模型与分类修复（Time & Classification Fixes）

> 两份 P0 修复：① 时间模型（含历史简报窗口错误）② 分类不再简单继承机构领域。
> 全部有单元测试覆盖（`backend/tests/test_quality.py`，15 项）与真实数据实测。

---

## 1. 七个时间字段（严格区分）

| 字段 | 列 | 说明 |
|---|---|---|
| 原始发布时间 | `articles.published_at` | 来源给出的发布时间；**未知就是 NULL** |
| 最近更新时间 | `articles.updated_at` | 来源给出的更新时间 |
| 首次发现时间 | `articles.discovered_at` | 该条目第一次从 feed/API 出现的时间 |
| 采集时间 | `articles.collected_at` | 本次采集落库时间 |
| 首次入库时间 | `articles.discovered_at`（同首次发现） | 用于判定"入库时是否已是历史" |
| AI 分析时间 | `article_analysis.analyzed_at` | 每次分析都更新 |
| 预定发布日期 | `articles.scheduled_publish_at` | 预印本/期刊"将于 X 日出版" |

> v0.2.0 曾用采集时间兜底发布时间（`published_at == collected_at`）。
> 本轮实测：**该情况 0 条**（保持为 0 是硬要求，测试与审计都检查）。

## 2. 六种时间状态（`articles.time_state`）

| 状态 | 判定规则（`quality/time_model.py`） | 首页处理 |
|---|---|---|
| `NEW` | 发布时间在窗口内，且入库时未超过 72h | 可进 |
| `UPDATED` | 24h 内发生实质更新（`updated_at` 晚于发布 >1h） | 可进 |
| `BACKFILL` | **入库时**发布时间已过去 72h 以上 | **不进**今日情报 |
| `UNKNOWN_DATE` | 来源未给发布时间；若只有预定日期，记为未知并保留该日期 | 进"尚待判断" |
| `FUTURE_DATE` | 发布时间超出现在 6h 以上（多为预定出版日） | 进"尚待判断" |
| `DATE_CONFLICT` | 同一篇在不同来源给的发布时间差异过大 | 进"尚待判断" |

每条都写 `time_state_reason`（如"入库时发布时间已过去 120 小时"）。

**实测分布（1 523 条）**：
`BACKFILL 1 094 · NEW 288 · UNKNOWN_DATE 77 · UPDATED 50 · FUTURE_DATE 14`
—— 也就是说，**七成内容是历史补采**，v0.2.0 把它们混在"最新"里，这是首页质量差的主因之一。

## 3. 修复历史简报的时间窗口（最严重的 bug）

**v0.2.0 的问题**：`build_brief(day=...)` 收了 `day` 参数，但内部窗口仍是
`now - 24h → now`。于是"生成 3 月 5 日的简报"实际给的是"今天的简报"，且历史简报会混入之后发布的信息。

**v0.2.1 的修复**（`quality/time_model.brief_window`）：

```python
start, end, day_str = brief_window(day, tz_name="Asia/Shanghai", hours=24)
# 本地自然日 [00:00, 次日00:00) —— 上海 2026-03-05 → UTC 2026-03-04T16:00 ~ 2026-03-05T16:00
```

- 支持任意时区（默认 Asia/Shanghai，可在设置里改 `ui.timezone`）
- 交叉验证的测试：跨日、跨月（1/31）、跨年（12/31）、UTC 与 Asia/Tokyo 时区换算
- 简报查询改成 `published_at >= naive_start AND published_at < naive_end`（SQL 层用 naive，
  语义在 Python 侧按 UTC 判定，避免 SQLite 时区陷阱）
- `BACKFILL` 不进入 `top_changes`；若为过去日期重建，写入 `stats.rebuild_from_backfill=true`，
  接口与文档都明确标"回溯重建，不是当时已获取的信息"
- 时间未知的条目**不进入**简报的"今日重要变化"

实测：`POST /api/v1/briefs/generate?day=2026-11-26` 返回的 `window.start/end`
严格落在 2026-11-25T16:00Z ~ 2026-11-26T16:00Z（上海 11-26 全天），并非"现在往前 24h"。

## 4. 分类修复：三个领域字段并存

| 字段 | 来源 | 用途 |
|---|---|---|
| `publisher_domain` | Phase 1 机构领域 | 展示"这家机构通常属于哪个领域" |
| `channel_domain` | Phase 1 渠道领域 | 展示渠道定位 |
| `primary_domain` / `secondary_domains` | **内容判定**（规则；有 AI 时由 AI 覆盖） | 用于筛选、首页配额、简报分领域 |
| `domain_method` / `domain_confidence` | 判定方式与置信度 | `content` / `inherited` / `unknown` / `ai` |

**规则实现**（`value.infer_domain`）：12 个领域各有一套中英文关键词，标题命中权重 3、
正文命中权重 1；最高分 ≥3 才认定，否则若机构/渠道有领域则**继承并标注 `inherited` 且置信度 0.25**
（UI 会显示"继承(低置信)"），完全不标就是 `unknown`。

**实测**：
- 内容判定 **58.2%**（894/1 535）；继承回退 41.8%（641 条），全部带低置信标记
- 领域分布现在 12 个领域都有文章（v0.2.0 只有 9 个，人文/人口为 0）
- 独立评测（200 条人工标注）：领域准确率 v0.2.0 52.3% → v0.2.1 **52.5%**，
  但"按内容判定"的比例从 0% 提到 58.2%（v0.2.0 完全继承机构领域）

> 为什么准确率只提升 2 个百分点：机构领域本身就"猜对"了一半以上（机构通常发布本领域内容），
> 所以"改成看内容"不会自动涨分；真正需要的是语义模型（见 `10_KNOWN_LIMITATIONS.md`）。
> 我们在 +6.0 先验下拿到过 54.0%，但那会让 98.5% 的文章重新变回"继承"，属于作弊式提分，已放弃。

**示例（真实数据）**：
| 标题 | 机构领域 | v0.2.0 判定 | v0.2.1 判定 |
|---|---|---|---|
| "Emergent constraints reveal a weaker projected global land carbon sink"（DataCite） | 数学与基础科学 | 数学（继承） | 能源、资源与生态环境（内容） |
| "Genome architecture and duplication-associated function…"（bioRxiv） | 数学与基础科学 | 数学（继承） | 生命科学与医疗健康（内容） |
| "Extending RTFO eligibility to new development fuels"（GOV.UK） | 国际关系 | 国际关系（继承） | 政治、政策与法律（内容） |

## 5. 增量重新分类不破坏用户数据

`POST /api/v1/quality/reassess` 与 `scripts/reprocess.py`：
- 只更新 `articles` 的评估字段与 `article_analysis`（旧的深度分析会被"内容指纹变化"判断保护）
- **不触碰** `user_article_state`（收藏/已读/稍后读）、`notes`、`topics`、`topic_matches`
- 采集原始记录（`original_url` / `raw_content` / `collection_jobs`）保持不变
- 支持断点续跑（`data/runtime/reprocess_progress.json` 记录 `last_article_id`）

实测：全量重算 1 523 条耗时 **0.9 秒**，用户状态表行数与内容未变（回归测试覆盖）。
