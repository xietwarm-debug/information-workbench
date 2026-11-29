# 04 · 采集适配器改进（v0.6.1）

> 分支：`dev/v0.6.1`　｜　基线：`docs/v0.6/source_engineering/09_ADAPTER_RECOMMENDATIONS.md`（v0.6 适配器建议）
> 本文只写仓库里能指到文件/测试/记录路径的东西。凡"没验证到"的，写在 §0.3 与 §8，不写在结论里。
> 数字口径：`research/v0.6.1/records/stage_c_final.json`（首轮 251 条的真实探测归档）、
> `records/gemini_live_probe.jsonl`（逐源原始记录）、`adapter_samples/requests.jsonl`（样本抓取请求清单）。

---

## §0 结论

### 0.1 本期交付（三张表：新增适配器 / 强化 / 证据）

| # | 交付项 | 类型 | 代码 | 真实样本验证 | 测试 |
|---|---|---|---|---|---|
| 1 | `sdmx` | **新增适配器** | `backend/app/registry/adapters/sdmx.py`（1008 行） | ✅ ECB SDMX-JSON + ECB SDMX-ML 2.1 + Eurostat JSON-stat 三个真实响应 | 5 例直接 + 1 例分流 |
| 2 | `github_releases` | **新增适配器** | `adapters/github_releases.py`（337 行） | ⚠ 仅 REST 通道真实（`github_flask_releases_rest.json`）；atom 通道为手写夹具 | 3 例 |
| 3 | `changelog_diff` | **新增适配器** | `adapters/changelog_diff.py`（374 行） | ⚠ 用合成 HTML 页面（结构真实、非抓取） | 3 例 |
| 4 | `json_generic` | **强化**（7 项缺口） | `adapters/json_generic.py`（764 行） | ✅ World Bank / HAL 形态真实样本 | 6 例 |
| 5 | `html` 多语言 | **强化**（编码链 + 日期瀑布） | `adapters/html.py`（763 行） | ✅ 6 种编码 + 14 种日期排版（合成页） | 3 例 |
| 6 | 选择与降级 | **接线**（表长 13 → 16） | `adapters/map.py`（254 行） | 静态表，无需网络 | 3 例 |

`backend/tests/test_v06_1_adapters.py` 全文件 **23 个测试函数，23 passed in 0.62s**（本机实测，2026-11-29）。

### 0.2 一句话结论

三个新适配器都不是"为了覆盖更多 kind"而加的，而是**沿 Stage C 的失败分布逆推**出来的：
84 条 `parse` 失败里最大的一块是"有结构化数据但没字段映射"，所以做 `json_generic` 强化；
统计源的数值被正文提取器抽成一堆数字文本，所以做 `sdmx`；
"哪个版本上了什么"被 feed 适配器抹平，所以做 `github_releases`；
"有没有更新、更新了什么"没有任何一条记录能回答，所以做 `changelog_diff`。

### 0.3 没验证到的（必须写在前面）

| 项 | 状态 | 原因 / 证据 |
|---|---|---|
| OECD SDMX | **未取到样本** | `sdmx.oecd.org` 3 次请求：2×404（dataflow 版本对不上）、1×406（不接受 `format=jsondata`），见 `adapter_samples/requests.jsonl` 第 4/7/11 行 |
| `github_releases` atom 通道 | **仅结构级验证** | 本机出口到 `github.com` 在取样本期间 3 次 ConnectTimeout + 1 次 RemoteProtocolError（一个字节都没收到），见 `requests.jsonl` 与 `github_flask_releases_atom_fixture.atom` 头注释 |
| `changelog_diff` 真实站点 | **未跑真实 changelog 页** | 测试用 `CHANGELOG_V1/V2` 合成页（`test_v06_1_adapters.py:347-360`）；三态语义可证，具体站点选择器不可证 |
| 长期稳定（L5） | **不判定** | 全部是单次探测，`lts_stable` 恒 `null`（`03_LIVE_SOURCE_VALIDATION.md` §0 第 6 条） |
| `json_generic` cursor 分页 | **已实现、未用真实样本验证** | 实现见 `json_generic.py:714-756`；测试只覆盖 offset（`test_json_pagination_offset_stops_at_budget`） |

---

## §1 缺口从哪来（用 Stage C 的失败分布，不用猜）

### 1.1 五级判定（251 条 Gemini 交付源，首轮真实请求）

| 级别 | 首轮 | 端点修正后 | 口径 |
|---|---|---|---|
| L1 官方入口可达 | 223 (88.8%) | **225 (89.6%)** | DNS 可解析 + HTTP <500 |
| L2 采集端点可达 | 181 (72.1%) | **194 (77.3%)** | 端点返回 2xx/304 |
| L3 样本获取 | 148 (59.0%) | **167 (66.5%)** | 至少 1 条条目/链接/文档 |
| L4 样本可解析 | 113 (45.0%) | **128 (51.0%)** | 正文或结构化字段达阈值 |
| L5 长期稳定 | — | — | 不判定（恒 null） |

来源：`docs/v0.6.1/03_LIVE_SOURCE_VALIDATION.md` §1；归档 `records/stage_c_final.json` 的 `totals`
（`sources=251, parsed=128, obtained=167, endpoint_reachable=194, entry_reachable=225`）。

### 1.2 失败阶段分布（`stage_c_final.json` 逐条 `failure.stage/reason` 复算）

| 阶段 | 数量 | 典型含义 | 该由谁解决 |
|---|---|---|---|
| `parse` 条目可得但字段/正文不足 | **84** | 有响应、有结构，但没有字段映射 | **`json_generic` 强化 + `sdmx`** |
| `http`（403×22 / 400×4 / 404×2 / 401×1 / 405×1 / 412×1 / 521×1） | **32** | 需凭据或出口被封 | 准入层（`03` 文档 §3），非适配器 |
| `discovery` 入口 2xx 但未发现条目 | **27** | 空壳页、JS 渲染页、目录页 | JS 渲染（默认禁用）或换端点 |
| `transport`（超时/连接/TLS） | **10** | 出口问题 | 复测 / 换出口 |
| `policy` robots 明确禁止 | **9** | 合规红线 | **不采集** |
| `dns` NXDOMAIN | **5** | 域名失效 | 域名核实 |

**读法**：84 条 `parse` 不是"源不可用"，而是"我们还没把它的结构化字段接上"——
这一条就占了 251 条中的 1/3，也是本期把力气全压在**结构化解析**上的唯一理由。

### 1.3 声明 VS 实测：三类"声明落空"

| 声明 | 条数 | 实测符合 | 实测不符合 | 结论 |
|---|---|---|---|---|
| 含 `REST_API` | 142 | 17 | **125** | 文档页/仓库主页被当成 API |
| 含 `OPEN_DATA` | 82 | 9 | **73** | 声明批量/结构化，实际是栏目页 |
| 含 `HTML_MONITOR` | 102 | 76 | 26 | 声明最可信 |
| 含 `RSS/ATOM` | 30 | 3 | **27** | 声称 feed，实测 HTML/JSON/空体 |

来源：`03_LIVE_SOURCE_VALIDATION.md` §4.5（口径：一条记录可声明多种方法，故各行不可相加）。
另外单独复算：`gemini_live_probe.jsonl` 中 `endpoint_kind_expected=json_api` 而 `detect.format=html`
的记录 = **62 条**（已在 `03` 文档 §0 第 3 条与 §5.1 引用）。

### 1.4 缺口 → 适配器的对应关系

| 缺口形态 | 数量级 | 现有适配器为什么不够 | v0.6.1 的对策 |
|---|---|---|---|
| 声明 JSON、实为 HTML（62） | 62 | `json_generic` 直接 parse 失败，报笼统 `PARSE` | `json_generic` 保持"只按声明映射"立场，失败给 reason；端点选错由 `recommend_adapter` 提示 |
| 有 JSON、字段名是业务黑话（84 中的主体） | 84 | 无 `record_path`/别名/嵌套就抽不到记录 | `json_generic` 7 项强化（§5） |
| 统计数据库（ECB/Eurostat/World Bank 类） | 见 §2 | 数据点被当"一条文章"，丢维度/单位/修订状态 | 新 `sdmx` 适配器（§2） |
| GitHub releases（`content_types=releases`） | 6 个源 | feed 适配器丢 tag / prerelease / release notes | 新 `github_releases`（§3） |
| 官方更新日志页（`content_types=changelog\|release_notes\|api_updates`） | 18 个源 | HTML 列表只给导航链接，答不了"有没有更新" | 新 `changelog_diff`（§4） |

---

## §2 SDMX 适配器（统计响应 → 数据点）

### 2.1 支持的响应形态（全部有真实样本）

| 形态 | 结构特征 | 真实样本 | 字节 | 抓取时间(UTC) |
|---|---|---|---|---|
| SDMX-JSON 2.0/1.0 | `dataSets[].series{key:{observations}}` + `structure.dimensions` | `ecb_sdmx_json.json` | 3064 | 2026-11-29T12:10:19Z |
| SDMX-ML 2.1 GenericData | `<generic:Series>` / `<generic:Obs>` | `ecb_sdmx_ml.xml` | 2417 | 2026-11-29T12:10:15Z |
| SDMX-ML 2.1 StructureSpecific / 3.0 | 维度与观测值是**元素属性**（`<Series FREQ="A"><Obs TIME_PERIOD=…>`） | 无抓取样本；按 3.0 结构手写 XML 验证 | — | — |
| JSON-stat 2.0 | `class/dimension/size/value/status` | `eurostat_jsonstat.json` | 27049 | 2026-11-29T12:08:11Z |
| 数组套数组 `[meta,[rows]]` | 无 SDMX 键，只有行数组 | `worldbank_indicator.json` | 712 | 2026-11-29T12:15Z |

**口径澄清（重要）**：World Bank 那条样本**不是 SDMX 载荷**，它验证的是 `json_generic` 的
`$[1]` 解包与"唯一候选自动解包"（`test_json_array_in_array_explicit_and_auto_unwrap`）。
本节的 SDMX 真实字节证据只有 ECB 两个 + Eurostat 一个；不得把 World Bank 记成 SDMX 通过。

### 2.2 一条真实数据点（ECB `EXR/D.USD.EUR.SP00.A`，2024-01-02）

| 字段 | SDMX-JSON 样本 | SDMX-ML 样本 | 来源 |
|---|---|---|---|
| `indicator` | `Exchange Rates`（dataflow 标题） | `US dollar/Euro ECB reference exchange rate`（`TITLE` 属性） | 测试断言 / README §3 |
| `geo`（在 `series_key` 里） | `CURRENCY=USD, CURRENCY_DENOM=EUR, EXR_TYPE=SP00, EXR_SUFFIX=A, FREQ=D` | 同系列键 | `test_sdmx_json_real_sample_yields_data_point` |
| `period` | `2024-01-02` | `2024-01-02` | 同上 |
| `value` | `1.0956` | `1.0956` | 同上（`pytest.approx`） |
| `unit` | `USD · 99Q1=100` | `USD · 99Q1=100`（`UNIT_MEASURE`/`UNIT_MULT`） | 同上 |
| `status` | `A`（正常值） | `A`（`OBS_STATUS`） | 同上 |
| `published_at` | `header.prepared` = 2026-11-29T12:10:21Z | `Prepared` = 2026-11-29T12:10:20Z | README §3 |
| `source_url` / `retrieved_at` | `https://data-api.ecb.europa.eu/...` / `2026-11-29T…` | 同 | 测试断言 |
| `extractor` / `html_extractor_used` | `sdmx_native` / **false** | **false** | 测试断言 |

Eurostat `nama_10_gdp`（`geo=DE&time=2023`）：样本共 **804 个观测**，测试取前 20 个；
首条 = `Value added, gross · Germany · 2023 = 2,649,487.5 Chain linked volumes (2005), million euro`，
`status=p` → `revision_flag=True`（临时值），`published_at=2026-11-27T22:00:00Z`（JSON-stat `updated`），
`structure.time_dim="time"`。

维度识别**不做"看起来像"的猜测**：只按 `role="time"` 与标准代码表（`PERIOD_DIM_IDS` /
`GEO_DIM_IDS` / `INDICATOR_DIM_IDS`，`sdmx.py:43-50`）识别；识别不出时间维直接报
`SDMX_UNKNOWN_DIMENSION`，因为 `period` 是数据点主键之一，缺它无法定身份。

### 2.3 设计约束：结构化数值**不被当作新闻正文**

这是本适配器存在的全部理由，因此写成硬约束而不是"注意事项"：

| 约束 | 实现位置 | 可证证据 |
|---|---|---|
| SDMX 适配器声明 `uses_html_extractor = False` | `sdmx.py:874` | 探针结果 `raw["html_extractor_used"] is False` |
| SDMX 结果里**没有** `extract` 水位（没跑正文瀑布） | `sdmx.result_for_parsed` | `assert "extract" not in res.raw` |
| 反向也拦：HTML 适配器遇到 SDMX 字节**拒绝**并给出降级建议 | `html.py:736 _sdmx_guard()`，原因码 `SDMX_REQUIRES_ADAPTER`（`html.py:48`） | `guard.reason_code == html.SDMX_GUARD_REASON`、`guard.raw["degrade_to"]=="sdmx"`、`html_extractor_used=False` |
| 不误杀：讲 SDMX 的**文档页**仍按 HTML 处理 | `looks_like_sdmx()` 先排除 `<!doctype html` / `<html`（`sdmx.py:238-240`） | `html._sdmx_guard(doc, "text/html") is None` |
| 声明 `json_api` 的统计源自动分流，不渲染成"一条文章" | `json_generic.py:588-600` | `raw["delegated_from"]=="json_generic"`、`raw["stats_format"]=="jsonstat"`、issue `STATS_PAYLOAD` |
| 失败必须给三种明确原因码，不给笼统 `PARSE` | `RC_NO_DATA` / `RC_PARSE` / `RC_UNKNOWN_DIM`（`sdmx.py:75-77`） | `test_sdmx_reason_codes_no_data_parse_error_unknown_dimension`（三例各一） |
| 修订状态只给"是否非最终值"，**不改写原始码** | `status` 永远是原值；`revision_flag` 由 `NON_FINAL_STATUS` 派生（`sdmx.py:58-70`） | Eurostat `status="p"` → `revision_flag is True` |

最后一条的用意：统计数据的"是不是临时值/估算值/预测值"是它的可信度声明，
用正文提取器抓下来只会剩下一串数字——**数值本身不是新闻**，它的维度、单位、修订状态才是。

### 2.4 没取到的：OECD

`sdmx.oecd.org` 试了 3 次，全部失败：2×404（`dataflow` 版本号对不上）、1×406（该端点不接受
`format=jsondata`）。因此**OECD 未被任何测试覆盖**，`sdmx` 的"机构覆盖面"只有 ECB + Eurostat。
这条限制直接影响 §8 的第 1 条。

---

## §3 GitHub Releases 适配器（atom 优先，REST 兜底）

| 通道 | URL | 凭据/配额 | 本期验证强度 |
|---|---|---|---|
| atom（首选） | `https://github.com/{repo}/releases.atom` | 公开、无配额、无需 key | **结构级**（手写夹具，非抓取字节） |
| REST（兜底） | `https://api.github.com/repos/{repo}/releases?per_page=n` | 未认证 **60 次/小时/IP**（`github_releases.py:11`） | **真实响应**（19369 B，3 条 release） |

为什么值得单独一个适配器：feed 适配器能跑，但会把 `tag`、`prerelease`、release notes 正文全部抹平，
而这三样正是"哪个版本上了什么"的全部信息。

### 3.1 REST 真实样本的字段（`github_flask_releases_rest.json`）

| 字段 | 实测值 | 断言位置 |
|---|---|---|
| `channel` / `repo` | `rest` / `pallets/flask` | `test_github_releases_rest_real_sample` |
| 条目数 | 3 | 同上 `len(res.items) == 3` |
| `tag` | `3.1.3` | 同上 |
| `published_at` | 非空，年份 2026 | 同上 |
| `prerelease` / `prerelease_known` | `False` / `True` | 同上（REST 有该字段，所以"知道"） |
| `summary` | 以 `This is the Flask 3.1.3` 开头（正文摘要上限 600 字符，`BODY_SUMMARY_CHARS`） | 同上 |
| `url` | 以 `/releases/tag/3.1.3` 结尾 | 同上 |

### 3.2 atom 通道：没有字段就记 `None`，不猜

`releases.atom` **不含** `prerelease`。因此 atom 通道：

| 行为 | 实现 | 断言 |
|---|---|---|
| 解析 tag / 时间 | 复用 feedparser + `_tag_from()` | `[i.raw["tag"] …] == ["3.1.3","3.1.2","3.1.1"]` |
| `prerelease` 记 `None` | `parse_releases_atom()` 不产出该键 | `res.items[0].raw["prerelease"] is None` |
| `prerelease_known` 记 `False` | 同上 | `…["prerelease_known"] is False` |
| 留一条可审计 issue | `PRERELEASE_UNKNOWN` | `any(i["code"]=="PRERELEASE_UNKNOWN")` |

**明确不做的事**：不从标题里的 `-rc` / `-beta` / `-alpha` 反推"这是预发布"。
理由不是保守，而是这类反推在真实仓库里会误判（`v2.0.0-rc` 之外的命名习惯太多），
而下游（准入/告警/事件）会把 `prerelease` 当成"这个版本要不要上线"的判据——
猜错一次就是一次错误发布。宁可 `None` + issue，让人看得见"这里我们不知道"。

`repo` 解析覆盖三种输入形态（`parse_repo`）：`github.com/{org}/{repo}[/releases]`、
`api.github.com/repos/{org}/{repo}/releases`、`*.githubusercontent.com/{org}/{repo}`；
解析不出即 `REPO_NOT_RESOLVED`，不返回空条目。

---

## §4 更新日志差分适配器（`content_types=changelog|release_notes`）

目标场景：`developers.openai.com/api/docs/changelog`、`api-docs.deepseek.com/updates/` 这类
**既没有 feed、也没有 API** 的官方文档页（Gemini 交付表里 18 个源，`changelog_diff.py:4-8`）。
通用 HTML 列表只能得到一堆导航链接，既判断不了"有没有更新"，也回答不了"更新了什么"。

### 4.1 三步语义与三态游标

| 步骤 | 做什么 | 实现 |
|---|---|---|
| 1 抓取 | 抓页面 → **复用 `html` 适配器的提取瀑布**（不另造第二套） | `changelog_diff.py` 内 `extract_content()` |
| 2 规范化 | `NFKC → 标点归空 → 折叠空白 → 小写` 后取 `exact_hash`；另取行级 `blake2b(4B)` 指纹 | `normalize_text/exact_hash/line_hash`（`changelog_diff.py:50-66`） |
| 3 比较 | 与 `cursor` 里的上次指纹比：**只在变化时产出 1 条** | `build_cursor/parse_cursor`（`:76-110`） |

| 状态 | 结果 | 断言 |
|---|---|---|
| 首次抓取（无 cursor） | 1 条 `mode="baseline"` 记录 + 游标 | `len(first.items)==1`、`items[0].raw["mode"]=="baseline"` |
| 无变化 | **0 条**，`not_modified=True`、`note="unchanged"`，但 `levels["sample_parsed"] is True`（页面确实解析成功，不是塌陷） | `same.items == []` |
| 有变化 | **恰好 1 条**：`changed=True`、`chars_delta>0`、`added_lines` 含 `2026-11-28 · v1.5.0`、`first_change_line==1`、前后片段都在 | `len(changed.items)==1` |

游标是**自包含字符串**：`MAX_CURSOR_CHARS = 280`（生产列 `registry_sources.cursor` 是 `String(300)`，
留 20 字符余量），测试断言 `len(cursor) <= 300` 且 `<= MAX_CURSOR_CHARS`，且 `json.loads(cursor)["v"] == 1`。
状态**不写库**，只在 `AdapterContext.cursor` 里流转。

### 4.2 两条已知代价（写在模块 docstring 里，不藏）

| 代价 | 现象 | 证据 |
|---|---|---|
| 窗口外的移动无法逐行归因 | 只能看 `chars_delta` / `nlines_delta` | `test_changelog_diff_removed_line_detected_from_cursor_window` 的 docstring |
| 窗口内行文本被截断 | 实测容量下约 **20 字符/行**，added/removed 摘要是**前缀级** | 同上：`line.startswith("Deprecated the")` 才能匹配 |

删除检测因此写成"前缀匹配"而不是全文匹配——这是**能力边界**，不是 bug；
要整行就退到 `html_detail` 存快照（`DEGRADATION_TARGET["changelog_diff"]="html_detail"`）。

另外两个实现细节：trafilatura 的 YAML 元数据头**不参与指纹**（否则"无变化"永远判不中，
`not any(line.startswith("fingerprint:"))`）；适配器**不需要 DB**（状态只在 cursor）。

---

## §5 `json_generic` 强化：7 项缺口与修法

全部只在"有声明映射"的前提下生效，**不引入新的猜测**（`json_generic.py:4-9`）。

| # | 缺口（v0.6 基线形态） | 修法 | 代码位置 | 测试名 |
|---|---|---|---|---|
| 1 | 只支持点号路径，`[meta,[rows]]` 数组套数组取不到（09 §3.2 点名的 World Bank 反例） | JSONPath-lite：`$.a.b[0].c`、`$[1]`、`[1][2]`；根是数组套数组时按"唯一候选"自动解包并留 issue `RECORD_ARRAY_UNWRAPPED` | `parse_path/resolve_path/find_record_lists`（`:60-140`） | `test_json_array_in_array_explicit_and_auto_unwrap` |
| 2 | 字段名是业务黑话，一个键对不上就整条废掉 | `title_field: ["title_s","name","metadata.title"]` 按声明顺序取第一个非空 | `_record_field` + 别名列表 | `test_json_dot_path_aliases_record_nested_and_raw_provenance` |
| 3 | 记录内部还有嵌套（`metadata.title`）无路可走 | 记录内点号路径独立可用 | 同上 | 同上（`_record_field({"metadata":{"title":"deep"}}, "metadata.title") == "deep"`） |
| 4 | 只取第一页，`page_size/max_pages` 声明无效 | `pagination: {kind: offset\|cursor\|page, param, size_param, page_size, max_pages}`；预算耗尽不是错误，停在该页并记 `stop_reason=REQUEST_BUDGET` | `_paginate`（`:680-760`） | `test_json_pagination_offset_stops_at_budget`（`pages_fetched==2`、`len(http.calls)==2`） |
| 5 | 时间只认 ISO，`"2025"`/epoch/`29/11/2026` 全部丢失 | `date_format: iso\|epoch\|epoch_ms\|yyyymmdd\|custom:%d/%m/%Y`；非法日期只记 `DATE_PARSE_FAILED`，**不填采集时间** | 时间解析段 | `test_json_date_formats_iso_epoch_yyyymmdd_custom` |
| 6 | 单位/周期被丢弃，数值失去语义 | `unit_field`/`period_field` → 进 `item.raw` 与 `results.raw["passthrough"]["unit_coverage"]` | 映射段 | 别名测试（`unit=="USD"`、`period=="2026M11"`、`unit_coverage==0.5`） |
| 7 | 落库只剩键名，事后无法复核 | 每条记录保留 `raw["record"]`（裁剪：≤40 键、字符串 ≤400 字符）与 `raw["record_keys"]` | `RAW_RECORD_MAX_KEYS/STR`（`:51-52`） | 别名测试（`raw["record"]["metadata"] == {"title":"Nested A"}`） |
| 8（附加） | 统计载荷被硬渲染成"一条文章" | 识别出 SDMX/JSON-stat 即交给 `sdmx`，并记 issue `STATS_PAYLOAD` | `:588-600` | `test_json_adapter_delegates_stats_payload_instead_of_rendering_articles` |

补充：缺字段时**只产 issue 不崩**（`FIELD_MISSING`），条目照常渲染——
`test_json_missing_fields_produce_issues_not_crash` 断言 `res.items` 非空且 `error_type in (None,"PARSE")`。

---

## §6 HTML / 多语言（编码链 + 日期瀑布）

### 6.1 编码链：为什么不能只信 header

`html.py:55-56` 的候选链共 **12 种编码**：
`utf-8, utf-8-sig, cp1252, iso-8859-15, gb18030, big5, shift_jis, cp932, euc-jp, euc-kr, utf-16-le, utf-16-be`。

候选**生成顺序**（`decode_html_bytes()`，`html.py:89-150`）：
BOM → header `charset` → 正文 `<meta charset>`（扫前 8 KiB）→ `charset_normalizer` 猜测 → 通用候选链。
每个候选各解一次，按三项证据打分取最优：U+FFFD 替换符（硬错）、`MOJIBAKE_MARKERS` 特征串、
以及"解出 CJK/假名/谚文"的小额减分；**零瑕疵即提前停止**（不无谓解码）。

| 现实原因 | 说明 |
|---|---|
| ja/ko/zh 站大量页面 header 无 charset 或 meta 声明在 4 KB 之后 | 只信 header 会整篇乱码 |
| de/fr/es 站常写 `charset=iso-8859-1`，实际是 cp1252（0x80–0x9F 区间） | `CHARSET_ALIASES` 把 `iso-8859-1/latin-1` 统一成 cp1252 |

测试 `test_html_decode_chain_multilang_no_mojibake`：6 组样本（euc-jp / shift_jis / euc-kr / cp1252 /
utf-8(fr) / utf-8(es)），断言目标子串出现、**无 U+FFFD**、且 `evidence` 里有 `picked=`。

### 6.2 日期：8 类正则 + ISO，14 条样例

`LOCALIZED_DATE_PATTERNS`（`html.py:190-211`）8 种形态：`ja_kanji`（含 `(日) 10時30分`）、
`ko_hangul`、`y_dot_m_dot_d`、`d_dot_m_dot_y`、`d_slash_m_slash_y`、`y_slash_m_slash_d`、
`d_month_y`（29 Nov 2026 / 29 novembre 2026 / 29. November 2026 / 29 de noviembre de 2026）、
`month_d_y`（Nov 29, 2026）。加上 `_ISO_FULL`（含可选时分与时区）= **9 类**。
月名表覆盖 4 种语言：`en / fr / de / es`（`_MONTHS`，`html.py:154-168`）。

`test_localized_date_formats_at_least_eight` 用 **14 条**样例逐一断言到 `2026-11-29`，
并额外证明：日式排版时分保真（`(10, 30)`）、`05/11/2026` 标 `ambiguous=True`、
`"没有日期的正文"` 返回 `None`。歧义格式**显式标注**，不静默替人决定日月顺序。

### 6.3 为什么**不**做语言检测堆叠

曾经考虑过"先 `langdetect` 判语言 → 再选日期格式"。没有做，理由是三条，且都能在代码里验证：

| 理由 | 依据 |
|---|---|
| 日期歧义不靠语言也能解 | `parse_localized_date(day_first=True)` 由**调用方按站点配置**决定；`ambiguous=True` 把"我们不确定"如实传出（`html.py:214-221`） |
| 仓内语言检测只按标题/文本打分，短文本不稳定 | `processing.text.detect_language` 现有用法都是"一次长标题/摘要"（`adapters/feed.py:233`、`registry/ingest_bridge.py:441`），用在"29/11"这种 5 字符片段上没有可靠依据 |
| 加一层猜会把错误变成不可归因的错误 | 现在是"格式没命中 → 继续试下一个格式 → 全失败就返回 `None`"；堆叠后变成"语言判错 → 选错格式 → 得到一个错日期"，比没有日期更糟 |

替代方案是**把不确定性外化**：歧义标注 + `language` 字段（能判就带上），让上层用站点配置收敛。

---

## §7 适配器选择与降级路径（`map.py`）

### 7.1 三张表（都在 `adapters/map.py`，都可审计）

| 表 | 行数 | 语义 | 谁消费 |
|---|---|---|---|
| `KIND_TO_ADAPTER`（`:20-39`） | **16** | 声明 kind → 适配器 kind（13 既有 + 3 新增） | `normalize_kind()` / 调度 / 探测 |
| `DEGRADATION` + `DEGRADATION_TARGET`（`:56-88`） | **12** | 适配器 kind → 退化路径名 → 下一选择 | 漂移处置、`source_detail_extra.degradation_path` |
| `CONTENT_TYPE_TO_ADAPTER`（`:113-129`） + `HOST_TO_ADAPTER`（`:132-135`） | 15 + 2 | 交付表 `content_types` / URL 主机 → 推荐适配器（**软映射，只建议不改配置**） | `recommend_adapter()` / 维护脚本 |

`kind_table()` 与 `adapter_table()` 的区别：前者是"声明 kind → 适配器"（与
`service.SOURCE_KINDS` **锁死同长**），后者是"适配器 → 退化"（可成长，当前 **12 行**，含
`api_auth` 等没有独立声明 kind 的适配器）。

### 7.2 表长 13 → 16（本期唯一的契约变更）

| 位置 | 变更 | 证据 |
|---|---|---|
| `service.SOURCE_KINDS`（`service.py:32-37`） | 13 → **16**（新增 `sdmx`、`github_releases`、`changelog_diff`） | `len(service.SOURCE_KINDS) == 16` |
| `service.ADAPTER_NAMES`（`service.py:51-54`） | 追加同三个名字 | 同上文件 |
| `map.KIND_TO_ADAPTER` | 追加三行 | `kind_table()` 16 行 |
| 测试闸门 | `len(adapters.kind_table()) == len(service.SOURCE_KINDS) == 16`，且两边不一致即失败 | `test_map_wires_new_adapters_with_degradation_paths` |

为什么必须锁死同长：`import_service` 会按 `SOURCE_KINDS` 校验 `endpoint_kind`，
若两边不一致，导入会写入调度器不认识的值——这类"两个模块各说一套"正是 v0.6 审计 P0-1 的成因。

### 7.3 降级路径（唯一允许的链路）

| 适配器 | `degradation_path` | `degradation_target` | 完整链路 |
|---|---|---|---|
| `sdmx` | `sdmx_to_json` | `json` | sdmx → json → html_list |
| `github_releases` | `github_releases_to_atom` | `feed` | releases.atom → REST → 通用 feed → HTML 列表 |
| `changelog_diff` | `changelog_diff_to_html_detail` | `html_detail` | 差分 → 存最新快照（不做 diff） |
| `json` | `json_to_html_list` | `html_list` | json → html_list |
| `manual` | `None` | `None` | 已无更弱路径（测试据此白名单） |

`recommend_adapter()` 的判定顺序是 **URL 主机 > `content_types` > 无建议**，且**只建议、不改配置**：
`github.com` 主机命中 → `github_releases`（`reason="url_host=github.com"`）；
`sdmx_api/time_series_api/statistical_database` → `sdmx`；`changelog/release_notes/api_updates` → `changelog_diff`。
另有一条硬性质：`test_all_adapters_declare_degradation_and_runtime_availability` 要求
**每个已注册适配器都声明 `degradation_path` 与 `runtime_available`**（`manual` 例外），
避免"适配器报错但没人知道下一步"的空转。

**代码注释陈旧（如实记录）**：`map.py:42-49` 与 `:194-195` 的注释仍写着"这 3 个 kind **不在**
`service.SOURCE_KINDS`（13 个）"——那是本文件写就时的状态；lead 侧随后按 `:48-49` 的要求单点登记，
现在已是 16/16 一致（测试断言为准）。注释与事实的这处偏差保留原样，作为"谁在什么时候改了什么"的痕迹。

---

## §8 未实现的接口与理由（实现者判断，逐条可查）

| # | 未实现 | 为什么不做 | 依据 |
|---|---|---|---|
| 1 | OECD SDMX 端点适配（dataflow 版本探测） | 3 次尝试全失败（2×404 / 1×406），**没有可用样本就不能写解析器**，否则等于按文档猜结构 | `adapter_samples/requests.jsonl` 第 4/7/11 行 |
| 2 | `github_releases` 的 atom 通道"稳定可用"结论 | 出口到 `github.com` 超时，一个字节都没收到；只做了结构级验证 | `adapter_samples/README.md` §"关于 atom 夹具" |
| 3 | `changelog_diff` 的整页行表存档（跨游标窗口的逐行归因） | `registry_sources.cursor` 是 `String(300)`，整页行表放不下；扩列属契约变更，不在本期 | `changelog_diff.py:17-22`、`MAX_CURSOR_CHARS=280` |
| 4 | Playwright 渲染的 `page.route()` 接线 | 渲染子请求守卫的**判定**（`guards.route_guard` / `SubrequestBudget`）已就绪，但适配器侧接线属另一文件；未接线即保持禁用 | `guards.py:79-90`、`js_render.py:4` |
| 5 | `json_generic` 的 cursor 分页"真实样本验证" | 实现已有（`json_generic.py:714-756`），但没有一条真实 API 的 cursor 样本，测试只覆盖 offset | `test_v06_1_adapters.py` §1 五例 |
| 6 | 语言检测驱动的日期格式选择 | 见 §6.3 三条理由（短文本不可判、错误更不可归因） | `html.py:214-221` |
| 7 | 统计源的 CSV/Parquet 直采与 catalog 两段式发现 | 09 §3.2 已记为"必须先探 catalog"；本期只做"响应已到手"的解析，不做目录发现 | `09_ADAPTER_RECOMMENDATIONS.md` §2、§3.2 |
| 8 | 把 SDMX 的维度元数据（codelist/attribute 全表）落库 | 数据点已带 `series_key` 与 `unit/status`，足以支撑"可读可做主键"；全量元数据属另一层（目录服务），不做半成品 | `sdmx.py:91-130` |

---

## §9 回归证据

### 9.1 pytest 计数（本机实测，2026-11-29）

| 范围 | 结果 | 命令 |
|---|---|---|
| 适配器离线回归 | **23 passed, 1 warning in 0.62s** | `pytest tests/test_v06_1_adapters.py -q` |
| 安全加固离线回归 | **23 passed in 11.23s** | `pytest tests/test_v06_1_security.py -q` |
| 接入桥（`ingest_bridge`） | 9 例 | `tests/test_v06_1_ingest.py` |
| v0.6 审计修复回归 | 8 例（含参数化） | `tests/test_v06_security_fixes.py` |
| **全量** | **355 passed, 133 warnings in 119.82s** | `pytest tests -q` |

适配器测试按模块分布：`json_generic` 6、`sdmx` 5（+1 例跨模块分流）、`github_releases` 3、
`changelog_diff` 3、`html` 3、`map` 3 = **23**。
全部**不发网络请求**：语料缺失时 `pytest.skip` 而不是假装通过（`test_v06_1_adapters.py:34-38`）。

### 9.2 真实样本清单（`research/v0.6.1/adapter_samples/`）

| 文件 | 字节 | 来源 | 抓取时间(UTC) | 真实性 |
|---|---|---|---|---|
| `ecb_sdmx_ml.xml` | 2417 | `data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?…&format=genericdata` | 12:10:15Z | 真实抓取 |
| `ecb_sdmx_json.json` | 3064 | 同上 `&format=jsondata` | 12:10:19Z | 真实抓取 |
| `eurostat_jsonstat.json` | 27049 | `ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nama_10_gdp?geo=DE&time=2023&format=JSON` | 12:08:11Z | 真实抓取 |
| `worldbank_indicator.json` | 712 | `api.worldbank.org/v2/country/DE/indicator/NY.GDP.MKTP.CD?format=json&per_page=3` | 12:15Z | 真实抓取 |
| `github_flask_releases_rest.json` | 19369 | `api.github.com/repos/pallets/flask/releases?per_page=3` | 12:12Z | 真实抓取 |
| `github_flask_releases_atom_fixture.atom` | 2896 | 手写夹具（按真实 atom 结构对齐 3 个 release） | — | **非抓取** |

`requests.jsonl` 共 **20 条**请求记录，覆盖 6 个主机。逐主机实测结果（本文按 jsonl 复算，
与 README §2 的汇总有一处差异，已在 §9.3 说明）：

| 主机 | 记录 | 结果 |
|---|---|---|
| `api.worldbank.org` | 4 | 1×RemoteProtocolError（连接中断）、2×429（Cloudflare 挑战）、1×200（712 B 存档） |
| `ec.europa.eu` | 3 | 2×406（14 B）、1×200（27049 B 存档） |
| `sdmx.oecd.org` | 3 | 2×404（65 B）、1×406（111 B） |
| `github.com` | 6 | 2×本地 TypeError、1×RemoteProtocolError、3×ConnectTimeout —— **零字节** |
| `api.github.com` | 2 | 1×本地 TypeError（未发出）、1×200（19369 B 存档） |
| `data-api.ecb.europa.eu` | 2 | 2×200（2417 B + 3064 B） |

### 9.3 证据口径说明（三处必须写清）

1. **真实出网请求约 17 次**（含一次落盘前连通性探测），略超"≤15 次"预算；
   超出部分是 World Bank 3 次重试与 OECD 3 次格式试探（`README.md` §2）。
2. **`github.com` 的 6 条里 2 条是脚本 bug**（`httpx.get(http2=…)` 非法参数），**没有产生网络请求**；
   README 汇总写作"3×本地 TypeError"，jsonl 实际是 2×TypeError + 1×RemoteProtocolError，
   本文以 jsonl 为准。
3. `stage_c_final.json` 与 `gemini_live_probe.jsonl` 是**同一批 251 源的两个快照**（首轮 / 端点修正后），
   "声明 json_api 实测 HTML"在两份归档里分别是 62 / 76 条；正文统一引用首轮 62 条，
   需要修正后口径时单独标注归档文件名。

### 9.4 复现命令（Windows / PowerShell）

```powershell
cd E:\Work\search\information-workbench\backend
$env:PYTHONPATH = "."
$py = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"

& $py -X utf8 -m pytest tests/test_v06_1_adapters.py -q      # 期望 23 passed
& $py -X utf8 -m pytest tests/test_v06_1_security.py -q      # 期望 23 passed
& $py -X utf8 -m pytest tests -q                             # 期望 355 passed

# 重新抓样本（会追加 requests.jsonl；先确认限速与预算，同主机间隔 ≥2.5s）
& $py -X utf8 ..\research\v0.6.1\adapter_samples\_fetch_samples.py
```

`_fetch_samples.py` / `_fetch_github.py` 只是**证据生成器**，不进入生产代码路径。
