# 精选核心信息源清单（04_CORE_SOURCES）

**适用平台**：Information Workbench v0.6 | **精选数量**：**45 个**（符合 30–50 默认核心订阅目标） | **更新日期**：2026-11-29

本清单从 251 个已核验渠道级信息源中精选出 45 个作为默认核心订阅（`default_enabled: true`），覆盖全部 12 大知识领域与主要全球经济体，兼顾“法定原始记录、高频物理遥测、先行弱信号与可自动化接入”四重标准。

## 一、45 个核心源快速总览

| # | 领域 | 名称 | 国家/地区 | 评分/等级 | 接入方式 | 建议关注节奏 |
| :---: | :--- | :--- | :---: | :---: | :--- | :--- |
| 01 | AI与计算技术 | [OpenAI API 变更日志](https://developers.openai.com/api/docs/changelog) | US | 90 (S) | `HTML_MONITOR` | 每日 |
| 02 | AI与计算技术 | [Anthropic Claude 平台发布说明](https://platform.claude.com/docs/zh-CN/release-notes/overview) | US | 89 (A) | `HTML_MONITOR` | 每日 |
| 03 | AI与计算技术 | [Google Gemini API 发布说明](https://aistudio.google.com/docs/changelog) | US | 93 (S) | `HTML_MONITOR, OPEN_DATA` | 每日 |
| 04 | AI与计算技术 | [Model Context Protocol (MCP) 规范文档](https://modelcontextprotocol.io/docs/2026-07-28/getting-started/intro) | INT | 93 (S) | `HTML_MONITOR, REST_API` | 每日 |
| 05 | AI与计算技术 | [DeepSeek API 变更日志](https://api-docs.deepseek.com/updates/) | CN | 91 (S) | `HTML_MONITOR` | 每日 |
| 06 | AI与计算技术 | [CISA KEV 已知被利用漏洞目录](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) | US | 96 (S) | `OPEN_DATA, REST_API` | 每日 |
| 07 | AI与计算技术 | [Linux 内核官方发布](https://www.kernel.org/releases.json) | INT | 95 (S) | `OPEN_DATA, RSS` | 每日 |
| 08 | AI与计算技术 | [vLLM 推理引擎发布日志](https://github.com/vllm-project/vllm/releases) | US | 92 (S) | `ATOM, REST_API` | 每日 |
| 09 | 经济与商业 | [国家统计局国家数据发布库与发布日程](https://data.stats.gov.cn/) | CN | 92 (S) | `HTML_MONITOR, OPEN_DATA` | 每日 |
| 10 | 经济与商业 | [FRED 宏观经济时间序列 API](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) | US | 81 (A) | `REST_API` | 每日 |
| 11 | 经济与商业 | [美国劳工统计局公共数据 API v2](https://www.bls.gov/developers/api_signature_v2.htm) | US | 91 (S) | `REST_API` | 每日 |
| 12 | 经济与商业 | [Eurostat 欧盟统计局 SDMX API](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-detailed-guidelines/api-statistics) | EU | 93 (S) | `REST_API, OPEN_DATA` | 每日 |
| 13 | 经济与商业 | [欧盟 TED 公共采购 API](https://docs.ted.europa.eu/api/latest/index.html) | EU | 95 (S) | `REST_API, OPEN_DATA` | 每日 |
| 14 | 金融与投资 | [SEC EDGAR 公司法定披露与 XBRL API](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) | US | 96 (S) | `REST_API, OPEN_DATA` | 每日 |
| 15 | 金融与投资 | [美联储理事会数据与 FOMC RSS](https://www.federalreserve.gov/feeds/feeds.htm) | US | 89 (A) | `RSS, OPEN_DATA` | 每日 |
| 16 | 金融与投资 | [美国财政部 Fiscal Data API](https://fiscaldata.treasury.gov/api-documentation/) | US | 94 (S) | `REST_API` | 每日 |
| 17 | 金融与投资 | [台湾证交所 OpenAPI](https://openapi.twse.com.tw/) | TW | 91 (S) | `REST_API` | 每日 |
| 18 | 金融与投资 | [ECB Data Portal SDMX API](https://data.ecb.europa.eu/help/api/data) | EU | 95 (S) | `REST_API` | 每日 |
| 19 | 金融与投资 | [日本央行 BOJ 时序数据 API](https://www.stat-search.boj.or.jp/info/nme_aphelp_en.html) | JP | 94 (S) | `REST_API` | 每日 |
| 20 | 金融与投资 | [韩国金融监督院 DART OpenAPI](https://opendart.fss.or.kr/intro/main.do) | KR | 94 (S) | `REST_API` | 每日 |
| 21 | 政策与法律 | [司法部立法意见征集系统](https://www.moj.gov.cn/lfyjzj/lfjrzjxt/) | CN | 83 (A) | `HTML_MONITOR` | 每日 |
| 22 | 政策与法律 | [美国联邦公报 API v1](https://www.federalregister.gov/developers/documentation/api/v1) | US | 95 (S) | `REST_API` | 每日 |
| 23 | 政策与法律 | [美国联邦法规草案与公众评论 API v4](https://open.gsa.gov/api/regulationsgov/) | US | 92 (S) | `REST_API` | 每日 |
| 24 | 政策与法律 | [OFAC 金融制裁名单 (SDN XML/CSV)](https://sanctionslist.ofac.treasury.gov/Home/SdnList) | US | 95 (S) | `OPEN_DATA` | 每日 |
| 25 | 政策与法律 | [EUR-Lex CELLAR / SPARQL 欧盟法规库](https://op.europa.eu/en/advanced-sparql-query-editor) | EU | 92 (S) | `REST_API, RSS` | 每日 |
| 26 | 政策与法律 | [欧盟 Have Your Say 公众咨询平台](https://have-your-say.ec.europa.eu/index_en) | EU | 82 (A) | `HTML_MONITOR` | 每日 |
| 27 | 社会与人口 | [美国 CFPB 消费者金融投诉数据库 API](https://www.consumerfinance.gov/data-research/consumer-complaints/search/) | US | 81 (A) | `REST_API, OPEN_DATA` | 每日 |
| 28 | 社会与人口 | [UNHCR 联合国难民署人口统计 API](https://api.unhcr.org/docs/refugee-statistics.html) | INT | 90 (S) | `REST_API` | 每周 |
| 29 | 工程与制造 | [IETF Datatracker 互联网协议标准 API](https://datatracker.ietf.org/api/) | INT | 94 (S) | `REST_API` | 每日 |
| 30 | 工程与制造 | [ESA 哥白尼空间数据生态系统 API](https://dataspace.copernicus.eu/analyse/apis) | EU | 91 (S) | `REST_API, OPEN_DATA` | 每日 |
| 31 | 工程与制造 | [工信部道路机动车辆生产企业及产品公告](https://service.miit-eidc.org.cn/miitxxgk/gonggao/xxgk/index?querylb=qy) | CN | 88 (A) | `HTML_MONITOR` | 每日 |
| 32 | 工程与制造 | [RIPEstat 全球互联网路由数据 API](https://stat.ripe.net/docs/data-api/api-endpoints/routing-status) | NL | 95 (S) | `REST_API` | 每日 |
| 33 | 数学与基础科学 | [arXiv 学术预印本 API 与 OAI-PMH](https://info.arxiv.org/help/bulk_data.html) | US | 90 (S) | `REST_API, ATOM, OPEN_DATA` | 每日 |
| 34 | 数学与基础科学 | [美国 NSF 科研资助立项 API](https://resources.research.gov/common/webapi/awardapisearch-v1.htm) | US | 92 (S) | `REST_API, OPEN_DATA` | 每日 |
| 35 | 数学与基础科学 | [USGS 全球实时地震 GeoJSON API](https://earthquake.usgs.gov/fdsnws/event/1/) | US | 95 (S) | `REST_API` | 每日 |
| 36 | 生命科学与医疗 | [ClinicalTrials.gov 现代版 REST API v2](https://clinicaltrials.gov/data-api/api) | US | 95 (S) | `REST_API, OPEN_DATA` | 每日 |
| 37 | 生命科学与医疗 | [openFDA 药品监管与不良事件 REST API](https://open.fda.gov/apis/drug/) | US | 93 (S) | `REST_API, OPEN_DATA` | 每日 |
| 38 | 生命科学与医疗 | [NMPA CDE 临床试验默示许可与受理品种信息公开栏](https://www.cde.org.cn/main/xxgk/listpage/4b5255eb0a84820cef4ca3e8b6bbe20c) | CN | 89 (A) | `HTML_MONITOR` | 每日 |
| 39 | 生命科学与医疗 | [bioRxiv & medRxiv 生命科学预印本 API](https://api.biorxiv.org/) | US | 90 (S) | `REST_API` | 每日 |
| 40 | 能源与环境 | [ENTSO-E 欧洲电网透明平台 REST API](https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation) | EU | 93 (S) | `REST_API, OPEN_DATA` | 每日 |
| 41 | 能源与环境 | [美国 EIA 能源开放数据 API v2](https://www.eia.gov/opendata/) | US | 94 (S) | `REST_API` | 每日 |
| 42 | 能源与环境 | [Climate TRACE 全球排放追踪 API](https://climatetrace.org/data) | US | 82 (A) | `REST_API, OPEN_DATA` | 每周 |
| 43 | 职业与教育 | [O*NET 职业信息网络 Web 服务与数据库 (v2.0)](https://www.onetcenter.org/database.html) | US | 88 (A) | `REST_API, OPEN_DATA` | 每周 |
| 44 | 农业与食品 | [FEWS NET 饥荒早期预警数据仓库 API](https://help.fews.net/fdw/fews-net-api) | US | 86 (A) | `REST_API, OPEN_DATA` | 每日 |
| 45 | 历史与文化 | [Wikimedia REST & Pageviews 公开注意力 API](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html) | US | 82 (A) | `REST_API` | 每日 |

## 二、逐项深度说明

### AI与计算技术（8 个）

**01. OpenAI API 变更日志**（`src_us_openai_changelog` | OpenAI | US | 90分/S级）
- **官方入口**：[https://developers.openai.com/api/docs/changelog](https://developers.openai.com/api/docs/changelog) | **接口文档**：[https://developers.openai.com/api/docs/mcp](https://developers.openai.com/api/docs/mcp)
- **为什么入选**：第一时间捕获新模型能力、Agent 沙盒计费模式及新 API 范式变化。
- **获取什么**：OpenAI 官方开发者 API 变更日志，实时记录前沿模型上线、Responses/Agents API 接口变动与功能演进，支持后缀 .md 访问。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：指导 AI 应用架构升级与 Prompt Caching 成本优化。；可与 UK AISI Research、Hugging Face Hub API 构成独立交叉验证。
- **可能存在的偏差与局限**：仅披露正向功能增量，较少披露底层降级或故障细节。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**02. Anthropic Claude 平台发布说明**（`src_us_anthropic_release_notes` | Anthropic | US | 89分/A级）
- **官方入口**：[https://platform.claude.com/docs/zh-CN/release-notes/overview](https://platform.claude.com/docs/zh-CN/release-notes/overview) | **接口文档**：[https://platform.claude.com/docs/en/home](https://platform.claude.com/docs/en/home)
- **为什么入选**：追踪前沿编程与推理 Agent 能力演进及 API 规范变更。
- **获取什么**：Anthropic Claude 开发者平台官方发布说明，记录新模型版本、工具调用及平台能力演进。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `OFFICIAL_PAGE_VERIFIED`，商业/情报价值在于：指导基于 Claude 的 Coding Agent 与企业工作流升级。；可与 OpenAI API 变更日志、Google Gemini API 发布说明 构成独立交叉验证。
- **可能存在的偏差与局限**：官方视角，弱化区域限流细节。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**03. Google Gemini API 发布说明**（`src_us_google_gemini_changelog` | Google | US | 93分/S级）
- **官方入口**：[https://aistudio.google.com/docs/changelog](https://aistudio.google.com/docs/changelog) | **接口文档**：[https://aistudio.google.com/docs/cli](https://aistudio.google.com/docs/cli)
- **为什么入选**：第一时间捕获多模态视频/音频原生能力、交互式世界模型与 Managed Agents 进展。
- **获取什么**：Google Gemini API 官方发布日志，提供 llms.txt 索引与官方 MCP 接入，涵盖多模态、世界模型及具身机器人接口更新。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：多模态内容理解与具身智能应用开发窗口。；可与 OpenAI API 变更日志、Anthropic Claude 平台发布说明 构成独立交叉验证。
- **可能存在的偏差与局限**：与 Vertex AI 企业级发布存在轻微时间差。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**04. Model Context Protocol (MCP) 规范文档**（`src_global_mcp_spec` | Model Context Protocol | INT | 93分/S级）
- **官方入口**：[https://modelcontextprotocol.io/docs/2026-07-28/getting-started/intro](https://modelcontextprotocol.io/docs/2026-07-28/getting-started/intro) | **接口文档**：[https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture](https://modelcontextprotocol.io/docs/2026-07-28/learn/architecture)
- **为什么入选**：AI Agent 工具互操作协议演进与企业安全授权标准风向标。
- **获取什么**：AI Agent 工具连接事实标准 MCP 的官方协议规范与参考服务器仓库。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：企业级 MCP Server 生态、权限治理与安全审计赛道。；可与 OpenAI API 变更日志、Google Gemini API 发布说明 构成独立交叉验证。
- **可能存在的偏差与局限**：生态偏开发者工具场景。
- **推荐采集频率与关注节奏**：每 1440 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**05. DeepSeek API 变更日志**（`src_cn_deepseek_changelog` | DeepSeek | CN | 91分/S级）
- **官方入口**：[https://api-docs.deepseek.com/updates/](https://api-docs.deepseek.com/updates/) | **接口文档**：[https://api-docs.deepseek.com/](https://api-docs.deepseek.com/)
- **为什么入选**：中国前沿推理与高性价比模型架构突破及应用层工具开放的一手风向标。
- **获取什么**：DeepSeek 官方 API 更新与新闻日志，记录模型代际升级、内置工具接口与基准评测发布。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：低成本大规模 Agent 部署与开源替代方案评估。；可与 DeepSeek GitHub 官方开源矩阵、Hugging Face Hub API 构成独立交叉验证。
- **可能存在的偏差与局限**：官方自评基准为主。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**06. CISA KEV 已知被利用漏洞目录**（`src_us_cisa_kev` | Cybersecurity and Infrastructure Security Agency (CISA) | US | 96分/S级）
- **官方入口**：[https://www.cisa.gov/known-exploited-vulnerabilities-catalog](https://www.cisa.gov/known-exploited-vulnerabilities-catalog) | **接口文档**：[https://github.com/cisagov/kev-data](https://github.com/cisagov/kev-data)
- **为什么入选**：过滤理论漏洞噪音，直接锁定正在被真实攻击者利用的高危 CVE。
- **获取什么**：美国网络安全与基础设施安全局维护的“已在野外被真实利用”高危漏洞结构化 JSON/Git 目录。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：安全运维最高优先级修复清单与应急响应触发器。；可与 NIST NVD 漏洞库 API 2.0、ENISA 欧洲漏洞数据库 构成独立交叉验证。
- **可能存在的偏差与局限**：受美国联邦机构技术栈与威胁视野影响。
- **推荐采集频率与关注节奏**：每 120 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**07. Linux 内核官方发布**（`src_global_linux_kernel` | The Linux Kernel Organization | INT | 95分/S级）
- **官方入口**：[https://www.kernel.org/releases.json](https://www.kernel.org/releases.json)
- **为什么入选**：提前数月捕捉新一代 CPU/GPU/NPU 硬件设备 ID 驱动合入及 Rust 进内核进展。
- **获取什么**：Linux 内核官方 releases.json 与 kdist.xml 订阅流，记录主线大版本、LTS 与硬件驱动合入。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：服务器硬件路线图验证与数据中心 OS 演进。；可与 Rust RFC 提案库 构成独立交叉验证。
- **可能存在的偏差与局限**：仅反映上游主线状态，企业发行版特性回移存在差异。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**08. vLLM 推理引擎发布日志**（`src_global_vllm_releases` | vLLM Project | US | 92分/S级）
- **官方入口**：[https://github.com/vllm-project/vllm/releases](https://github.com/vllm-project/vllm/releases)
- **为什么入选**：大模型新架构首发适配、KV Cache 优化、多硬件后端兼容与推理成本拐点的核心指标。
- **获取什么**：主流开源大模型推理引擎 vLLM 的官方 GitHub Releases 发布流。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：企业私有推理降本与非 NVIDIA 硬件替代可行性验证。；可与 Hugging Face Hub API、PyTorch 官方发布日志 构成独立交叉验证。
- **可能存在的偏差与局限**：社区迭代极快，PR 列表密度高。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 经济与商业（5 个）

**09. 国家统计局国家数据发布库与发布日程**（`src_cn_nbs_data` | 中华人民共和国国家统计局 (NBS) | CN | 92分/S级）
- **官方入口**：[https://data.stats.gov.cn/](https://data.stats.gov.cn/)
- **为什么入选**：工业分行业利润、社零结构拆分及调查失业率变化可提前反映内需与产能周期拐点。
- **获取什么**：中国国家统计局官方宏观经济进度与年度数据库及统计发布日程表，覆盖 GDP、CPI/PPI、工业利润、社零与就业。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：中国宏观景气度追踪与消费渠道结构评估。；可与 海关总署统计数据查询平台与统计月报、中国物流信息中心 PMI 与物流指数专栏、中国人民银行统计数据与货币政策 构成独立交叉验证。
- **可能存在的偏差与局限**：春节错月导致 1-2 月同比合并波动；部分指标存在历史口径调整。
- **推荐采集频率与关注节奏**：每 1440 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**10. FRED 宏观经济时间序列 API**（`src_us_fred_api` | Federal Reserve Bank of St. Louis | US | 81分/A级）
- **官方入口**：[https://fred.stlouisfed.org/docs/api/fred/series_observations.html](https://fred.stlouisfed.org/docs/api/fred/series_observations.html) | **接口文档**：[https://fred.stlouisfed.org/docs/api/api_key.html](https://fred.stlouisfed.org/docs/api/api_key.html)
- **为什么入选**：一站式追踪初请失业金人数、高收益信用利差、消费者信心与供应链压力指数。
- **获取什么**：圣路易斯联储维护的全球最著名经济时间序列聚合 REST API，覆盖数十万条美国及国际宏观金融序列。
- **相比其他来源的优势**：来源类型为 `INDEX_OR_AGGREGATOR`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：量化宏观与行业景气度建模基础设施。；可与 美国劳工统计局公共数据 API v2、美国经济分析局经济统计 API 构成独立交叉验证。
- **可能存在的偏差与局限**：属官方聚合平台，需标注原始上游机构（BLS/BEA 等）；历史修正会覆盖初值。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

**11. 美国劳工统计局公共数据 API v2**（`src_us_bls_api_v2` | U.S. Bureau of Labor Statistics (BLS) | US | 91分/S级）
- **官方入口**：[https://www.bls.gov/developers/api_signature_v2.htm](https://www.bls.gov/developers/api_signature_v2.htm) | **接口文档**：[https://www.bls.gov/developers/api_signature_v2.htm](https://www.bls.gov/developers/api_signature_v2.htm)
- **为什么入选**：非农薪资增速与细分行业就业揭示工资通胀传导与用工拐点。
- **获取什么**：美国劳工统计局一手 REST API v2，直连非农就业、薪资、CPI、PPI 与 JOLTS 原始时间序列。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：美国劳动力成本与招聘景气度分析。；可与 FRED 宏观经济时间序列 API、美国经济分析局经济统计 API 构成独立交叉验证。
- **可能存在的偏差与局限**：机构调查与家庭调查存在样本差异；年度基准修正幅度可能较大。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

**12. Eurostat 欧盟统计局 SDMX API**（`src_eu_eurostat_sdmx_api` | Eurostat (European Commission) | EU | 93分/S级）
- **官方入口**：[https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-detailed-guidelines/api-statistics](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-detailed-guidelines/api-statistics) | **接口文档**：[https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-getting-started](https://ec.europa.eu/eurostat/web/user-guides/data-browser/api-data-access/api-getting-started)
- **为什么入选**：Comext 细分商品贸易与 Prodcom 工业产量数据精准刻画欧洲制造业空心化或回流趋势。
- **获取什么**：欧盟统计局官方 Statistics JSON 与 SDMX 2.1/3.0 API，覆盖欧元区/欧盟 27 国宏观、贸易（Comext）与工业产出。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：欧洲市场进出口替代与区域消费需求测算。；可与 ECB Data Portal SDMX API、UN Comtrade 全球商品贸易 API 构成独立交叉验证。
- **可能存在的偏差与局限**：成员国上报节奏不一，初值存在修订。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**13. 欧盟 TED 公共采购 API**（`src_eu_ted_procurement_api` | Publications Office of the European Union | EU | 95分/S级）
- **官方入口**：[https://docs.ted.europa.eu/api/latest/index.html](https://docs.ted.europa.eu/api/latest/index.html) | **接口文档**：[https://docs.ted.europa.eu/api/latest/index.html](https://docs.ted.europa.eu/api/latest/index.html)
- **为什么入选**：直接暴露欧盟各国国防、电网、AI 政务云与基建的真实预算与中标价格。
- **获取什么**：欧盟官方公报增刊 TED 公共采购 API，支持匿名检索全欧超阈值政府与公用事业招标中标公告。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：欧洲 B2G 投标商机发现与跨国竞品中标份额追踪。；可与 美国 SAM.gov 联邦采购机会 API、中国政府采购网采购意向公开与公告检索 构成独立交叉验证。
- **可能存在的偏差与局限**：仅覆盖达到欧盟法定金额门槛的公共采购。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 金融与投资（7 个）

**14. SEC EDGAR 公司法定披露与 XBRL API**（`src_us_sec_edgar_api` | U.S. Securities and Exchange Commission (SEC) | US | 96分/S级）
- **官方入口**：[https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data](https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data) | **接口文档**：[https://www.sec.gov/about/developer-resources](https://www.sec.gov/about/developer-resources)
- **为什么入选**：8-K 重大事项、Form 4 内部人交易、Form D 私募融资及 10-K 风险因子变更最早一手披露源。
- **获取什么**：美国证监会 EDGAR 法定披露 REST API（data.sec.gov），提供 10-K/10-Q/8-K/Form 4 及 XBRL 财务事实 JSON。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：上市公司基本面、并购、供应链风险与资本开支核验金标准。；可与 日本金融厅 EDINET API、韩国金融监督院 DART OpenAPI、巨潮资讯网 构成独立交叉验证。
- **可能存在的偏差与局限**：非美发行人 20-F 披露频率较低；不同公司 XBRL 自定义标签口径不完全一致。
- **推荐采集频率与关注节奏**：每 60 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `USER_AGENT_REQUIRED`，费用 `FREE`。

**15. 美联储理事会数据与 FOMC RSS**（`src_us_fed_fomc_rss` | Board of Governors of the Federal Reserve System | US | 89分/A级）
- **官方入口**：[https://www.federalreserve.gov/feeds/feeds.htm](https://www.federalreserve.gov/feeds/feeds.htm) | **接口文档**：[https://www.federalreserve.gov/feeds/feeds.htm](https://www.federalreserve.gov/feeds/feeds.htm)
- **为什么入选**：FOMC 声明措辞微调、理事演讲与 H.4.1 资产负债表变动先于市场二手解读。
- **获取什么**：美联储理事会官方 RSS 订阅中心与数据发布频道，涵盖 FOMC 声明、H.4.1 资产负债表与 H.15 利率。
- **相比其他来源的优势**：来源类型为 `PRIMARY_STATEMENT`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：全球美元流动性与利率周期核心定价锚。；可与 FRED 宏观经济时间序列 API、美国财政部 Fiscal Data API 构成独立交叉验证。
- **可能存在的偏差与局限**：DDP 自定义打包功能已于 2026-07 停用，处于向预格式包过渡期。
- **推荐采集频率与关注节奏**：每 60 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**16. 美国财政部 Fiscal Data API**（`src_us_treasury_fiscal_api` | U.S. Department of the Treasury | US | 94分/S级）
- **官方入口**：[https://fiscaldata.treasury.gov/api-documentation/](https://fiscaldata.treasury.gov/api-documentation/) | **接口文档**：[https://fiscaldata.treasury.gov/api-documentation/](https://fiscaldata.treasury.gov/api-documentation/)
- **为什么入选**：TGA 账户水位与国债发行结构直接映射美元银行体系流动性松紧。
- **获取什么**：美国财政部免认证开放 REST API，提供每日国债余额、TGA 现金账户余额、国债拍卖与月度财政收支（MTS）。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：宏观利率策略与主权债务可持续性追踪。；可与 美联储理事会数据与 FOMC RSS、FRED 宏观经济时间序列 API 构成独立交叉验证。
- **可能存在的偏差与局限**：部分历史表字段名随 v1/v2 存在差异。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**17. 台湾证交所 OpenAPI**（`src_tw_twse_openapi` | Taiwan Stock Exchange Corporation (TWSE) | TW | 91分/S级）
- **官方入口**：[https://openapi.twse.com.tw/](https://openapi.twse.com.tw/) | **接口文档**：[https://openapi.twse.com.tw/](https://openapi.twse.com.tw/)
- **为什么入选**：台股半导体与 AI 服务器代工供应链强制月度营收披露，领先全球科技财报季 1-2 个月。
- **获取什么**：台湾证交所免认证 OpenAPI（含 Swagger 规范），提供上市公司月度营收、法人买卖超与公司治理数据。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：全球 AI 硬件与半导体景气度高频跟踪金矿。；可与 台湾行政院主计总处总体统计数据库、韩国金融监督院 DART OpenAPI 构成独立交叉验证。
- **可能存在的偏差与局限**：仅覆盖 TWSE 上市公司，不含 TPEx 上柜。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**18. ECB Data Portal SDMX API**（`src_eu_ecb_sdmx_api` | European Central Bank (ECB) | EU | 95分/S级）
- **官方入口**：[https://data.ecb.europa.eu/help/api/data](https://data.ecb.europa.eu/help/api/data) | **接口文档**：[https://data.ecb.europa.eu/help/api/overview](https://data.ecb.europa.eu/help/api/overview)
- **为什么入选**：欧元区银行信贷标准调查（BLS）与主权债利差提前反映欧洲金融条件收紧或放松。
- **获取什么**：欧洲央行免认证 SDMX 2.1 REST API，提供欧元区基准利率、€STR、收益率曲线及银行信贷调查（BLS）。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：欧元汇率、欧债与欧洲企业融资环境监测。；可与 Eurostat 欧盟统计局 SDMX API、BIS Statistics SDMX API 构成独立交叉验证。
- **可能存在的偏差与局限**：部分成员国数据存在季度修正。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**19. 日本央行 BOJ 时序数据 API**（`src_jp_boj_timeseries_api` | Bank of Japan (BOJ) | JP | 94分/S级）
- **官方入口**：[https://www.stat-search.boj.or.jp/info/nme_aphelp_en.html](https://www.stat-search.boj.or.jp/info/nme_aphelp_en.html) | **接口文档**：[https://www.stat-search.boj.or.jp/info/api_manual_en.pdf](https://www.stat-search.boj.or.jp/info/api_manual_en.pdf)
- **为什么入选**：短观企业景气调查（Tankan）与日债持仓结构直接反映日元套息交易与日央行政策边界。
- **获取什么**：日本央行免认证时序统计 API，涵盖 20 万+ 序列，含短观调查（Tankan）、国债持仓与国际收支。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：日元汇率、日股宏观周期与跨境套息风险监测。；可与 日本金融厅 EDINET API、日本 e-Stat 劳动力调查统计数据库与 API 构成独立交叉验证。
- **可能存在的偏差与局限**：API 参数依赖序列代码检索。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**20. 韩国金融监督院 DART OpenAPI**（`src_kr_fss_dart_api` | Financial Supervisory Service (FSS Korea) | KR | 94分/S级）
- **官方入口**：[https://opendart.fss.or.kr/intro/main.do](https://opendart.fss.or.kr/intro/main.do) | **接口文档**：[https://engopendart.fss.or.kr/guide/detail.do?apiGrpCd=DE001&apiId=AE00001](https://engopendart.fss.or.kr/guide/detail.do?apiGrpCd=DE001&apiId=AE00001)
- **为什么入选**：覆盖三星电子、SK 海力士、现代汽车与电池供应链巨头季度财报、可转债与大股东质押。
- **获取什么**：韩国金融监督院电子公告系统 Open DART REST API，实时同步全韩国上市公司财报、股权变动与重大事项。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：全球 HBM 存储芯片、动力电池与造船产业链一手财务与订单追踪。；可与 台湾证交所 OpenAPI、日本金融厅 EDINET API v2 构成独立交叉验证。
- **可能存在的偏差与局限**：英文接口覆盖度低于韩文主接口。
- **推荐采集频率与关注节奏**：每 180 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

### 政策与法律（6 个）

**21. 司法部立法意见征集系统**（`src_cn_moj_consultations` | 中华人民共和国司法部 (MOJ) | CN | 83分/A级）
- **官方入口**：[https://www.moj.gov.cn/lfyjzj/lfjrzjxt/](https://www.moj.gov.cn/lfyjzj/lfjrzjxt/)
- **为什么入选**：极高弱信号价值：行政法规与行业规章草案通常领先正式出台 3-12 个月。
- **获取什么**：中国司法部及各部委行政法规与部门规章草案公开征求意见集中发布入口。
- **相比其他来源的优势**：来源类型为 `PRIMARY_STATEMENT`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：企业合规前置改造窗口与政策风险预判。；可与 国务院政策文件库、全国人大国家法律法规数据库 构成独立交叉验证。
- **可能存在的偏差与局限**：不公开公众提交的具体异议全文。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**22. 美国联邦公报 API v1**（`src_us_federal_register_api` | Office of the Federal Register (NARA) & GPO | US | 95分/S级）
- **官方入口**：[https://www.federalregister.gov/developers/documentation/api/v1](https://www.federalregister.gov/developers/documentation/api/v1) | **接口文档**：[https://www.federalregister.gov/developers/documentation/api/v1](https://www.federalregister.gov/developers/documentation/api/v1)
- **为什么入选**：Public Inspection 端点可在正式见报前 24 小时捕获出口管制、关税、FDA/EPA 新规与行政令。
- **获取什么**：美国联邦公报免认证 REST API v1，含提前 1 天预公开的 Public Inspection 端点，覆盖总统行政令、BIS 出口管制及全联邦规则。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：全球合规自动化监控与地缘贸易风险抢跑预警。；可与 美国联邦法规草案与公众评论 API v4、美国国会立法数据 API v3 构成独立交叉验证。
- **可能存在的偏差与局限**：仅含美国联邦行政部门文件，不含国会法案与州法规。
- **推荐采集频率与关注节奏**：每 120 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**23. 美国联邦法规草案与公众评论 API v4**（`src_us_regulations_gov_api` | U.S. General Services Administration (GSA) | US | 92分/S级）
- **官方入口**：[https://open.gsa.gov/api/regulationsgov/](https://open.gsa.gov/api/regulationsgov/) | **接口文档**：[https://open.gsa.gov/api/regulationsgov/](https://open.gsa.gov/api/regulationsgov/)
- **为什么入选**：抓取行业巨头与游说团体对拟议法规（NPRM）的逐条异议评论，预判最终法规妥协方向。
- **获取什么**：美国联邦规则制定案卷（Dockets）与公众/行业异议评论全文 REST API v4。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：监管博弈分析与行业合规成本前瞻。；可与 美国联邦公报 API v1 构成独立交叉验证。
- **可能存在的偏差与局限**：评论经机构审核后公开，部分个人字段隐藏。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

**24. OFAC 金融制裁名单 (SDN XML/CSV)**（`src_us_ofac_sanctions` | U.S. Department of the Treasury - OFAC | US | 95分/S级）
- **官方入口**：[https://sanctionslist.ofac.treasury.gov/Home/SdnList](https://sanctionslist.ofac.treasury.gov/Home/SdnList) | **接口文档**：[https://ofac.treasury.gov/faqs/topic/1641](https://ofac.treasury.gov/faqs/topic/1641)
- **为什么入选**：跨境金融结算、航运油轮与供应链制裁风险的零延迟权威触发源。
- **获取什么**：美国财政部海外资产控制办公室（OFAC）特别指定国民（SDN）与综合制裁名单官方结构化下载服务。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：全球贸易合规筛查基础设施。；可与 美国商务部工业与安全局实体清单 / CSL API、欧盟制裁地图 (EU Sanctions Map) 构成独立交叉验证。
- **可能存在的偏差与局限**：单边美方制裁认定；次级制裁 50% 股权穿透规则需结合股权库判断。
- **推荐采集频率与关注节奏**：每 180 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**25. EUR-Lex CELLAR / SPARQL 欧盟法规库**（`src_eu_eurlex_cellar` | Publications Office of the European Union | EU | 92分/S级）
- **官方入口**：[https://op.europa.eu/en/advanced-sparql-query-editor](https://op.europa.eu/en/advanced-sparql-query-editor) | **接口文档**：[https://eur-lex.europa.eu/content/tools/webservices/DataExtractionUsingWebServices.pdf](https://eur-lex.europa.eu/content/tools/webservices/DataExtractionUsingWebServices.pdf)
- **为什么入选**：欧盟 24 种官方语言法规与数字/绿色监管指令的全量权威溯源通道。
- **获取什么**：欧盟官方公报（OJ）、条例、指令及欧盟法院（CJEU）判例全量语义网仓储与 Web 服务。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：跨国企业欧盟合规自动化底座。；可与 欧盟 Have Your Say 公众咨询平台 构成独立交叉验证。
- **可能存在的偏差与局限**：非英文小语种译本偶有滞后。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `LOGIN_OPTIONAL`，费用 `FREE`。

**26. 欧盟 Have Your Say 公众咨询平台**（`src_eu_have_your_say` | European Commission | EU | 82分/A级）
- **官方入口**：[https://have-your-say.ec.europa.eu/index_en](https://have-your-say.ec.europa.eu/index_en)
- **为什么入选**：比正式立法早 6-18 个月暴露欧盟 AI、云服务、碳边境调节（CBAM）与电池法规动向。
- **获取什么**：欧盟委员会立法前影响评估与公众意见征集官方平台。
- **相比其他来源的优势**：来源类型为 `PRIMARY_STATEMENT`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：出海欧盟企业合规前置预警。；可与 EUR-Lex CELLAR / SPARQL 欧盟法规库 构成独立交叉验证。
- **可能存在的偏差与局限**：公众反馈易受大型行业游说协会主导。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 社会与人口（2 个）

**27. 美国 CFPB 消费者金融投诉数据库 API**（`src_us_cfpb_complaints_api` | Consumer Financial Protection Bureau (CFPB) | US | 81分/A级）
- **官方入口**：[https://www.consumerfinance.gov/data-research/consumer-complaints/search/](https://www.consumerfinance.gov/data-research/consumer-complaints/search/) | **接口文档**：[https://cfpb.github.io/api/ccdb/api.html](https://cfpb.github.io/api/ccdb/api.html)
- **为什么入选**：极高：金融机构违规、新型欺诈激增与底层家庭流动性压力的高频草根预警源。
- **获取什么**：美国消费者金融保护局免认证 REST API，每日更新全美银行、信贷、支付与 BNPL 真实消费者投诉及企业回复。
- **相比其他来源的优势**：来源类型为 `COMMUNITY_SIGNAL`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：识别现有金融产品真实痛点与 FinTech 颠覆切入点。；可与 美国联邦贸易委员会案件与程序 (FTC)、SEC EDGAR 公司法定披露与 XBRL API 构成独立交叉验证。
- **可能存在的偏差与局限**：投诉未经全量事实核实，存在地理与人口统计自选择偏差。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**28. UNHCR 联合国难民署人口统计 API**（`src_global_unhcr_refugee_api` | United Nations High Commissioner for Refugees (UNHCR) | INT | 90分/S级）
- **官方入口**：[https://api.unhcr.org/docs/refugee-statistics.html](https://api.unhcr.org/docs/refugee-statistics.html) | **接口文档**：[https://api.unhcr.org/docs/refugee-statistics.html](https://api.unhcr.org/docs/refugee-statistics.html)
- **为什么入选**：量化地缘冲突、气候灾害对区域人口跨境外溢及欧洲/中东/非洲社会承载力的真实冲击。
- **获取什么**：联合国难民署免认证开放 REST API，追踪全球难民、庇护申请者与境内流离失所者（IDP）年度及半年度数据。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：地缘政治风险评估与跨境人道供应链规划。；可与 FEWS NET 饥荒早期预警数据仓库 API 构成独立交叉验证。
- **可能存在的偏差与局限**：冲突区即时统计受实地安全准入限制。
- **推荐采集频率与关注节奏**：每 4320 分钟（每周（中低频，每 2–7 天轮询））；鉴权 `NONE`，费用 `FREE`。

### 工程与制造（4 个）

**29. IETF Datatracker 互联网协议标准 API**（`src_global_ietf_datatracker_api` | Internet Engineering Task Force (IETF) | INT | 94分/S级）
- **官方入口**：[https://datatracker.ietf.org/api/](https://datatracker.ietf.org/api/) | **接口文档**：[https://datatracker.ietf.org/api/](https://datatracker.ietf.org/api/)
- **为什么入选**：最早捕获后量子密码（PQC）、QUIC/HTTP3、AI Agent 网络认证与路由安全协议草案。
- **获取什么**：互联网工程任务组免认证 REST API，实时追踪 Internet-Draft 草案提交、工作组议程与 RFC 发布。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：云基础设施与网络安全设备商提前布局下一代协议栈。；可与 RIPEstat数据API、W3C 技术报告与开放 API 构成独立交叉验证。
- **可能存在的偏差与局限**：聚焦互联网与传输层协议工程。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**30. ESA 哥白尼空间数据生态系统 API**（`src_eu_esa_copernicus_apis` | European Space Agency (ESA) / European Commission | EU | 91分/S级）
- **官方入口**：[https://dataspace.copernicus.eu/analyse/apis](https://dataspace.copernicus.eu/analyse/apis) | **接口文档**：[https://dataspace.copernicus.eu/analyse/apis](https://dataspace.copernicus.eu/analyse/apis)
- **为什么入选**：对港口拥堵、工业热源、农作物长势与矿山扩张提供独立于官方统计的物理遥感交叉验证。
- **获取什么**：欧盟与欧空局 Sentinel 系列对地观测卫星开放数据 Catalog、openEO 与 S3 API。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：另类数据（Alt-Data）大宗商品与基建监测。；可与 JAXA Earth API、Climate TRACE 全球排放追踪 API 构成独立交叉验证。
- **可能存在的偏差与局限**：光学影像受云层遮挡，需结合 Sentinel-1 SAR 雷达。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `OAUTH2_FREE`，费用 `FREE`。

**31. 工信部道路机动车辆生产企业及产品公告**（`src_cn_miit_vehicle_catalog` | 工业和信息化部装备工业发展中心 | CN | 88分/A级）
- **官方入口**：[https://service.miit-eidc.org.cn/miitxxgk/gonggao/xxgk/index?querylb=qy](https://service.miit-eidc.org.cn/miitxxgk/gonggao/xxgk/index?querylb=qy)
- **为什么入选**：新车申报早于商业上市 3-6 个月，直接暴露三电供应商切换、固态/磷酸锰铁锂电池落地与激光雷达选装。
- **获取什么**：中国工信部按月批次公示的新车准入申报目录，公开电池厂商、电机功率、尺寸与选装传感器配置。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：中国新能源车供应链配套份额与新品节奏核心先导源。；可与 UNECE WP.29 全球车辆法规库 构成独立交叉验证。
- **可能存在的偏差与局限**：仅覆盖中国大陆准入车型，申报选装与最终量产配置偶有差异。
- **推荐采集频率与关注节奏**：每 1440 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**32. RIPEstat 全球互联网路由数据 API**（`src_global_ripestat_api` | RIPE NCC | NL | 95分/S级）
- **官方入口**：[https://stat.ripe.net/docs/data-api/api-endpoints/routing-status](https://stat.ripe.net/docs/data-api/api-endpoints/routing-status) | **接口文档**：[https://stat.ripe.net/docs/02.data-api](https://stat.ripe.net/docs/02.data-api)
- **为什么入选**：物理层实时监测地缘冲突区断网、海底光缆故障、BGP 劫持及云厂商新区域上线。
- **获取什么**：欧洲网络协调中心（RIPE NCC）免认证互联网 BGP 路由、ASN 分配、IPv6 与 RPKI 实时遥测 REST API。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：网络韧性监测与地缘事件独立物理交叉验证。；可与 APNIC Labs 互联网协议测量与统计 构成独立交叉验证。
- **可能存在的偏差与局限**：RIS 采集点在欧洲密度最高，部分非洲/亚太局部可见度相对较弱。
- **推荐采集频率与关注节奏**：每 180 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 数学与基础科学（3 个）

**33. arXiv 学术预印本 API 与 OAI-PMH**（`src_global_arxiv_api` | Cornell University (arXiv) | US | 90分/S级）
- **官方入口**：[https://info.arxiv.org/help/bulk_data.html](https://info.arxiv.org/help/bulk_data.html) | **接口文档**：[https://info.arxiv.org/help/api/user-manual.html](https://info.arxiv.org/help/api/user-manual.html)
- **为什么入选**：数理、AI、量子计算与材料理论突破的最早公开信号，比正式期刊发表早 6-24 个月。
- **获取什么**：全球数学、物理、计算机与定量科学最核心的免认证预印本 Atom API、OAI-PMH 与 S3 批量数据。
- **相比其他来源的优势**：来源类型为 `ORIGINAL_RESEARCH`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：前沿技术路线孵化追踪与顶尖科研团队发现。；可与 OpenAlex 开放学术图谱 REST API、Crossref REST API 构成独立交叉验证。
- **可能存在的偏差与局限**：未经同行评议；生物与临床医学覆盖率远低于数理与计算机。
- **推荐采集频率与关注节奏**：每 180 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**34. 美国 NSF 科研资助立项 API**（`src_us_nsf_awards_api` | U.S. National Science Foundation (NSF) | US | 92分/S级）
- **官方入口**：[https://resources.research.gov/common/webapi/awardapisearch-v1.htm](https://resources.research.gov/common/webapi/awardapisearch-v1.htm) | **接口文档**：[https://resources.research.gov/common/webapi/awardapisearch-v1.htm](https://resources.research.gov/common/webapi/awardapisearch-v1.htm)
- **为什么入选**：科研立项领先论文发表 2-4 年，精准映射量子计算、数学基础与新材料国家资金倾斜。
- **获取什么**：美国国家科学基金会免认证资助立项检索 API 与批量 XML，覆盖数学、物理、AI 与先进材料高校拨款。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：硬科技早期技术孵化源头与高校技术转移标的发现。；可与 欧盟 CORDIS 科研项目开放数据、日本 JSPS KAKEN 科研费数据库、国家自然科学基金大数据知识管理服务平台 构成独立交叉验证。
- **可能存在的偏差与局限**：仅含获批项目，不含未中标申请及涉密国防基础研究。
- **推荐采集频率与关注节奏**：每 1440 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**35. USGS 全球实时地震 GeoJSON API**（`src_us_usgs_earthquakes_api` | U.S. Geological Survey (USGS) | US | 95分/S级）
- **官方入口**：[https://earthquake.usgs.gov/fdsnws/event/1/](https://earthquake.usgs.gov/fdsnws/event/1/) | **接口文档**：[https://earthquake.usgs.gov/fdsnws/event/1/](https://earthquake.usgs.gov/fdsnws/event/1/)
- **为什么入选**：毫秒/分钟级物理世界突发灾害锚点，直接触发台湾/日本半导体晶圆厂与全球铜矿供应链断供预警。
- **获取什么**：美国地质调查局免认证全球地震目录 FDSN GeoJSON API，分钟级发布全球地震震级、震源深度与 PAGER 经济影响评估。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：供应链中断实时应急预警与保险/大宗商品风险定价。；可与 NOAA NCEI 全球历史气象气候数据 API v2 构成独立交叉验证。
- **可能存在的偏差与局限**：美国本土小震探测灵敏度高于全球偏远海域。
- **推荐采集频率与关注节奏**：每 15 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 生命科学与医疗（4 个）

**36. ClinicalTrials.gov 现代版 REST API v2**（`src_us_clinicaltrials_api_v2` | U.S. National Library of Medicine (NLM/NIH) | US | 95分/S级）
- **官方入口**：[https://clinicaltrials.gov/data-api/api](https://clinicaltrials.gov/data-api/api) | **接口文档**：[https://clinicaltrials.gov/data-api/about-api/api-migration](https://clinicaltrials.gov/data-api/about-api/api-migration)
- **为什么入选**：极高：第一时间追踪早期 Phase 1/2 适应症拓展、临床暂停/终止（Terminated/Suspended）及主要终点延期。
- **获取什么**：全球最大临床试验注册与结果披露库免认证 OpenAPI 3.0 REST API v2，工作日每日刷新。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：全球医药研发管线竞争情报、靶点拥挤度与 Biotech 估值核心数据源。；可与 欧盟临床试验信息系统 (EU CTIS) API、WHO 国际临床试验注册平台 (ICTRP)、中国临床试验注册中心 (ChiCTR) 构成独立交叉验证。
- **可能存在的偏差与局限**：以美国及跨国药企为主，结果提交常滞后于主要完成日最长 1 年。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**37. openFDA 药品监管与不良事件 REST API**（`src_us_openfda_drug_api` | U.S. Food and Drug Administration (FDA) | US | 93分/S级）
- **官方入口**：[https://open.fda.gov/apis/drug/](https://open.fda.gov/apis/drug/) | **接口文档**：[https://open.fda.gov/apis/authentication/](https://open.fda.gov/apis/authentication/)
- **为什么入选**：极高：药品短缺清单、黑框警告变更、FAERS 安全性聚集信号与完整回复函（CRL）透明度数据。
- **获取什么**：美国 FDA 开放药品 REST API 与批量 JSON 下载，涵盖 Drugs@FDA 审批、说明书黑框警告、FAERS 不良事件及药品短缺。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：药品供应链短缺替代机会、仿制药竞争与药物警戒 SaaS。；可与 EMA 药品审批、孤儿药与短缺开放数据表、英国 MHRA 药品安全更新与召回预警 (Atom) 构成独立交叉验证。
- **可能存在的偏差与局限**：FAERS 为自发报告系统，存在漏报与重复报告，不可直接推算真实发生率。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_OPTIONAL`，费用 `FREE`。

**38. NMPA CDE 临床试验默示许可与受理品种信息公开栏**（`src_cn_nmpa_cde_ind` | 国家药品监督管理局药品审评中心 (NMPA CDE) | CN | 89分/A级）
- **官方入口**：[https://www.cde.org.cn/main/xxgk/listpage/4b5255eb0a84820cef4ca3e8b6bbe20c](https://www.cde.org.cn/main/xxgk/listpage/4b5255eb0a84820cef4ca3e8b6bbe20c)
- **为什么入选**：中国 1 类创新药 IND 获批与跨国药企中国区同步临床申报的最早官方信号。
- **获取什么**：中国药监局药审中心 60 日临床试验默示许可、新药受理品种及优先审评官方公示专栏。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `CHANNEL_VERIFIED`，商业/情报价值在于：中国生物医药 License-out 标的发掘与 CXO 需求预测。；可与 中国临床试验注册中心 (ChiCTR)、ClinicalTrials.gov 现代版 REST API v2 构成独立交叉验证。
- **可能存在的偏差与局限**：仅覆盖中国境内申报注册药品。
- **推荐采集频率与关注节奏**：每 720 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `NONE`，费用 `FREE`。

**39. bioRxiv & medRxiv 生命科学预印本 API**（`src_us_biorxiv_medrxiv_api` | Cold Spring Harbor Laboratory (CSHL) | US | 90分/S级）
- **官方入口**：[https://api.biorxiv.org/](https://api.biorxiv.org/) | **接口文档**：[https://api.biorxiv.org/pubs/help](https://api.biorxiv.org/pubs/help)
- **为什么入选**：基因编辑、GLP-1 新适应症、合成生物学与流行病早期毒株测序的最快公开科研流。
- **获取什么**：冷泉港实验室免认证生命科学与临床医学预印本 REST API，按日期区间返回每日最新预印本及期刊转正映射。
- **相比其他来源的优势**：来源类型为 `ORIGINAL_RESEARCH`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：生物医药前沿靶点与技术突破超前捕获。；可与 NCBI PubMed E-utilities API、Crossref DOI 元数据 REST API 构成独立交叉验证。
- **可能存在的偏差与局限**：未经同行评议，结论可能被后续证伪或撤稿。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `NONE`，费用 `FREE`。

### 能源与环境（3 个）

**40. ENTSO-E 欧洲电网透明平台 REST API**（`src_eu_entsoe_transparency_api` | European Network of Transmission System Operators for Electricity (ENTSO-E) | EU | 93分/S级）
- **官方入口**：[https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation](https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation) | **接口文档**：[https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation](https://transparencyplatform.zendesk.com/hc/en-us/articles/12784099471764-Reference-Documentation)
- **为什么入选**：极高：高频物理电网负荷、负电价频次与核电非计划停机直接验证欧洲工业开工率与储能套利空间。
- **获取什么**：泛欧洲输电运营商联盟官方 REST API，小时/15分钟级披露欧洲各国发电结构、电网负荷、跨境输电、电价及核电停机。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：欧洲储能、电力交易与高耗能制造选址决策。；可与 英国 Elexon Insights Solution (BMRS) 电网 API、美国 EIA 能源开放数据 API v2 构成独立交叉验证。
- **可能存在的偏差与局限**：部分成员国 TSO 实时上报偶有延迟或事后修正。
- **推荐采集频率与关注节奏**：每 60 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

**41. 美国 EIA 能源开放数据 API v2**（`src_us_eia_api_v2` | U.S. Energy Information Administration (EIA) | US | 94分/S级）
- **官方入口**：[https://www.eia.gov/opendata/](https://www.eia.gov/opendata/) | **接口文档**：[https://www.eia.gov/opendata/](https://www.eia.gov/opendata/)
- **为什么入选**：全美数据中心集群所在平衡区（PJM/ERCOT）用电负荷激增与每周油气库存是全球能源定价锚。
- **获取什么**：美国能源信息署 REST API v2，提供全美小时级电网调度、每周原油/天然气库存、炼厂开工率及国际能源平衡表。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：AI 算力电力瓶颈监测、大宗能源供需研判。；可与 OPEC 月度石油市场报告 (MOMR)、NREL 美国国家可再生能源实验室 API 构成独立交叉验证。
- **可能存在的偏差与局限**：周度油气库存初值存在后续月报修订。
- **推荐采集频率与关注节奏**：每 180 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

**42. Climate TRACE 全球排放追踪 API**（`src_global_climate_trace_api` | Climate TRACE Coalition | US | 82分/A级）
- **官方入口**：[https://climatetrace.org/data](https://climatetrace.org/data) | **接口文档**：[https://api.climatetrace.org/](https://api.climatetrace.org/)
- **为什么入选**：独立于各国政府与企业自报的卫星物理级排放数据，可核验钢铁、水泥、油气设施真实开工率与“漂绿”行为。
- **获取什么**：基于卫星遥感与 AI 的全球独立温室气体与污染物设施级排放开放 REST API，按月更新。
- **相比其他来源的优势**：来源类型为 `INDEPENDENT_ANALYSIS`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：欧盟碳边境税（CBAM）供应链核查与工业产能独立验证。；可与 ESA 哥白尼空间数据生态系统 API、美国 EIA 能源开放数据 API v2 构成独立交叉验证。
- **可能存在的偏差与局限**：依赖遥感模型反演，部分行业存在估算不确定性区间。
- **推荐采集频率与关注节奏**：每 4320 分钟（每周（中低频，每 2–7 天轮询））；鉴权 `NONE`，费用 `FREE`。

### 职业与教育（1 个）

**43. O*NET 职业信息网络 Web 服务与数据库 (v2.0)**（`src_us_onet_api_v2` | U.S. Department of Labor (National Center for O*NET Development) | US | 88分/A级）
- **官方入口**：[https://www.onetcenter.org/database.html](https://www.onetcenter.org/database.html) | **接口文档**：[https://services.onetcenter.org/reference/](https://services.onetcenter.org/reference/)
- **为什么入选**：捕捉 AI 时代各职业任务暴露度、Hot Technologies 迁移及岗位技能重构信号。
- **获取什么**：美国劳工部职业技能标准数据库 REST API v2.0，提供 Hot Technologies、任务分解与 SOC/ESCO 映射。
- **相比其他来源的优势**：来源类型为 `PRIMARY_RECORD`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：HRTech 技能图谱、职业培训与 AI 替代评估核心标准。；可与 欧盟 ESCO 职业与技能分类 API、美国 BLS JOLTS 职位空缺与劳动力流动数据库 构成独立交叉验证。
- **可能存在的偏差与局限**：以美国 SOC 职业体系为核心，新兴岗位更新略滞后于招聘广告。
- **推荐采集频率与关注节奏**：每 10080 分钟（每周（中低频，每 2–7 天轮询））；鉴权 `API_KEY_FREE`，费用 `FREE`。

### 农业与食品（1 个）

**44. FEWS NET 饥荒早期预警数据仓库 API**（`src_global_fewsnet_api` | Famine Early Warning Systems Network (FEWS NET) | US | 86分/A级）
- **官方入口**：[https://help.fews.net/fdw/fews-net-api](https://help.fews.net/fdw/fews-net-api) | **接口文档**：[https://help.fews.net/fdw/fews-net-api](https://help.fews.net/fdw/fews-net-api)
- **为什么入选**：提前 3-8 个月预警非洲、中东与中美洲因干旱、冲突引发的粮食危机与社会动荡。
- **获取什么**：全球最权威的粮食安全与饥荒早期预警系统数据仓库 REST API，覆盖非洲、中东、拉美 2200 万+ 作物、市场粮价与 IPC 粮食危机分级数据点。
- **相比其他来源的优势**：来源类型为 `ORIGINAL_RESEARCH`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：新兴市场地缘风险预警与人道物资供应链准备。；可与 UNHCR 联合国难民署人口统计 API、Copernicus 气候数据存储 (CDS) API 构成独立交叉验证。
- **可能存在的偏差与局限**：聚焦粮食不安全高风险发展中国家。
- **推荐采集频率与关注节奏**：每 1440 分钟（每日（日度检查，每 12–24 小时轮询））；鉴权 `LOGIN_OPTIONAL`，费用 `FREE`。

### 历史与文化（1 个）

**45. Wikimedia REST & Pageviews 公开注意力 API**（`src_global_wikimedia_pageviews_api` | Wikimedia Foundation | US | 82分/A级）
- **官方入口**：[https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html) | **接口文档**：[https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html](https://doc.wikimedia.org/generated-data-platform/aqs/analytics-api/documentation/getting-started.html)
- **为什么入选**：无算法推荐扭曲的全球多语种公众主动知识检索注意力脉冲，可识别突发文化/人物/疾病/技术事件扩散。
- **获取什么**：维基媒体基金会免认证全球多语种维基百科词条日/小时级浏览量（Pageviews）与编辑活跃度 REST API。
- **相比其他来源的优势**：来源类型为 `COMMUNITY_SIGNAL`，核验状态 `DOCS_VERIFIED`，商业/情报价值在于：跨语言社会关注度量化与情绪去偏置基线。；可与 Wikidata 开放知识图谱 SPARQL 服务 构成独立交叉验证。
- **可能存在的偏差与局限**：易受突发新闻、影视上映及自动化爬虫流量影响（需过滤 bot 流量参数）。
- **推荐采集频率与关注节奏**：每 360 分钟（每日（高频，每 15 分钟–6 小时轮询））；鉴权 `USER_AGENT_REQUIRED`，费用 `FREE`。
