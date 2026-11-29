# 06 · 核心订阅目录与分批准入（Stage F）

> 生成脚本：`research/v0.6.1/build_core_catalog.py` + `enable_batch.py`
> 输入：`research/v0.6.1/fusion/out/merged_registry_with_probes.json`（390 条，含 Stage C 真实探测结果）
> 输出：`records/core_catalog.json`、`records/core_catalog.csv`、`records/admission_batches.json`、`records/admission_review.csv`

## 0. 结论：默认全部关闭，按证据分批开门

1. **导入 ≠ 启用**。390 条来源导入后一律 `enabled=0`（本次修掉了 v0.6 遗留的`enabled` 服务端默认值 1 的问题：实测导入后 390/390 全是 enabled=1，已通过 `import_service` 显式置 `enabled=False` + `--reset` 修正为 0）。
2. **核心候选 50 个**（Tier1 10 + Tier2 40），全部满足：`status=verified`（有程序化 L4 证据）+ `publisher_role=primary` + 端点是结构化通道或带日期的栏目页 + 非索引/聚合站 + 免认证。
3. **首批只启用 10 个**（Tier1），跑通全链路后再放 Tier2；`enable_batch.py --batch core_tier2` 才动第二批。
4. 另有 **80 个后台监控候选**（可采但价值档一般）、**15 个索引/聚合**（只作发现用，不计独立信源）、**15 个需配置**（缺 key/登录）、**36 个受限**（robots 禁止/403/DNS 失效）。

## 1. 准入判定链（每一道都可复核）

| 门禁 | 规则 | 结果 |
|---|---|---|
| 未通过程序化验证 | `status != verified`（无 L4 证据） | **拒绝 159** |
| 命中 robots/策略禁止 | robots.txt 明确 disallow | **拒绝 13** |
| 已死（404/DNS） | 端点不存在 | **拒绝 15** |
| 文档/说明页 | URL 命中 /docs /help /apidoc /reference 等，且实测为 HTML | **拒绝 29** |
| GitHub 仓库/组织页 | 实测是仓库页面（真实入口是 releases.atom） | **拒绝 14** |
| 单篇文章 | 路径像 /news/xxx-slug、/publication/xxx | **拒绝 10** |
| 访问受限 | access_mode ∈ blocked/institutional/manual | **拒绝 5** |

> 为什么要把「文档页」和「GitHub 仓库页」单独拒掉：Stage C 实测 142 条声明 `REST_API` 的记录里有 62 条返回的是 HTML，其中大量是把仓库主页/文档页当成了数据端点。不拒掉它们，核心目录就会被这些「永远采不到内容」的来源稀释。

## 2. Tier1：首批启用（10 个，9 个当轮成功、1 个补映射后成功）

| source_id | 名称 | 领域 | 实测格式 | 国别 | 来源方 | 端点 |
|---|---|---|---|---|---|---|
| `src_3zqlvrmanm37ydoj` | OpenAI News | ai_compute | rss | US | self_built | https://openai.com/news/rss.xml |
| `src_4rwpphaokciwriid` | Microsoft Research Blog | ai_compute | rss | US | self_built | https://www.microsoft.com/en-us/research/feed/ |
| `src_bz6jjorth5qgnumq` | 美联储全部新闻稿 | macro_econ | rss | US | self_built | https://www.federalreserve.gov/feeds/press_all.xml |
| `src_reg6lgdayyvcecgz` | Carbon Brief | energy_env | rss | UK | self_built | https://www.carbonbrief.org/feed/ |
| `src_smasq3bajhqrji35` | arXiv API (cat:cs.AI) | research | atom | US | self_built | https://export.arxiv.org/api/query?search_query=cat:cs.AI&so |
| `src_oqo4lhpvdoant6g7` | Our World in Data | social_pop | atom | UK | self_built | https://ourworldindata.org/atom.xml |
| `src_frwy2iqspql6gaow` | PostgreSQL 官方发布与 RSS | ai_compute | rss | GLOBAL | gemini | https://www.postgresql.org/versions.rss |
| `src_zk6mtbgkivwdxi24` | 英国竞争与市场管理局案件库 (UK CMA Cases) | gov_policy | atom | GB | gemini | https://www.gov.uk/cma-cases.atom |
| `src_s5znskllgcdyisjr` | IETF Datatracker 互联网协议标准 API | engineering | json | GLOBAL | gemini | https://datatracker.ietf.org/api/v1/doc/document/ |
| `src_ynmnhfs2ss2qfyo3` | 英国 MHRA 药品安全更新与召回预警 (Atom) | health | atom | GB | gemini | https://www.gov.uk/drug-safety-update.atom |

选择理由：6 个是我们自己 v0.6 已两次实测的 feed（结构化 + 高频），4 个来自 Gemini 交付（PostgreSQL RSS、UK CMA Atom、IETF JSON API、UK MHRA Atom），覆盖 ai_compute / gov_policy / macro_econ / energy_env / research / engineering / health 七个领域，用于证明「外部交付的源确实能被生产管线采到」，而不是只采自建源。

## 3. Tier2：核心里程碑后第二批（40 个）

| source_id | 名称 | 领域 | 实测格式 | 国别 | 来源方 | 端点 |
|---|---|---|---|---|---|---|
| `src_7wrdlohrkqxxmeko` | Hugging Face Blog | ai_compute | rss | US | self_built | https://huggingface.co/blog/feed.xml |
| `src_7zzuasgctrf4ril4` | Google AI Blog | ai_compute | rss | US | self_built | https://blog.google/technology/ai/rss/ |
| `src_lb2fpvs2xpoyk3ci` | UN News (English) | gov_policy | rss | US | self_built | https://news.un.org/feed/subscribe/en/news/all/rss.xml |
| `src_naq6yuyahg4umxuo` | NVIDIA Blog | ai_compute | rss | US | self_built | https://blogs.nvidia.com/feed/ |
| `src_sp43fd7dxjbgjzav` | 美联储货币政策新闻稿 | macro_econ | rss | US | self_built | https://www.federalreserve.gov/feeds/press_monetary.xml |
| `src_t7gkwjsq4lgwc7te` | 欧洲央行新闻 | macro_econ | rss | DE | self_built | https://www.ecb.europa.eu/rss/press.html |
| `src_urmm7xa4ayf2522b` | GOV.UK Announcements Atom | gov_policy | atom | UK | self_built | https://www.gov.uk/search/news-and-communications.atom |
| `src_utsh5mqhhqz4o6my` | Google DeepMind Blog | ai_compute | rss | UK | self_built | https://deepmind.google/blog/rss.xml |
| `src_w4xjwfc7fcv7usjy` | WTO Latest News | macro_econ | rss | CH | self_built | https://www.wto.org/library/rss/latest_news_e.xml |
| `src_zun46s4btzapqx37` | Nature 最新目录 | research | rss | UK | self_built | https://www.nature.com/nature.rss |
| `src_4b26fsled2rfwlzv` | Cell Online Now RSS | research | rss | US | self_built | https://www.cell.com/cell/current.rss |
| `src_azeivhxu7lko3njd` | NEJM Current Issue RSS | research | rss | US | self_built | https://www.nejm.org/action/showFeed?ui=0&mi=0&ai=0&jc=nejm& |
| `src_h4xbgi5eahcjzrrz` | IPCC News | energy_env | rss | CH | self_built | https://www.ipcc.ch/feed/ |
| `src_hfsqekniwjg3madd` | European Commission Press Corn | gov_policy | rss | BE | self_built | https://ec.europa.eu/commission/presscorner/api/rss?language |
| `src_lmijbqacx2mao662` | FDA Press Releases RSS | health | rss | US | self_built | https://www.fda.gov/about-fda/contact-fda/stay-informed/rss- |
| `src_lnbylbfohuteljie` | WHO News | health | rss | CH | self_built | https://www.who.int/rss-feeds/news-english.xml |
| `src_mlemp3ymd3rklpnx` | EIA Press Releases | energy_env | rss | US | self_built | https://www.eia.gov/rss/press_rss.xml |
| `src_pp2g6oqvx6nguiso` | PNAS Early Edition RSS | research | rss | US | self_built | https://www.pnas.org/action/showFeed?ui=0&mi=0&ai=0&jc=pnas& |
| `src_qk5jru3yccvsvrdo` | Science News RSS | research | rss | US | self_built | https://www.science.org/rss/news_current.xml |
| `src_rphyzwnyop4j5lol` | GOV.UK Search API (HMT) | gov_policy | json | UK | self_built | https://www.gov.uk/api/search.json?filter_organisations=hm-t |
| `src_tefhlrilsxkitkrp` | NASA Breaking News | engineering | rss | US | self_built | https://www.nasa.gov/rss/dyn/breaking_news.rss |
| `src_thysfkuda6pxzc2a` | NIST News | engineering | rss | US | self_built | https://www.nist.gov/news-events/news/rss.xml |
| `src_vf2tb5opt7btg3nl` | CDC Newsroom RSS | health | rss | US | self_built | https://tools.cdc.gov/api/v2/resources/media/132608.rss |
| `src_vipcamyhalkylutp` | Pew Research Center | social_pop | rss | US | self_built | https://www.pewresearch.org/feed/ |
| `src_wmxm7swttgdea6oe` | The Lancet Current Issue RSS | research | rss | UK | self_built | https://www.thelancet.com/rssfeed/lancet_current.xml |
| `src_wugnn5rrtcd356ux` | bioRxiv API | research | json | US | self_built | https://api.biorxiv.org/details/biorxiv/2026-11-20/2026-11-2 |
| `src_yllckhq4npwaxidm` | medRxiv API | research | json | US | self_built | https://api.medrxiv.org/details/medrxiv/2026-11-20/2026-11-2 |
| `src_32xt4hnmkvafpoar` | Arbeitnow 职位 API | jobs_demand | json | DE | self_built | https://www.arbeitnow.com/api/job-board-api |
| `src_4adz3hnigtlp3v74` | 国家发展改革委·新闻发布 | gov_policy | html | CN | self_built | https://www.ndrc.gov.cn/xwdt/xwfb/ |
| `src_6cdzwjzh6v3rt6w3` | arXiv PDF（样本：Attention Is All  | research | pdf | US | self_built | https://arxiv.org/pdf/1706.03762 |
| `src_7rq2mmwwzkfxjtad` | 国家外汇管理局·新闻 | macro_econ | html | CN | self_built | https://www.safe.gov.cn/safe/whxw/index.html |
| `src_cx2bpubm5aox3vwu` | Remotive 远程职位 API | jobs_demand | json | US | self_built | https://remotive.com/api/remote-jobs?limit=5 |
| `src_d263hpqz2brfkja2` | 中国证监会·要闻 | gov_policy | html | CN | self_built | http://www.csrc.gov.cn/csrc/c100028/common_list.shtml |
| `src_dhwm4v6m7o4sjb5f` | NHS England News | health | rss | UK | self_built | https://www.england.nhs.uk/feed/ |
| `src_e2vtzxvtntkemwow` | GOV.UK Sitemap | gov_policy | xml_other | UK | self_built | https://www.gov.uk/sitemap.xml |
| `src_eim5j3mdi6be5c4g` | European Environment Agency Ne | energy_env | html | DK | self_built | https://www.eea.europa.eu/en/newsroom |
| `src_hktemu5vyjbjmamn` | Anthropic 招聘（Greenhouse） | jobs_demand | json | US | self_built | https://boards-api.greenhouse.io/v1/boards/anthropic/jobs?co |
| `src_jsgkqac6lwzw7jmp` | Federal Register Documents API | gov_policy | json | US | self_built | https://www.federalregister.gov/api/v1/documents.json?per_pa |
| `src_kefwebtciiur2w2x` | NOAA NCEI News | energy_env | html | US | self_built | https://www.ncei.noaa.gov/news |
| `src_kwabtz6qfsi26ujb` | 工业和信息化部·工信动态 | gov_policy | html | CN | self_built | https://www.miit.gov.cn/xwdt/gxdt/sjdt/index.html |

**Tier2 的结构**：{'rss': 24, 'atom': 1, 'json': 7, 'html': 6, 'pdf': 1, 'xml_other': 1}。其中结构化通道 34 个、HTML 栏目页 6 个（需选择器配置）。

## 4. 后台监控（80 个，不占核心名额）

这些来源已通过 L4，但价值档/领域优先级不足，或需要选择器配置。批准入方式：`enable_batch.py --ids <src>` 逐个开，或在 Tier2 稳定后整批开。

| 领域 | 数量 | 示例 |
|---|---|---|
| ai_compute | 13 | 中国信通院权威白皮书发布库、Anthropic News |
| gov_policy | 12 | 香港政府新闻公报、财政部·财政新闻 |
| engineering | 12 | ASME News、中国工程院 |
| macro_econ | 10 | 国家统计局·最新发布、FRED Releases |
| other | 8 | 英国国家档案馆 Discovery API、UNESCO 世界遗产中心开放数据与 RSS |
| jobs_demand | 6 | HN Who is hiring（Algol、Stack Overflow 全球开发者年度 |
| research | 6 | NOAA NCEI 全球历史气象气候数据 A、欧盟 CORDIS 科研项目开放数据 |
| energy_env | 5 | Copernicus CDS API（未授权、Ember 电力数据洞察 |
| health | 5 | WHO 全球突发疫情通报 (Disease 、EMA 药品审批、孤儿药与短缺开放数据表 |
| listed_filings | 2 | 上交所·上市公司公告、深交所·上市公司公告 |
| social_pop | 1 | 中国市场监管总局缺陷产品召回中心 |

## 5. 索引/聚合（15 个，只作发现，不计独立信源）

| source_id | 名称 | 领域 | 实测格式 | 国别 | 来源方 | 端点 |
|---|---|---|---|---|---|---|
| `src_nrtansbr7rldfm7m` | GitHub Releases (transformers) | ai_compute | atom | US | self_built | https://github.com/huggingface/transformers/releases.atom |
| `src_4xxcfdqa7tgxfn5u` | IEEE Spectrum | ai_compute | rss | US | self_built | https://spectrum.ieee.org/feeds/feed.rss |
| `src_p5oqwrzsvfm2qqe4` | Zenodo Records API | research | json | CH | self_built | https://zenodo.org/api/records?size=5&sort=mostrecent |
| `src_foxjh7xtcxm2fslj` | Crossref Works API | research | json | US | self_built | https://api.crossref.org/works?rows=5&sort=published&order=d |
| `src_xqwujsnqjegnctsw` | Figshare Articles API | research | json | UK | self_built | https://api.figshare.com/v2/articles?page_size=5 |
| `src_mkoel77i6qevfn6t` | GitHub Repository Search API | ai_compute | json | US | self_built | https://api.github.com/search/repositories?q=created:%3E2026 |
| `src_gktwnnii2wrxpviv` | Harvard Dataverse Search API | research | json | US | self_built | https://dataverse.harvard.edu/api/search?q=*&per_page=5&type |
| `src_gjpntpvqwuq2xvvt` | OpenAlex Works API | research | json | US | self_built | https://api.openalex.org/works?per_page=5&sort=publication_d |
| `src_tg6h5rxxtafksw4g` | Stack Overflow Questions API | ai_compute | json | US | self_built | https://api.stackexchange.com/2.3/questions?site=stackoverfl |
| `src_j5er557njbxfst56` | Zenodo 开放科研仓储 REST API | research | json | CH | gemini | https://zenodo.org/api/records/ |
| `src_vhtsg7oxyviqcwck` | Papers with Code API | ai_compute | html | US | self_built | https://paperswithcode.com/api/v1/papers/?page_size=5 |
| `src_leuci7nldttfclv6` | INSPIRE-HEP 高能物理文献 API | research | atom | CH | gemini | https://github.com/inspirehep/rest-api-doc/releases.atom |

> 这些来源的价值是「发现新的一手来源」，不是「提供独立信号」。它们被强制标为 `publisher_role=index/aggregator`，在 `independence_summary` 中不计入独立机构数。

## 6. 需配置（15 个）与受限（36 个）

**需配置**（有 L4 证据但缺凭据，或只到 L3）：

| source_id | 领域 | 认证要求 | 缺什么 |
|---|---|---|---|
| `src_cn_cnvd` | AI与计算技术 | LOGIN_REQUIRED | 未带凭据，需配置认证：LOGIN_REQUIRED |
| `src_eu_esa_copernicus_apis` | 工程与制造 | OAUTH2_FREE | 需要凭据/审批/计费：OAUTH2_FREE |
| `src_global_openaq_api_v3` | 能源与环境 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_global_wikidata_sparql` | 历史与文化 | USER_AGENT_REQUIRED | 未带凭据，需配置认证：USER_AGENT_REQUIRED |
| `src_global_wikimedia_pageviews_api` | 历史与文化 | USER_AGENT_REQUIRED | 未带凭据，需配置认证：USER_AGENT_REQUIRED |
| `src_kr_bok_ecos_api` | 金融与投资 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_kr_kosis_openapi` | 职业与教育 | API_KEY_FREE | 可免费申请 key，带 key 后才能生产采集 |
| `src_uk_companies_house_api` | 金融与投资 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_us_faa_drs_ads` | 工程与制造 | LOGIN_OPTIONAL | 未带凭据，需配置认证：LOGIN_OPTIONAL |
| `src_us_fred_api` | 经济与商业 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_us_materials_project_api` | 数学与基础科学 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_us_nara_catalog_api_v2` | 历史与文化 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_us_ncbi_eutilities_api` | 生命科学与医疗 | API_KEY_OPTIONAL | 未带凭据，需配置认证：API_KEY_OPTIONAL |
| `src_us_smithsonian_openaccess_api` | 历史与文化 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |
| `src_us_uspto_odp_api` | 政策与法律 | API_KEY_FREE | 未带凭据，需配置认证：API_KEY_FREE |

**受限**（robots 禁止 / 403 出口封锁 / DNS 失效），一律不采集：

| source_id | 原因 |
|---|---|
| `src_au_aemo_nem_data` | HTTP 403：需凭据或出口被封 |
| `src_ch_cern_opendata_api` | robots.txt 明确禁止 |
| `src_cn_npc_flk` | robots.txt 明确禁止 |
| `src_cn_nsfc_kd` | robots.txt 明确禁止 |
| `src_cn_pboc_monetary` | robots.txt 明确禁止 |
| `src_cn_wenshu_judgments` | robots.txt 明确禁止 |
| `src_eu_entsoe_transparency_api` | HTTP 403：需凭据或出口被封 |
| `src_eu_epo_ops_api` | HTTP 403：需凭据或出口被封 |
| `src_global_oecd_employment_sdmx` | HTTP 403：需凭据或出口被封 |
| `src_global_opec_momr` | HTTP 403：需凭据或出口被封 |
| `src_global_osf_api` | robots.txt 明确禁止 |
| `src_global_unece_wp29` | HTTP 403：需凭据或出口被封 |
| `src_in_ctri` | DNS 解析失败 |
| `src_in_rbi_dbie` | DNS 解析失败 |
| `src_jp_egov_public_comment` | HTTP 403：需凭据或出口被封 |
| `src_jp_fsa_edinet_api` | HTTP 403：需凭据或出口被封 |
| `src_sg_sso_statutes` | HTTP 403：需凭据或出口被封 |
| `src_tw_dgbas_stat` | DNS 解析失败 |
| `src_uk_fca_register_api` | HTTP 403：需凭据或出口被封 |
| `src_us_bea_api` | robots.txt 明确禁止 |

## 7. 启用与回滚（运维手册）

```powershell
# 安全态：全部关闭
$py research/v0.6.1/enable_batch.py --reset
# 首批 10 个
$py research/v0.6.1/enable_batch.py --batch core_tier1
# 定点追加（必须显式给 id）
$py research/v0.6.1/enable_batch.py --ids src_xxx,src_yyy
# 查看当前开启状态
$py research/v0.6.1/enable_batch.py --status
```

`enable_batch.py` 的硬约束：
- 只有 `status=verified` 能启用；`suspended/dead/retired` 直接拒绝并在 `records/admission_log.jsonl` 留痕；
- 轮询间隔不低于 **60 分钟**（Gemini 建议值若更短则上调，避免把对方站点打爆）；
- 每次启用都写 `source_status_history`（actor=`stage_f_admission`）；
- 回滚 = `--reset`（关闭全部）+ 需要时 `enable_batch.py --batch core_tier1`。

## 8. 与目标数量的对照

| 指标 | 目标 | 实际 |
|---|---|---|
| 候选总数 | — | 251（Gemini）+ 141（自建）= 392，融合去重后 **390** |
| 去重后来源数 | — | **390**（跨库完全相同端点仅 1 对） |
| 实际验证数 | 「尽可能全部」 | **251/251 全部发起真实请求** |
| 样本解析成功 | — | **128/251 = 51.0%**（自建侧 75/141 = 53.2%） |
| 核心订阅候选 | 30–50 | **50**（Tier1 10 + Tier2 40） |
| 首批实际启用 | 「先少量」 | **10** |
| 失败/受限 | 如实列出 | 受限 36 + 不可用 35 + 需配置 15 |
