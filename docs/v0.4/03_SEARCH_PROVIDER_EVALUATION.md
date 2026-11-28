# 03 搜索服务调研与实测（§05）

> 全部结论来自**真实请求**（`evidence/v0.4/search_provider_probe.json`），不是文档摘抄。
> 环境事实：本机可访问 gov.uk / arxiv / crossref；DuckDuckGo 与部分搜索站点被网络阻断。

## 1. 实测结果

| 服务 | 需要凭据 | 无凭据可用 | 实测情况 |
|---|---|---|---|
| SearXNG（自建实例） | 否 | 需自建 | 适配器已实现，读 `IW_SEARXNG_URL`；本机未部署 → `available()=False` |
| Brave Search API | 是 | ❌ | `available()=False`（无 key，不发请求） |
| Tavily | 是 | ❌ | 同上 |
| Exa | 是 | ❌ | 同上 |
| Serper | 是 | ❌ | 同上 |
| **DuckDuckGo (ddgs)** | 否 | ⚠️ 部分 | 已安装；单次调用常超预算 18 s，失败被捕获 |
| **Bing HTML 端点** | 否 | ✅ | **真实返回结果**（本机实测 5–8 条/查询） |
| **360 搜索（so360）** | 否 | ✅ | 中文查询可用（备用通道） |
| **Crossref API** | 否 | ✅ | 学术 DOI/论文检索，结构化 JSON |
| **官方站点检索**（gov.uk / arxiv / federalregister 等） | 否 | ✅ | 定向检索原始材料最可靠 |
| **Jina Reader** | 否 | ✅ | 正文抓取通道（`r.jina.ai`） |
| Crawl4AI / Firecrawl | 否/是 | 未采用 | 需额外服务或 key；现有 `trafilatura` 已够用 |
| Trafilatura | 否 | ✅ | 项目已内置，用于正文提取 |

## 2. 组合策略（可替换、可本地）

- **主通道**：`bing_html`（通用）+ `official_site`（原始材料定向）+ `crossref`（学术）
- **备用**：`so360`（中文）、`ddgs`（网络允许时）
- **抓取**：`fetch_page()`（trafilatura）→ 失败时可选 `jina_reader`
- **可替换**：所有 provider 实现同一 `SearchProvider` 接口，配置即切换；
  不绑定任何单一商业服务。

## 3. 未验证项（如实记录）

- 所有需要 key 的服务（Brave/Tavily/Exa/Serper）：**接口与配置模板已就绪，真实服务未验证**；
- SearXNG：本机未部署实例，未验证；
- 中文搜索效果：bing_html + so360 实测可返回中文结果，但数量与质量明显弱于英文通道。
