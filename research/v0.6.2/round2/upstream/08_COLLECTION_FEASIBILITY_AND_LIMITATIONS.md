# 第二轮自动采集可行性、许可限制与实测边界报告

**核验诚实性声明**：本轮调研环境禁用沙箱外网出站连接，因此**全部 107 个新增来源均尚未执行实网 HTTP 探活与样本抓取（`SAMPLE_VALIDATED = 0`）**。所有端点、认证方式、数据许可与限制均来自 2026-11-29 公开官方文档与页面检索结果，具体实网连通性测试由后续开发代理执行。

## 1. 采集可行性分层统计

| 采集分层 | 数量 | 占比 | 接入特征 |
|---|---:|---:|---|
| 免认证程序化接口（REST/GraphQL/Atom/RSS/OpenData） | **72** | 67.3% | 无需密钥即可拉取 JSON/XML/CSV/Atom，优先接入 |
| 需认证程序化接口（免费 API Key / 登录） | **15** | 14.0% | 官方文档明确，需在工程侧注册免费凭据或 Token |
| 纯网页差分 / PDF 解析 / 人工辅助 | **20** | 18.7% | 无公开标准 API，需轻量级 HTML/PDF 抓取器或低频专题核查 |
| **合计** | **107** | **100.0%** | 其中提供明确官方文档 URL 共 **48** 条 |

## 2. 需认证或免费 API Key 来源清单（15 条）

| source_id | 名称 | 认证要求 | 费用 | 文档/申请入口 | 使用限制 |
| --- | --- | --- | --- | --- | --- |
| `src_r2_us_cloudflare_radar_api` | Cloudflare Radar 全球互联网流量与 AI 推理 API | API_KEY_FREE | FREE | https://developers.cloudflare.com/radar/ | 需免费 Cloudflare 账号生成只读 API Token |
| `src_r2_id_bps_webapi` | 印尼中央统计局 (BPS) 官方 WebAPI | API_KEY_FREE | FREE | https://webapi.bps.go.id/documentation/ | 需在线免费注册获取 App ID |
| `src_r2_th_bot_api` | 泰国央行 (BOT) 开发者开放 API 门户 | API_KEY_FREE | FREE | https://portal.api.bot.or.th/manual | 需免费注册开发者账户申请 API Key |
| `src_r2_in_ogd_api` | 印度国家开放政府数据平台 (data.gov.in) API | API_KEY_FREE | FREE | https://otwarteapi.pl/en/data-gov-in | 需免费注册获取 API Key，单次分页拉取 |
| `src_r2_mx_inegi_api` | 墨西哥国家统计局 (INEGI) 指标库与 DENUE 企业名录 API | API_KEY_FREE | FREE | https://en.www.inegi.org.mx/servicios/api_indicadores.html | 需在线免费申请 Token |
| `src_r2_mx_banxico_sie_api` | 墨西哥央行 (Banxico) SIE REST API | API_KEY_FREE | FREE | https://www.banxico.org.mx/SieAPIRest/service/v1/doc/ejemplos | 需在线免费申请 Query Token |
| `src_r2_cl_bcch_bde_api` | 智利央行 (BCCh) 统计数据库 BDE API | LOGIN_REQUIRED | FREE | https://si3.bcentral.cl/Siete/en/Siete/API?respuesta= | 需免费注册 BDE 账户启用 API 凭证 |
| `src_r2_tr_cbrt_evds3` | 土耳其央行 (CBRT) EVDS3 电子数据分发系统 | API_KEY_FREE | FREE | https://evds3.tcmb.gov.tr/ | API 调用需免费注册 EVDS3 账户获取密钥 |
| `src_r2_us_usitc_dataweb_api` | 美国国际贸易委员会 USITC DataWeb 贸易关税 API | API_KEY_FREE | FREE | https://www.usitc.gov/sites/default/files/applications/dataweb/api/dataweb_query_api.html | 需免费注册 DataWeb 账户生成 API Token |
| `src_r2_global_gfw_api` | Global Forest Watch 全球森林砍伐卫星预警 API | API_KEY_FREE | FREE | https://data-api.globalforestwatch.org/ | 需免费申请 x-api-key |
| `src_r2_us_usda_fas_psd` | USDA FAS PSD Online 全球农产品产销存数据库 | API_KEY_FREE | FREE | https://apps.fas.usda.gov/psdonline/ | 无版权限制 |
| `src_r2_us_fbi_cde_api` | 美国 FBI 犯罪数据浏览器 (CDE) REST API | API_KEY_FREE | FREE | https://cde.ucr.cjis.gov/LATEST/webapp/#/pages/docApi | 需免费 api.data.gov Key |
| `src_r2_us_nasa_ads_api` | NASA ADS / SciX 天体物理与空间科学文献 API | API_KEY_FREE | FREE | https://ui.adsabs.harvard.edu/help/api/api-docs.html | 需免费注册 ADS/SciX 账户获取 Bearer Token |
| `src_r2_au_trove_nla_api` | 澳大利亚国家图书馆 Trove 历史档案与报刊 API v3 | API_KEY_FREE | FREE | https://trove.nla.gov.au/about/create-something/using-api | 需申请免费 API Key；商业用途需另签数据共享协议 |
| `src_r2_us_harvard_art_api` | 哈佛艺术博物馆开放藏品 API | API_KEY_FREE | FREE | https://github.com/harvardartmuseums/api-docs | 需免费申请 API Key |

## 3. 纯网页/PDF 监测或人工检索来源清单（20 条）

| source_id | 名称 | 采集方式 | 发布渠道 URL | 已知采集障碍与局限 |
| --- | --- | --- | --- | --- |
| `src_r2_us_nvidia_cuda_rn` | NVIDIA CUDA Toolkit 官方发布说明 | HTML_MONITOR | https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html | 无原生 RSS，需 HTML 差分监控 |
| `src_r2_tw_tsmc_press` | 台积电 TSMC 官方新闻中心与技术发布 | HTML_MONITOR | https://pr.tsmc.com/english | 无公开 REST API |
| `src_r2_nl_asml_investor_news` | ASML 投资者新闻与光刻技术公告 | HTML_MONITOR | https://investor.asml.com/news/press-releases-and-announcements | 无公开 JSON API |
| `src_r2_us_azure_updates` | Microsoft Azure 服务更新门户 | HTML_MONITOR | https://azure.microsoft.com/en-us/updates | 历史 RSS 端点（azurecomcdn）近年多次出现无响应，需开发代理实测替代 JSON 接口 |
| `src_r2_us_metr_evals` | METR 前沿 AI Agent 自主能力独立评测 | HTML_MONITOR | https://metr.org/research/ | 更新频率较低 |
| `src_r2_global_ocp_contributions` | Open Compute Project (OCP) 数据中心开放硬件规范库 | HTML_MONITOR, PDF_DOCUMENT | https://www.opencompute.org/contributions/ | PDF 规范文档为主，无 REST API |
| `src_r2_de_ifr_world_robotics` | IFR 国际机器人联合会全球机器人统计发布 | HTML_MONITOR | https://ifr.org/ifr-press-releases | 年度低频发布，无 REST API |
| `src_r2_us_faa_uas_data` | FAA 无人机系统 (UAS) 监管与运营调查 | HTML_MONITOR, PDF_DOCUMENT | https://www.faa.gov/uas/drone-survey | 无专门 JSON API |
| `src_r2_eu_easa_drones` | EASA 欧盟无人机与城市空中交通监管门户 | HTML_MONITOR | https://www.easa.europa.eu/en/domains/drones-air-mobility/drones-evtol-designs/drones-eu-operations | 无 RSS/API |
| `src_r2_global_astm_standards` | ASTM International 工业材料与增材制造标准目录 | HTML_MONITOR | https://www.astm.org/standards-and-solutions/standards-publications | 无公开免费 REST API |
| `src_r2_vn_nso_stats` | 越南国家统计局 (NSO/原 GSO) 统计数据与统计年鉴 | HTML_MONITOR, PDF_DOCUMENT | https://www.nso.gov.vn/so-lieu-thong-ke/ | 无公开标准 REST API，以越南语优先更新 |
| `src_r2_vn_vnsw_customs` | 越南国家单一窗口与海关进出口月度统计 | HTML_MONITOR | https://asemconnectvietnam.gov.vn/default.aspx?ZID1=13&ID1=2&ID8=152426 | 无公开 REST API |
| `src_r2_vn_moit_vntr` | 越南工贸部国家贸易资料库 (VNTR) | HTML_MONITOR | https://vntr.moit.gov.vn/ | 无公开 API |
| `src_r2_vn_vbpl_laws` | 越南司法部国家法律法规数据库 (VBPL) | MANUAL_SEARCH, HTML_MONITOR | https://vbpl.vn/en/van-ban/chi-tiet/decree-5-cp--vbpqta_2703 | 存在 reCAPTCHA 反爬，无 API |
| `src_r2_vn_sbv_stats` | 越南国家银行 (SBV) 金融统计与利率发布 | HTML_MONITOR | https://sbv.gov.vn/webcenter/portal/en/home/sbv/statistic/ctte | 无公开 API，Oracle WebCenter 门户解析较繁琐 |
| `src_r2_th_nso_stats` | 泰国国家统计局 (NSO) 核心统计指标 | HTML_MONITOR, PDF_DOCUMENT | https://www.nso.go.th/nsoweb/nso/statistics_and_indicators?set_lang=en | 无公开标准 REST API |
| `src_r2_cl_cochilco_lithium` | 智利国家铜业委员会 (Cochilco) 铜锂市场报告 | HTML_MONITOR, PDF_DOCUMENT | https://www.cochilco.cl/web/litio/ | PDF 报告为主，无 REST API |
| `src_r2_ar_indec_stats` | 阿根廷国家统计局 (INDEC) 外贸与通胀技术报告 | HTML_MONITOR, PDF_DOCUMENT | https://www.indec.gob.ar/indec/web/Institucional-Indec-LastestIndicators | 以西语 PDF/Excel 为主 |
| `src_r2_jp_occto_power` | 日本电力广域运营推进机关 (OCCTO) 供需与电网规划 | HTML_MONITOR, PDF_DOCUMENT | https://www.occto.or.jp/en/information_disclosure/outlook_of_electricity_supply-demand/ | 无公开英文 REST API |
| `src_r2_cn_nlc_guji` | 中国国家图书馆中华古籍资源库 | MANUAL_SEARCH | http://read.nlc.cn/thematDataSearch/toGujiIndex | 仅适合专题人工检索核验 |

## 4. 已知 2026 年接口变更与高风险采集障碍

1. **Azure Updates RSS 失效风险 (`src_r2_us_azure_updates`)**：公开检索显示旧版 `azurecomcdn.azureedge.net/en-us/updates/feed/` 在 2026 年存在不可达/停更报告；本轮已将主渠道指向 `https://azure.microsoft.com/en-us/updates`，开发代理需优先探测其前端 JSON/API 负载而非硬编码旧 RSS。
2. **越南统计局域名迁移 (`src_r2_vn_nso_stats`)**：原 `gso.gov.vn` 已迁移至 `nso.gov.vn`，旧脚本需彻底切换至新域名并处理越南语 UTF-8 编码与 Excel/PDF 附件解析。
3. **土耳其央行接口升级 (`src_r2_tr_cbrt_evds3`)**：EVDS2 已迭代为 **EVDS3**，认证头与参数名较旧版有变化，必须按 `evds3.tcmb.gov.tr` 最新文档对接。
4. **GitHub Releases Atom 限流**：本轮包含约 20 个底层 AI/机器人开源项目（CUDA/ROCm/llama.cpp/SGLang/ROS 2/PX4/Autoware 等），虽然 `.atom` 订阅免认证，但高并发集中拉取可能触发 GitHub 匿名速率限制；建议优先复用带 `GITHUB_TOKEN` 的 GitHub REST Releases API（5,000 req/h）或错峰抓取 `.atom`。
5. **SDMX / 电力网格数据体积大**：OECD TiVA、UNCTADstat、CAISO OASIS、日本 OCCTO、印度 NPP 返回体可能为大型 CSV/ZIP/SDMX-JSON，必须按维度过滤参数（如特定指标/年份/区域）并启用流式解析与本地断点续传。

## 5. 数据许可与合规红线

- **严禁绕过登录墙与反爬**：对 `LOGIN_REQUIRED`（如 `src_r2_us_usitc_dataweb` 需免费账号登录下载/申请令牌）与存在明确 `usage_restrictions` 的政府门户，必须遵守 `robots.txt`、请求频率上限及 User-Agent 声明。
- **署名与非商用边界**：部分学术与文化机构（如 Harvard Art Museums API、NLA Trove v3、IEA 公开摘要、IFR 公开摘录）要求署名（CC-BY）或限制大规模商业再分发；聚合入库时必须保留 `license`、`original_reference_url` 与版权归属字段。
- **尚未实测清单范围**：本轮 `02_NEW_SOURCE_REGISTRY.json` 中全部 107 条记录（72 条 `CHANNEL_VERIFIED`、29 条 `DOCS_VERIFIED`、6 条 `OFFICIAL_PAGE_VERIFIED`）均处于待实测状态，需开发代理按 `09_IMPLEMENTATION_HANDOFF.md` 验收流执行状态跃迁。
