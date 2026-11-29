# 采集基准汇总
```json
{
  "total": 141,
  "levels": {
    "official_entry_reachable": {
      "count": 133,
      "ratio": "94.33%"
    },
    "endpoint_reachable": {
      "count": 105,
      "ratio": "74.47%"
    },
    "sample_obtained": {
      "count": 96,
      "ratio": "68.09%"
    },
    "sample_parsed": {
      "count": 75,
      "ratio": "53.19%"
    }
  },
  "by_category": {
    "ai_compute": {
      "total": 17,
      "sample_parsed": 12,
      "sample_obtained": 14,
      "parsed_ratio": "70.59%"
    },
    "energy_env": {
      "total": 14,
      "sample_parsed": 9,
      "sample_obtained": 10,
      "parsed_ratio": "64.29%"
    },
    "engineering": {
      "total": 8,
      "sample_parsed": 4,
      "sample_obtained": 4,
      "parsed_ratio": "50.00%"
    },
    "gov_policy": {
      "total": 19,
      "sample_parsed": 13,
      "sample_obtained": 14,
      "parsed_ratio": "68.42%"
    },
    "health": {
      "total": 12,
      "sample_parsed": 4,
      "sample_obtained": 7,
      "parsed_ratio": "33.33%"
    },
    "jobs_demand": {
      "total": 8,
      "sample_parsed": 4,
      "sample_obtained": 4,
      "parsed_ratio": "50.00%"
    },
    "listed_filings": {
      "total": 10,
      "sample_parsed": 3,
      "sample_obtained": 4,
      "parsed_ratio": "30.00%"
    },
    "macro_econ": {
      "total": 18,
      "sample_parsed": 7,
      "sample_obtained": 8,
      "parsed_ratio": "38.89%"
    },
    "research": {
      "total": 29,
      "sample_parsed": 17,
      "sample_obtained": 25,
      "parsed_ratio": "58.62%"
    },
    "social_pop": {
      "total": 6,
      "sample_parsed": 2,
      "sample_obtained": 6,
      "parsed_ratio": "33.33%"
    }
  },
  "by_endpoint_kind": {
    "atom": {
      "total": 4,
      "sample_parsed": 3,
      "parsed_ratio": "75.00%"
    },
    "calendar": {
      "total": 2,
      "sample_parsed": 0,
      "parsed_ratio": "0.00%"
    },
    "email": {
      "total": 2,
      "sample_parsed": 0,
      "parsed_ratio": "0.00%"
    },
    "html_list": {
      "total": 34,
      "sample_parsed": 17,
      "parsed_ratio": "50.00%"
    },
    "js_render": {
      "total": 4,
      "sample_parsed": 2,
      "parsed_ratio": "50.00%"
    },
    "json_api": {
      "total": 47,
      "sample_parsed": 18,
      "parsed_ratio": "38.30%"
    },
    "manual_only": {
      "total": 3,
      "sample_parsed": 2,
      "parsed_ratio": "66.67%"
    },
    "pdf_doc": {
      "total": 2,
      "sample_parsed": 1,
      "parsed_ratio": "50.00%"
    },
    "rss": {
      "total": 41,
      "sample_parsed": 30,
      "parsed_ratio": "73.17%"
    },
    "sitemap": {
      "total": 1,
      "sample_parsed": 1,
      "parsed_ratio": "100.00%"
    },
    "xml_api": {
      "total": 1,
      "sample_parsed": 1,
      "parsed_ratio": "100.00%"
    }
  },
  "observed_format": {
    "n/a": 36,
    "html": 34,
    "json": 32,
    "rss": 31,
    "atom": 4,
    "empty": 2,
    "pdf": 1,
    "xml_other": 1
  },
  "failure_stages": {
    "parse/条目可得但字段/正文不足": 25,
    "http/HTTP 403": 14,
    "discovery/入口 2xx 但未发现可解析条目": 9,
    "http/HTTP 404": 8,
    "policy/robots.txt 明确禁止采集该路径": 4,
    "http/HTTP 412": 4,
    "http/HTTP 500": 2,
    "http/HTTP 406": 1,
    "http/HTTP 401": 1,
    "http/HTTP 999": 1,
    "transport/TLS": 1
  },
  "latency_ms": {
    "n": 137,
    "median": 514,
    "p90": 2078,
    "max": 21686
  },
  "bytes": {
    "n": 134,
    "median": 15393.5,
    "max": 16777216,
    "total": 44711498
  },
  "redirected_sources": 18,
  "detail_date_available": {
    "count": 39,
    "ratio": "27.66%"
  },
  "detail_text_chars": {
    "n": 49,
    "median": 3366,
    "min": 0,
    "max": 52338,
    "gte_300": 46,
    "gte_1000": 42
  },
  "capability_class": {
    "direct": 71,
    "limited": 37,
    "adapter_needed": 25,
    "manual_only": 8
  },
  "policy_blocked": 4
}
```

## 逐源明细

| 来源 | 机构 | 领域 | 入口类型 | HTTP | 实测格式 | 条目 | 正文长度 | 日期 | 判定 | 建议策略 |
|---|---|---|---|---|---|---|---|---|---|---|
| Meta AI Blog | Meta | ai_compute | rss | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| Anthropic News | Anthropic | ai_compute | html_list | 200 | html | 42 | - | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| HF Daily Papers | Hugging Face | ai_compute | json_api | 200 | json | 50 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Google DeepMind Blog | Google DeepMind | ai_compute | rss | 200 | rss | 100 | 17968 | 2026-11-25 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Microsoft Research Blog | Microsoft | ai_compute | rss | 200 | rss | 10 | 52338 | 2026-11-17 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| GitHub Repository Search API | GitHub | ai_compute | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| NVIDIA Blog | NVIDIA | ai_compute | rss | 200 | rss | 18 | 7579 | 2026-11-26 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Hacker News Top Stories | Y Combinator | ai_compute | json_api | ERR | - | - | - | - | manual_only | 仅人工访问 / 联系官方授权；程序化采集不执行 |
| Stack Overflow Questions API | Stack Exchange | ai_compute | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| OpenAI News | OpenAI | ai_compute | rss | 200 | rss | 1430 | 28299 | 2026-11-24 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 中国信息通信研究院 | 中国信息通信研究院 | ai_compute | html_list | 412 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| IEEE Spectrum | IEEE | ai_compute | rss | 200 | rss | 30 | 9307 | 2026-11-27 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Google AI Blog | Google | ai_compute | rss | 200 | rss | 20 | 1596 | 2026-11-24 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| arXiv cs.AI 最新 | Cornell University | research | rss | 200 | rss | 0 | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| Hugging Face Blog | Hugging Face | ai_compute | rss | 200 | rss | 919 | 15725 | 2026-11-27 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 机器之心 | 机器之心 | ai_compute | rss | 200 | html | 1 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| arXiv API (cat:cs.AI) | Cornell University | research | xml_api | 200 | atom | 5 | 5195 | 2026-11-25 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| GitHub Releases (transformer | GitHub | ai_compute | atom | 200 | atom | 10 | 1579 | 2026-11-24 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| arXiv cs.LG 最新 | Cornell University | research | rss | 200 | rss | 0 | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| OpenAlex Works API | OurResearch | research | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| PubMed E-utilities | US National Librar | research | json_api | 200 | json | 1 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| medRxiv API | Cold Spring Harbor | research | json_api | 200 | json | 30 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| bioRxiv API | Cold Spring Harbor | research | json_api | 200 | json | 30 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| DOAJ Articles API | DOAJ | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Crossref Works API | Crossref | research | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| dblp Publication Search API | Schloss Dagstuhl | research | json_api | 202 | html | 0 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| Zenodo Records API | CERN | research | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Figshare Articles API | Figshare | research | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Semantic Scholar Graph API | Allen Institute fo | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Dryad Datasets API | Dryad | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| HAL Open Archive API | CNRS | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Harvard Dataverse Search API | Harvard University | research | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| OpenAIRE Publications API | OpenAIRE | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Papers with Code API | Meta | ai_compute | json_api | 200 | html | 60 | 38127 | 2026-05-19 | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| Europe PMC REST | EMBL-EBI | research | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Science News RSS | AAAS | research | rss | 200 | rss | 10 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| PNAS Early Edition RSS | US National Academ | research | rss | 200 | rss | 111 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Cell Online Now RSS | Elsevier | research | rss | 200 | rss | 22 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| arXiv PDF（样本：Attention Is Al | Cornell University | research | pdf_doc | 200 | pdf | - | - | - | direct | PDF 直接下载 + PyMuPDF 抽取；监控文件大小/页数漂移 |
| ChinaXiv 预印本 | 中国科学院文献情报中心 | research | html_list | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| BMJ Recent Articles RSS | British Medical As | research | rss | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| NEJM Current Issue RSS | Massachusetts Medi | research | rss | 200 | rss | 63 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Nature 最新目录 | Springer Nature | research | rss | 200 | rss | 75 | 5006 | 2026-11-27 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 美国劳工统计局最新发布 | US Bureau of Labor | macro_econ | rss | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| The Lancet Current Issue RSS | Elsevier | research | rss | 200 | rss | 27 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 美联储全部新闻稿 | Federal Reserve Sy | macro_econ | rss | 200 | rss | 20 | 1920 | 2026-11-25 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| OpenReview API | OpenReview | research | json_api | 200 | html | 2 | 668 | 2025-10-29 | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| World Bank Indicators API | World Bank Group | macro_econ | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| IMF DataMapper API | International Mone | macro_econ | json_api | 200 | json | 0 | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| OECD SDMX API | OECD | macro_econ | json_api | 406 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 欧洲央行新闻 | European Central B | macro_econ | rss | 200 | rss | 15 | 16817 | 2026-11-28 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| UK ONS Beta API | UK Office for Nati | social_pop | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| 中国人民银行·新闻发布 | 中国人民银行 | macro_econ | html_list | ERR | - | - | - | - | manual_only | 仅人工访问 / 联系官方授权；程序化采集不执行 |
| FRED Releases | Federal Reserve Ba | macro_econ | html_list | 200 | html | 60 | 1650 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 国家统计局·最新发布 | 国家统计局 | macro_econ | html_list | 200 | html | 23 | 1994 | 2026-11-25 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| BLS Release Calendar | US Bureau of Labor | macro_econ | calendar | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| Eurostat 数据集 API（nama_10_gdp | European Commissio | macro_econ | json_api | 200 | json | - | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| 海关总署 | 中华人民共和国海关总署 | macro_econ | html_list | 412 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 财政部·财政新闻 | 中华人民共和国财政部 | gov_policy | html_list | 200 | html | 20 | - | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 商务部·新闻发布 | 中华人民共和国商务部 | gov_policy | html_list | ERR | - | - | - | - | manual_only | 仅人工访问 / 联系官方授权；程序化采集不执行 |
| 国家统计局·发布日程 | 国家统计局 | macro_econ | calendar | 200 | html | 0 | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| US Census ACS API | US Census Bureau | social_pop | json_api | 200 | html | 2 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 国家发展改革委·新闻发布 | 国家发展和改革委员会 | gov_policy | html_list | 200 | html | 27 | 1317 | 2026-11-26 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 中国政府网·最新政策 | 国务院 | gov_policy | html_list | 200 | html | 0 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 国家外汇管理局·新闻 | 国家外汇管理局 | macro_econ | html_list | 200 | html | 32 | 6271 | 2026-11-11 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| WTO Latest News | World Trade Organi | macro_econ | rss | 200 | rss | 10 | 3885 | 2026-09-23 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| CERN News | CERN | engineering | rss | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 国家卫生健康委·新闻 | 国家卫生健康委员会 | health | html_list | 412 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 国务院政策文件库 | 国务院 | gov_policy | html_list | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| 科学技术部·工作动态 | 科学技术部 | gov_policy | html_list | 200 | html | 22 | - | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 工业和信息化部·工信动态 | 工业和信息化部 | gov_policy | html_list | 200 | html | 12 | 3729 | 2026-11-27 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| Federal Register Documents A | US National Archiv | gov_policy | json_api | 200 | json | 4 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| 生态环境部·新闻发布 | 生态环境部 | energy_env | html_list | 200 | html | 12 | 23012 | 2026-11-27 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| White House Briefing Room | The White House | gov_policy | rss | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 美联储货币政策新闻稿 | Federal Reserve Sy | macro_econ | rss | 200 | rss | 15 | 1298 | 2026-11-24 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 国家能源局·能源要闻 | 国家能源局 | energy_env | html_list | 200 | html | 0 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| UN News (English) | United Nations | gov_policy | rss | 200 | rss | 30 | 3490 | 2026-11-28 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| GOV.UK Announcements Atom | UK Government | gov_policy | atom | 200 | atom | 20 | 14122 | 2026-11-29 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| European Commission Press Co | European Commissio | gov_policy | rss | 200 | rss | 10 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| EUR-Lex AI Act 官方 PDF | European Union | gov_policy | pdf_doc | 202 | empty | - | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| UNFCCC News | UNFCCC | energy_env | html_list | 200 | html | 0 | - | - | limited | HTML 无静态条目 → 需要 JS 渲染（Playwright）或改用 sitemap/官方 API |
| IPCC News | IPCC | energy_env | rss | 200 | rss | 10 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Federal Register Search RSS | US National Archiv | gov_policy | rss | 200 | html | 1 | 1012 | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| SEC EDGAR Submissions API (A | US Securities and  | listed_filings | json_api | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| SEC EDGAR 最新 8-K Atom | US Securities and  | listed_filings | atom | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| 印度新闻局 PIB RSS | Government of Indi | gov_policy | rss | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| SEC EDGAR 全文检索 API | US Securities and  | listed_filings | json_api | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| 香港政府新闻公报 | 香港特别行政区政府 | gov_policy | html_list | 200 | html | 10 | 892 | 2026-11-29 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| GOV.UK Search API (HMT) | UK Government | gov_policy | json_api | 200 | json | 5 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| SEC EDGAR 每日索引 | US Securities and  | listed_filings | html_list | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| 上交所·上市公司公告 | 上海证券交易所 | listed_filings | js_render | 200 | html | 60 | 3366 | 2026-08-31 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 港交所披露易 | 香港交易所 | listed_filings | js_render | 200 | html | 0 | - | - | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 深交所·上市公司公告 | 深圳证券交易所 | listed_filings | js_render | 200 | html | 60 | 1177 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| OpenAI 招聘（Greenhouse） | OpenAI | jobs_demand | json_api | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| Remotive 远程职位 API | Remotive | jobs_demand | json_api | 200 | json | 16 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Arbeitnow 职位 API | Arbeitnow | jobs_demand | json_api | 200 | json | 300 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| UK Companies House API（未授权探测 | UK Companies House | listed_filings | json_api | 401 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| USAJOBS Search API（未授权探测） | US Office of Perso | jobs_demand | json_api | ERR | - | - | - | - | manual_only | 仅人工访问 / 联系官方授权；程序化采集不执行 |
| HN Who is hiring（Algolia API | Y Combinator | jobs_demand | json_api | 200 | json | 20 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| 人力资源社会保障部 | 人力资源和社会保障部 | jobs_demand | html_list | 200 | html | 0 | - | - | limited | HTML 无静态条目 → 需要 JS 渲染（Playwright）或改用 sitemap/官方 API |
| Fraunhofer Research News | Fraunhofer-Gesells | engineering | rss | 200 | empty | - | - | - | limited | 入口可达但无结构 → 需专门适配器（选择器/分页/鉴权） |
| Anthropic 招聘（Greenhouse） | Anthropic | jobs_demand | json_api | 200 | json | 634 | - | - | direct | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| ISO News | ISO | engineering | html_list | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| 中国证监会·要闻 | 中国证券监督管理委员会 | gov_policy | html_list | 200 | html | 35 | 1927 | 2026-11-23 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| 巨潮资讯·上市公司公告 | 深圳证券信息有限公司 | listed_filings | js_render | 500 | - | - | - | - | manual_only | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| NIST News | NIST | engineering | rss | 200 | rss | 40 | 5919 | 2026-11-19 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| EIA Press Releases | US Energy Informat | energy_env | rss | 200 | rss | 13 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| EIA API v2（未授权探测） | US Energy Informat | energy_env | json_api | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| IEA News | International Ener | energy_env | rss | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| IRENA News | IRENA | energy_env | html_list | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| NASA Breaking News | NASA | engineering | rss | 200 | rss | 10 | 1875 | 2026-11-29 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| GOV.UK Sitemap | UK Government | gov_policy | sitemap | 200 | xml_other | - | - | - | direct | 人工确认采集方式 |
| Our World in Data | Global Change Data | social_pop | atom | 200 | atom | 10 | 12179 | 2026-11-16 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| NASA APOD API (DEMO_KEY) | NASA | engineering | json_api | 500 | - | - | - | - | manual_only | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| Ember 电力数据洞察 | Ember | energy_env | html_list | 200 | html | 60 | 7853 | 2024-08-21 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| US EPA News Releases | US Environmental P | energy_env | html_list | 200 | html | 60 | 612 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| NOAA NCEI News | NOAA | energy_env | html_list | 200 | html | 46 | 2207 | 2026-11-09 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| Carbon Brief | Carbon Brief | energy_env | rss | 200 | rss | 12 | 4766 | 2026-11-27 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| UNHCR Refugee Data API | UNHCR | social_pop | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| UN Population Data Portal AP | United Nations | social_pop | json_api | 200 | json | 86 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| Pew Research Center | Pew Research Cente | social_pop | rss | 200 | rss | 100 | 2584 | 2026-11-28 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| 中国工程院 | 中国工程院 | engineering | html_list | 200 | html | 25 | 1990 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| WHO News | World Health Organ | health | rss | 200 | rss | 83 | 11344 | 2020-08-27 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| CDC Socrata Data API | US Centers for Dis | health | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| CDC Newsroom RSS | US Centers for Dis | health | rss | 200 | rss | 1845 | 9451 | 2026-11-17 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| Copernicus CDS API（未授权探测） | ECMWF | energy_env | json_api | 200 | html | 12 | 1006 | 2026-11-27 | adapter_needed | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| European Environment Agency  | European Environme | energy_env | html_list | 200 | html | 27 | 2187 | 2026-11-16 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| ClinicalTrials.gov API v2 | US National Librar | health | json_api | 200 | json | 18 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| European Medicines Agency Ne | European Medicines | health | html_list | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| 国家药品监督管理局 | 国家药品监督管理局 | health | html_list | 412 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| openFDA Drug Event API | US Food and Drug A | health | json_api | 200 | json | 5 | - | - | adapter_needed | JSON API 轮询；按记录数组路径与字段映射建映射表，注意分页与限流 |
| 中国疾病预防控制中心 | 中国疾病预防控制中心 | health | html_list | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| OECD 邮件通讯 | OECD | macro_econ | email | 403 | - | - | - | - | limited | 401/403：需要 API Key 或登录态，按 free_key/institutional 模式接入 |
| LinkedIn 职位（人工专用） | LinkedIn | jobs_demand | manual_only | 999 | - | - | - | - | manual_only | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| IMF eLibrary 邮件订阅 | International Mone | macro_econ | email | 404 | - | - | - | - | limited | 4xx：核对入口 URL 是否已迁移（看 3xx 链与站点公告） |
| NHS England News | NHS England | health | rss | 200 | rss | 10 | - | - | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| WHO Global Health Observator | World Health Organ | health | json_api | ERR | - | - | - | - | manual_only | TLS 证书/协议问题→记录并人工确认；连接超时→换网络出口再测；SSRF 拦截→不重试 |
| 中国知网（人工专用） | CNKI | research | manual_only | 200 | html | 9 | 527 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| Wind 金融终端（人工专用） | 万得信息 | listed_filings | manual_only | 200 | html | 7 | 10071 | - | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
| FDA Press Releases RSS | US Food and Drug A | health | rss | 200 | rss | 20 | 4787 | 2026-11-23 | direct | 直接使用 feed 轮询；保留 ETag/Last-Modified 做增量 |
| ASME News | ASME | engineering | html_list | 200 | html | 46 | 2520 | 2019-06-29 | direct | HTML 列表页 + 详情页正文提取（trafilatura 主、readability 备）；建议每日 1-2 次 |
