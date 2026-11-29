# 01 · 信息源验证方法学（Source Validation Methodology）

> 版本：v0.6.0 · 分支：`research/v0.6-source-engineering` · 基线：`dev/v0.5`
> 工具：`research/v0.6/source_engineering/src/se_v06/`（可运行代码，非伪代码）
> 适用：外部信息源接入前的程序化验证、Gemini 交付物批量校验、生产采集调度前的准入判定。

---

## 1. 目的与边界

本方法学要解决一个非常具体的问题：**在把一个信息源写进生产库之前，用可复现的程序化证据回答五个不同的问题，而不是一个笼统的"能不能采集"。**

必须分开回答的五个问题：

| 编号 | 问题 | 本方法学中的判定项 |
|---|---|---|
| Q1 | 这个网站的入口存在且可达吗？ | `official_entry_reachable` |
| Q2 | 我们要调用的那个采集端点本身返回数据吗？ | `endpoint_reachable` |
| Q3 | 我们能取到至少一条真实条目/文档吗？ | `sample_obtained` |
| Q4 | 取到的东西能被解析出可用字段与正文吗？ | `sample_parsed` |
| Q5 | 它明天、下周还在吗？ | `lts_stable`（**本方法学永远不判定**） |

**Q5 是本轮工程的硬性克制点。** v0.5 报告的一个重要教训是把"一次成功请求"写成了"来源可用"。本方法学规定：

- 单次探测的 `lts_stable` 字段恒为 `null`；
- 只有 ≥2 次跨日探测且结论一致，才允许在登记表里写 `stability` 维度分；
- 任何文档、CSV、交接材料都不得把 `sample_parsed=true` 表述为"长期稳定可用"。

**不在本方法学范围内**：付费墙绕过、登录态模拟、验证码破解、指纹伪装、对目标站点的并发压测。这些被明确禁止（见 §4）。

---

## 2. 五级判定模型（核心）

### 2.1 判定定义与实现位置

| 级别 | 字段 | 判据（实现处） | 不通过的典型含义 |
|---|---|---|---|
| L1 | `official_entry_reachable` | DNS 解析成功（`safety.resolve_host`）且所有解析地址均为公网 IP（`safety.is_public_ip`），且 HTTP 任意响应状态 < 500（`probe.probe_candidate`） | 域名已死、被墙、只在内网、DNS 劫持到内网 |
| L2 | `endpoint_reachable` | 采集端点返回 2xx 或 304 | 端点迁移（301→新址需人工确认）、401/403 鉴权、404 下线、429 限流 |
| L3 | `sample_obtained` | feed 解析出 ≥1 条目 / JSON 找到记录数组且元素 ≥1 / HTML 抓到 ≥1 条同域内容链接 / sitemap 解析出 ≥1 URL / PDF 可打开 / CSV ≥2 行 | 入口 2xx 但返回的是空壳、JS 壳、登录提示 |
| L4 | `sample_parsed` | 见 §6、§7 的分媒介判据 | 有条目但缺日期/缺正文/字段错位 |
| L5 | `lts_stable` | **恒为 `null`**；由多次探测的**外部**流程改写 | —— |

### 2.2 为什么必须分级

同一站点在五个级别上的表现常常完全分离，三个真实例子（来自本轮实测，见 `02_COLLECTION_BENCHMARK.md`）：

- 中国人民银行 `pbc.gov.cn`：L1 通过、L2 **被 robots.txt 明确禁止** → 结论是"不允许自动采集"，而不是"采集失败"；
- 部分政府站点：L2 通过（HTTP 200）但 L3/L4 失败 → 说明需要专门适配器，而不是"来源无效"；
- 美国 SEC EDGAR：L2/L3/L4 全部通过，但因要求自定义 User-Agent，必须在接入层强制带上联系方式，否则会被封。

一个数字（"成功率 72%"）无法支持任何工程决策；五级分布才能。

---

## 3. 工具架构

```
se_v06/
├── safety.py       SSRF 防护（协议/端口/DNS/网段/每跳复检）、robots.txt 合规判定
├── fetch.py        受控 HTTP 客户端：主机级最小间隔、并发上限、重试退避、
│                   重定向链记录、体积上限、ETag/If-Modified-Since、耗时与字节统计
├── detect.py       格式识别（magic bytes → MIME → 正文特征）、编码解码链（header→BOM→meta→
│                   charset-normalizer→utf-8-replace）、CJK/替换字符告警、鉴权要求识别
├── feeds.py        RSS2.0 / Atom / RDF 解析，条目级字段覆盖率统计，HTML 内 feed 发现
├── sitemap.py      urlset / sitemapindex 解析，robots 内 Sitemap 行发现
├── html_extract.py 正文提取适配器栈：trafilatura / readability / bs4 块密度 / CSS 选择器
│                   + 质量指纹（段落、导航词命中率、重复行率、链接密度、表格数）
├── pdf_extract.py  PyMuPDF 文本抽取、页数、加密标记、表格存在性、文本内日期线索
├── dates.py        发布时间八级瀑布（JSON-LD → meta → <time> → URL → htmldate → 正文正则）
│                   带置信度、来源标记与"未来日期/过旧日期"降级
├── fingerprint.py  精确哈希、simhash64、5-gram Jaccard；跨语言重复明确不处理
├── registry.py     六层身份 ID 生成、URL 规范化、镜像/转载候选发现、独立性计数、质量六维评分
├── probe.py        单源五级探测流水线（本文档的实现主体）
├── report.py       记录聚合 → 通过率/失败分布/耗时字节统计/CSV/Markdown
├── gemini_validate.py  Stage G：外部交付 JSON/CSV 的 schema、语义、重复、冲突、排序、增量校验
└── cli.py           probe / benchmark / summarize / validate 四个子命令
```

数据流：

```
candidate.json ──► probe.probe_candidate
                     │ 1 DNS + 公网校验
                     │ 2 robots.txt 判定 ──(disallow)──► 终止：policy_blocked
                     │ 3 端点 GET（限速/重试/重定向复检）
                     │ 4 detect.sniff_format
                     │ 5 分媒介解析（feed/json/xml/sitemap/html/pdf/csv）
                     │ 6 详情页样本（每源最多 1 篇）
                     ▼
                records/*.jsonl ──► report.summarize ──► 统计与 CSV
                     └───────────► registry_build ──► 07/08 交付物
```

**每个源最多 2 次 HTTP 请求**（端点 + 1 篇详情），加上 1 次 robots.txt。这是刻意的：验证阶段的目的是判定"能不能采"，不是"采多少"。

---

## 4. 安全与合规设计

### 4.1 SSRF 防护（`safety.py`）

| 检查 | 实现 | 拦截对象 |
|---|---|---|
| 协议白名单 | `ALLOWED_SCHEMES = (http, https)` | `file://`、`gopher://`、`dict://` |
| DNS 解析 | `resolve_host` 取全部 A/AAAA 记录 | NXDOMAIN、解析劫持 |
| 公网地址强制 | `is_public_ip` + 18 条保留网段表（含 `169.254.0.0/16` 云元数据、`100.64.0.0/10` CGNAT、`fc00::/7`、IPv4-mapped IPv6） | 内网探测、云元数据窃取 |
| 逐跳复检 | `fetch.get` 每次 3xx 都重新 `assert_safe_url` | 重定向绕过（`http://public/→http://127.0.0.1/`） |
| 体积上限 | `MAX_BODY_BYTES = 8 MiB`，流式截断并置 `truncated=true` | 内存耗尽、恶意大文件 |
| 超时 | `(connect=10s, read=30s)` | 慢速攻击挂死 worker |
| 重试 | 仅网络错误 / 429 / 5xx，最多 2 次，指数退避 1.5·2^(n-1)+jitter | 对错误码无意义重试 |

**已知缺口（必须在生产集成前补）**：DNS 校验与实际请求之间存在 TOCTOU 窗口（未把已校验 IP 钉在 socket 上）；无响应 Content-Type 白名单；无总时长上限（read timeout 是单次读，不是整体）。

### 4.2 robots.txt 合规（`safety.check_robots`）

- 每个源在抓取端点前先取 `robots.txt` 并解析；
- `disallow` → **终止探测**，记录 `policy_blocked=true`，状态置 `suspended`，理由写 `robots_disallow`；
- `crawl_delay` 大于默认最小间隔时**覆盖**限速参数；
- robots 不可达（5xx / 超时）→ 记为 `unavailable` 并继续，但在登记表 `legal.robots_status` 保留该事实；
- 4xx（除 429）按 RFC 9309 视为无限制。

本轮实测中至少一个真实来源（中国人民银行金融信息发布页）因此被拒绝，直接进入"只能人工/需授权"类别——这正是设计意图。

### 4.3 频率与并发

| 参数 | 默认 | 说明 |
|---|---|---|
| 主机最小间隔 | 2.0 s（硬下限 1.0 s） | 令牌桶 + 15% 抖动，避免多 worker 同刻对齐 |
| 全局并发 | 4（CLI 可调，实测用 6） | 不同主机并行，同主机由限速器串行化 |
| 单源请求数 | ≤2（+1 robots） | 验证阶段不做分页遍历 |
| 重试 | 2 次 | 只对瞬时错误 |

**明令禁止**：把 `benchmark` 命令指向同一个站点的大量 URL；把 `--min-interval` 设到 1.0 以下；对目标站点做并发扫描。规模测试必须用本地服务器（见 `05_SCHEDULER_AND_RESOURCE_BENCHMARK.md`）。

### 4.4 访问条款记录

登记表 `legal` 对象强制记录：`robots_status`、`terms_url`、`license` 枚举（`open_license` / `public_domain` / `gov_open_data` / `all_rights_reserved_metadata_only` / `requires_agreement` / `unknown`）、备注。付费墙与登录墙来源一律归入 `access_mode ∈ {institutional, manual, blocked}`，不得进入自动采集队列。

---

## 5. 内容类型与编码判定

### 5.1 格式识别优先级（`detect.sniff_format`）

1. **magic bytes**：`%PDF-`
2. **HTTP `Content-Type`**
3. **正文特征**：`<?xml`+root 标签名、首个非空字符 `{`/`[` 且可 `json.loads`、`<html`/`<!doctype html>`、CSV 样式（逗号/换行比、无 `<` 开头）
4. **可打印比例**：>0.92 → `text`，否则 `binary`

输出 11 类之一：`rss / atom / rdf / xml_other / json / html / pdf / csv / text / binary / empty`。**"声明格式"与"实测格式"永远分别记录**，不一致时生成 `kind_format_mismatch` 告警（Stage G 会升级为 error）。

### 5.2 编码判定链（`detect.decode_bytes`）

`header charset → BOM → HTML meta charset → charset-normalizer(chaos 评分) → utf-8 replace`

每一步都写入 `evidence`，并统计 CJK 字符数与替换字符（U+FFFD）比例；替换字符比例超阈值置 `text_warning`。这样"中文站点读出来是乱码"这类问题在记录里可归因，而不是靠肉眼。

实测到的真实案例：某中文来源的 `Content-Type` 声明为 `utf-8`，正文实为 GB18030 且含非法字节；仅看 header 会静默产生乱码文本，而在本方法学下会被 `text_warning` 与 `cjk_chars=0/N` 双证据捕获。

---

## 6. 结构化解析判据

| 媒介 | 解析器 | `sample_obtained` | `sample_parsed` | 记录的字段 |
|---|---|---|---|---|
| RSS/Atom/RDF | `feeds.parse_feed`（feedparser） | `entry_count ≥ 1` | 至少 1 条同时有 link，且有 published/updated **或** 正文 >300 字符 | `version`、`feed_title`、`entry_count`、`date_field_coverage{with_published,with_any_date,with_updated}`、`content_field_coverage{with_summary,with_content,with_link,with_guid,with_author}`、前 10 条条目明细 |
| JSON API | `probe._structural_json_scan` | 找到元素全为 dict 的数组且长度 ≥1 | 记录数组存在且 `title 覆盖率>0.5` 且（`date>0.3` 或 `url>0.5`） | 记录数组路径（如 `$.results`）、元素数、四个语义字段（title/date/url/id）的候选键名与覆盖率 |
| XML API | 同上 + sitemap 分支 | 解析出条目或 URL | 同 feed | `kind`、根标签 |
| Sitemap | `sitemap.parse_sitemap` | `url_count|child_count ≥ 1` | `url_count ≥ 1` | `kind=urlset|sitemapindex`、URL 数、`lastmod` 覆盖率、样例 URL |
| HTML | `probe._collect_links` + 三个提取适配器 | 同域内容链接 ≥1 或最佳正文 >0 | 列表页：链接 ≥3 且至少 1 条带日期，或最佳正文 ≥300 字符；详情页：最佳正文 ≥300 字符 | `discovered_feeds`、`list_link_count`、`list_links_sample`、`extract.{trafilatura,readability,bs4_heuristic}`、`date` |
| PDF | `pdf_extract.extract_pdf`（PyMuPDF） | 打开成功 | 文本 ≥300 字符 | `pages`、`chars`、`protected`、`has_tables`、`date_hint`、元数据（title/author/creationDate） |
| CSV / 开放数据 | 行/列扫描 | ≥2 行 | ≥2 行且列数 ≥2 | `rows_sampled`、`columns`、`header` |

**关键设计**：JSON 的解析判据不依赖 API 契约文档（多数来源没有稳定文档），而是**统计式**地判断"能不能自动发现记录数组和关键字段"。这条规则直接决定 Stage G 能否对 Gemini 交付的"JSON API"类来源做批量判定。

---

## 7. 正文与发布时间判据

### 7.1 正文（`html_extract.py`）

四个适配器同源竞争，输出统一的 `ExtractionResult`：

| 适配器 | 方法 | 适用 | 已知弱点 |
|---|---|---|---|
| `trafilatura` | 站点无关正文/元数据抽取，`favor_recall=True`、`include_tables=True` | 新闻、博客、政府公告、多数语种 | 极短正文可能被丢；对表格密集页可能截断 |
| `readability` | readability-lxml DOM 清洗 | 传统 CMS 文章页 | 中文站点有时把导航算作正文 |
| `bs4_heuristic` | 自研块密度打分（正文关键词加权 + 段落数加权） | 降级路径、结构规整页面 | 无模板先验，噪声容忍度一般 |
| `selector` | 站点级 CSS 选择器（人工维护） | 长期高价值、结构稳定站点 | 改版即失效，需监控 |

`MIN_USABLE_TEXT = 300` 字符是"可用"的下限判定，只用来说明"有没有正文"；正文质量的高低交给 `03_EXTRACTION_COMPARISON.md` 的完整性与噪声指标，而不是靠调低这个阈值。

### 7.2 发布时间（`dates.py`）

八级瀑布，逐级降置信度，`now` **永不**作为 `published`：

| 优先级 | 来源 | 典型置信度 | 说明 |
|---|---|---|---|
| 1 | JSON-LD `datePublished/dateCreated/uploadDate/datePosted` | 0.97 | 结构化最可信 |
| 2 | microdata/meta：`article:published_time` 等 17 个键 | 0.5–0.95 | 不同键权重不同 |
| 3 | `<time datetime>` | 0.80 | 首个 `<time>` |
| 4 | URL 日期 `/(20xx)(mm)(dd)` | 0.70 | 需年月日齐全 |
| 5 | htmldate 启发式 | 0.65 | 作为补充 |
| 6 | 正文顶部 4000 字正则 | 0.40 | 最后手段 |
| — | feed `published` / `updated` | 由 feed 提供 | `published_source` 显式标注用的是 `published` 还是 `updated`（**不得混用**） |

**合理性校验**：晚于采集时刻 +24h → `future_date`；早于 1995 年 → `implausibly_old`。非高置信候选被直接淘汰；高置信但越界者降权 50% 并保留告警。这是为了防止把"页面上的活动日期、版权年份、爬虫时间"当成发布时间——v0.5 的引文核验会被这类错误直接污染。

### 7.3 变化与重复检测（`fingerprint.py`）

- **精确重复**：规范化文本（NFKC + 去标点 + 折叠空白 + 小写）的 SHA-256；
- **近似重复**：64 位 simhash（5-gram blake2b），汉明距离 ≤6 **且** 5-gram Jaccard ≥0.55；
- **判定分级**：`exact` / `near_dup` / `similar_topic` / `distinct`；
- **变化检测**：`content_digest_for_change` 输出 `{chars, exact_hash, simhash}`，用于跨轮比对；
- **明确的边界**：跨语言翻译稿在 simhash 下**不相似**，这是刻意的——跨语言重复必须由来源身份（`source_group_id`）解决，不能指望文本指纹。这条边界写进 `04_SOURCE_IDENTITY_AND_GOVERNANCE.md`。

---

## 8. 记录格式（每条探测记录）

```jsonc
{
  "schema": "se_v06.probe/1", "tool_version": "0.6.0",
  "candidate_id": "...", "display_name": "...", "organization": "...", "publisher": "...",
  "country": "...", "domain_category": "...", "languages": ["zh"],
  "endpoint": "...", "endpoint_kind_expected": "rss",     // 设计预期
  "tested_at": "2026-11-29T09:06:15Z",                   // 测试时间（UTC）
  "levels": {"official_entry_reachable":true,"endpoint_reachable":true,
             "sample_obtained":true,"sample_parsed":true,"lts_stable":null},
  "dns":    {"host":"...","ok":true,"addresses":["1.2.3.4"],"elapsed_ms":15},
  "robots": {"status":"allowed","robots_url":"...","robots_status_code":200,"crawl_delay":null},
  "request":{"status":200,"final_url":"...","redirect_chain":[],"content_type":"...",
             "elapsed_ms":171,"bytes_received":892,"etag":"...","last_modified":null,
             "truncated":false,"attempts":1},
  "detect": {"format":"rss","mime":"application/rss+xml","encoding":"utf_8","evidence":[...]},
  "parse":  {"kind":"feed","entry_count":40,"date_field_coverage":{...}, "items":[...]},
  "detail": {"url":"...","text_chars":1843,"date":{"date":"2026-11-27T...","source":"jsonld"},
             "extract":{"trafilatura":{...},"readability":{...},"bs4_heuristic":{...}}},
  "failure": {"stage":"http","reason":"HTTP 403","detail":"Forbidden"},
  "capability_score": 100, "capability_class": "direct",
  "recommended_strategy": "...",
  "reproducible": "python -m se_v06.cli probe --url ... --kind rss"
}
```

`capability_class` 由四级判定加权得出（L1 20 / L2 25 / L3 20 / L4 35）：

| 分值 | 分类 | 含义 |
|---|---|---|
| ≥90 | `direct` | 可直接采集 |
| 60–89 | `adapter_needed` | 需要专门适配器（选择器/分页/鉴权映射） |
| 20–59 | `limited` | 只能部分采集或需人工 |
| <20 | `manual_only` | 只能人工 |

---

## 9. 指标定义（报告口径，避免歧义）

| 指标 | 定义 |
|---|---|
| 入口可达率 | `official_entry_reachable=true` 的源数 / 测试源数 |
| 端点可用率 | `endpoint_reachable=true` 的源数 / 测试源数 |
| 样本获取率 | `sample_obtained=true` 的源数 / 测试源数 |
| **样本解析率** | `sample_parsed=true` 的源数 / 测试源数（**这是唯一可以对外引用的"可用率"**） |
| 发布时间可得率 | 详情页样本中 `detail.date.date != null` 的比例 |
| 正文可得率 | 详情页样本中 `max(适配器正文长度) ≥ 300` 的比例 |
| 字段完整度 | feed：`date_field_coverage.with_any_date`；JSON：title/date/url 覆盖率均值 |
| 请求耗时 | `request.elapsed_ms`（中位数与 P90，不报平均值——分布长尾） |
| 数据量 | `request.bytes_received` 中位数与总量 |

统计实现：`report.summarize`，产物 `records/*_summary.json`。

---

## 10. 复现方法

```powershell
$env:PYTHONPATH = "E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
$py = "E:\Work\search\_work\venvs\v06\Scripts\python.exe"

# 单源探测（输出完整记录到 stdout）
& $py -m se_v06.cli probe --url https://rss.arxiv.org/rss/cs.AI --kind rss

# 批量（默认 2s/主机、并发 4、每源最多 1 篇详情）
& $py -m se_v06.cli benchmark --registry sources/candidates_v06.json `
        --out records/bench_run1.jsonl --concurrency 6 --min-interval 2.0

# 聚合
& $py -m se_v06.cli summarize --records records/bench_run1.jsonl `
        --out-json records/bench_run1_summary.json `
        --out-csv  records/bench_run1.csv
```

每条记录自带 `reproducible` 字段，可直接复制执行；环境、版本、时间戳均落盘。

---

## 11. 本方法学的已知局限

1. **单次探测 ≠ 长期可用**：`lts_stable` 恒为 `null`，所有"稳定性"结论必须另有跨日证据。
2. **每源只取 1 篇详情**：详情页样本可能恰好是不典型页面；正文提取率因此有抽样误差。
3. **DNS TOCTOU 未消除**：校验与连接之间仍有替换窗口（生产应改为 socket 级 IP 钉扎）。
4. **无 JS 渲染的默认路径**：`probe` 用静态 HTML 判定；对 JS 渲染站点会给出 `limited`，真正的渲染验证在 Stage D 单独做（Playwright，本地受控）。
5. **未覆盖站点地图遍历与分页**：只判定入口，不判定"能否穷尽历史"。
6. **鉴权识别是启发式**：`detect_api_auth_requirement` 依据状态码 + 响应关键词，可能误判（例如公开 API 返回带 "unauthorized" 字样的错误示例文本）。
7. **robots.txt 不是法律意见**：条款与许可由 `legal` 字段人工记录，机器只保证"不违反 robots 声明"。
