# Stage A：现有信源系统审计报告（v0.6 信源工程前置基线）

- 仓库：`E:\Work\search\information-workbench`，分支 `research/v0.6-source-engineering`
- 文档定位：v0.6「信源工程」的 Stage A 交付物，是 Stage B–G 与 Antigravity 集成的**输入基线**
- 性质：**只读审计**。本轮**未修改任何生产代码**，唯一产出为本文件
- 上游材料：`research/v0.6/source_engineering/_notes/audit_A1_collectors_model.md`（下称 **A1**）、`audit_A2_extraction_quality.md`（**A2**）、`audit_A3_scheduler_signals_identity.md`（**A3**）
- 引用约定：`path:line` 均指 `backend/app` 下的源码行（除另注明）；「审计笔记 A1/A2/A3 §X」指上游笔记章节；「实测」= 对 `data/runtime/workbench.db` 的只读查询值；「算术推演」= 由源码常量代入公式得出，非运行测量；「未确认」= 代码或证据不能给定结论

---

## 1. 摘要（TL;DR）

1. **直接结论：按当前架构，系统不能承载 200 个活跃信息源。** 不是"性能偏慢"，而是调度供给、身份判定、可观测性三处硬约束同时触顶。
2. 供给上限：`limit = 12`（`scheduler/runner.py:103-104`）× 5 分钟 tick（`runner.py:330`）= **3,456 次采集/天**；200 源平摊即 **17.3 次/源/天**，等效最短平均间隔 **≈83.3 分钟**。任何平均配置频率小于 84 分钟的 200 源集合，需求必然超过供给（算术推演）。
3. 分配方式会放大供给不足：到期集合以 `sorted(ep_id)` 字典序返回（`services/collector_runner.py:376`），`Subscription.priority`（`models.py:175`）在调度路径**零引用**，超载时高位 `ep_id` 的源长期饥饿。
4. 失败处置不可用：`retry_backoff_seconds` 是死配置（`internal/schema.py:38`，全仓仅此 1 处）；唯一机制是连续 5 次失败**永久停用订阅**（`collector_runner.py:84-91`），无半开探测、无恢复路径、无告警队列。
5. 状态可观测性失真：`RESTRICTED` / `AUTH_ERROR` 在代码中**不可达**（`collector_runner.py:43-47` vs `collectors/html_list.py:35-41,105`），被封/需登录的源一律显示为 `NETWORK_ERROR`，再叠加自动停用 ⇒ **源静默消失**。
6. 身份模型存在结构性错误：`pub_id = sha1(domain)`（`research/sources.py:557`），`PublisherAlias`（`models.py:423-431`）与 `Publisher.second_domains`（`models.py:43`）**均未参与身份判定**；订阅采集**不写** `source_identity`（`collector_runner.py:248-265`）。
7. 后果：`independent_source_count >= 2` 与 `publisher_entropy >= 0.45`（`signals/detector.py:587`）在镜像/多域名场景被**算术击穿**（2 渠道即 `ln2=0.693`），v0.5 的"独立信源"结论不成立。
8. `AID:` 兜底（`detector.py:464`）使 `reprint_filtered` 恒为 0，`s_low_noise` 白送最高 10 分（权重 0.10，`signals/scoring.py:79,141`）。
9. 采集广度不足：无 sitemap、无 PDF 采集路径（`pdf_bytes` 仅存在于 `processing/extract.py` 内部）、无 JS 渲染、无 robots.txt（`backend/app` 全量 grep 0 命中）。
10. 结论口径：**采集层只可"有限复用"，身份层与调度层必须重构**；v0.6 不应在现有 `collector_runner` 上做增量调参，须替换为"组织级身份 + 队列化调度 + 可观测失败语义"的新层。

---

## 2. 审计范围与方法

### 2.1 涉及模块与代码规模（逐文件行数，统计于 **dev/v0.5 基线提交 e3001c6**）

| 分组 | 文件 | 行数 |
|---|---|---|
| 采集器 | `collectors/{base,http,rss,html_list,api_adapters}.py` | 52 / 168 / 111 / 154 / 457 = **942** |
| 采集运行器 | `services/collector_runner.py`、`services/settings_service.py` | 376 / 117 = **493** |
| 处理层 | `processing/{dedup,text,extract,rules}.py` | 94 / 688 / 410 / 45 = **1,237** |
| 核心模型与配置 | `models.py`、`config.py`、`db.py`、`main.py` | 510 / 135 / 83 / 106 = **834** |
| 内部工具 | `internal/{import_sources,schema}.py` | 306 / 173 = **479** |
| API 层 | `api/{sources,workspace}.py` | 355 / 414 = **769** |
| 调度 | `scheduler/runner.py` | **405** |
| 事件层 | `events/{source_identity,cluster,dossier,matching}.py` | 446 / 861 / 409 / 720 = **2,436** |
| 弱信号层 | `signals/{detector,scoring,falsifier,service}.py` | 890 / 215 / 414 / 547 = **2,066** |
| 研究层 | `research/{date_extractor,quote_verifier,sources,providers,budget,tasks,ingest,pipeline,loop}.py` | 659 / 584 / 743 / 2,560 / 400 / 460 / 293 / 1,444 / 671 = **7,814** |
| 质量层 | `quality/{lang,time_model,numcheck,value,assess_service}.py` | 106 / 99 / 144 / 720 / 257 = **1,326** |
| **合计** | **42 个文件** | **18,801 行** |

> 口径提醒（审计后补充）：上表统计的是 **v0.5 基线**。v0.6 在同一批文件里追加了代码
> （`config.py` +19 行、`models.py` +3、`internal/schema.py` +58、`scheduler/runner.py` +52 等），
> 因此**当前工作树**上同一批 42 个文件为 **19,265 行（+464）**；审计结论本身只针对 v0.5 基线，不受影响。

### 2.2 审计方式

1. **源码逐行阅读**：上表 42 个文件由三路审计（A1/A2/A3）分工全文通读，不抽样。
2. **交叉检索**：`grep` 计数用于证明"某机制不存在"（`robots`、`sitemap`、`playwright|selenium`、`imaplib`、`retry_backoff_seconds`、`pdf_bytes` 调用点、`content_selector` 覆盖率）。本轮对 `retry_backoff_seconds`（仅 `internal/schema.py:38`）、`robots`（0 命中）、`pdf_bytes`（仅 `processing/extract.py` 内 5 处）三处做了复检，与笔记一致。
3. **运行库只读抽样**：`data/runtime/workbench.db` 以 `mode=ro` 打开，仅做 `SELECT`/计数（A1 实测基线、A2 §11 快照）。**未做任何写入**。
4. **文档与代码对账**：把 `docs/v0.5/*`、`docs/v0.4/*`、`docs/v0.2.1/*` 中的量化声明逐条回落到代码常量，凡不一致处单列（A3 §4.6/§5.6、A2 §2.2）。
5. **复现性**：`55.56% (10/18)` 已由原始证据 `evidence/v0.5/search_benchmark_36q_after.json` 的 `fetch_probe` 复算（A2 §2.1），非引述。

### 2.3 实测基线（只读，A1 实测 + A2 §11）

| 指标 | 值 |
|---|---|
| `subscriptions` / 启用 | 75 / **71**（**启用**部分按端点类型：rss 60、listing 6、api 5；全量 75 条为 rss 64 / listing 6 / api 5） |
| `endpoint` 总数 | 2,985（`NOT_VERIFIED` 2,908） |
| `articles` | 2,571（`published_at IS NULL` 361 = **14.0%**；`duplicate_of` 75；`relation_group` 6） |
| `extraction_status` | ok 1,447 / partial 777 / failed 347 ⇒ **56.28%** |
| `collection_jobs.error_type` | `ADAPTER` 4 / `HTTP` 3 / `DNS` 2 / `INTERNAL` 2 / `PARSE` 2 / `NETWORK` 1；另有 `PAUSED`(SKIPPED) 10 |
| `endpoint.collection_state` | `NOT_VERIFIED` 2,908 / `OK` 45 / `EMPTY` 25 / `NETWORK_ERROR` 4 / `ADAPTER_NEEDED` 2 / `PARSE_ERROR` 1（**无 `RESTRICTED`、无 `AUTH_ERROR`**） |
| `published_at_source` | `NULL` 2,298 / `UNKNOWN` 272 / `API_METADATA` 1 |
| `published_precision` | `UNKNOWN` 2,570 / `DAY` 1 |
| `original_language` | `en` 2,065 / `UNKNOWN` 238 / `fr` 75 / `ja` 66 / `zh` 49 / `es` 45 … |
| `config/adapters/*.yaml` | 6 个，含 `content_selector` 的 **0 个**（本轮复检确认） |
| `backend/tests` | 144 个 `test_` 函数，`import processing.extract` 的 **0 个** |

### 2.4 什么没有审（范围外）

- **未做运行期压测/负载测试**：本审计**没有**启动采集、没有计时、没有并发实验。所有规模结论均为"源码常量 + 算术推演"。
- 未审：`events/embedding.py` 语义召回（200 源下的内存/耗时）、前端 `frontend/`、`analysis/` 全量 AI 流水线（仅取用 `governor.py` 的熔断参数作对照）、`search/fts_service.py` 内部实现（仅取调用参数）、`config/adapters/*.yaml` 内选择器质量。
- 未复核：A3 §11 列出的连库项（15 条信号分布、最低熵 0.4506、1,410 个事件回填率）——`未复核`。
- `research/v0.6/source_engineering/` 下新栈（`se_v06`）只做**能力存在性**确认（A2 §9.2 第 6 条），未做代码级审计。

---

## 3. 现状架构图

### 3.1 数据流（mermaid，标注关键文件）

```mermaid
flowchart TD
  SCH["APScheduler BackgroundScheduler<br/>scheduler/runner.py:328-359<br/>collect_due 每 5 分钟, limit=12 (:103)"] --> DUE["due_subscriptions()<br/>collector_runner.py:359-376<br/>enabled only + max(5,freq) + sorted(ep_id)"]
  DUE --> RM["run_many()<br/>collector_runner.py:341-356<br/>ThreadPool max_workers=4"]
  RM --> RO["run_one()<br/>collector_runner.py:120-141"]
  RO --> COL{"resolve_collector<br/>:54-66"}
  COL -->|rss| RSS["collectors/rss.py:53-111<br/>feedparser, max_items=60"]
  COL -->|html| HTM["collectors/html_list.py:71-154<br/>item_selector 必填, BLOCK_MARKERS"]
  COL -->|api| API["collectors/api_adapters.py:82-117<br/>arxiv/datacite/zenodo/clinicaltrials/hal/biorxiv"]
  RSS --> HTTP["collectors/http.py:120-158<br/>validate_url / _throttle 1.5s / 5MB / 6 跳"]
  HTM --> HTTP
  API --> HTTP
  RO --> PREP["_prepare_item()<br/>collector_runner.py:94-117<br/>正文抓取预算 max_body_fetch_per_run"]
  PREP --> EXT["processing/extract.py:232-435<br/>L1 feed → L2 JSON-LD → L2b article → L3 trafilatura<br/>→ L4 readability → L5 selector(0/6 配置) → L6 PDF(未接线)<br/>→ L7 summary → L8 none"]
  EXT --> DED["processing/dedup.py:30-98<br/>find_exact / content_hash / find_near_duplicate(200) / find_related_group(300)"]
  DED --> WR["WRITE_LOCK 写事务<br/>collector_runner.py:41,195"]
  WR --> ART[("articles 表<br/>models.py:184-272")]
  WR --> FTS[("FTS 双写<br/>schema.py:126-135 + 0007 触发器")]
  ART --> PRE["rules.prefilter → FILTERED<br/>rules.py:20-48"]
  ART --> ASS["assess_service.assess_one<br/>quality/lang.py + value.py + time_model.py"]
  ASS --> CLU["events/cluster.py cluster_batch(8/20min)<br/>matching.py 配对"]
  CLU --> COUNTS["events/source_identity.py:291-391<br/>compute_event_counts → 二分图独立信源数"]
  COUNTS --> EVT[("events 四维计数")]
  ART --> DET["signals/detector.py G1..G16<br/>ind>=2 且 entropy>=0.45 (:587)"]
  DET --> SCORE["signals/scoring.py:138-172<br/>8 维加权 / 生命周期"]
  DET --> QV["research/quote_verifier.py:387-608<br/>char_start/char_end 逐字锚定"]
  QV --> EVL[("signal_evidence_links")]
  SCORE --> SIG[("weak_signals")]
  SIG --> FAL["signals/falsifier.py:331-337<br/>反例再经二分图"]
```

### 3.2 同一流程的 ASCII 速览（含易错点标注）

```
[scheduler/runner.py:95-108  limit=12/5min]
        │  due_subscriptions()  —— 只看 enabled；sorted(ep_id)  ← 饥饿源
        ▼
[collector_runner.run_many  conc=4] ──► [run_one] ──► {rss | html | api}
        │                                   │
        │                                   └─► http.py   validate_url(SSRF) + _throttle(1.5s, 无锁)
        │                                              ↑ DNS 校验一次、httpx 再解析一次 → rebinding TOCTOU
        ▼
[_prepare_item: 正文抓取预算 3(DB)/8(代码) 串行，每篇 ≤25s]
        ▼
[extract_article L1..L8]  ← L1 命中即返回，永不抓原页；L5 配置覆盖率 0/6；L6 无 pdf_bytes
        ▼
[dedup: exact → near(需 published_at!=NULL) → relation_group]  ← 14% 文章跳过近似去重
        ▼
[WRITE_LOCK 单写者] ──► articles ──► FTS 触发器 + 每篇一次独立连接
        │                    │
        │                    ├─► prefilter → FILTERED（实测仅 2 篇）
        │                    └─► assess_one(lang/value/time_state)
        ▼
[cluster 8 篇/20min ≈ 24 篇/小时] ──► compute_event_counts → 补写 source_identity
        ▼                                        ↑ 订阅采集本身不写 → 聚类前为 NULL
[detector G1..G16] ──► scoring ──► weak_signals ──► falsifier
        └─ mat_key = source_identity or "AID:<id>"   ← reprint_filtered 恒 0
```

**图的三条要点**：①采集与消化的速率差是 1–2 个数量级（§4.3）；②身份信息在管道中"左端缺失、右端补写"，中间段处于 NULL 状态（§4.4、§4.7）；③所有写操作被 `WRITE_LOCK`（`collector_runner.py:41`）串行化，网络并发 4 不等于系统并发 4。

---

## 4. 逐项回答任务书的 7 个问题

### 4.1 当前系统已经支持哪些采集方式

系统**只有三条**采集路径，全部收敛到同一契约 `CollectedItem`/`CollectorResult`（`collectors/base.py:13-48`），唯一落地入口 `collector_runner.run_one()`（`collector_runner.py:120`）。另有第四条"候选信源探测"路径（`research/sources.py:251-435`），它写 `source_candidates`，**不写 articles**，走的是第二套 HTTP 实现（`research/providers.py:2049-2109`）。

| 采集方式 | 入口文件:行 | 配置旋钮 | 硬限制 | 实测状态 |
|---|---|---|---|---|
| RSS / Atom | `collectors/rss.py:53-111`（`name="rss"`，`:54`） | `max_items`（默认 60，`:80`）、`content_type_hint`（`:101`，仅打标） | 不支持 JSON Feed；无分页、无 `since`、无鉴权头、无 cookie；`content:encoded` 缺失时只有摘要 | 启用订阅 **64** 个（A1 实测基线） |
| HTML 列表页（配置驱动） | `collectors/html_list.py:71-154`（`name="html"`，`:72`） | `item_selector`（**必填**）、`list_selector`、`title/link/date/summary_selector`、`date_formats`、`max_items`(30)、`max_pages`(1)、`next_selector`、`url_pattern`、`base_url` | 无 `item_selector` → `CONFIG`（`:77-79`）；API 层另拒 422 `NEEDS_ADAPTER`（`api/sources.py:255-264`）；**完全不做条件请求**（`:88`）；无游标，每次从第 1 页重爬；不执行 JS、不带 cookie；解析空结果返回 `ok=True, items=[]`（`:151-153`）→ 选择器腐烂不可见 | 启用订阅 **6** 个；`config/adapters/*.yaml` **6 个中 0 个**带 `content_selector` |
| JSON/XML API 适配器（6 个） | `collectors/api_adapters.py:82-117`；注册表 `:337-342` + `:444-445`；主机名兜底 `:447-467` | `max_items`(20，biorxiv 30)、`days`(3/7/14)、`query`/`categories`/`keywords`/`status`/`communities`/`server`/`client_id` | 相对时间窗用 `now - days` 现算（`:140,186,243,295`），不用"上次成功时间"；收了 `etag/last_modified` 但函数体未使用（`:82-117`）；游标是页码/偏移非 `since_id`；`time.sleep(rate_limit_sec)` 无条件睡眠（`:93`，arxiv 3.0s） | 启用订阅 **5** 个；6 个适配器 `requires_key=False`，`AUTH` 分支实测未触发 |
| PDF | `processing/text.py:625-690`（实现完整：20MB/60s/300 页/加密跳过/`pdftotext` 兜底） | 无（无采集侧旋钮） | **无采集路径**：`pdf_bytes` 仅在 `processing/extract.py` 内出现（`:236,384-387`），`collector_runner.py:106` 只调 `extract.from_webpage(url, res.text)` | **死代码**（采集链路上） |
| Sitemap / sitemap.xml | — | — | 全仓 `grep -i sitemap` 在 `backend/app` 下 **0 命中** | 不支持 |
| JS 渲染（Playwright/Selenium/headless） | — | — | `grep -i "playwright\|selenium\|puppeteer\|headless\|chrome"` **0 命中**；仅 `page_diagnose()` 的 `js_shell`/`js_likely` 诊断标记（`text.py:604-606`），不触发渲染 | 不支持 |
| Email / 邮件列表 | — | — | `grep -i "imaplib\|poplib\|smtplib"` **0 命中** | 不支持 |
| 定时发布日历 | — | — | `Article.scheduled_publish_at`（`models.py:252`）存在，采集层不读不写（A1 §1.4） | 字段存在、无行为 |
| JSON Feed | — | — | 识别逻辑只在候选探测 `research/sources.py:226-230`，采集器未复用 | 不支持 |

补充两条"单向能力"说明：①条件请求（`If-None-Match`/`If-Modified-Since`）**仅 RSS 生效**（`http.py:126-129` + `rss.py:60`），HTML 与 API 均不发送；②`cursor` 写回只在非空时发生（`collector_runner.py:218-219`），**从不置空**，陈旧游标会被下一轮继续当作起点（A1 §8.1，`未确认` 是否导致 `clinicaltrials` 重复拉同一页）。

### 4.2 当前采集失败主要来自哪些原因

**先说数据口径**：`collection_jobs` 里的 `error_type` 分布是**历史全量累计**，实测只有 14 条非 `PAUSED` 记录（`ADAPTER` 4 / `HTTP` 3 / `DNS` 2 / `INTERNAL` 2 / `PARSE` 2 / `NETWORK` 1，A1 实测基线）。**按采集器/按域名的失败率：无实测数据**（本审计未做运行期采集，不宣称任何成功率）。

| `error_type` | 产生处（file:line） | 触发条件 | 现有处置策略 |
|---|---|---|---|
| `DNS` | `collectors/http.py:68` | `socket.getaddrinfo` 抛 `gaierror` | `STATE.get` 兜底 → 记为 `NETWORK_ERROR`；`consecutive_failures +1` |
| `BLOCKED` | `http.py:84`、`86` | 非 http/https；或解析到私有/保留地址 | 同上 → `NETWORK_ERROR` |
| `TIMEOUT` | `http.py:155` | `httpx.TimeoutException`（25s，`config.py:66`） | 同上 → `NETWORK_ERROR` |
| `NETWORK` | `http.py:157`、`158` | 其他 `httpx.HTTPError`；重定向超过 5/6 次 | 同上 → `NETWORK_ERROR` |
| `TOO_LARGE` | `http.py:146` | 流式累计超过 5,000,000 B（`config.py:67`） | 同上 → `NETWORK_ERROR` |
| `HTTP` | `rss.py:69`、`html_list.py:97`、`api_adapters.py:100` | `status >= 400`（html 另含 401/403/429/451，`html_list.py:95`） | 同上 → `NETWORK_ERROR`；**429 不做 `Retry-After` 退避** |
| `PARSE` | `rss.py:76`、`rss.py:104`、`api_adapters.py:106/109/112` | feed 无条目 / 条目全缺 title\|link / XML / JSON / 字段结构不符 | → `PARSE_ERROR`，`consecutive_failures +1` |
| `CONFIG` | `html_list.py:78` | 缺 `item_selector` | → `ADAPTER_NEEDED`（`collector_runner.py:46`） |
| `AUTH` | `api_adapters.py:86` | `requires_key` 且未配 key | 映射到 `AUTH_ERROR`，但当前 6 个适配器 `requires_key=False` ⇒ **实测未触发** |
| `ACCESS_RESTRICTED` | `html_list.py:35-41` → `:105` | 命中 captcha / cf-challenge / 403 forbidden 等 10 项标记（且命中词在前 8000 字符、整页 < 20000B） | **不在 `STATE` 表内** → 落 `NETWORK_ERROR`（见下） |
| `AUTH_REQUIRED` | `html_list.py:38-39` → `:105` | "sign in to continue" 等 | 同上 → `NETWORK_ERROR` |
| `PAID_REQUIRED` | `html_list.py:39` → `:105` | "subscriber-only / subscribe to read" | 同上 → `NETWORK_ERROR` |
| `ADAPTER` | `collector_runner.py:148` | 无匹配采集器/适配器 | → `ADAPTER_NEEDED` |
| `PAUSED` | `collector_runner.py:164` | 订阅已停用 | `job.status=SKIPPED`，`error_type=PAUSED` |
| `INTERNAL` | `collector_runner.py:207` | 采集器抛异常（`traceback.print_exc()` 后归类） | → `NETWORK_ERROR`；**异常文本只进日志，不进 `endpoint.last_error` 的结构化字段** |
| `UNKNOWN` | `collector_runner.py:223` | `result.error_type` 为空 | → `NETWORK_ERROR` |

**失败处置链路（唯一的）**：`_record_state()` 成功三态（`OK`/`EMPTY`/`LOW_FREQUENCY`）清零失败数，其余 `+1` 并写 `EndpointStatusHistory`（`collector_runner.py:69-81`）→ `_maybe_autopause()` 达 `max_consecutive_failures`（默认 5）即 `sub.enabled=False`（`:84-91`）→ 恢复只能靠人工 `PATCH /api/v1/sources/subscriptions/{id}`（`api/sources.py:283-295`）。**没有退避、没有重试、没有半开探测、没有抖动、没有按错误类型区分**（A3 §2）。

三个可验证的失真点：
1. `DNS`/`TIMEOUT`/`HTTP`/`TOO_LARGE`/`BLOCKED`/`ACCESS_RESTRICTED`/`AUTH_REQUIRED`/`PAID_REQUIRED`/`INTERNAL`/`UNKNOWN` **十类全部折叠成 `NETWORK_ERROR`**（`STATE.get(..., "NETWORK_ERROR")`，`collector_runner.py:226`）。
2. `RESTRICTED` 与 `LOW_FREQUENCY` 是**死状态**：`STATE` 表里有键（`:44-45`）、`_record_state` 白名单里有（`:73`），但**没有任何代码产生这两个 `error_type`**。而 `api/workspace.py:235-237` 与 `api/sources.py:16-17` 却把 `RESTRICTED` 当作有效状态统计/筛选。
3. `EMPTY` 计入成功并清零失败数（`collector_runner.py:73`）⇒ **永久返回空 feed 的死源永远不会被判死**（A3 §2「死源检测」行）。

### 4.3 现有系统是否能够承载 200 个活跃信息源

**结论：不能。** 以下逐条给出定量依据，全部为源码常量或常量代入的算术推演。

| # | 约束 | 常量/机制（file:line） | 200 源下的量 | 为什么不行 |
|---|---|---|---|---|
| 1 | 每 tick 端点上限 | `limit = 12`（`scheduler/runner.py:103-104`） | 12 × 288 tick = **3,456 次/天** | 供给总量封顶；200 源平摊 **17.3 次/源/天**，等效最短平均间隔 **≈83.3 分钟** |
| 2 | tick 周期 | `every = int(interval_minutes or 5)`（`runner.py:330`） | 288 tick/天 | 需求 = Σ(5/freq)。200 源平均频率 < **83.3 分钟** 时，需求 > 12/tick，**结构性积压**；若 200 源按 30 分钟配置，需求 33.3/tick ⇒ 覆盖率 **36%**；按 60 分钟 ⇒ 16.7/tick ⇒ **72%** |
| 3 | 选取顺序 | `return sorted(ids)`（`collector_runner.py:376`） | — | 积压时**永远挑 `ep_id` 字典序最小的 12 个**；`last_run_at` 更新使已采者退出队列，但新晋到期的高位 `ep_id` 在拥塞下长期出不来。`Subscription.priority`（`models.py:175`，注释"数字越小越优先"）在 `due_subscriptions`/`run_many` **零引用**（唯一读取点是手工 `api/workspace.py:219-222`） |
| 4 | 并发 | `max_concurrency=4`（`config.py:69`、`collector_runner.py:345-347`） | 12 端点/轮 ÷ 4 = 3 波 | 无效放大：写阶段被 `WRITE_LOCK`（`collector_runner.py:41`）串成 1 ⇒ 实际"网络 4 + 写入 1"。每篇新文章在锁内还要做 `find_exact`(2–3 SELECT) + hash SELECT + `LIMIT 200` 近似 + `LIMIT 300` 相关组 + `assess_one`（`:236-305`） |
| 5 | 每主机间隔 | `per_domain_interval_sec=1.5`（`config.py:68`、`http.py:113`） | 30 个订阅落同一 host ⇒ **45s 纯睡眠**，且发生在 4 个 worker 之一里 | 键是 hostname（`http.py:123`），不做 eTLD+1、不含端口；`_throttle` 无锁（`http.py:112-118`）⇒ 同域并发实际间隔可 < 1.5s，反向则 worker 被串行化 |
| 6 | 配置失效 | DB `per_domain_interval_sec=1.0`（实测）vs `http.py:113` 只读 env 的 1.5 | — | 运维改 DB 不生效（A1 §5、§11 第 4 条） |
| 7 | 单轮正文抓取 | `max_body_fetch_per_run` 默认 8（`collector_runner.py:126`），实测 DB 覆盖为 **3** | 12 端点 × 3 = 36 篇/5min ≈ **10,368 篇/天** 上限 | 每篇同步串行（`collector_runner.py:187-192`）；最坏 8×25s ≈ 200s + 同域 1.5s × 60 = 90s，单个 `run_one` 可超 300s ⇒ `max_instances=1 / coalesce=True / misfire_grace_time=120\|300`（`runner.py:328-329,361-362`）⇒ **整 tick 被丢弃**，有效容量再打折 |
| 8 | 单源条目上限 | RSS `max_items=60`（`rss.py:80`）、HTML 30/页（`html_list.py:83`） | 200 源 × 60 = **12,000 条/轮**理论入库 | 下游 `event_cluster_batch=8`/20min ≈ **24 篇/小时 = 576 篇/天**，积压 >300 时降为 4/20min ≈ **288 篇/天**（`runner.py:157-162`）⇒ 采集:消化 ≈ **21:1**（12,000/576）。未聚类存量会持续扩大 |
| 9 | 失败即永久停用 | `max_consecutive_failures=5`（`collector_runner.py:86`） | — | 无退避（`retry_backoff_seconds` 死配置）、无反爬/5xx 区分 ⇒ 偶发连击可批量打掉健康源；叠加 §4.2 的状态折叠，运维**看不到真因** |
| 10 | 每 tick 查询数 | `due_subscriptions` 逐条 `s.get(Endpoint)`（`collector_runner.py:363-366`） | 201 次 SELECT/5min ≈ 57,888 次/天 | 无 `(enabled, last_run_at)` 索引；量不大但非 O(1) |
| 11 | FTS 双写 | 触发器（`0007_research.py:270-288`，实测存在）+ 应用层 `fts_sync` 每篇 `raw_connect()+DELETE+INSERT+commit`（`schema.py:126-135`、`collector_runner.py:327-333`） | 6,000 篇/轮 ⇒ 6,000 次连接+提交 | I/O 放大；且与 `schema.py` 文件头"避免触发器黑洞"的注释自相矛盾 |
| 12 | 状态历史 / job 表 | 每次运行各写一行（`collector_runner.py:80-81,198-201`） | 3,456 行 job/天 | 无保留策略，无限增长 |
| 13 | 横向扩容 | 单进程调度锁文件 + PID 检查（`runner.py:68-92`） | — | 想靠多进程扩容会被锁文件直接挡住（设计选择，但构成硬约束） |

**日轮询覆盖率估算（算术推演，`未测量`）**：以供给 3,456 次/天、200 源为前提——

| 配置 `frequency_minutes` | 需求（次/天） | 占总供给 | 有效覆盖率 |
|---|---|---|---|
| 1440（日更） | 200 | 5.8% | 100% |
| 360（系统默认） | 800 | 23% | 100%（算术），但首次全量到期时前若干 tick 会突发拥塞 |
| 240（4h） | 1,200 | 35% | 100%（算术） |
| 60（1h） | 4,800 | **139%** | **≈72%**（3,456/4,800），且按 `ep_id` 字典序分配，尾部更低 |
| 30（30min） | 9,600 | **278%** | **≈36%**，尾部趋近 0 |

因此"200 个活跃源"在现架构下的**可兑现上限是"平均间隔 ≥83 分钟"**；若"活跃"的定义是 ≤30 分钟轮询，缺口为 2.78 倍。此外上述所有数字都假设调度 tick 从不 misfire，而 §4.3 第 7 条表明 200 源下 misfire 会常态化——因此真实覆盖率只会更低（**未测量**）。

### 4.4 来源身份模型能否处理跨语言、多栏目、镜像及关联机构

**身份锚点现状**：`Publisher.pub_id`（`models.py:32-66`）→ `Channel.pub_id` → `Endpoint.pub_id`（可空）→ `Subscription.pub_id`（可空）→ `Article.pub_id`（可空，主动研究导入显式写 `None`，`research/ingest.py:187`）。

**三处硬伤**：

1. **`pub_id = sha1(domain)`**：`pid = (pub_id or _sid("P", dom or pubname))[:16]`（`research/sources.py:557`）——`pub_id` 的语义是"域名"，不是"组织"。只有显式传入 `pub_id` 才能跨域归一，而调用方 `approve()` **不传**（`sources.py:686-692`）。模块注释 `sources.py:7` 声称"同一机构的多个 URL 不算多个机构（按域名归一）"——在**同域多路径**成立，在**跨域同机构**不成立。
2. **`PublisherAlias` 完全未被使用**：`models.py:423-431`（`alias + pub_id + source + confirmed`）在导入时只**记录不建议合并**（`internal/import_sources.py:168-175`，`confirmed` 默认 False）；`publisher_key_of()`（`events/source_identity.py:220-230`）与 `root_domain_of()`（`:82-101`）**都不读它**。`Publisher.second_domains`（`models.py:43`）同样只在 `api/sources.py:49` 的查询过滤里出现，**不参与身份判定**（A3 §6.7）。
3. **`source_identity` 在采集链路未落库**：`collector_runner.py:248-265` 构造 `Article(...)` 时**不传 `source_identity`**；全仓赋值只有 `source_identity.py:356`（`compute_event_counts(persist=True)`）、`:407`（`assign_identity()`）与 `research/ingest.py:206`。实测 2,571 篇中 2,544 篇已填 ⇒ 说明是事件流水线**事后回填**；任何新采集文章在进入聚类前**恒为 NULL**。

**逐场景判定**：

| 场景 | 判定 | 依据 |
|---|---|---|
| 同一机构、同域、多栏目（news/ 与 blog/ 两个 feed） | **能** | 同 host → 同 `pub_id`；`endpoint` 唯一键 `(url, kind)` 允许多入口（`models.py:138`） |
| 同一机构、不同子域（`news.x.com` / `blog.x.com`） | **部分** | 文章级 `publisher_key_of` **优先** `PUB:<pub_id>`（`source_identity.py:221-222`），只要文章带 `pub_id` 就忽略域名；`root_domain_of` 的 16 个通用子域剥离（`:76-79`）只在 `pub_id` 为空时生效。⇒ 结果取决于文章是否有 `pub_id`，口径不一致 |
| **镜像站/多域名**（`xinhuanet.com` vs `news.cn`；`gov.uk` 的机构域与地区域） | **不能** | 每域名一个新 `Publisher`（`sources.py:578-590`）→ 不同 `pub_id` → 不同 `PUB:` 键 ⇒ 一篇通稿在 3 个域名发 3 次 = `independent_source_count 3`（A3 §6.1 算术推演） |
| **跨语言**（中文稿与其英文译文/双语站双发） | **不能** | `compute_identity()` 无任何翻译/多语指纹逻辑；`REPRINT:` 基于前 350 个**规范化字符**的 sha1（`source_identity.py:184-196`），中文与英文 `lead_norm` 必然不同 ⇒ 译文落 `URL:`/`TITLE:` 分支 ⇒ 独立材料 |
| 关联机构（母子公司、通讯社 + 转载方） | **不能** | `Publisher` 是顶层实体，**无 parent/org 字段**（`models.py:32-66`）；无 `Organisation` 层 |
| 同一原始材料（同 DOI / 同 arXiv / 同通稿） | **能** | `compute_identity` 优先级：Zenodo→DOI→arXiv→meta→正文前 450 字符→REPRINT→URL→TITLE→UNKNOWN（`:134-203`） |
| 未聚类的订阅文章的材料身份 | **不能** | `source_identity` 为 NULL ⇒ `material_key_of` 内存内惰性计算（`:206-217`），但 `detector.py:464` 用 `source_identity or AID:<id>`，**不走惰性计算** ⇒ 每篇一个材料 |
| 已停用/被自动 PAUSED 的源 | **不能** | 5 次连续失败 `sub.enabled=False`（`collector_runner.py:84-91`）+ 状态折叠为 `NETWORK_ERROR` ⇒ 源从统计视图消失，`research/sources.py:739-741` 的"可能已停止维护"仅是报表建议，不在任何 job 中 |

**两处口径分裂（同一系统内两套"发布机构"）**：熵门禁用 `pub_key = pub_id or pub_name or PUB:<aid>`（`detector.py:465`），二分图用 `pub_id → DOM:root_domain → NAME:search_publisher → AID:<aid>`（`source_identity.py:220-230`）。同一个 `pub_id` 为 NULL 但 `pub_name` 相同的两篇文章，在熵里算 1 桶，在二分图里可能算 2 桶（A3 §5.2）。此外 `EvidenceDiscovery.is_independent` 是 **LLM 自评**（`prompts.py:389,465` → `pipeline.py:1059`），不是算出来的，而 `research/stats.py:70` 却用它统计"独立证据"。

### 4.5 哪些能力可以复用

| 能力 | 位置 | 复用方式 | 需要注意的前提 |
|---|---|---|---|
| 逐字引文核验 | `research/quote_verifier.py:99-121,387-608` | 直接复用为 v0.6 证据层唯一核验器（纯函数、无 DB、无网络） | 红线是 `snippet == text[start:end]`；**必须保证传入 `article_text` 不被截断/重写**（见 §4.7-3） |
| 弱信号评分与生命周期 | `signals/scoring.py:138-172,200-229` | 复用公式与阈值，**输入需替换为 org 粒度** | `ind >= 2`、`entropy >= 0.45` 是 pub_id 粒度的经验值；改 org 粒度后同一数值会变**更严**，须重标定（A3 §9.3） |
| 反例（falsifier）规则 | `signals/falsifier.py:25-58,237-245,330-337` | 复用 `_COUNTER_CUES_RE` / `_STRONG_FALSIFY_RE` / `_extract_counter_quote` | `fals_ind` 再次经二分图 ⇒ 依赖 §4.6 的身份重构；`is_external_to_support` 的保守降级是**故意设计**，不要"修"掉 |
| 调用级预算台账 | `research/budget.py:60-85,115-172,220-227,315-356` | 复用 reserve/settle/reconcile 语义（零竞态、幂等、超支保护） | **必须把 `reconcile_unsettled()` 接到启动路径**（当前未接，`main.py:73-77` 无此调用） |
| 研究任务状态机 | `research/tasks.py:24-39,146-165,183-213` | 复用 8 状态白名单 + `BEGIN IMMEDIATE` 原子认领 | 形参 `max_priority` 未使用（无害遗留）；`recover_after_restart()`（`:259`）需接线 |
| SSRF 校验骨架 | `collectors/http.py:59-87`；`research/providers.py:1816-1869` | 以 `providers.py` 版本为主（更强：后缀黑名单、单标签拒绝、`ipv4_mapped` 归一化）合并成一套 | `http.py` 的 `_throttle` **必须重写**（无锁、先 sleep 后记账、重定向换域不限速）；TOCTOU 需钉住已校验 IP |
| 6 个 API 适配器 | `collectors/api_adapters.py:121-441` | 复用请求构造与字段映射（arxiv/datacite/zenodo/clinicaltrials/hal/biorxiv） | 需补**条件请求**与 `since` 语义（当前 `days` 现算，调度抖动会漏窗/重窗） |
| 分层抽取框架 | `processing/extract.py:232-358`（L1..L8 + `_try_layer` trace + 5% 择优） | 保留 `extract_article()` 门面契约，内部换成 adapter 注册表 | `status ∈ {ok, partial, failed, skipped}` 有硬语义（`value.py` 6 处加分、`sources.py:714` 的 `extract_rate`、`workspace.py:157` 成功率分子），不可改语义 |
| 文本工具集 | `processing/text.py`：`canonical_url:32-46`、`clean_html_text:49-58`、`content_hash:100-104`、`quality_ok:256-298`、`_prune_dom:406-425`、`readability_extract:437-532`、`structured_container_text:535-581`、`extract_pdf_text:625-690` | 作为 adapter 的内核复用 | `canonical_url` 缺 AMP/`index.html`/参数排序/`http↔https` 归并（`text.py:42-46`）；`strip_boilerplate` 的全局去重会**改变字符偏移**（`:206-209`） |
| 四层信源模型 | `models.py:32-181`（Publisher/Channel/Endpoint/Subscription） | 保留结构，**新增 `Organisation` 层**挂在其上 | Endpoint 的 Phase 1 `status` 与运行时 `collection_state` 必须保持分离（`models.py:118-119,126-134`） |
| 导入幂等 upsert | `internal/import_sources.py:62-89` | 复用"只读镜像 + 运行时列不覆盖"的不变量 | 实测 `max_subscriptions=55`（`:105`）是 Phase 1 建源上限，**不是**系统容量上限，切勿混淆 |
| 时间状态与价值分层 | `quality/time_model.py:46-76`、`quality/value.py:432-468,629-720` | 复用门槛（首页 62/0.5/35、每机构 2 条、每域 3 条） | 依赖 `published_at` 与 `extraction_status` 的正确性（见 §4.7-4/6） |
| v0.6 已有雏形 | `research/v0.6/source_engineering/src/se_v06/{html_extract,detect,dates,pdf_extract}.py` | 直接作为 `extract_article()` 的实现体 | `html_extract.py` 已按 adapter 拆分（`:98,147,185,245,287`）；`detect.py:40-104` 已是四段式解码 |

### 4.6 哪些能力需要重构

| 能力 | 问题 | 重构方向 | 风险 |
|---|---|---|---|
| **组织级身份层（最高优先）** | `pub_id = sha1(domain)`（`research/sources.py:557`）；`PublisherAlias`/`second_domains` 不参与判定；无 org/parent 层（`models.py:32-66`） | 新增 `Organisation(org_id)`，`Publisher.org_id`；`publisher_key_of()` 改为 `ORG:<org_id>` 优先；`root_domain_of` 改为查映射表；把 `PublisherAlias`/`second_domains` 真正接入 | **所有历史指标的连续性断裂**：`independent_source_count`、`publisher_entropy`、`CORROBORATED` 判定会整体下降；已入库 15 条信号的合规性需重算；`PublisherAlias.confirmed=0` 意味着需要人工归并工作流 |
| 材料身份即时落库 | `collector_runner.py:248-265` 不写 `source_identity`；`detector.py:464` 用 `AID:` 兜底 | 入库时同步 `assign_identity()`；把 `detector.py:464` 改为调用 `material_key_of` 语义 | 每条写入多一次指纹计算成本；若 `compute_identity` 有 bug 会**放大**到全量（当前只有聚类路径承担） |
| 调度选源 | `sorted(ep_id)`（`collector_runner.py:376`）、无 priority、无最久未采优先、`limit=12` 硬顶（`runner.py:103`） | `ORDER BY priority ASC, last_run_at ASC NULLS FIRST`；`limit` 随源数放开；加权轮转；per-endpoint 在飞标记 | 放开 `limit` 会直接撞上 §4.3 的写入串行与下游聚类瓶颈 ⇒ **必须与 R7 同步**，否则只是把拥塞搬进队列 |
| 失败语义与退避 | 状态折叠成 `NETWORK_ERROR`（`collector_runner.py:226`）；无退避；5 次永久停用 | 修 `STATE` 表（补 `ACCESS_RESTRICTED/AUTH_REQUIRED/PAID_REQUIRED/TIMEOUT/DNS/HTTP/TOO_LARGE/BLOCKED`）；接线 `retry_backoff_seconds`（或删）；改为指数退避 + 半开探测 + 分类重试 | `endpoint.collection_state` 取值扩容会影响前端筛选（`api/sources.py:16-17`）与统计（`api/workspace.py:235-237`）；历史状态值需迁移映射 |
| 限速与礼貌性 | `_throttle` 无锁、先 sleep 后记账、重定向换域不限速（`http.py:112-118,132-140`）；研究链路**完全无限速**（`providers.py:2049-2109`、`sources.py:281-285` 六并发） | token bucket + 锁；重定向后重新限速；研究链路补 per-domain 限速；补 `robots.txt`/`Crawl-delay`/`429 Retry-After` | 补 `robots.txt` 会**减少**可采入口数（部分站点 Disallow feed 目录），需要产品侧接受；全局限速严格化会延长 tick 时长，加剧 misfire |
| 去重 | 近似去重需 `published_at` 非空（`collector_runner.py:276`）；候选无 `ORDER BY`（`dedup.py:66`）；只比前 400 字符的 `SequenceMatcher`（`text.py:114-116`）；`guid` 从不落库 | 引入与标题无关的正文分块指纹（SimHash/MinHash + 倒排）；补 `guid` 列；`canonical_url` 补 AMP/参数排序/协议归并 | 指纹换代会使 `content_hash` 与历史 `duplicate_of` 不可比；`unique(ep_id, original_url)` 约束（`models.py:271`）限制 URL 归一策略 |
| 下游吞吐 | `event_cluster_batch=8`/20min，积压 >300 砍半（`runner.py:157-162`）；弱信号每 180 分钟**全表扫描**（`detector.py:359-371` 无时间 WHERE） | 按输入速率反推动态 batch（`governor.adaptive_plan` 已有类似机制，`governor.py:246-296`）；弱信号改增量/游标 | 聚类提速会抬高 AI 预算消耗（`ai_daily_credit_limit=500`，`config.py:86`）；全表扫描改增量需改 SQL 语义 |
| 可观测性 | `ExtractResult.as_metadata()`（`extract.py:60-70`）**无调用方** ⇒ `extract_method` 遥测丢失（实测仅 265/2571 篇有）；`log` 未定义（`runner.py:251,267,282,300`） | 合并 `ex.as_metadata()` 进 `source_metadata`；补 logger | 无——属于低成本必修项，但**是所有"改进是否有效"的前置条件** |
| 采集器广度 | 无 sitemap / JSON Feed / JS 渲染 / PDF 采集路径 / 邮件 | 按需加：PDF 只需把 `content_type`/`pdf_bytes` 从 `_prepare_item`（`collector_runner.py:94-117`）透传；JSON Feed 复用 `sources.py:226-230` | JS 渲染引入浏览器依赖与资源开销，会与 1.5s/host 的礼貌性冲突；PDF 需重估 20MB/60s/300 页上限对 tick 时长的影响 |

### 4.7 哪些问题可能破坏 v0.5 证据核验和弱信号算法（最严重）

本节按"后果严重度"排序，每条给出**触发条件**与**后果**。

#### 4.7-1 `AID:` 兜底使 `reprint_filtered` 恒为 0（最严重的静默通道）

- **机制**：`rec["mat_key"] = rec["source_identity"] or f"AID:{aid}"`（`signals/detector.py:464`）；而订阅采集**不写** `source_identity`（`collector_runner.py:248-265`），只有 `compute_event_counts(persist=True)` 或 `assign_identity()` 会写（`source_identity.py:349-358,407`）。
- **触发条件**：任何**尚未被聚进事件**的订阅文章。而 `event_cluster_batch=8/20min` ≈ 24 篇/小时（`runner.py:157-162`）远低于采集速率（§4.3 第 8 条）⇒ 未聚类存量**随时间扩大** ⇒ 触发面**单调变大**。
- **后果**：`distinct_mats = len({mat_key})` 退化为篇数 ⇒ `reprint_filtered = max(0, raw_mentions - distinct_mats) = 0`（`detector.py:580-581`）⇒ `s_low_noise = 1 - 0.75*0 - 0.25*max(0, 1-l1_l2)`（`scoring.py:78-79`）在 L1/L2 占比高时逼近 **1.0**，白送 **10 分**（权重 0.10，`scoring.py:141`）。同时 `r_rate = distinct_mats/recent_total_mats`（`detector.py:610`）与 `growth_ratio` 偏高 ⇒ `s_novelty`、`s_momentum` 与 `decide_lifecycle_state` 的 `growth_ratio >= 1.5` 分支（`scoring.py:225`）同时被抬高。
- **注意**：`ind_sources` 走的是 `count_independent_sources_for_articles()`（`detector.py:579`），其内部 `material_key_of` 会**现场计算**（`source_identity.py:206-217`），所以**这一项不受影响**——这正是 `docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md:52` 声称"不会造成任何独立信源虚增"的来源，但该结论对上述 4 个量**不成立**（A3 §8.5 认为至少应定为 P2）。

#### 4.7-2 `ind >= 2` + `entropy >= 0.45` 双门槛在镜像场景被击穿

- **机制**：`if ind_sources < min_independent_sources or pub_entropy < 0.45: continue`（`detector.py:587`，默认 `2`，`:322`）；`pub_Counter` 键是 `pub_id`/`pub_name`（`:465,583`）；二分图右集是 `PUB:<pub_id>`（`source_identity.py:221-222`）。
- **触发条件**：**同一组织占 2 个以上域名/`pub_id`**。这是文件规模化的常态（A3 §6 前提：150 新源中 90 个落在 30 个组织）。
- **后果（算术推演，`scoring.py:65-67` 公式代入）**：2 渠道 ⇒ `ind=2`、`entropy=ln2=0.693 ≥ 0.45` ⇒ **G9/G10 双门禁全部通过**，`s_indep=0.383`；3 渠道 ⇒ `ind=3`、`entropy=ln3=1.099`、`s_indep=0.602`（加权贡献 **12.0 分**）。事件侧：`evidence_bonus = min(8.0, 2.5*(3-1)) = 5.0`（`events/cluster.py:496`），且 `ind >= 2` 直接触发 `DEVELOPING`（`cluster.py:528-529`）。
- **设计意图被绕过的本质**：熵门禁拦的是"同一 `pub_id` 连发"，不是"同一机构连发"。设计文档举例的 GOV.UK 单机构刷屏（熵 0.00）今天能拦住，**同一机构换 3 个域名就拦不住**。且被错误放行的样本**不会被记录**（`suppressed_examples` 只存被拦的 8 条，`detector.py:589`）⇒ 没有反向审计样本。
- **附加后果**：`EventClaim.status = CORROBORATED` 要求 `independent_support_count >= 2`（`events/dossier.py:115-116`、`research/pipeline.py:968-975`）⇒ 代码判的是 `pub_id`，而规范要求"≥2 个不同原始材料（**同机构两篇不算**）"（`docs/v0.4/09_EVIDENCE_VERIFICATION.md:20`）⇒ **同机构多渠道发稿可被升级为"获独立来源佐证"**，直接违反明文规则。

#### 4.7-3 引文核验依赖的正文被截断 / 被改写

`quote_verifier` 的红线是 `snippet == article_text[char_start:char_end]`（`research/quote_verifier.py:7,99-121`），所有偏移相对于**传入的 `article_text`**：

| 通道 | 触发条件 | 后果 |
|---|---|---|
| 200,000 字符截断 | `clean_content` 入库前 `[:200000]`（`collector_runner.py:260`、`ingest.py:192`） | 20 万字之后的内容**永远无法被核验**，失败原因显示为 `quote_not_found_in_article`（看起来像 AI 编造）。实测 `signal_evidence_links` 42 条 `char_end` 均 < 200,000 ⇒ **当前尚未暴露**，属潜在风险 |
| `strip_boilerplate` 全局去重 | 正文里同一句话在不同小节重复时，第 2、3 次出现被删（`text.py:206-209`） | 保存的 `clean_content` 与原页不再逐字对应；引文若来自被删片段即核验失败；**偏移被静默改写** |
| HTML 实体不还原 | `HTML_ESCAPE` 仅覆盖 12 个命名实体（`text.py:28-29`），`&#8217;`/`&ldquo;` 原样保留；`quote_verifier` 做 NFKC + 引号归一但**不做实体解码**（`:147-169`） | 从渲染页面复制的引文（含真 `'` `"`）与库里 `&#8217;` 不匹配 |
| 重提取覆盖 | `scripts/extract_report.py --apply` 覆盖 `clean_content` 与 `content_hash`（`:538`） | 历史证据行的 `char_start/char_end` 全部失效；`06:76-78` 的 31/31、42/42、19/19 是**当时快照**结果，不保证重提取后仍成立 |

**指标互不覆盖（最危险的关系）**：引文偏移校验是纯机械字符切片，与身份建模无关 ⇒ 它会**一直保持 100%**，即使独立信源数被系统性夸大。v0.5 审计用"A 指标（引文偏移）绿灯"去背书"B 指标（独立信源）结论"，二者不构成交叉验证（A3 §8.4）。

#### 4.7-4 日期错误污染时间门禁与证据精度

| 通道 | 触发条件 | 后果 |
|---|---|---|
| RSS `updated` 冒充 `published` | `published_at=_to_dt(e.get("published_parsed")) or _to_dt(e.get("updated_parsed"))`（`collectors/rss.py:93`）——entry 只有 `updated` 时 | 被刷新的旧条目当成"新发生"；`time_model` 的 `BACKFILL/NEW` 判定错（`time_model.py:66-70`），弱信号 G6（LIVE 排除 BACKFILL，`detector.py:469-471`）失效；且该值与 `updated_at` 同为一份数据（`rss.py:94`），代码无标记区分 |
| 血缘缺失 | `collector_runner.py:248-265` 不写 `published_at_source`/`published_precision` | 实测 `published_at_source`：NULL 2,298 / UNKNOWN 272 / API_METADATA 1；`published_precision`：UNKNOWN 2,570 / DAY 1 ⇒ `events/dossier.py:68` 与 `api/homepage.py:76` 只能用 `"DAY" if published_at else "UNKNOWN"` **猜精度**，任何精度声明都是猜的 |
| 血缘洗白 | `LocalCorpusProvider` 把库内 `published_at` 原样回吐并标 `date_confidence="HIGH"`（`providers.py:1709-1737`，`:1734`）；`date_extractor.py:579-586` 无条件采信 HIGH | RSS `updated` 兜底的日期，回环后升级为"结构化 API 元数据"，provenance 被抬高 |
| 快照口径矛盾 | 实测 `published_at IS NULL = 361` 但 `time_state='UNKNOWN_DATE' = 251`，且"`published_at` 非空且 `UNKNOWN_DATE`"为 0 ⇒ **110 篇违反** `compute_time_state()` 的 `pub is None → UNKNOWN_DATE` 不变式（`time_model.py:62-65`） | 时间状态统计与"无日期文章数"两个口径互相矛盾；成因 `未确认` |

#### 4.7-5 `numcheck` 放行小整数 ⇒ "数字可追溯"不能作为证据

| 放行通道 | 位置 | 后果 |
|---|---|---|
| `date_components()` 把日期拆成分量字符串（`"11"`,`"28"`,`"2026"`） | `quality/numcheck.py:65-76`；`attributable()` 先做 `str(int(v)) in src_dates`（`:86-87`） | 生成文本里**任意** 11、28、2026 都能被"原文日期分量"解释 |
| `_close()` 容差 `max(\|b\|*0.02, 0.02)` + `round()` 双向 + `×100` 互认 | `numcheck.py:79-95` | 26.97 与 27、0.27 与 27 都放行 |
| `strict=False`（默认）放行所有 ≤30 的无单位整数 | `numcheck.py:98-100,117-118` | 这正是"编造小数字"最常见的形态（"三大趋势""五倍增长"） |
| `values()` 把 1990–2100 的年份当普通数字入集合 | `numcheck.py` `values()` | 只要原文任意处出现过 2030，"2030 年"即可追溯 |

结论：`numcheck` 是"不误杀"导向的宽松守门，**不能当作"数字全部可追溯"的证明**；应以 `suspect_tokens()`（`:123-135`）的待复核量为准。

#### 4.7-6 `ok` 语义污染：只有摘要的稿子拿到"完整正文"的全部加分

- **机制**：`from_feed_html()` 只要 `quality_ok(200 字)` 通过就 `status="ok"`（`extract.py:190-194`）；生产侧门槛是 `item.content_html` 长度 > 400（**HTML 长度**，非文本长度，`collector_runner.py:96`）。400 字符的 RSS `description` 很容易产出 200+ 字"合格"文本 ⇒ 判 `ok`、**永不尝试抓原页**（L1 首个通过即返回，`extract.py:255-265`）。
- **后果**：`extraction_status` 直接拉动 `evidence_value +8`、`completeness +15`、`confidence +0.15`（`quality/value.py:356-360,391-394,409`），并参与 `_decide_tier()` 与首页门槛（62/0.5/35，`:629-720`）。而 `extract_method` 遥测缺失（`as_metadata()` 无调用方，`extract.py:60-70`；实测仅 265/2571 篇有）⇒ **事后无法区分 1,447 篇 `ok` 里有多少只是 feed 摘要**。这是 A2 明确标红的一处。

#### 4.7-7 其他会放大上述问题的结构条件

- `LOW_FREQUENCY` / `RESTRICTED` 死状态（§4.2）⇒ 失败样本在统计视图里"没有类型"，弱信号与首页都无法对"因封禁而缺失的源"做偏置校正。
- `PublisherAlias` 不参与判定 ⇒ 无法用历史别名数据做组织归并回归测试（A3 §11 第 5 条：`未确认` 表内是否有可用历史数据）。
- `falsifier` 双向削弱：同机构 3 域名转载同一反例 ⇒ `fals_ind` 由 1 变 3 ⇒ `falsifies >= 2` 直接 `FALSIFIED`（`scoring.py:213-214`）+ `weighted *= 0.38`（`:159-160`）⇒ **一条单一来源的反例就能把信号判死**（A3 §8.3）。

---

## 5. 缺陷清单（P0/P1/P2）

> 「需改生产代码」列：**是** = 必须改现有 `backend/app` 代码；**否（新增）** = 可在 v0.6 新栈内解决、不改旧代码；**否（文档）** = 仅需修文档口径。

### P0（阻断性：直接使 v0.6 目标不可达或使 v0.5 结论失效）

| 编号 | 严重度 | 位置 file:line | 现象 | 影响 | 修复建议 | 需改生产代码 |
|---|---|---|---|---|---|---|
| A-01 | P0 | `scheduler/runner.py:251,267,282,300` | 4 个 `except` 分支调用 `log.exception(...)`，文件内**无 `import logging`、无 `logger` 定义**（本轮复检确认） | 4 个 job（research_worker / watched_search / source_verify / weak_signals）的异常路径抛 `NameError`，**把真实异常掩盖成另一个异常**，且日志完全丢失 | 加 `logger = logging.getLogger(__name__)`，改 `log.exception` → `logger.exception` | 是 |
| A-02 | P0 | `scheduler/runner.py:103-104` + `services/collector_runner.py:376` | `limit=12` 硬顶 + `sorted(ids)` 字典序选取；`Subscription.priority` 零引用 | 供给 3,456 次/天封顶；200 源等效最短间隔 83.3 分钟；超载时高位 `ep_id` 源长期饥饿（§4.3） | `ORDER BY priority ASC, last_run_at ASC NULLS FIRST`；`limit` 随源数放开；加权轮转 + per-endpoint 在飞标记 | 是 |
| A-03 | P0 | `services/collector_runner.py:43-47`（`STATE`）+ `collectors/html_list.py:35-41,105` | `RESTRICTED`/`AUTH_ERROR` **不可达**；`ACCESS_RESTRICTED`/`AUTH_REQUIRED`/`PAID_REQUIRED` 不在映射表 ⇒ 全部落 `NETWORK_ERROR`；`LOW_FREQUENCY` 亦为死状态 | 被封/需登录的源显示为网络故障，叠加 5 次自动停用 ⇒ **源静默消失**；`api/sources.py:16-17`、`api/workspace.py:235-237` 却在统计一个永不出现的状态 | 补全 `STATE` 映射（含 `DNS/TIMEOUT/HTTP/TOO_LARGE/BLOCKED/ACCESS_RESTRICTED/AUTH_REQUIRED/PAID_REQUIRED/INTERNAL`）；或在 v0.6 新层直接采用结构化失败类型 | 是 |
| A-04 | P0 | `services/collector_runner.py:248-265` + `signals/detector.py:464` | 订阅采集不写 `source_identity`，`mat_key` 以 `AID:<id>` 兜底 | `reprint_filtered` 恒 0 ⇒ `s_low_noise` 白送最高 10 分；`r_rate`/`growth_ratio`/`novelty` 系统性偏高；且随时间加剧（§4.7-1） | 入库时同步 `assign_identity()`；`detector.py:464` 改用 `material_key_of` 语义 | 是 |
| A-05 | P0 | `research/sources.py:557` + `events/source_identity.py:220-230` + `models.py:423-431,43` | `pub_id = sha1(domain)`；`PublisherAlias`/`second_domains` **均未参与身份判定**；无 org/parent 层 | `ind >= 2` + `entropy >= 0.45` 在镜像/多域名场景被算术击穿（2 渠道 `ln2=0.693`）；`CORROBORATED` 违反"同机构两篇不算"的明文规则（`docs/v0.4/09_EVIDENCE_VERIFICATION.md:20`） | 新增 `Organisation` 层 + `Publisher.org_id`；`publisher_key_of` 改 `ORG:` 优先；接入别名与 `second_domains`；重标定 `0.45` | 是（或在 v0.6 新栈内实现并停用旧路径） |

### P1（严重：显著降低可用性/结论可信度，需在 Stage B–G 内解决）

| 编号 | 严重度 | 位置 file:line | 现象 | 影响 | 修复建议 | 需改生产代码 |
|---|---|---|---|---|---|---|
| B-01 | P1 | `internal/schema.py:38` | `retry_backoff_seconds: 60` **全仓仅此 1 处**，无任何读取点 | 无退避：任何瞬时故障直接计入 `consecutive_failures`，5 次即永久停用 | 接线（指数退避 + 抖动 + 分类重试）或删除配置以免运维误解 | 是 |
| B-02 | P1 | `services/collector_runner.py:84-91`；`api/sources.py:283-295` | 连续失败达 5 次即 `sub.enabled=False`，无半开探测、无自动恢复、无告警列表 | 200 源下反爬/5xx 偶发连击可批量打掉健康源；恢复只能手工 PATCH；实测已有 10 条 `PAUSED` SKIPPED job | 半开探测 + 自动恢复 + 失败源清单入运维视图 | 是 |
| B-03 | P1 | `research/tasks.py:259` vs `main.py:73-77` | `recover_after_restart()` **未接入启动路径**（全仓 `backend/app` 内只有定义处） | 重启后 `RUNNING` 任务悬挂；`budget_ledger` 中 `settled=0` 的预留不被冲销 ⇒ 预算台账与实际不符 | `main.py` 启动时调用 `recover_after_restart()` + `budget.reconcile_unsettled()` | 是 |
| B-04 | P1 | `processing/text.py:625-690` vs `services/collector_runner.py:94-117` | PDF 提取器实现完整，但 `_prepare_item` **不传 `pdf_bytes` 与 `content_type`**（本轮复检：`pdf_bytes` 仅出现在 `extract.py` 内） | 对 gov.uk 类"附件落地页"只能判 `partial`；PDF-only 源全部失败 | 把 `content_type`/`pdf_bytes` 从 `_prepare_item` 透传；同时让 `dataset_like` 在订阅链路生效 | 是 |
| B-05 | P1 | `config/adapters/*.yaml`（6 个，`content_selector` 0 个）；`extract.py:337-350` | L5 站点选择器层**覆盖 0/6**，恒为"无配置跳过" | 站点改版无兜底；selftest 中 L5 用例的 `chosen_method` 实际是 `trafilatura` ⇒ "选择器赢出"从未被真正验证 | 补 `content_selector` 并加"选择器命中率"遥测 | 否（配置 + 遥测） |
| B-06 | P1 | 全仓 `grep robots` **0 命中**（本轮复检） | 无 `robots.txt` 解析、无 `Crawl-delay`、无 `429 Retry-After` 处理（`sources.py:65-66` 仅把 429 打标为"限流"，`sources.py:329-331` 不产生退避） | 200 源规模化下的合规与封禁风险；礼貌性无法声称 | 实现 `robots.txt` 缓存 + `Crawl-delay` 尊重 + `Retry-After` 退避 | 是（新栈可） |
| B-07 | P1 | `collectors/http.py:66`（校验时解析）vs httpx 建连时二次解析；无端口判断（`http.py:81-87`） | **DNS rebinding TOCTOU**：校验一次、连接再解析一次，未钉住 IP；无端口白名单；无 Content-Type 校验（`:142-148`）；无 wall-clock 总时限 | 攻击域可先返回公网 IP 过检、再返回 `127.0.0.1`/云元数据；任意端口可请求；二进制响应被 `errors="replace"` 解码成垃圾条目 | 用自定义 transport 钉住已校验 IP；端口白名单（80/443）；Content-Type 白名单；总时限 | 是 |
| B-08 | P1 | `services/collector_runner.py:276` + `processing/dedup.py:50-74` | 近似去重仅在 `item.published_at is not None` 时执行；候选集 `LIMIT 200` **无 `ORDER BY`**（`dedup.py:66`） | 实测 361/2571（**14.0%**）文章完全跳过近似去重；候选集任取 ⇒ 结果不确定 | 用 `collected_at` 兜底 + 补 `(pub_id, published_at)` 复合索引 + `ORDER BY published_at DESC` + 正文分块指纹 | 是 |
| B-09 | P1 | `collectors/http.py:113` 只读 `settings.per_domain_interval_sec`（env=1.5）；DB 写的是 **1.0** | DB 配置项形同虚设 | 运维改限速无效；合规审计会按 DB 值误判 | 统一从 `settings_service` 读 DB 值 | 是 |
| B-10 | P1 | `collectors/rss.py:93` | `published_at = published or **updated**`；同时写入 `updated_at`（`:94`），无来源标记 | 被刷新的旧条目当成"新发生"；`BACKFILL`/`NEW` 判定错；弱信号 G6 失效（§4.7-4） | `updated` 只写 `updated_at`；`published` 缺失则留 NULL 并标 `precision=UNKNOWN` | 是 |
| B-11 | P1 | `services/collector_runner.py:248-265` | 不写 `published_at_source` / `published_precision` | 实测 2,298 NULL / 2,570 UNKNOWN ⇒ `dossier.py:68`、`homepage.py:76` 只能猜精度（§4.7-4） | 采集链路透传 `date_extractor` 的 `source`/`precision` | 是 |
| B-12 | P1 | `collector_runner.py:260`、`ingest.py:192`、`text.py:206-209`、`text.py:28-29` | 200k 截断；`strip_boilerplate` 全局去重改写偏移；12 个命名实体不做实体解码 | `quote_verifier` 可能以"引文未找到"的形式误报编造（§4.7-3）；实测当前 42 条 `char_end` 均 < 200k，属潜在风险 | 证据层保留"未截断原件"或记录截断标记；`strip_boilerplate` 改为保留偏移映射；引文核验前做实体解码 | 是 |
| B-13 | P1 | `quality/numcheck.py:65-76,79-95,98-100,117-118` | 日期分量放行、`_close` 容差与 ×100 互认、`strict=False` 放行 ≤30 无单位整数 | "数字可追溯"不能作为证据；编造小数字最常见形态被系统性放行（§4.7-5） | 报告口径改为"`suspect_tokens()` 待复核量"；证据层不引用"数字全部可追溯" | 否（文档）+ 是（弱化放行） |
| B-14 | P1 | `extract.py:190-194` + `collector_runner.py:96` + `extract.py:60-70` | 400 字符 HTML 门 → 200 字"合格"文本即判 `ok`，且 L1 命中即返回；`as_metadata()` **无调用方** | 摘要稿拿"完整正文"全部加分（§4.7-6）；`extract_method` 遥测丢失（实测仅 265/2571 有）⇒ 无法事后区分 | 合并 `ex.as_metadata()`；`ok` 需区分 `feed_fulltext` 与 `full_page`；订阅链路传 `dataset_like` | 是 |
| B-15 | P1 | `collector_runner.py:41,195` + `dedup.py:66,89` + `text.py:107-116` | 全局写锁串行 + 每篇新文章 `LIMIT 200` + `LIMIT 300` 次 `SequenceMatcher`（每次先 NFKC + 正则归一化） | 6,000 篇/轮 ⇒ 约 **300 万次**相似度计算全在单线程写锁内（A1 §10.3） | 指纹化（SimHash/MinHash + 倒排）+ 移出写锁 + 批处理 | 是 |
| B-16 | P1 | `collector_runner.py:327-333` + `internal/schema.py:126-135` + `0007_research.py:270-288` | FTS 双写：触发器 + 应用层 `fts_sync`，且每篇**新开一个 sqlite 连接**做 DELETE+INSERT+commit | 每篇 1 次连接 + 1 次提交；6,000 篇/轮 = 6,000 次 I/O 放大；与 `schema.py` 文件头"避免触发器黑洞"自相矛盾 | 二选一（保留触发器或去掉），批量化 | 是 |
| B-17 | P1 | `signals/scoring.py:138-147` vs `docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md:48`；`scoring.py:19-29` vs `04:49`；`docs/v0.5/06:130` | **文档与代码权重不一致**（文档 22/16/14/14/10/8/8/8；代码 17/20/10/15/10/10/8/10）；状态名不一致（`CANDIDATE/NEEDS_VERIFICATION` vs `CLUE/PENDING_VERIFICATION`）；"45% 折减"代码为 `×0.72`/`×0.70`；`06:130` 的状态码结论**与代码相反** | 审计结论被文档误导；跨版本比较基线不可信 | 修文档到代码事实；`45%` 出处标 `未确认` | 否（文档） |

### P2（一般：需登记，不阻断）

| 编号 | 严重度 | 位置 file:line | 现象 | 影响 | 修复建议 | 需改生产代码 |
|---|---|---|---|---|---|---|
| C-01 | P2 | `collector_runner.py:80-81,198-201` | `EndpointStatusHistory` 与 `CollectionJob` 每次运行各写一行，无保留策略 | 3,456 行 job/天起，无限增长 | 分区/归档 + TTL | 是 |
| C-02 | P2 | `collector_runner.py:363-366` | `due_subscriptions` 逐条 `s.get(Endpoint)` ⇒ N+1 | 200 源 = 201 SELECT/5min | 改 join + 复合索引 | 是 |
| C-03 | P2 | `api/sources.py:318-320` | 无 per-`ep_id` 在飞标记，调度与手工触发可并发采同一端点 | 重复下载与重复状态历史（实测历史表 423 行） | 加在飞锁 | 是 |
| C-04 | P2 | `collectors/base.py:24`（`guid`）vs `models.py:184-272`（无 `guid` 列）；`dedup.py:42-46` | `guid` 从不落库，所谓"guid 分支"实际是 `ep_id+original_url` 查重 | feed 稳定标识能力被浪费；"同 guid 不同 URL"无法识别 | `Article` 增 `guid` 列 + 唯一约束 | 是 |
| C-05 | P2 | `html_list.py:88`；`collector_runner.py:218-219` | HTML 采集无条件请求、无游标；`cursor` 只在非空时写、**从不置空** | 陈旧游标被继续当作起点（`未确认` 是否导致 clinicaltrials 重复拉同一页） | 游标显式置空语义 | 是 |
| C-06 | P2 | `extract.py:39`（200）vs `collector_runner.py:96`（400 HTML 字符） | 两处门槛口径不同（文本长度 vs HTML 长度） | L1 判定不可预测 | 统一为"提取后文本长度" | 是 |
| C-07 | P2 | `text.py:72-97`、`quality/lang.py:78`、`ingest.py:70-85` | **三套语言识别**；`text.detect_language` 把任何拉丁语系判 `en`；`kana>3 → ja` 抢占中文 | 实测 `en` 2,065/2,571（80.3%）可疑；混语页语言标签随链路漂移 | 统一到 `lang.detect`；加 kana/CJK 比例守卫 | 是 |
| C-08 | P2 | `collectors/http.py:45-56`、`providers.py:2005-2013` | 解码只看 `Content-Type`，缺失即 utf-8 + `errors="replace"`；无 BOM/`<meta charset>`/charset-normalizer | GBK/Big5 页整篇变 `\ufffd`，长度仍可能过 200 门 | 采用 `se_v06/detect.py:40-104` 的四段式 | 否（新栈已有） |
| C-09 | P2 | `time_model.py:62-65` vs 实测 | 110 篇 `published_at IS NULL` 但 `time_state != UNKNOWN_DATE` | 违反不变式，统计口径矛盾（成因 `未确认`） | 补不变式校验 + 数据修复 | 是 |
| C-10 | P2 | `scheduler/runner.py:389-396` | `pause()`/`resume()` 只改内存 flag；`stop()` 后 `_state["paused"]` 不复位 | 进程重启即丢失暂停状态 | 持久化到 DB | 是 |
| C-11 | P2 | `api/sources.py:124-143` | 每次订阅 listing 都全量 glob 并解析 `config/adapters/html_*.yaml` | 适配器增至上百时明显变慢 | mtime 缓存 | 是 |
| C-12 | P2 | `collectors/http.py:59-87` vs `research/providers.py:1816-1869` | **两套 SSRF 实现并存**，规则漂移（研究层更严） | `http://intranet/`、`*.local` 在采集层可能放行 | 合并为单一实现 | 是 |
| C-13 | P2 | 全仓 grep | 无 sitemap、无 JSON Feed 采集、无 JS 渲染、无邮件 | 部分信源类型不可接入 | 按信源类型分批补 | 否（新栈） |

---

## 6. 对 v0.6 的输入结论（面向 Stage B–G 与 Antigravity 集成）

1. **不要把"扩到 200 源"实现为参数调优。** 供给（12/tick）、分配（`sorted(ep_id)`）、失败语义（折叠为 `NETWORK_ERROR` + 永久停用）三者互锁，任一处单独放开都会把拥塞推到下一层。
2. **Stage B 的第一优先级是组织级身份层（`Organisation`）**，不是采集器数量。没有它，200 源的 `independent_source_count` 与 `publisher_entropy` 在数学上不可信，Stage F/G 的一切信号结论都将继承该偏差。
3. **调度必须改为队列化 + 优先级 + 最久未采优先 + 在飞标记**，并把 `frequency_minutes` 的语义从"静态配置"改为"由源产出率与失败率自适应"。目标约束写入验收：200 源、平均间隔 ≤30 分钟、无尾部饥饿。
4. **`source_identity` 必须在入库时同步落库**，`AID:` 兜底必须消除；同时把 `extract_method` 遥测接上（`as_metadata()`），否则 v0.6 无法证明自身相对 v0.5 的改进。
5. **证据链的前提是"文本不被静默改写"**：需要明确记录截断标记、保留偏移映射（或保存原件），并让引文核验在实体解码后比较。否则 `quote_verifier` 的 100% 只是"自洽"，不是"正确"。
6. **Antigravity 集成的输入契约应包含：`org_id`、`source_tier`、`material_key`、`published_at` + `published_precision` + `published_at_source`、`extraction_status` + `extraction_method`、失败类型枚举**。这六项是 v0.5 缺失或失真的字段，缺一项都会让下游重算。
7. **失败类型必须成为一等公民**：`ACCESS_RESTRICTED`/`AUTH_REQUIRED`/`PAID_REQUIRED`/`TIMEOUT`/`RATE_LIMITED` 要能独立统计并被运维看见；封禁源不能与网络抖动共用同一个计数与同一条自动停用路径。
8. **合规基线需在 v0.6 内补齐**：`robots.txt`/`Crawl-delay`/`Retry-After`/端口白名单/已校验 IP 钉住（TOCTOU）。这些不是"加分项"，而是 200 源规模下的准入条件。
9. **下游吞吐是扩容的共同约束**：`event_cluster` 576 篇/天、弱信号全表扫描（180 分钟）、AI L2/L3 108 次/小时。采集侧任何提速必须与这三项同步规划，否则 200 源的产出会沉积为"未聚类存量"，反向加剧 §4.7-1。
10. **文档必须先对账**：`docs/v0.5` 的权重表、状态名、`45%` 折减、`06:130` 的状态码结论均与代码不符（B-17）。v0.6 的验收报告若引用 v0.5 数字，需同时注明口径与代码行号。

---

## 7. 证据索引（file:line 汇总）

| 主题 | file:line |
|---|---|
| 采集契约 | `collectors/base.py:13-48`（`CollectedItem` `:13-30`，`guid` `:24`；`CollectorResult` `:33-48`） |
| RSS | `collectors/rss.py:53-111`（`name` `:54`，304 `:64-67`，`feedparser` `:71`，`limit=60` `:80`，日期 `:93`，空条目→PARSE `:103-108`） |
| HTML 列表 | `collectors/html_list.py:7-21`（规格）、`35-41`（`BLOCK_MARKERS`）、`43-68`（日期）、`71-154`、`77-79`（`CONFIG`）、`88`（无条件请求）、`102-107`（阻断探测）、`151-153`（空→ok） |
| API 适配器 | `collectors/api_adapters.py:82-117`、`121-170`、`174-227`、`231-279`、`283-334`、`337-342`、`350-393`、`397-441`、`444-467` |
| HTTP / SSRF / 限速 | `collectors/http.py:23`、`26-32`、`45-56`、`59-87`、`90-107`、`112-118`、`120-158`、`161-168` |
| 采集运行器 | `services/collector_runner.py:41`（`WRITE_LOCK`）、`43-47`（`STATE`）、`69-81`、`84-91`、`94-117`、`120-141`、`126`、`186-192`、`195-203`、`213-219`、`221-231`、`236-247`、`248-265`、`266-270`、`276-285`、`288-305`、`327-333`、`341-356`、`359-376` |
| 调度 | `scheduler/runner.py:68-92`（锁）、`95-108`（`limit=12`）、`328-333`、`361-362`、`375-396`；`log` 未定义 `:251,267,282,300` |
| 模型 | `models.py:5-15`、`32-66`(Publisher)、`69-100`(Channel)、`103-139`(Endpoint)、`166-181`(Subscription)、`184-272`(Article，`:226-227` identity、`:271` 唯一约束)、`323-352`(Job/History)、`423-431`(PublisherAlias) |
| 配置/设置 | `config.py:64-71`、`82-119`；`internal/schema.py:33-43`、`126-135`；`services/settings_service.py:12-31` |
| 去重 | `processing/dedup.py:25-27,30-47,50-74,66,77-98,89`；`processing/text.py:14-16,32-46,100-111,114-116` |
| 抽取 | `processing/extract.py:4-15,35-40,46-70,76-179,185-202,221-226,232-240,255-265,268-278,281-298,301-310,313-322,325-334,337-350,352-358,364-371,384-400,403-420,423-435` |
| 文本工具 | `processing/text.py:49-58,61-69,72-97,137-156,159-167,170-181,184-213,216-234,237-253,256-298,320-350,353-403,406-425,437-532,535-581,584-608,611-622,625-690` |
| 质量层 | `rules.py:20-48`；`quality/lang.py:10,69-114`；`time_model.py:25-37,46-76`；`numcheck.py:65-76,79-95,98-100,117-135`；`value.py:277-429,356-360,391-394,409,432-468,629-720`；`assess_service.py:83-84,98-121` |
| 日期 | `research/date_extractor.py:33,47-66,103-110,295-337,340-369,372-398,401-488,491-508,511-536,539-676` |
| 引文核验 | `research/quote_verifier.py:7,81-121,134-144,147-169,387-608,410-417,551-558` |
| 身份 | `events/source_identity.py:28-79,82-101,104-131,113-126,134-203,184-196,206-217,220-230,233-260,263-288,291-391,349-358,394-429` |
| 事件 | `events/cluster.py:28-29,463-512,496,516-543`；`events/dossier.py:86-120,115-116,136-142`；`events/matching.py:25-31,294-343,358-397` |
| 弱信号 | `signals/detector.py:274-283,286-312,315-325,359-371,434-471,462-465,476-496,575-618,583-589,610-630,643-670,820-834`；`scoring.py:19-29,58-100,138-172,200-229`；`falsifier.py:25-58,237-245,330-337`；`service.py:26-37,54-165,214-217` |
| 研究/预算/任务 | `research/sources.py:7,69-70,251-285,288-435,517-518,521-683,557-559,578-590,686-692,707-756,759-781`；`providers.py:1709-1737,1816-1869,1891-1911,1914-2027,2049-2109`；`budget.py:60-85,115-172,220-227,284-356,379-407`；`tasks.py:24-39,146-213,230-286,318-407`；`ingest.py:70-85,133-134,163-208`；`pipeline.py:488,968-975,1059`；`loop.py:26-30,248-251,379-402` |
| API | `api/sources.py:16-17,124-143,183-237,240-280,283-295,308-320`；`api/workspace.py:145-199,212-229,232-241` |
| 导入/迁移 | `internal/import_sources.py:36-37,62-89,105,150-153,168-175,221-272`；`migrations/versions/0006_events.py:19-116`；`0007_research.py:168-199,247-261,268-288,292-305`；`0009_v042_core_fixes.py:20-64` |
| 启动 | `main.py:71-78`（无 `recover_after_restart`） |
| 文档对账 | `docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md:41,48,49`；`docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md:52,60,62,76-78,126,130`；`docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md:11,13,32`；`docs/v0.4/09_EVIDENCE_VERIFICATION.md:20-23`；`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:10-15,57-63,65-77` |
| 证据文件 | `evidence/v0.5/search_benchmark_36q_{before,after}.json`（`fetch_probe`）；`evidence/v0.2.1/extraction_layer_selftest.json`（15/0；`adapters_with_content_selector: 0`） |

---

## 8. 本审计的局限

1. **未做运行期验证**：本报告**没有**启动采集、没有并发实验、没有计时，**未做任何形式的压测**。§4.3 中所有"200 源"的量值都是"源码常量 + 算术推演"，若真实环境存在代码未体现的瓶颈（网络抖动、DNS 缓存、SQLite 锁等待、代理），实际结果会更差而非更好，但**幅度未测量**。
2. **未做逐源失败率统计**：`error_type` 只有 14 条历史累计记录（A1 实测）。本报告只能说明"错误类型如何产生、如何被处置"，**不能**说明"哪类源最常失败"。
3. **部分结论是代码推断而非运行确认**：`clinicaltrials` 陈旧游标是否导致重复拉页、`_throttle` 无锁下的实际同域并发、Windows vs Linux 上十进制 IP 的解析差异、`100.64.0.0/10` 与 IPv6 映射的边界行为，均标为 `未确认`（A1 §4.2、A3 §11）。
4. **连库项未全部复核**：A3 §11 列出的 15 条信号分布、最低熵 0.4506、1,410 个事件回填率 100% 等，本报告采信 A3 的 `未复核` 标注，未再次连接数据库。
5. **`55.56% (10/18)` 的口径要说清**：它是 `scripts/v05_search_bench.py:186-218` 的 `fetch_probe` 抽样值，度量对象是 `providers.fetch_page()`（`chars >= 200`），**不是** `extract_article()` 的 `ok` 率，且与 before 快照分母不同（11 vs 18）**不可比**（A2 §2.1）。库内"完整正文率"另有口径：**1,447/2,571 = 56.28%**（实测，分母含 partial/failed/FILTERED/duplicate_of，不做剔除）。两者不可混用，本报告不据此宣称任何改进或退步。
6. **`strategy` 层面未审**：信源选择策略（哪些域该采、`tier` 打分是否合理）、`config/adapters/*.yaml` 的选择器质量、前端呈现口径均不在本次范围。
7. **未审 v0.6 新栈**：`research/v0.6/source_engineering/src/se_v06/` 只确认了能力存在（adapter 拆分、四段式解码、PDF 适配层），未做代码级审计，不能据此评估其质量。
8. **本审计未修改任何生产代码**，也未提交任何修复建议的实现；§5 的"需改生产代码"仅为影响面判断，不代表已在任何分支实现。
