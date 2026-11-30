# 第一轮全球信息源覆盖审查与缺陷审计报告

**审计对象**：`information_workbench_v0.6_source_registry_bundle.zip` → `02_SOURCE_REGISTRY.json`（251 条记录）  
**审计日期**：2026-11-29  
**审计原则**：先审计再增量；不静默修改第一轮原始产物，所有缺陷均结构化输出至 `04_PREVIOUS_REGISTRY_CORRECTIONS.json`。

## 1. 第一轮基线指标总览

| 维度 | 第一轮实测值 | 评估结论 |
|---|---:|---|
| 渠道总数 | 251 | 规模扎实，覆盖 12 个一级领域 |
| 独立发布主体 (`publisher_id`) | 214 | 主体多样性良好 |
| 独立所属组织 (`organization_id`) | 98 | 美/中/欧头部政府机构集中度偏高 |
| 覆盖国家/法域 | 26 | 欧美东亚占绝对主导，新兴市场严重薄弱 |
| 前三类一手源占比 | 226 (90.0%) | 一手纯度高 |
| 非受限可程序化渠道占比 | 182 (72.5%) | 仍有 27.5% 依赖网页/PDF 或受限访问 |
| 默认开启订阅 (`default_enabled`) | 45 | 符合第一轮 30–50 推荐区间 |
| URL / ID 内部重复 | 0 | 第一轮内部去重良好 |

## 2. 地域与机构过度集中分析

第一轮中，**北美（60）+ 东亚（65）+ 欧洲（41）+ 全球国际组织（68）合计占 93.2%**，而**东南亚（仅 2 条，全部在新加坡，越南/印尼/泰国/马来/菲律宾为 0）、南亚（2 条）、拉美（3 条）、中东（3 条）、非洲（3 条）合计仅占 5.2%**，构成最显著的地域覆盖盲区。

### 2.1 第一轮大区分布

| 区域 (region) | 渠道数 | 占比 |
| --- | --- | --- |
| Global | 68 | 27.1% |
| East Asia | 65 | 25.9% |
| North America | 60 | 23.9% |
| Europe | 41 | 16.3% |
| Oceania | 4 | 1.6% |
| Latin America | 3 | 1.2% |
| Middle East | 3 | 1.2% |
| Africa | 3 | 1.2% |
| Southeast Asia | 2 | 0.8% |
| South Asia | 2 | 0.8% |

### 2.2 第一轮一级领域分布

| 一级领域 (domain) | 渠道数 | 占比 |
| --- | --- | --- |
| AI与计算技术 | 55 | 21.9% |
| 政策与法律 | 33 | 13.1% |
| 金融与投资 | 27 | 10.8% |
| 工程与制造 | 26 | 10.4% |
| 生命科学与医疗 | 20 | 8.0% |
| 经济与商业 | 17 | 6.8% |
| 数学与基础科学 | 17 | 6.8% |
| 职业与教育 | 14 | 5.6% |
| 能源与环境 | 12 | 4.8% |
| 历史与文化 | 12 | 4.8% |
| 农业与食品 | 11 | 4.4% |
| 社会与人口 | 7 | 2.8% |

领域侧失衡明显：`AI与计算技术`（55 条，21.9%）与 `政策与法律`（33 条，13.1%）占比较高，而 `社会与人口`（7 条）、`农业与食品`（11 条）、`能源与环境`（12 条）、`历史与文化`（12 条）、`职业与教育`（14 条）明显偏薄。

### 2.3 第一轮机构集中度 Top 12

| 所属组织 (`organization_id`) | 渠道数 | 占第一轮比例 |
| --- | --- | --- |
| org_us_gov | 46 | 18.3% |
| org_eu | 20 | 8.0% |
| org_cn_gov | 20 | 8.0% |
| org_un | 14 | 5.6% |
| org_uk_gov | 11 | 4.4% |
| org_jp_gov | 7 | 2.8% |
| org_kr_gov | 5 | 2.0% |
| org_openai | 4 | 1.6% |
| org_anthropic | 4 | 1.6% |
| org_alibaba | 4 | 1.6% |
| org_linux_foundation | 4 | 1.6% |
| org_hk_gov | 4 | 1.6% |

注：`org_us_gov`（52 条，20.7%）与 `org_cn_gov`（28 条，11.2%）合计占近三分之一；第二轮在补充美国或中国渠道时，仅允许新增高独特性的细分专业库（如 USITC DataWeb、FBI CDE、FHFA HPI、国家图书馆古籍），严禁再重复收录综合性部委新闻页。

## 3. 严重治理缺陷一：18 组跨组织同主题 `source_group_id` 冲突

程序化审计发现，第一轮共有 **18 个 `source_group_id`** 错误地将 **多个彼此完全独立的 `organization_id`** 按「共同主题/行业」合并到了同一个同源分组中（共波及 **51 条记录**）。在 Information Workbench 的跨源独立交叉验证引擎中，这会导致不同国家/机构的独立证据被错误折叠为单源回音壁。

| 冲突分组 ID | 涉及条数 | 混入的独立组织 (`organization_id`) | 受影响来源样例 |
| --- | --- | --- | --- |
| grp_aviation_safety | 2 | org_eu, org_us_gov | src_us_faa_drs_ads, src_eu_easa_ads |
| grp_clinical_trials | 5 | org_cn_chictr, org_eu, org_in_gov, org_un, org_us_gov | src_us_clinicaltrials_api_v2, src_eu_ctis_api, src_global_who_ictrp, src_cn_chictr... |
| grp_consumer_recalls | 3 | org_cn_gov, org_eu, org_us_gov | src_us_cpsc_recalls_api, src_eu_safety_gate_rapex, src_cn_samr_dprc_recalls |
| grp_digital_libraries | 3 | org_europeana, org_jp_gov, org_us_gov | src_us_loc_json_api, src_eu_europeana_api, src_jp_ndl_search_api |
| grp_food_safety | 3 | org_eu, org_us_gov | src_eu_rasff_window, src_us_openfda_food_enforcement, src_eu_efsa_openfoodtox |
| grp_global_cve | 3 | org_eu, org_mitre, org_us_gov | src_us_nist_nvd_api, src_global_mitre_cvelistv5, src_eu_enisa_euvd |
| grp_global_epidemiology | 3 | org_african_union, org_un | src_global_who_don, src_global_who_gho_odata, src_af_africacdc_briefs |
| grp_global_patents | 2 | org_epo, org_un | src_eu_epo_ops_api, src_global_wipo_patentscope |
| grp_internet_telemetry | 2 | org_apnic, org_ripe_ncc | src_global_ripestat_api, src_au_apnic_labs |
| grp_national_archives | 3 | org_jp_gov, org_uk_gov, org_us_gov | src_us_nara_catalog_api_v2, src_uk_tna_discovery_api, src_jp_jacar_archives |
| grp_occupation_taxonomies | 3 | org_cn_gov, org_eu, org_us_gov | src_us_onet_api_v2, src_eu_esco_api, src_cn_mohrss_occupations |
| grp_open_bibliometrics | 2 | org_crossref, org_ourresearch | src_global_openalex_api, src_global_crossref_api |
| grp_open_museums | 3 | org_metmuseum, org_rijksmuseum, org_smithsonian | src_us_smithsonian_openaccess_api, src_us_metmuseum_api, src_nl_rijksmuseum_api |
| grp_open_science_repos | 2 | org_cern, org_cos | src_global_zenodo_api, src_global_osf_api |
| grp_oss_vuln | 2 | org_alphabet, org_microsoft | src_global_osv_api, src_global_ghsa_api |
| grp_protein_bioinfo | 2 | org_uniprot_consortium, org_wwpdb | src_global_uniprot_rest_api, src_us_rcsb_pdb_api |
| grp_research_funding | 6 | org_cn_gov, org_eu, org_jp_jsps, org_uk_gov, org_us_gov | src_us_nsf_awards_api, src_us_nih_reporter_api, src_eu_cordis_opendata, src_uk_ukri_gtr_api... |
| grp_us_courts | 2 | org_freelawproject, org_us_gov | src_us_courtlistener_api, src_us_scotus_opinions |

**治理方案**：全部 18 组冲突已按「单发布主体/单组织独立分组」原则生成拆分建议，写入 `04_PREVIOUS_REGISTRY_CORRECTIONS.json`（`issue_type: THEMATIC_SOURCE_GROUP_CONFLATION`），并在第二轮编译脚本中以硬断言（`assert len(orgs) == 1`）杜绝复发。

## 4. 严重治理缺陷二：7 条 URL 粒度与稳定性问题

第一轮存在 **7 条记录** 的 `publication_url` 指向单篇文章、单份历史 PDF、单条通报详情，或携带会过期的动态 `sessionid` 查询参数，导致自动采集器无法发现新发布内容：

| source_id | 缺陷类型 | 严重度 | 第一轮当前 URL | 建议修正方向 |
| --- | --- | --- | --- | --- |
| src_us_openai_safety | SINGLE_ARTICLE_URL_INSTEAD_OF_CHANNEL | MEDIUM | https://openai.com/safety-alignment/beyond-gmean-squared/ | https://openai.com/safety/ |
| src_cn_caict_whitepapers | SINGLE_PDF_URL_INSTEAD_OF_CHANNEL | HIGH | https://www.caict.ac.cn/kxyj/qwfb/bps/202107/P020210709319866413974.pdf | https://www.caict.ac.cn/kxyj/qwfb/bps/ |
| src_cn_gov_policy_lib | SINGLE_ARTICLE_URL_INSTEAD_OF_CHANNEL | HIGH | https://www.gov.cn/zhengce/zhengceku/2019-06/28/content_5404170.htm | https://www.gov.cn/zhengce/zhengceku/ |
| src_cn_samr_antitrust | DYNAMIC_SESSION_ID_IN_URL | HIGH | https://jyzjz.samr.gov.cn/publicityIndex?sessionid=-731219726 | https://www.samr.gov.cn/fldys/tzgg/ftj/ |
| src_eu_edpb_decisions | SINGLE_NEWS_ITEM_URL_INSTEAD_OF_CHANNEL | MEDIUM | https://www.edpb.europa.eu/news/interplay-between-the-dsa-and-the-gdpr-edpb-adopts-guidelines_en | https://www.edpb.europa.eu/our-work-tools/consistency-findings/register-for-decisions_en |
| src_eu_safety_gate_rapex | SINGLE_REPORT_DETAIL_URL | MEDIUM | https://ec.europa.eu/safety-gate-alerts/screen/webReport/detail/10000163?lang=en | https://ec.europa.eu/safety-gate-alerts/screen/webReport |
| src_cn_mara_price200 | SINGLE_DATE_ARTICLE_URL | HIGH | https://scs.moa.gov.cn/jcyj/202611/t20261120_6489637.htm | https://www.moa.gov.cn/xw/zxfb/ |

## 5. 第一轮核验与字段局限

1. **无外网实测限制**：第一轮所有 251 条均未执行实网 HTTP 抓样（无 `SAMPLE_VALIDATED`），需由开发代理统一跑通探活。
2. **缺少独立性证据与知识价值维度**：第一轮未设置 `discovery_batch`、`discovery_method`、`knowledge_value`、`identity_confidence`、`grouping_evidence_urls` 字段，第二轮已以向后兼容方式在 44 个基础字段后追加这 7 个扩展字段。
3. **细分产业缺口**：第一轮在「AI 硬件/芯片/推理框架/评测基准」「工业机器人/无人机/自动驾驶开源栈」「企业与政府采购招标（OCDS）」「东南亚本土原语言官方统计与海关」方面存在明显空白，成为本轮核心主攻方向。
