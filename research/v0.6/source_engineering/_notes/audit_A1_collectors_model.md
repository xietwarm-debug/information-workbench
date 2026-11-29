# 审计 A1：采集子系统与信源模型（collectors / source model）

- 仓库：`E:\Work\search\information-workbench`，分支 `research/v0.6-source-engineering`
- 审计方式：只读。全部结论来自源码逐行阅读；凡涉及运行时事实的，用只读方式查 `data/runtime/workbench.db`（`mode=ro`）核对，并在文中标注“实测”。
- 审计范围（均全文读过）：`backend/app/models.py`、`config.py`、`db.py`、`collectors/{base,http,rss,html_list,api_adapters}.py`、`services/collector_runner.py`、`processing/dedup.py`、`processing/text.py`（dedup 的全部依赖函数都在这里）、`internal/{import_sources,schema}.py`、`api/sources.py`、`migrations/versions/{0001,0004,0006,0007,0008,0009}*.py`。
- 为回答“接线在哪里”，额外读了：`scheduler/runner.py`、`api/workspace.py`（采集触发入口）、`services/settings_service.py`、`processing/rules.py`、`events/source_identity.py`、`research/sources.py`、`research/providers.py`（仅 SSRF/限速相关段落）。
- 标注约定：**实测** = 只读查询了运行库；**未确认** = 代码不能给出确定结论。

实测基线（当前库，只读）：

| 指标 | 值 |
|---|---|
| subscriptions 总数 / 启用 | 75 / 71 |
| 按 collector | rss 64、html 6、api 5 |
| 按 frequency_minutes | 1440×30、720×18、240×16、360×5、30×4、2880×2 |
| endpoint 总数 | 2985（Phase 1 镜像，其中 `NOT_VERIFIED` 2908） |
| articles | 2571（`published_at IS NULL` 361 篇 = 14.0%；`duplicate_of` 75；`relation_group` 6） |
| collection_jobs 的 error_type 分布 | `ADAPTER` 4、`HTTP` 3、`DNS` 2、`INTERNAL` 2、`PARSE` 2、`NETWORK` 1，另有 `PAUSED` 10（SKIPPED） |
| DB 内 `app_settings.collection` | `{"max_concurrency":4,"per_domain_interval_sec":1.0,"default_frequency_minutes":360,"retry_backoff_seconds":60,"max_consecutive_failures":5,"fetch_body":true,"max_body_fetch_per_run":3}` |

---

## 1. 今天真正实现的采集机制

只有 **三条** 采集路径，全部收敛到同一个契约 `CollectedItem` / `CollectorResult`（`backend/app/collectors/base.py:13-48`），并由唯一入口 `collector_runner.run_one()` 落地（`backend/app/services/collector_runner.py:120`）。

### 1.1 RSS / Atom

- 入口：`RssCollector.collect()`，`backend/app/collectors/rss.py:53-111`；类声明 `name = "rss"`（`rss.py:54`）；实例化在 `collector_runner.py:39`（`RSS = RssCollector()`）。
- 解析器：`feedparser.parse(res.content)`（`rss.py:71`）→ 支持 RSS 2.0 / RDF / Atom。
- 配置旋钮（只有两个，且第二个只是打标）：
  - `max_items`，默认 60：`limit = int(cfg.get("max_items") or 60)`（`rss.py:80`）；
  - `content_type_hint`（直接写进 `CollectedItem.content_type_hint`，`rss.py:101`）。
- 行为要点：
  - 304 视为“无新内容”，不是错误（`rss.py:64-67`，`from_cache=True`）；
  - `status >= 400` → `error_type="HTTP"`（`rss.py:68-70`）；
  - 无条目 → `PARSE`，bozo 时把 `bozo_exception` 拼进消息（`rss.py:72-78`）；
  - 条目缺 title 或 link 直接跳过（`rss.py:84-85`）；全部被跳过时返回 `PARSE`（`rss.py:103-108`）；
  - 日期：`published_parsed or updated_parsed`，解析失败留 `None`，绝不用采集时间顶替（`rss.py:93`）；
  - 正文：`content:encoded` 优先，回退 `summary/description`（`rss.py:43-50`），`sanitize_html(...)[:200000]`。
- 限制（读代码可见）：
  - **不支持 JSON Feed**（`feedparser` 只吃 XML；JSON Feed 识别只存在于候选信源探测 `research/sources.py:226-230`，采集器未复用）。
  - 无分页、无 `since`/`since_id`、无鉴权头、无 cookie。
  - 只有当 feed 自带 `content` 时才有全文；否则靠上层再抓原文。

### 1.2 HTML 列表页（配置驱动）

- 入口：`HtmlListCollector.collect()`，`backend/app/collectors/html_list.py:71-154`；`name = "html"`（`html_list.py:72`）；实例化 `collector_runner.py:40`。
- 配置旋钮（文件头注释即规格，`html_list.py:7-19`）：`list_selector`、`item_selector`（**必填**）、`title_selector`、`link_selector`、`date_selector`、`summary_selector`、`date_formats`、`max_items`（默认 30）、`max_pages`（默认 1）、`next_selector`、`url_pattern`、`base_url`、`content_type_hint`。
- 硬性前置：没有 `item_selector` 直接 `error_type="CONFIG"`（`html_list.py:77-79`）；API 层同样拒绝无适配器的 listing 订阅（`backend/app/api/sources.py:255-264`，返回 422 `NEEDS_ADAPTER`，注释称“Phase 1 里约 83% 的入口属于这一类”）。
- 阻断探测：`BLOCK_MARKERS` 十项 → `ACCESS_RESTRICTED` / `AUTH_REQUIRED` / `PAID_REQUIRED`（`html_list.py:35-41`），仅在“命中的词出现在前 8000 字符且整页 < 20000 字节”时生效（`html_list.py:102-107`）——这是为避免把正文里偶发的 “access denied” 误判为整页拦截。
- 限制：
  - **完全不做条件请求**：翻页时调用 `fetcher().get(page_url)`，不传 etag/last_modified（`html_list.py:88`）。
  - **没有分页游标**：每次从第 1 页重新爬 `max_pages` 页（`html_list.py:86-150`），增量完全靠入库去重。
  - 不执行 JS、不带 cookie、不登录（注释明确“绝不绕过”，`html_list.py:21`）。
  - 日期解析是启发式（`DATE_PATTERNS` 11 种格式 + 一个 `20xx` 正则兜底，`html_list.py:43-68`）。
  - `max_items` 是**每页**截断（`html_list.py:112`），多页时总量是 `max_items × max_pages`。
  - 解析不出条目时返回 `ok=True, items=[]` + note“可能需要更新选择器”（`html_list.py:151-153`）→ 入库表现为 `EMPTY`，**不会**自动转成 `ADAPTER_NEEDED`，选择器腐烂在状态面板上是不可见的。

### 1.3 JSON / XML API 适配器（6 个）

- 入口：`BaseApiAdapter.collect()`，`backend/app/collectors/api_adapters.py:82-117`；注册表 `ADAPTERS`（`api_adapters.py:337-342` + 后补的 `hal`/`biorxiv`：`api_adapters.py:444-445`）；按 URL 主机名兜底匹配 `API_HOST_MAP`（`api_adapters.py:447-455`）+ `adapter_for_url()`（`api_adapters.py:458-467`）。
- 已实现的 6 个：`arxiv`（Atom/XML，`api_adapters.py:121-170`）、`datacite`（JSON，`api_adapters.py:174-227`）、`zenodo`（JSON，`api_adapters.py:231-279`）、`clinicaltrials`（JSON v2，`api_adapters.py:283-334`）、`hal`（JSON，`api_adapters.py:350-393`）、`biorxiv`（JSON，`api_adapters.py:397-441`）。
- 共同旋钮：`max_items`（各默认 20，biorxiv 30）、`days`（arxiv 3、datacite/zenodo/hal 7、clinicaltrials 14、biorxiv 3）、`query`/`categories`/`keywords`/`status`/`communities`/`server`/`client_id`，以及 `default_config` 合并逻辑（`api_adapters.py:71-74`）。
- 错误映射：需要 key 而没配 → `AUTH`（`api_adapters.py:85-87`）；`status>=400` → `HTTP`；`ET.ParseError`/`json.JSONDecodeError`/`KeyError|TypeError|ValueError` → `PARSE`（`api_adapters.py:103-113`）；0 条 → `ok=True` + note（`api_adapters.py:114-116`）。
- 限制：
  - 相对时间窗在**请求时**用 `now - days` 现算（如 `api_adapters.py:140`、`186`、`243`、`295`），不使用“上次成功采集时间”，所以调度抖动会漏窗或重窗。
  - 不发送 ETag/Last-Modified（`collect()` 签名收了 `etag/last_modified` 但函数体完全没用，`api_adapters.py:82-117`）。
  - 分页游标是**页码/偏移**，不是 `since_id`。
  - `time.sleep(self.rate_limit_sec)` 在请求前无条件睡眠（`api_adapters.py:93`），即使马上会 304/失败也照睡。

### 1.4 未实现的机制（逐项确认）

| 机制 | 结论 | 证据 |
|---|---|---|
| Sitemap / sitemap.xml | **无** | 全仓 `grep -i "sitemap"` 在 `backend/app` 下 0 命中 |
| PDF 采集 | **有函数、无接线** | `extract_pdf_text()` 存在于 `processing/text.py:625-690`，只被 `extract.extract_article(pdf_bytes=...)`（`processing/extract.py:384-397`）调用；而采集层只调用 `extract.from_webpage(url, res.text)`（`collector_runner.py:106`），从不传 `pdf_bytes`；`extract_article(` 在 `backend/app` 内除 `extract.py` 自身外 **0 处调用** |
| JS 渲染（Playwright/Selenium/headless） | **无** | 全仓 `grep -i "playwright|selenium|puppeteer|headless|chrome"` 0 命中；只有 `page_diagnose()` 的 `js_shell`/`js_likely` **诊断标记**（`processing/text.py:604-606`） |
| Email / 邮件列表 | **无** | `grep -i "imaplib|poplib|smtplib"` 0 命中 |
| 定时发布日历（scheduled publication calendar） | **无采集侧实现** | `Article.scheduled_publish_at` 字段存在（`models.py:252`），但采集层不读不写；`time_state` 只由规则引擎评估 |
| robots.txt / Crawl-delay | **无** | `grep -i "robots|crawl_delay"` 在 `backend/app` 下 0 命中 |

> 另有第四条路径，但它**不是采集器**：`research/sources.py` 的候选信源探测（`probe_url` `sources.py:251`、`verify_candidate` `sources.py:288`、`verify_pending` `sources.py:759`）会真实抓 HTML/feed 判断“有没有可用 RSS”，但它只写 `source_candidates`，不写 articles；它走的是 `research/providers.py:fetch_html/fetch_page`（与采集器不同的第二套 HTTP 实现）。

---

## 2. “source”的完整数据模型

### 2.1 四层结构（Publisher → Channel → Endpoint → Subscription）

**A 层是 Phase 1 只读镜像**，文件头明确“运行时**不修改**其原始字段”（`models.py:5-7`）。

#### Publisher（机构，`models.py:32-66`）
主键 `pub_id String(16)`。字段：`name / name_local / type / country / region / lang / homepage / domain / second_domains / subdomain / background / interest_note / source / n_channels / n_endpoints / n_verified_channels / n_manual_channels / tier_top(String(4)) / score(Float) / best_channel / best_channel_score / publisher_status / homepage_status / homepage_checked_at / evidence / imported_at`。
索引：`domain`、`region`、`score`、`type`（`models.py:65-66`）。
- `type` 是自由字符串（无枚举约束），`tier_top` 形如 `L1..L5`（枚举校验只在导入脚本里：`internal/import_sources.py:153` `valid_tier = {"L1","L2","L3","L4","L5"}`）。
- “信任”在这里的表示是 `tier_top` + `score` + `best_channel_score` + `evidence`，**没有**独立的 trust/independence 数值字段。

#### Channel（渠道/栏目，`models.py:69-100`）
主键 `ch_id String(16)`，外键 `pub_id`（`ondelete=CASCADE`）。字段含 `channel_name / content_type(String(40)) / url / lang / tier(String(4), NOT NULL) / tier_reason / update_freq(String(20)) / access / domain / subdomain / n_endpoints / n_ok_endpoints / status(String(40))`，以及 8 个分项评分 `s_original / s_authority / s_update / s_verifiable / s_unique / s_collect / s_stability / s_access`、`score`、`latest_item`（`models.py:76-97`）。
值得注意：`s_authority`、`s_unique` 是**静态打分**（Phase 1 给的），不随采集演进。

#### Endpoint（采集入口，`models.py:103-139`）
主键 `ep_id String(16)`；FK `ch_id`；`pub_id`（普通列 + 索引，无 FK）。
- `kind String(10), NOT NULL` —— 注释枚举为 `rss / api / listing / homepage`（`models.py:111`）。
- `status String(40), NOT NULL` —— Phase 1 原始验证状态，**不可被运行时改写**（`models.py:118-119`）。实际枚举值由导入脚本校验（`import_sources.py:150-152`）：`VERIFIED_ACTIVE / VERIFIED_LOW_FREQUENCY / VERIFIED_MANUAL / AUTH_REQUIRED / PAID_REQUIRED / ADAPTER_REQUIRED / ACCESS_RESTRICTED / UNVERIFIED / INACTIVE / INVALID`。
- 运行时健康状态（与上面严格分离，`models.py:126-134`）：
  - `collection_state String(30) default "NOT_VERIFIED"`；
  - `consecutive_failures Integer default 0`；
  - `last_run_at`、`last_success_at`（DateTime）、`last_error Text`；
  - **`etag String(300)`、`last_modified String(120)`、`cursor String(300)`**（`models.py:132-134`，注释“API 增量游标”）。
- 约束/索引：`UniqueConstraint("url","kind", name="uq_endpoint_url_kind")`（`models.py:138`）、`Index("ix_endpoint_state","collection_state")`（`models.py:139`）。
- **没有** 单入口并发锁、没有 next_due_at、没有 per-endpoint rate limit、没有 auth 字段（key 只能塞 `Subscription.config`）。

#### Subscription（运行时订阅，`models.py:166-181`）
`ep_id`（FK，**unique**）、`ch_id`、`pub_id`、`enabled`、`frequency_minutes Integer default 360`（`models.py:174`）、`priority Integer default 100`（注释“数字越小越优先”，`models.py:175`）、`collector String(20)`（`rss/api/html`）、`adapter String(60)`、`config JSON`（选择器等）、`created_at/updated_at/note`。
- 轮询参数**只在这里**（`frequency_minutes`），`Endpoint.update_freq` / `Channel.update_freq` 只是 Phase 1 的字符串，运行时不使用（`due_subscriptions` 只读 `Subscription.frequency_minutes`，`collector_runner.py:374`）。
- 实际频率映射在导入时写死：`FREQ_BY_UPDATE = {"realtime":30,"daily":240,"weekly":720,"monthly":2880,"quarterly":10080,"annual":43200,"irregular":1440}`（`import_sources.py:36-37`）。

### 2.2 是否有 publisher / organization / channel / source group 概念

- **publisher（机构）**：`Publisher`。
- **channel（栏目/渠道）**：`Channel`（挂在 publisher 下）。
- **source group（信源分组）**：**没有**采集侧的分组实体。存在的近似物：
  - `Topic.pub_ids`（JSON 列表，`models.py:381`）——按主题聚合机构，不是分组实体；
  - `PublisherAlias`（`models.py:423-430`，`alias + pub_id + source + confirmed`）——用于“疑似同一机构的不同 pub_id”，导入时只**记录不建议合并**（`import_sources.py:168-175`，且 `confirmed` 默认 False）。
- **organization 作为独立实体**：只有事件层的 `entities`（`migrations/versions/0006_events.py:105-116`，含 `entity_type` 默认 `ORGANIZATION`、`publisher_id String(20)` 弱关联），属于事件/事实层，不属于采集层。

### 2.3 独立性 / 重复 / “家族”关系

采集层本身**只有 URL 级去重**；独立性是事件层补的：

- `Article.source_identity String(64)` + `source_identity_kind String(24)`（`models.py:226-227`，注释“同一原始材料只算一个独立来源”），索引 `ix_articles_source_identity`（`migrations/versions/0007_research.py:302`）。
  - 取值生成逻辑在 `events/source_identity.py:134-203`：`DOI:… / ARXIV:… / REPRINT:<sha1 前24位> / URL:<host>:<sha1(path)前16位> / TITLE:<fingerprint> / UNKNOWN:<id>`；`REPRINT` 判定要剥离电头（`_EN_WIRE_PREFIX_RE` `source_identity.py:43-52`、`_ZH_DATELINE_PREFIX_RE` `53-60`）后取正文前 350 个规范化字符的 sha1，并要求三元组多样性 ≥15/≥28（`192-196`）。
  - **关键接线缺口**：订阅采集（`collector_runner.run_one`）**不计算** `source_identity`；只有事件统计（`compute_event_counts`，`source_identity.py:349-358`）与主动研究入库（`research/ingest.py:179`）才算。实测库中 2571 篇里有 2544 篇已填（说明是事件流水线事后回填的），但任何新采集文章在进入事件聚类前都是 NULL。
- 文章级重复标记：`Article.duplicate_of Integer`（`models.py:232`，自关联 id）与 `Article.relation_group String(40)`（`models.py:233`，跨机构“相关组”）。
- 事件级独立性计数：`events.independent_source_count`、`primary_material_count`、`verified_evidence_count`、`parent_event_id`、`series_key`（`migrations/versions/0006_events.py:41`；`0009_v042_core_fixes.py:27-36`），算法是 `(material_key, publisher_key)` 上的最大二分图匹配（`events/source_identity.py:233-260`）。
- 主张级传播分组：`event_claims.independent_support_count`、`propagation_group`（`0006_events.py:94-95`）。
- 研究缺口级：`evidence_discoveries.independence_group`、`is_independent`（`migrations/versions/0007_research.py:175-176`）。
- 候选源级：`source_candidates.duplicate_of String(32)`（`0007_research.py:196`）。

---

## 3. 失败分类（error_type）与重试/退避

### 3.1 生产者与取值全集

`FetchError` 自带 `error_type`（`collectors/http.py:26-32`，注释里列了 `NETWORK / DNS / TIMEOUT / HTTP / TOO_LARGE / BLOCKED / PARSE`）。实际代码中出现过的**全部**取值：

| error_type | 产生处（file:line） | 触发条件 |
|---|---|---|
| `DNS` | `collectors/http.py:68` | `socket.getaddrinfo` 抛 `gaierror` |
| `BLOCKED` | `collectors/http.py:84`、`86` | 非 http/https；或解析到私有/保留地址 |
| `TIMEOUT` | `collectors/http.py:155` | `httpx.TimeoutException` |
| `NETWORK` | `collectors/http.py:157`、`158` | 其他 `httpx.HTTPError`；重定向超过 5 次 |
| `TOO_LARGE` | `collectors/http.py:146` | 流式累计超过 `max_response_bytes` |
| `HTTP` | `collectors/rss.py:69`、`html_list.py:97`、`api_adapters.py:100` | `status >= 400`（html 另含 401/403/429/451，`html_list.py:95`） |
| `PARSE` | `rss.py:76`、`rss.py:104`、`api_adapters.py:106/109/112` | feed 无条目 / 条目全缺 title|link / XML / JSON / 字段结构不符 |
| `CONFIG` | `collectors/html_list.py:78` | 缺 `item_selector` |
| `AUTH` | `api_adapters.py:86` | `requires_key` 且未配 key（当前 6 个适配器 `requires_key=False`，**实测未触发**） |
| `ACCESS_RESTRICTED` | `html_list.py:35-41` → `105` | 命中 captcha / cf-challenge / 403 forbidden 等标记 |
| `AUTH_REQUIRED` | `html_list.py:38-39` → `105` | “sign in to continue” 等 |
| `PAID_REQUIRED` | `html_list.py:39` → `105` | “subscriber-only / subscribe to read” |
| `ADAPTER` | `collector_runner.py:148` | 没有匹配的采集器/适配器 |
| `PAUSED` | `collector_runner.py:164` | 订阅已停用（job.status=SKIPPED） |
| `INTERNAL` | `collector_runner.py:207` | 采集器抛异常（`traceback.print_exc()` 后归类） |
| `UNKNOWN` | `collector_runner.py:223` | `result.error_type` 为空时的兜底 |

### 3.2 状态映射的漏洞（可验证的缺陷）

`STATE` 映射表只有 10 个键（`collector_runner.py:43-47`）：

```python
STATE = {
    "OK": "OK", "EMPTY": "EMPTY", "LOW_FREQUENCY": "LOW_FREQUENCY", "NETWORK": "NETWORK_ERROR",
    "AUTH": "AUTH_ERROR", "PARSE": "PARSE_ERROR", "RESTRICTED": "RESTRICTED",
    "ADAPTER": "ADAPTER_NEEDED", "CONFIG": "ADAPTER_NEEDED", "PAUSED": "PAUSED",
}
```

`state = STATE.get(result.error_type or "", "NETWORK_ERROR")`（`collector_runner.py:226`）导致：

- `DNS`、`TIMEOUT`、`HTTP`、`TOO_LARGE`、`BLOCKED` 全部被记为 **`NETWORK_ERROR`**（`collection_jobs.error_type` 仍保留细粒度，但 `endpoint.collection_state` 失真）；
- **`RESTRICTED` 分支永远不可达**：没有任何代码产生 `error_type="RESTRICTED"`，html_list 产生的是 `ACCESS_RESTRICTED/AUTH_REQUIRED/PAID_REQUIRED`，三者都不在映射表里 → 一律落到 `NETWORK_ERROR`。`api/workspace.py:235-237` 与 `api/sources.py:16-17` 却把 `RESTRICTED` 当作有效状态来统计/筛选。
- `LOW_FREQUENCY` 同样是**死状态**：只在映射表与 `_record_state` 白名单里出现（`collector_runner.py:44,73`），没有任何采集器会产生它。
- 实测印证：`collection_jobs` 里出现 `HTTP`/`DNS`/`NETWORK`/`PARSE`/`INTERNAL`/`ADAPTER`/`PAUSED`，而 `endpoint.collection_state` 只有 `ADAPTER_NEEDED/EMPTY/NETWORK_ERROR/NOT_VERIFIED/OK/PARSE_ERROR` —— **没有一个 `RESTRICTED`，也没有一个 `AUTH_ERROR`**。

### 3.3 重试/退避：**不存在**

- 配置里有 `"retry_backoff_seconds": 60`（`internal/schema.py:38`，实测 DB 里也写着 60），但**全仓 grep 只在这一行出现**，没有任何代码读取它 → 无退避。
- 采集层没有任何 retry 循环：`run_one` 调一次 `collect()`，失败即记失败（`collector_runner.py:176-183`、`221-231`）。
- 唯一近似“退避”的机制是**连续失败即永久停用**：

```python
def _maybe_autopause(s, ep, sub, coll):
    max_fail = int(coll.get("max_consecutive_failures", 5) or 5)
    if sub is not None and sub.enabled and (ep.consecutive_failures or 0) >= max_fail:
        sub.enabled = False
```
（`collector_runner.py:84-91`）

  ——阈值 5，命中后写一条 `state="PAUSED"` 历史；恢复只能靠 `PATCH /api/v1/sources/subscriptions/{id}` 手动 `enabled=True`（`api/sources.py:283-295`）。**没有半开探测、没有指数退避、没有抖动。**
- 对比：AI 侧有熔断退避 `backoff = cooldown * (2 ** max(0, st.breaker_level - 1))`（`analysis/governor.py:139-140`）——采集侧没有对应物。

---

## 4. SSRF 防护（`collectors/http.py`）

### 4.1 已实现的检查（逐条）

1. **协议白名单**：`if p.scheme not in ("http", "https"): raise FetchError("BLOCKED", ...)`（`http.py:83-84`）。
2. **空主机名拒绝**：`if not h: return True`（`http.py:60-62`）。
3. **字面量黑名单**：`PRIVATE_HOSTS = {"localhost", "metadata.google.internal", "metadata", "instance-data"}`（`http.py:23`），命中即拒（`63-64`）。
4. **DNS 解析后逐 IP 判定**：`socket.getaddrinfo(h, None)`（`http.py:66`），对每个返回 IP 用 `ipaddress.ip_address` 判 `is_private / is_loopback / is_link_local / is_reserved / is_multicast / is_unspecified`（`http.py:75-77`），任一命中即拒。
5. **手动逐跳重定向 + 每跳复检**：`httpx.Client(follow_redirects=False, max_redirects=0, ...)`（`http.py:102`），循环 `for _hop in range(6)`（`http.py:132`），每跳 `if settings.block_private_networks: validate_url(nxt)`（`http.py:137-139`）。
6. **流式大小上限**：边读边累计，超过 `settings.max_response_bytes` 立刻抛 `TOO_LARGE`（`http.py:142-148`），默认 5,000,000 字节（`config.py:67`）。
7. **超时**：`timeout=self.timeout`（默认 25s，`config.py:66`；`http.py:99`）。
8. **不发送密钥**：模块注释明确“采集请求与 AI 请求使用不同的客户端”，客户端只设 `User-Agent` / `Accept` / `Accept-Language`（`http.py:8`、`103-106`）。
9. **总开关**：`settings.block_private_networks`（默认 `True`，`config.py:71`）。

### 4.2 读代码可识别的缺口

| 缺口 | 证据 | 影响 |
|---|---|---|
| **DNS rebinding（TOCTOU）** | `_is_blocked_host` 在 `validate_url` 里解析一次（`http.py:66`），httpx 建连时**再次**独立解析；没有把已校验 IP 钉住（无自定义 transport / 无 `socket` 替换 / 无 Host→IP 映射） | 攻击域可先返回公网 IP 通过校验、再返回 `127.0.0.1` 或云元数据地址 |
| **无端口白名单** | 全函数无 `p.port` 判断（`http.py:81-87`） | `http://public.example:22/`、`:6379/`、`:11211/` 等任意端口都可请求 |
| **无 Content-Type 校验** | 只按字节数限幅（`http.py:142-148`），`Accept` 里带 `*/*;q=0.5`（`http.py:105`） | RSS/HTML 采集器会把任意类型（二进制、PDF、压缩包）当文本解码：`FetchResult.text` 用 `errors="replace"`（`http.py:54`），产生垃圾条目而非明确错误 |
| **无总时限（仅每读超时）** | `httpx.Client(timeout=self.timeout)` 是 connect/read/write/pool 各自超时，无 wall-clock deadline | 慢速滴流（slowloris）可无限拖住线程（`_prepare_item` 也是同步占用） |
| **`100.64.0.0/10` 未拦** | 实测 Python 3.12.13：`ipaddress.ip_address("100.64.0.1").is_private == False`（CGNAT 段）；代码只靠 `is_private` 等 6 个标志（`http.py:75-76`） | 运营商级 NAT 段可被访问（内网影响有限，但属漏判） |
| **十进制/十六进制 IP 依赖平台解析器** | `0x7f000001`、`2130706433` 在 Windows 上 `getaddrinfo` 直接失败（实测 `gaierror 11001`）→ 记为 `DNS` 错误被拒；在 glibc 上会解析成 `127.0.0.1` 并被 IP 判定拦住 | **平台相关，未确认**：Windows 上安全但错误码误导；Linux 上安全 |
| **重定向上限与文案不一致** | `for _hop in range(6)`（最多 6 次请求）但错误信息写 `>5`（`http.py:132`、`158`） | 仅语义不一致 |
| **关闭总开关即无协议校验** | 重定向分支里 `validate_url` 只在 `settings.block_private_networks` 为真时调用（`http.py:137-138`），而 scheme 检查也在 `validate_url` 内 | 一旦把 `IW_BLOCK_PRIVATE_NET=false`，连“只允许 http/https”的重定向校验也一起消失 |
| **无 IPv6 特例处理** | 不做 `ipv4_mapped` 归一化（对比研究层有：`research/providers.py:1830-1831`） | 实测 `::ffff:127.0.0.1` 的 `is_private` 已为 True，故当前安全；但依赖 CPython 实现细节，**未确认**未来版本行为 |
| **两套 SSRF 实现并存** | 采集层 `http.py:59-87`；研究层 `research/providers.py:1816-1869`（更强：域名后缀黑名单 `.local/.internal/.test…`、单标签主机拒绝、IP 字面量短路） | 规则漂移：研究层拦的 `http://intranet/`、`http://x.corp/` 在采集层**不被拦**（采集层只做 DNS→IP 判定；若解析成功且是私有 IP 会被拦，但 `*.local` 之类若解析到公网则放行） |
| **限速字典非线程安全** | `self._last_hit: dict[str, float]`（`http.py:100`）在 `_throttle` 中读写（`112-118`），无锁；`Fetcher` 是进程级单例（`http.py:161-168`）被 4 个线程共用 | 同域并发时实际间隔可小于配置值；字典无上限增长（轻微） |

---

## 5. 限速 / 并发 / 每主机礼貌

| 机制 | 数值 | 位置 |
|---|---|---|
| 每主机最小间隔 | `per_domain_interval_sec` 默认 **1.5s**（env `IW_DOMAIN_INTERVAL=1.5`） | `config.py:68`、`http.py:113`；实测 `.env:14` 也是 1.5 |
| **DB 里的同名配置被无视** | DB `app_settings.collection.per_domain_interval_sec = 1.0`（实测），但 `http.py` 读的是 `settings.per_domain_interval_sec`（env 常量），从不读 DB | `http.py:113` vs `internal/schema.py:37` / `services/settings_service.py:29` → **配置项形同虚设** |
| 并发度 | `max_concurrency` 默认 **4**（env `IW_CONCURRENCY=4`，DB `collection.max_concurrency=4`） | `config.py:69`；`collector_runner.py:345-347`（`ThreadPoolExecutor(max_workers=max(1, conc))`） |
| 适配器级固定间隔 | `rate_limit_sec`：arxiv **3.0s**，datacite/zenodo/clinicaltrials/hal/biorxiv 各 **1.0s**；`time.sleep` 无条件执行 | `api_adapters.py:67`、`93`、`123`、`176`、`233`、`285`、`352`、`401` |
| 正文抓取预算 | 每次 `run_one` 最多抓 **8** 条原文（代码默认 `max_body_fetch_per_run: 8`，实测 DB 覆盖为 **3**） | `collector_runner.py:126` |
| 调度节流 | 采集 job 每 **5** 分钟一次，`max_instances=1`、`coalesce=True`、`misfire_grace_time=120/300` | `scheduler/runner.py:328-333`、`361-362` |
| 域名粒度 | 键是 `urlparse(url).hostname`（**不含**端口、不做 eTLD+1 归并） | `http.py:123`、`114` |
| 单入口并发保护 | **无**（无 per-ep_id 锁/在飞标记；`POST /endpoints/{ep_id}/collect` 可被重复触发） | `api/sources.py:318-320`、`collector_runner.py:120` |
| robots.txt / Crawl-delay | **完全未实现** | `grep -i "robots"` 0 命中 |

补充：`WRITE_LOCK = threading.RLock()`（`collector_runner.py:41`）把**所有**写事务串行化（文件头注释解释了 SQLite 单写者约束，`collector_runner.py:6-11`）。因此实际并发上限不是 4，而是“网络阶段 4 并发 + 写入阶段 1 并发”。

---

## 6. 去重算法

三层，全部在 `processing/dedup.py`（阈值在 `dedup.py:25-27`）：

```python
TITLE_DUP_THRESHOLD = 0.93
CROSS_TITLE_THRESHOLD = 0.82
NEAR_WINDOW_DAYS = 3
```

### 6.1 第一层：精确去重（唯一会阻止入库）

`find_exact()`（`dedup.py:30-47`）依次查：
1. `Article.canonical_url == canonical_url(url)`（全局，不限 ep_id）；
2. `Article.content_hash == chash`；
3. `Article.ep_id == ep_id AND original_url == url`（**所谓 `guid` 分支实际只是 ep+url 查重**）。

注意：`Article` 模型**没有 guid 列**（`models.py:184-272` 全字段通读），`CollectedItem.guid`（`base.py:24`）在入库时被丢弃。

运行器里还有一次独立重复的 hash 检查（`collector_runner.py:241-247`），与 `find_exact` 的第 2 步重复查询。

数据库层兜底：`UniqueConstraint("ep_id","original_url", name="uq_article_ep_url")`（`models.py:271`）。

`canonical_url()` 规则（`processing/text.py:32-46`）：
```python
q = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=False)
     if k.lower() not in TRACKING_PARAMS]
path = re.sub(r"/+$", "", p.path or "/")
netloc = p.netloc.lower()
if netloc.startswith("www."): netloc = netloc[4:]
return urlunparse((p.scheme.lower() or "https", netloc, path, "", urlencode(q), ""))
```
- 丢弃的跟踪参数（`text.py:14-16`）：`utm_*`、`gclid`、`fbclid`、`yclid`、`mc_cid`、`mc_eid`、`spm`、`ref`、`referrer`、`from`、`source`、`_hsenc`、`_hsmi`、`igshid`。
- **未做**：AMP/m 前缀路径归一（`/amp`、`/amp.html` 视为不同 URL）、`index.html` 去除、`m.`/`amp.` 子域归一（只去 `www.`）、**查询参数排序**（`?b=1&a=2` 与 `?a=2&b=1` 得到不同 canonical，`urlencode(q)` 保留原始顺序）、默认端口去除、百分号编码归一、**http/https 视作不同**（`p.scheme` 保留）。

### 6.2 第二层：同机构近似重复 → 只标记 `duplicate_of`

`find_near_duplicate()`（`dedup.py:50-74`）：条件 `duplicate_of IS NULL` + `pub_id` 相同 + `published_at ±3 天`，取 `LIMIT 200`，对每个候选算 `sim_ratio`，`>= 0.93` 即命中。调用点在 `collector_runner.py:276-281`：

```python
if item.published_at is not None:
    near, _score = dedup.find_near_duplicate(...)
    if near is not None:
        art.duplicate_of = near.article_id
```

- **`published_at` 为 NULL 的文章完全跳过近似去重**（实测库中 361/2571 = 14% 是 NULL）。
- 候选集**没有 ORDER BY**（`dedup.py:66`），200 条是被数据库任意挑出来的 → 结论不确定。
- 相似度是 `difflib.SequenceMatcher(...).ratio()`，**只比较归一化后的前 400 字符**（`text.py:114-116`），不是 shingle / SimHash / MinHash，也没有倒排或分块。

### 6.3 第三层：跨机构相关组 → `relation_group`（不删除）

`find_related_group()`（`dedup.py:77-98`）：条件同上但要求候选 `pub_id` **不同**，`sim_ratio >= 0.82` → 取/造 `relation_group = "G" + sha1(canonical_url)[:10]`，并把候选也回写该组。
实测库中 `relation_group` 非空只有 **6** 篇 —— 这一层实际上几乎没在工作。

### 6.4 `content_hash` 定义

```python
def content_hash(title, body, published_iso=None):
    base = "|".join([normalize_for_hash(title), normalize_for_hash(body[:4000])])
    return hashlib.sha256(base.encode("utf-8")).hexdigest()
```
（`text.py:100-104`）；`normalize_for_hash` 做 NFKC、lower、去所有空白与指定中英标点（`text.py:107-111`）。**只用正文前 4000 字符 + 标题**，无分块指纹。

### 6.5 重复可以漏过的具体位置

1. **无 `published_at`** → 第二层整体不执行（`collector_runner.py:276`）。
2. **同文不同标题**（辛迪加改标题）：`content_hash` 含标题 → 指纹不同；近似层又要求同 `pub_id` 且有时间 → 跨机构抓不到。
3. **http/https 双协议、`/amp`、`index.html`、参数顺序不同** → `canonical_url` 不同（`text.py:42-46`）。
4. **正文前 4000 字符被站点模板（导航/cookie 横幅）污染** → 指纹差异。
5. **≈0.90–0.92 的标题相似**（同一事件不同措辞）落在 `duplicate_of` 阈值 0.93 之下、`relation_group` 0.82 之上时会被当**独立内容**入库。
6. **跨机构同稿**：只有事件流水线的 `REPRINT:` 指纹才会合并（`events/source_identity.py:184-196`），且要求正文规范化后 ≥40 或 ≥60 字符且三元组多样性达标；短稿/纯英文通稿标题档不覆盖。
7. **分页重复**：html 采集器每次重抓 1..N 页，同一文章用不同 URL 出现在不同栏目页 → 靠 canonical_url 去重，只要 URL 有差异就漏。
8. `guid` 从不落库（`models.py` 无该列）→ 依赖 guid 的 feed 无法做“同一 guid 不同 URL”的识别。

---

## 7. PDF / sitemap / JS 渲染 / 定时发布日历

全部 **否**，逐项证据见 §1.4 表。补充两条“看起来有、实际没有”的陷阱：

- `processing/text.py` 里 `pdf_backend()`（`text.py:611-622`）与 `extract_pdf_text()`（`625-690`）是完整实现（含 ≤20MB、≤60s、≤300 页、加密跳过、`pdftotext` 子进程兜底），但**没有任何采集路径传 `pdf_bytes`**；`extract_article()` 只在 `extract.py:226` 被 `from_webpage` 以 `html=` 调用。→ PDF 能力是**死代码**（在采集链路上）。
- `page_diagnose()`（`text.py:584-608`）会算 `js_shell`（`script_count>=12 且可见文本<1200`）与 `js_likely`（`script_count>=15 且 text_ratio<0.15`），但**只用于诊断记录**，不会触发任何渲染；也没有 SPA 兜底。

---

## 8. 增量采集机制与接线

### 8.1 机制清单

| 机制 | 是否实现 | 接线位置 |
|---|---|---|
| `If-None-Match` / `If-Modified-Since` | **仅 RSS**：`Fetcher.get(url, etag, last_modified)` 会加这两个头（`http.py:126-129`），且 `RssCollector.collect` 传入（`rss.py:60`） | `collector_runner.py:177-180` 把 `ep_snapshot["etag"]/["last_modified"]` 传进 `collect()` |
| 304 处理 | RSS 内：`if res.status == 304: return CollectorResult(ok=True, items=[], http_status=304, from_cache=True, ...)`（`rss.py:64-67`）；`FetchResult.from_cache` 也在 `http.py:153` 置位 | 304 → `fetched==0` → `job.status="EMPTY"` 且 `_record_state(...,"EMPTY",...)`（`collector_runner.py:310-312`），因此**会被记成成功**（`_record_state` 白名单含 EMPTY，`73-76`） |
| 写回 etag/last_modified | `if result.etag: ep.etag = result.etag[:300]`（`collector_runner.py:214-217`） | 同上 |
| 游标（cursor） | `Endpoint.cursor String(300)`（`models.py:134`）；适配器返回 `next_cursor`（如 arxiv 偏移 `api_adapters.py:168-169`、datacite 页码 `225-226`、zenodo `276-278`、clinicaltrials `pageToken` `334`、hal `391-392`、biorxiv `439-440`）；`if result.cursor: ep.cursor = result.cursor[:300]`（`collector_runner.py:218-219`） | 传入 `collector.collect(cursor=ep_snapshot["cursor"])`（`collector_runner.py:180`） |
| `since` 时间窗 | 适配器内用 `days` 现算 `now-days`（`api_adapters.py:140/186/243/295/357/406`） | 与“上次成功时间”无关 |
| `since_id` | **无** | — |
| HTML 列表增量 | **无**（不传条件头、无游标） | `html_list.py:88` |
| API 条件请求 | **无**（`collect()` 收了 etag/last_modified 却没用） | `api_adapters.py:82-117` |
| 游标清空 | **从不置空**：`if result.cursor:` 才写；适配器返回 `None` 时旧游标保留在 `ep.cursor` | `collector_runner.py:218-219` → 陈旧游标会被下一次继续当作起点（**未确认**是否有适配器在此情况下死循环，clinicaltrials 的 `pageToken` 语义下会重复拉同一页） |

### 8.2 调度侧如何选中“到期”

```python
if (now - last) >= timedelta(minutes=max(5, sub.frequency_minutes or 360)):
    ids.append(sub.ep_id)
...
return sorted(ids)
```
（`collector_runner.py:374-376`）——`sorted()` 是**按 ep_id 字符串字典序**，不是按 priority、也不是按逾期时长。

---

## 9. 硬编码的数量 / 上限（全部具体数字）

| 数字 | 含义 | 位置 |
|---|---|---|
| **12** | **每个调度 tick 最多采集 12 个入口**（`limit = 12`；`run_many(due[:limit])`） | `scheduler/runner.py:103-104` |
| **5** 分钟 | 采集 job 间隔（`every = int(interval_minutes or 5)`） | `scheduler/runner.py:330`、`333` |
| 10 | 手动批量采集接口默认 `limit=10` | `api/workspace.py:212-217` |
| 4 | 全局采集线程数（env / DB 均可覆盖） | `config.py:69`、`collector_runner.py:345` |
| 1.5 s | 每主机间隔（env 生效；DB 的 1.0 无效） | `config.py:68`、`http.py:113` |
| 25 s | HTTP 超时 | `config.py:66` |
| 5,000,000 B | 响应大小上限 | `config.py:67`、`http.py:145` |
| 6 次 / “>5” | 重定向循环上限 | `http.py:132`、`158` |
| 60 | RSS 单 feed 最多取多少条 | `rss.py:80` |
| 30 | HTML 单页最多取多少条 | `html_list.py:83` |
| 1 | HTML 默认 `max_pages` | `html_list.py:82` |
| 20 / 30 | API 适配器默认 `max_items`（biorxiv 30，其余 20） | `api_adapters.py:128/180/237/290/353/401` |
| 3 / 7 / 14 | 适配器默认时间窗（天数） | `api_adapters.py:127/179/235/289/353/401` |
| 8（DB 实测 3） | 每次 `run_one` 允许抓多少篇原文 | `collector_runner.py:126` |
| 5 | 连续失败多少次自动停订阅 | `collector_runner.py:86`、`internal/schema.py:39` |
| 60 s | `retry_backoff_seconds`（**定义了但无人读取**） | `internal/schema.py:38`（实测 DB 同值） |
| 55 | 导入时最多建多少个初始订阅（`max_subscriptions: int = 55`） | `internal/import_sources.py:105`、`249-250` |
| 200 / 300 | 近似去重 / 相关组候选扫描上限 | `dedup.py:66`、`89` |
| 0.93 / 0.82 / 3 | 标题重复阈值 / 跨源阈值 / 天窗 | `dedup.py:25-27` |
| 400 / 4000 / 200000 | 相似度比较字符数 / hash 正文长度 / 正文与 raw 截断 | `text.py:115`、`text.py:103`、`collector_runner.py:260-262` |
| 1500 / 600 / 400 / 10 | RSS 摘要 / HTML 摘要 / HTML 标题 / RSS tags 上限 | `rss.py:87`、`html_list.py:136`、`html_list.py:138`、`rss.py:98` |
| 800 | FTS 增量同步批量 | `scheduler/runner.py:191` |
| 300 / 120 / 300 | etag / last_modified / cursor 落库截断 | `collector_runner.py:215-219` |
| 500 / 400 | `last_error` / 状态历史 reason 截断 | `collector_runner.py:79`、`81` |
| 6 | 候选源探测并发线程 | `research/sources.py:281-285` |
| 3 | 每轮验证几个候选源（DB 可调） | `config.py:115`、`scheduler/runner.py:279` |

---

## 10. 从 ~10–20 源扩到 200 活跃源会先崩在哪里

> 当前实测 71 个启用订阅的“到期速率”约 15–16 次/小时（30 个日更 + 18 个 12h + 16 个 4h + 5 个 6h + 4 个 30min + 2 个 48h），而调度容量是 12 次/5min = **144 次/小时**，现在有约 9× 余量。以下是按“先爆”的顺序排列的具体瓶颈。

### 10.1 每 tick 12 个的硬顶 + 字典序取头部 → 尾部信源永久饥饿（最致命）

`scheduler/runner.py:103` 的 `limit = 12` 与 `collector_runner.py:376` 的 `sorted(ids)` 组合出的行为是：当逾期数量 >12 时，**永远挑 ep_id 字典序最小的那 12 个**。逾期集合每 tick 重新计算、排序不变 → 字典序靠后的入口会被反复推迟，且它们的 `last_run_at` 越推越旧，逾期量越滚越大，形成稳定饥饿。

量化：若 200 源里有 150 源是 `frequency_minutes=240`（4h），每 tick 到期 ≈ 150×5/240 ≈ 3.1，尚可；但只要有 **80 源是 30 分钟级**，每 tick 到期 ≈ 13.3 > 12，立刻进入慢性积压；若把每日源也压到 2h，200×(5/120) ≈ 8.3 尚可，一旦混合 60 个 30min 源（我库内已有 `frequency_minutes=30` × 4）就超载。**没有“按 priority 排序”、没有“按逾期最久优先”、没有 backpressure 告警**。

### 10.2 单次 `run_one` 内正文抓取是串行的

`_prepare_item` 在 `for item in result.items` 循环里**逐条**同步抓原文（`collector_runner.py:188-192`，内部 `fetcher().get(item.url)` 在 `102-108`）。RSS 单 feed 最多 60 条（`rss.py:80`），`max_body_fetch_per_run` 默认 8（DB 实测 3）。最坏 8×25s ≈ 200s 只算正文，加上同主机 1.5s 串行间隔（若 60 条都在同一域名：60×1.5 = 90s），单个 `run_one` 可轻易超过 300s，而调度 job 的 `misfire_grace_time=120/300` 且 `max_instances=1`、`coalesce=True`（`scheduler/runner.py:328-329`、`361-362`）→ **整 tick 被跳过**，等于进一步降低有效容量。

### 10.3 写入阶段全局串行（`WRITE_LOCK`）+ 每篇文章 O(200/300) 次 Python 相似度计算

- 所有写事务被 `WRITE_LOCK`（`collector_runner.py:41`、`195`）串成一条。
- 每篇新文章在写锁内还要：`find_exact`（2–3 次 SELECT）→ `content_hash` SELECT（`243-244`）→ INSERT+flush（`273-274`）→ `find_near_duplicate`（`LIMIT 200` + 200 次 `SequenceMatcher`，`dedup.py:66-71`）→ `find_related_group`（`LIMIT 300` + 300 次 `SequenceMatcher`，`dedup.py:89-92`）→ `assess_service.assess_one`（`collector_runner.py:292-298`）。
- 200 源 × 30 条 ≈ 6000 篇/轮时，仅相似度计算就是 6000×(200+300)=300 万次 `SequenceMatcher`（每次先做 NFKC+正则归一化，`text.py:107-116`），全部在单线程写锁内完成。这是最容易被低估的 CPU+锁热点。
- 且这些查询没有 `(pub_id, published_at)` 复合索引（`models.py:272` 只有 `ix_article_time(published_at, collected_at)`），`pub_id` 单列索引能缩小范围但 `published_at` 区间仍需过滤。

### 10.4 FTS 双写：触发器 + 应用层显式同步，且应用层**每篇文章开一个新 sqlite 连接**

- 迁移 `0007` 建立了三个触发器 `trg_articles_fts_ai/au/ad`（`migrations/versions/0007_research.py:270-288`，实测库中确实存在）。
- 运行器在写事务提交后又对每篇文章调用 `fts_sync(aid, ...)`（`collector_runner.py:327-333`），而 `fts_sync` 每次 `raw_connect()` + `DELETE` + `INSERT` + `commit` + `close`（`internal/schema.py:126-135`）。
- → **每篇文章 1 次连接 + 1 次 fsync**，且与触发器做同样的 DELETE+INSERT。6000 篇/轮 = 6000 次连接/提交。200 源下这是明显的 I/O 放大。（`schema.py` 文件头还写着“避免触发器黑洞”，与 `0007` 的触发器自相矛盾。）

### 10.5 每主机 1.5s 的“礼貌”在 200 源下会变成吞吐天花板，且键太粗

- 键是 hostname（`http.py:123`），不做 eTLD+1 归并，也不含端口；同一机构多个栏目共用一个 feed 主机很常见。若 30 个订阅落在同一 host，仅受 1.5s 间隔约束就是 **45s 纯睡眠**，且这些睡眠发生在线程池 worker 里（4 个 worker 之一被占死）。
- `_throttle` 的字典**无锁**（`http.py:112-118`），4 线程并发同 host 时实际间隔可能小于配置；反过来说，如果真严格执行，worker 会被串行化。
- 缺少“同 host 并发度=1”的显式信号量，实现是“时间戳 + sleep”的近似，规模变大后行为不可预测。

### 10.6 失败源的“自动停用”会静默吃掉容量

`_maybe_autopause`（`collector_runner.py:84-91`）在 5 次连续失败后直接 `sub.enabled=False`，没有退避重试、没有半开探测、没有告警列表（只能在 `failing_endpoints` 里看到，`api/workspace.py:235-241`）。200 源规模下，反爬/WAF/临时 5xx 的偶发连击会把健康信源批量打掉，运维感知依赖人工翻列表。实测已有 10 条 `PAUSED` 的 SKIPPED job。

### 10.7 `due_subscriptions` 的 N+1 查询

```python
subs = s.execute(select(Subscription).where(Subscription.enabled.is_(True))).scalars().all()
for sub in subs:
    ep = s.get(Endpoint, sub.ep_id)   # 每个 sub 一次 SELECT
```
（`collector_runner.py:363-366`）——200 源 = 201 次查询 / 每 tick，每 5 分钟一次。量不大但不是 O(1)，也没有 `(enabled, last_run_at)` 索引可用（`Subscription` 只有 `ep_id unique` 与 `ch_id/pub_id` 索引）。

### 10.8 其他会在 200 源规模下变脆的点

- **端点级无并发保护**：同一 ep_id 可被调度器与 `POST /endpoints/{ep_id}/collect`（`api/sources.py:318-320`）同时采集；`WRITE_LOCK` 只保写，重复下载与重复 `EndpointStatusHistory` 无法避免（实测历史表 423 行）。
- **`EndpointStatusHistory` 无限增长**：每次运行都写一行（`collector_runner.py:80-81`），无保留策略。
- **`CollectionJob` 无限增长**：每次运行一行（`collector_runner.py:198-201`），无清理任务。
- **`api/sources.py` 的 `_adapter_config_for`** 每次订阅 listing 时全量 glob 并解析 `config/adapters/html_*.yaml`（`api/sources.py:124-143`）——当前只有 6 个 YAML，200 源场景大概率膨胀到上百，需要缓存。
- **`api/workspace.py:217` 的 `due_subscriptions()[:limit]`** 同样继承字典序饥饿问题。
- **单进程单调度器锁**（`scheduler/runner.py:68-92`）：200 源下若想靠多进程横向扩展，会被锁文件直接挡住（这是设计选择，但构成扩容路线上的硬约束）。

---

## 11. 结论：本层的阻断性缺陷（按严重度）

1. **`RESTRICTED` / `AUTH_ERROR` 状态不可达**（`collector_runner.py:43-47` + `html_list.py:35-41`）：被封/需登录的信源会全部显示为 `NETWORK_ERROR`，连续 5 次后又被静默 `enabled=False`。可观测性 + 自动停用叠加，等同于“信源悄悄消失”。
2. **调度上限 12/tick 且按 ep_id 字典序选取**（`scheduler/runner.py:103` + `collector_runner.py:376`）：一旦逾期集 >12，尾部队列永久饥饿。这是扩到 200 源的第一道墙。
3. **`retry_backoff_seconds` 是死配置**（`internal/schema.py:38`，全仓无读取）：无任何重试/退避，瞬时故障直接计入 `consecutive_failures`。
4. **`per_domain_interval_sec` 的 DB 配置不生效**（`http.py:113` 只读 env；实测 DB 写的是 1.0 而实际执行 1.5）：运维以为改了限速，其实没改。
5. **`guid` 从不落库**（`models.py:184-272` 无 guid 列；`dedup.py:42-46` 的“guid 分支”实际是 ep+url 查重）：RSS 的稳定标识能力被浪费。
6. **`published_at IS NULL` 的文章完全不做近似去重**（`collector_runner.py:276`；实测 14% 文章无发布时间）。
7. **PDF 提取能力是死代码**（`text.py:625-690` 存在，采集路径从不传 `pdf_bytes`）：对 gov.uk 类“附件落地页”只能判 `partial`（`text.py:244-253` 已有该诊断但没有下游动作）。
8. **每 tick 12 条上限之外，单次 run 的正文抓取串行**（`collector_runner.py:188-192`）会吃满 5 分钟窗口并触发 `misfire` 丢弃。

---

## 证据索引（file:line）

### 模型 / 配置 / DB
- `backend/app/models.py:5-15` 两层结构与约束原则；`32-66` Publisher；`65-66` Publisher 索引；`69-100` Channel；`76-97` Channel 字段与 s_* 评分；`103-139` Endpoint；`111` kind 枚举注释；`118-119` Phase 1 status；`126-134` 运行时状态含 etag/last_modified/cursor；`138` `uq_endpoint_url_kind`；`139` `ix_endpoint_state`；`166-181` Subscription（`174` frequency_minutes=360，`175` priority）；`184-272` Article；`209-233` 溯源/身份/重复字段；`226-227` source_identity；`232` duplicate_of；`233` relation_group；`252` scheduled_publish_at；`271` `uq_article_ep_url`；`272` `ix_article_time`；`323-342` CollectionJob（`332-333` status 枚举，`339` error_type）；`345-352` EndpointStatusHistory；`423-430` PublisherAlias；`475-484` CandidatePublisher；`504-510` 子模型注册。
- `backend/app/config.py:64-71` 采集参数（UA/25s/5MB/1.5s/4/调度开关/SSRF 开关）；`82-113` AI 与调度参数；`123-135` 单例 settings。
- `backend/app/db.py:20-46` engine/WAL/PRAGMA；`49-59` session_scope；`62-68` raw_connect。
- `backend/app/internal/schema.py:33-43` DEFAULT_SETTINGS（含 `retry_backoff_seconds: 60` 与 `per_domain_interval_sec: 1.5`）；`99-103` create_all；`126-135` fts_sync；`147-173` fts_search。
- `backend/app/services/settings_service.py:12-31` DB 设置读取（`get("collection")`）。
- `backend/.env:9-16`、`.env.example:9-16` 环境变量实际取值。

### 采集器
- `backend/app/collectors/base.py:13-30` CollectedItem（`24` guid）；`33-48` CollectorResult；`51-58` Collector 契约。
- `backend/app/collectors/http.py:23` PRIVATE_HOSTS；`26-32` FetchError 类型注释；`34-56` FetchResult（`41` from_cache，`45-56` text 解码）；`59-78` `_is_blocked_host`；`81-87` validate_url；`90-107` Fetcher 初始化（`102` follow_redirects=False）；`112-118` `_throttle`；`120-158` get（`126-129` 条件头，`132` 六跳循环，`135-139` 逐跳校验，`142-148` 流式限额，`154-158` 错误映射）；`161-168` 单例 fetcher。
- `backend/app/collectors/rss.py:53-111` 全量；`64-67` 304；`71` feedparser；`80` limit=60；`93` 日期；`103-108` 空条目→PARSE。
- `backend/app/collectors/html_list.py:7-21` 配置规格与安全声明；`35-41` BLOCK_MARKERS；`43-46` DATE_PATTERNS；`49-68` parse_date；`71-154` 全量；`77-79` CONFIG；`82-83` max_pages/max_items；`86-100` 翻页与 HTTP 错误；`102-107` 阻断探测；`112` 每页截断；`144-150` next_selector；`151-153` 空结果降级为 ok。
- `backend/app/collectors/api_adapters.py:64-117` BaseApiAdapter（`71-74` 配置合并，`85-87` AUTH，`93` sleep，`99-102` HTTP，`103-113` PARSE，`114-116` 空→ok）；`121-170` arxiv（`123` 3.0s，`144` start 游标，`168-169` next_cursor）；`174-227` datacite（`189` 页码游标，`223-226` totalPages）；`231-279` zenodo；`283-334` clinicaltrials（`302-303` pageToken，`334` nextPageToken）；`337-342` ADAPTERS；`350-393` HAL；`397-441` biorxiv；`444-445` 注册补丁；`447-455` API_HOST_MAP；`458-467` adapter_for_url。

### 运行器 / 调度 / API
- `backend/app/services/collector_runner.py:6-15` 并发与错误分类注释；`39-41` 实例与 WRITE_LOCK；`43-47` STATE 映射；`54-66` resolve_collector；`69-81` `_record_state`；`84-91` `_maybe_autopause`；`94-117` `_prepare_item`；`120-141` run_one 读配置与快照；`144-168` ADAPTER/PAUSED 分支；`176-183` 采集调用与异常兜底；`186-192` 串行正文循环；`195-203` 写事务；`205-211` INTERNAL；`213-219` etag/last_modified/cursor 写回；`221-231` 失败归类（`226` STATE.get 默认值）；`236-247` 去重与 hash 查询；`248-265` Article 构造；`266-270` prefilter；`276-285` duplicate_of / relation_group；`286-305` UserArticleState 与 assess；`306-323` job 状态与 detail；`327-333` FTS 同步；`341-356` run_many；`359-376` due_subscriptions（`374` max(5,freq)，`376` sorted）。
- `backend/app/scheduler/runner.py:95-108` collect job（`103` limit=12）；`328-333` 调度器与 collect job 注册（`330` every=5）；`361-362` max_instances/coalesce/misfire；`68-92` 单实例锁。
- `backend/app/api/sources.py:16-17` COLLECTION_STATES；`124-143` `_adapter_config_for`；`183-217` /endpoints；`220-237` /subscriptions；`240-280` create_subscription（`255-264` NEEDS_ADAPTER，`266-271` 采集器白名单与 NO_ADAPTER）；`283-295` PATCH（手动恢复 enabled）；`308-320` 采集触发。
- `backend/app/api/workspace.py:212-229` 批量采集（`214` limit=10）；`232-241` failing_endpoints。

### 处理层
- `backend/app/processing/dedup.py:25-27` 阈值；`30-47` find_exact；`50-74` find_near_duplicate（`66` LIMIT 200）；`77-98` find_related_group（`89` LIMIT 300）；`101-102` compute_hash。
- `backend/app/processing/text.py:14-16` TRACKING_PARAMS；`32-46` canonical_url；`100-104` content_hash；`107-111` normalize_for_hash；`114-116` sim_ratio；`244-253` landing_page_heavy；`256-298` quality_ok；`320-350` detect_access_barrier；`584-608` page_diagnose（`604-606` js_shell/js_likely）；`611-622` pdf_backend；`625-690` extract_pdf_text。
- `backend/app/processing/extract.py:221-226` from_webpage；`232-244` extract_article 签名；`384-398` PDF 分支（唯一 pdf_bytes 消费点）。
- `backend/app/processing/rules.py:20-48` prefilter 规则。

### 导入 / 迁移
- `backend/app/internal/import_sources.py:36-37` FREQ_BY_UPDATE；`56-59` RUNTIME_ONLY_COLS；`62-89` 幂等 upsert；`105` max_subscriptions=55；`150-152` endpoint.status 枚举；`153` tier 枚举；`164-166` url+kind 重复检查；`168-175` alias 只记录；`221-272` 初始订阅（`232-240` rss/api 选择，`245-272` 上限与 SEEDED）。
- `backend/migrations/versions/0001_baseline.py:22-32` FTS + create_all。
- `backend/migrations/versions/0004_domain_method.py:18-26` domain_method 等列。
- `backend/migrations/versions/0006_events.py:19-53` events（`41` independent_source_count）；`54-65` event_articles；`84-104` event_claims（`94-95`）；`105-116` entities（`114` publisher_id）。
- `backend/migrations/versions/0007_research.py:168-179` evidence_discoveries（`175-176` independence）；`180-199` source_candidates（`196` duplicate_of）；`200-210` source_candidate_channels；`211-231` source_quality_history；`247-261` ARTICLE_COLUMNS（`259-260` source_identity）；`268-288` FTS 触发器；`292-305` upgrade。
- `backend/migrations/versions/0008_v041.py:20-53` 台账/缓存表；`55-69` articles 溯源列。
- `backend/migrations/versions/0009_v042_core_fixes.py:20-36` published_precision 与事件四维计数；`47-64` 引文核实字段。

### 关联子系统（用于回答独立性与瓶颈）
- `backend/app/events/source_identity.py:28-79` 正则与域名常量；`82-101` root_domain_of；`134-203` compute_identity；`206-230` material_key_of / publisher_key_of；`233-260` 最大二分匹配；`263-288` count_independent_sources_for_articles；`291-392` compute_event_counts（`349-358` 惰性回填 source_identity）。
- `backend/app/research/sources.py:251-285` probe_url / `_probe_many(workers=6)`；`288-435` verify_candidate；`759-781` verify_pending。
- `backend/app/research/providers.py:1816-1869` 第二套 SSRF（`1825-1833` `_ip_is_blocked` 含 ipv4_mapped 归一化，`1836-1869` check_url_allowed 含后缀/单标签拒绝）；`1914-1978` fetch_page（`1937` 总预算，`1968-1978` 逐跳校验）；`2049-2109` fetch_html。
- `backend/app/analysis/governor.py:139-142` AI 侧熔断指数退避（对比：采集侧无）。

### 运行时只读核查（实测）
- `data/runtime/workbench.db`：`subscriptions` 75/启用 71（rss 64、html 6、api 5）；`endpoint` 2985（NOT_VERIFIED 2908、OK 45、EMPTY 25、NETWORK_ERROR 4、ADAPTER_NEEDED 2、PARSE_ERROR 1）；`articles` 2571（published_at NULL 361、duplicate_of 75、relation_group 6、source_identity 2544）；`collection_jobs` error_type = ADAPTER 4 / HTTP 3 / DNS 2 / INTERNAL 2 / PARSE 2 / NETWORK 1，PAUSED 10；`app_settings.collection` = `{"max_concurrency":4,"per_domain_interval_sec":1.0,"retry_backoff_seconds":60,"max_consecutive_failures":5,"fetch_body":true,"max_body_fetch_per_run":3}`；FTS 触发器 3 个存在；`ix_articles_*` 23 个索引存在。
- Python 3.12.13 行为核查：`100.64.0.1.is_private == False`；`::ffff:127.0.0.1.is_private == True`；Windows `getaddrinfo("2130706433")` 抛 `gaierror 11001`。
