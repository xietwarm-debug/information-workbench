# 第二轮优先验证与接入候选清单（精选 69 个渠道）

**精选说明**：从本轮 107 个新增核验来源中，按「价值密度 × 程序化可行性 × 区域/领域缺口修复贡献」精选 **69 个优先验证候选**（符合 50–80 个优先清单规模要求）。  
**安全约束**：本清单仅代表**推荐验证与接入顺序**；所有新增来源在注册表中均严格保持 `default_enabled: false`，必须在开发代理完成实网探活（`ENDPOINT_REACHABLE`）与样本结构校验（`SAMPLE_VALIDATED`）后，再由人工/治理流程按批开启。

| 优先级 | 含义 | 本轮全量分布 | 本清单精选数 | 建议工程节奏 |
|---|---|---:|---:|---|
| **P0** | 价值高且具备免认证明确程序化接口（API/RSS/Atom/开放数据） | 54 | **30** | 第 1 周：直接走现有通用 JSON/Atom/CSV 采集器批量探活 |
| **P1** | 价值高但需要申请免费 API Key、登录或定制页面/PDF 适配器 | 33 | **20** | 第 2–3 周：集中配置 Key 保险箱并编写轻量适配器 |
| **P2** | 更新频率较低但知识/基准价值极高的专题研究与按需查询库 | 15 | **14** | 第 4 周：接入按需查询工具或月度/季度低频快照任务，**禁止每日轮询** |
| **P3** | 现阶段采集成本偏高或仅适合作为发现线索的网页/公告源 | 5 | **5** | 暂不纳入自动高频管线，留作专题监测或人工核查入口 |
| **合计** | — | **107** | **69** | — |

## 1. P0：高价值 + 免认证程序化优先验证（30 个）

| source_id | 名称 | 领域 | 区域 | 评分/等级 | 采集方式 | 认证 | 首选端点 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `src_r2_uk_find_a_tender_ocds` | 英国 Find a Tender 公共采购 OCDS API | 经济与商业 | Europe | 92 (S) | REST_API | NONE | https://www.find-tender.service.gov.uk/apidocumentation/1.0/GET-ocdsRecordPackages |
| `src_r2_us_gcp_release_notes_rss` | Google Cloud Platform 官方发布日志 RSS | AI与计算技术 | North America | 92 (S) | RSS | NONE | https://docs.cloud.google.com/feeds/gcp-release-notes.xml |
| `src_r2_in_sebi_rss` | 印度证监会 (SEBI) 通函与执法裁决 RSS | 金融与投资 | South Asia | 91 (S) | RSS, PDF_DOCUMENT | NONE | https://www.sebi.gov.in/rss.html |
| `src_r2_my_bnm_openapi` | 马来西亚国家银行 (BNM) OpenAPI 与开放数据 | 金融与投资 | Southeast Asia | 91 (S) | REST_API, OPEN_DATA | NONE | https://apikijangportal.bnm.gov.my/openapi |
| `src_r2_my_opendosm_api` | 马来西亚统计局 OpenDOSM 免认证开放 API | 经济与商业 | Southeast Asia | 91 (S) | REST_API, OPEN_DATA | NONE | https://api.data.gov.my/opendosm |
| `src_r2_sg_singstat_api` | 新加坡统计局 SingStat Table Builder 开放 API | 经济与商业 | Southeast Asia | 91 (S) | REST_API | NONE | https://tablebuilder.singstat.gov.sg/api/table/tabledata/ |
| `src_r2_us_caiso_oasis` | 美国加州电网 CAISO OASIS 实时电力市场数据 | 能源与环境 | North America | 91 (S) | REST_API, OPEN_DATA | NONE | https://oasis.caiso.com/ |
| `src_r2_global_gleif_lei_api` | GLEIF 全球法人机构识别编码 (LEI) REST API | 金融与投资 | Global | 90 (S) | REST_API | NONE | https://api.gleif.org/api/v1/lei-records |
| `src_r2_us_amd_rocm_rn` | AMD ROCm 软件栈官方发布说明 | AI与计算技术 | North America | 90 (S) | HTML_MONITOR, ATOM | NONE | https://rocm.docs.amd.com/en/latest/about/release-notes.html |
| `src_r2_us_doe_osti_api` | 美国能源部 OSTI.GOV 国家实验室科技报告 API | 数学与基础科学 | North America | 90 (S) | REST_API | NONE | https://www.osti.gov/api/v1/docs |
| `src_r2_ca_canadabuys_tenders` | 加拿大 CanadaBuys 联邦采购招标开放数据 | 经济与商业 | North America | 89 (S) | OPEN_DATA | NONE | https://open.canada.ca/data/en/dataset/6abd20d4-7a1c-4b38-baa2-9525d0bb2fd2 |
| `src_r2_global_llamacpp_releases` | llama.cpp 本地大模型推理引擎 Releases | AI与计算技术 | Global | 89 (S) | ATOM, REST_API | NONE | https://github.com/ggml-org/llama.cpp/releases |
| `src_r2_global_riscv_specs` | RISC-V International 指令集与规范仓库 | AI与计算技术 | Global | 89 (S) | REST_API, ATOM | NONE | https://github.com/riscv/riscv-isa-manual |
| `src_r2_global_ros2_releases` | ROS 2 开源机器人操作系统官方发布 | 工程与制造 | Global | 89 (S) | ATOM, REST_API, HTML_MONITOR | NONE | https://github.com/ros2/ros2/releases |
| `src_r2_global_sglang_releases` | SGLang 高性能推理框架 Releases | AI与计算技术 | Global | 89 (S) | ATOM, REST_API | NONE | https://github.com/sgl-project/sglang/releases |
| `src_r2_in_npp_iced_power` | 印度国家电力门户 (NPP) 与 NITI 能源仪表盘 | 能源与环境 | South Asia | 89 (S) | HTML_MONITOR, OPEN_DATA | NONE | https://npp.gov.in/publishedReports |
| `src_r2_sg_gebiz_procurement` | 新加坡政府电子采购系统 (GeBIZ) 招标与开放数据集 | 经济与商业 | Southeast Asia | 89 (S) | OPEN_DATA, HTML_MONITOR | NONE | https://www.gebiz.gov.sg/ptn/opportunity |
| `src_r2_us_hf_transformers_releases` | Hugging Face Transformers 模型定义库 Releases | AI与计算技术 | Global | 89 (S) | ATOM, REST_API | NONE | https://github.com/huggingface/transformers/releases |
| `src_r2_us_langgraph_releases` | LangGraph AI Agent 编排框架 Releases | AI与计算技术 | Global | 89 (S) | ATOM, REST_API | NONE | https://github.com/langchain-ai/langgraph/releases |
| `src_r2_us_nvidia_tensorrt_releases` | NVIDIA TensorRT 推理引擎 Releases | AI与计算技术 | North America | 89 (S) | ATOM, REST_API | NONE | https://github.com/NVIDIA/TensorRT/releases |
| `src_r2_us_ollama_releases` | Ollama 本地模型运行框架 Releases | AI与计算技术 | Global | 89 (S) | ATOM, REST_API | NONE | https://github.com/ollama/ollama/releases |
| `src_r2_global_ardupilot_releases` | ArduPilot 开源无人载具飞控 Releases | 工程与制造 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/ArduPilot/ardupilot/releases |
| `src_r2_global_px4_releases` | PX4 开源无人机飞控系统 Releases | 工程与制造 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/PX4/PX4-Autopilot/releases |
| `src_r2_jp_meti_iip` | 日本经产省 METI 矿工业生产指数 (IIP) | 经济与商业 | East Asia | 88 (S) | OPEN_DATA, HTML_MONITOR | NONE | https://www.meti.go.jp/english/statistics/tyo/iip/index.html |
| `src_r2_us_crewai_releases` | CrewAI 多智能体框架 Releases | AI与计算技术 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/crewAIInc/crewAI/releases |
| `src_r2_us_deepspeed_releases` | DeepSpeed 分布式训练优化库 Releases | AI与计算技术 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/deepspeedai/DeepSpeed/releases |
| `src_r2_us_dryad_api_v2` | Dryad 开放科研数据仓储 API v2 | 数学与基础科学 | Global | 88 (S) | REST_API | NONE | https://datadryad.org/api/v2/search |
| `src_r2_us_intel_openvino_releases` | Intel OpenVINO AI 推理工具包 Releases | AI与计算技术 | North America | 88 (S) | ATOM, REST_API | NONE | https://github.com/openvinotoolkit/openvino/releases |
| `src_r2_us_nvidia_isaaclab_releases` | NVIDIA Isaac Lab 机器人学习框架 Releases | 工程与制造 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/isaac-sim/IsaacLab/releases |
| `src_r2_us_ray_releases` | Ray 分布式 AI 计算引擎 Releases | AI与计算技术 | Global | 88 (S) | ATOM, REST_API | NONE | https://github.com/ray-project/ray/releases |

## 2. P1：高价值 + 需配置免费密钥或定制适配器（20 个）

| source_id | 名称 | 领域 | 区域 | 评分/等级 | 采集方式 | 认证 | 首选端点 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `src_r2_mx_banxico_sie_api` | 墨西哥央行 (Banxico) SIE REST API | 金融与投资 | Latin America | 89 (S) | REST_API | API_KEY_FREE | https://www.banxico.org.mx/SieAPIRest/service/v1/doc/catalogoSeries |
| `src_r2_th_bot_api` | 泰国央行 (BOT) 开发者开放 API 门户 | 金融与投资 | Southeast Asia | 89 (S) | REST_API | API_KEY_FREE | https://gateway.api.bot.or.th/Stat-ExchangeRate/v2 |
| `src_r2_id_bps_webapi` | 印尼中央统计局 (BPS) 官方 WebAPI | 经济与商业 | Southeast Asia | 88 (S) | REST_API | API_KEY_FREE | https://webapi.bps.go.id/v1/api/domain/type/prov |
| `src_r2_mx_inegi_api` | 墨西哥国家统计局 (INEGI) 指标库与 DENUE 企业名录 API | 经济与商业 | Latin America | 88 (S) | REST_API | API_KEY_FREE | https://www.inegi.org.mx/servicios/api-indicadores/ |
| `src_r2_us_usitc_dataweb_api` | 美国国际贸易委员会 USITC DataWeb 贸易关税 API | 经济与商业 | North America | 88 (S) | REST_API | API_KEY_FREE | https://dataweb.usitc.gov/trade |
| `src_r2_tr_cbrt_evds3` | 土耳其央行 (CBRT) EVDS3 电子数据分发系统 | 金融与投资 | Middle East | 87 (A) | REST_API, OPEN_DATA | API_KEY_FREE | https://evds3.tcmb.gov.tr/tumSeriler |
| `src_r2_us_cloudflare_radar_api` | Cloudflare Radar 全球互联网流量与 AI 推理 API | AI与计算技术 | Global | 86 (A) | REST_API | API_KEY_FREE | https://developers.cloudflare.com/api/resources/radar/ |
| `src_r2_us_fbi_cde_api` | 美国 FBI 犯罪数据浏览器 (CDE) REST API | 社会与人口 | North America | 86 (A) | REST_API, OPEN_DATA | API_KEY_FREE | https://api.usa.gov/crime/fbi/cde |
| `src_r2_us_usda_fas_psd` | USDA FAS PSD Online 全球农产品产销存数据库 | 农业与食品 | Global | 86 (A) | REST_API, OPEN_DATA | API_KEY_FREE | https://apps.fas.usda.gov/psdonline/ |
| `src_r2_vn_nso_stats` | 越南国家统计局 (NSO/原 GSO) 统计数据与统计年鉴 | 经济与商业 | Southeast Asia | 86 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.nso.gov.vn/so-lieu-thong-ke/ |
| `src_r2_cl_bcch_bde_api` | 智利央行 (BCCh) 统计数据库 BDE API | 金融与投资 | Latin America | 85 (A) | REST_API | LOGIN_REQUIRED | https://si3.bcentral.cl/Siete/en/Siete/API?respuesta= |
| `src_r2_us_nvidia_cuda_rn` | NVIDIA CUDA Toolkit 官方发布说明 | AI与计算技术 | North America | 85 (A) | HTML_MONITOR | NONE | https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html |
| `src_r2_vn_vnsw_customs` | 越南国家单一窗口与海关进出口月度统计 | 经济与商业 | Southeast Asia | 85 (A) | HTML_MONITOR | NONE | https://vnsw.gov.vn/ |
| `src_r2_us_faa_uas_data` | FAA 无人机系统 (UAS) 监管与运营调查 | 工程与制造 | North America | 84 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.faa.gov/uas |
| `src_r2_vn_sbv_stats` | 越南国家银行 (SBV) 金融统计与利率发布 | 金融与投资 | Southeast Asia | 84 (A) | HTML_MONITOR | NONE | https://sbv.gov.vn/webcenter/portal/en/home/sbv/statistic/ctte |
| `src_r2_ar_indec_stats` | 阿根廷国家统计局 (INDEC) 外贸与通胀技术报告 | 经济与商业 | Latin America | 83 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.indec.gob.ar/indec/web/Institucional-Indec-LastestIndicators |
| `src_r2_global_ocp_contributions` | Open Compute Project (OCP) 数据中心开放硬件规范库 | AI与计算技术 | Global | 83 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.opencompute.org/contributions/ |
| `src_r2_jp_occto_power` | 日本电力广域运营推进机关 (OCCTO) 供需与电网规划 | 能源与环境 | East Asia | 83 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.occto.or.jp/en/information_disclosure/outlook_of_electricity_supply-demand/ |
| `src_r2_th_nso_stats` | 泰国国家统计局 (NSO) 核心统计指标 | 经济与商业 | Southeast Asia | 83 (A) | HTML_MONITOR, PDF_DOCUMENT | NONE | https://www.nso.go.th/nsoweb/nso/statistics_and_indicators?set_lang=en |
| `src_r2_vn_moit_vntr` | 越南工贸部国家贸易资料库 (VNTR) | 政策与法律 | Southeast Asia | 83 (A) | HTML_MONITOR | NONE | https://vntr.moit.gov.vn/ |

## 3. P2：专题研究与按需低频查询库（14 个）

| source_id | 名称 | 领域 | 区域 | 评分/等级 | 采集方式 | 认证 | 首选端点 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `src_r2_eu_ebi_chembl_api` | EMBL-EBI ChEMBL 生物活性药物分子 REST API | 生命科学与医疗 | Europe | 87 (A) | REST_API | NONE | https://www.ebi.ac.uk/chembl/api/data/docs |
| `src_r2_eu_ebi_ensembl_api` | EMBL-EBI Ensembl 基因组注释 REST API | 生命科学与医疗 | Europe | 87 (A) | REST_API | NONE | https://rest.ensembl.org/ |
| `src_r2_fr_bnf_gallica_api` | 法国国家图书馆 (BnF) Gallica 数字典藏 API | 历史与文化 | Europe | 87 (A) | REST_API, OPEN_DATA | NONE | https://api.bnf.fr/fr/api-gallica-de-recherche |
| `src_r2_us_artic_api` | 芝加哥艺术学院 (AIC) 开放藏品 REST API | 历史与文化 | North America | 87 (A) | REST_API | NONE | https://api.artic.edu/api/v1 |
| `src_r2_global_cod_crystallography` | Crystallography Open Database (COD) 开放晶体结构库 | 数学与基础科学 | Global | 86 (A) | OPEN_DATA, HTML_MONITOR | NONE | https://qiserver.ugr.es/cod/new.html |
| `src_r2_us_harvard_art_api` | 哈佛艺术博物馆开放藏品 API | 历史与文化 | North America | 84 (A) | REST_API | API_KEY_FREE | https://github.com/harvardartmuseums/api-docs |
| `src_r2_global_oecd_tiva` | OECD 贸易增加值 (TiVA) 供应链数据库 | 经济与商业 | Global | 82 (A) | REST_API, OPEN_DATA | NONE | https://data-explorer.oecd.org/?pg=0&bp=true&snb=15&tm=TIVA |
| `src_r2_global_undesa_wpp` | 联合国人口司世界人口展望 (WPP) 与城市化数据门户 | 社会与人口 | Global | 82 (A) | OPEN_DATA, HTML_MONITOR | NONE | https://population.un.org/dataportal/ |
| `src_r2_cn_nlc_guji` | 中国国家图书馆中华古籍资源库 | 历史与文化 | East Asia | 81 (A) | MANUAL_SEARCH | NONE | http://read.nlc.cn/thematDataSearch/toGujiIndex |
| `src_r2_global_carbon_budget` | Global Carbon Budget 全球碳预算开放数据集 | 能源与环境 | Global | 81 (A) | OPEN_DATA | NONE | https://globalcarbonbudget.org/the-data-hub-2026/the-latest-gcb-data-2026/ |
| `src_r2_global_datacite_api` | DataCite 科研数据集 DOI 开放 REST & GraphQL API | 数学与基础科学 | Global | 74 (B) | REST_API, GRAPHQL_API | NONE | https://support.datacite.org/reference/introduction |
| `src_r2_us_urban_edu_api` | Urban Institute 教育数据开放 REST API | 职业与教育 | North America | 73 (B) | REST_API | NONE | https://educationdata.urban.org/documentation/schools.html |
| `src_r2_us_nasa_ads_api` | NASA ADS / SciX 天体物理与空间科学文献 API | 数学与基础科学 | Global | 72 (B) | REST_API | API_KEY_FREE | https://ui.adsabs.harvard.edu/help/api/api-docs.html |
| `src_r2_au_trove_nla_api` | 澳大利亚国家图书馆 Trove 历史档案与报刊 API v3 | 历史与文化 | Oceania | 71 (B) | REST_API, OPEN_DATA | API_KEY_FREE | https://api.trove.nla.gov.au/v3/result |

## 4. P3：发现线索与低优先级监测源（5 个）

| source_id | 名称 | 领域 | 区域 | 评分/等级 | 采集方式 | 认证 | 首选端点 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `src_r2_eu_europepmc_api` | Europe PMC 生物医学开放全文与预印本 REST API | 生命科学与医疗 | Europe | 74 (B) | REST_API | NONE | https://europepmc.org/RestfulWebService |
| `src_r2_af_afdb_aih` | 非洲开发银行 (AfDB) 非洲信息高速公路开放数据 | 经济与商业 | Africa | 73 (B) | OPEN_DATA, HTML_MONITOR | NONE | https://dataportal.opendataforafrica.org/ |
| `src_r2_global_aseanstats` | 东盟统计门户 ASEANstats 贸易与 FDI 数据 | 经济与商业 | Southeast Asia | 73 (B) | OPEN_DATA, HTML_MONITOR | NONE | https://data.aseanstats.org/trade-annually |
| `src_r2_in_ogd_api` | 印度国家开放政府数据平台 (data.gov.in) API | 经济与商业 | South Asia | 73 (B) | REST_API, OPEN_DATA | API_KEY_FREE | https://www.data.gov.in/ |
| `src_r2_latam_cepalstat_api` | 联合国拉美经委会 CEPALSTAT OpenAPI | 社会与人口 | Latin America | 73 (B) | REST_API | NONE | https://api-cepalstat.cepal.org/apispec_1.json |
