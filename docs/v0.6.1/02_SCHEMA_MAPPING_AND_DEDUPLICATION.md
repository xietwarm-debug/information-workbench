# v0.6.1 来源登记表融合：字段映射与去重规范

> 交付物：`research/v0.6.1/fusion/`（`mapping_spec.json`、`fuse.py`、`out/`）
> 输入（只读）：`docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json`（我方 141 条）+ `06_SOURCE_REGISTRY_SCHEMA.json`（字段/枚举权威）+ `research/v0.6/source_engineering/src/se_v06/registry.py`（规范化/ID/独立性算法），`research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json`（251 条 × 44 字段）
> 本文所有数字均由 `fuse.py` 运行后写入 `out/fusion_stats.json` / `out/dropped_or_unmapped.json` / `out/review_queue.csv` 后抄录，未做估算。

---

## §0 结论

1. **合并规模**：392 条输入合并为 **390 条**登记记录（我方 141 + Gemini 251 = 392，去重移除 2 条）。按来源归属：`self_built` 140 条、`gemini` 188 条、`merged` 62 条。
2. **字段映射**：Gemini 的 44 个字段**全部有处置结论**——19 个无损映射，25 个有损（其中 18 个只落 `provider_payload`、7 个做枚举降级），**0 个字段静默丢失**，**0 条记录无法映射**。
3. **重合度很低，是互补而非重复**：跨库端点 URL 规范化后完全相同的只有 **1 对**；共享 registrable domain 51 个，涉及我方 73 条、对方 90 条。真正的融合发生在**机构身份层**：41 个我方 org 与 47 个 Gemini publisher 对齐，61 条 Gemini 记录采纳我方组织/发布主体/独立性键，188 条按我方规则派生新身份。
4. **冲突共 424 条**（分布在 234 条记录上），主因是上游**组织粒度过粗**（`org_us_gov` 一条 org 下挂 34 个 publisher、46 条记录）与**分组语义错位**（18 个 `source_group_id` 横跨多个 org）。
5. **审核队列 95 行**：低置信身份候选 25、同域名同主体兄弟入口 38、同 publisher 多栏目（判定为非重复）15、角色/归属冲突 13、国别编码差异 1、端点范围合并 1、license 补位 1、端点类型冲突 1。
6. **独立性口径未被污染**：Gemini 的 `source_group_id` 一律降级为 `provider_group_hint`；按其 group 口径计数会得到 309 个"独立单元"、按其 org 口径 207 个，而我方规则给出 287 个——三者互不相等，说明两套键不能互换。（`independence_key` 数在 P0-1 修复后由 274 变为 287，见 §7.4 脚注。）
7. **质量门**：390/390 条记录通过 v0.6 schema 校验（`records_failed = 0`）；同输入连续两次运行 `merged_registry.json` 的 SHA256 完全一致，可复算；独立复核脚本 `verify.py` 确认我方 141 条原样保留（唯一改动是 1 条 twin 的 `legal` 由上游补位）、provider 251 条全部被吸收、`provider_payload` 与 `gemini_raw` 逐字一致。

---

## §1 两侧数据源与哈希

### 1.1 输入清单与 SHA256

| 侧 | 文件 | 规模 | SHA256 |
|---|---|---|---|
| 我方 | `docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json` | 141 sources / 7 excluded | `0adc7787b3dec37b…` |
| 我方 schema | `docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json` | 29 字段 + `$defs/source` | `44ec927fc738b862…` |
| 对方 | `research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json` | 251 records / 44 fields | `541c4363ba8f06dd…` |
| 对方 CSV | `research/v0.6.1/gemini_raw/03_SOURCE_REGISTRY.csv` | 44 列 / 251 行 | `7fbfe23d0a896375…` |
| 对方文档 | `00_EXECUTIVE_SUMMARY.md` … `09_IMPLEMENTATION_HANDOFF.md` | 9 个 md | 见 `out/input_hashes.json` |

完整哈希（含 9 个 md）写在 `out/input_hashes.json`；**逐条记录级**校验和写在每条 merged 记录的 `provenance.provider_checksum`（`sha256:` + 该上游原始对象规范化 JSON 的摘要），可定位到"这一条结果由哪一条上游记录、哪个版本的字节生成"。

### 1.2 关于"prior audit"

开工时 `research/v0.6.1/gemini_audit/audit_report.json` 与 `issues.jsonl` **尚不存在**（目录里只有 `_work_gem_audit/` 下两个脚本），因此本层先**自建字段分析**：44 字段的取值分布与基数、空值率、枚举越界、URL 合法性与端点重复、组织/分组/域名三方交叉一致性。

并行审计在 20:11–20:14 落地后，本层补做**口径交叉核对**（写入 `fusion_stats.audit_crosscheck`），7 项独立指标**全部一致**：

| 指标 | 审计值 | 本层值 | 一致 |
|---|---|---|---|
| provider 内共享端点组数 | 1 | 1 | ✓ |
| 同 publisher 多记录 | 27 | 27 | ✓ |
| publisher 跨多 org | 0 | 0 | ✓ |
| 一个 org 挂多 publisher | 20 | 20 | ✓ |
| `organization_id` 去重数 | 98 | 98 | ✓ |
| `source_group_id` 去重数 | 195 | 195 | ✓ |
| license 去重值数 | 151 | 151 | ✓ |

审计总体结论 **PASS WITH FIXES**、生产融合 **CONDITIONAL**（"可作候选池导入，不可直接作为生产事实源"）。这与本层取向一致：**保留全部候选，把语义问题显性化到 `identity_conflicts` 与审核队列，而不替上游做隐式修补**。唯一方法论差异是镜像判定（见 §5.1）：审计按 publisher/结构启发式给出 10 个"疑似镜像组"，本层按 URL 结构判定为 0 组、因此不做任何镜像合并——本层取更保守的一端。

`issues.jsonl` 中的记录级问题可后续按 `kind` 前缀 `audit:` 并入 `review_queue.csv`，无需改代码。

---

## §2 字段映射全表（44 行）

映射原则三条，先于逐字段规则：

- **R1 权威方向**：我方 schema 是目标枚举的唯一来源；上游值只能"落进"既有字段，不能反向扩张我方字段集。上游 44 个字段中有 18 个在我方 schema 中**没有具名对应物**，它们不新建字段，而是逐字进入 `provider_payload`。
- **R2 不伪造**：上游 null / 空列表 → 目标字段留空或落 `unknown`，绝不顶替成看似可信的默认值；所有落空行为在 `provenance.identity_conflicts` 或 `out/dropped_or_unmapped.json` 留痕。
- **R3 可回滚**：任何被降级映射的值，其原文都还在 `provider_payload`（完整 44 字段原始对象）与 `legal.notes`/`notes` 的 `[gemini.*]` 前缀段里，可逐字回滚。

| # | Gemini 字段 | 我方目标 | 转换规则 | 有损 | 未知/缺失表示 |
|---|---|---|---|---|---|
| 1 | `source_id` | provenance.provider_record_id（+ provider_payload.source_id） | 不映射为我方 source_id：我方 ID 一律由 `source_id_for(endpoint)` 重算；原值仅作溯源锚点 | 否 | 空值即字段缺失，记 provider_record_id=null 并在 review 中标记 |
| 2 | `publisher_id` | publisher_id | 经身份解析对齐到我方 publisher_id；未对齐时由 `publisher_id_for(publisher_name, official_website)` 派生 | 否 | 未对齐则派生，并记 provider_publisher_id |
| 3 | `organization_id` | organization_id | 不采用原值；由 publisher_name + official_website 域名重算 `organization_id_for()` | 否 | official_website 缺失时退回 `organization_id_for(publisher_name)` |
| 4 | `source_group_id` | provider_group_hint | 原值逐字存入 provider_group_hint，**不参与任何独立性计数** | 否 | 缺失则 hint=null，我方 group 照常派生 |
| 5 | `parent_source_id` | provider_payload.parent_source_id | 仅入 payload | 否 | 251/251 为 null，无信息损失 |
| 6 | `name` | display_name | 原值作显示名（中文），长度 2–160 校验 | 否 | 回退 original_name → publisher_name |
| 7 | `original_name` | provider_payload.original_name（+ notes 附注） | 原文名不覆盖 display_name；notes 追加 `[gemini.original_name] …` | 是 | null 则不加附注 |
| 8 | `publisher_name` | publisher_name | 对齐成功取我方规范名，否则保留原值 | 否 | 空串直接拒绝（minLength=2）→ 记 dropped |
| 9 | `country` | country | INT→GLOBAL；其余原样（UK/GB 仅比较时归一，不改写我方值） | 否 | 缺失 → GLOBAL + 记 country_missing |
| 10 | `region` | provider_payload.region | 仅入 payload | 是 | null 保持 null |
| 11 | `languages` | languages | 逐项过 schema 正则 `^[a-z]{2}(-[A-Za-z]{2,4})?$`，保留首 6 项 | 是 | 空列表 → `["en"]` 兜底 + 记 language_missing |
| 12 | `domain` | domain_category | 12 个中文大类 → 我方 11 类枚举（见 §3.5）；金融类遇交易所改判 listed_filings | 是 | 未收录值 → other + 记 domain_unmapped |
| 13 | `subdomains` | provider_payload.subdomains | 仅入 payload | 是 | 空列表保持空 |
| 14 | `source_type` | publisher_role | SOURCE_TYPE_TO_ROLE（见 §3.1）6→7 枚举 | 是 | 未收录值 → primary 兜底 + 记 role_unmapped |
| 15 | `content_types` | provider_payload.content_types | 仅入 payload，并作 endpoint_kind 旁证 | 是 | 保持 null |
| 16 | `official_website` | evidence[]（+ org/pub 域名键） | 规范化后并入 evidence；作 `organization_id_for` 域名键 | 否 | 缺失则退回 collection_endpoints[0] 域名 |
| 17 | `publication_url` | evidence[] | 并入 evidence；不作 endpoint | 否 | 缺失则不并入 |
| 18 | `description` | notes | 追加 `[gemini.description] ` | 否 | 缺失则不追加 |
| 19 | `collection_methods` | endpoint_kind | METHOD_PRIORITY 取首个命中（见 §3.2），再与 URL 形态一致性校验 | 是 | 空列表 → html_list + 记 method_missing |
| 20 | `collection_endpoints` | endpoint / alt_endpoints | [0] → endpoint，其余 → alt_endpoints（去重、限 8 条、须 http(s)） | 否 | 空列表 → 不建源，记 dropped(no_endpoint) |
| 21 | `api_documentation_url` | evidence[]（+ payload） | 并入 evidence | 否 | 91 条 null，跳过 |
| 22 | `authentication` | access_mode（主判据）+ auth_notes | AUTH_RULES（见 §3.3） | 是 | 未知取值 → unknown + 记 auth_unmapped |
| 23 | `access_cost` | access_mode（次判据）+ legal.notes | 与 authentication 联合判定 | 否 | 缺失视为 FREE 但不单独降级 |
| 24 | `rate_limit` | rate_policy.min_interval_s（可解析时）+ payload | 正则解析 "N req/秒" → 秒（≥1） | 是 | 244/251 为 null → 只留 recommended_poll |
| 25 | `publication_schedule` | provider_payload（+ notes） | 仅入 payload | 是 | null 保持 null |
| 26 | `recommended_poll_interval_minutes` | rate_policy.recommended_poll | 桶化成 9 档（见 §3.6） | 是 | 缺失则置空 |
| 27 | `fulltext_available` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 28 | `historical_data_available` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 29 | `license` | legal.license | LICENSE_RULES 有序匹配：151 值 → 6 枚举（见 §3.4） | 是 | 不命中 → unknown，原文进 legal.notes |
| 30 | `usage_restrictions` | legal.notes | 追加 | 否 | 缺失则不追加 |
| 31 | `quality_score` | provider_payload.quality_score | 仅入 payload，**不并入我方 quality.score** | 是 | null 保持 null |
| 32 | `score_breakdown` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 33 | `quality_tier` | provider_payload.quality_tier | 仅入 payload（S 档我方无） | 是 | null 保持 null |
| 34 | `verification_status` | provenance.research_verification | 逐字保留 4 值 | 否 | 缺失 → null |
| 35 | `verification_date` | provenance.research_verification_date | 原值 YYYY-MM-DD | 否 | 缺失 → null |
| 36 | `verification_evidence_urls` | evidence[] | 并入（去重、限 8） | 否 | 缺失 → 只依赖 official_website |
| 37 | `weak_signal_value` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 38 | `business_opportunity_value` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 39 | `known_biases` | provider_payload | 仅入 payload | 是 | 空列表保持空 |
| 40 | `limitations` | provider_payload（+ notes 摘要） | 仅入 payload；首条并入 notes | 是 | 空列表保持空 |
| 41 | `independent_crosscheck_sources` | provider_payload | 仅入 payload | 是 | 空列表保持空 |
| 42 | `recommended_usage` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 43 | `default_enabled` | provider_payload | 仅入 payload | 是 | null 保持 null |
| 44 | `notes` | notes | 追加 `[gemini.notes] ` | 否 | 缺失则不追加 |

上表为 `mapping_spec.json` 的人读版；JSON 中每条另含 `note`（为何这样设计）与 `unknown_repr`，机器版为准。**有损计 25 条**：`original_name, region, languages, domain, subdomains, source_type, content_types, collection_methods, authentication, rate_limit, publication_schedule, recommended_poll_interval_minutes, fulltext_available, historical_data_available, license, quality_score, score_breakdown, quality_tier, weak_signal_value, business_opportunity_value, known_biases, limitations, independent_crosscheck_sources, recommended_usage, default_enabled`。

---

## §3 枚举转换规则

### 3.1 `source_type` → `publisher_role`

| Gemini source_type | 条数 | 我方 publisher_role | 依据 |
|---|---|---|---|
| PRIMARY_RECORD | 190 | primary | 自有原始记录 |
| PRIMARY_STATEMENT | 19 | primary | 主体自己的官方表述 |
| ORIGINAL_RESEARCH | 17 | primary | 自有研究产出 |
| INDEPENDENT_ANALYSIS | 2 | primary | 第三方分析，本身即一手观点 |
| INDEX_OR_AGGREGATOR | 20 | index | 索引/聚合口径 |
| COMMUNITY_SIGNAL | 3 | aggregator | 社区/众包信号 |

`INDEX_OR_AGGREGATOR` 有误标（如 "Hugging Face Hub API"、"OSV.dev"、"ModelScope 官方文档" 实为自建一手源），故与我方 role 冲突时不采纳其标签，改记 `identity_conflicts(role_conflict)` 进队列（7 条）。

### 3.2 `collection_methods` → `endpoint_kind`

优先级（首命中）：`MANUAL_ONLY→manual_only` → `RSS→rss` → `ATOM→atom` → `SITEMAP→sitemap` → `GRAPHQL_API→json_api` → `REST_API→json_api` → `OPEN_DATA→open_data` → `PDF_DOCUMENT→pdf_doc` → `HTML_MONITOR→html_list` → `MANUAL_SEARCH→manual_only`。命中后再做 URL 形态校验。

| 规则触发 | 条数 | 处理 |
|---|---|---|
| REST_API + OPEN_DATA 并存 | 50 | 取 json_api（增量优先，bulk 退为 alt） |
| 声明 PDF_DOCUMENT 但端点非 `.pdf` | 19 | 降为 html_list（PDF 是附件） |
| 声明 API 但端点形似 HTML 页（`.html/.php/.aspx`） | 7 | 降为 html_list |
| 仅人工类方法 | 3 | manual_only |
| GRAPHQL_API（我方无此枚举） | 2 | 记 json_api（lossy） |

分布：json_api 116、html_list 72、open_data 28、atom 15、rss 15、manual_only 3、pdf_doc 1、sitemap 1（未合并前的 Gemini 侧口径）。

### 3.3 `authentication` × `access_cost` → `access_mode`

| authentication | access_cost | access_mode | 条数 |
|---|---|---|---|
| NONE / USER_AGENT_REQUIRED | FREE | open | 185 |
| NONE / USER_AGENT_REQUIRED / LOGIN_OPTIONAL | FREEMIUM | open | 3 |
| LOGIN_OPTIONAL | FREE | open | 6 |
| API_KEY_FREE / API_KEY_OPTIONAL / TOKEN_OPTIONAL / OAUTH2_FREE | FREE/FREEMIUM | free_key | 49 |
| API_KEY_PAID_OR_FREE_TIER | FREEMIUM | free_key | 1 |
| API_KEY_PAID_OR_FREE_TIER | PAID | institutional | 0 |
| API_KEY_APPROVAL / APPROVAL_REQUIRED / LOGIN_REQUIRED | 任意 | institutional | 5 |
| 其它 + PAID | — | institutional | 1 |

结果分布：open 194、free_key 51、institutional 6、unknown **0**（规则已覆盖全部 251 条）。`USER_AGENT_REQUIRED` 归 open：只需 UA 字符串、无需凭证；`LOGIN_REQUIRED` 归 institutional：需要账号，不能匿名程序化采集，但也不是纯人工。

### 3.4 `license` → `legal.license`

有序匹配 151 个自由文本（public_domain → 专有 → 需协议 → 政府开放 → 开放许可 → unknown）：

| 目标枚举 | 条数 | 典型原文 |
|---|---|---|
| public_domain | 66 | Public Domain (U.S. Government Work)、CC0 1.0 |
| gov_open_data | 39 | Government Public Information、Open Government Licence v3.0、European Commission Reuse Notice |
| all_rights_reserved_metadata_only | 35 | Proprietary、CAICT Copyright |
| open_license | 35 | CC-BY-4.0、Apache-2.0、MIT、CC-BY-SA 3.0 IGO |
| requires_agreement | 33 | Llama Community License、Gemma Terms of Use、CVE Program Terms of Use |
| unknown | 43 | PostgreSQL License、W3C Document License、ESMA Legal Notice、RBI Open Access… |

43 个 unknown 的原文全部保留在 `legal.notes` 与 `provider_payload.license`，并在 `dropped_or_unmapped.json.enum_fallbacks` 中列全。

### 3.5 `domain` → `domain_category`

| Gemini domain | 条数 | 我方 domain_category | 说明 |
|---|---|---|---|
| AI与计算技术 | 55 | ai_compute | — |
| 政策与法律 | 33 | gov_policy | — |
| 工程与制造 | 26 | engineering | — |
| 金融与投资 | 23 (+4) | macro_econ（4 条改判 listed_filings） | 交易所/证券监管实体改判 |
| 生命科学与医疗 | 20 | health | — |
| 经济与商业 | 17 | macro_econ | — |
| 数学与基础科学 | 17 | research | — |
| 职业与教育 | 14 | jobs_demand | — |
| 能源与环境 | 12 | energy_env | — |
| 社会与人口 | 7 | social_pop | — |
| 历史与文化 | 12 | other | 我方 11 类无文博类目 |
| 农业与食品 | 11 | other | 我方 11 类无农业类目 |

### 3.6 其余枚举

- `recommended_poll_interval_minutes` → `rate_policy.recommended_poll`：≤5m→5m、≤15→15m、≤60→1h、≤360→6h、≤720→12h、≤1440→24h、≤2880→48h、其余→weekly。分布：24h 84、weekly 58、6h 52、12h 40、48h 12、1h 4、15m 1（4320 分钟 72h 无对应档，落 weekly；10080 为每周一次，正好）。
- `country`：`INT`(16) → `GLOBAL`；`EU`(24) 原样保留（schema 允许 2 位大写，但 EU 非 ISO 3166-1 α-2，见 §10）。
- `languages`：16 种取值全部通过 schema 正则；超 6 项截断仅影响 2 条。
- **派生字段**（上游无对应物，由我方规则生成）：`source_id = source_id_for(endpoint)`；`channel_id = channel_id_for(source_id, slug(name))`；`status = candidate`；`observed_format = not_probed`；`probe.*` 全 false / null 且 `tested_at` 缺省（schema 中 `tested_at` 为 string，不可填 null，故整个字段省略，未探测状态由 `provenance.programmatic_verification.level = not_probed` 表达）；`adapter = {name: manual, degradation_path: none}`；`evidence` 取 official_website → verification_evidence_urls → publication_url → endpoint 的前 8 条合法 URL。

---

## §4 身份解析三级规则与阈值

### 4.1 规则与评分

| 级 | 规则 | 输入键 | 置信度 | 命中数 |
|---|---|---|---|---|
| A | 端点 URL 相同 | `registry.url_key()`（去 scheme/去跟踪参数/去 index 页/排序 query） | 1.00 | 1 对 |
| B | 同注册域 + 发布主体名相似 | `registrable_domain`（**排除平台域名**）+ `name_sim(publisher_name)` | `name_sim + 0.10`（域命中） | 见 C |
| C | 机构名相似 | `name_sim(organization_name ↔ publisher_name)` | `name_sim + 0.10(域) + 0.08(缩写)`，上限 0.99 | 95 候选 |

`name_sim` 用 `SequenceMatcher` 跑**多规范化变体取最大值**：原文、去括号正文、括号内别名、去国名前缀（`中华人民共和国`/`中国`/`the`）、`U.S.→us`、`&→and`、去标点。因此 `U.S. Food and Drug Administration (FDA)` ↔ `US Food and Drug Administration` = 1.000，`中华人民共和国人力资源和社会保障部 (MOHRSS)` ↔ `人力资源和社会保障部` = 1.000。机构级只用 `organization_name`，**绝不拿我方 publisher 名去比对方的 publisher 名**——否则"我方 org=GitHub（下挂 publisher Hugging Face）"会被误配到对方的 Hugging Face。

### 4.2 阈值与判定

| 阈值 | 值 | 含义 |
|---|---|---|
| HIGH | conf ≥ 0.90 **且**有独立佐证 | 自动采纳我方身份 |
| MED | 0.70 ≤ conf < 0.90 | 只进人工队列，**不改写** |
| NAME_HIGH | name_sim ≥ 0.95 | 与国家码一致时可单独作佐证 |
| 否决 | 双方均有硬缩写且互斥、且无域名佐证 | 直接判为不同机构，连队列都不进 |

"独立佐证" = 域名命中（去掉平台域名）／缩写命中／规范化后完全同名／同国家且 name_sim ≥ 0.95。这条约束拦住了最危险的一类误配：`US National Archives` ↔ `The National Archives (UK)`，name_sim 0.941 但国家不同、无域名交集 → 降级人工（而不是自动合并）。缩写否决拦住了 `NASA↔NOAA`、`EMA↔ESMA`、`WTO↔WHO`、`IEA↔IRENA`、`OECD↔OPEC`、`DOAJ↔香港律政司(DoJ)`、`OpenAIRE↔OpenAI`（最后这条 0.857 仍留在队列，供人复核）。

### 4.3 对齐结果

| 项 | 数量 |
|---|---|
| 参与打分的 (our_org × provider_pub) 对 | 109 org × 214 pub → 95 个 ≥0.70 候选 |
| high（自动采纳） | 47 |
| medium（进队列） | 14 |
| rejected（缩写互斥否决） | 34 |
| 对齐到的我方 org | 41 |
| 对齐到的 provider publisher | 47 |
| 采纳我方身份的 Gemini 记录 | 61 |
| 按我方规则派生身份的 Gemini 记录 | 188 |

约束为"一个 provider publisher 只归一个我方 org"（取最高分），但**允许一个我方 org 吸收多个 provider publisher**——`European Commission` 一个 org 吸收了 7 个 publisher（`pub_eu_ec`、`pub_eu_ec_cnect`、`pub_eu_eurostat`、`pub_eu_dg_fisma/just/empl/sante`），这正是机构层与发布主体层的正确关系。

### 4.4 判定样例

| our_org | provider_pub | conf | 判定 | 关键证据 |
|---|---|---|---|---|
| OpenAI | pub_us_openai | 0.99 | high（采纳） | name_sim 1.000 + domain openai.com |
| US Food and Drug Administration | pub_us_fda | 0.99 | high | name_sim 0.947（去括号变体）+ domain fda.gov |
| 中华人民共和国海关总署 | pub_cn_gacc（统计分析司） | 0.915 | high | 子单位被正确上卷到母机构 + domain customs.gov.cn |
| 香港特别行政区政府 | pub_hk_censtatd（统计处） | 0.857 | medium | 部门级子单位，进队列等人工裁决 |
| US National Archives | pub_uk_tna（The National Archives UK） | 0.941 | medium | 名称近但国家不同、无域名交集 → 不自动合并 |
| NASA | pub_us_noaa | 0.75 | rejected | 缩写互斥（nasa vs noaa），直接否决 |
| OpenAIRE | pub_us_openai | 0.857 | medium | 近似但属不同机构（文献基础设施 vs 模型厂商），留人工 |

这张表浓缩了本层的取舍：**宁可让 14 个候选排队，也不让 1 个错误合并进入独立性计数**，因为错误合并会直接污染下游弱信号统计，而漏合并只是降低召回。

---

## §5 去重结果

### 5.1 判定表：什么算重复，什么不算

| 情形 | 判定 | 依据 | 命中 |
|---|---|---|---|
| 我方内部端点相同 | 重复（应为 0，做体检） | `find_duplicate_endpoints` | 0 组 |
| 我方内部同端点绑不同 publisher | 冲突（应为 0） | `find_identity_conflicts` | 0 组 |
| 跨库端点 `url_key` 相同 | **重复**，合并为一条 | 规则 A | 1 对 |
| provider 内部同端点 | **重复**，合并 | `url_key` | 1 组 / 2 条 |
| 同 publisher 多条记录（多栏目/多接口） | **不是重复** | 端点各异，服务不同内容 | 27 个 publisher / 64 条 |
| 同 domain 不同路径，同 publisher 名 | **不是重复**（兄弟入口），进队列 | 规则 B 负向 | 38 对 |
| 同路径不同主机（R3） | 需人工，且先做通用路径过滤 | `PATH+/host` | 原始 8 组 → 确认镜像 0 组 |
| `name` 规范化后同名 | 重复（兜底规则） | slug 相同 | 0 组 |

R3 的 8 组原始命中全是 API 根路径（`/`、`/docs/`、`/api/`、`/apis/`、`/v2/`、`/search/`、`/api/records/`、`/blog/`），跨主机只是"不同机构都用了同一路径词"，不是镜像。因此本层对 R3 增加了"路径层级 ≥2 且非通用占位路径"的过滤，最终**确认镜像 0 组**——这一点必须写清：Gemini 侧不存在镜像站，其 195 个 `source_group_id` 的聚合动机是**主题**而非镜像。

"兄弟入口"典型样例（38 对中的代表，全部判定为非重复）：

| 我方端点 | 对方端点 | 判断 |
|---|---|---|
| `openai.com/news/rss.xml` | `developers.openai.com/api/docs/changelog` | 新闻流 vs 变更日志，两条都留 |
| `www.bls.gov/feed/bls_latest.rss` | `api.bls.gov/publicAPI/v2/timeseries/data/` | 发布 feed vs 时序 API，同一数据两个入口 |
| `www.stats.gov.cn/sj/zxfb/` | `data.stats.gov.cn/` | 发布页 vs 数据库子域（我方 2 条已在同一 `source_group_id`） |
| `www.ecb.europa.eu/rss/press.html` | `data.ecb.europa.eu/help/api/data` | 新闻 RSS vs 数据 API |
| `api.unhcr.org/population/v1/population/` | `api.unhcr.org/population/v1/demographics/` | 同一 API 族的两个资源，**保留但建议同组** |

最后一行提示一个灰度：同 API 族的不同资源既不是镜像也不是完全独立的信源，本层不自动判重，交给 `review_queue.csv` 的 `sibling_same_publisher_same_domain` 行；建议决策是"保留 + 归入同一 `source_group_id`"，避免事件级重复计数。

### 5.2 唯一一组 provider 内部重复

`//open.fda.gov/data/downloads/` 同时被 `src_us_openfda_drug_api`（药品）与 `src_us_openfda_device_api`（器械）使用：同一页面是两类数据集的下载入口。按端点身份判为同一 source，取页面级合并，两条原始对象都保存在 `provider_payload.merged_siblings`，并在记录上记 `identity_conflicts(shared_endpoint_scope_merged)`，队列给出"待人工拆分到 channel/adapter 配置"的建议。**副作用明示**：合并后 `DOCS_VERIFIED` 计 122 而非 123，因为 device 那条的核验状态已移入 siblings。

### 5.3 我方与 provider 的"同 publisher 多栏目"

`pub_us_openai` 4 条（changelog / models / pricing / safety）、`pub_anthropic` 4 条、`pub_us_bls` 3 条……这些是**同一发布主体的不同栏目/接口**，端点各不相同，合并会破坏采集语义，故全部保留，并在 `review_queue.csv` 以 `same_publisher_multiple_columns_confirmed_not_duplicate` + `decision=auto:keep_all` 存档 15 行（覆盖 27 个 publisher 中的前 15 个，其余同类判定逻辑一致）。

---

## §6 身份冲突清单

融合共登记 **424 条冲突**，落在 234 条记录上。分类计数：

| 冲突类型 | 条数 | 含义 |
|---|---|---|
| `new_identity_no_candidate` | 176 | 无任何 ≥0.70 候选，按规则登记为新 org（非冲突，属正常新增，仅留痕） |
| `provider_org_too_coarse` | 156 | 该记录所属 Gemini org 下挂了多个 publisher |
| `provider_group_spans_multiple_orgs` | 51 | 该记录的 Gemini group 横跨多个 org |
| `country_encoding_difference` | 13 | 国别编码口径差异（成员国 vs EU/INT） |
| `unresolved_identity` | 12 | 有中等候选但未达门限，身份暂派生 |
| `role_conflict` | 7 | 我方 role 与 `source_type` 映射结果不一致 |
| `org_parent_conflict` | 6 | 同一 publisher 被上游挂到不同上级 org |
| `shared_endpoint_scope_merged` / `license_filled_from_provider` / `endpoint_kind_conflict` | 各 1 | 见 §5.2 与 §9 |

### 6.1 同 publisher 多个 org

**provider 内部为 0**：251 条里没有任何一个 `publisher_name` 出现在两个 `organization_id` 下（做 44 字段交叉统计可验）。真正的"同主体多 org"出现在**跨库**：

| publisher | 我方 org | Gemini org | 判断 |
|---|---|---|---|
| GitHub | GitHub（独立 org） | `org_microsoft` | Microsoft 子公司；我方单列，保留 |
| Google DeepMind | Google DeepMind（独立 org） | `org_alphabet` | Alphabet 子公司；我方单列 |
| WHO / UNHCR | WHO / UNHCR（各自 org） | `org_un` | 专门机构 vs 母体；我方单列 |

我方口径是"primary 角色按 org 计独立性"，因此把子公司与母体分列会**高估**独立信源数（GitHub 的 API 与 Microsoft 的博客不是独立事件源）。这 6 条冲突建议在 v0.6.2 用 `group_reason=parent_subsidiary` 把父子归到同一 `independence_key`，而不是改 org。

### 6.2 同 org 多个域名

- `org_us_gov` 一个 org 覆盖 **37 个注册域**（fda.gov、nist.gov、bls.gov、sec.gov、noaa.gov…），34 个 publisher、46 条记录。若按它做 org 级独立性，全美联邦 46 个入口会塌缩成 1 个独立单元。
- `org_cn_gov` 19 个 publisher、`org_eu` 18 个、`org_un` 11 个、`org_uk_gov` 10 个、`org_jp_gov` 6 个，同类问题共 **20 个 org**。
- **同一域名被多个 org 使用**：`github.com` 被 13 个 org 共用、`github.io` 2 个、`copernicus.eu` 2 个。这直接证明"同域名 ⇒ 同机构"是错的，故 §4 把平台域名列入排除集，域名只能作**佐证**不能作判据。

### 6.3 双子组语义冲突

18 个 `source_group_id` 横跨多个 org，全部是**主题分组**：

| group | 覆盖 org | 记录数 |
|---|---|---|
| `grp_research_funding` | org_cn_gov, org_eu, org_jp_jsps, org_uk_gov, org_us_gov | 6 |
| `grp_clinical_trials` | org_cn_chictr, org_eu, org_in_gov, org_un, org_us_gov | 5 |
| `grp_global_cve` | org_eu, org_mitre, org_us_gov | 3 |
| `grp_consumer_recalls` | org_cn_gov, org_eu, org_us_gov | 3 |
| `grp_occupation_taxonomies` / `grp_food_safety` / `grp_national_archives` / `grp_digital_libraries` / `grp_open_museums` | 各 3 个 org | 各 3 |
| `grp_oss_vuln` | org_alphabet, org_microsoft | 2 |
| 其余 8 个（patents / aviation_safety / internet_telemetry / open_bibliometrics / open_science_repos / protein_bioinfo / global_epidemiology / us_courts） | 各 2 个 org | 各 2–3 |

把 `grp_clinical_trials` 当独立性键，会把 WHO、NLM、EU、中国临床试验注册中心、印度 ICMR 五个**互不隶属**的机构算成 1 个信源——这是不可接受的去偏置方向。

### 6.4 角色冲突（7 条）

| 记录 | 我方 org 角色 | 上游 source_type | 保留 |
|---|---|---|---|
| `src_ch_cern_opendata_api` | CERN: index（与 primary 各 1） | PRIMARY_RECORD | 我方 |
| `src_us_fred_api` | FRED: primary | INDEX_OR_AGGREGATOR | 我方 |
| `src_global_ghsa_api` | GitHub: index/republisher | PRIMARY_RECORD | 我方 |
| `src_global_huggingface_hub_api` | Hugging Face: primary | INDEX_OR_AGGREGATOR | 我方 |
| `src_us_clinicaltrials_api_v2` | NLM: index/primary | PRIMARY_RECORD | 我方 |
| `src_global_who_ictrp` | WHO: primary×2 | INDEX_OR_AGGREGATOR | 我方 |
| `src_cn_caict_whitepapers` | CAICT: republisher | ORIGINAL_RESEARCH | 我方 |

### 6.5 国别编码差异（13 条）

11 条是 EU 机构（我方给 BE/NL/DE，Gemini 给 EU）、2 条是国际组织（我方 US/CH，Gemini 给 INT→GLOBAL）。**不是实质冲突**，是编码口径差异：建议我方保留国籍字段，新增 `supra_national` 标记，不改写 `country`。

---

## §7 独立性口径处理：为什么不用 Gemini 的 group

### 7.1 我方规则（权威，原样保留）

六层身份（`se_v06.registry`）：`organization_id` → `publisher_id` → `source_id` → `channel_id` → `source_group_id` → `material_id`。独立性双口径：

- `source_group_id` 用于事件级（镜像/转载/多语种/多库收录归一组）；
- `organization_id` 用于信号级（最保守的独立机构计数）；
- `source_id` 只管"从哪里取"，**绝不参与独立性判断**；
- `independence_key` 默认 = `organization_id`；**非 primary 角色**（index/republisher/manual）改为 = `source_group_id`，避免发现通道冒领机构级独立性。实测我方 141 条中 `independence_key ≠ organization_id` 的有 26 条，全部是 index/republisher/manual。

Gemini 记录完全套用同一函数，只换了输入：`organization_id_for(publisher_name, official_website)`、`publisher_id_for(...)`、`source_id_for(endpoint)`、`source_group_id = source_id`（除非对齐到我方且我方该 org 在 v0.6 中只有一个 group，则继承该 group）。

### 7.2 为什么拒绝上游的 `source_group_id`

1. **语义不同**：它是主题标签，不是独立性分组（§6.3：18 个 group 跨 org）。
2. **会系统性低估独立性**：`grp_clinical_trials` 把 5 个独立机构压成 1 个。
3. **也无法保证"同源同组"**：它把同一 publisher 的不同栏目放在不同 group（如 `grp_openai_platform` 3 条 vs 其他 OpenAI 记录无组），而在需要归并时又跨机构归并——两个方向都不可靠。
4. **数字自证**：同一批 390 条记录，按其 group 口径得到 **309** 个独立单元，按其 org 口径得到 **207** 个，二者相差 102——一套自洽的独立性体系不该出现这种量级的互相矛盾。

因此 `source_group_id` 一律降级为 `provider_group_hint`（**只读提示**，可作人工归组的线索，不参与任何计数）。

### 7.3 为什么也不采用其 `organization_id`

98 个 org 覆盖 251 条（`org_us_gov` 46、`org_eu` 20、`org_cn_gov` 20、`org_un` 14）——它表达的是"主权实体/母体机构"，而我方需要的是"可归属的发布机构"。采用它会让 390 条记录只剩 207 个独立单元（膨胀比 1.88），而正确做法是用 `publisher_name + official_website` 派生细粒度 org（275 个 org，膨胀比 1.42）。

### 7.4 口径对比

| 口径 | 独立单元 | 记录/单元 | 评价 |
|---|---|---|---|
| 我方 `independence_key`（primary→org，非 primary→group） | **287** | 1.36 | 本层采用 |
| 我方 `organization_id`（纯 org 计数） | 275 | 1.42 | 事件级视图 |
| 我方 `source_group_id`（纯 group 计数） | 343 | 1.14 | 事件级上界 |
| 若采用 Gemini `organization_id` | 207 | 1.88 | 过度合并，否决 |
| 若采用 Gemini `source_group_id` | 309 | 1.26 | 主题分组，否决 |

> **上表为 P0-1 修复后的复算值**（`research/v0.6.1/records/independence_after_fix.json`，口径出口 `service.independence_summary()`）：org 261 → 275、`independence_key` 274 → 287。旧值（261 / 274 / 1.49）对应"平台域名被当作机构键"的错误口径——`github.com`、`www.gov.uk`、`ec.europa.eu` 这类多租户主机上的不同机构被并成一家，因此旧数不可用。修复只改机构键，`source_id / channel_id / 端点` 一律未动，故 `source_group_id` 计数 343 不变。

---

## §8 融合前后统计

### 8.1 计数

| 指标 | 值 |
|---|---|
| 我方输入 | 141 |
| Gemini 输入 | 251 |
| 融合前合计 | 392 |
| 去重移除 | 2（跨库 1 + provider 内部 1） |
| **融合后** | **390** |
| 其中 self_built / gemini / merged | 140 / 188 / 62 |
| 我方来源记录 / provider 来源记录 | 141 / 249 |
| schema 校验通过 | 390 / 390 |
| 上游记录完整性（`fusion_stats.integrity`） | 我方 141/141 保留、provider 251/251 被吸收（含 1 条 sibling）、`provider_payload` 逐字一致 0 处偏差 |

### 8.2 分域（domain_category）

| 域 | 我方 | Gemini | 融合后 |
|---|---|---|---|
| ai_compute | 17 | 55 | 72 |
| macro_econ | 18 | 40 | 57 |
| gov_policy | 19 | 33 | 52 |
| research | 29 | 17 | 46 |
| engineering | 8 | 26 | 34 |
| health | 12 | 20 | 31 |
| energy_env | 14 | 12 | 26 |
| other | 0 | 23 | 23 |
| jobs_demand | 8 | 14 | 22 |
| listed_filings | 10 | 4 | 14 |
| social_pop | 6 | 7 | 13 |

结构变化：我方偏 `research`（29）与 `gov_policy`（19），Gemini 偏 `ai_compute`（55）与 `engineering`（26）；融合后 `ai_compute` 成为第一大类（72），`research` 从第一降到第四——**互补性明显，重复极少**。

### 8.3 接入方式（endpoint_kind，融合后）

json_api 157、html_list 117、rss 54、open_data 27、atom 20、manual_only 6、pdf_doc 3、email 2、sitemap 1、xml_api 1、calendar 1、js_render 1。Gemini 侧以 API/数据为主（json_api+open_data 占 144/249），我方以 feed/HTML 为主，恰好补上结构化接口与官方文档入口的缺口。

### 8.4 访问模式与核验状态

- access_mode（融合后）：open 294、free_key 67、unknown 16（全为我方历史值）、institutional 6、blocked 4、manual 3。
- 调研侧核验 `research_verification`：仅我方 140 条无此状态；DOCS_VERIFIED 122、CHANNEL_VERIFIED 98、OFFICIAL_PAGE_VERIFIED 26、RESTRICTED 4。
- 程序化核验 `programmatic_verification`：我方 verified 75 / degraded 41 / probed 13 / dead 8 / suspended 4；Gemini 侧 249 条全部 `not_probed`（本层不做联网探测）。
- 两家口径**从不混算**：`quality.score` 只对 self_built 记录存在，Gemini 自评分（score 90 / tier S）只进 `provider_payload`，`quality_basis` 字段逐条写明"口径不可比"。

---

## §9 人工审核队列说明与建议决策

`out/review_queue.csv` 共 **95 行**，列为 `kind, records, evidence, suggested_action, reviewer, decision`（`reviewer`/`decision` 留给人工填写，机器判定填 `auto:...`）。

| kind | 行数 | 代表证据 | 建议决策 |
|---|---|---|---|
| `sibling_same_publisher_same_domain` | 38 | `same_domain=openai.com; publisher_name_sim=1.000; 我方=/news/rss.xml vs 对方=/api/docs/changelog/` | 保持两条独立 source（同主体多入口）；若确认为镜像，把端点并入 `alt_endpoints` 并同组 |
| `low_confidence_identity_match` | 25 | `OpenAIRE ↔ CERN/OpenAIRE` 0.880；`香港特区政府 ↔ 特区政府统计处` 0.857；`Federal Reserve System ↔ Board of Governors` 0.756 | 逐条确认：属"母子/部门"关系的，**合并到母体 org 并置 `group_reason=parent_subsidiary`**；属同一实体的直接改写 `organization_id` |
| `same_publisher_multiple_columns_confirmed_not_duplicate` | 15 | `pub_us_openai` 下 4 条端点各异 | 已自动判定 keep_all，仅存档 |
| `role_conflict` | 7 | `WHO: 我方 primary vs 上游 INDEX_OR_AGGREGATOR` | 保留我方；把上游标签记入 `provider_payload` 但不改 role |
| `org_parent_conflict` | 6 | `GitHub 在我方是独立 org，上游归入 org_microsoft` | v0.6.2 用 `parent_subsidiary` 组把父子并入同一独立性键 |
| `country_encoding_difference` | 1（聚合 13 条） | 我方 BE/NL/DE/US/CH vs 上游 EU/INT | 保留我方国籍 + 新增 `supra_national`，不改写 country |
| `shared_endpoint_scope_merged` | 1 | `open.fda.gov/data/downloads/` 被 drug/device 共用 | 人工拆成两条 channel 级配置，或在 adapter 里区分数据集参数 |
| `license_filled_from_provider` | 1 | 我方 license=unknown，用上游 license 补位 | 确认许可结论后写回 v0.6 登记表 |
| `endpoint_kind_conflict` | 1 | 我方实测 html_list vs 上游 open_data | 保留实测值（V0.6 原则：以实测为准） |

建议优先级：**P0** = `org_parent_conflict`（直接影响独立性计数）；**P1** = `low_confidence_identity_match`（影响机构合并率，25 行一次性可处理）；**P2** = 其余（口径与元数据一致性问题）。

---

## §10 局限

1. **无联网探测**：Gemini 侧 249 条全部 `status=candidate` / `observed_format=not_probed`，其"可用性"完全依赖上游调研结论（`DOCS_VERIFIED` 等 4 值）。本层的 `programmatic_verification` 与我方 141 条的实测结论不可直接比较。
2. **机构名匹配是启发式**：`name_sim` + 缩写 + 域名 + 国家码的组合对英文机构名效果好，但 (a) 中文简称/全称混用需靠去前缀变体，(b) 部门级子单位（DG FISMA、NMPA CDE、C&SD）会被判为"母子"而非"同一"，(c) 召回偏保守：`US National Archives ↔ U.S. National Archives and Records Administration (NARA)` 因 0.667 未进候选，需人工补。共 14 个 medium 候选 + 38 个兄弟入口需人工裁决，即本层**故意放弃的召回**。
3. **`INDEPENDENT_ANALYSIS` 与 `COMMUNITY_SIGNAL` 的 role 映射偏保守/偏激进各一端**：前者一律 primary，后者一律 aggregator，二者都属判断而非事实，已在 §3.1 标注。
4. **group 继承只在"我方该 org 仅一个 group"时生效**：`same_org_multi_channel` 的多 group 机构（如 arXiv 4 条同组、OpenAI 4 条各自成组）不做二次归并，因此非 primary 记录的事件级分组仍按 `source_id` 计，可能轻微高估事件级独立数（287 个 `independence_key` vs 275 个 org）。
5. **provider 质量分不可比**：其 6 维（原创性/可追溯/权威/时效/独特价值/可编程性）与我方 6 维（access/metadata/freshness/authority/stability/legal）维度定义不同，tier 的 S 档我方无对应，故只保留不换算。任何"按分数排序的候选优先级"需人工复核。
6. **我方既有编码瑕疵未改写**：`country="UK"`（应为 GB）与 `EU` 非 ISO，但 schema 只校验 `^([A-Z]{2}|GLOBAL)$`，本层以"不改写我方值"为原则，仅在比较侧归一，问题留待 v0.6.2 修 schema。
7. **未做实体对齐的两类数据**：Gemini 的 `independent_crosscheck_sources`（自由文本机构名）与 `subdomains` 未与我们 141 条做实体对齐，仅存 `provider_payload`，因此"跨源独立交叉验证"这一步尚不能自动完成。
8. **审计报告尚未落地**：本层自建字段分析，若后续 `gemini_audit/issues.jsonl` 的结论与本层冲突（例如上游某字段被判定为幻觉），需以审计为准重跑（`fuse.py` 已把该文件存在性写入 `fusion_stats.inputs.audit_report_present`，便于追溯版本）。
