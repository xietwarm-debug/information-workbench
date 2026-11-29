# Gemini Deep Research 交付审计报告（v0.6.1）

**审计对象**：外部研究交付 “Gemini Deep Research 全球信息源注册表”
**审计输入**：`research/v0.6.1/gemini_raw/`（10 个文件，只读，未修改）
**审计方式**：全程离线、逐字段穷举计算，不联网、不修改产品代码
**审计日期**：2026-11-29　**问题条目**：659 条（CRITICAL 61 / HIGH 317 / MEDIUM 204 / LOW 29 / INFO 48），覆盖 39 类 code，涉及 247/251 条记录

---

## §0 结论

**总评定：PASS WITH FIXES（有条件通过）。**
可用于**候选池导入与受控清洗**；**不可**直接作为生产事实源、不可直接将 45 条默认订阅上线，亦不可直接作为“已验证渠道”进入采集管线。

判定依据是交换层与语义层的质量严重不对称：JSON/CSV 的结构一致性达到教科书级（0 差异），而语义层（ID 语义、group 语义、许可词表、核验证据、评分分布）存在系统性缺陷，且全部 URL 从未经过任何 HTTP 请求。

| # | 检查项 | 结论 | 决定性计数 | 样例 record id |
| :--- | :--- | :--- | :--- | :--- |
| 1 | JSON↔CSV 一致性 | **PASS** | 11044 单元 0 差异 | — |
| 2 | 字段完整性 | 结构 PASS / 语义 FAIL | 必填 8 字段 0 缺失；3 字段恒为常量 | `parent_source_id`(251 全 null) |
| 3 | ID 体系 | **FAIL** | 83/251 ID 不合规；214 publisher → 98 org | `src_uk_aisi_research`、`src_cn_cnvd` |
| 4 | URL 真实性（离线） | **FAIL**（证据形态） | 101 条证据=URL 本身；4 条用第三方目录站 | `src_us_nrel_dev_api`、`src_us_eia_api_v2` |
| 5 | 来源类型准确性 | PARTIAL FAIL | 20+10+31+23+35 处方法与端点不自洽 | `src_global_rust_rfcs`、`src_eu_ecb_sdmx_api` |
| 6 | 质量评分合理性 | **FAIL** | 8 项分量 7 项饱和；88% 记录 ≥80 | `src_us_cisa_kev`(96) |
| 7 | 重复与镜像 | 狭义 PASS / 治理弱 | 共享端点 1 组；18 域名承载 56 条 | `src_us_openfda_drug_api` |
| 8 | 许可与访问限制 | **FAIL** | license 151 个自由文本；13 条需凭据却默认开启 | `src_us_fred_api`、`src_kr_fss_dart_api` |
| 9 | 45 个核心候选 | 一致性 **PASS** / 可用性 CONDITIONAL | 45=45=45 零差异；13 需凭据 | `src_eu_entsoe_transparency_api` |
| 10 | 文档质量 | **FAIL**（09） | 09 与 00 内容行重合 92.0%、字符相似 0.965 | `09_IMPLEMENTATION_HANDOFF.md` |

交付方对自己数据的**描述性统计是准确的**：251 条、44 字段、214 publisher、98 org、12 领域、26 国家、source_type 190/20/19/17/3/2、verification 123/98/26/4、tier S81/A140/B26/C4、default_enabled 45、程序化渠道 182 —— 逐项复算全部命中。**问题不在算术，而在语义与证据。**

### 五条最严重问题（按对生产融合的杀伤力排序）

1. **工程交接文档不存在**。`09_IMPLEMENTATION_HANDOFF.md` 是 `00_EXECUTIVE_SUMMARY.md` 的复制件（内容行重合 92.0%、字符相似 0.965、一级标题相同），实现类关键词命中全为 0；两份文档却互相声称“字段映射与迁移方案在 09 中”。这意味着**融合方案必须由我方从零编写**，不能按交付预期直接对接。
2. **核验状态与证据形态自相矛盾**。101 条记录的核验证据就是被核验的 URL 本身；124 条证据只到首页或与 publication_url 相同（放宽口径 160 条）；55 条 CHANNEL_VERIFIED 属于此形态；8 条声称 RSS/ATOM 却无任何 feed 端点且仍标 CHANNEL_VERIFIED。全库 SAMPLE_VALIDATED=0，但 32.3% 拿到 S 级。
3. **`source_group_id` 语义错误**。37 个多记录组中 24 组含多个不同 publisher、14 组跨国家、12 组语言集合不同；只有 10 组符合同源同域。若按该字段去重，会把 NSF/NIH/CORDIS/UKRI/NSFC/KAKEN 六个独立机构错误合并。
4. **4 条记录用第三方站冒充官方入口**，其中 `src_us_eia_api_v2` 的核验证据就是 API 目录站 apis.io，而它本身是 45 个核心源之一——直接违背“严禁编造端点、一手优先”的自我声明。
5. **评分体系失效**。八项分量中七项饱和（originality 190/251 取上限、publisher_reliability 190/251、long_term_stability 221/251、access_cost 184/251），88% 记录 ≥80 分，32.3% 为 S 级；分数实际只在 timeliness / programmatic_feasibility / evidence_traceability 三项上变化，不能用于排优先级。

---

## §1 交付物与哈希

输入目录未提供 `HASHES.sha256`（声明存在但实际缺失），本审计自行计算并落盘为 `research/v0.6.1/gemini_audit/HASHES.sha256`，原始文件未被写入。

| 文件 | 字节 | SHA-256（前 16 位） |
| :--- | ---: | :--- |
| 00_EXECUTIVE_SUMMARY.md | 8,673 | `635141aea74e51f4` |
| 01_WORLD_SOURCE_TAXONOMY.md | 20,581 | `4e1507d67728506b` |
| 02_SOURCE_REGISTRY.json | 728,688 | `541c4363ba8f06dd` |
| 03_SOURCE_REGISTRY.csv | 417,602 | `7fbfe23d0a896375` |
| 04_CORE_SOURCES.md | 62,719 | `68be80dbdedb1226` |
| 05_COLLECTION_FEASIBILITY.md | 63,390 | `6ca76e3336d775b7` |
| 06_WEAK_SIGNAL_SOURCE_ATLAS.md | 8,520 | `b082f2479a5d32a2` |
| 07_SOURCE_DISCOVERY_STRATEGY.md | 8,579 | `7d409ab26c19b497` |
| 08_COVERAGE_GAPS_AND_LIMITATIONS.md | 7,408 | `64e99251e0ad3543` |
| 09_IMPLEMENTATION_HANDOFF.md | 8,695 | `a5ffe2dd27f26021` |

本审计产出：`gemini_audit/audit_report.json`（23.7 KB）、`issues.jsonl`（659 行 / 175.8 KB）、`duplicates.json`（34.8 KB）、`core45_analysis.json`（39.2 KB）、`consistency_json_vs_csv.csv`（44 字段逐项比对）、`HASHES.sha256`。

---

## §2 JSON/CSV 一致性

逐字段比对 251×44 = 11,044 个单元。比对前先按字段类型反序列化（list/dict 走 JSON 解析、bool 走 True/False、数值走 int 转换、空串视为 null），**结果：0 处不一致**；再以“CSV 单元格文本 == 规范序列化字符串”做字节级复核，仍为 **0 处差异**。

| 检查 | JSON | CSV | 结果 |
| :--- | ---: | ---: | :--- |
| 记录数 | 251 | 251 | MATCH |
| 字段数 | 44 | 44 | MATCH |
| 字段顺序 | 原序 | 同序 | MATCH |
| source_id 唯一集 | 251 | 251 | MATCH |
| 行顺序 | 原序 | 同序 | MATCH |
| 单元级差异 | 0 | 0 | MATCH |
| 含换行的单元 | 0 | 0 | 无转义风险 |
| 乱码单元 | 0 | 0 | UTF-8 干净 |

CSV 的两个**融合侧隐患**（非不一致，但影响接入）：

1. **数组/字典走 JSON 字面量**：`languages` = `["en", "zh-CN", "ja", "ko"]`（逗号后带空格），`score_breakdown` 为 JSON 对象字符串。任何朴素 split(",") 解析都会破坏 131 条含 2 个方法、8 条含 3 个方法的记录；`usage_restrictions` 等中文长文本中的全角逗号与引号亦需按 RFC 4180 解析。
2. **CSV 无 BOM**（首字节为 `sou`）。在中文 Windows + Excel 直接双击打开时，2,510 个被双引号包裹的单元会呈现乱码；给下游非工程角色审阅时需转 BOM 或另出 xlsx。

作为对照，我同时校验了**语义口径**的一致性：JSON 中 `null` 与 CSV 空单元格、JSON 布尔 `true/false` 与 CSV 的 `True/False`、JSON 列表与 CSV 的 JSON 字面量，三种类型的映射关系在 251 行上**无一例外**。这说明交付方用的是单一序列化器一次导出，而非两条独立流水线——这也是本次交付唯一可以无条件采信的工程属性。

---

## §3 字段完整性

8 个语义必填字段（source_id / publisher_id / organization_id / source_group_id / name / publication_url / collection_methods / collection_endpoints）**缺失数全部为 0**，`null`/`""`/`[]`/`N/A`/`TBD`/`unknown` 六类占位符在必填字段上 0 命中；`publication_url` 100% 为 http(s) 绝对 URL；`collection_endpoints` 100% 为合法 URL 列表。整表不存在整行空记录。

校验口径：对 8 个必填字段逐条施加四类断言——① 占位符检测（含大小写变体与中文“待定/未知”）；② `publication_url` 必须以 `http://` 或 `https://` 开头；③ `collection_methods` 必须落在 10 个已知方法枚举内；④ `collection_endpoints` 每项必须是 http(s) 绝对 URL。四类断言在 251 条上全部通过，违规数均为 0。

但“填满”不等于“有效”。真正的问题集中在 3 个**恒为常量**的字段：

| 字段 | 空/占位计数 | 判定 |
| :--- | ---: | :--- |
| parent_source_id | 251 / 251 = 100% null | **死字段**：全库无任何父子层级，与 01 文档声明的层级模型直接冲突 |
| rate_limit | 244 / 251 = 97.2% null | 仅 7 条有值（`src_us_sec_edgar_api` 等），限流治理无法落地 |
| api_documentation_url | 91 / 251 = 36.3% null | 与 142 条声明 REST_API 的量级不匹配 |
| verification_date | 1 个不同值（2026-11-29） | 全库同日“核验”，无法反映增量与复验时间 |
| notes | 1 个不同值 | 251 条同一句模板：“本次调研经检索/文档核验；受限于无外网沙箱…”，零信息量 |

`notes` 的模板化尤其值得注意：它把“未实测”这件事写进了每一条记录，客观上**自证了全库无 HTTP 验证**，但同时也意味着该字段完全不承载任何来源特异性信息。

---

## §4 ID 体系与身份冲突

### 4.1 source_id

251 条 source_id **唯一性成立（251 distinct）**，无非法字符、无大写、无超长（长度 11–35，中位 21）。但命名规约 `src_<country>_<publisher>_<slug>` **有 83 条不合规（33.1%）**，分三类：

| 违规类型 | 条数 | 样例 |
| :--- | ---: | :--- |
| 伪国家段 `global`（与 country 字段不符） | 59 | `src_global_pytorch_releases`（country=US）、`src_global_tc39_proposals`（country=CH） |
| 国家段与 country 字段不一致 | 17 | `src_uk_aisi_research`（country=GB）、`src_eu_epo_ops_api`（country=INT）、`src_eu_cordis_opendata`（country=LU）、`src_af_africacdc_briefs`（country=ET） |
| 缺 publisher 段（仅 2 段） | 7 | `src_cn_cnvd`、`src_hk_hkexnews`、`src_in_ctri` |

同一法域在两个字段里用了两套编码（`uk` vs `GB`、`eu` vs `INT`/`LU`/`NL`、`af` vs `ET`），意味着**任何按 source_id 前缀切国家/法域的规则都会与 country 字段打架**，融合时必须二选一并强制重算。

### 4.2 publisher / organization / group 的真实基数

| 维度 | 声明值 | 复算值 | 判定 |
| :--- | ---: | ---: | :--- |
| publisher_id | 214 家 | **214** | 数字正确 |
| publisher_name | — | 212 | 与 214 不等，存在身份冲突 |
| organization_id | 98 个 | **98** | 数字正确 |
| source_group_id | 未声明 | 195 | 其中 158 个组只有 1 条记录 |

**“214 家独立发布机构”这一说法在独立性意义上不成立**，三条量化理由：

1. **214 个 ID 塌缩到 98 个组织**；其中 17 个是 `xx_gov` / `org_eu` / `org_un` 一类**伞形节点**，承载 142/251 = **56.6%** 的记录（`org_us_gov` 一节点 46 条、`org_eu` 20 条、`org_cn_gov` 20 条、`org_un` 14 条）。
2. **78 个组织只有 1 个 publisher、20 个组织一对多**，说明 214 这个数并非“独立主体数”，而是“栏目级 publisher 编号数”。
3. publisher 级 HHI = 0.0055（等效独立数 180.5），看似极分散，但这是把“34 个美国联邦机构”当成 34 个独立主体算出来的；按 org 口径，前 4 大组织已占 39.8%。

### 4.3 身份冲突清单

- **publisher_id → organization_id：0 冲突**（每个 publisher 恰好归属 1 个 org，函数依赖成立）。
- **organization_id → publisher_id：20 个组织一对多**。其中多数是合理的机构拆分（`org_alphabet` → deepmind/google_ai/google_oss_sec），但 `org_cn_gov` 一节点挂 **19 个** publisher（cncert/cnipa/cnnvd/gacc/mara/mof_ccgp/mofcom/mohrss/moj/nbs/nmpa×2/npc/nsfc/pboc/sac/samr×2/state_council），`org_us_gov` 挂 **34 个**——这类“部委总称”作为组织节点，会把跨部委交叉验证错误地折叠为“同源”。
- **同一 publisher_id 两个名字：2 例**。`pub_jp_digital_agency`（`デジタル庁 (Digital Agency Japan)` / `デジタル庁 / 総務省`）、`pub_jp_jaxa`（`ISAS / JAXA` / `Japan Aerospace Exploration Agency (JAXA)`）。
- **同一名字多个 publisher_id：3 个名字裂成 8 个 ID**。`Alibaba Cloud` → `pub_cn_alibaba_cloud` + `pub_cn_alibaba_qwen`；`European Commission` → `pub_eu_ec` + `pub_eu_ec_cnect`；`Publications Office of the European Union` → `pub_eu_op_cordis` + `pub_eu_op_eurlex` + `pub_eu_op_ted`。这三处会让“按名字去重”和“按 ID 去重”给出两个不同答案。

### 4.4 source_group_id 不表示“同源转载/镜像”

195 个组中 37 个含多条记录。对 37 组做静态特征检验：

| 特征 | 组数 | 说明 |
| :--- | ---: | :--- |
| 组内 publisher 完全相同且域名相同 | **10 / 37** | 只有这 10 组符合“同机构多栏目” |
| 组内含 ≥2 个不同 publisher | **24 / 37** | 主题聚类，非镜像 |
| 组内域名 ≥2 个 | 27 / 37 | 不同站点 |
| 组内语言集合不同 | 12 / 37 | 含多语种拼盘 |
| 组内跨 ≥2 个国家/法域 | 14 / 37 | 跨国拼盘 |

最硬的三个反例：

- `grp_research_funding`：6 个 publisher、6 个域名、5 个国家（CN/GB/JP/LU/US）、5 种语言（含 de/fr/ja），即 NSF / NIH / CORDIS / UKRI / NSFC / KAKEN 的“科研资助”主题聚类。
- `grp_clinical_trials`：5 个 publisher、5 个域名、5 个法域（CH/CN/EU/IN/US）。
- `grp_food_safety`：EU DG SANTE、EU EFSA、US FDA 三家并列。

而 01 文档第 3 条硬规则明确要求 source_group_id 用于“同一公告的 HTML 版与 PDF 版、中英双语版、arXiv 与 PMC 收录”的归并——**数据与自家规约不符**。融合侧若照此字段去重，会把 24 组互不相关的一手源错误合并。

---

## §5 URL 与端点真实性（离线）

全库 URL 出现 1,357 次、去重 693 个字符串、349 个不同 host。离线可判部分**全部通过**：

| 检查 | 计数 | 结果 |
| :--- | ---: | :--- |
| 非 http(s) scheme | 0 | PASS |
| 缺 host / host 无点 / 含空格 / 非 ASCII host | 0 | PASS |
| 明显拼写错误（exmaple / wwww / .com.com / 裸 IP / TODO 占位） | 0 | PASS |
| https 占比 | 1,328 / 1,357 = 97.9% | — |
| `http://` 明文 | **29 次（2.1%）** | 涉及 9 条记录，集中于 CN/HK/SA 政府站 |
| 同一 URL 字符串被多条记录共用 | 12 组 | 多为 `official_website` 共用 |

`http://` 明细（9 条记录）：`src_cn_clic_pmi`、`src_cn_customs_stats`、`src_cn_ccgp_procurement`、`src_cn_pboc_monetary`、`src_cn_state_council_gazette`、`src_cn_cnnvd`、`src_cn_cninfo_filings`、`src_sa_sama_stats`、`src_us_nara_catalog_api_v2`。

**平台集中度**（publication_url 的 host 分布，前 8 位）：

| host | 记录数 | 其中不同 publisher 数 | 风险 |
| :--- | ---: | ---: | :--- |
| github.com | **16** | **14** | 14 家机构共用 1 个第三方平台；平台级失效会同时命中全部 16 条 |
| platform.claude.com | 4 | 1 | 单机构多渠道，合理 |
| developers.openai.com | 3 | 1 | 同上 |
| www.bls.gov | 3 | 1 | 同上 |
| www.gov.uk | 3 | **3** | 3 个不同 UK 机构（CMA/GDS/MHRA）共用 1 域 |
| open.fda.gov | 3 | 1 | 同上 |
| nist.gov | 2 | 1 | — |
| ec.europa.eu | 2 | 2 | Eurostat 与 Safety Gate 共用 1 域 |

### 5.1 用第三方站冒充官方入口（4 条，最严重）

| record_id | 字段 | 值 | 后果 |
| :--- | :--- | :--- | :--- |
| `src_us_nrel_dev_api` | publication_url + api_documentation_url | `https://apis.io/providers/national-renewable-energy-laboratory/` | 官方域 `developer.nrel.gov` 明明已存在于 official_website，发布入口却指向 API 目录站 |
| `src_us_smithsonian_openaccess_api` | publication_url + api_documentation_url | `https://apis.io/providers/smithsonian/` | 同上 |
| `src_global_faostat_api` | collection_endpoints + evidence | `https://apis.io/apis/unfao/faostat-bulk-download-api/` | 端点列表里混入目录站 |
| `src_us_eia_api_v2` | verification_evidence_urls | `https://apis.io/apis/energy-information-administration/...` | **核验证据本身是目录站**，且该记录是 45 个核心源之一 |

另有 `src_us_nara_catalog_api_v2` 的 publication_url 为 `http://usnationalarchives.github.io/Catalog-API/`——GitHub Pages 镜像而非 NARA 官方 API 门户（其真实端点 catalog.archives.gov 反而出现在 endpoints 里）。

### 5.2 “这些 URL 未经 HTTP 验证”的具体证据形态

这是本次审计最关键的一条：核验声明与证据形态之间存在结构性矛盾。

| 形态 | 计数 | 含义 |
| :--- | ---: | :--- |
| verification_evidence_urls **完全等于** publication_url | **101** | 自我指认：用被验证对象给被验证对象作证 |
| 证据全部落在「站点首页 或 与 publication_url 相同」 | **124**（CHANNEL_VERIFIED 55、DOCS_VERIFIED 47、OFFICIAL_PAGE_VERIFIED 21、RESTRICTED 1） | 无栏目页/Feed/下载页级证据 |
| 放宽口径：证据 ⊆ {official_website, publication_url} | 160（CHANNEL_VERIFIED 72、DOCS_VERIFIED 65、OFFICIAL_PAGE_VERIFIED 20、RESTRICTED 3） | 同上，含“证据为机构官网首页”的情形 |
| 每条记录只有 1 个证据 URL | 131 | 单点证据（证据 URL 总数 371，均值 1.48） |
| 证据 URL 的 host 与 publication_url 不同 | 25 | 少量跨域佐证 |

**典型自证案例**：`src_us_openai_changelog`（S 级、CHANNEL_VERIFIED）的证据是 `https://developers.openai.com/api/docs/changelog`，而这就是它的 publication_url 本身。交付文档却声称“杜绝机构首页充数、禁止猜测未验证端点”。

**离线可判的强矛盾**：8 条记录声明 RSS/ATOM，但没有任何一个端点含 `.xml/.rss/.atom/feed` 特征，且全部被标为 CHANNEL_VERIFIED —— `src_jp_jpcert_alerts`、`src_global_rust_rfcs`、`src_global_tc39_proposals`、`src_global_k8s_keps_releases`、`src_global_pytorch_releases`、`src_global_vllm_releases`、`src_tw_dgbas_stat`、`src_us_scotus_opinions`。按定义，CHANNEL_VERIFIED 应意味着“已核验 RSS/Atom 或下载页面”，这 8 条的状态与事实不可能同时成立。

**需 Stage C 联网验证**（判据如下，离线不可判定）：
1. 对 251 条 publication_url、324 个 collection_endpoints、160 个 api_documentation_url、371 个证据 URL（合计 1,357 次 URL 出现）逐个执行 HEAD/GET，记录状态码、重定向终址、Content-Type。
2. 断言 Content-Type 与 collection_methods 匹配：RSS/ATOM ⇒ `application/rss+xml` / `atom+xml` / `xml`；REST_API ⇒ `application/json`；PDF_DOCUMENT ⇒ `%PDF` 魔数。
3. 抽样解析响应体，断言 JSON 可解析且含预期顶层键。
4. 对 62 条需鉴权记录断言“匿名请求返回 401/403、带免费 key 返回 200”。
5. 记录 robots.txt Disallow 命中与响应时延，形成以 SAMPLE_VALIDATED 为上限的证据链。

---

## §6 来源类型准确性

枚举本身干净：source_type 6 值（PRIMARY_RECORD 190 / INDEX_OR_AGGREGATOR 20 / PRIMARY_STATEMENT 19 / ORIGINAL_RESEARCH 17 / COMMUNITY_SIGNAL 3 / INDEPENDENT_ANALYSIS 2）；collection_methods 10 值，其中 REST_API 142、HTML_MONITOR 102、OPEN_DATA 82、PDF_DOCUMENT 25、ATOM 15、RSS 15、MANUAL_SEARCH 13、GRAPHQL_API 2、MANUAL_ONLY 1、SITEMAP 1。但 **content_types 有 231 个不同取值、158 个只出现 1 次**——不是词表，是自由标签。头部取值如下，长尾几乎无法被任何规则命中：

| content_types 取值 | 出现次数 | | content_types 取值 | 出现次数 |
| :--- | ---: | :--- | :--- | ---: |
| json_api | 94 | | open_data | 9 |
| rss | 14 | | xml_api | 8 |
| pdf_document | 13 | | regulatory_filings | 8 |
| csv_tables | 12 | | release_notes | 7 |
| changelog | 10 | | statistical_database | 7 |
| releases | 9 | | 其余 220 个取值 | 各 1–6 次 |

方法与端点的自相矛盾共 5 类、119 处：

| 矛盾类型 | 条数 | 样例 |
| :--- | ---: | :--- |
| 声明 RSS/ATOM 但端点无 feed 形态 | 20 | `src_global_rust_rfcs`、`src_us_scotus_opinions`、`src_jp_jpcert_alerts` |
| 声明 REST_API/GRAPHQL 但 api_documentation_url 为 null | 10 | `src_cn_qwen_github`、`src_global_pytorch_releases`、`src_global_irena_irenastat` |
| API + authentication=NONE + 无独立文档 | 31 | `src_cn_modelscope_docs`、`src_us_cisa_kev`、`src_tw_twse_openapi` |
| collection_endpoints 指向文档/帮助页而非机器端点 | 23 | `src_eu_ecb_sdmx_api`（`/help/api/data`）、`src_global_arxiv_api`（user-manual.html）、`src_global_ripestat_api` |
| 声明 OPEN_DATA 但端点无批量/结构化特征 | 35 | `src_cn_cnipa_patents`、`src_us_ofac_sanctions`、`src_eu_etsi_portal` |

**做对的一处**：14 条含 MANUAL_SEARCH/MANUAL_ONLY 的记录，default_enabled **全部为 false**（0/14 开启），说明“不可自动化源不进默认订阅”这条纪律被执行了。

**类型误标**：`src_us_fred_api`、`src_global_osv_api`、`src_global_huggingface_hub_api` 等 20 条被正确标为 INDEX_OR_AGGREGATOR，但 01 文档同时规定索引源“必须解析底层原始发布机构”，而 `independent_crosscheck_sources` 里仍把 FRED/Hugging Face 这类聚合平台当作独立交叉源引用（Hugging Face Hub API 被引 10 次、NVD 7 次、FRED 5 次）——聚合源穿透规则未在数据上执行。

另有一处结构性缺陷：`independent_crosscheck_sources` 存的是**中文显示名而非 source_id**。405 条引用中 364 条（89.9%）能精确匹配到某条记录的 `name`，**41 条（10.1%）是悬空字符串**（如 `BIS Statistics SDMX API`、`英国AI安全研究所研究动态`、`Crossref REST API` 均与库内实际名称不完全一致）。该字段因此**不可 join**，交叉验证图无法用 SQL 构建。

---

## §7 质量评分合理性

**算术完全正确**：`quality_score` 与 `score_breakdown` 八项之和 **251/251 一致，0 例外**。问题在标定。

| 现象 | 计数 | 说明 |
| :--- | ---: | :--- |
| 分数区间 | 71 – 96 | 理论满分 = 八项上限之和 = **96** |
| ≥90 分（S 级） | 81 / 251 = 32.3% | 顶配比例过高 |
| ≥80 分 | 221 / 251 = **88.0%** | 全库几乎没有差源 |
| 最低分 | 71 | 无 0–70 区间样本 |

**分量饱和**（这是评分失效的根因）：

| 分量 | 上限 | 取到上限的记录数 | 不同取值数 |
| :--- | ---: | ---: | ---: |
| originality_directness | 24 | **190 / 251** | 6 |
| publisher_reliability | 14 | **190 / 251** | 4 |
| long_term_stability | 4 | **221 / 251** | 3 |
| access_cost_and_terms | 5 | **184 / 251** | 4 |
| evidence_traceability | 20 | 84 / 251 | 5 |
| unique_value | 10 | 45 / 251 | 3 |
| programmatic_feasibility | 9 | 82 / 251 | 6 |
| timeliness | 10 | 25 / 251 | 6 |

八项中有 4 项在 ≥73% 的记录上是同一个数，实际区分度只来自 timeliness / programmatic_feasibility / evidence_traceability 三项。换言之，**96 分制的评分实际上是三分制**。

**tier 映射**：S(90–96, n=81)、A(80–89, n=140)、B(71–79, n=26) 单调，但 C 级 **4 条全部越界**（`src_cn_cnvd` 75、`src_cn_ccgp_procurement` 78、`src_cn_wenshu_judgments` 73、`src_global_semi_standards` 74）——C 级由 `verification_status=RESTRICTED` 决定而非分数，两套机制未解耦，导致 C 级分数（73–78）高于 B 级下界（71），层级与分数不构成全序。

**“把未验证的也打 S 级”——成立**：
- S 级 81 条中，**59 条不是 CHANNEL_VERIFIED**（DOCS_VERIFIED 57 + OFFICIAL_PAGE_VERIFIED 2）。
- S 级中 **57 条的核验证据只到首页或与 publication_url 相同**；15 条的 publication_url 与 official_website 完全相同。
- 全库 SAMPLE_VALIDATED = 0，即**没有任何一条做过 HTTP 实测**，而 32.3% 拿到了最高档。

核验状态 × 质量层级的列联表（行合计为各状态记录数，可看出 S 级并不由核验强度支撑）：

| verification_status | S | A | B | C | 合计 | S 占该状态比例 |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: |
| DOCS_VERIFIED | 57 | 50 | 16 | 0 | 123 | 46.3% |
| CHANNEL_VERIFIED | 22 | 70 | 6 | 0 | 98 | 22.4% |
| OFFICIAL_PAGE_VERIFIED | 2 | 20 | 4 | 0 | 26 | 7.7% |
| RESTRICTED | 0 | 0 | 0 | 4 | 4 | 0% |
| **合计** | **81** | **140** | **26** | **4** | **251** | — |

值得注意的是 DOCS_VERIFIED 的 S 率（46.3%）反而是 CHANNEL_VERIFIED（22.4%）的两倍：这说明打分时“有没有漂亮的 API 文档页”比“栏目是否真的可采”权重更高，与“一手性优先”的宣称相悖。

**反例检查**（高分为聚合站 / 低分为一手官方）：聚合站最高分仅 81（`src_global_osv_api`、`src_us_fred_api`），未进 S 级，这一维度是干净的；但一手官方被压低的例子存在：`src_cn_openi_pcl`（鹏城实验室一手平台）71 分 B 级、`src_cn_wenshu_judgments`（最高法一手裁判文书）73 分 C 级——被“可程序化性”与“受限”双重惩罚，反映评分权重向“好抓取”倾斜而非向“一手性”倾斜。

---

## §8 重复与镜像

交付声称“零重复”。静态特征下的实测：

| 判定口径 | 结果 |
| :--- | :--- |
| publication_url 规范化后完全重复 | **0 组** |
| collection_endpoint 规范化后重复 | **1 组**：`open.fda.gov/data/downloads` 被 `src_us_openfda_drug_api` 与 `src_us_openfda_device_api` 共用（二者还共用 2 个文档 URL） |
| 同一 host 承载多条 publication_url | **18 个 host / 56 条记录** |
| 同一 publisher 多条渠道记录 | **27 个 publisher / 多出 37 条** |
| 名称相似度 ≥0.80 的对 | 4 对，逐对核验后**均为不同源**（Anthropic 模型卡 vs 弃用公告；openFDA drug vs device；NVD vs CNVD；CNVD vs CNNVD） |
| 名称相似度 ≥0.88 的对 | 0 对 |

**结论**：“零重复”在“source_id ↔ publication_url 一一对应”这一狭义口径下成立，我复现了 0 组完全重复。但镜像风险转移到了另外三个地方：

1. **平台集中**：`github.com` 一个域名承载 16 条记录，分属 **14 个不同 publisher**（OpenAI/Meta/DeepSeek/阿里/百度/vLLM/PyTorch/K8s/Rust/TC39/CVE/CNCF/Copernicus/INSPIRE）。这 16 条都是“平台上的栏目”，其中 7 条声明 ATOM、10 条缺 API 文档——同一平台的采集失效模式会同时命中它们。
2. **同机构多入口**（前 8 位）：`pub_us_openai` 4 条（changelog/models/pricing/safety）、`pub_us_anthropic` 4 条（release_notes/pricing/model_cards/deprecations）、`pub_cn_deepseek` 3 条、`pub_us_nist` 3 条、`pub_us_bls` 3 条、`pub_eu_ema` 3 条、`pub_global_who` 3 条、`pub_us_fda` 3 条。合计 27 个 publisher 拥有多渠道，**多出 37 条记录**。这些是合法渠道拆分，但**在事件计票时必须按 publisher 合并**，否则单条 OpenAI 公告会被 4 条渠道放大 4 倍，直接污染弱信号热度与跨源交叉验证的置信度。
3. **跨镜尚无字段承载**：全库没有任何字段表达“转载/镜像/同源”关系（`parent_source_id` 全空，`source_group_id` 是主题聚类，见 §4.4）。融合层必须自建去重键。

---

## §9 许可与访问限制

| 维度 | 分布 |
| :--- | :--- |
| license | **151 个不同字符串**，无受控词表；38 个单元格含多重许可（如 `CC-BY-4.0 / Apache-2.0`、`Proprietary / Open Source per repo`） |
| license 归并族 | OTHER_OPEN_GOV 73、PUBLIC_DOMAIN 57、TERMS_OF_USE 31、CC-BY 22、PROPRIETARY 19、OGL 14、APACHE 11、CC0 9、OTHER_LICENSE 6、MIT 2、BSD 2、CC-BY-SA 2、STATUTORY 2、GPL 1 |
| authentication | NONE 185、API_KEY_FREE 34、API_KEY_OPTIONAL 9、LOGIN_OPTIONAL 7、TOKEN_OPTIONAL 5、LOGIN_REQUIRED 3、USER_AGENT_REQUIRED 3、OAUTH2_FREE 2、API_KEY_PAID_OR_FREE_TIER 1、API_KEY_APPROVAL 1、APPROVAL_REQUIRED 1 |
| access_cost | FREE 242、FREEMIUM 8、PAID 1 |

**需要密钥/登录但仍 `default_enabled=true`：13 条**（这是核心 45 条里 28.9% 的比例）：

| record_id | authentication | 说明 |
| :--- | :--- | :--- |
| `src_us_sec_edgar_api` | USER_AGENT_REQUIRED | 必须在 Header 声明合规 UA |
| `src_us_bls_api_v2` | API_KEY_FREE | 需 api.data.gov key |
| `src_us_fred_api` | API_KEY_FREE | 需 key |
| `src_kr_fss_dart_api` | API_KEY_FREE | 需申请 key |
| `src_us_regulations_gov_api` | API_KEY_FREE | 需 key |
| `src_us_eia_api_v2` | API_KEY_FREE | 需 key |
| `src_eu_entsoe_transparency_api` | API_KEY_FREE | 需注册 token |
| `src_us_onet_api_v2` | API_KEY_FREE | 需 key |
| `src_eu_esa_copernicus_apis` | OAUTH2_FREE | 需 OAuth2 客户端 |
| `src_us_openfda_drug_api` | API_KEY_OPTIONAL | 无 key 可用但限流 |
| `src_eu_eurlex_cellar` | LOGIN_OPTIONAL | 部分接口需登录 |
| `src_global_fewsnet_api` | LOGIN_OPTIONAL | 需注册 |
| `src_global_wikimedia_pageviews_api` | USER_AGENT_REQUIRED | 需 UA |

**好消息**：需要付费的记录（PAID/FREEMIUM 共 9 条）**0 条**被设为默认订阅（`default_enabled ∧ access_cost≠FREE` = 0）；`LOGIN_REQUIRED` 的 3 条（`src_cn_cnvd`、`src_cn_wenshu_judgments`、`src_cn_cnipa_patents`）也全部关闭。

**许可与全文的矛盾**：归为 PROPRIETARY / STATUTORY / TERMS_OF_USE 三族的 **52 条中，51 条 `fulltext_available=true`**（含 OpenAI/Anthropic/xAI/DeepSeek 全部定价页与变更日志）。反向看，11 条 `fulltext_available=false` 中有 5 条是 **CC0/OGL 公有领域元数据源**（`src_global_openalex_api`、`src_global_crossref_api`、`src_global_inspire_hep_api`、`src_uk_tna_discovery_api`、`src_jp_ndl_search_api`）。两个方向都指向同一结论：**`fulltext_available` 与 license 之间不存在函数关系，该字段是编辑判断而非许可派生**，不能作为访问控制判据。真正需要据此拦截的场景（如 `src_global_ieee_xplore_api` 需人工审核、`src_global_iec_just_published` 全文付费）只能靠 `usage_restrictions` 自然语言识别。

---

## §10 45 个核心候选评估

**三处一致性：PASS，且是零差异。**
`04_CORE_SOURCES.md` 总览表 45 行（编号 01–45 连续）、04 明细段 45 段（编号连续、45 个不同 source_id）、`default_enabled=true` 45 条 —— 三个 ID 集合**完全相同，无一方独有**。04 明细中声明的分数与 tier 与 registry **逐条一致（0 不一致）**。覆盖 12 个领域（AI 8 / 金融 7 / 政策 6 / 经济 5 / 工程 4 / 生命 4 / 数学 3 / 能源 3 / 社会 2 / 职业 1 / 农业 1 / 文化 1），tier S33 + A12。

**逐条评估结果（45 条全覆盖，明细见 `core45_analysis.json`）**：

| 维度 | 计数 | 明细 |
| :--- | ---: | :--- |
| 有可程序化入口（REST/OpenData/RSS/Atom） | 38 / 45 | — |
| 仅能 HTML 差分 | 7 / 45 | OpenAI changelog、Anthropic release notes、DeepSeek changelog、司法部征求意见、EU Have Your Say、工信部车辆公告、NMPA CDE |
| 需要凭据 | 13 / 45 | 见 §9 表 |
| 聚合站（非一手） | 1 / 45 | `src_us_fred_api`（INDEX_OR_AGGREGATOR，但分数仅 81/A，未进 S 级） |
| publication_url 落在第三方平台 | 1 / 45 | `src_eu_entsoe_transparency_api` → `transparencyplatform.zendesk.com`（Zendesk 帮助中心文章充作发布入口） |
| publication_url 与 official_website 不同域 | 4 / 45 | 上述 ENTSO-E，另有 `src_global_mcp_spec`（official 为 github.com）、`src_global_vllm_releases`（pub 为 github.com）、`src_us_nsf_awards_api`（research.gov） |
| 核验证据=URL 本身 | 存于 45 内 | 如 `src_us_cisa_kev`、`src_us_openai_changelog` |
| 完全无 flag | 15 / 45 | 如 `src_us_sec_edgar_api`、`src_eu_ecb_sdmx_api`、`src_us_usgs_earthquakes_api` |

**内部重复**：45 条之间**无**共享端点、**无**同 publisher 重复、**无**名称近似冲突——这一维度是干净的。

**需要修正入口的 5 条**（其余 40 条入口形态正常）：

| record_id | 问题 | 建议动作 |
| :--- | :--- | :--- |
| `src_eu_entsoe_transparency_api` | publication_url 为 `transparencyplatform.zendesk.com` 帮助中心文章 | 改指向 ENTSO-E 官方 Transparency Platform API 门户 |
| `src_global_vllm_releases` | publication_url 在 github.com，official_website 才是 vllm.ai | 保留 GitHub Releases 作端点，publication 归位 |
| `src_global_mcp_spec` | official_website 填的是 github.com，与 publication 反而倒置 | 交换两字段取值 |
| `src_us_nsf_awards_api` | publication_url 在 resources.research.gov（跨域） | 可接受（NSF 自营），但需在实体关系里绑定到 org_us_gov→pub_us_nsf |
| `src_us_fred_api` | 唯一非一手聚合源进入核心集 | 保留，但强制填写 upstream_publisher_id 并在计票时降权 |

**结论**：45 条作为“首选候选集”在文档-数据一致性上完全可信，可作为清洗后上线的**第一批**；但**不建议零配置开启**：13 条需要凭据获取流程（含 OAuth2 与人工审核两类），7 条只能 HTML 差分（其中 4 条是商业 AI 厂商文档页，需 `llms.txt`/`.md` 专项适配），1 条聚合源需穿透到原始发布方，1 条入口地址需改为官方域。

---

## §11 文档质量

| 文档 | 字符数 | 引用 source_id 数 | 引用 URL 数 | 定性 |
| :--- | ---: | ---: | ---: | :--- |
| 00_EXECUTIVE_SUMMARY.md | 5,309 | 0 | 2 | 叙述性总览，无一条可执行信息 |
| 01_WORLD_SOURCE_TAXONOMY.md | 9,935 | 1（且悬空） | 0 | 分类学设计，有概念价值，无实现 |
| 02/03 registry | — | 251 | — | **可执行数据本体** |
| 04_CORE_SOURCES.md | 38,515 | **45** | 67 | **可执行**：45 条精选 + 逐条理由 |
| 05_COLLECTION_FEASIBILITY.md | 50,079 | **251** | **251** | **最可执行**：251 行逐格与 registry 一致（0 差异） |
| 06_WEAK_SIGNAL_SOURCE_ATLAS.md | 5,170 | **62** | 0 | 可执行：信号阶梯与去偏置清单 |
| 07_SOURCE_DISCOVERY_STRATEGY.md | 4,424 | 0 | 0 | 纯方法论叙述 |
| 08_COVERAGE_GAPS_AND_LIMITATIONS.md | 3,838 | 13 | 1 | 可执行：缺口清单与下一轮批次 |
| 09_IMPLEMENTATION_HANDOFF.md | 5,331 | **0** | 2 | **不可执行，且为复制件** |

### 11.1 09 与 00 的重合度（本次审计最严重的交付缺陷）

| 指标 | 值 |
| :--- | :--- |
| 一级标题 | **完全相同**（均为「全球高质量一手信息源基础设施调研总览（00_EXECUTIVE_SUMMARY）」） |
| 章节标题序列 | 6 个一级章节 + 2 个二级章节，**完全一致** |
| 内容行重合 | 46 / 50（占 09 内容行的 **92.0%**，占 00 的 92.0%） |
| 字符级相似度 | **0.9652** |
| 5-gram 词片 Jaccard | **0.9223**（09 对 00 的包含度 0.9620） |
| 与其它 7 份文档的重合 | 均为 0.000–0.030（唯二例外各 2 行） |
| 实现类关键词命中 | `CREATE TABLE`=0、`DDL`=0、`schema`=0、`ORM`=0、`upsert`=0、`pipeline`=0、`ETL`=0、`去重键`=0 |
| 引用 source_id | 0 |

也就是说：**工程交接文档实体缺失**。更糟的是它形成自我指认闭环——00 与 09 都写着“在 `09_IMPLEMENTATION_HANDOFF.md` 中提供了基于标准关系型/文档型模型的通用字段映射与迁移方案”，而该文件中只有这句话本身，没有任何映射表、DDL 或迁移步骤。09 的表格式化（`| ----- |` 而非 `| :--- |`）显示它是被另一次生成重排过的 00，而非独立写作。

### 11.2 其它文档缺陷

- `01` 声明 **8 类 source_type**（含 `PROFESSIONAL_REPORTING`、`SECONDARY_REPRINT`），registry 只用 6 类，后两类 **0 条**；01 还声明 `parent_source_id` 与 `channel_id` 的层级模型，前者全空、后者在 44 字段中不存在。分类学与数据未对齐。
- `01` 引用 `src_us_sec_edgar_filings`，registry 中不存在（实际为 `src_us_sec_edgar_api`）——唯一一次直接引用即悬空。
- `05` 六类计数 123+59+63+2+4+4 = **255 ≠ 251**（第 5、6 类为同一 4 条记录重复计入，文档已注明“重合”，但表头未标注，容易被误算为 255 条）。
- `04` 每条记录的理由段落均含 **`。；`** 连接（45/45 次），是模板拼接残留，虽不影响信息，但暴露生成流水线未做后处理。

**可执行性排序**：05 ≫ 04 > 06 > 08 > 01（概念）> 00 ≈ 07 > 09（无效）。

---

## §12 融合建议（字段级）

| 字段 | 决定 | 具体处理 |
| :--- | :--- | :--- |
| source_id | **采用但重算** | 保留原值作 `external_id`；新建内部 `source_uid`；按 country 字段重建国家段，禁止 `global` 伪国家段 |
| publisher_id | 采用 | 作为渠道归属键；交叉验证计票时上卷到 organization_id |
| organization_id | **改造** | 拆分 17 个伞形 `xx_gov` 节点为真实法人（如 org_us_gov → SEC/FRB/BLS/…），否则跨机构验证退化为同源 |
| source_group_id | **拆分** | 拆为 `mirror_group`（同源镜像）与 `topic_cluster`（主题）；按本报告 §4.4 的 10 组纯同源组初始化 mirror_group，其余 185 组置空 |
| parent_source_id | **弃用** | 全库 100% null，无信息；若需层级另行采集 |
| name / original_name | 采用 | original_name 保留原文，name 保留中文；移除 `04` 中的 `。；` 残留 |
| country / region | 采用 | country 为准，region 由 country 派生并校验（26 值 vs 10 值映射须固定） |
| languages | 采用 | 归一为 BCP-47（`zh` 与 `zh-CN` 需合并策略） |
| domain / subdomains | 采用 | domain 12 值固定；subdomains 83 值建议提为受控词表 |
| source_type | **采用 + 6 值收紧** | 以 registry 实际 6 值为准，废弃 01 中未使用的 2 值；对 20 条 INDEX_OR_AGGREGATOR 强制填写 `upstream_publisher_id` |
| content_types | **重建词表** | 231 值/158 单例，需收敛为 ~20 值受控枚举，原值入 `raw_tags` |
| official_website | 采用 | 作为机构身份锚点 |
| publication_url | **修正 4 条后采用** | `src_us_nrel_dev_api`、`src_us_smithsonian_openaccess_api` 改官方域；`src_us_nara_catalog_api_v2` 改 catalog.archives.gov；`src_eu_entsoe_transparency_api` 弃 Zendesk，改官方 API 门户 |
| collection_methods | 采用 | 但与端点必须做 Stage C 一致性断言（20 处待证伪） |
| collection_endpoints | **分离类型** | 拆为 `machine_endpoints[]` 与 `doc_pages[]`；剔除 23 处文档页与 4 处第三方站 |
| api_documentation_url | **补 10 条 + 去重** | 10 条 REST_API 缺文档；2 条指向 apis.io |
| authentication | 采用 | 作为默认订阅的**门槛条件**，非 NONE 者进 `needs_onboarding` 队列 |
| access_cost | 采用 | 与 authentication 联合校验（当前 0 冲突） |
| rate_limit | **补采** | 244 条为空，需 Stage C 从文档抓取；至少在需 key 的 62 条上补齐 |
| publication_schedule | **归一** | 134 个自由文本 → 枚举（realtime/daily/weekly/monthly/quarterly/annual/event/irregular） |
| recommended_poll_interval_minutes | 采用 | 建议以 schedule 枚举派生并设上下界 |
| fulltext_available | **弃用或重定义** | 与 license 无函数关系（52 条受限许可中 51 条为 true；11 条 false 中 5 条是 CC0）；建议拆为 `metadata_retrievable` 与 `fulltext_retrievable` 两级并给出定义 |
| historical_data_available | 采用 | 同需 Stage C 抽样验证回溯深度 |
| license | **重建** | 拆为 `license_spdx`（受控）+ `license_terms_url` + `license_raw`；38 个多重许可单元格需人工裁定 |
| usage_restrictions | 采用 | 但需关键词抽取（密钥/付费/登录/DRM/配额）生成布尔标志，替代人读 |
| quality_score / score_breakdown | **保留原始，另建 v2** | 原值留档；v2 需消除 7/8 分量饱和、把 verification 纳入硬门槛、允许 0–100 全区间 |
| quality_tier | **改为派生** | 由 score + 硬条件共同派生；修正 4 条 C 级越界（73–78 分）；S 级建议限定 CHANNEL_VERIFIED 以上 |
| verification_status | **加 CHECK 约束** | 新增 `EVIDENCE_INDEPENDENT` 前置：证据 URL ≠ 被验证 URL，否则不得进 CHANNEL_VERIFIED；101 条自证记录需降级 |
| verification_date | **按记录存** | 现为全库同一日期，无法审计 |
| verification_evidence_urls | 采用 | 剔除 4 条 apis.io 证据；对 55 条首页级证据要求补栏目级快照 |
| weak_signal_value / business_opportunity_value | 采用 | 文本资产，可用于检索/摘要 |
| known_biases / limitations | 采用 | 251/239 个近唯一值，属正文而非标签，建议入 `analysis_notes` |
| independent_crosscheck_sources | **改造为 ID 引用** | 405 条引用中 41 条悬空、全部为中文名；需映射到 source_id 才能计算独立性图 |
| recommended_usage | 采用 | 11 个取值，可枚举化 |
| default_enabled | **以门槛重算** | 现 13 条需凭据；建议规则：authentication==NONE ∧ 有机器端点 ∧ 通过 Stage C ∧ 非 INDEX_OR_AGGREGATOR |
| notes | **弃用** | 251 条同一句模板，零信息量 |

**融合流程建议（4 步）**：① 原样入库为 `raw_gemini_v061` 不可变层（保留 44 字段与全部原值）；② 按上表建 v2 规范化层并跑 Stage C 验证；③ 只有通过 Stage C 且证据独立者进入 `verified` 层；④ `default_enabled` 由规则引擎重算，不接受交付方标注。

---

## §13 局限

1. **全程离线**：本审计未发出任何 HTTP 请求。所有“可达性 / 端点正确性 / 是否 404 / 是否需鉴权”的结论**均未验证**，仅按静态特征与文档内部一致性推断。URL 真实性只能给出“证据形态”层面的判据（§5.2），最终判定属 Stage C。
2. **未读 robots.txt / 服务条款原文**：合规性（是否允许自动化抓取）完全未评估，`license` 归类仅按字符串匹配，非法律意见。
3. **重复判定为静态特征**：仅用规范化 URL、host、publisher、名称相似度四类特征；不排除内容层面（同一事件的多家报道）的实质重复未被发现。
4. **名称相似度阈值敏感**：≥0.88 得 0 对、≥0.80 得 4 对，说明结果依赖阈值；4 对经人工判读均为不同源，但更大规模语料下此方法不足。
5. **文档重合度采用行级 + 字符级 + 5-gram 三重口径**，未做语义嵌入比对；对“同义改写”的重复可能低估。
6. **交付方自我声明的统计全部复算通过**，故本报告不质疑其算术，只质疑其语义与证据；反过来，也不能排除复算口径与交付方口径存在细微差异（如 §5 程序化渠道 182 命中，但 123/59 拆分实测为 120/62）。
7. **45 条核心源的“是否真一手”** 仅按 source_type 与域名判断，未追溯每条内容的上游原始发布者；INDEX_OR_AGGREGATOR 之外的误标（如以 GitHub 组织页代表开源项目发布）难以离线识破。
8. **未评估规模目标达成**：交付自称 251/500 核验、182/200 程序化，本审计只确认计数，不评估这些目标本身是否合理。
9. **无法判定“编造”与“过时”的区别**：某些端点可能曾经有效（如 v1 升 v2、站点改版），离线无法区分“当初就没核验”与“核验后已失效”。这两种情况对融合的处置不同（前者是诚信问题，后者是运维问题），需 Stage C 用 Wayback/CDX 做时间维度取证。
10. **未做跨交付比对**：本次只审这一份交付。若仓库内已有 v0.5 或其它来源清单，publisher/org 冲突、许可冲突、重复源应做跨版本比对，本轮未覆盖——这是后续最值得补的一次检查。
11. **审计脚本本身未二次评审**：全部结论来自同一套脚本（`research/v0.6.1/_work_gem_audit/p01–p22`），已保留可复跑；但正则口径（如“feed 形态”“文档页”的判定）存在主观边界，个别边界样本可能被多算或漏算，量级不受影响。
