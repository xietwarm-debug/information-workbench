# 自动采集可行性研究与接入分级（05_COLLECTION_FEASIBILITY）

**适用平台**：Information Workbench v0.6 | **评估总数**：**251 个**已核验渠道 | **评估日期**：2026-11-29

## 一、六大采集可行性分类汇总

| 分类 | 数量 | 采集优先级 | 工程复杂度 | 典型协议与说明 |
| :--- | :---: | :---: | :---: | :--- |
| **1. 优先接入（免认证 API/RSS/Atom/开放数据）** | **123** | P0（首期） | 低–中 | 零密钥门槛，直接对接 JSON/XML/SDMX/RSS/Atom/CSV 端点（部分需规范 User-Agent） |
| **2. 需要 API 认证（免费 API Key/OAuth2）** | **59** | P1（第二期） | 中 | 统一申请免费开发者密钥（`api.data.gov` 一键通吃多家美联邦接口）并配置令牌桶限流 |
| **3. 需要网页解析或 PDF 抽取** | **63** | P2（专题按需） | 中–高 | AI 厂商 Changelog/Pricing（优先用 `llms.txt`/`.md`）、部委公告栏、PDF 报告文本抽取 |
| **4. 需要人工辅助** | **2** | P3（辅助） | 低（非自动） | 交互式检索表单或无稳定批量导出接口，适合研究时按需检索 |
| **5. 访问受限** | **4** | 暂缓/合规替代 | 极高 | 存在实名登录墙、极严封禁反爬或 DRM 付费壁垒，严禁绕过访问控制 |
| **6. 不建议自动采集** | **4** | 禁止自动抓取 | — | 与第 5 类重合，明确列入自动化采集黑名单，仅保留元信息供人工核查或通过合法替代路径获取 |

> **合规底线声明**：本方案严禁绕过登录墙、付费墙、验证码或网站 `robots.txt`/服务条款明确禁止的采集限制。所有 `DOCS_VERIFIED` 与 `CHANNEL_VERIFIED` 端点均须由开发代理在外网环境中执行受控实测晋升为 `SAMPLE_VALIDATED` 后方可上线。

## 2. 优先接入（免认证 API / RSS / Atom / 开放数据）（123 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_us_cisa_kev` | [CISA KEV 已知被利用漏洞目录](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) | AI与计算技术 | `OPEN_DATA, REST_API` | `NONE` | `DOCS_VERIFIED` | 120 | 无版权限制 |
| `src_us_sec_edgar_api` | [SEC EDGAR 公司法定披露与 XBRL API](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) | 金融与投资 | `REST_API, OPEN_DATA` | `USER_AGENT_REQUIRED` | `DOCS_VERIFIED` | 60 | 必须在 HTTP Header 声明合规联系方式 User-Agent，限流 10 … |
| `src_global_linux_kernel` | [Linux 内核官方发布](https://www.kernel.org/releases.json) | AI与计算技术 | `OPEN_DATA, RSS` | `NONE` | `CHANNEL_VERIFIED` | 360 | 开源公开订阅 |
| `src_global_ripestat_api` | [RIPEstat 全球互联网路由数据 API](https://stat.ripe.net/docs/data-api/api-endpoints/routing-status) | 工程与制造 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 180 | 公开研究与监测使用 |
| `src_us_federal_register_api` | [美国联邦公报 API v1](https://www.federalregister.gov/developers/documentation/api/v1) | 政策与法律 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 120 | 法定正式文本需核对 govinfo.gov PDF |
| `src_us_ofac_sanctions` | [OFAC 金融制裁名单 (SDN XML/CSV)](https://sanctionslist.ofac.treasury.gov/Home/SdnList) | 政策与法律 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 180 | 无版权限制 |
| `src_us_usgs_earthquakes_api` | [USGS 全球实时地震 GeoJSON API](https://earthquake.usgs.gov/fdsnws/event/1/) | 数学与基础科学 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 15 | 无版权限制 |
| `src_us_clinicaltrials_api_v2` | [ClinicalTrials.gov 现代版 REST API v2](https://clinicaltrials.gov/data-api/api) | 生命科学与医疗 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 360 | 遵守合理并发访问 |
| `src_eu_ted_procurement_api` | [欧盟 TED 公共采购 API](https://docs.ted.europa.eu/api/latest/index.html) | 经济与商业 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 360 | 遵循欧盟出版局开放数据复用条款 |
| `src_eu_ecb_sdmx_api` | [ECB Data Portal SDMX API](https://data.ecb.europa.eu/help/api/data) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 360 | 允许开放复用，需注明出处 |
| `src_eu_enisa_euvd` | [ENISA 欧洲漏洞数据库](https://euvd.enisa.europa.eu/search) | AI与计算技术 | `REST_API, HTML_MONITOR` | `NONE` | `DOCS_VERIFIED` | 180 | 遵循欧盟开放数据复用政策 |
| `src_global_mitre_cvelistv5` | [MITRE CVE 漏洞列表 V5](https://www.cve.org/downloads) | AI与计算技术 | `OPEN_DATA, REST_API` | `NONE` | `DOCS_VERIFIED` | 180 | 遵循 CVE 项目使用条款 |
| `src_global_ietf_datatracker_api` | [IETF Datatracker 互联网协议标准 API](https://datatracker.ietf.org/api/) | 工程与制造 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 360 | 只读免认证；建议合理控制并发 |
| `src_jp_boj_timeseries_api` | [日本央行 BOJ 时序数据 API](https://www.stat-search.boj.or.jp/info/nme_aphelp_en.html) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循日本央行条款 |
| `src_us_treasury_fiscal_api` | [美国财政部 Fiscal Data API](https://fiscaldata.treasury.gov/api-documentation/) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 360 | 无版权限制 |
| `src_global_mcp_spec` | [Model Context Protocol (MCP) 规范文档](https://modelcontextprotocol.io/docs/2026-07-28/getting-started/intro) | AI与计算技术 | `HTML_MONITOR, REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 开源协议允许商用 |
| `src_jp_jvn_ipedia_api` | [JVN iPedia 与 MyJVN API](https://jvndb.jvn.jp/ja/feed/) | AI与计算技术 | `REST_API, RSS` | `NONE` | `DOCS_VERIFIED` | 240 | 公开安全情报接口 |
| `src_us_google_gemini_changelog` | [Google Gemini API 发布说明](https://aistudio.google.com/docs/changelog) | AI与计算技术 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 360 | 遵循 Gemini API 附加服务条款 |
| `src_uk_legislation_api` | [英国国家档案馆立法 API (legislation.gov.uk)](https://www.legislation.gov.uk/developer/formats) | 政策与法律 | `ATOM, REST_API` | `NONE` | `DOCS_VERIFIED` | 360 | 遵循英国 OGL v3.0 |
| `src_us_ftc_cases` | [美国联邦贸易委员会案件与程序 (FTC)](https://www.ftc.gov/news-events/stay-connected/ftc-rss-feeds) | 政策与法律 | `RSS, REST_API, HTML_MONITOR` | `NONE` | `DOCS_VERIFIED` | 360 | 无版权限制 |
| `src_eu_eurostat_sdmx_api` | [Eurostat 欧盟统计局 SDMX API](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-detailed-guidelines/api-statistics) | 经济与商业 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循欧盟复用条款 |
| `src_uk_elexon_bmrs_api` | [英国 Elexon Insights Solution (BMRS) 电网 API](https://bmrs.elexon.co.uk/api-documentation/introduction) | 能源与环境 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 180 | 公开开发者自助接入 |
| `src_global_postgresql_releases` | [PostgreSQL 官方发布与 RSS](https://www.postgresql.org/about/newsarchive/) | AI与计算技术 | `RSS, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 开源公开订阅 |
| `src_global_vllm_releases` | [vLLM 推理引擎发布日志](https://github.com/vllm-project/vllm/releases) | AI与计算技术 | `ATOM, REST_API` | `NONE` | `CHANNEL_VERIFIED` | 720 | 遵循 Apache-2.0 许可 |
| `src_us_nhtsa_recalls_api` | [NHTSA 汽车召回与车主投诉 API](https://www.nhtsa.gov/recalls) | 工程与制造 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 360 | 无版权限制 |
| `src_us_nsf_awards_api` | [美国 NSF 科研资助立项 API](https://resources.research.gov/common/webapi/awardapisearch-v1.htm) | 数学与基础科学 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 无版权限制 |
| `src_us_cpsc_recalls_api` | [美国 CPSC 消费品召回 API](https://www.saferproducts.gov/) | 社会与人口 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 360 | 无版权限制 |
| `src_cn_nbs_data` | [国家统计局国家数据发布库与发布日程](https://data.stats.gov.cn/) | 经济与商业 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 引用需注明国家统计局，禁止高频恶意爬取 |
| `src_hk_hkma_openapi` | [香港金管局 Open API](https://apidocs.hkma.gov.hk/apidata/) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循 HKMA Open API 条款 |
| `src_global_w3c_api` | [W3C 技术报告与开放 API](https://www.w3.org/TR/) | AI与计算技术 | `REST_API, HTML_MONITOR` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循 W3C 文档许可 |
| `src_global_woah_wahis` | [WOAH 世界动物卫生信息系统 (WAHIS)](https://www.woah.org/en/what-we-do/animal-health-and-welfare/disease-data-collection/world-animal-health-information-system/) | 农业与食品 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 360 | 公开预警数据 |
| `src_jp_egov_law_api` | [日本 e-Gov 法令 API v2](https://laws.e-gov.go.jp/apitop/) | 政策与法律 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循 e-Gov 利用规约 |
| `src_sg_sso_statutes` | [新加坡法令在线 (Singapore Statutes Online)](https://sso.agc.gov.sg/Browse/Act/Current) | 政策与法律 | `RSS, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | RSS 最多返回 500 条最新立法 |
| `src_uk_cma_cases` | [英国竞争与市场管理局案件库 (UK CMA Cases)](https://www.gov.uk/cma-cases) | 政策与法律 | `ATOM, REST_API` | `NONE` | `CHANNEL_VERIFIED` | 360 | 遵循英国 OGL v3.0 |
| `src_us_scotus_opinions` | [美国最高法院判决意见](https://www.supremecourt.gov/opinions/opinions.aspx) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT, RSS` | `NONE` | `CHANNEL_VERIFIED` | 720 | 无版权限制 |
| `src_us_pubchem_pug_rest` | [PubChem 化学物质与生物活性 PUG REST API](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) | 数学与基础科学 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵守每秒不超过 5 次动态限流规范 |
| `src_eu_ctis_api` | [欧盟临床试验信息系统 (EU CTIS) 公共检索与 API](https://euclinicaltrials.eu/ctis-public/search) | 生命科学与医疗 | `REST_API, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 部分商业机密字段受 CTR 透明度延迟规则遮蔽 |
| `src_hk_censtatd_api` | [香港政府统计处开放数据 API](https://www.censtatd.gov.hk/en/API.html) | 经济与商业 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 引用需注明香港政府统计处 |
| `src_tw_dgbas_stat` | [台湾行政院主计总处总体统计数据库](https://www.stat.gov.tw/cl.aspx?n=3442) | 经济与商业 | `OPEN_DATA, RSS, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 引用需注明主计总处 |
| `src_au_abs_indicator_api` | [澳大利亚 ABS 劳动力指标 API 与 JSA 职业技能档案](https://www.abs.gov.au/statistics/labour/employment-and-unemployment/labour-force-australia/latest-release) | 职业与教育 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 需署名 ABS |
| `src_uk_ons_vacs02_api` | [英国 ONS 分行业职位空缺与劳动力市场数据](https://www.ons.gov.uk/employmentandlabourmarket/peoplenotinwork/unemployment/datasets/vacanciesbyindustryvacs02) | 职业与教育 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循 OGL v3.0 |
| `src_au_aemo_nem_data` | [澳大利亚 AEMO 国家电力市场 (NEMWEB) 数据](https://www.aemo.com.au/energy-systems/electricity/national-electricity-market-nem/data-nem/market-data-nemweb) | 能源与环境 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 360 | 公开下载与研究使用 |
| `src_au_rba_tables` | [澳大利亚央行 RBA 统计数据表与 RSS](https://www.rba.gov.au/updates/rss-feeds.html) | 金融与投资 | `OPEN_DATA, RSS` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 遵循 RBA 免责与版权条款 |
| `src_ca_boc_valet_api` | [加拿大央行 Valet API](https://www.bankofcanada.ca/valet-api-how-to/) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循加拿大央行条款 |
| `src_tw_twse_openapi` | [台湾证交所 OpenAPI](https://openapi.twse.com.tw/) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循台交所开放数据条款 |
| `src_global_k8s_keps_releases` | [Kubernetes KEPs 与版本发布](https://github.com/kubernetes/kubernetes/releases) | AI与计算技术 | `ATOM, REST_API` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 遵循 Apache-2.0 许可 |
| `src_global_python_peps` | [Python 增强提案 (PEPs)](https://peps.python.org/) | AI与计算技术 | `OPEN_DATA, REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 公有领域开放 |
| `src_global_rust_rfcs` | [Rust RFC 提案库](https://github.com/rust-lang/rfcs) | AI与计算技术 | `REST_API, ATOM` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 开源双许可 |
| `src_us_meta_llama_models` | [Meta AI Llama 模型官方仓库](https://github.com/meta-llama/llama-models) | AI与计算技术 | `REST_API, ATOM` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 商业分发受月活用户数等社区许可条款约束 |
| `src_us_xai_release_notes` | [xAI Grok API 发布说明](https://docs.x.ai/developers/release-notes) | AI与计算技术 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 遵循 xAI 开发者条款 |
| `src_jp_jaxa_earth_api` | [JAXA Earth 对地观测卫星 API](https://data.earth.jaxa.jp/api/python/v0.1.6/) | 工程与制造 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 不含高分辨率商用 SAR 影像 |
| `src_global_arxiv_api` | [arXiv 学术预印本 API 与 OAI-PMH](https://info.arxiv.org/help/bulk_data.html) | 数学与基础科学 | `REST_API, ATOM, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 180 | 遵守 3 秒间隔礼貌抓取速率限制 |
| `src_us_nih_reporter_api` | [美国 NIH RePORTER 科研资助 API v2](https://api.reporter.nih.gov/) | 数学与基础科学 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 无版权限制 |
| `src_us_biorxiv_medrxiv_api` | [bioRxiv & medRxiv 生命科学预印本 API](https://api.biorxiv.org/) | 生命科学与医疗 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 360 | 未经同行评议，不得直接作为临床诊疗依据 |
| `src_global_unhcr_refugee_api` | [UNHCR 联合国难民署人口统计 API](https://api.unhcr.org/docs/refugee-statistics.html) | 社会与人口 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 4320 | 公开研究与人道监测使用 |
| `src_us_bls_cpi_release` | [BLS 消费者价格指数 (CPI) 发布与补充数据集](https://www.bls.gov/news.release/cpi.nr0.htm) | 经济与商业 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 无版权限制 |
| `src_ca_statcan_wds_api` | [加拿大统计局 Web Data Service (WDS) API](https://open.canada.ca/data/en/dataset/05c7f8e7-9885-434a-99a2-68d253cb6401) | 职业与教育 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循加拿大开放政府许可 |
| `src_br_bcb_sgs_api` | [巴西央行 BCB SGS 开放数据 API](https://dadosabertos.bcb.gov.br/dataset) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 开放数据公开调用 |
| `src_global_bis_sdmx_api` | [BIS 国际清算银行统计 SDMX API](https://stats.bis.org/api-doc/v2/) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循 BIS 使用条款，需署名 |
| `src_global_imf_sdmx_api` | [IMF 国际货币基金组织数据 API](https://data.imf.org/en/Resource-Pages/IMF-API) | 金融与投资 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 允许非商业及合规研究使用 |
| `src_uk_boe_iadb` | [英国央行统计数据库 (IADB)](https://www.bankofengland.co.uk/boeapps/database/) | 金融与投资 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 遵循英国央行使用条款 |
| `src_cn_cnnvd` | [CNNVD 国家信息安全漏洞库](https://www.cnnvd.org.cn/home/dataDownLoad) | AI与计算技术 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 仅限合规安全研究与内审 |
| `src_cn_deepseek_github` | [DeepSeek GitHub 官方开源矩阵](https://github.com/deepseek-ai) | AI与计算技术 | `REST_API, ATOM` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 按各仓库 LICENSE 文件执行 |
| `src_cn_qwen_code_releases` | [阿里通义 Qwen Code 发布频道](https://github.com/QwenLM/qwen-code/releases) | AI与计算技术 | `ATOM, REST_API` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 遵循仓库开源协议 |
| `src_cn_qwen_github` | [阿里通义千问 GitHub 官方组织](https://github.com/QwenLM) | AI与计算技术 | `REST_API, ATOM` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 部分超大参数模型采用 Qwen 专属许可 |
| `src_global_pytorch_releases` | [PyTorch 官方发布日志](https://github.com/pytorch/pytorch/releases) | AI与计算技术 | `ATOM, REST_API` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 开源协议 |
| `src_us_nhtsa_sgo_ads` | [NHTSA SGO 自动驾驶与智驾事故强制上报数据](https://www.nhtsa.gov/laws-regulations/standing-general-order-crash-reporting) | 工程与制造 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 商业机密（CBI）字段脱敏 |
| `src_eu_ema_medicine_data` | [EMA 药品审批、孤儿药与短缺开放数据表](https://www.ema.europa.eu/en/medicines/download-medicine-data) | 生命科学与医疗 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 仅覆盖集中审批程序药品，不含纯成员国审批仿制药 |
| `src_us_rcsb_pdb_api` | [RCSB PDB 蛋白质三维结构 Data API](https://data.rcsb.org/) | 生命科学与医疗 | `REST_API, GRAPHQL_API` | `NONE` | `DOCS_VERIFIED` | 4320 | 完全开放 CC0 |
| `src_eu_safety_gate_rapex` | [欧盟 Safety Gate (RAPEX) 召回预警](https://ec.europa.eu/safety-gate-alerts/screen/webReport/detail/10000163?lang=en) | 社会与人口 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 不含食品、药品与医疗器械 |
| `src_global_ilo_ilostat_sdmx` | [国际劳工组织 ILOSTAT 全球劳动统计数据库](https://ilostat.ilo.org/data/) | 职业与教育 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 4320 | 区分实测调查与 ILO 模型估算值 |
| `src_global_oecd_employment_sdmx` | [OECD 就业与劳动力市场 SDMX API](https://data-explorer.oecd.org/s/2b0) | 职业与教育 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 4320 | 禁止无过滤条件拉取全库 |
| `src_eu_esma_registers` | [ESMA 欧盟证券市场监管注册库](https://registers.esma.europa.eu/publication/helpApp) | 金融与投资 | `REST_API, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 部分网页检索含验证码，Solr 端点需低频访问 |
| `src_in_rbi_dbie` | [印度央行 DBIE 经济数据库](https://data.rbi.org.in/DBIE/#/dbie/home) | 金融与投资 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 引用需注明印度储备银行 |
| `src_us_fed_fomc_rss` | [美联储理事会数据与 FOMC RSS](https://www.federalreserve.gov/feeds/feeds.htm) | 金融与投资 | `RSS, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 60 | 无版权限制 |
| `src_cn_baidu_paddle_releases` | [百度飞桨 PaddlePaddle Releases](https://github.com/PaddlePaddle/Paddle/releases) | AI与计算技术 | `ATOM, REST_API` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 遵循 Apache-2.0 许可 |
| `src_br_conab_safra` | [巴西 CONAB 粮食作物调查 (Safra)](https://www.gov.br/conab/pt-br/atuacao/informacoes-agropecuarias/safras/safra-de-graos) | 农业与食品 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 公开下载 |
| `src_global_faostat_api` | [FAOSTAT 联合国粮农组织全球农业统计数据库](https://www.fao.org/statistics/en) | 农业与食品 | `REST_API, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 需署名 FAO |
| `src_global_unesco_whc_opendata` | [UNESCO 世界遗产中心开放数据与 RSS/XML](https://data.unesco.org/explore/assets/whc001/) | 历史与文化 | `REST_API, RSS, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 需署名 UNESCO |
| `src_nl_rijksmuseum_api` | [荷兰国家博物馆 Rijksmuseum Data API](https://data.rijksmuseum.nl/docs/search) | 历史与文化 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 新版接口无需 API Key |
| `src_us_metmuseum_api` | [大都会艺术博物馆 (Met) 开放藏品 API](https://github.com/metmuseum/openaccess) | 历史与文化 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 免 Key，建议控制并发在 80 req/s 以下 |
| `src_eu_etsi_portal` | [ETSI 欧洲电信标准与 MEC OpenAPI 门户](https://portal.etsi.org/tb.aspx?tbid=826) | 工程与制造 | `HTML_MONITOR, OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 早期工作组内部草案需 EOL 会员账号 |
| `src_eu_cordis_opendata` | [欧盟 CORDIS 科研项目开放数据](https://cordis.europa.eu/datalab) | 数学与基础科学 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 4320 | 遵循欧盟复用条款 |
| `src_global_uniprot_rest_api` | [UniProt 蛋白质序列与功能 REST API](https://www.uniprot.org/api-documentation/uniprotkb) | 生命科学与医疗 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 开放共享，需署名 |
| `src_eu_esco_api` | [欧盟 ESCO 职业与技能分类 API](https://esco.ec.europa.eu/en/use-esco/download) | 职业与教育 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 2026-09 已公告新版 API 升级过渡期 |
| `src_global_unesco_uis_api` | [UNESCO UIS 全球教育、科学与文化统计 API](https://databrowser.uis.unesco.org/documentation/bulk) | 职业与教育 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 需署名 UNESCO UIS |
| `src_global_tc39_proposals` | [TC39 ECMAScript 提案库](https://github.com/tc39/proposals) | AI与计算技术 | `REST_API, ATOM` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 开源标准仓库 |
| `src_us_loc_json_api` | [美国国会图书馆 JSON/YAML API](https://www.loc.gov/apis/json-and-yaml/) | 历史与文化 | `REST_API, SITEMAP` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵守国会图书馆 API 礼貌限流 |
| `src_ch_cern_opendata_api` | [CERN 欧洲核子研究中心开放数据门户 API](https://opendata.cern.ch/search?type=Dataset) | 数学与基础科学 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 实验原始数据存在数年禁运期后分批公开 |
| `src_uk_ukri_gtr_api` | [英国 UKRI 研究门户 API (GtR)](https://gtr.gtr.ukri.org/resources/about.html) | 数学与基础科学 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵循英国 OGL |
| `src_global_who_gho_odata` | [WHO 全球卫生观察站 (GHO) OData API](https://www.who.int/data/gho/info/gho-odata-api) | 生命科学与医疗 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵循 WHO 数据条款 |
| `src_us_nces_ipeds` | [NCES IPEDS 美国高等教育数据中心](https://nces.ed.gov/ipeds/use-the-data) | 职业与教育 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 无版权限制 |
| `src_global_irena_irenastat` | [IRENA 国际可再生能源署 IRENASTAT 数据库](https://pxweb.irena.org/pxweb/en/IRENASTAT/) | 能源与环境 | `OPEN_DATA, REST_API` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 引用须注明 IRENA |
| `src_us_usgs_minerals` | [USGS 全球关键矿产年度报告 (Mineral Commodity Summaries)](https://pubs.usgs.gov/publication/mcs2026) | 能源与环境 | `OPEN_DATA, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 无版权限制 |
| `src_sa_sama_stats` | [沙特央行 SAMA 统计开放数据门户](http://sama.gov.sa/en-US/Statistics/Pages/MonthlyStatistics.aspx) | 金融与投资 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 公开查阅与下载 |
| `src_za_sarb_stats` | [南非储备银行 SARB 在线统计查询](https://www.resbank.co.za/en/home/what-we-do/statistics/releases/online-statistical-query) | 金融与投资 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 公开查阅 |
| `src_jp_jpcert_alerts` | [日本 JPCERT/CC 安全警报](https://www.jpcert.or.jp/english/at/) | AI与计算技术 | `RSS, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 180 | 公开安全预警 |
| `src_uk_tna_discovery_api` | [英国国家档案馆 Discovery API](https://www.api.gov.uk/tna/discovery/) | 历史与文化 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵循英国国家档案馆 API 条款 |
| `src_jp_jaxa_darts` | [JAXA 宇宙科学数据档案馆 (DARTS)](https://darts.isas.jaxa.jp/app/catalog/) | 工程与制造 | `OPEN_DATA` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 新任务存在 PI 专属保护期 |
| `src_us_nasa_ntrs_openapi` | [NASA NTRS 航空航天技术报告 OpenAPI](https://sti.nasa.gov/harvesting-data-from-ntrs/) | 工程与制造 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 1440 | 不含受 ITAR/EAR 出口管制报告 |
| `src_eu_ema_rss` | [EMA 细分监管栏目 RSS 订阅频道集](https://www.ema.europa.eu/en/news-events/rss-feeds) | 生命科学与医疗 | `RSS` | `NONE` | `CHANNEL_VERIFIED` | 180 | 合规聚合阅读 |
| `src_uk_mhra_dsu_atom` | [英国 MHRA 药品安全更新与召回预警 (Atom)](https://www.gov.uk/drug-device-alerts) | 生命科学与医疗 | `ATOM, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 360 | 遵循英国 OGL v3.0 |
| `src_us_usda_wasde` | [USDA WASDE 全球农产品供需月报](https://www.usda.gov/historical-wasde-report-data-3) | 农业与食品 | `OPEN_DATA, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 无版权限制 |
| `src_au_apnic_labs` | [APNIC Labs 互联网协议测量与统计](https://www.apnic.net/statistics/) | 工程与制造 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 公开研究引用 |
| `src_jp_egov_public_comment` | [日本 e-Gov パブリックコメント](https://public-comment.e-gov.go.jp/pcm/list) | 政策与法律 | `RSS, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 公开订阅 |
| `src_global_fao_ffpi` | [FAO 全球食品价格指数 (FFPI)](https://www.fao.org/worldfoodsituation/foodpricesindex/en/) | 农业与食品 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 需署名 FAO |
| `src_uk_govuk_consultations` | [英国政府公众咨询 (GOV.UK Consultations)](https://www.gov.uk/government/publications?keywords=&publication_filter_option=consultations&topics) | 政策与法律 | `REST_API, ATOM, HTML_MONITOR` | `NONE` | `DOCS_VERIFIED` | 720 | 遵循英国 OGL v3.0 |
| `src_eu_efsa_openfoodtox` | [EFSA OpenFoodTox 与 Open EFSA 风险评估门户](https://www.efsa.europa.eu/en/data-report/chemical-hazards-database-openfoodtox) | 农业与食品 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 公开科研与合规使用 |
| `src_global_wb_pip_api` | [世界银行贫困与不平等平台 (PIP) API](https://pip.worldbank.org/api) | 社会与人口 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 需按版本注明引用 |
| `src_global_mitre_attack` | [MITRE ATT&CK 威胁矩阵](https://github.com/mitre-attack/attack-stix-data) | AI与计算技术 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵循 Apache-2.0 协议 |
| `src_global_wikimedia_pageviews_api` | [Wikimedia REST & Pageviews 公开注意力 API](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html) | 历史与文化 | `REST_API` | `USER_AGENT_REQUIRED` | `DOCS_VERIFIED` | 360 | 必须在 HTTP Header 携带规范 User-Agent |
| `src_eu_edpb_decisions` | [欧洲数据保护委员会指南与裁决 (EDPB)](https://www.edpb.europa.eu/news/interplay-between-the-dsa-and-the-gdpr-edpb-adopts-guidelines_en) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT, RSS` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 公开查阅 |
| `src_global_stackoverflow_survey` | [Stack Overflow 全球开发者年度调查开放数据](https://survey.stackoverflow.co/2026) | 职业与教育 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 遵循 ODbL 1.0 开放数据库许可 |
| `src_global_climate_trace_api` | [Climate TRACE 全球排放追踪 API](https://climatetrace.org/data) | 能源与环境 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 4320 | 开放共享，需署名 |
| `src_global_osv_api` | [OSV.dev 开源漏洞 API](https://google.github.io/osv.dev/api/) | AI与计算技术 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 180 | 开源开放使用 |
| `src_us_cfpb_complaints_api` | [美国 CFPB 消费者金融投诉数据库 API](https://www.consumerfinance.gov/data-research/consumer-complaints/search/) | 社会与人口 | `REST_API, OPEN_DATA` | `NONE` | `DOCS_VERIFIED` | 720 | 投诉内容未逐条核实事实真伪 |
| `src_global_wikidata_sparql` | [Wikidata 开放知识图谱 SPARQL 服务](https://query.wikidata.org/) | 历史与文化 | `REST_API, OPEN_DATA` | `USER_AGENT_REQUIRED` | `DOCS_VERIFIED` | 1440 | 需规范 User-Agent，单次 SPARQL 查询受超时限制 |
| `src_cn_modelscope_docs` | [魔搭社区 ModelScope 官方文档](https://www.modelscope.cn/docs) | AI与计算技术 | `HTML_MONITOR, REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 遵循各托管模型独立许可 |
| `src_global_crossref_api` | [Crossref DOI 元数据 REST API](https://api.crossref.org/) | 数学与基础科学 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 720 | 建议在 User-Agent 附带联系邮箱进入 Polite Pool |
| `src_global_cncf_landscape` | [CNCF 云原生全景图](https://github.com/cncf/landscape) | AI与计算技术 | `OPEN_DATA, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 开源开放使用 |
| `src_global_inspire_hep_api` | [INSPIRE-HEP 高能物理文献 API](https://github.com/inspirehep/rest-api-doc) | 数学与基础科学 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 1440 | 公开开放调用 |
| `src_global_worldbank_indicators_api` | [世界银行全球发展指标 API v2](https://datahelpdesk.worldbank.org/knowledgebase/articles/898599-indicator-api-queries) | 经济与商业 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 4320 | 需署名世界银行 |
| `src_jp_ndl_search_api` | [日本国立国会图书馆 NDL Search API](https://ndlsearch.ndl.go.jp/help/api/specifications) | 历史与文化 | `REST_API` | `NONE` | `DOCS_VERIFIED` | 10080 | 遵守 NDL API 礼貌调用规范 |

## 3. 需要 API 认证（免费 API Key / OAuth2）（59 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_us_eia_api_v2` | [美国 EIA 能源开放数据 API v2](https://www.eia.gov/opendata/) | 能源与环境 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 180 | 需免费注册 API Key |
| `src_kr_fss_dart_api` | [韩国金融监督院 DART OpenAPI](https://opendart.fss.or.kr/intro/main.do) | 金融与投资 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 180 | 需申请免费 API Key，受日配额限制 |
| `src_us_openfda_drug_api` | [openFDA 药品监管与不良事件 REST API](https://open.fda.gov/apis/drug/) | 生命科学与医疗 | `REST_API, OPEN_DATA` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 360 | 严禁直接用于临床医疗决策 |
| `src_eu_entsoe_transparency_api` | [ENTSO-E 欧洲电网透明平台 REST API](https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation) | 能源与环境 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 60 | 需注册免费账号并邮件申请 Security Token |
| `src_global_ghsa_api` | [GitHub 安全公告数据库 API](https://github.com/advisories) | AI与计算技术 | `REST_API, GRAPHQL_API` | `TOKEN_OPTIONAL` | `DOCS_VERIFIED` | 180 | 遵循 GitHub API 速率限制 |
| `src_eu_eurlex_cellar` | [EUR-Lex CELLAR / SPARQL 欧盟法规库](https://op.europa.eu/en/advanced-sparql-query-editor) | 政策与法律 | `REST_API, RSS` | `LOGIN_OPTIONAL` | `DOCS_VERIFIED` | 360 | Webservice 需免费 EU Login 账号 |
| `src_us_regulations_gov_api` | [美国联邦法规草案与公众评论 API v4](https://open.gsa.gov/api/regulationsgov/) | 政策与法律 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 360 | 需免费 api.data.gov Key |
| `src_jp_fsa_edinet_api` | [日本金融厅 EDINET API v2](https://disclosure2.edinet-fsa.go.jp/weee0010.aspx) | 金融与投资 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 180 | 需免费申请 Subscription Key；超过 2 年未用 Key 自动失效 |
| `src_us_nist_nvd_api` | [NIST NVD 漏洞库 API 2.0](https://nvd.nist.gov/developers/vulnerabilities) | AI与计算技术 | `REST_API` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 60 | 无 Key 限流较严，建议申请免费 API Key |
| `src_eu_esa_copernicus_apis` | [ESA 哥白尼空间数据生态系统 API](https://dataspace.copernicus.eu/analyse/apis) | 工程与制造 | `REST_API, OPEN_DATA` | `OAUTH2_FREE` | `DOCS_VERIFIED` | 720 | 免费注册账户受常规处理配额约束 |
| `src_us_congress_api` | [美国国会立法数据 API v3](https://www.loc.gov/apis/additional-apis/congress-dot-gov-api/) | 政策与法律 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 360 | 需免费 api.data.gov Key |
| `src_us_bls_api_v2` | [美国劳工统计局公共数据 API v2](https://www.bls.gov/developers/api_signature_v2.htm) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 遵守日配额限制 |
| `src_uk_companies_house_api` | [UK Companies House 公共企业数据 API](https://developer-specs.company-information.service.gov.uk/companies-house-public-data-api/reference) | 金融与投资 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 180 | HTTP Basic Auth 免费 API Key，遵守速率限制 |
| `src_us_openfda_device_api` | [openFDA 医疗器械召回与 510(k)/PMA 审批 API](https://open.fda.gov/apis/device/enforcement/) | 生命科学与医疗 | `REST_API, OPEN_DATA` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 720 | 不构成临床或法律建议 |
| `src_us_sam_gov_api` | [美国 SAM.gov 联邦采购机会 API](https://open.gsa.gov/api/get-opportunities-public-api/) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 360 | 需免费注册 SAM.gov 账户获取公开 API Key |
| `src_cn_cninfo_filings` | [巨潮资讯网 A 股法定公告平台](https://webapi.cninfo.com.cn/) | 金融与投资 | `REST_API, PDF_DOCUMENT, HTML_MONITOR` | `API_KEY_PAID_OR_FREE_TIER` | `CHANNEL_VERIFIED` | 180 | 公告网页免费查阅；webapi 高级结构化接口需商业授权 |
| `src_sg_mas_apis` | [新加坡金管局 MAS API 目录](https://eservices.mas.gov.sg/apimg-portal/api-catalog) | 金融与投资 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 需在 API Portal 注册应用获取凭证 |
| `src_us_openfda_food_enforcement` | [openFDA 食品召回执法报告 API](https://open.fda.gov/apis/food/enforcement/how-to-use-the-endpoint/) | 农业与食品 | `REST_API` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 720 | 无版权限制 |
| `src_us_faa_drs_ads` | [FAA 动态监管系统适航指令 (DRS)](https://drs.faa.gov/browse/ADFRAWD/doctypeDetails) | 工程与制造 | `REST_API, HTML_MONITOR` | `LOGIN_OPTIONAL` | `CHANNEL_VERIFIED` | 360 | 无版权限制 |
| `src_us_fcc_ecfs_api` | [FCC 电子意见提交系统 API (ECFS)](https://www.fcc.gov/ecfs/browse-popular-proceedings) | 工程与制造 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 需免费 API Key |
| `src_kr_law_openapi` | [韩国国家法令信息中心 Open API](https://open.law.go.kr/LSO/openApi/guideList.do) | 政策与法律 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需向法制处申请免费 OC Key |
| `src_global_zenodo_api` | [Zenodo 开放科研仓储 REST API](https://zenodo.org/api/records/) | 数学与基础科学 | `REST_API, OPEN_DATA` | `TOKEN_OPTIONAL` | `DOCS_VERIFIED` | 1440 | 按单条记录许可协议执行 |
| `src_us_bea_api` | [美国经济分析局经济统计 API](https://apps.bea.gov/api/_pdf/bea_web_service_api_user_guide.pdf) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 遵循 BEA API ToS |
| `src_kr_kosis_openapi` | [韩国 KOSIS 国家统计门户 Open API](https://kosis.kr/openapi/index/index.jsp) | 职业与教育 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需在线申请免费认证 Key（韩文界面为主） |
| `src_eu_copernicus_cds_api` | [Copernicus 气候数据存储 (CDS) API](https://github.com/ecmwf/cdsapi) | 能源与环境 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需免费注册 CDS 账户获取 API Key |
| `src_kr_bok_ecos_api` | [韩国银行 ECOS Open API](https://ecos.bok.or.kr/api/) | 金融与投资 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 需在线申请免费认证 Key |
| `src_uk_fca_register_api` | [UK FCA 金融服务注册库 API](https://register.fca.org.uk/Developer/s/) | 金融与投资 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需免费注册 API Key 与 X-Auth-Email |
| `src_us_usda_nass_quickstats` | [USDA NASS Quick Stats 美国农业统计 API](https://catalog.data.gov/dataset/quick-stats-agricultural-database-api) | 农业与食品 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需免费 API Key，单次限 50,000 条记录 |
| `src_eu_epo_ops_api` | [欧洲专利局 Open Patent Services (OPS)](https://developers.epo.org/) | 政策与法律 | `REST_API` | `OAUTH2_FREE` | `DOCS_VERIFIED` | 1440 | 免费账号受每周 4GB 流量与非商业限额约束 |
| `src_us_uspto_odp_api` | [USPTO 开放数据门户与 PatentsView API](https://data.uspto.gov/support/transition-guide/patentsview) | 政策与法律 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 2026-03 PatentsView 已启动向 USPTO ODP 迁移，需使用 … |
| `src_us_noaa_ncei_cdo_api` | [NOAA NCEI 全球历史气象气候数据 API v2](https://www.ncdc.noaa.gov/cdo-web/) | 数学与基础科学 | `REST_API` | `API_KEY_FREE` | `CHANNEL_VERIFIED` | 1440 | 需免费申请 Token Header |
| `src_jp_estat_lfs_api` | [日本 e-Stat 劳动力调查统计数据库与 API](https://dashboard.e-stat.go.jp/en/static/api) | 职业与教育 | `REST_API, OPEN_DATA` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 1440 | 主站 API 需免费 appId，Dashboard API 免认证 |
| `src_us_bls_jolts` | [美国 BLS JOLTS 职位空缺与劳动力流动数据库](https://www.bls.gov/news.release/jolts.htm) | 职业与教育 | `REST_API, OPEN_DATA` | `API_KEY_OPTIONAL` | `CHANNEL_VERIFIED` | 1440 | 无版权限制 |
| `src_us_onet_api_v2` | [O*NET 职业信息网络 Web 服务与数据库 (v2.0)](https://www.onetcenter.org/database.html) | 职业与教育 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 10080 | 需 HTTP Header X-API-Key |
| `src_us_nrel_dev_api` | [NREL 美国国家可再生能源实验室 API](https://apis.io/providers/national-renewable-energy-laboratory/) | 能源与环境 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 1440 | 需免费 api.data.gov Key |
| `src_us_cftc_cot_api` | [CFTC 交易员持仓报告 (COT) API](https://publicreporting.cftc.gov/Commitments-of-Traders/Legacy-Combined/jun7-fc8e) | 金融与投资 | `REST_API` | `TOKEN_OPTIONAL` | `DOCS_VERIFIED` | 1440 | 无版权限制 |
| `src_us_xai_models` | [xAI Grok 模型与定价页](https://docs.x.ai/developers/models) | AI与计算技术 | `HTML_MONITOR, REST_API` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 1440 | REST 接口查询需 API Key |
| `src_cn_cnipa_patents` | [国家知识产权局公共服务平台与专利公布公告](https://pss-system.cponline.cnipa.gov.cn/) | 政策与法律 | `MANUAL_SEARCH, OPEN_DATA` | `LOGIN_REQUIRED` | `CHANNEL_VERIFIED` | 4320 | 检索下载需注册账号，禁止恶意爬取检索系统 |
| `src_us_census_data_api` | [美国人口普查局数据 API](https://api.census.gov/data.html) | 社会与人口 | `REST_API` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 4320 | 超 500 次/天需申请免费 API Key |
| `src_global_wto_timeseries_api` | [WTO 全球贸易与关税时间序列 API](https://apiportal.wto.org/apis) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 4320 | 需在 WTO API Portal 免费注册获取订阅 Key |
| `src_global_fewsnet_api` | [FEWS NET 饥荒早期预警数据仓库 API](https://help.fews.net/fdw/fews-net-api) | 农业与食品 | `REST_API, OPEN_DATA` | `LOGIN_OPTIONAL` | `DOCS_VERIFIED` | 1440 | 按权限分层开放 |
| `src_us_nara_catalog_api_v2` | [美国国家档案馆 Catalog API v2](http://usnationalarchives.github.io/Catalog-API/) | 历史与文化 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 10080 | 无版权限制 |
| `src_us_smithsonian_openaccess_api` | [Smithsonian 史密森学会开放获取 API](https://apis.io/providers/smithsonian/) | 历史与文化 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 10080 | 需免费 api.data.gov Key |
| `src_jp_jsps_kaken_api` | [日本 JSPS KAKEN 科研费数据库 API](https://kaken.nii.ac.jp/opensearch/) | 数学与基础科学 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 4320 | 需申请免费 AppID |
| `src_global_wipo_patentscope` | [WIPO PATENTSCOPE 国际专利库](https://patentscope.wipo.int/) | 政策与法律 | `MANUAL_SEARCH, REST_API` | `LOGIN_OPTIONAL` | `CHANNEL_VERIFIED` | 4320 | 自动 Web 抓取受反爬限制；批量数据与高级接口收费 |
| `src_global_osf_api` | [OSF 开放科学框架 API v2](https://api.osf.io/v2) | 数学与基础科学 | `REST_API` | `TOKEN_OPTIONAL` | `DOCS_VERIFIED` | 1440 | 遵守 OSF 开发者条款 |
| `src_us_materials_project_api` | [Materials Project 材料科学开放 API](https://api.materialsproject.org/docs) | 数学与基础科学 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 4320 | 免费注册即可获取不限量科研 API Key |
| `src_us_fred_api` | [FRED 宏观经济时间序列 API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 360 | 含版权标记的第三方序列不可商业再分发 |
| `src_global_openaq_api_v3` | [OpenAQ 全球空气质量监测 API v3](https://api.openaq.org/docs) | 能源与环境 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 180 | 需免费注册 X-API-Key |
| `src_global_huggingface_hub_api` | [Hugging Face Hub API](https://huggingface.co/docs/hub/api) | AI与计算技术 | `REST_API` | `TOKEN_OPTIONAL` | `DOCS_VERIFIED` | 360 | 遵循各模型卡片独立协议与 API 限流 |
| `src_us_ncbi_eutilities_api` | [NCBI PubMed E-utilities API](https://www.nlm.nih.gov/dataguide/eutilities/utilities.html) | 生命科学与医疗 | `REST_API` | `API_KEY_OPTIONAL` | `DOCS_VERIFIED` | 360 | 遵守每秒请求限流规范 |
| `src_us_bis_csl_api` | [美国商务部工业与安全局实体清单 / CSL API](https://www.trade.gov/data-visualization/csl-search) | 政策与法律 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 360 | 需免费注册 developer.trade.gov API Key |
| `src_us_courtlistener_api` | [CourtListener 美国判例开放 API v4](https://www.courtlistener.com/help/api/rest/) | 政策与法律 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 需免费 Token 认证 |
| `src_global_openalex_api` | [OpenAlex 开放学术图谱 REST API](https://openalex.org/rest-api) | 数学与基础科学 | `REST_API, OPEN_DATA` | `API_KEY_FREE` | `DOCS_VERIFIED` | 720 | 完全开放 CC0，建议配置 Polite Pool 邮箱或免费 Key |
| `src_global_gbif_api` | [GBIF 全球生物多样性物种观测 API](https://techdocs.gbif.org/en/openapi/v1/occurrence) | 能源与环境 | `REST_API, OPEN_DATA` | `LOGIN_OPTIONAL` | `DOCS_VERIFIED` | 4320 | 禁止爬取网页门户，必须使用官方 API 或 Snapshot |
| `src_eu_europeana_api` | [Europeana 欧洲数字图书馆开放 API](https://www.europeana.eu/en/for-developers) | 历史与文化 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 10080 | 需免费申请 API Key |
| `src_global_ieee_xplore_api` | [IEEE Xplore API（含 IEEE 标准元数据）](https://standards.ieee.org/access-standards/) | 工程与制造 | `REST_API` | `API_KEY_APPROVAL` | `DOCS_VERIFIED` | 1440 | API Key 需人工审核；标准全文需购买或机构订阅 |
| `src_global_un_comtrade_api` | [UN Comtrade 全球商品贸易 API](https://comtrade.un.org/en/api-docs) | 经济与商业 | `REST_API` | `API_KEY_FREE` | `DOCS_VERIFIED` | 4320 | 免费订阅配额有限，批量高频需付费高级账户 |
| `src_global_who_ictrp` | [WHO 国际临床试验注册平台 (ICTRP)](https://trialsearch.who.int) | 生命科学与医疗 | `MANUAL_SEARCH, OPEN_DATA` | `APPROVAL_REQUIRED` | `CHANNEL_VERIFIED` | 4320 | 严禁未授权爬虫抓取检索门户；Web Service 需邮件申请 |

## 4. 需要网页解析或 PDF 抽取（63 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_cn_deepseek_changelog` | [DeepSeek API 变更日志](https://api-docs.deepseek.com/updates/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 360 | 遵循 DeepSeek 开放平台条款 |
| `src_us_openai_changelog` | [OpenAI API 变更日志](https://developers.openai.com/api/docs/changelog) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 360 | 遵循 OpenAI 服务条款与合理访问频率 |
| `src_hk_hkexnews` | [港交所披露易](https://www1.hkexnews.hk/listedco/listconews/index/lci.html?lang=zh) | 金融与投资 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 180 | 无公开官方 REST API，需控制抓取频率 |
| `src_us_anthropic_release_notes` | [Anthropic Claude 平台发布说明](https://platform.claude.com/docs/zh-CN/release-notes/overview) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 360 | 遵循 Anthropic 文档条款 |
| `src_cn_nmpa_cde_ind` | [NMPA CDE 临床试验默示许可与受理品种信息公开栏](https://www.cde.org.cn/main/xxgk/listpage/4b5255eb0a84820cef4ca3e8b6bbe20c) | 生命科学与医疗 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 存在反爬校验，需低频合规采集 |
| `src_fr_mistral_changelog` | [Mistral AI 更新日志与文档](https://docs.mistral.ai/resources/changelogs) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `DOCS_VERIFIED` | 720 | 公开查阅 |
| `src_cn_miit_vehicle_catalog` | [工信部道路机动车辆生产企业及产品公告](https://service.miit-eidc.org.cn/miitxxgk/gonggao/xxgk/index?querylb=qy) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 公开政务信息，低频合规采集 |
| `src_eu_rasff_window` | [欧盟 RASFF 食品饲料快速预警窗口](https://webgate.ec.europa.eu/rasff-window/screen/consumers) | 农业与食品 | `HTML_MONITOR, MANUAL_SEARCH` | `NONE` | `CHANNEL_VERIFIED` | 720 | 公众界面免登录，监管内部功能需 MFA 登录 |
| `src_cn_samr_std_gb` | [全国标准信息公共服务平台 - 国家标准公告与全文公开](https://std.samr.gov.cn/noc/nocGB) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 禁止商业转售全文；部分采标推荐性国标仅提供题录 |
| `src_eu_easa_ads` | [EASA 安全出版物与适航指令工具](https://ad.easa.europa.eu/) | 工程与制造 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 720 | 公开查阅 |
| `src_us_fcc_eas` | [FCC 无线电设备认证系统 (EAS)](https://www.fcc.gov/oet/ea/fccid) | 工程与制造 | `HTML_MONITOR, MANUAL_SEARCH` | `NONE` | `CHANNEL_VERIFIED` | 720 | 厂商可申请 180 天短期保密（STC）推迟照片公开 |
| `src_cn_samr_antitrust` | [市场监管总局经营者集中反垄断公示](https://jyzjz.samr.gov.cn/publicityIndex?sessionid=-731219726) | 政策与法律 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 仅限合规查询与市场研究 |
| `src_eu_ec_competition` | [欧盟竞争案件库 (EC Competition Cases)](https://competition-cases.ec.europa.eu/search?caseInstrument=AT) | 政策与法律 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 遵循欧盟复用条款 |
| `src_eu_sanctions_map` | [欧盟制裁地图 (EU Sanctions Map)](https://www.sanctionsmap.eu/#/main) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 720 | 正式机器可读金融制裁名单需配合 data.europa.eu XML |
| `src_cn_samr_dprc_recalls` | [中国市场监管总局缺陷产品召回中心](https://www.samrdprc.org.cn/xfpzh/) | 社会与人口 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 公开查阅 |
| `src_cn_customs_stats` | [海关总署统计数据查询平台与统计月报](http://stats.customs.gov.cn/) | 经济与商业 | `HTML_MONITOR, MANUAL_SEARCH` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 在线查询存在验证码与会话限流，禁止高频自动化刷取 |
| `src_cn_mara_price200` | [中国农业农村部农产品批发价格200指数](https://scs.moa.gov.cn/jcyj/202611/t20261120_6489637.htm) | 农业与食品 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 公开查阅 |
| `src_cn_gov_policy_lib` | [国务院政策文件库](https://www.gov.cn/zhengce/zhengceku/2019-06/28/content_5404170.htm) | 政策与法律 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 720 | 仅限合规检索引用，低频访问 |
| `src_cn_npc_flk` | [全国人大国家法律法规数据库](https://flk.npc.gov.cn/) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 严禁高频恶意爬取；前端接口无官方公开文档 |
| `src_hk_egazette` | [香港特别行政区政府宪报](https://egazette.gld.gov.hk/zh/search-gazette) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 含个人资料，禁止用于原收集目的以外的商业用途 |
| `src_hk_elegislation` | [香港电子版香港法例](https://www.elegislation.gov.hk/gazette) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 商业再分发需遵守律政司版权声明 |
| `src_cn_chictr` | [中国临床试验注册中心 (ChiCTR)](https://www.chictr.org.cn/searchprojEN.html) | 生命科学与医疗 | `HTML_MONITOR, MANUAL_SEARCH` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 无公开 REST API，低频合规采集 |
| `src_cn_nmpa_cmde` | [NMPA CMDE 医疗器械审评报告与创新器械公示栏](https://www.cmde.org.cn/xwdt/shpbg/index.html) | 生命科学与医疗 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 低频合规采集 |
| `src_cn_aliyun_bailian_cli` | [阿里云百炼 CLI 更新日志](https://help.aliyun.com/zh/model-studio/cli/changelog) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 公开文档参考 |
| `src_us_anthropic_deprecations` | [Anthropic 模型弃用公告页](https://platform.claude.com/docs/en/about-claude/model-deprecations) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 公开查阅 |
| `src_us_nist_ai_rmf` | [NIST AI 风险管理框架](https://www.nist.gov/itl/ai-risk-management-framework/ai-risk-management-framework-resources) | AI与计算技术 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 无版权限制 |
| `src_jp_jacar_archives` | [日本国立公文书馆亚洲历史资料中心 (JACAR)](https://www.jacar.archives.go.jp/aj/search-en) | 历史与文化 | `MANUAL_SEARCH, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 公开查阅 |
| `src_global_3gpp_tta` | [3GPP 移动通信规范 (TTA 伙伴发布通道)](https://3gpp.tta.or.kr/about/specification) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 仅供技术实施与参考 |
| `src_global_itu_t_recs` | [ITU-T 国际电信联盟建议书库](https://www.itu.int/ITU-T/recommendations/search.aspx) | 工程与制造 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 禁止商业转售原始 PDF |
| `src_global_unece_wp29` | [UNECE WP.29 全球车辆法规库](https://unece.org/trans/main/wp29/wp29regs) | 工程与制造 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 公开查阅 |
| `src_cn_state_council_gazette` | [中华人民共和国国务院公报](http://big5.www.gov.cn/gate/big5/www.gov.cn/gongbao/currentissue.htm) | 政策与法律 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 须保持法定文本完整性 |
| `src_jp_pmda_reviews` | [日本 PMDA 获批新药审评报告与清单](https://www.pmda.go.jp/english/review-services/reviews/approved-information/drugs/0001.html) | 生命科学与医疗 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 英文审评报告滞后于日文原版 |
| `src_cn_mofcom_opendata` | [商务部公共服务资源平台开放数据](https://opendata.mofcom.gov.cn/front/data) | 经济与商业 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 部分导出需注册登录 |
| `src_cn_deepseek_pricing` | [DeepSeek API 模型与价格页](https://api-docs.deepseek.com/quick_start/pricing/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 仅供参考 |
| `src_cn_zhipu_pricing` | [智谱 AI BigModel 定价页](https://open.bigmodel.cn/pricing) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 仅供参考 |
| `src_us_anthropic_model_cards` | [Anthropic 模型卡与资源中心](https://platform.claude.com/docs/en/resources/overview) | AI与计算技术 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 4320 | 学术与合规评估用途 |
| `src_us_anthropic_pricing` | [Anthropic Claude API 定价页](https://platform.claude.com/docs/en/about-claude/pricing) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 仅供参考 |
| `src_us_openai_models` | [OpenAI API 模型目录](https://developers.openai.com/api/docs/models) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 仅限合规文档监控与参考 |
| `src_us_openai_pricing` | [OpenAI API 官方定价页](https://developers.openai.com/api/docs/pricing) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 最终费率以控制台账单为准 |
| `src_global_iec_just_published` | [IEC Webstore - Just Published](https://webstore.iec.ch/en/just-published/) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 题录摘要免费监控，标准全文需付费购买 |
| `src_global_imo_gisis` | [国际海事组织 GISIS 全球航运数据库](https://gisis.imo.org/public/default.aspx/) | 工程与制造 | `MANUAL_SEARCH, HTML_MONITOR` | `LOGIN_OPTIONAL` | `CHANNEL_VERIFIED` | 2880 | 部分模块需免费注册公众账号 |
| `src_cn_moj_consultations` | [司法部立法意见征集系统](https://www.moj.gov.cn/lfyjzj/lfjrzjxt/) | 政策与法律 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 仅限合规跟踪与公众建言 |
| `src_cn_mohrss_occupations` | [中华人民共和国职业分类大典及人社统计公报](https://www.mohrss.gov.cn/SYrlzyhshbzb/zwgk/szrs/tjgb/) | 职业与教育 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 10080 | 公开查阅 |
| `src_eu_have_your_say` | [欧盟 Have Your Say 公众咨询平台](https://have-your-say.ec.europa.eu/index_en) | 政策与法律 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 720 | 遵循欧盟复用条款 |
| `src_cn_nsfc_kd` | [国家自然科学基金大数据知识管理服务平台](https://kd.nsfc.cn/) | 数学与基础科学 | `HTML_MONITOR, MANUAL_SEARCH` | `LOGIN_OPTIONAL` | `CHANNEL_VERIFIED` | 10080 | 无公开开放 REST API |
| `src_global_who_don` | [WHO 全球突发疫情通报 (Disease Outbreak News)](https://www.who.int/emergencies/disease-outbreak-news/item) | 生命科学与医疗 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 180 | 公开公共卫生预警 |
| `src_cn_huawei_ascend_cann` | [华为昇腾 CANN 文档与技术博客](https://www.hiascend.com/cann) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 2880 | 部分底层 SDK 下载需华为开发者账号 |
| `src_kr_kisa_krcert` | [韩国 KISA/KrCERT 安全公告](https://www.boho.or.kr/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 360 | 遵循韩国公共数据开放许可 |
| `src_cn_clic_pmi` | [中国物流信息中心 PMI 与物流指数专栏](http://www.clic.org.cn/data_list.html?code=pmi) | 经济与商业 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 合理引用，低频抓取 |
| `src_eu_ai_office` | [欧盟人工智能办公室](https://ai-act-service-desk.ec.europa.eu/en/resources) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 遵循欧盟委员会复用政策 |
| `src_us_openai_safety` | [OpenAI 安全与对齐研究专栏](https://openai.com/safety-alignment/beyond-gmean-squared/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 仅限研究与合规引用 |
| `src_eu_cen_cenelec` | [CEN-CENELEC 欧洲标准检索目录](https://www.cencenelec.eu/resultsearch/?q=standard&p=6&o=) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 题录公开，全文需向成员国标准局购买 |
| `src_pa_panama_canal_advisories` | [巴拿马运河航运通告](https://pancanal.com/en/maritime-services/advisory-to-shipping/) | 工程与制造 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 720 | 公开查阅 |
| `src_af_africacdc_briefs` | [Africa CDC 非洲疾控中心每周疫情简报](https://africacdc.org/news-type/weekly-briefs/) | 生命科学与医疗 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 公开引用 |
| `src_cn_pboc_monetary` | [中国人民银行统计数据与货币政策](http://www.pbc.gov.cn/zhengcehuobisi/125207/125227/125957/2161441/2926066/index.html) | 金融与投资 | `HTML_MONITOR, PDF_DOCUMENT` | `NONE` | `CHANNEL_VERIFIED` | 720 | 反爬严格，需低频合规采集 |
| `src_jp_sakana_blog` | [Sakana AI 研究博客](https://sakana.ai/blog/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 2880 | 公开查阅 |
| `src_us_nist_chips_funding` | [NIST CHIPS for America 半导体研发资助公告](https://www.nist.gov/chips/chips-rd-funding-opportunities) | 工程与制造 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 无版权限制 |
| `src_cn_caict_whitepapers` | [中国信通院权威白皮书发布库](https://www.caict.ac.cn/kxyj/qwfb/bps/202107/P020210709319866413974.pdf) | AI与计算技术 | `PDF_DOCUMENT, HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 4320 | 引用须注明出处 |
| `src_uk_aisi_research` | [英国 AI 安全研究所研究动态](https://www.aisi.gov.uk/blog) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 1440 | 遵循英国 OGL v3.0 协议 |
| `src_uk_deepmind_gemma` | [Google DeepMind Gemma 开源模型页](https://deepmind.google/models/gemma/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 1440 | 商用需遵守 Gemma 特定许可条款 |
| `src_global_opec_momr` | [OPEC 月度石油市场报告 (MOMR)](https://momr.opec.org/pdf-download/) | 能源与环境 | `PDF_DOCUMENT, HTML_MONITOR` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 公开查阅下载，引用须注明 OPEC |
| `src_cn_baidu_qianfan` | [百度智能云千帆大模型平台](https://cloud.baidu.com/product/qianfan.html) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 2880 | 公开查阅 |
| `src_cn_openi_pcl` | [鹏城实验室 OpenI 启智社区](https://openi.pcl.ac.cn/) | AI与计算技术 | `HTML_MONITOR` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 2880 | 遵循各项目开源协议 |

## 5. 需要人工辅助（2 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_cn_spc_case_library` | [最高人民法院·人民法院案例库](https://eastlawlibrary.court.gov.cn/court-digital-library-search/page/case/case.html) | 政策与法律 | `MANUAL_SEARCH` | `NONE` | `CHANNEL_VERIFIED` | 4320 | 禁止未经授权的批量镜像与商业转售 |
| `src_in_ctri` | [印度临床试验注册中心 (CTRI)](https://ctri.nic.in/Clinicaltrials/login.php) | 生命科学与医疗 | `MANUAL_SEARCH` | `NONE` | `OFFICIAL_PAGE_VERIFIED` | 4320 | 无独立公开 API，可通过 WHO ICTRP 间接同步 |

## 6. 访问受限（强登录墙 / 严格反爬 / 付费 DRM）（4 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_cn_ccgp_procurement` | [中国政府采购网采购意向公开与公告检索](https://search.ccgp.gov.cn/) | 经济与商业 | `MANUAL_SEARCH, HTML_MONITOR` | `NONE` | `RESTRICTED` | 1440 | 极严格反爬限流，严禁高频自动化抓取 |
| `src_cn_cnvd` | [CNVD 国家信息安全漏洞共享平台](https://www.cnvd.org.cn/flaw/list) | AI与计算技术 | `HTML_MONITOR` | `LOGIN_REQUIRED` | `RESTRICTED` | 1440 | 反爬严格，完整详情需登录，高危未修复漏洞按合规延迟公开 |
| `src_global_semi_standards` | [SEMI 国际半导体制造标准目录](https://store-us.semi.org/collections/standards/lang-english) | 工程与制造 | `HTML_MONITOR` | `NONE` | `RESTRICTED` | 4320 | 全文受严格 DRM 保护，仅可监控题录更新 |
| `src_cn_wenshu_judgments` | [中国裁判文书网](https://wenshu.court.gov.cn/) | 政策与法律 | `MANUAL_ONLY` | `LOGIN_REQUIRED` | `RESTRICTED` | 10080 | 强制实名登录，极严格反爬，严禁自动化批量抓取 |

## 7. 不建议自动采集（4 个）

| source_id | 名称 | 领域 | 接入方式 | 鉴权 | 核验状态 | 推荐周期(分) | 限制/替代说明 |
| :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| `src_cn_ccgp_procurement` | [中国政府采购网采购意向公开与公告检索](https://search.ccgp.gov.cn/) | 经济与商业 | `MANUAL_SEARCH, HTML_MONITOR` | `NONE` | `RESTRICTED` | 1440 | 极严格反爬限流，严禁高频自动化抓取 |
| `src_cn_cnvd` | [CNVD 国家信息安全漏洞共享平台](https://www.cnvd.org.cn/flaw/list) | AI与计算技术 | `HTML_MONITOR` | `LOGIN_REQUIRED` | `RESTRICTED` | 1440 | 反爬严格，完整详情需登录，高危未修复漏洞按合规延迟公开 |
| `src_global_semi_standards` | [SEMI 国际半导体制造标准目录](https://store-us.semi.org/collections/standards/lang-english) | 工程与制造 | `HTML_MONITOR` | `NONE` | `RESTRICTED` | 4320 | 全文受严格 DRM 保护，仅可监控题录更新 |
| `src_cn_wenshu_judgments` | [中国裁判文书网](https://wenshu.court.gov.cn/) | 政策与法律 | `MANUAL_ONLY` | `LOGIN_REQUIRED` | `RESTRICTED` | 10080 | 强制实名登录，极严格反爬，严禁自动化批量抓取 |
