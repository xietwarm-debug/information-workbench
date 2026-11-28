# 04 统一搜索接口（§06）

```python
@dataclass
class SearchRequest:      # 标准请求
    query: str; language: str | None; country: str | None
    date_from/date_to: str | None
    include_domains/exclude_domains: list[str]
    content_type: str | None; max_results: int
    purpose: str; task_id: str | None

@dataclass
class SearchHit:          # 标准结果
    title, url, canonical_url, snippet, provider, query, rank
    published_at, date_confidence, domain, fetched_at, content_type, accessible, extra

class SearchProvider(ABC):
    name: str; requires_credentials: bool
    def available(self) -> bool: ...
    def search(self, req) -> list[SearchHit]: ...

class SearchRouter:
    def search(self, req) -> list[SearchHit]     # 多引擎合并 + 去重 + 限速 + 降级
    def fetch_page(self, url) -> dict            # 正文抓取（SSRF 防护）
```

## 已实现的适配器

`searxng` / `brave` / `tavily` / `exa` / `serper` / `ddgs` / `bing_html` / `so360` /
`crossref` / `official_site` / `jina_reader`

## Router 能力

- **合并去重**：URL 规范化（去 utm、去尾斜杠、统一小写域名）
- **限速**：单 provider 每秒/每分钟；单域名间隔
- **配额**：每日请求数（`search_providers.daily_quota`）
- **降级切换**：连续失败 3 次 → 冷却 10 分钟，自动用其他 provider
- **缓存**：查询+语言+域名限制为键，TTL 1 小时
- **凭据安全**：只读取自己环境变量的 key；未配置的 provider 绝不发请求
- **错误处理**：所有异常捕获，失败返回 `[]` 并落 `search_usage_logs`

## 配置方法

```powershell
$env:IW_SEARXNG_URL="http://127.0.0.1:8888"     # 自建 SearXNG
$env:IW_BRAVE_API_KEY="..."                      # 可选
$env:IW_TAVILY_API_KEY="..."
$env:IW_EXA_API_KEY="..."
$env:IW_SERPER_API_KEY="..."
```

没有任何 key 也能运行：`bing_html` + `official_site` + `crossref` + `jina_reader` 无需凭据。
