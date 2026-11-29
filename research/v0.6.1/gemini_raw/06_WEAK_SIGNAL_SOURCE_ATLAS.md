# 弱信号信息源地图与交叉验证手册（06_WEAK_SIGNAL_SOURCE_ATLAS）

**适用平台**：Information Workbench v0.6  
**版本日期**：2026-11-29  
**核心目标**：服务平台的弱信号检测、去偏置机制与反向证伪模块，将“高噪声热点”转化为“可核查的早期结构性变化证据”。

---

## 一、三类核心先行信号源地图

### 1. 技术变化先行信号（领先商业化 6–36 个月）

| 信号阶梯 | 代表性入库信息源 (`source_id`) | 领先窗口 | 可观测的原始变化证据 |
| :--- | :--- | :---: | :--- |
| **科研立项（最早）** | `src_us_nsf_awards_api`、`src_us_nih_reporter_api`、`src_eu_cordis_opendata`、`src_jp_jsps_kaken_api`、`src_cn_nsfc_kd` | 24–48 个月 | 国家级基础研究经费向特定学科（如量子纠错、固态电解质、AI 蛋白质设计）的集中倾斜 |
| **专利公开** | `src_us_uspto_odp_api`、`src_eu_epo_ops_api`、`src_global_wipo_patentscope`、`src_cn_cnipa_patents` | 18–30 个月 | 发明人跨公司流动、PCT 国际同族扩张及标准必要专利（SEP）卡位 |
| **预印本与开源底层** | `src_global_arxiv_api`、`src_us_biorxiv_medrxiv_api`、`src_global_vllm_releases`、`src_global_linux_kernel`、`src_global_pytorch_releases` | 6–18 个月 | 新模型架构首次代码适配、Linux 内核提前合入未发布芯片 PCI ID、FP4/稀疏注意力算子开源 |
| **协议与技术标准草案** | `src_global_mcp_spec`、`src_global_ietf_datatracker_api`、`src_global_python_peps`、`src_global_rust_rfcs`、`src_global_3gpp_tta` | 6–24 个月 | 行业龙头在工作组草案中达成的接口共识（如 Agent 互操作协议、后量子密码、6G/NTN 冻结） |
| **硬件强制准入认证** | `src_us_fcc_eas`、`src_cn_miit_vehicle_catalog`、`src_us_clinicaltrials_api_v2`、`src_cn_nmpa_cde_ind` | 1–6 个月 | 新品射频频段/拆解图（FCC）、新车电池与激光雷达供应商（工信部公告）、Phase 1 临床获批 |

### 2. 商业需求先行信号（领先财报与媒体 1–9 个月）

| 信号类型 | 代表性入库信息源 (`source_id`) | 领先窗口 | 商业机会与需求洞察 |
| :--- | :--- | :---: | :--- |
| **公共采购意向与 RFI** | `src_us_sam_gov_api`、`src_eu_ted_procurement_api`、`src_cn_ccgp_procurement` | 1–12 个月 | 政府在正式招标前发布的 RFI/采购意向，直接暴露政务 AI、国防、电网与医疗设备真实预算 |
| **API 定价与能力变更** | `src_us_openai_pricing`、`src_us_anthropic_pricing`、`src_cn_deepseek_pricing`、`src_us_google_gemini_changelog` | 即时–3 个月 | Token 价格断崖与长上下文/缓存计费重构，直接决定下游 SaaS 毛利拐点与新应用爆发 |
| **高频供应链月度营收** | `src_tw_twse_openapi`、`src_kr_fss_dart_api`、`src_cn_customs_stats` | 1–2 个月 | 台湾半导体/AI 服务器代工强制月度营收披露，显著领先美国科技巨头季报 |
| **消费者真实痛点与投诉** | `src_us_cfpb_complaints_api`、`src_us_nhtsa_recalls_api`、`src_us_cpsc_recalls_api` | 1–6 个月 | 金融机构欺诈/服务积怨聚集、未召回汽车软硬件故障投诉激增，提示现有产品体验缺口或竞品危机 |
| **劳动力与技能重构** | `src_us_bls_jolts`、`src_us_onet_api_v2`、`src_uk_ons_vacs02_api` | 1–6 个月 | 主动离职率（Quits）拐点、分行业空缺率与 Hot Technologies 技能迁移 |

### 3. 产业结构与地缘风险先行信号

| 信号类型 | 代表性入库信息源 (`source_id`) | 信号特征 |
| :--- | :--- | :--- |
| **立法前公众咨询** | `src_us_federal_register_api`（Public Inspection）、`src_us_regulations_gov_api`、`src_eu_have_your_say`、`src_cn_moj_consultations`、`src_jp_egov_public_comment` | 比正式法规生效早 6–18 个月暴露关税、AI 合规、碳税、数据跨境及反补贴监管转向 |
| **实体清单与反垄断审查** | `src_us_ofac_sanctions`、`src_us_bis_csl_api`、`src_eu_sanctions_map`、`src_eu_ec_competition`、`src_uk_cma_cases`、`src_cn_samr_antitrust` | 揭示跨国供应链脱钩节点、并购受阻及巨头战略合资动向 |
| **能源电网与气候-粮食链** | `src_eu_entsoe_transparency_api`、`src_us_eia_api_v2`、`src_global_fewsnet_api`、`src_pa_panama_canal_advisories`、`src_us_usgs_earthquakes_api` | 电力负电价频次、巴拿马运河吃水限制、产粮区干旱预警及芯片产区地震触发全球供应链重定价 |

---

## 二、独立来源交叉验证矩阵（Cross-Verification Protocol）

为防止弱信号算法被单一机构口径或自媒体回音室误导，每项假设升级必须满足 **“≥ 2 个不同 `organization_id` + 至少 1 个物理/法定原始记录锚点”**：

| 假设/信号场景 | 初始弱信号源 | 推荐独立交叉验证源（不同 `organization_id`） |
| :--- | :--- | :--- |
| **某前沿 AI 技术/硬件算力需求爆发** | AI 厂商 Changelog / arXiv 预印本 | `src_tw_twse_openapi`（台湾代工月营收）+ `src_kr_fss_dart_api`（韩国存储厂财报）+ `src_us_eia_api_v2`（美国数据中心集群电网负荷） |
| **某行业进入实质产能扩张或过剩** | 企业官方扩产声明 / 行业 PMI | `src_global_climate_trace_api`（卫星设施级排放）+ `src_eu_esa_copernicus_apis`（园区遥感）+ `src_cn_customs_stats`（上游设备进口量价） |
| **某新药/疗法即将迎来临床突破** | `src_us_biorxiv_medrxiv_api` 预印本 | `src_us_clinicaltrials_api_v2`（临床试验入组与结果）+ `src_us_openfda_drug_api` / `src_cn_nmpa_cde_ind`（药监审评受理） |
| **某跨国供应链面临断供或涨价** | 航运新闻或单一厂商涨价函 | `src_pa_panama_canal_advisories`（运河限航）+ `src_global_un_comtrade_api`（双边镜像贸易）+ `src_us_usgs_earthquakes_api`（产区灾害） |
| **某新兴市场爆发宏观/通胀危机** | 当地央行声明或媒体报道 | `src_global_imf_sdmx_api`（外汇储备与外债）+ `src_global_fao_ffpi`（食品价格）+ `src_global_fewsnet_api`（粮价与危机分级）+ `src_global_unhcr_refugee_api` |

---

## 三、反向证伪路径设计（Falsification Playbook）

Information Workbench 的核心优势之一是**反向证伪**。针对常见伪信号，建议配置以下自动反查路径：

1. **证伪“AI/科技产品宣称重大商业化突破”**：反查该厂商 `pricing` 页面是否频繁降价促销、GitHub/vLLM 真实适配活跃度、SEC EDGAR `10-K/10-Q` 实际收入确认与资本开支、以及 `Stack Overflow Developer Survey` 开发者真实采纳率。
2. **证伪“预印本宣称颠覆性科学/医疗发现”**：反查 `Crossref` 撤稿/更正元数据、`OSF` 预注册实验方案是否一致、以及 `ClinicalTrials.gov` 临床试验是否出现 `Suspended / Terminated / Withdrawn`。
3. **证伪“宏观经济或工业复苏叙事”**：反查物理世界高频指标——`ENTSO-E` / `EIA` 实际电力负荷、`OpenAQ` 重工业区 NO2 浓度、`Climate TRACE` 钢铁水泥排放、`CFTC COT` 商业套保头寸与 `BLS JOLTS` 主动离职率。
4. **证伪“企业 ESG 减排或合规承诺”**：反查 `Climate TRACE` 独立卫星排放、`US CFPB` 消费者投诉、`CPSC`/`EU Safety Gate`/`openFDA` 强制召回与 `FTC`/`EC Competition` 执法案件。

---

## 四、高偏差信号预警（De-Biasing Checklist）

| 偏差类型 | 高风险来源类别 | 治理与去偏置规则 |
| :--- | :--- | :--- |
| **营销与幸存者偏差** | 企业官方博客/产品发布页 (`PRIMARY_STATEMENT`) | 仅代表当事方意图，默认置信度上限低于 `PRIMARY_RECORD`，严禁作为独立验证 |
| **样本自选择与水军偏差** | 公众评论库（`FCC ECFS`、`Regulations.gov`）、消费者自报库（`CFPB`、`NHTSA Complaints`、`FAERS`） | 必须按提交主体去重、过滤模板化灌水评论，且不可直接推算真实事件发生率 |
| **统计口径与延迟修正偏差** | 宏观初值（GDP/非农/库存）、各国海关转口数据、发展中国家模型估算值（ILO/WHO/WB） | 保留数据发布时间戳（Vintage Date），对转口贸易采用 UN Comtrade 买卖双方镜像比对 |
| **聚合平台重复计票偏差** | `INDEX_OR_AGGREGATOR`（FRED、OpenAlex、OSV、Hugging Face、WHO ICTRP、Europeana） | 强制穿透解析底层原始 `publisher_id` / DOI / 注册号，杜绝将索引平台与原始机构算作“双重独立印证” |
