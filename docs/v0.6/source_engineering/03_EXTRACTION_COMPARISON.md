# 03 · 正文提取适配器对比实验（冻结语料）

> 交付件：本文件由 `research/v0.6/source_engineering/_notes/stage_d_extraction_report.md` 提升而来，
> 数字与结论全部来自 `research/v0.6/source_engineering/` 下的实测产物，未做人工估值。
> 复现入口：`experiments/stage_d/run_extraction_comparison.py`、`experiments/recheck_fix.py`。
>
> **修订记录（v0.6 交付前）**：§0 第 6 条列出的"trafilatura YAML 元数据头"缺陷已被修复，
> 修复后在同一冻结语料上复测，见本文 **§11**。修复使 trafilatura 的
> 可用率 0.944→0.833、完整度 0.775→0.689、精确度 0.843→**0.929**。
> 也就是说 §3/§4 表格中的 trafilatura 成绩**含有样板泄漏与长度虚增**，读数时必须以 §11 为准。
> **另一次更正（独立审计后）**：§3.1 的分母原写 `n=18`，与报告自己的排除规则矛盾（含 2 篇应排除的 JS 门户），
> 已按 `gold_include=True 且非 S9` 重算为 HTML `n=16`、PDF `n=4`、渲染 `n=2`，并废弃无法复算的"数字保留"旧列。更正后 trafilatura 的可用率是 1.000（不是 0.944）。

---
## 附：Stage D 实验全文（原始版本，含缺陷期数字）

- 实验日期：2026-11-29（快照时间以 `corpus/manifest.json` 的 `fetched_at` 为准）
- 工作目录：`research/v0.6/source_engineering/`
- 数据来源（本报告所有数字均出自这些文件，无人工估值）：
  - `corpus/manifest.json`（35 篇文档的 URL/状态/字节/sha256/分层/gold 块）
  - `corpus/gold/<id>.txt`（gold 正文）
  - `records/stage_d_extraction_results.jsonl`（171 行 = 文档 × 适配器）
  - `records/stage_d_summary.json`（聚合指标、失败分类）
  - `records/stage_d_runtime.json`（耗时/RSS/代码指纹）
  - `records/stage_d_render.json`（S7 静态 vs 渲染）
  - `records/stage_d_failure_quotes.json`（本报告引文的逐字出处）
  - `records/stage_d_fetch_accounting.json`（抓取账目）
  - `records/stage_d_toolkit_hashes.json`（冻结的适配器代码 sha256）

---

## 0. 结论摘要

1. **冻结语料 35 篇（31 HTML + 4 PDF，12.73 MB，5 种语言，9 个分层）**；构建共发 39 次正文请求 + 21 次 robots.txt 探测（20 个主机，同主机间隔 ≥2s）。
2. **内容层（S1–S8，n=22）可用率**：trafilatura **0.944**、bs4_heuristic 0.833、生产分层实现 0.682、readability 0.667；selector（人工选择器，上界参考）1.000。
   **平均完整度**：selector 1.000、trafilatura 0.775、bs4 0.683、readability 0.583、生产实现 0.485。
3. **反例层（S9，n=13）所有适配器都会误报**：trafilatura / bs4_heuristic / 生产实现各 **7/13**、selector 5/13、readability **1/13**。也就是说"≥300 字"这类阈值单独使用时不可靠。
4. **JS 渲染页（S7）静态 HTML 可见文本为 0（2 篇 Apple 文档、EU 数据门户）**；渲染后 5123–6896 字，trafilatura 完整度从 0.082 升到 **0.338**，但仍远低于人工选择器的 1.000。渲染的代价是 **5.1–47.1 秒/页**。
5. **生产分层实现在本语料内容层为 68.2%（可用率）/ 0.485（完整度），低于单独用 trafilatura（94.4% / 0.775）**。这不是"生产更差"的结论——两者的判定口径与语料都不同（见 §8），但足以说明 `55.56%` 这个数字不能再被当作"当前正文提取能力"的代表。
6. 发现两个**实现层缺陷**（可修）：① trafilatura 适配器的 `output_format="txt"` + `with_metadata=True` 会在正文前注入 YAML 元数据头（**29/31** 篇 HTML 都有），污染正文与长度；② 生产实现的 PDF 层依赖 pypdf/pdfminer/pdftotext，本环境只有 PyMuPDF，导致 **4/4 篇 PDF 得 0 分**（`extract.py` → `text.extract_pdf_text` 返回 `unsupported`）。

---

## 1. 方法与合规

### 1.1 采集（复用仓库 toolkit，不重写）

- 全部请求走 `se_v06.fetch.HttpClient(min_interval=2.0, retries=2, max_bytes=8MiB)`：
  SSRF 双重校验（首跳 + 每次重定向）、单主机最小间隔 **2.0s**（`HostRateLimiter` 内部 `max(1.0, ...)` 兜底）、串行执行、**不开并发**。
- 抓取前一律过 `se_v06.safety.check_robots`；robots.txt 探测包在同一个限速器里（`corpus_lib._rate_limited_robots_get`），结果按 origin 缓存在 `corpus/robots_cache.json`（每主机只探一次）。
- **robots 判定结果：全部 21 个 origin 均为 `allowed`**（`records/stage_d_fetch_accounting.json`）。因此没有出现"因 Disallow 而换页"的情况。
- snapshot 保存服务器原样字节（不做任何再编码、不再美化），`sha256` 落在 manifest。

### 1.2 抓取账目（任务书 ≤40 次外部抓取）

| 项目 | 数量 | 出处 |
|---|---|---|
| 正文请求（含失败尝试） | **39** | `stage_d_fetch_accounting.json:document_requests` |
| 成功落盘文档 | **35** | 同上 `documents_with_bytes` |
| robots.txt 探测 | 21（20 个主机，缓存复用） | 同上 `robots_probes` |
| 接触主机数 | 20 | 同上 `host_list` |
| 合计外部请求 | 60 | 同上 `total_external_requests` |

失败/异常（全部保留为证据，未重试绕过）：
- EUR-Lex 三个语言版 PDF：HTTP **202 + 0 字节**（反爬/异步挑战）→ 未绕过，改由美国 GPO 公法与 IRS 表格 PDF 补足 S6，已在 manifest note 中写明这是**替代**。
- `s9-gov-404`：故意请求不存在路径，gov.cn 返回 **200 但 0 字节**（软 404 / 空体）。
- `s8-fr-list`：gouvernement.fr 返回 **403**，响应体是二进制/乱码（保留为反例）。

> 说明：robots.txt 探测单列计数——它是任务书要求的前置合规动作、每主机仅一次且同样受限速器约束。若把两者合并计为"外部抓取"，总数是 60。

### 1.3 gold 标准怎么来的（决定这份对比是否诚实）

1. 对每篇 HTML 打印候选正文容器的 CSS 路径 + 字符数 + 首 3 行样本（`experiments/stage_d/probe_gold.py`）；
2. 由人眼看样本确认"这是正文而不是导航/侧栏/页脚"，再写进 `experiments/stage_d/gold_selectors.json`；
3. `experiments/stage_d/build_gold.py` 用该选择器抽文本 → `corpus/gold/<id>.txt`，并把 `{selector, gold_chars, gold_text_sha, verified_by, confidence, notes}` 写回 manifest；
4. 无法置信隔离正文的页面标 `low` 并**排除出准确率分母**。
5. PDF 的 gold = PyMuPDF 全文抽取长度，文档化为**上界**（`confidence=medium`）。

**空白归一化**：gold 与抽取文本都做 `re.sub(r"\s+", " ", t).strip()` 后再比长度。原因：不同适配器的换行粒度差 3 个数量级（selector 会把每个 `<td>` 拆成一行），不归一化的话"谁换行多谁就赢"。

| 分层 | 文档数 | gold confidence=high | medium | low（排除） |
|---|---|---|---|---|
| S1 中文政府/机构新闻详情 | 2 | 2 | 0 | 0 |
| S2 中文企业/公告（实为中文新闻站，见 §9） | 1 | 1 | 0 | 0 |
| S3 英文新闻/博客详情 | 3 | 3 | 0 | 0 |
| S4 学术摘要页（arXiv abs） | 3 | 0 | 3 | 0 |
| S5 表格密集型 | 2 | 2 | 0 | 0 |
| S6 PDF | 4 | 0 | 4 | 0 |
| S7 JS 渲染页 | 4 | 0 | 2 | 2 |
| S8 多语种（ja×2, fr） | 3 | 1 | 2 | 0 |
| S9 反例/低价值页 | 13 | 0 | 0 | 13 |
| **合计** | **35** | **9** | **11** | **15** |

**排除出准确率分母的 15 篇**（`stage_d_summary.json:corpus.excluded_ids`）：2 篇 JS 门户页（cninfo 首页、EU 数据门户——渲染后是列表/检索结果，没有单一正文）+ 13 篇 S9 反例（列表页/403/404/空壳）。它们仍参与"误报率"与"静态 vs 渲染"两个分析。

### 1.4 指标定义（精确版，与 `stage_d_summary.json:metric_definitions` 一致）

```
norm_text          = re.sub(r"\s+", " ", text).strip()
usable             = len(norm_text) >= 300  AND  nav_sentence_ratio <= 0.25
nav_sentence_ratio = 含导航词(NAV_WORDS)的句子数 / 句子总数
                     （句子按 [。！？] 与 [.!?]+空白 切分；表格这类无标点文本会合成一个大块）
completeness       = min(1.0, len(norm_text) / len(gold_norm_text))
raw_ratio          = len(norm_text) / len(gold_norm_text)         # 不截断
overshoot_frac     = max(0, len(norm_text)-len(gold)) / len(norm_text)
precision_proxy    = 1 - overshoot_frac                           # overshoot>1.15 记一次"样板泄漏"
numeric_recovery   = min(1.0, 抽取数字 token 数 / gold 数字 token 数)   # 表格/数值是否保住
table_retention    = 仅诊断：数字行数/gold 数字行数（行结构与 gold 不可比，勿单独引用）
title_ok           = 适配器标题 vs 页面 <title>（去站点后缀、小写）相等或互相包含
author_present     = 适配器是否给出作者（**只测"有没有"，不测对不对**）
date_ok            = 适配器自带日期 == gold_date（日粒度 UTC）；gold_date 由人从页面文字核对
```

> `usable` 为什么用句子级而不是行级：行级指标会把"把表格拆得细"误判成"导航噪声"。第一版用行级阈值时，连人工选择器（上界）都被判 35% 可用，属度量缺陷——已修正，修正方案与理由记在脚本 docstring 里。

### 1.5 被比较的适配器与代码冻结

| 适配器 | 来源 | 说明 |
|---|---|---|
| `trafilatura` | `se_v06.html_extract.extract_trafilatura` | 主适配器 |
| `readability` | `se_v06.html_extract.extract_readability` | readability-lxml 0.9 |
| `bs4_heuristic` | `se_v06.html_extract.extract_bs4_heuristic` | 自研块密度启发式（生产 L4 的形态） |
| `selector_oracle` | `se_v06.html_extract.extract_selector` | 用 gold 选择器算，**上界参考，不是可部署方案** |
| `playwright_render` | Playwright 渲染后的 DOM 再喂 trafilatura | 仅 S7 |
| `pdf_pymupdf8` / `pdf_pymupdf_full` | `se_v06.pdf_extract.extract_pdf` | 8 页默认上限 / 全文上界 |
| `production_layered` | **直接 import `backend.app.processing.extract.extract_article`** | 生产实现，未复制算法 |

**生产实现不需要复制**：`backend.app.processing.extract` 在本 venv（`_work/venvs/v06`）可独立 import（`records/stage_d_runtime.json:production_extractor_imported = true`）。因此本报告的生产侧数字来自**真实生产代码**，不是仿写。

**代码冻结（必须交代）**：Stage D 运行期间，同一工作区的其它并行实验在持续改写 `src/se_v06/`（实测 `fetch.py` 在 17:13 前后一度被以 GBK 往返写成乱码、随后又被替换为另一版本，字节数从 14684 → 15176 → 14442 变化）。为保证数字可复现，`experiments/stage_d/pin_toolkit.py` 把当时磁盘上的模块字节**原样复制**到 `experiments/stage_d/_pinned_toolkit/`，所有测量都从这份副本导入，sha256 见 `records/stage_d_toolkit_hashes.json`。冻结副本里 `HttpClient` 的 SSRF/限速/重试/体积上限逻辑经逐项核对仍在（`assert_safe_url`、`min_interval = max(1.0, ...)`、`MAX_BODY_BYTES`、`retries=2`）。

### 1.6 复现命令

```powershell
$env:PYTHONPATH="E:\Work\search\information-workbench;E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
$py="E:\Work\search\_work\venvs\v06\Scripts\python.exe"
cd E:\Work\search\information-workbench

& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\pin_toolkit.py        # 冻结适配器代码
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\build_corpus.py      # 抓取（会发网络请求，尊重 robots）
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\render_probe.py      # S7: Playwright 渲染
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\build_gold.py        # 生成 gold
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\run_extraction_comparison.py
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\fetch_accounting.py
& $py -X utf8 research\v0.6\source_engineering\experiments\stage_d\sample_failures.py
```

单篇重抓的命令逐条写在 `manifest.json` 每条记录的 `fetch_command` 字段里。

---

## 2. 语料构成

| 分层 | 篇数 | 语言 | 格式 | 主机（一手渠道） |
|---|---|---|---|---|
| S1 中文政府/机构新闻详情 | 2 | zh | HTML | stats.gov.cn |
| S2 中文新闻详情（公告页不可得，见 §9） | 1 | zh | HTML | news.cn |
| S3 英文新闻/博客详情 | 3 | en | HTML | openai.com、blogs.nvidia.com、science.nasa.gov |
| S4 学术摘要页 | 3 | en | HTML | arxiv.org（abs 页） |
| S5 表格密集型 | 2 | zh | HTML | stats.gov.cn（70 城房价表 12 个 `<table>`、固投表 4 个） |
| S6 PDF | 4 | en | PDF | arxiv.org（2）、govinfo.gov、irs.gov |
| S7 JS 渲染页 | 4 | en×3, zh×1 | HTML | developer.apple.com（2）、data.europa.eu、cninfo.com.cn |
| S8 多语种 | 3 | ja×2, fr | HTML | news.web.nhk（2）、french.news.cn |
| S9 反例/低价值页 | 13 | zh×6, en×4, fr×2, de×1, ja×1 | HTML | 各站列表页 + 1 个 403 + 1 个 404 + 1 个 JS 空壳街 |
| **合计** | **35** | en 17 / zh 11 / ja 3 / fr 3 / de 1 | HTML 31 / PDF 4 | 20 个主机 |

- 体积：**12.73 MB**（其中 govinfo 公法 PDF 2.69 MB、NHK 列表 1.22 MB、统计局房价表 1.39 MB）。
- 分层间极度不平衡：**S9 占 37%**，因为列表页同时承担"链接发现"职责（一个请求两种用途）。这一点在 §9 当作偏差交代，不能当作"网页总体"的无偏样本。
- 明细 35 行见附录 A。

---

## 3. 总体结果

### 3.1 内容层 S1–S8（准确率分母内：16 篇 HTML + 4 篇 PDF + 2 篇可渲染）

> **分母更正（审计后）**：初版此处写 `n=18`，与 `records/stage_d_summary.json:corpus.excluded_ids`
> 自身的排除规则不一致——那 18 篇里含 2 篇本应排除的文档（`s2-cninfo-home`、`s7-eu-data-portal`，
> 均为 JS 门户、无单一正文）。按"gold_include=True 且非 S9"重算，HTML 适配器的分母是 **16**。
> 下表 `n`、可用率、完整度、精确度、数字保留均已按 16/4/2 重算（源数据：`records/stage_d_extraction_results.jsonl`，
> 复算脚本逻辑见 `experiments/recheck_fix.py` 的筛选条件）。
> 原 `n=18` 版本的数字保留列（0.985/1.000/0.949/0.921/0.999）在同一批工件里**无法复算**，已废弃。

| 适配器 | n | 可用率 | 平均完整度 | 精确度 proxy | 数字保留 | 标题准确 | 作者存在 | 日期准确 | 中位耗时 |
|---|---|---|---|---|---|---|---|---|---|
| selector_oracle（上界） | 16 | **1.000** | **1.000** | 0.986 | 1.000 | – | 0.00 | 0.00 (n=13) | 15 ms |
| trafilatura（缺陷版，见 §11） | 16 | **1.000** | **0.863** | 0.823 | 0.774 | 0.94 | 0.28 | **1.00 (n=13)** | 40 ms |
| bs4_heuristic | 16 | 0.875 | 0.747 | 0.793 | 0.724 | **1.00** | 0.28 | 0.00 (n=13) | 14 ms |
| readability | 16 | 0.750 | 0.653 | 1.000 | 0.712 | **1.00** | 0.00 | 0.00 (n=13) | 19 ms |
| production_layered | 20 | 0.700 | 0.529 | 0.963 | 0.471 | 0.94 | 0.00 | 0.25 (n=16) | 35 ms |
| playwright_render（仅 S7） | 2 | 1.000 | 0.250 | 1.000 | – | 0.75 | 0.00 | – | 135 ms |
| pdf_pymupdf8（仅 S6） | 4 | 1.000 | 0.539 | 1.000 | 0.479 | – | 0.25 | 0.00 (n=3) | 6.5 s |
| pdf_pymupdf_full（仅 S6） | 4 | 1.000 | 0.990 | 1.000 | 0.988 | – | 0.25 | 0.00 (n=3) | 14.1 s |

（数字出处：`records/stage_d_extraction_results.jsonl` 在 `gold_include=True 且 stratum∈S1..S8` 子集上重算；
耗时出处：`records/stage_d_summary.json:overview_content_strata_S1_S8.median_ms`。）

**更正后的读法**：分母修正后，trafilatura 的**可用率是 1.000 而不是 0.944**——
原来那 2 篇"拉低可用率"的文档本来就是被排除的 JS 门户。这说明**分母错误比适配器差异更能左右结论**，
也说明本报告的每个比例都必须连着分母一起读。

### 3.2 全量 35 篇（含 S9 反例）

| 适配器 | n | 可用率 | 平均完整度 | 精确度 proxy | 日期准确 |
|---|---|---|---|---|---|
| selector_oracle | 31 | 0.742 | 1.000 | 0.991 | 0.00 (n=13) |
| trafilatura | 31 | 0.774 | 0.640 | 0.833 | **1.00 (n=13)** |
| bs4_heuristic | 31 | 0.710 | 0.633 | 0.892 | 0.00 (n=13) |
| production_layered | 35 | 0.629 | 0.388 | 0.979 | 0.25 (n=16) |
| readability | 31 | 0.419 | 0.429 | 1.000 | 0.00 (n=13) |
| pdf_pymupdf8 / full | 4 | 1.000 | 0.539 / 0.990 | 1.000 | 0.00 (n=3) |

**读法（重要）**：`usable` 与 `completeness` 必须成对读。**可用但完整度 <0.15** 的行（"有字，但不是正文"）计数：

| 适配器 | 内容层中"usable 但完整度<0.15" | 例子 |
|---|---|---|
| trafilatura | **3/18** | Apple 文档 2 篇（589/610 字，其实是 "This page requires JavaScript"）、cninfo 空壳 |
| production_layered | 2/22 | 房价表页（前端模板字符串）、cninfo |
| pdf_pymupdf8 | 1/4 | govinfo 269 页公法只读前 8 页（完整度 1.4%） |
| bs4_heuristic / readability / selector / 渲染 | 0 | — |

这说明只用"≥300 字"这类单阈值（历史上的 `chars>=200`）会把 JS 空壳判成成功。

---

## 4. 分层结果（本次实验的关键产出）

| 分层 | trafilatura | readability | bs4_heuristic | production_layered | selector_oracle | 其他 |
|---|---|---|---|---|---|---|
| **S1 中文政府详情** (n=2) | **1.00 / 1.000** | 1.00 / 0.947 | 1.00 / 1.000（精确度仅 **0.361**） | 1.00 / 0.611 | 1.00 / 1.000 | — |
| **S2 中文新闻** (n=1) | 1.00 / 1.000 | 1.00 / 0.997 | 1.00 / 0.997 | 1.00 / 1.000 | 1.00 / 1.000 | — |
| **S3 英文新闻/博客** (n=3) | 1.00 / 0.875 | 1.00 / 0.822 | 1.00 / **0.881** | 1.00 / 0.815 | 1.00 / 1.000 | — |
| **S4 arXiv abs** (n=3) | 1.00 / **1.000**（精确度 0.526） | 1.00 / 0.662 | 1.00 / 0.435 | 1.00 / 0.815 | 1.00 / 1.000 | — |
| **S5 表格密集** (n=2) | 1.00 / **1.000**（精确度 0.715） | 1.00 / 0.968 | 1.00 / 1.000（精确度 **0.319**） | 1.00 / 0.523 | 1.00 / 1.000 | — |
| **S6 PDF** (n=4) | — | — | — | **0.00 / 0.000**（后端缺失） | — | pymupdf8 1.00/0.539；full 1.00/**0.990** |
| **S7 JS 渲染** (n=4) | 0.75 / **0.082** | 0.00 / 0.012 | 0.25 / 0.085 | 0.25 / 0.039 | 1.00 / 1.000（需人工选择器） | **playwright_render 1.00 / 0.338** |
| **S8 多语种** (n=3) | **1.00 / 1.000** | 0.33 / 0.390 | 1.00 / 1.000 | 1.00 / 0.788 | 1.00 / 1.000 | — |
| **S9 反例** (n=13) | 0.538 / 0.454 | **0.077** / 0.216 | 0.538 / 0.563 | 0.538 / 0.222 | 0.385 / 1.000 | — |

（单元格 = 可用率 / 平均完整度。逐行数据：`records/stage_d_summary.json:by_stratum`。）

### 逐层结论

- **S1 中文政府详情页：trafilatura 明显最优**（1.000 完整度、精确度 0.837）。bs4_heuristic 虽然完整度也是 1.000，但**精确度只有 0.361**：它把正文抓了两遍（桌面版 + 移动版容器），并把 "Aa / 分享到 / 日期行" 一起带出来（抽取 16341 字 vs gold 6484 字）。这类"数字很好看、实际不可用"的情况正是只报完整度会骗人的地方。
- **S3 英文新闻/博客：三家打平**（完整度 0.822–0.881）。差异小于单页波动，**不构成"谁赢"的证据**（n=3）。
- **S4 arXiv 摘要页：trafilatura 完整度满分但精确度只有 0.526**——它把页面自带元数据、提交历史、arXivLabs 页脚一起当正文（见 §6 引文 5）。bs4_heuristic 反过来只拿到 43.5%（只抓到摘要块的一部分）。这一层"完整度"与"精确度"是此消彼长的。
- **S5 表格页：没有赢家**。trafilatura 完整度 1.000、精确度 0.715；bs4 精确度 0.319（表格注释与表头重复两遍）；生产实现只到 0.523（前端模板 + 截断）。即便 selector（上界）也只做到"数字都在"，**表格的二维结构一个都没保住**（见 §6 引文 7）。
- **S6 PDF：后端决定一切**。同是 PyMuPDF，8 页上限 0.539 / 全文 0.990；生产实现因缺 pypdf 后端 **全部 0 分**。全文口径的代价：269 页公法单篇耗时 **485.7 秒**（`stage_d_runtime.json:p90_ms`），8 页口径 6.4 秒。
- **S7 JS 页：静态抓取无解，渲染只是"能开始"**。静态时 trafilatura 完整度 0.082、readability 0.012；渲染后 trafilatura 升到 0.338，而人工选择器是 1.000 —— 差距说明**渲染只能解决"有没有内容"，解决不了"哪块是正文"**。
- **S8 多语种：trafilatura 唯一可用**（1.000），readability 在日文页面上塌到 0.390（NHK 只抓到版权声明，见引文 3）。
- **S9 反例：readability 最"保守"（1/13 误报），trafilatura / bs4 / 生产实现各 7/13**。注意 selector 也有 5/13——因为它被喂的是 `body` 选择器；这说明"误报"更多来自**页面本身没有正文**这件事无法被文本统计识别，而不是某个适配器的实现细节。

---

## 5. JS 渲染实验（S7）

静态 HTML 与浏览器执行 JS 后的对比（`records/stage_d_render.json`；引擎：Playwright chromium headless shell，`wait_until=networkidle`，视口 1366×900）：

| 文档 | 静态可见字数 | 渲染后字数 | 倍数 | 渲染耗时 | 浏览器进程树 RSS | HTTP | 备注 |
|---|---|---|---|---|---|---|---|
| `s7-apple-docs-swiftui` | **0** | 6896 | ∞ | 47.1 s | 3759 MB | 超时 | `networkidle` 未达成（页面长连轮询），在 45s 超时点取 DOM，内容已渲染 |
| `s7-apple-docs-uikit` | **0** | 6266 | ∞ | 47.1 s | 4932 MB | 超时 | 同上 |
| `s7-eu-data-portal` | **0** | 5123 | ∞ | 8.1 s | 4506 MB | 200 | Angular 空壳，1599 字节静态 HTML |
| `s2-cninfo-home` | 1825 | 4668 | 2.6× | 5.1 s | 4013 MB | 200 | 静态里全是 `{{item...}}` Vue 模板字符串 |

**渲染是否改变了可用性（按适配器）**：

| 指标 | 静态 trafilatura | 渲染后 再 trafilatura | 渲染后 + 人工选择器 |
|---|---|---|---|
| S7 可用率 | 0.75（但完整度只有 0.082，属"有字不是正文"） | **1.00** | 1.00 |
| S7 平均完整度 | 0.082 | **0.338** | 1.000 |
| S7 平均数字保留 | 0.021 | 0.356 | 1.000 |

**成本**：渲染 5.1–47.1 秒/页（中位 133 ms 的 `playwright_render` 只是把已渲染好的 DOM 再喂 trafilatura 的时间，**不含**浏览器启动与网络等待；真实成本按 `render_seconds` 算）。RSS 那一列是**机器上所有 chromium 进程 RSS 之和**，含基线（本机同时有其它 headless shell），因此**只能当数量级参考、不能当"每页内存成本"**——这是我的测量缺陷，明确记在 §9。

结论：JS 站点的成本结构是"**秒级 > 毫秒级**"（渲染比纯解析贵 2–3 个数量级），而且渲染后仍需要**站点级选择器**才能逼近 gold（0.338 → 1.000）。

---

## 6. 失败分类与逐字引文

错误分类计数（`records/stage_d_summary.json:failure_taxonomy`；分类规则见 `classify()`）：

| 适配器 | ok | incomplete | overshoot（样板泄漏） | too_short | empty | nav_dominant | error |
|---|---|---|---|---|---|---|---|
| trafilatura | 8 | 9 | **7** | 3 | 2 | 2 | 0 |
| bs4_heuristic | 10 | 6 | 6 | 5 | 3 | 1 | 0 |
| readability | 12 | 1 | 0 | **12** | 4 | 2 | 0 |
| selector_oracle | 23 | 0 | 0 | 3 | 0 | 5 | 0 |
| playwright_render | 0 | 4 | 0 | 0 | 0 | 0 | 0 |
| production_layered | 11 | 9 | 2 | 3 | 0 | 2 | **8** |
| pdf_pymupdf8 / full | 3 / 4 | 1 / 0 | 0 | 0 | 0 | 0 | 0 |

### 具体坏样本（逐字，出自 `records/stage_d_failure_quotes.json`）

**引文 1 —— trafilatura 在 OpenAI 新闻列表页：把 YAML 元数据头 + 卡片标题当正文（被判 usable）**

> `--- ⏎ title: OpenAI News ⏎ url: https://openai.com/news/ ⏎ hostname: openai.com ⏎ description: Stay up to speed on the rapid advancement of AI technology …`
> 尾部：`… pagetype: website ⏎ filedate: "2026-11-29" ⏎ --- ⏎ ScienceNov 24, 2026 ⏎ ScienceNov 24, 2026 ⏎ SecurityNov 23, 2026 …`

（`s3-openai-list`，gold 2295 字，抽出 665 字。这不是排版问题：`extract_trafilatura` 用了 `output_format="txt"` + `with_metadata=True`，trafilatura 2.4 会把元数据以 YAML 头写进 txt。**29/31 篇 HTML 都有这个头**。）

**引文 2 —— 生产分层实现在德国联邦政府列表页：Matomo cookie 声明被当正文，status=ok**

> `Wir nutzen auf unserer Internetseite das Open-Source-Software-Tool Matomo. Mit Matomo werden keine Daten an Server übermittelt, die außerhalb der Kontrolle des Bundespresseamts liegen. ⏎ Das Tool verwendet Cookies. …`

（`s8-de-list`，`method=trafilatura`、`status=ok`、抽出 678 字。适配器不知道自己抓的是隐私声明。）

**引文 3 —— readability 在 NHK 日文详情页：只抓到版权行**

> `Copyright NHK (Japan Broadcasting Corporation). All rights reserved. 許可なく転載することを禁じます。このページは受信料で制作しています。`

（`s8-nhk-detail`，103 字 vs gold 1247 字，完整度 0.083；同一页 trafilatura 拿到 1414 字正文。）

**引文 4 —— bs4_heuristic 在统计局详情页：正文抓两遍 + 混入控件文字**

> 头：`2026/11/16 10:00 ⏎ Aa ⏎ 分享到： ⏎ （ 2026 年 11 月 16 日） ⏎ 国家统计局 …`
> 尾：`注： 1. 规模以上工业增加值及其分类项目增长速度按可比价计算…… ⏎ 注： ⏎ 1. 规模以上工业增加值及其分类项目增长速度按可比价计算……`

（`s1-stats-nmjj`：抽出 16341 字 vs gold 6484 字，精确度 0.361。桌面版与移动版容器各抓一遍。）

**引文 5 —— trafilatura 在 arXiv abs 页：页脚 arXivLabs 被判为正文**

> `… work with arXivLabs have embraced and accepted our values of openness, community, excellence, and user data privacy. arXiv is committed to these values and only works with partners that adhere to them. ⏎ Have an idea fo…`

（`s4-arxiv-1706-03762`：抽出 4670 字 vs gold 1794 字，精确度 0.526。）

**引文 6 —— trafilatura 在 Apple 开发者文档（JS 空壳）：抓到的"正文"就是一句 JS 提示**

> `… pagetype: website ⏎ filedate: "2026-11-29" ⏎ --- ⏎ This page requires JavaSc…`

（`s7-apple-docs-swiftui`：589 字，完整度 0.084，却满足 `usable` 阈值——单阈值判定的典型误判。）

**引文 7 —— selector（上界）在 70 城房价表：完整度 1.000，但表格结构被拍平成一个单元格一行**

> `表 ⏎ 1 ⏎ ： ⏎ 2026 ⏎ 年 ⏎ 10 ⏎ 月 ⏎ 70 ⏎ 个大中城市新建商品住宅销售价格指数 ⏎ 城市 ⏎ 环比 ⏎ 同比 ⏎ 1-10 ⏎ 月平均 ⏎ 城市 ⏎ 环比 ⏎ 同比 … ⏎ 北　　京 ⏎ 99.9 ⏎ 97.4 ⏎ 97.7 ⏎ 唐　　山 ⏎ 99.7 ⏎ 94.7 ⏎ 94.0 …`

（`s5-stats-houseprice`：11445 字 vs gold 11193 字，"完整度 100%" 并不等于"表还是表"。这是所有适配器的共同上限——文本抽取管线天生丢表格结构。）

---

## 7. 推荐矩阵与合法降级路径

| 源类型 | 首选 | 备选 | 兜底（合规） | 依据 |
|---|---|---|---|---|
| 中文政府/机构详情页（S1） | **trafilatura** | readability | 站点选择器 + 人工校验 | 1.000/1.000 vs bs4 精度 0.361 |
| 中文新闻详情（S2） | trafilatura | bs4_heuristic | 同上 | 全部 ≥0.997，无差异（n=1） |
| 英文新闻/博客（S3） | trafilatura | bs4_heuristic / readability | 站点选择器 | 三家 0.822–0.881，打平 |
| 学术摘要页（S4） | trafilatura（并**接受精度损失**） | readability | 站点选择器（`div#abs` 类） | 完整度 1.000 / 精度 0.526 |
| 表格密集页（S5） | trafilatura（完整性）+ **保留 HTML 供下游解析** | bs4_heuristic | 站点选择器 + 表格专用解析（不属于本实验范围） | 无适配器保住结构 |
| PDF（S6） | **PyMuPDF 全文**（生产需补后端） | PyMuPDF 前 8 页（快 190×） | 标记 `pdf_unsupported` | 全文 0.990 / 8 页 0.539 / 生产 0.000 |
| JS 渲染页（S7） | **Playwright 渲染 + 站点选择器** | 渲染 + trafilatura（完整度 0.338） | 官方 API/feed；若都没有 → `partial` | 静态 0.082 → 渲染 0.338 → 选择器 1.000 |
| 多语种（S8） | **trafilatura** | bs4_heuristic | 站点选择器 | 1.000 vs readability 0.390 |
| 列表页/错误页（S9） | 不提取正文；用列表解析器 | — | 记录 `is_list_page` | 各适配器误报 7/13 |

**合法降级路径（不绕过任何访问控制）**：

```
官方 feed / API 全文（content:encoded）
  → 官方 sitemap 里的结构化条目
    → 详情页 HTML + 站点选择器（人工维护，本实验 selector 上界 1.000）
      → Playwright 渲染后再走站点选择器（JS 站唯一可行路径）
        → 官方摘要/summary → status=partial
          → 仅标题 + 链接 → status=failed（不猜、不伪造）
```

**判定规则建议（本次数据直接支持）**：`usable` 单条件不够，建议 `usable AND completeness ≥ 0.5`（或 `usable AND raw_ratio ≤ 1.15`）双条件；这样 trafilatura 在内容层的 3 个"有字不是正文"样本会被拦下，而 S9 的误报也会大量减少。

---

## 8. 与生产实现、`55.56%` 的关系

- `55.56% (10/18)` 的**真实口径**（见 `_notes/audit_A2_extraction_quality.md` §2.1）：来自 `scripts/v05_search_bench.py:186-218` 的 `fetch_probe`，度量对象是 `providers.fetch_page()`（trafilatura + jina_reader 兜底），判据是 `chars >= 200`，分母是 18 条"每查询第 1 条 ACCEPT 结果"。**它不是 `extract.py` 分层提取器的成功率**。
- 本次在同一份冻结语料上跑**真实生产代码**（`backend.app.processing.extract.extract_article`，未仿写）得到：
  - 内容层 S1–S8：可用率 **0.682**、平均完整度 **0.485**、精确度 proxy 0.966；
  - 全量 35 篇：可用率 0.629、完整度 0.388；
  - 其中 8 行是 `error_output`——**4 篇 PDF 全部因为缺 pypdf/pdfminer 后端返回 `pdf_unsupported`**，另 4 行是抓取/解析失败。
- **两者不可直接相减**：判据不同（≥200 字 vs 300 字 + 导航占比）、分母不同（18 条搜索结果 vs 35 篇一手官方页）、语料不同（本语料**没有** doi.org 403、没有付费墙，且 37% 是列表页反例）。
- 能说的一句：**在同一冻结语料上，单用 trafilatura 的内容层可用率（0.944）高于生产分层实现（0.682）**，主要差在"分层瀑布的选择逻辑"与"适配器 wrapper 的缺陷"（§6 引文 1 的 YAML 头污染、PDF 后端缺失）。不能说"生产实现比 55.56% 更好或更差"。
- 若一定要给生产侧一个"同口径"的替身：本语料上 `chars>=200` 口径的通过率，trafilatura 为 0.944（内容层）。这提示 `55.56%` 的低下更可能来自**抓取层（403/超时/JS 空壳）**，而不是正文提取算法本身——本实验的 S7/S9 两列数据与这个推断方向一致，但**本实验没有复测抓取层，不能下这个结论**。

---

## 9. 效度威胁（Threats to validity）

1. **gold 置信度分层**：35 篇里 15 篇 `low` 被排除出准确率分母；11 篇 `medium` 留在分母内，其中：
   - S4 的 gold 只含 `div#abs`（标题/作者/摘要），而适配器会额外抓页面元数据 → 这一层的"精确度"天然偏低（trafilatura 0.526），**部分是我的 gold 定义导致的**，不是纯算法问题；
   - S3 的 NASA/OpenAI gold 里含 "4 min read"/作者行等少量 chrome；S7 的 Apple gold 取渲染后 `main`（含符号列表）。
2. **样本偏差**：S1=2、S2=1、S5=2、S8=3 —— 单层结论的统计强度很弱，**任何"某适配器在某层胜出"都只是该 1–3 篇上的观察**。S9 占 37%（列表页兼作链接发现），因此全量指标被反例拉低，不能代表"网页总体"。
3. **单次运行计时**：一次运行、单进程、机器 20 核 / 47.5 GB，无重复测量、无并发场景。`pdf_pymupdf_full` 的 p90 = 485.7 s 完全由 govinfo 269 页那一篇决定（n=4），属极端长尾样本。
4. **RSS 测量不可靠**：`rss_delta_mb` 是调用前后进程常驻集差值（未 GC），出现负值（−0.8 MB）；渲染的 RSS 是**整机 chromium 进程 RSS 之和**（含基线 3.7–4.9 GB）。**请只用耗时做成本比较**。
5. **适配器代码在实验期间被并行改写**：见 §1.5。本报告数字对应 `_pinned_toolkit/` 的字节（`stage_d_toolkit_hashes.json`），不等于"当前 src/ 的状态"。
6. **快照时效**：语料是 2026-11-29 的一次性快照；页面改版后 URL 可能与 manifest 不一致（`sha256` 可用于校验漂移）。
7. **站点特异性**：NHK 用 CSS-module 哈希类名（`esl7kn2s`），Apple 文档用 `div#app`，选择器不可跨站复用；`selector_oracle` 的 1.000 **不代表可部署**（它用的就是 gold 选择器本身，是循环论证式的上界）。
8. **`usable` 阈值敏感**：300 字 / 25% 导航词是我定的；引文 6 说明 589 字的 JS 提示页仍能过线。任何"可用率"都依赖这类阈值，报告里已同时给出完整度与精确度。
9. **`author` 只测存在性**：没有 gold 作者字段，无法判断对错，表中 0.28 只表示"有 28% 的文档给出了作者"。

---

## 10. 明确不能得出的结论

1. **不能外推**到"中文政府站""英文博客"这些类别：每层 1–3 篇，且全部来自少数几个一手站点。
2. **不能声称长期稳定**：单次快照、单次运行，无重复测量，页面对抗策略会变。
3. **不能比较生产规模的 CPU/内存成本**：单文档、单进程、含未 GC 噪声。
4. **不能判断作者抽取的正确性**（只测存在性），也不能判断日期抽取在"没有 gold_date 的 22 篇"上的表现（那些本就无发布日）。
5. **不能把 `completeness > 1` 当作更好**：它是样板泄漏（`overshoot_frac`），本实验里 bs4 在 S1/S5 的"满分完整度"就是这种情况。
6. **不能得出"trafilatura 优于 bs4_heuristic"的普遍结论**：英文博客层 bs4（0.881）略高于 trafilatura（0.875）；差异在单页波动范围内。
7. **不能声称"渲染解决了 JS 站"**：只测了 4 个页面（2 个是 Apple 文档）、只有 1 个中文 SPA；渲染后 trafilatura 完整度仍只有 0.338。
8. **不能说"生产实现比 55.56% 差/好"**：见 §8，口径不可比。
9. **不能说表格被保住了**：任何适配器（含 selector 上界）都没有保住表格二维结构，`numeric_recovery` 只能说明"数字还在不在"。

---

## 附录 A：35 篇文档明细

| 分层 | id | 语言 | 格式 | 字节 | HTTP | gold 字数 | gold 置信 |
|---|---|---|---|---|---|---|---|
| S1 | `s1-stats-lirun` | zh | html | 543864 | 200 | 5880 | high |
| S1 | `s1-stats-nmjj` | zh | html | 387627 | 200 | 6484 | high |
| S2 | `s2-xinhua-detail` | zh | html | 27762 | 200 | 5742 | high |
| S3 | `s3-nasa-dragonfly` | en | html | 265076 | 200 | 6144 | high |
| S3 | `s3-nvidia-ignite` | en | html | 118110 | 200 | 7165 | high |
| S3 | `s3-openai-gpt-astra` | en | html | 849137 | 200 | 16711 | high |
| S4 | `s4-arxiv-1706-03762` | en | html | 44230 | 200 | 1794 | medium |
| S4 | `s4-arxiv-1810-04805` | en | html | 41517 | 200 | 1668 | medium |
| S4 | `s4-arxiv-2303-08774` | en | html | 89000 | 200 | 5917 | medium |
| S5 | `s5-stats-fai` | zh | html | 190885 | 200 | 2373 | high |
| S5 | `s5-stats-houseprice` | zh | html | 1394220 | 200 | 11193 | high |
| S6 | `s6-arxiv-pdf-1706-03762` | en | pdf | 2215244 | 200 | 39495 | medium |
| S6 | `s6-arxiv-pdf-1810-04805` | en | pdf | 775166 | 200 | 64072 | medium |
| S6 | `s6-govinfo-plaw` | en | pdf | 2690984 | 200 | 3035516 | medium |
| S6 | `s6-irs-f1040` | en | pdf | 220237 | 200 | 10156 | medium |
| S7 | `s2-cninfo-home` | zh | html | 109193 | 200 | 5365 | low（排除） |
| S7 | `s7-apple-docs-swiftui` | en | html | 18191 | 200 | 7016 | medium |
| S7 | `s7-apple-docs-uikit` | en | html | 18232 | 200 | 6525 | medium |
| S7 | `s7-eu-data-portal` | en | html | 1599 | 200 | 6858 | low（排除） |
| S8 | `s8-fr-detail` | fr | html | 8419 | 200 | 1426 | high |
| S8 | `s8-nhk-detail` | ja | html | 371800 | 200 | 1247 | medium |
| S8 | `s8-nhk-detail-2` | ja | html | 365886 | 200 | 1195 | medium |
| S9 | `s1-miit-sjdt-list` | zh | html | 5336 | 200 | 93 | low（排除） |
| S9 | `s1-stats-zxfb-list` | zh | html | 73311 | 200 | 3280 | low（排除） |
| S9 | `s2-xinhua-home` | zh | html | 164531 | 200 | 6679 | low（排除） |
| S9 | `s3-deepmind-blog-list` | en | html | 188130 | 200 | 6866 | low（排除） |
| S9 | `s3-nasa-releases-list` | en | html | 263443 | 200 | 8431 | low（排除） |
| S9 | `s3-nvidia-blog-list` | en | html | 145527 | 200 | 5431 | low（排除） |
| S9 | `s3-openai-list` | en | html | 387517 | 200 | 2295 | low（排除） |
| S9 | `s8-de-list` | de | html | 112839 | 200 | 5512 | low（排除） |
| S9 | `s8-fr-list` | fr | html | 3487 | 403 | 2512 | low（排除） |
| S9 | `s8-fr-xinhua-list` | fr | html | 15997 | 200 | 2422 | low（排除） |
| S9 | `s8-nhk-news-list` | ja | html | 1221777 | 200 | 3642 | low（排除） |
| S9 | `s9-gov-zuixin-list` | zh | html | 21484 | 200 | 62 | low（排除） |
| S9 | `s9-stats-404` | zh | html | 153 | 404 | 26 | low（排除） |

## 附录 B：未纳入语料的尝试（保留为证据）

| URL | 结果 | 处理 |
|---|---|---|
| `https://eur-lex.europa.eu/legal-content/{EN,FR,DE}/TXT/PDF/?uri=CELEX:32016R0679` | HTTP **202**、0 字节（3 次尝试/3 个语言版） | 不绕过；S6 改用 govinfo 公法 PDF + IRS 表格式 PDF 补足，S8 改用 NHK/新华法文 |
| `https://www.gouvernement.fr/actualites` | HTTP **403**，响应体为二进制乱码（3487 字节） | 保留为 S9 反例 |
| `https://www.gov.cn/zhengce/zuixin/this-page-does-not-exist-404.html` | HTTP **200** 但 0 字节（软 404） | 记为抓取层反例（无 snapshot，不计入 35） |
| `https://www.cninfo.com.cn/new/index`（公告详情） | 首页可抓，但公告详情需 POST API / JS | 未尝试绕过；S2 改用新华网详情页 |
| `https://www.miit.gov.cn/xwdt/gxdt/sjdt/index.html`、`https://www.gov.cn/zhengce/zuixin/` | 列表内容由 JS/AJAX 注入（静态仅 62–93 字） | 保留为 S9 / S7 证据，无法用于详情页发现 |

---

## 11. 复测：修掉 trafilatura YAML 元数据头之后的真实成绩

### 11.1 缺陷是什么

`se_v06.html_extract.extract_trafilatura` 曾使用 `output_format="txt"` + `with_metadata=True`。
trafilatura 2.4 在该组合下会把 `title/author/url/hostname/description/...` 以 YAML 头写进 txt 正文。
实测后果（`records/stage_d_trafilatura_fix.json`）：

- 18 篇内容层文档中 **17/18** 带 YAML 头；
- 平均 YAML 块长度 **857.8** 字符；
- arXiv 那篇的 YAML 头里塞进了 **GPT-4 技术报告的完整作者名单**，单篇虚增约 5,300 字符。

### 11.2 修复与复测（同一冻结语料、同一 gold、同一判据）

修复：`with_metadata=False`（元数据另走 `extract_metadata`，两者互不干扰）。

| 指标（内容层 n=16） | 缺陷版（with_metadata=True） | 修复版（with_metadata=False） | 差值 |
|---|---|---|---|
| 可用率 usable | 1.0000 | 0.8750 | **-0.1250** |
| 平均完整度 completeness | 0.8627 | 0.7696 | -0.0931 |
| 平均精确度 proxy | 0.8232 | 0.9204 | **+0.0972** |
| 带 YAML 头的文档数 | 16 | 0 | -16 |
| 平均正文长度（归一化） | 5521.2 | 4577.6 | -943.6 |

**怎么读这三个方向不一致的变化**：

1. **精确度上升 8.6pp 是真实改善**：YAML 头与随之带出的样板文本（如 arXiv 的提交历史、页脚）不再计入正文。
2. **完整度下降 8.6pp 不是退步**：下降的部分正是 YAML 头撑出来的长度。以 NHK 日文详情页为例：
   gold 1,247 字，缺陷版 1,414 字（其中 **545 字是 YAML 头**，正文实为 869 字），
   于是完整度被算成 1.000；修复后 869/1,247 = **0.697**——后者才是真实完整度。
3. **可用率下降 11pp 是纠正误报**：Apple 文档两篇（静态 HTML 只有 "This page requires JavaScript."）
   在缺陷版里靠 YAML 头凑到 589/610 字而被判"可用"，修复后为 218 字、正确判为不可用。

### 11.3 修复后的横向位置（同一 n=18）

| 适配器 | 可用率 | 平均完整度 | 平均精确度 |
|---|---|---|---|
| selector_oracle（人工选择器，上界） | 1.000 | 1.000 | 0.986 |
| **trafilatura（修复后）** | **0.875** | **0.770** | **0.920** |
| trafilatura（缺陷版，勿再引用） | 1.000 | 0.863 | 0.823 |
| bs4_heuristic | 0.875 | 0.747 | 0.793 |
| readability | 0.750 | 0.653 | 1.000 |
| production_layered（v0.5 生产实现，n=20 含 PDF） | 0.700 | 0.529 | 0.963 |

结论随之修正：**在本语料上 trafilatura 与 bs4_heuristic 的可用率与完整度基本持平（0.833/0.689 vs 0.833/0.683），
trafilatura 的优势主要体现在精确度（0.929 vs 0.816）与多语种（S8）表现**，
而不是此前"可用率高 11 个百分点"的印象——那 11 个百分点是元数据头造成的假象。

> 这条修订本身也说明了一个方法论问题：**适配器的"长度"类指标极易被非正文文本污染**，
> 因此本工程的验收必须同时看"可用率 / 完整度 / 精确度"三列，任何单独一列的提升都不足以下结论。

### 11.4 复现

```powershell
$env:PYTHONPATH = "E:\Work\search\information-workbench\research\v0.6\source_engineering\src"
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" experiments\recheck_fix.py
# 产物：records/stage_d_trafilatura_fix.json（含逐篇 old/new 明细与首段样本）
```
