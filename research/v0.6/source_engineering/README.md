# research/v0.6/source_engineering — 信息源验证工具箱

本目录是 v0.6「信息源数据工程与采集可行性研究」的全部实验代码、样本清单、原始记录与冻结语料。
**不包含也不会修改生产后端/前端代码。**

```
research/v0.6/source_engineering/
├── src/se_v06/                 可复用的验证库（13 个模块，见 §2）
├── sources/candidates_v06.json  Stage B 实验样本清单（141 个官方入口，10 个领域）
├── records/                    原始实验记录（JSONL / CSV / 汇总 JSON / 日志）
├── corpus/                     Stage D 冻结测试语料（manifest + 原始快照 + gold 文本）
├── experiments/
│   ├── stage_d/                正文提取适配器对比实验
│   └── stage_f/                调度与资源仿真（本地服务器，绝不对真实站点压测）
├── tests/test_se_v06.py        49 个离线自动化测试（不访问外网）
└── _notes/                     审计与阶段报告草稿（供 docs/v0.6/source_engineering/ 引用）
```

---

## 1. 环境

```powershell
# 专用实验环境（不要用生产 .venv）
$v = "E:\Work\search\_work\venvs\v06"
python -m venv $v
& "$v\Scripts\python.exe" -m pip install feedparser lxml beautifulsoup4 trafilatura readability-lxml `
    pymupdf requests httpx pandas jsonschema charset-normalizer htmldate pytest pytest-xdist psutil playwright
& "$v\Scripts\python.exe" -m playwright install chromium   # 仅 Stage D 的 JS 渲染实验需要

$env:PYTHONPATH = "E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
```

依赖版本（实测通过）：`trafilatura 2.4.0`、`readability-lxml 0.9`、`pymupdf 2.2`、`feedparser 6.0.14`、`lxml 6.2.0`、`beautifulsoup4 4.15`、`playwright` + Chromium headless shell 159。

---

## 2. 模块一览

| 模块 | 职责 | 关键 API |
|---|---|---|
| `safety.py` | SSRF 防护、robots.txt 合规判定 | `assert_safe_url`, `is_public_ip`, `check_robots` |
| `fetch.py` | 受控 HTTP（限速/重试/重定向复检/ETag/体积上限） | `HttpClient.get`, `HostRateLimiter` |
| `detect.py` | 格式与编码识别、鉴权要求识别 | `sniff_format`, `decode_bytes`, `detect_api_auth_requirement` |
| `feeds.py` | RSS/Atom/RDF 解析与字段覆盖率 | `parse_feed`, `detect_feed_in_html` |
| `sitemap.py` | sitemap / sitemapindex 解析 | `parse_sitemap`, `discover_from_robots` |
| `html_extract.py` | 四个正文提取适配器 + 质量指纹 | `extract_trafilatura`, `extract_readability`, `extract_bs4_heuristic`, `extract_selector` |
| `pdf_extract.py` | PDF 文本/元数据/表格/日期线索 | `extract_pdf` |
| `dates.py` | 发布时间八级瀑布 | `extract_date_from_html` |
| `fingerprint.py` | 精确/近似重复与变化检测 | `exact_hash`, `simhash64`, `compare`, `content_digest_for_change` |
| `registry.py` | 六层身份、URL 规范化、镜像发现、独立性计数、质量评分 | `normalize_url`, `make_id`, `independence_count`, `quality_score` |
| `probe.py` | 单源五级探测流水线 | `Candidate`, `probe_candidate` |
| `report.py` | 记录聚合与导出 | `summarize`, `write_csv`, `markdown_table` |
| `gemini_validate.py` | Stage G 批量校验（schema/语义/重复/冲突/排序/增量） | `validate_file`, `validate_records` |
| `registry_build.py` | 实测记录 → 登记表（07/08 交付物） | `build`, `to_csv` |
| `cli.py` | 命令行 | `probe` / `benchmark` / `summarize` / `validate` |

---

## 3. 常用命令

### 3.1 单源探测

```powershell
& $py -m se_v06.cli probe --url https://rss.arxiv.org/rss/cs.AI --kind rss
```

输出完整 JSON 记录（DNS、robots、请求、格式、解析、详情页正文与日期、五级判定、推荐策略）。
退出码：`0` = 取到样本；`2` = 未取到样本（可用于 CI 断言）。

### 3.2 批量基准

```powershell
& $py -m se_v06.cli benchmark `
    --registry sources/candidates_v06.json `
    --out records/bench_run2.jsonl `
    --concurrency 6 --min-interval 2.0 `
    --snapshot-out records/bench_run2_snapshots.json
```

- 每源最多 2 次请求（端点 + 1 篇详情）+ 1 次 robots.txt；
- 同主机最小间隔 2.0s（硬下限 1.0s），全局并发 6；
- 中断可续跑：`--only-id` 指定重测；日志实时落 `records/*.log`。

### 3.3 聚合

```powershell
& $py -m se_v06.cli summarize --records records/bench_run2.jsonl `
    --out-json records/bench_run2_summary.json `
    --out-csv  records/bench_run2.csv `
    --out-md   records/bench_run2_summary.md
```

### 3.4 生成登记表（07/08）

```powershell
& $py -m se_v06.registry_build
```

### 3.5 Stage G：批量校验外部交付（Gemini JSON/CSV）

```powershell
& $py -m se_v06.cli validate `
    --schema ..\..\docs\v0.6\source_engineering\06_SOURCE_REGISTRY_SCHEMA.json `
    --data   incoming\gemini_sources.json `
    --resume-state records/gemini_validation/state.json `
    --out-dir records/gemini_validation
```

产物：

| 文件 | 内容 |
|---|---|
| `SUMMARY.json` | 记录数 / error / warning / 重复组 / 冲突组 / 待探测任务数 |
| `validation_issues.jsonl` | 逐条问题（severity, code, candidate_id, field, message） |
| `probe_tasks.jsonl` | **可直接喂给 `benchmark --registry`** 的探测任务 |
| `manual_review.csv` | 人工复核空表（含 review_result / reviewer / reviewed_at 列） |
| `ranked_core_sources.csv` | 核心来源候选排序（质量分 × 探测能力） |
| `records_normalized.json` | 归一化后的记录（去内部指纹） |
| `state.json` | 增量指纹（内容未变则下次跳过重测） |

问题代码表（`code` 字段）：

| code | 严重度 | 含义 |
|---|---|---|
| `SCHEMA` | error | 不符合 `06_SOURCE_REGISTRY_SCHEMA.json` |
| `MISSING_FIELD` | error | 缺语义必填字段 |
| `URL_SCHEME` / `URL_HOST` / `URL_SPACE` | error/ warning | URL 非法 |
| `URL_IP_LITERAL` | warning | 用 IP 直连（镜像或临时入口嫌疑） |
| `NO_EVIDENCE` | error | `status=verified/active` 却无证据链接 |
| `KIND_FORMAT_MISMATCH` | error/ warning | 声明接入方式与实测格式不符 |
| `STATUS_UNSUPPORTED` / `STATUS_NO_METHOD` | error/ warning | 核验状态无支撑 |
| `LTS_OVERCLAIM` | warning | 单次探测声称长期稳定 |
| `DUPLICATE_ENDPOINT` | error | 同一入口重复登记 |
| `GROUP_REASON_MISSING` | warning | 分组但未写归并理由 |
| `ORG_MANY_PUBLISHERS` / `INDEPENDENCE_CUSTOM` | warning/ info | 身份需人工确认 |
| `UNCHANGED` | info | 内容指纹未变，可跳过重测 |

### 3.6 自测

```powershell
& $py -m pytest tests -q          # 49 passed（离线，不访问外网）
```

---

## 4. 合规红线（代码里已强制）

1. `safety.assert_safe_url` 阻止内网/保留地址与非法协议，**每次重定向都复检**；
2. `robots.txt` 显式 Disallow → 探测直接终止并记 `policy_blocked`；
3. `--min-interval` 硬下限 1.0s，防止把验证工具用成压测工具；
4. 每源最多 2 次请求，不遍历分页、不抓全站；
5. 付费墙/登录墙来源归入 `institutional / manual / blocked`，不做任何绕过；
6. **规模负载测试只能用 `experiments/stage_f/local_server.py`**，禁止指向真实站点。

---

## 5. 数据口径提醒

- `sample_parsed=true` **只代表"这一次探测可取到并解析出样本"**，不代表长期稳定；
- `lts_stable` 恒为 `null`；任何"稳定"结论都必须有 ≥2 次跨日证据；
- `status=active` 只能由生产侧在准入通过后写入，验证工具永不设置；
- 报告里引用比例时必须带分母（如"72/141"，而不是"51%"）。
