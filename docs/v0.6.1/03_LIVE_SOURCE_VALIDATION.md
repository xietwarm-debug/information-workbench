# 03 · 外部来源真实网络验证（251 条 Gemini 交付）

> 验证时间：2026-11-29（北京时间 20:06–20:26）
> 工具：`research/v0.6/source_engineering/src/se_v06/`（v0.6.0，SSRF 守卫 + 主机限速 + 重试 + 体积上限）
> 脚本：`research/v0.6.1/live_validate.py`（首轮全量）、`research/v0.6.1/resolve_endpoints.py`（端点修正）
> 原始记录：`records/gemini_live_probe.jsonl`（251 条）、`records/gemini_retry_probe.jsonl`（47 条候选）、
> `records/stage_c_final.json`、`records/admission_candidates.csv`

---

## 0. 结论（六条）

1. **251 条全部发起了真实请求**：入口可达 **225/251 = 89.6%**，端点可用 **194/251 = 77.3%**，
   取到样本 **167/251 = 66.5%**，**解析成功 128/251 = 51.0%**。
2. **Gemini 的 `verification_status` 与实际可采性没有对应关系**：98 条自称 `CHANNEL_VERIFIED` 中实际
   **50 条**达到 L4（51%）；26 条 `OFFICIAL_PAGE_VERIFIED` 中 21 条（81%）；123 条 `DOCS_VERIFIED` 中 56 条（46%）。
   更严重的是**接入方式声明**：**27 条**声称含 `RSS`/`ATOM` 的来源，实测返回的都不是 feed（HTML/JSON/空体）；
   **73 条**声明含 `OPEN_DATA`，实测格式不是 json/csv/xml。
3. **76 条声明 `json_api` 实测返回 HTML**（首轮为 62 条，端点修正后再统计为 76 条，口径见 §4.5）——不是适配器问题，是**端点选错**（把仓库主页/文档页当 API）。
   用记录自身字段派生的候选端点重测后，**19 条被修正（其中 15 条达到解析）**，最终 L4 从 113 升到 128。
4. **9 条被 robots.txt 明确禁止**（含 `api.bls.gov`、`apps.bea.gov`、`pbc.gov.cn`、`wenshu.court.gov.cn`、
   `flk.npc.gov.cn`、`api.osf.io`、`opendata.cern.ch`、`quickstats.nass.usda.gov`）——
   一律**不采集**，标记 `robots_disallow`。
5. **13 条需要凭据的来源被 Gemini 标为 `default_enabled=true`**（SEC/BLS/DART/regulations.gov/EIA/ENTSO-E/O*NET 需 key，
   ESA 需 OAuth2，EUR-Lex/FEWS 需登录，Wikimedia 需 UA）：未带凭据的真实请求如实记录 401/403，
   **不伪造成功、不绕过**。
6. **本轮全部是单次探测**：`lts_stable` 恒为 null。任何"稳定可用"的表述都不成立，需要跨日复测。

---

## 1. 五级判定总览

| 级别 | 首轮 | 端点修正后 | 说明 |
|---|---|---|---|
| L1 官方入口可达 | 223 (88.8%) | **225 (89.6%)** | DNS 可解析 + HTTP <500 |
| L2 采集端点可达 | 181 (72.1%) | **194 (77.3%)** | 端点返回 2xx/304 |
| L3 样本获取 | 148 (59.0%) | **167 (66.5%)** | 至少 1 条条目/链接/文档 |
| L4 样本可解析 | 113 (45.0%) | **128 (51.0%)** | 正文或结构化字段达阈值 |
| L5 长期稳定 | — | — | **不判定（恒 null）** |

请求统计：首轮 364 次请求（33 次重试，108 MB）；端点修正 44 次请求（6 次重试，18.7 MB）。
全部经 `se_v06.fetch.HttpClient`：主机最小间隔 2.0s、并发 6、每源 ≤3 请求、体积上限 16 MiB、逐跳 SSRF 复检。

---

## 2. 失败归因（最终口径）

| 阶段/原因 | 数量 | 典型代表 | 处置 |
|---|---|---|---|
| `parse` 条目可得但字段/正文不足 | 84 | 需要字段映射的 API、无日期的列表页 | Stage D 适配器 + 字段映射配置 |
| `discovery` 2xx 但无条目 | 27 | 空壳页、JS 渲染页、目录页 | JS 渲染（默认禁用）或换端点 |
| `http 403` | 22 | `bls.gov`、`supremecourt.gov`、`api.congress.gov` 等 | 需凭据或出口被封 → 受限 |
| `policy` robots 禁止 | 9 | 见 §0 第 4 条 | **不采集** |
| `dns` NXDOMAIN | 5 | `developer.nrel.gov` 等 | 域名核实后复测 |
| `http 400/404/405/406/412/501/521` | 11 | 端点需参数、路径变更 | 端点修正或人工 |
| `transport` 超时/连接/TLS | 10 | `query.wikidata.org`、`ghoapi.azureedge.net` 等 | 换出口或复测 |

**关键区分**：`parse` 类 84 条不是"源不可用"，是"我们还没写字段映射"；`403`/`robots` 类是**真的不能采**。

---

## 3. 按 Gemini 声明的认证要求看真实表现

| 认证声明 | 条数 | 2xx | L3 | L4 | L4 率 |
|---|---|---|---|---|---|
| NONE | 185 | 144 | 119 | 93 | 50% |
| API_KEY_FREE | 34 | 18 | 11 | 9 | 26% |
| API_KEY_OPTIONAL | 9 | 5 | 5 | 2 | 22% |
| LOGIN_OPTIONAL | 7 | 5 | 4 | 4 | 57% |
| TOKEN_OPTIONAL | 5 | 4 | 4 | 2 | 40% |
| LOGIN_REQUIRED | 3 | 1 | 1 | 0 | 0% |
| USER_AGENT_REQUIRED | 3 | 0 | 0 | 0 | 0% |
| OAUTH2_FREE | 2 | 1 | 1 | 1 | 50% |
| API_KEY_APPROVAL / APPROVAL_REQUIRED | 2 | 2 | 2 | 2 | 100% |
| API_KEY_PAID_OR_FREE_TIER | 1 | 1 | 1 | 0 | 0% |

**读数**：免认证来源的 L4 率 50%，需密钥的只有 26%——**不是因为 API 不好用，而是我们没带 key**。
`USER_AGENT_REQUIRED` 三条即使按官方要求带上可识别 UA 仍全部失败（SEC 出口被封、`wikimedia.org` 与
`query.wikidata.org` 需要带查询参数的完整路径），属于"入口真实存在但当前出口/参数不可用"。

---

## 4. 按领域

| 领域 | 条数 | 2xx | L4 | L4 率 |
|---|---|---|---|---|
| AI 与计算技术 | 55 | 51 | 40 | **73%** |
| 工程与制造 | 26 | 19 | 15 | 58% |
| 职业与教育 | 14 | 10 | 7 | 50% |
| 数学与基础科学 | 17 | 11 | 7 | 41% |
| 生命科学与医疗 | 20 | 15 | 8 | 40% |
| 政策与法律 | 33 | 23 | 13 | 39% |
| 农业与食品 | 11 | 9 | 4 | 36% |
| 历史与文化 | 12 | 8 | 4 | 33% |
| 经济与商业 | 17 | 7 | 5 | 29% |
| 社会与人口 | 7 | 6 | 2 | 29% |
| 金融与投资 | 27 | 16 | 6 | **22%** |
| 能源与环境 | 12 | 6 | 2 | **17%** |

**反直觉但重要**：Gemini 认为"高价值"的金融与能源，实际可采率最低（22% / 17%）——
因为这两个领域的"官方数据"几乎全部需要 API key 或登录（DART、EIA、ENTSO-E、ECB SDMX、BOJ、TWSE）。
这与"价值高 = 容易采"的直觉相反，也是为什么必须先验证再准入。

---

## 4.5 声明方法 vs 实测格式（对照 Gemini 的 collection_methods）

| 声明 | 条数 | 实测符合 | 实测不符合 |
|---|---|---|---|
| 含 `RSS/ATOM` | 30 | 3 | 27 |
| 含 `OPEN_DATA` | 82 | 9 | 73 |
| 含 `REST_API` | 142 | 17 | 125 |
| 含 `HTML_MONITOR` | 102 | 76 | 26 |
| 含 `PDF_DOCUMENT` | 25 | 2 | 23 |
| 含 `SITEMAP` | 1 | 0 | 1 |

> 口径：一条记录可声明多种方法，故各行不可相加；"实测符合"按**主端点**的 `observed_format` 判定
> （RSS/ATOM→rss/atom/rdf；OPEN_DATA→json/csv/xml_other/text；REST_API/GRAPHQL_API→json；
> HTML_MONITOR→html；PDF_DOCUMENT→pdf）。
>
> 结论：**HTML_MONITOR 的声明最可信**（76/102 命中 HTML）；`REST_API`、`OPEN_DATA`、`RSS/ATOM` 的声明
> 大量落空，根因是"文档页/仓库主页被当成数据端点"（见 §5 的端点修正实验）。
> `PDF_DOCUMENT` 的 23 条"不符合"是**口径差异**而非错误：这些来源的主端点是"含 PDF 的栏目页"，
> PDF 需要从详情页二次发现——这类应在适配器层配置"列表→附件"两段式采集（Stage D）。

---

## 5. 端点修正（Stage C 补充实验）

### 5.1 问题形态

62 条声明 `json_api` 实为 HTML，抽样证据：

| 记录 | 声明的端点 | 真实入口 |
|---|---|---|
| `src_us_meta_llama_models` | `https://github.com/meta-llama/llama-models` | `releases.atom` |
| `src_cn_deepseek_github` | `https://github.com/deepseek-ai` | 组织页，无单一 feed |
| `src_eu_ted_procurement_api` | `https://docs.ted.europa.eu/api/latest/search.html` | 文档页 |
| `src_us_sam_gov_api` | `https://open.gsa.gov/api/get-opportunities-public-api/` | 文档页 |
| `src_hk_censtatd_api` | `https://www.censtatd.gov.hk/en/API.html` | 文档页 |

### 5.2 修正规则（只从记录自身派生，不猜私有路径）

| 规则 | 派生方式 | 候选数 |
|---|---|---|
| R1 | `github.com/{org}/{repo}` → `releases.atom` / `tags.atom` / `commits/main.atom` | 视记录数 |
| R2 | 记录里第 2+ 个 `collection_endpoints` | 67 条记录有多个端点 |
| R3 | `api_documentation_url` 且路径含 `/api|v1|v2|rest|openapi|swagger` 且非 `.html` 文档页 | 少量 |

**不做的**：不构造语义参数（例如给 SPARQL 端点编造 `query=`）、不猜密钥、不遍历站点。

### 5.3 结果

- 目标：37 个"未取到样本"且有可派生候选的来源；
- 尝试候选：47 个（44 次真实请求）；
- **改善 19 个来源，其中 15 个达到 L4**（主要来自 GitHub `releases.atom` 与记录内的备用端点）；
- 每个候选的成败都记录在 `records/gemini_retry_probe.jsonl`，包含 `rule` 与派生理由。

---

## 6. 45 个"默认核心候选"的真实结果

| 结果 | 数量 | 说明 |
|---|---|---|
| L4 通过（可程序化采集） | **25** | 免认证或有可选认证 |
| L3 仅获取（需适配器） | 9 | HTML 列表/文档型，需字段映射或选择器 |
| 需凭据（可解析但未带 key） | 6 | 有 key 即可用 |
| 需登录/审批 | 5 | 受限 |
| robots 禁止 | 1 | `api.bls.gov` |
| 不可用（403/超时/无内容） | 5 | 受限 |

**与 Gemini 声称的"45 个核心"对比**：真实可以直接开的只有 **25 个**（56%）。
其余 20 个分别需要凭据、适配器或人工（L3 仅获取 9 + 不可用 11）——这正是 Stage F 分批准入的依据。

---

## 7. 逐源记录字段（可复现）

每条记录包含：`tested_at`、`endpoint`、`request.status`/`redirect_chain`/`bytes_received`、
`detect.format`/`encoding`、`parse`（条目数、字段覆盖率、列表链接）、`detail`（正文长度、日期及其来源）、
`failure`（stage/reason/detail）、`capabilities`（capability_score/class）、`recommended_strategy`、
`gemini`（原始交付的质量分/认证/许可等，便于对照）、`reproducible` 命令。

复现：

```powershell
$env:PYTHONPATH = "E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
$py = "E:\Work\search\_work\venvs\v06\Scripts\python.exe"
& $py research/v0.6.1/live_validate.py --limit 251 --concurrency 6
& $py research/v0.6.1/resolve_endpoints.py --concurrency 5 --max-per-source 3
```

单源复测：`& $py -m se_v06.cli probe --url <endpoint> --kind <kind>`。

---

## 8. 局限

1. **单次探测**：不能证明长期稳定；`lts_stable` 恒 null。
2. **未带凭据**：34 个 `API_KEY_FREE` + 9 个 `API_KEY_OPTIONAL` 的失败多数是缺 key，不代表 API 不可用。
3. **出口相关**：22 个 403 与 5 个超时是本机出口的表现（SEC/BLS 等已知封锁）。
4. **端点修正只在 37 个失败源上做**：成功的源没有再去找"更好的端点"，因此不排除存在更优入口。
5. **每源 1 篇详情**：正文与日期指标有抽样误差。
6. **JSON 语义未深究**：解析成功 ≠ 字段语义正确（Stage D 的适配器与 Stage B 的映射负责这一层）。
