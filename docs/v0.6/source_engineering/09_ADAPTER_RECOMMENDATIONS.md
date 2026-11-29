# 09 · 适配器推荐与合法降级路径

> 依据：`02_COLLECTION_BENCHMARK.md`（141 源实测）、`03_EXTRACTION_COMPARISON.md`（35 篇冻结语料正文对比）、
> 生产接口见 `research/v0.6/source_engineering/_notes/architecture_v06.md` §4。
> 本文只给**可执行**的建议：每种来源用哪个适配器、配什么参数、失败时降级到哪一步、什么时候必须停手。

---

## 1. 决策总原则（四条，按优先级）

1. **优先官方结构化通道**：feed/API/sitemap > HTML 列表 > HTML 详情 > 渲染 > 人工。
   实测依据：feed 路线解析率 73%（rss 30/41、atom 3/4），HTML 列表 50%（17/34），JSON 需映射后 38%（18/47）。
2. **不为"统一"而降级**：有 feed 的源绝不用 HTML 抓。把 feed 降级成 HTML 只会引入不稳定性（改版即失效）且违反站点意图。
3. **正文判定用双阈值**：`usable AND completeness ≥ 0.5`（或 `raw_ratio ≤ 1.15`）。
   单用"≥300 字"会把 JS 空壳判成功：Stage D 中 trafilatura 有 3/18 内容层样本文本过线但完整度 <0.15。
4. **合法降级只往下走**：不绕过 robots、不模拟登录、不破验证码、不伪造 UA 规避封禁。降级到底就是 `manual`。

---

## 2. 按来源类型的适配器矩阵

| 来源类型 | 首选适配器 | 备选 | 合法降级路径 | 实测依据 |
|---|---|---|---|---|
| 官方 RSS/Atom | `feed` | `sitemap`（feed 停更时） | feed → sitemap → HTML 列表 | rss 30/41、atom 3/4 |
| 官方 JSON API（有文档） | `json_generic` + 显式映射 | `api_auth`（需 key） | API → HTML 列表 → 人工 | 映射后可转直接采集（02 §6.2：20 个 JSON parse 失败里多数只需映射） |
| 官方 XML/SDMX | `json_generic`（XML 解析模式） | `sitemap` | XML → HTML 列表 | xml_api 1/1、federalregister 206/406 类协商失败需参数 |
| 开放数据文件（CSV/Parquet） | `json_generic`（catalog 模式）或直接下载器 | — | 数据文件 → 元数据页 | Eurostat 538 字节"目录壳"说明必须先探 catalog |
| HTML 列表页 | `html`（列表模式，日期正则） | `sitemap` | 列表 → 官方 API | 中文政府站 17/34，紧凑日期 `20261127` 必须支持 |
| HTML 详情页 | `html`（trafilatura 主） | readability → bs4 → 站点选择器 | 详情 → 摘要（`partial`） | S1 中文政府 trafilatura 1.000/1.000；精确度 0.837 vs bs4 0.361 |
| 学术摘要页（arXiv/Nature/PubMed） | `html`（trafilatura）+ **站点选择器兜底** | readability | 详情 → API（arXiv/Crossref） | S4 完整度 1.000 但精确度 0.526（页脚被判正文） |
| 表格密集页（统计/财务） | `html` + **轻量表格结构化**（`<table>`→行数组） | bs4_heuristic | 表格页 → 官方 CSV/API | S5 无赢家：所有适配器都没保住二维结构 |
| PDF 文档 | `pdf`（PyMuPDF 全文） | PyMuPDF 前 8 页（限时） | PDF → HTML 版 → 人工 | 全文 0.990 vs 8 页 0.539；269 页单篇 485s |
| Sitemap | `sitemap` | `html`（列表） | sitemap → 官方 API | gov.uk sitemapindex 1/1（需再取一层） |
| JS 渲染页 | `js_render`（Playwright + 站点选择器） | 官方 API（首选） | 渲染 → 官方 API → 人工 | S7 静态 0.082 → 渲染 0.338 → 选择器 1.000 |
| 发布日历 | `html`（日历表格专用解析） | 官方 API | 日历 → 列表页 | 2/2 未解析（需日期+指标名两列映射） |
| 邮件订阅 | **不采集** | — | 人工/邮箱转发（需用户授权） | 2/2 仅表单页，无可解析内容 |
| 协议禁止/付费墙 | `manual` | — | 无（不得绕过） | LinkedIn/CNKI/Wind、人民银行/商务部 robots |

---

## 3. 每种适配器的配置要点

### 3.1 `feed`（RSS/Atom/RDF）

```jsonc
{"max_items": 60, "use_etag": true, "use_last_modified": true,
 "date_field_priority": ["published", "updated"],   // 必须记录用了哪个
 "min_interval_s": 2.0, "poll": "1h"}
```

- **必须**把 `published_at_source` 落库（`published` / `updated`），否则无法区分"发布"与"更新"。
- feed 为空（如 arXiv 周末）**不是错误**，记 `EMPTY`，不要计入失败连击。
- 支持 304：命中后 `ok=true, not_modified=true`，记 `cache_hit`，不要记为 `EMPTY`。

### 3.2 `json_generic`（任意 JSON API）

```jsonc
{"record_path": "$.message.items",           // 必填：记录数组位置
 "title_field": "title", "date_field": "published",
 "url_field": "URL", "id_field": "DOI",
 "date_format": "iso|epoch|yyyymmdd|custom",
 "pagination": {"kind": "offset|cursor|page", "param": "offset", "size_param": "rows", "max_pages": 3},
 "nested": {"title": "metadata.title"}       // 支持点号取嵌套
}
```

实测反例（必须显式配置，否则必然失败）：
- HAL：默认只回 `docid/label_s/uri_s`，需 `fl=title_s,producedDate_s`；
- World Bank：`[meta, [rows]]` 数组套数组，行内无标题；
- OpenAIRE：`$.response.results.result`，标题在 `metadata` 下；
- NCBI E-utilities：先 esearch 拿 ID 列表，再 efetch 取正文（两步）。

### 3.3 `html`（列表 / 详情）

```jsonc
{"mode": "list|detail",
 "list": {"item_selector": "ul.list li a", "date_regex": "(20\\d{2})[-/年.](\\d{1,2})[-/月.](\\d{1,2})",
          "compact_date": true},                 // 中文政府站 /202611/t20261127_xxx
 "detail": {"extractor": "trafilatura", "fallback": ["readability", "bs4_heuristic"],
            "selectors": ["div.article-content", "div#content"],
            "min_chars": 300, "min_completeness": 0.5}}
```

- `extractor` 顺序固定：trafilatura → readability → bs4 → 站点选择器（选择器兜底而非首选，因其改版即失效）。
- **必须**同时保存 `nav_ratio` 与抽取长度，供健康服务做"正文长度漂移"检测。

### 3.4 `pdf`

```jsonc
{"max_pages": 20, "max_bytes": 20MB, "timeout_s": 60, "extract_tables": true}
```

- 全文抽取对大文档极慢（269 页 485 秒）→ 默认 20 页上限，命中上限时标 `truncated_pdf`，不要声称完整。
- 加密/需口令 → `protected=true`，**不尝试破解**，标 `manual`。

### 3.5 `js_render`

```jsonc
{"wait_until": "networkidle|domcontentloaded", "timeout_s": 45, "viewport": "1366x900",
 "selectors": ["main", "article"], "block_images": true}
```

- **必须**先尝试不渲染；只有"静态可见字数 < 200 且页面含 JS 应用标志"时才渲染。
- 渲染成本：5–47 秒/页，内存 GB 级 → 单机并发 ≤1，日配额单独计算。
- 渲染解决了"有没有内容"，**没解决"哪块是正文"**：渲染后仍需站点选择器（0.338 → 1.000）。

### 3.6 `api_auth`

```jsonc
{"auth": {"kind": "header|query", "name": "X-API-KEY", "env": "IW_KEY_XXX"},
 "rate_limit": {"rps": 1, "daily": 1000}, "on_401": "mark_free_key_required"}
```

- 凭据只从环境变量取，绝不入库明文。
- 401/403 的处置是"申请凭据"或"转人工"，**不是**换 UA 重试。

---

## 4. 合法降级路径（唯一允许的链路）

```
官方 feed / API（含 content:encoded 全文）
  → 官方 sitemap / 结构化列表
    → HTML 详情页 + 站点选择器（人工维护，上界 1.000）
      → Playwright 渲染 + 站点选择器（JS 站唯一合法路径）
        → 官方摘要 / feed summary（标 status=partial，只存元数据）
          → 人工 + 授权（标 status=manual，不进入自动队列）
```

**禁止的"降级"**：伪造 UA 规避封禁、模拟登录、绕过验证码、抓镜像站替代被封源、用第三方聚合站替代官方源。

---

## 5. 每类来源的推荐轮询与预算（与调度实验一致）

| 来源类型 | 建议轮询 | 单次预算 | 依据 |
|---|---|---|---|
| RSS/Atom（日更） | 1h | 1 请求 | feed 条目自带时间，增量成本低 |
| RSS/Atom（周更/公告类） | 6h | 1 请求 | 结合 ETag 命中率更高 |
| 政府政策列表 | 4h | 1–2 请求 | 更新集中在工作日上午 |
| 上市披露 | 15m–1h | 1 请求 | 公告时效性强，但需按披露时段（08:00–23:00）加密 |
| 学术索引 API | 6–24h | 1 请求 | 索引延迟以天计 |
| 招聘板 API | 12h | 1 请求 | 变更慢 |
| PDF/长文档源 | 24h | 1 请求 | 抽取成本高（秒级） |
| 发布日历 | 按日历事件触发（`on_release_calendar`） | 0–1 请求 | 只在发布时点采集，最省预算 |
| JS 渲染 | 12–24h | 1 请求（渲染） | 单页 5–47 秒，必须限量 |

调度参数与容量测算见 `05_SCHEDULER_AND_RESOURCE_BENCHMARK.md`。

---

## 6. 验收一个适配器"真的能用"的检查表

对任意新适配器，必须同时满足：

1. 取到 ≥1 条真实条目，且 `title/url/date` 三者至少两个非空；
2. 详情页正文 `usable AND completeness ≥ 0.5`（用人工选择器算 gold，至少 3 篇）；
3. `nav_ratio ≤ 0.25`、无 YAML/元数据头污染；
4. 日期与页面人工核对一致（不是"看起来像"）；
5. 连续 3 天探测无格式漂移（`observed_format` 不变、条目数不下塌 50%）；
6. robots 判定为 allowed，条款已人工记录；
7. 失败时能给出明确 `ErrorType` 与 `recommended_strategy`，而不是 `UNKNOWN`。

只有 1–4 通过 = `probed`；5 也通过才能 `verified`；进入生产调度由生产侧另行置 `active`。

---

## 7. 常见误判与纠正（来自本轮实测）

| 误判 | 现象 | 纠正 |
|---|---|---|
| "入口 200 就是可用" | 中国政府网 `zhengce/zuixin/` 200 但正文 289 字、0 列表链接 | 必须看 L3/L4，JS 壳记 `adapter_needed` |
| "有正文就是提取成功" | Apple 文档 589 字其实是 "This page requires JavaScript." | 加完整度阈值 |
| "RSS 一定比 HTML 好" | 某 AI 媒体 RSS 已改为推广页（1 条链接 325 字） | 声明格式被证伪时按实测改写接入方式 |
| "JSON API 一定有结构" | HAL 默认只回 3 个字段 | 每源保存字段映射 |
| "403 说明源死了" | SEC/BLS 官方公开但出口被封 | 记 `blocked`/需凭据，不记 `dead` |
| "一次成功 = 长期稳定" | —— | 单次探测 `lts_stable` 恒 null |
