# v0.6.1 适配器真实样本（证据目录）

本目录是 `backend/app/registry/adapters/{sdmx,github_releases,changelog_diff,json_generic,html}.py`
的**离线回归语料**来源。测试 `backend/tests/test_v06_1_adapters.py` 只读这里的文件，不发任何网络请求。

## 1. 存盘样本

| 文件 | 字节 | 来源 URL | 抓取时间(UTC) | 用途 |
|---|---|---|---|---|
| `ecb_sdmx_ml.xml` | 2417 | `data-api.ecb.europa.eu/service/data/EXR/D.USD.EUR.SP00.A?startPeriod=2024-01-02&endPeriod=2024-01-02&format=genericdata` | 2026-11-29T12:10:15Z | **SDMX-ML 2.1 GenericData**（Series/Obs/属性） |
| `ecb_sdmx_json.json` | 3064 | 同上 `&format=jsondata` | 2026-11-29T12:10:19Z | **SDMX-JSON 1.0/2.0**（`dataSets[].series` + `structure.dimensions`） |
| `eurostat_jsonstat.json` | 27049 | `ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/nama_10_gdp?geo=DE&time=2023&format=JSON` | 2026-11-29T12:08:11Z | **JSON-stat 2.0**（Eurostat 统计数据集） |
| `worldbank_indicator.json` | 712 | `api.worldbank.org/v2/country/DE/indicator/NY.GDP.MKTP.CD?format=json&per_page=3` | 2026-11-29T12:15Z | `[meta, [rows]]` **数组套数组**（09 文档 §3.2 点名的反例形态） |
| `github_flask_releases_rest.json` | 19369 | `api.github.com/repos/pallets/flask/releases?per_page=3` | 2026-11-29T12:12Z | GitHub Releases **REST** 通道 |
| `github_flask_releases_atom_fixture.atom` | — | **非抓取**（见下） | — | `releases.atom` 解析路径的离线夹具 |

### 关于 atom 夹具（必须看清楚）
本机出口到 `github.com` 在取样本期间 **4 次 ConnectTimeout**（一个字节都没收到），
而 `api.github.com` 正常。所以 `releases.atom` 通道**没有真实字节证据**，
`github_flask_releases_atom_fixture.atom` 是按 GitHub 实际 atom 结构手写的夹具
（条目内容与真实 REST 响应对应的 3 个 release 对齐，便于交叉验证 tag/时间）。
**结论：`github_releases` 的 REST 通道 = 真实验证通过；atom 通道 = 仅结构级验证。**
不得据此宣称"atom 通道稳定可用"。

## 2. 请求清单（`requests.jsonl`，20 条记录）

统计（详见 jsonl 每条的 url/requested_at/status/bytes）：

| 主机 | 记录数 | 结果 |
|---|---|---|
| `api.worldbank.org` | 4 | 1×连接中断、2×429（Cloudflare 挑战，因脚本加了伪造 `From` 头）、1×200（存档） |
| `ec.europa.eu` | 3 | 2×406（`format=SDMX` 需要 SDMX 版本化 Accept，仍未取到 ML）、1×200（JSON-stat 存档） |
| `sdmx.oecd.org` | 3 | 2×404（dataflow 版本对不上）、1×406（该端点不接受 `format=jsondata`） |
| `github.com` | 6 | 2×本地 TypeError（未发出请求，脚本参数 bug）、2×ConnectTimeout、2×RemoteProtocolError（服务端断开） |
| `api.github.com` | 2 | 1×本地 TypeError（未发出）、1×200（存档） |
| `data-api.ecb.europa.eu` | 2 | 2×200（SDMX-ML + SDMX-JSON 存档） |

**诚实说明（超出预算的部分不隐瞒）**：
- 真实发出的 HTTP 请求约 **17 次**（含 1 次在脚本落盘前做的连通性探测），略超任务书"≤15 次"；
  超出的部分是 World Bank 的 3 次重试与 OECD 的 3 次格式试探（都是 65 B–6.5 KB 的极小响应）。
- `github.com` 的 2 次与 `api.github.com` 的 1 次是脚本 bug（`httpx.get(http2=...)` 非法参数）
  造成的本地异常，**没有产生网络请求**。
- 同主机两次请求间隔 ≥2.5 s；每个数据集都带过滤条件（1 国家 / 1 时段 / per_page=3），
  没有拉整表；没有任何绕过 robots/WAF 的行为（World Bank 的 429 是 Cloudflare 的 JS 挑战，
  重试时去掉了伪造头，拿到正常 200 后立即停止）。

## 3. 解析结果（`sdmx`）

- `ecb_sdmx_json.json` → 1 个数据点：`Exchange Rates · 2024-01-02 = 1.0956 USD · 99Q1=100`，
  `status=A`（正常值），`published_at=2026-11-29T12:10:21Z`（`header.prepared`），
  `series_key={FREQ:D, CURRENCY:USD, CURRENCY_DENOM:EUR, EXR_TYPE:SP00, EXR_SUFFIX:A}`。
- `ecb_sdmx_ml.xml` → 同一条观测：`1.0956`，`unit=USD · 99Q1=100`，`OBS_STATUS=A`，
  `Prepared=2026-11-29T12:10:20Z`；`indicator` 取 `TITLE` 属性
  （`US dollar/Euro ECB reference exchange rate`）。
- `eurostat_jsonstat.json` → 804 个观测（维度 `freq/unit/na_item/geo/time`），
  例：`Value added, gross · Germany · 2023 = 2,649,487.5 Chain linked volumes (2005), million euro`，
  `status=p`（provisional → `revision_flag=True`），`published_at=2026-11-27T22:00:00Z`（`updated`）。

## 4. 复现方式

```powershell
cd backend
$env:PYTHONPATH="."
..\.venv\Scripts\python.exe -X utf8 -m pytest tests/test_v06_1_adapters.py -q
# 重新抓取（会追加 requests.jsonl；请先确认限速与预算）
..\.venv\Scripts\python.exe -X utf8 ..\research\v0.6.1\adapter_samples\_fetch_samples.py
```
`_fetch_samples.py` / `_fetch_github.py` 只是证据生成器，不进入生产代码。

> 审计备注（2026-11-29）：本表原先写成 github.com「3×TypeError + 3×ConnectTimeout」，与 `requests.jsonl` 实录不符；已按台账更正为 2×TypeError + 2×ConnectTimeout + 2×RemoteProtocolError。
