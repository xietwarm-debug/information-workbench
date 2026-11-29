# 02 · 真实采集能力基准（Collection Benchmark）

> 测试时间：2026-11-29（UTC 09:12–09:18）
> 工具：`research/v0.6/source_engineering/src/se_v06/`（v0.6.0）
> 数据：`records/bench_run3.jsonl`（141 条逐源记录）· 汇总 `records/bench_run3_summary.json` · 明细表 `records/bench_run3.csv`
> 复现：`python -m se_v06.cli benchmark --registry sources/candidates_v06.json --out records/bench_run3.jsonl --concurrency 6 --min-interval 2.0`

---

## 1. 结论先行（六条）

1. **141 个官方入口中，75 个（53.19%）能一次性取到并解析出可用样本**；96 个（68.09%）至少取到了条目。
2. **Feed 路线（RSS/Atom）是唯一稳定超过 70% 的路线**：rss 30/41=73.17%，atom 3/4=75.00%。
3. **JSON API 的解析率只有 18/47=38.30%**，失败几乎全部不是"取不到"，而是"取到了但字段结构需要映射"（HAL 默认只返 3 个字段、World Bank 返回数组的数组、OpenAPIRE 标题嵌在 metadata 里）。
4. **14 个源返回 403、4 个 412、4 个被 robots.txt 禁止**——这是"网络出口被识别为自动化流量"与"合规禁止"两类不同问题，处置方式完全不同（前者需注册 UA/申请配额，后者只能人工或授权）。
5. **"声明接入方式"被实测证伪的有 13 个**（声明 rss/json/sitemap 实为 HTML 页面或另一种 XML），登记表已按实测改写（`07_*.json` 的 `notes` 里标「接入方式按实测修正」），否则生产适配器会一直报解析失败。
6. **没有任何一条记录可以称"长期稳定"**：本轮为单次探测，`lts_stable` 全部为 `null`。

---

## 2. 样本构成

| 维度 | 分布 |
|---|---|
| 总数 | 141 个官方入口（无一为聚合站/转载站） |
| 国家/地区 | US 69 · CN 28 · UK 16 · CH 8 · DE 5 · FR 4 · BE 2 · HK 2 · SE/GR/LU/IN/AE/DK/NL 各 1 |
| 语言 | en 113 · zh 30 · de 2 · fr 1 |
| 领域 | 科研 29 · 政府政策 19 · 宏观 18 · AI/计算 17 · 能源环境 14 · 医疗 12 · 上市披露 10 · 工程制造 8 · 招聘 8 · 社会人口 6 |
| 设计接入方式 | json_api 47 · rss 41 · html_list 34 · atom 4 · js_render 4 · manual_only 3 · calendar 2 · email 2 · pdf_doc 2 · sitemap 1 · xml_api 1 |

覆盖任务书要求的全部机制：RSS、Atom、JSON API、XML API、开放数据、HTML 列表页、HTML 详情页、PDF、Sitemap、JS 渲染页面、发布日历、官方邮件订阅。

---

## 3. 五级判定总览（141 源）

| 级别 | 通过 | 比例 | 含义 |
|---|---|---|---|
| L1 官方入口可达 | 133 | 94.33% | DNS 可解析 + HTTP <500 |
| L2 采集端点可达 | 105 | 74.47% | 端点返回 2xx/304 |
| L3 样本获取 | 96 | 68.09% | 至少 1 条条目/链接/文档 |
| L4 样本可解析 | **75** | **53.19%** | 正文或结构化字段达到可用阈值 |
| L5 长期稳定 | — | — | **单次探测不判定，恒为 null** |

能力分级（由四级加权得出）：

| 分类 | 数量 | 含义 |
|---|---|---|
| `direct` 可直接采集 | 71 | 五级基本走通，按标准适配器接入 |
| `adapter_needed` 需专门适配器 | 25 | 入口通，但需字段映射/分页/鉴权/父子路径 |
| `limited` 受限 | 37 | 只能部分采集（403/412/空壳/JS 壳） |
| `manual_only` 只能人工 | 8 | robots 禁止 / 协议禁止 / 端点失效 |

---

## 4. 按接入方式

| 接入方式 | 源数 | L4 通过 | 解析率 | 主要障碍 |
|---|---|---|---|---|
| rss | 41 | 30 | **73.17%** | 少数站点 403/404/停更（BLS、BMJ、Meta） |
| atom | 4 | 3 | 75.00% | 1 个 404（GOV.UK 旧路径） |
| xml_api | 1 | 1 | 100% | —（arXiv API） |
| sitemap | 1 | 1 | 100% | sitemapindex 需再取一层 |
| json_api | 47 | 18 | **38.30%** | 字段名非标准/嵌套/需显式字段参数/数组套数组 |
| html_list | 34 | 17 | 50.00% | 列表无日期、JS 注入、412 反爬 |
| js_render | 4 | 2 | 50.00% | 静态 HTML 里没有正文条目（上交所/深交所列表需 JS） |
| pdf_doc | 2 | 1 | 50.00% | EUR-Lex 返回 202 空体（需异步/验证） |
| calendar | 2 | 0 | 0% | 发布日历是表格页，需专门解析（日期+指标名） |
| email | 2 | 0 | 0% | 订阅页仅表单，无内容（本质不可程序化） |
| manual_only | 3 | 2 | — | 有网页但协议禁止自动化（仅记录可达性） |

**读数方式**：feed 路线的"可用率"约为 HTML 路线的 1.5 倍、JSON 路线的 1.9 倍。这不是"哪个技术更好"，而是"对方是否愿意给你结构化数据"。因此**接入决策的第一原则是：优先找官方 feed/API，找不到才上 HTML，绝不为了统一而把 feed 降级成 HTML 抓取**。

---

## 5. 按领域

| 领域 | 源数 | L3 | L4 | 解析率 | 观察 |
|---|---|---|---|---|---|
| AI 与计算 | 17 | 14 | 12 | 70.59% | 公司博客仍普遍提供 RSS，最易接入 |
| 政府政策 | 19 | 14 | 13 | 68.42% | 中英文政府站差异极大（见 §6.3） |
| 能源环境 | 14 | 10 | 9 | 64.29% | feed + 数据站混合，可用性好 |
| 科研论文 | 29 | 25 | 17 | 58.62% | 取得到，但一半需要字段映射（索引库） |
| 工程制造 | 8 | 4 | 4 | 50.00% | 协会站多为 HTML 且无日期 |
| 招聘需求 | 8 | 4 | 4 | 50.00% | 招聘板 API 好用，官方站多被 robots/ToS 限制 |
| 宏观经济 | 18 | 8 | 7 | 38.89% | 官方统计 API 多需 key 或 SDMX 参数（详见 §6.2） |
| 医疗健康 | 12 | 7 | 4 | 33.33% | 中国监管站 412、WHO API TLS 失败 |
| 社会人口 | 6 | 6 | 2 | 33.33% | 取到的是"元数据/指标目录"，不是"条目" |
| 上市披露 | 10 | 4 | 3 | 30.00% | SEC 403、巨潮/交易所需 JS 或内部接口 |

---

## 6. 失败归因（逐条）

### 6.1 分布

| 失败阶段 | 数量 | 典型原因 |
|---|---|---|
| parse（取到但字段/正文不足） | 25 | JSON 字段需映射；列表页无日期；正文 <300 字符 |
| http 403 | 14 | 出口 IP 被识别为自动化流量 |
| discovery（2xx 但无条目） | 9 | 空 feed（周末 arXiv）、JS 壳、返回目录页 |
| http 404 | 8 | 入口已迁移/下线 |
| policy（robots 禁止） | 4 | robots.txt 明确 Disallow |
| http 412 | 4 | 反爬（要求特定 cookie/JS 校验） |
| http 500 / 406 / 401 / 999 / TLS | 6 | 上游故障、UA 协商、需 key、反爬码、TLS 握手失败 |

### 6.2 JSON API 的 20 个 parse 失败（最值得投入的一类）

**它们不是"源不可用"，而是"契约未知"**。三类典型：

- **默认不返回关键字段**：HAL（`api.archives-ouvertes.fr`）默认只回 `docid/label_s/uri_s`，必须显式 `fl=title_s,producedDate_s`；实测 `title` 覆盖率 0.0。
- **记录数组位置非常规**：OpenAIRE 在 `$.response.results.result`，标题在 `metadata.title` 下嵌套；World Bank 返回 `[meta, [rows]]` 的数组套数组，每行只有 `date/value`，标题在另一个指标端点。
- **语义字段命名不同**：Dryad 用 `title`+`lastModificationDate`（有标题无 URL）、NCBI E-utilities 只回 ID 列表（正文需二次 efetch）、OpenFDA/ClinicalTrials 都需指定 `fields` 参数。

**处置**：为每个 JSON 源保存一条"字段映射配置"（`adapter.config = {record_path, title_field, date_field, url_field, id_field, pagination}`），由适配器通用渲染。这 20 个源里，多数可在一轮映射后转为 `direct`（本报告不做预测性断言，只给出方法与配置位）。

### 6.3 中文政府站：三种完全不同的失败形态

| 站点 | 结果 | 根因 | 处置 |
|---|---|---|---|
| 国家统计局 `stats.gov.cn/sj/zxfb/` | L4 通过 | 静态 HTML，列表链接 URL 内含 `202611/t20261127_xxx` | 紧凑日期正则已支持 |
| 工信部/财政部/发改委/科技部 | L4 通过 | 静态列表 + 日期在链接文本 | 选择器 + 日期解析 |
| 中国政府网 `gov.cn/zhengce/zuixin/` | L4 失败 | 2xx 但正文 289 字符、无列表链接 → **JS 渲染** | 需 Playwright 或找官方接口 |
| 卫健委/药监局/海关/信通院 | **412** | 反爬（要求 JS 校验/cookie） | 不得绕过；转人工或申请授权 |
| 人民银行 | **robots 禁止** | robots.txt Disallow | **不采集**，仅人工 |

同一"政府政策"领域内部可用率从 0% 到 100%，说明**按领域估可用率是错的，必须按站点实测**。

### 6.4 403 名单（14 个）——这是出口信誉问题，不是代码问题

`bls_latest_rss`、`bls_release_calendar`、`chinaxiv_html`、`eia_api_v2_nokey`、`gov_cn_policyku_html`、`iea_news_rss`、`irena_news_html`、`iso_news_html`、`oecd_newsletter_email`、`pib_india_rss`、`sec_current_8k_atom`、`sec_daily_index_html`、`sec_submissions_api`、`sec_fulltext_search_api`。

已按 SEC 官方要求补了带联系方式的 User-Agent 仍返回 403 → 说明是**出口 IP 级封禁**，不是 UA 缺失。这类源的正确结论是："入口真实存在且公开，但当前出口无法自动访问；需申请配额/换出口/或转人工。"

### 6.5 robots 禁止（4 个）

`pbc_html`（中国人民银行）、`mofcom_html`（商务部）、`usajobs_api`、`hn_topstories_api`（Firebase 域名 robots）。

工具在探测阶段即终止，记录 `policy_blocked=true`，并进入登记表 `excluded[]`（`robots_disallow`）。**本轮没有对它们发起任何内容抓取。**

---

## 7. 详情页样本与发布时间

- 发起详情页请求的源：**58 个**（每源最多 1 篇，共 70 次请求尝试，含重试）；
- 其中请求成功：50 个；取到 **正文 ≥300 字符：46/58 = 79.3%**；
- 正文 ≥1000 字符：42 个；正文中位数 3,366 字符；
- **取得原始发布时间：39/58 = 67.2%**；若只在"正文可用"的 46 个源里看，是 **39/46 = 84.8%**
  （JSON-LD 为主力，其次 meta、`<time>`、URL 日期）。

> 口径提醒（审计后更正）：初版写"49 个触发 / 46/49 = 93.9% / 39/49 = 79.6%"，
> 把"发起请求数"与"成功数"混用了。正确口径是 **发起 58、正文可用 46、有日期 39**。

对比 v0.5 的"抽样网页有效正文提取率 55.56%"（口径见 `03_EXTRACTION_COMPARISON.md` §2：那是 18 个查询各取 1 个 URL、仅判 `chars≥200` 的 fetch 探针，非提取器成功率），本轮在**官方入口来源**上的正文可得率 79.3%（46/58），但两者**分母与判据都不同，不可直接比较**。可以比较的只有同一语料上的对照实验，见 03。

---

## 8. 性能与流量（真实测量）

| 指标 | 值 |
|---|---|
| 端点请求尝试 | 171 次（141 个端点 + 30 次重试） |
| 详情页请求尝试 | 70 次（58 个目标 + 12 次重试） |
| 请求尝试合计 | **241 次**（其中 238 次拿到响应，3 次传输失败） |
| robots.txt 探测 | 137 次（`get_text_probe`，不计入上述统计） |
| 端点响应体合计 | 42.6 MB（44,711,498 B） |
| 详情响应体合计 | 8.5 MB（8,867,315 B） |
| 总下载量 | **51.1 MB**（工具内部计数器报 53.3 MB，差异来自错误响应体与截断前的多余字节） |
| 发生重定向的源 | 18 个（全部逐跳复检 SSRF） |
| 重试次数 | 9 次（仅 429/5xx/网络错误） |

**工程含义**：200 个源按 1 小时轮询、每源 2 请求估算，日请求 ≈ 9,600 次、日流量 ≈ 300–600 MB（按 15–30 KB/请求 + 偶发大响应）。这是可控量级；真正的约束是**慢站**（P90 2s、最大 21s）——调度器必须支持并发与超时隔离，不能用串行轮询。

---

## 9. 工具迭代记录（run1 → run3，为什么数字变了）

| 版本 | 变更 | L4 结果 | 说明 |
|---|---|---|---|
| run1 | 初版 | 72/141 = 51.06% | 存在 5 个已确认的工具缺陷 |
| run2 | 修 BOM/XML 识别；JSON 记录数组排序改为"语义字段优先、浅层优先"；支持单对象端点；紧凑日期（`20261127`）；列表页判据收紧；8→16 MiB 上限 | 76/141 = 53.90% | 修复后 **提高** 的主因是 JSON 与中文政府站被正确识别 |
| run3 | 排除"详情目标=入口自身"的自引用升级；sitemapindex 计为可解析；声明格式与实测严重不符时封顶能力分 | **75/141 = 53.19%** | 比 run2 **净减 1**：逐源对比是 **2 个由通过转不通过**（`jiqizhixin_rss` 自引用不再升级、`nasa_apod_api` 上游 500）+ **1 个反向**（`govuk_sitemap` 因 sitemapindex 判据修正而通过） |

**重要**：run2→run3 的净变化是 −1，但**不是单调收紧**——明细见上表括号（2 降 1 升）。三轮原始记录全部保留（`records/bench_run{1,2,3}.jsonl`），可逐条对比。

**同样重要的是**：修复中有 1 处发生在**我自己的工具**上（`sniff_format` 未跳过 UTF-8 BOM，导致美联储备份 feed 被判为 `text`）。这说明"用一个工具去评估 141 个源"时，工具缺陷会系统性压低结果；因此本报告保留迭代轨迹，而不是只给一个漂亮数字。

---

## 10. 三类结论与清单

### 10.1 可以直接采集（71 个，节选按领域）

- 科研：`crossref_api`、`openalex_api`、`biorxiv_api`、`medrxiv_api`、`zenodo_api`、`figshare_api`、`dataverse_harvard_api`、`arxiv_api_xml`、`arxiv_pdf_sample`、`nature_rss`、`science_rss`、`pnas_rss`、`cell_current_rss`、`nejm_current_rss`、`lancet_current_rss`
- AI：`openai_news_rss`、`deepmind_blog_rss`、`google_ai_blog_rss`、`msr_blog_rss`、`nvidia_blog_rss`、`hf_blog_rss`、`ieee_spectrum_rss`、`github_repo_search_api`、`github_releases_atom`、`stackexchange_so_api`、`hn_hiring_algolia`
- 宏观：`fed_press_all_rss`、`fed_press_monetary_rss`、`ecb_press_rss`、`fred_releases_rss`
- 政府：`federalregister_api`、`govuk_search_api`、`govuk_announcements_atom`、`govuk_sitemap`、`ec_presscorner_rss`、`un_news_rss`、`wto_news_rss`、`info_gov_hk_html`、`stats_gov_cn_html`、`miit_html`、`mof_cn_html`、`ndrc_html`、`most_html`、`mee_html`、`safe_cn_html`、`csrc_html`、`cae_cn_html`
- 能源：`eia_press_rss`、`ipcc_feed`、`epa_news_html`、`eea_newsroom`、`noaa_ncei_news`、`ember_insights_html`、`carbonbrief_rss`
- 医疗：`who_news_rss`、`cdc_newsroom_rss`、`fda_press_rss`、`nhs_england_feed`
- 招聘：`greenhouse_anthropic`、`remotive_api`、`arbeitnow_api`
- 社会：`pew_research_feed`、`ourworldindata_atom`
- 披露：`sse_announcement`、`szse_announcement`（静态列表可用，但**明细页仍需 JS**，见 03）

### 10.2 需要专门适配器（25 个）

`hal_api`、`openaire_api`、`worldbank_api_json`、`imf_datamapper_api`… 等 JSON 契约类；`pubmed_esearch`（两步 efetch）、`clinicaltrials_v2_api`/`openfda_api`（需 fields）、`dblp_api`/`doaj_api`/`europepmc_api`/`dryad_api`/`un_population_api`/`unhcr_api`/`us_census_api`/`ons_api_json`（字段映射）、`gov_cn_policy_html`（JS 渲染）、`hkexnews_index`（JS + 内部接口）、`copernicus_cds_api`（重定向到登录页）、`paperswithcode_api`（已改版为 HTML）、`jiqizhixin_rss`（RSS 已下线为推广页）、`nea_html`/`federalregister_rss`/`hf_daily_papers_api`/`openreview_api`/`semanticscholar_api`（限流/结构）。

### 10.3 只能人工（8 个）

| 源 | 原因 | 处置 |
|---|---|---|
| `pbc_html` 人民银行 | robots Disallow | 人工浏览；如需授权走官方渠道 |
| `mofcom_html` 商务部 | robots Disallow | 同上 |
| `usajobs_api` | robots Disallow | 申请官方 API key 后重新评估 |
| `hn_topstories_api` | Firebase robots Disallow | 改用官方 Algolia 接口（`hn_hiring_algolia` 已验证可用） |
| `linkedin_jobs_manual` | 用户协议禁止抓取 | 仅人工检索 |
| `cnki_manual` | 订阅制，禁止批量下载 | 机构授权人工检索 |
| `wind_manual` | 商业终端，无公开 API | 仅终端内使用 |
| `who_gho_api` / `nasa_apod_api` | TLS 失败 / 上游 500（本轮） | 换网络或重试后复评（**不判定为永久失效**） |

---

## 11. 复现与验证

```powershell
$env:PYTHONPATH = "E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
$py = "E:\Work\search\_work\venvs\v06\Scripts\python.exe"
& $py -m se_v06.cli benchmark --registry sources/candidates_v06.json `
      --out records/bench_repro.jsonl --concurrency 6 --min-interval 2.0
& $py -m se_v06.cli summarize --records records/bench_repro.jsonl `
      --out-json records/bench_repro_summary.json --out-csv records/bench_repro.csv
```

任何一条记录都可单独复测：

```powershell
& $py -m se_v06.cli probe --url https://rss.arxiv.org/rss/cs.AI --kind rss
```

每条记录内含 `tested_at`、`request.status`、`redirect_chain`、`detect.format`、`parse`（含条目级字段覆盖率）、`detail`（正文长度与日期来源）、`failure`、`recommended_strategy` 与 `reproducible` 命令。

---

## 12. 局限（读数时必须一起看）

1. **单次探测**：无跨日重复，不能断言稳定性；`lts_stable` 全为 null。
2. **每源仅 1 篇详情**：正文与日期指标有抽样误差；`detail_date_available` 的分母是"发起详情请求的 58 个源"，不是 141。
3. **周末效应**：arXiv 等按工作日发布的源在测试日（周日 UTC）为空 feed，被计入 `discovery` 失败——这是**真实行为**，但会随时间变化。
4. **出口网络相关性**：14 个 403 与 1 个 TLS 失败是本机出口的表现，换出口可能完全不同；不得据此判定源"不可用"。
5. **无需 key 的探测不等价于"可生产使用"**：多个 API 在无 key 下限流（Semantic Scholar 429），生产必须注册。
6. **未测"能否穷尽历史"**：只判定入口与最近样本，未测分页深度、回溯窗口、sitemap 全量遍历成本。
7. **`direct` 分类不含长期运维成本**：它只说明"本次可解析"，不含维护选择器的工时估计（见 09）。
