# 03 采集引擎（Collection Engine）

## 1. 统一契约

```python
class Collector:
    def collect(self, *, url, config, etag, last_modified, cursor) -> CollectorResult
```

所有采集器都返回 `CollectorResult(ok, items[CollectedItem], http_status, error_type, etag,
last_modified, cursor, from_cache, note)`。上层不关心来源类型。

`CollectedItem` 关键约束：`published_at` 解析失败必须为 `None`，**不得用采集时间冒充**。

## 2. 三种采集器

### 2.1 RSS/Atom（50 个订阅）
- feedparser 解析；RSS 2.0 / Atom / RDF 均可
- **HTTP 200 ≠ 成功**：必须解析出条目；`bozo` 但有条目 → 接受并记录；无条目 → `PARSE_ERROR`
- 支持 ETag / Last-Modified → **304 视为"无新内容"（EMPTY），不是失败**
- 跟随重定向（最多 5 次），重定向后再做一次 SSRF 检查
- 单次最多取 `max_items`（默认 60）条，增量由唯一约束 + content_hash 保证

### 2.2 API 适配器（6 个，全部实测通过）

| 适配器 | 端点 | 约束（防止无脑全量抓取） | 实测 |
|---|---|---|---|
| `arxiv` | export.arxiv.org/api/query | 分类 + 关键词 + `submittedDate` 时间窗 + max_results | ✅ 200，返回条目 |
| `datacite` | api.datacite.org/dois | 必须带 `query` + `page[size]` + created 时间窗 | ✅ |
| `zenodo` | zenodo.org/api/records | `q` + `size` + created 时间窗 | ✅ |
| `clinicaltrials` | clinicaltrials.gov/api/v2/studies | `query.term` + LastUpdatePostDate 时间窗 + pageSize | ✅（空 pageToken 会 400，已修） |
| `hal` | api.archives-ouvertes.fr/search | `q` + `rows` + submittedDate 时间窗 | ✅（字段可能为 list，已做类型归一） |
| `biorxiv` | api.biorxiv.org/pubs/{server}/{from}/{to}/{cursor} | 日期区间，天然有限 | ✅ |

每个适配器都有 `rate_limit_sec`（arXiv 3s，其余 1s），增量用时间窗 + 游标，不做"从第 1 页爬到第 N 页"。

### 2.3 网页列表（配置驱动的 HTML 适配器，6 个已实测）

配置字段：`item_selector / title_selector / link_selector / date_selector / summary_selector /
url_pattern / max_pages / next_selector / date_formats / max_items`。

| 适配器 | 站点 | 领域 | 实测条目 |
|---|---|---|---|
| `cisa_advisories` | cisa.gov（美国 CISA 公告） | 政治/法律 | 10 |
| `find_case_law` | caselaw.nationalarchives.gov.uk（英国判决库） | 政治/法律 | 5 |
| `nist_publications` | nist.gov（美国 NIST 出版物） | 工程/制造 | 10 |
| `mit_news_research` | news.mit.edu（MIT 研究新闻） | 教育/科研 | 14 |
| `harvard_gazette` | news.harvard.edu（哈佛官方新闻） | 人文/教育 | 8 |
| `env_go_jp_press` | env.go.jp（日本環境省 報道発表） | 能源/环境 | 30 |

**选择器怎么来的**：不靠猜。先抓页面，再用"匹配链接 → 回溯祖先链 → 统计重复类名"的方法推导容器
（见 `evidence/collection_logs/html_adapter_tests.json` 的实测样本）。
**拦截检测**：页面若出现验证码/登录/付费墙标记，直接返回 `ACCESS_RESTRICTED`/`AUTH_REQUIRED`/`PAID_REQUIRED`，**绝不绕过**。

## 3. 正文提取（按成本递增）

1. feed 自带全文（`content:encoded`）→ 清洗即用
2. 抓原网页 → trafilatura（favor_recall，含表格）
3. 都失败 → 用 meta description，状态 `partial`
4. 仍无 → `failed`，前端明确显示"正文缺失"，只保留标题与来源

付费墙标记（中英双语 11 个）命中即 `skipped`，不再尝试其他路径。

实测（1 011 条）：`ok 393 / partial 398 / failed 220`，成功率 38.9%。
`partial` 偏多的原因很实在：多数政府/企业 feed 只给摘要，而抓原文时的正文提取受站点结构影响。

## 4. 运行时健康状态（10 类，与 Phase 1 的验证状态分离）

| 状态 | 触发条件 | 处置 |
|---|---|---|
| `OK` | 采集成功且有新条目 | 正常 |
| `EMPTY` | 成功但 0 条新条目（含 304） | 不算失败，不累加失败计数 |
| `LOW_FREQUENCY` | 成功但长期无更新 | 降低频率 |
| `NETWORK_ERROR` | 超时/DNS/连接失败 | 指数退避重试 |
| `AUTH_ERROR` | 401/登录页 | 转人工处理 |
| `PARSE_ERROR` | XML/JSON/结构不符 | 人工检查适配器 |
| `RESTRICTED` | 403/429/412、验证码 | **不绕过**，记录；可用浏览器指纹人工访问 |
| `ADAPTER_NEEDED` | 无匹配采集器或选择器失效 | 进适配器队列 |
| `PAUSED` | 连续失败达阈值（默认 5）或用户停用 | 保留信源，不删除 |
| `NOT_VERIFIED` | 已登记但本系统还没跑过 | 待调度 |

## 5. 调度

| 任务 | 频率 | 说明 |
|---|---|---|
| `collect_due` | 每 5 分钟 | 按订阅频率挑到期入口，单轮最多 12 个 |
| `ai_batch` | 每 15 分钟 | 有模型配置才工作，单次 ≤3 条 |
| `topic_match` | 每 60 分钟 | 近 7 天信息跑主题匹配 |
| `daily_brief` | 每天 08:10 | 生成当日简报 |

频率映射：realtime 30m / daily 240m / weekly 720m / monthly 2880m / annual 43200m / irregular 1440m；
用户可在「采集管理」逐条改。

## 6. 失败与恢复

- 指数退避：重试间隔按 `retry_backoff_seconds × 次数`，失败原因分类记录
- 连续失败 ≥5 次（可配）→ 自动 `enabled=false` 并写 note + `endpoint_status_history` 记一条 PAUSED
  （**成功与失败路径都会检查**；实测：把阈值设为 2，连续两次 DNS 失败后订阅被自动停用，信源记录保留）
- 进程重启：订阅状态、ETag、游标、失败计数都在库里，重启后接着跑
- 单域限速 1.5s、总并发 4、超时 25s、响应上限 5MB

## 7. 实测采集记录（真实，见 evidence/collection_logs/）

- 第 1 轮（8 入口）：3 成功，100 条；暴露"SQLite database is locked" → 引入写锁 + 两阶段
- 第 2 轮（14 入口）：修复后无锁错误，发现"自己跟自己重复"的 dedup bug（已修）
- 第 3 轮起（30+ 入口）：累计 1 011 条；任务日志 66 条（SUCCESS 49 / EMPTY 12 / FAILED 5）
- 失败样本：CBUAE 429 限流、某 feed XML 非法（PARSE_ERROR）、HAL 字段类型（已修）
