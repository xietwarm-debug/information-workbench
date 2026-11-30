# v0.6.2 · Gemini 第二轮（107 条）隔离集成（Phase G）

> 分支 `dev/v0.6.2`，执行基线 `e7a4ead`，审计裁定 **FAIL**。
> 本轮目标不是"把 107 条接进生产"，而是把两条缺陷**在隔离候选池里修到可复核**：
> 「枚举与自身契约不一致」与「采集端点其实是网页」。**107 条一律不启用、不进调度、不进准入。**
>
> 本文所有数字均由脚本产出后抄录，可复算：
> `research/v0.6.2/records/r2_repro/before.json`、`…/after_normalize.json`、
> `research/v0.6.2/round2/data/r2_endpoint_derivation.json`、`…/r2_sample_results.json`、
> `…/r2_dedup.json`、`…/r2_doc_numbers.json`、`research/v0.6.2/records/round2_http_ledger.jsonl`。

---

## §0 结论速览

| 项 | 结果 |
|---|---|
| 规范化后能否统一校验 | **107/107 通过** v0.6.2 统一 schema（52 字段），越界枚举 **52 → 0** |
| 枚举映射是否解决 52 条 | **是**。30 + 20 + 2 三条别名全部命中，原值逐字保留在 `discovery_method_raw` |
| 19 条 GitHub `/releases` HTML 入口 | 派生 `releases.atom` + `api.github.com` 备选，**19 成功 / 0 失败**（各解析出 10 条带发布时间条目） |
| OCDS 文档页 | 换成官方 release package 资源，**有样本**：单页 100 条 release，含 `tender.value`/`buyer`/`date`/`cursor` 翻页 |
| 试采 5 个互补来源 | 4 个拿到真实条目（GitHub 5 条 / OCDS 20 条 / RSS 10 条 / PDF 1 份 34 页）；SDMX 取数被上游 500 拒绝，如实记失败 |
| 隔离池断言 | 106 行落库全部 `enabled=0` / `status=candidate` / `next_run_at IS NULL`；`_due_candidates()` 为空；`admission.admit()` 全部拒绝（`STATUS_NOT_ADMITTABLE` + `NO_PROBE`） |
| 与既有 390 条去重 | 39 条命中（端点 1 / 域名 / 机构三重匹配 1 条），**0 条自动合并**，38 条进人工队列 |
| 测试 | 本模块 **27 passed**；后端全量 **550 passed / 2 failed**（2 个失败全部落在 `test_v06_1_ingest.py`，见 §7） |

---

## §1 先复算，再动手（纪律 1）

`r2_repro_check.py` 只读上游原始交付物，**不读审计结论**：枚举白名单用正则从
`round2_09_IMPLEMENTATION_HANDOFF.md` 正文抽取（所以"契约真值"与"实现真值"是两条独立来源），
再与审计 `round2_recomputed.json` 逐条对拍。

| 指标 | 我方复算 | 审计复算 | 一致 |
|---|---|---|---|
| 记录数 / 字段数 | 107 / 51 | 107 / 51 | ✓ |
| `discovery_method` 越界条数 | **52** | 52 | ✓（52 个 `source_id` 集合完全相等） |
| 越界值分布 | B_VALUE_CHAIN 30 / C_INSTITUTION_NETWORK 20 / D_EVENT_BACKTRACE 2 | 同 | ✓ |
| GitHub `/releases` HTML 端点 | **19** | 19 | ✓（集合相等） |
| 第一轮修订建议 | **25** | 25 | ✓ |
| 压缩包 SHA256 | `66555bf4…da31` | 同 | ✓ |

证据：`research/v0.6.2/records/r2_repro/before.json`（`verdict = MATCH`，11 项断言全 OK）。

---

## §2 R2-02：107 条规范化前后对比

### 2.1 之前 → 之后

| 维度 | 之前（上游原始） | 之后（规范化） |
|---|---|---|
| 记录数 | 107 | 107（**不变**） |
| 字段数 | 51 = 第一轮 44 + 本轮 7 | **52 = 44 + 7 + `discovery_method_raw`** |
| `discovery_method` 取值数 | 7 个，其中 **3 个越界** | 7 个，**全部命中契约** |
| 越界记录数 | **52** | **0** |
| 能否通过统一 schema | 0 条（当时没有任何一份 schema 描述 51 键形状） | **107 条全通过**，0 失败 |
| 原值可回滚性 | — | 52 条 `discovery_method_raw != discovery_method`；另 55 条两者相等 |

`discovery_method` 分布（前 → 后）：

```
B_VALUE_CHAIN         30 → B_SUPPLY_CHAIN          30
C_INSTITUTION_NETWORK 20 → C_INSTITUTIONAL_NETWORK 20
D_EVENT_BACKTRACE      2 → D_EVENT_BACKTRACK        2
E_MULTILINGUAL        23 → 23      F_INTERFACE_DISCOVERY 22 → 22
A_CITATION_CHAIN       9 →  9      G_REVERSE_VERIFICATION 1 →  1
合计                 107 → 107（总数不变）
```

### 2.2 枚举映射表（唯一入口：`r2_schema.DISCOVERY_ALIASES`）

| provider 原值 | 契约值 | 条数 | 判定依据 |
|---|---|---|---|
| `B_VALUE_CHAIN` | `B_SUPPLY_CHAIN` | 30 | 命名不一致：上游按"价值链"自造 B 类名，契约同一链路正式名为 SUPPLY_CHAIN |
| `C_INSTITUTION_NETWORK` | `C_INSTITUTIONAL_NETWORK` | 20 | 形态不一致：`NETWORK` 被截断，指向同一"机构网络"发现路径 |
| `D_EVENT_BACKTRACE` | `D_EVENT_BACKTRACK` | 2 | 拼写不一致：`BACKTRACE` 少一个 T |

三条硬规则（写进代码与单测）：

1. **只映射命名差异**，不做语义改写；
2. **原值必须留在 `discovery_method_raw`**，可逐字回滚；
3. **未收录值 → 抛 `DiscoveryMethodError`**，不静默丢弃、不兜底成默认值
   （静默兜底会让"发现路径"这一统计维度整体失真——这正是审计要查的东西）。

单测覆盖：别名表取值被锁死为 3 条；三个映射逐条验证；`Z_MADE_UP_CHAIN` / `None` /
小写 `b_value_chain` 均抛错；107 条逐条通过 schema；字段数 44+7+1=52 且第一轮 44 字段一个不少；
映射后总数仍 107；对规范化结果再跑一次规范化幂等。

### 2.3 为什么新增一份 schema 而不是改 v0.6 的那份

`docs/v0.6/…/06_SOURCE_REGISTRY_SCHEMA.json` 描述的是**我方注册中心记录**（34 个治理字段、
`src_<b32[16]>` 的 ID、`endpoint_kind` 枚举），而上游是**provider 记录**（51 个原始键、
`score_breakdown`、中文 `domain` 大类、`src_r2_*` slug ID）。两者不同构，强行合并会重演
v0.6.1 的老问题。因此新增 `research/v0.6.2/round2/data/06_SOURCE_REGISTRY_SCHEMA_V062.json`
（provider 侧，52 字段，`additionalProperties: false`），**它拒绝三个别名值**——规范化没做就过不了校验，
等于把"必须先映射"写进了机器契约。

字段兼容性：第一轮 44 字段逐字保留（名字、类型、取值域不变），本轮 7 字段完整保留，
只追加 1 个保真字段。provider 记录 ID（`src_r2_*`）不符合我方 `src_<b32[16]>`，因此我方
`source_id` 一律用 `identity.source_id_for(endpoint)` 重算，上游 ID 落
`provenance.provider_record_id`——这与第一轮的处置口径完全一致。

---

## §3 R2-01：19 条 GitHub 端点 + 1 条 OCDS 文档页

### 3.1 派生规则

| 类 | 原端点 | 派生机器端点 | 分页 / 增量 |
|---|---|---|---|
| GitHub ×19 | `https://github.com/{o}/{r}/releases`（HTML） | 主：`…/releases.atom`；备：`https://api.github.com/repos/{o}/{r}/releases` | atom 固定最近 10 条无分页，用 `<updated>` 水位线去重；API `per_page≤100` + `Link rel=next` + `If-None-Match` |
| OCDS ×1 | `…/apidocumentation/1.0/GET-ocdsRecordPackages`（文档页） | `…/api/1.0/ocdsReleasePackages?updatedFrom={iso8601}&limit=100` | `updatedFrom/updatedTo` 时间窗 + `cursor` 翻页（响应 `links.next` 自带游标） |

**原始研究入口一律保留**：`publication_url` 与原始 `collection_endpoints` 逐字写进
`alt_endpoints` / `evidence` / `provider_payload`（sidecar），HTML 页继续作为人工核验与
robots 判定入口。`src_r2_us_amd_rocm_rn` 与 `src_r2_global_ros2_releases` 的主端点本就是官方
文档页（HTML_MONITOR 合法），因此 atom 只作 alt 通道，主通道不动。

### 3.2 实测结果：19 成功 / 0 失败，OCDS 有样本

- 19 条全部 `HTTP 200`、`application/atom+xml`，**各解析出 10 条带 `updated` 的真实 Release**，
  最新条目时间跨度 2026-07-16 ~ 2026-11-30（`ROCm 7.14.0` / `b12855` / `OpenCV 5.1.0` 等）。
- OCDS：`HTTP 200`、`application/json`、1,059,274 字节、**单页 100 条 release**，样本：

| ocid | date | buyer | value |
|---|---|---|---|
| `ocds-h6vhtk-078fe5` | 2026-11-29T13:22:13Z | Home Office | — |
| `ocds-h6vhtk-07c63d` | 2026-11-29T12:00:18Z | Barley Lane Primary School | 1,350,000 GBP |
| `ocds-h6vhtk-07baab` | 2026-11-29T07:26:03Z | Natural England | 49,500 GBP |

  服务端在 400 响应里直接列出了允许参数 `stages, limit, cursor, updatedFrom, updatedTo`——
  这比任何文档都更权威，已抄进 `adapter_config`。

- **红线遵守**：`SAMPLE_VALIDATED` 只在「entries ≥ 1 且发布时间可得且 HTTP 200」时赋值；
  没取到样本的一律 `keep_disabled`。单测 `test_never_sample_validated_without_a_real_sample`
  就是拿这条当断言（正反两个方向都查）。

---

## §4 真实试采（5 个互补来源）

选样口径是「接入机制互补」而不是行业互补：结构化 API / 契约型采购 / SDMX 统计 / 订阅源 / PDF。
台账：`research/v0.6.2/records/round2_http_ledger.jsonl`。

| # | 来源 | 机制 | HTTP | MIME | 条目 | 日期可得 | 适配器 | 结论 |
|---|---|---|---|---|---|---|---|---|
| 1 | `src_r2_us_ollama_releases` | GitHub Releases | 200 | `application/json` | **5** | ✓ 2026-11-28T23:06:39Z | `github_releases` | `SAMPLE_VALIDATED`，body 187 字符（"What's Changed" 段完整），限流头 `60/51 remaining` |
| 2 | `src_r2_uk_find_a_tender_ocds` | OCDS 采购 | 200 | `application/json` | **20** | ✓ 2026-11-29T13:22:13Z | `json_generic` | `SAMPLE_VALIDATED`，`awards`/`value` 可用，`cursor` 翻页可续 |
| 3 | `src_r2_global_oecd_tiva` | SDMX 统计 | 500 / 结构 200 | `text/plain` / `sdmx.structure+xml` | **0** | ✗ | `sdmx` | `ENDPOINT_REACHABLE`（结构可达、33 个 dataflow、5 个 TiVA flow 已定位），**数据查询两次被服务端 500 拒绝** → 保持禁用 |
| 4 | `src_r2_us_aws_whats_new_rss` | 官方 RSS | 200 | `application/rss+xml` | **10** | ✓ Sun, 29 Nov 2026 22:49 GMT | `feed_default` | `SAMPLE_VALIDATED`，`description` 1444 字符 |
| 5 | `src_r2_global_ocp_contributions` | PDF/公告 | 200 | `application/pdf` | **1 份 / 34 页** | ✓ "Date: Nov 11, 2026" | `pdf_pymupdf` | `SAMPLE_VALIDATED`，抽取 1800 字符正文 |

配套事实：
- **PDF 类不能用文件名冒充日期**。抽取器先认数字式日期，再认英文月份式，最后兜底 PDF
  `creationDate`；本例正文第 1 页就有 `Date: Nov 11, 2026`。
- **试采中发现审计没列出的问题**：`src_r2_jp_meti_iip` 的登记端点返回 METI 软 404 错误页
  （HTTP 200 + 4.2KB「存在しません」），`src_r2_us_faa_uas_data` 403，`src_r2_ar_indec_stats`
  连接超时。三条均如实入台账、保持禁用。
- **SDMX 语义红线**：`extract_sdmx()` 只取六要素（数值/单位/统计周期/发布时间/修订状态/出处），
  不产生任何正文/标题字段。OECD 数据端点本轮没成功，因此用同形报文做夹具单测证明
  "一旦命中，六要素都会被保留、统计 JSON 不会被当新闻正文"。**不拿结构消息冒充统计观测。**
- 预算：台账内 **35 次**请求（endpoint_verify 20 + sample 15），≤40 ✓。偏差两条如实记录在
  `records/r2_repro/budget_deviations.json`：OCP 因解析器迭代重跑达 6 次（超单源 3 次上限），
  以及台账建立前的 22 次探索性探测未入账（流程偏差，已写进教训）。

---

## §5 隔离候选池（本轮核心约束）

```
库：data/runtime/v062_r2.db（sqlite3 backup API 从 workbench.db 复制，integrity_check=ok）
写入：106 行（created_by=import_round2）
所有行：enabled = 0 / status = candidate / next_run_at IS NULL / priority_class = 300
```

为什么是 106 而不是 107：`src_r2_us_hf_transformers_releases` 派生出的
`https://github.com/huggingface/transformers/releases.atom` 与我方既有
`src_nrtansbr7rldfm7m`（第一轮就存在的 GitHub Releases 入口）**url_key 完全相同**，重算出的
`source_id` 也相同。按"重复只建议不合并"纪律：**不新建重复行**，改写一条
`review_queue`（`R2_DUPLICATE_CANDIDATE`）交人工裁决。107 = 106 新行 + 1 条既有同源行。

三道闸门（都有断言）：

1. **导入前**：内存里逐条断言 `enabled is False and status == "candidate" and next_run_at is None`
   且 `discovery_method_raw` 存在，任一不满足整批拒绝；再跑一遍 107 条统一 schema。
2. **调度器**：`health_service._due_candidates()` 用独立临时库断言返回空列表；
   即便有人误把 `enabled` 置真，`SCHEDULABLE_STATUSES = (verified, active, degraded)`
   也不含 `candidate`——双保险。
3. **准入**：Phase B 的统一准入服务 `backend/app/registry/admission.py` **已落地**，测试直接调用
   `admission.admit(session, sid, …)`，逐条断言 `ok is False`，失败码含
   `STATUS_NOT_ADMITTABLE`（candidate 不可启用）与 `NO_PROBE`/`NO_PARSED_SAMPLE`（无真实探测证据）。
   实测 5 条抽样全部拒绝，且 `row.enabled` 保持 `False`。

去重（端点 / 域名 / 机构三重）：

| 指标 | 数 |
|---|---|
| 命中任一层级的记录 | 39 |
| 三层全中 | 1 |
| 端点级配对 | 1 |
| 域名级配对 | 404（同一 registrable domain） |
| 机构级配对 | 25 |
| 池内自相重复 | 0 |
| **自动合并** | **0（一律进人工队列 `R2_DUPLICATE_CANDIDATE`，共 38 条）** |

被禁用原因分布（107 条全部禁用；首要原因 + 次要原因叠加）：

| 原因 | 条数 | 含义 |
|---|---|---|
| `POOL_POLICY_CANDIDATE_ONLY` | 107 | 本轮隔离策略：一律 candidate、不进调度 |
| `NO_LIVE_PROBE_YET` | 87 | 只有研究侧核验（CHANNEL_VERIFIED / DOCS_VERIFIED / OFFICIAL_PAGE_VERIFIED），**没有实网解析样本** |
| `AWAITING_MANUAL_ADMISSION` | 20 | 已有真实样本（19 GitHub + 1 OCDS），但要等人工/准入服务裁决 |
| `CREDENTIAL_OR_KEY_REQUIRED` | 15 | `API_KEY_FREE` 14 + `LOGIN_REQUIRED` 1 |
| `NON_PRIMARY_ROLE` | 11 | `INDEX_OR_AGGREGATOR`，按角色不当一手来源启用 |
| `SAMPLED_NO_ENTRIES` | 3 | 试采了但没拿到条目（SDMX 500 / METI 403 / FAA 403） |
| `SAMPLED_OK_BUT_DISABLED` | 2 | 试采成功但仍禁用（RSS、PDF） |
| `MANUAL_ONLY_CHANNEL` | 2 | `MANUAL_SEARCH`（VBPL / NLC 古籍） |
| `DUPLICATE_OF_EXISTING_SOURCE` | 1 | 与既有 `src_nrtansbr7rldfm7m` 同源 |

库内分布：`endpoint_kind` = json_api 25 / open_data 38 / github_releases 17 / html_list 12 /
pdf_doc 7 / atom 3 / rss 3 / manual_only 1；`adapter` 与 kind 严格对齐
（`feed_default` 6、`json_generic` 63、`github_releases` 17、`pdf_pymupdf` 7、
`html_trafilatura` 12、`manual` 1）——RSS/JSON 端点挂 `html_trafilatura` 会在 probe 阶段
触发 `KIND_FORMAT_MISMATCH`，候选池也不留这个坑。

---

## §6 与第一轮的关系（不重复计数）

- 第一轮 251 条 provider 记录已融合为 390 条登记记录（v0.6.1）；本轮 107 条**全部是新记录**，
  其中 **6 条显式声明细化/替代第一轮某条**（`previous_source_id` 指向第一轮 provider id）：

| 第二轮 provider id | 第一轮 provider id | 对应我方 source_id |
|---|---|---|
| `src_r2_us_gcp_release_notes_rss` | `src_us_google_gemini_changelog` | `src_yzms7xe2eqfvqe7j` |
| `src_r2_us_hf_transformers_releases` | `src_global_huggingface_hub_api` | `src_4phbydvrght4tgfr` |
| `src_r2_us_faa_uas_data` | `src_us_faa_drs_ads` | `src_va2k5bplb2yqk5lv` |
| `src_r2_eu_easa_drones` | `src_eu_easa_ads` | `src_4ijt4pfbjs7y4io5` |
| `src_r2_us_census_bfs` | `src_us_census_data_api` | `src_x7d77kiblhnd72ti` |
| `src_r2_global_oecd_tiva` | `src_global_oecd_employment_sdmx` | `src_cgfohhqwyhbdspkc` |

- **计数口径**：390（既有）+ 106（本轮新行）= 496；跨轮去重只认 `provenance.provider_record_id`
  与端点 url_key，**不按名称/机构合并**，避免把"同一机构的公告页与统计库"算成一条。
- 第二轮 provider 的 `source_group_id` 一律只作 `provider_group_hint`（我方 group 由
  `identity.group_id_for(org)` 重算，group_reason=`single`），因此**不会污染独立性计数**。
- 与第一轮 44 字段的兼容性由 schema 单测锁定（44 字段全在、无未声明字段、类型域不变）。

---

## §7 测试与验收

```
$ cd backend && pytest tests/test_v062_round2.py -q
27 passed

$ pytest tests -q          # 后端全量（本会话最后一次）
550 passed, 2 failed
```

- 基线为 **361 passed**；本轮新增 27 条，其余增量来自其它 Phase 并行落地的模块
  （`test_v062_budget / collection / deployment / security …`）。
- 这 2 个失败**不在本模块**，都在 `tests/test_v06_1_ingest.py`
  （`test_execute_source_reports_new_articles` / `…_still_delegates_real_legacy_source`），
  属于 `ingest_bridge` 方向的并行改动面。判据：**把 `test_v062_round2.py` 排除后跑全量，
  这两个用例同样失败**（同一时段那次是 "5 failed, 519 passed"，其中就包含这两个）；
  而 `test_v06_registry.py` 单跑 42 passed、与本模块同跑 68 passed。
  全量数字在执行期间会随其它 Phase 的提交抖动，本模块自身稳定 27 passed。
- 本模块 27 条覆盖：枚举映射表/未知值抛错/107 条统一校验/字段兼容/原值保真/幂等/
  复算 52·19·25/19 条 GitHub 派生/OCDS 派生/SAMPLE_VALIDATED 判定/尝试留痕完整性/
  隔离池六项断言/`_due_candidates` 为空/`admission.admit()` 拒绝/原始入口保留/
  适配器与 kind 对齐/台账预算/SDMX 六要素夹具/两个台账片段可机读。

台账片段：`research/v0.6.2/register/R2-01.json`、`research/v0.6.2/register/R2-02.json`。

---

## §8 残余风险

1. **atom 只给最近 10 条**：发布密集的仓库（llama.cpp、transformers）会漏条目；完整采集必须走
   `api.github.com` + `GITHUB_TOKEN` + `ETag`。本轮未配 token，API 路径只验证了连通性
   （限流头显示 60/h、剩余 51），未做全量对拍。
2. **OCDS 只验证了首页**（`limit=20/100`）：`links.next` 的 `cursor` 已实测存在，但未做连续多页
   端到端校验；`awards`/CPV 在城市级小额合同上常为空，字段可用率需按品类统计。
3. **SDMX 数据通道未打通**：OECD `DSD_TIVA_MAINLV@DF_MAINLV,1.2` 的 `all` 与 `/.` 两种键写法
   均返回 HTTP 500（结构端点 200 正常）。六要素抽取器已有夹具单测，但**没有实网统计观测样本**；
   接生产前必须补一次成功的取数（含 `UNIT_MEASURE`/`OBS_STATUS` 维度确认）。
4. **`registry_sources` 没有 provenance/provider_payload 列**（54 列）：溯源只能按 v0.6.1 的
   既定做法写进 `notes`（`provenance={…}`，`ingest_bridge.provenance_shell()` 正是从 notes 读），
   51 字段逐字全量落 sidecar `research/v0.6.2/round2/data/r2_provider_payloads.json`。
   这是**结构缺口**，不是取舍：真要让审计"一条记录点开即见原始 JSON"，需要一次列迁移（归 B/E 组）。
5. **两个次要缺陷未纳入本轮**：`src_r2_jp_meti_iip` 的登记端点是软 404 错误页、
   `src_r2_us_faa_uas_data` 403、`src_r2_ar_indec_stats` 超时。三者仍在池内且禁用，
   需要人工修正 URL 后重跑 probe。
6. **`src_r2_global_oecd_tiva` 的登记 publication_url 是 data-explorer 前端 URL**
   （带 `?pg=0&bp=true&snb=15&tm=TIVA` 这类 SPA 参数），本身不是稳定身份；已派生 SDMX
   structure 端点作证据，但未替换来源身份。
7. **候选池≠可用池**：106 行全部 `enabled=0`。真正启用需要逐条真实 probe + 准入；
   本轮只证明了"不会误入生产"，没有证明"接入质量合格"。
8. **预算纪律偏差**：OCP 单源 6 次（超 3 次上限）、建账前 22 次探索未入账。
   已写入 `budget_deviations.json`，不作为"合规"粉饰；后续轮次必须"先建账、再发第一个请求"。

---

## §9 复现路径

```bash
# 0) 隔离库（绝不碰 workbench.db）
#    sqlite3 backup API 复制 data/runtime/workbench.db -> data/runtime/v062_r2.db

# 1) 复算审计数字（before 证据）
python research/v0.6.2/round2/scripts/r2_repro_check.py      # verdict MATCH

# 2) R2-02 规范化 + 统一 schema 校验
python research/v0.6.2/round2/scripts/r2_normalize.py        # verdict PASS

# 3) R2-01 端点派生 + 20 次真实验证（写台账）
python research/v0.6.2/round2/scripts/r2_endpoints.py        # 19/19 + OCDS = SAMPLE_VALIDATED

# 4) 真实试采 5 源（写台账）
python research/v0.6.2/round2/scripts/r2_sample.py           # 4/5 有样本，SDMX 500 如实记录
python research/v0.6.2/round2/scripts/r2_sdmx_retry.py       # 补一次 `/.` 写法（仍 500）

# 5) 与 390 条三重去重（只建议不合并）
python research/v0.6.2/round2/scripts/r2_dedup.py

# 6) 导入隔离候选池
set IW_DB_PATH=E:\Work\search\iw-v062\data\runtime\v062_r2.db
python research/v0.6.2/scripts/import_round2.py --dry-run
python research/v0.6.2/scripts/import_round2.py --commit

# 7) 文档数字（可复算，无网络）
python research/v0.6.2/round2/scripts/r2_report_numbers.py

# 8) 测试
cd backend && pytest tests/test_v062_round2.py -q            # 27 passed
```
