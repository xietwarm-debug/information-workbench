# A2 审计：正文提取 / 日期 / 语言 / 质量层（只读审计）

> 审计对象：`E:\Work\search\information-workbench`，分支 `research/v0.6-source-engineering`
> 审计方式：全文阅读指定源码 + `grep/glob` 交叉检索 + 对 `data/runtime/workbench.db` 的**只读**（`file:...?mode=ro`）统计查询 + 复核 `evidence/` 下的 JSON 原始证据文件
> 审计性质：只读。除本文件外未修改仓库内任何文件。
> 结论口径：**只写代码与证据能看到的事实**；无法从代码或证据确证的一律标 `未确认`。本文出现的所有库内数字均为本次只读查询实测值。

---

## 0. 审计范围与关键结论摘要

阅读清单：`backend/app/processing/extract.py`、`text.py`、`rules.py`、`backend/app/research/date_extractor.py`、`backend/app/quality/{lang,time_model,numcheck,value,assess_service}.py`，以及 `docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md`、`docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md`；为追踪调用链另读 `backend/app/services/collector_runner.py`、`backend/app/research/{providers,ingest,pipeline}.py`、`backend/app/collectors/{rss,html_list,http}.py`、`scripts/extract_report.py`、`scripts/v05_search_bench.py`、`backend/tests/*`。

十条最硬的事实（每条在后续章节给出 file:line 与实测值）：

1. **主流程是"分层瀑布 + 质量判定"，不是纯 trafilatura**：L1 feed → L2 JSON-LD → L2b `<article>/<main>` → L3 trafilatura → L4 自写 readability（bs4 打分类）→ L5 站点选择器 → L6 PDF → L7 摘要回退 → L8 仅标题（`extract.py:4-15`、`232-435`）。
2. **`55.56% (10/18)` 不是"正文提取器成功率"**，而是 `scripts/v05_search_bench.py` 的 `fetch_probe` 抽样结果，度量对象是 `providers.fetch_page()`（trafilatura + jina_reader 兜底），判定阈值是 `chars >= 200`，分母是 18 个"每查询第 1 条 ACCEPT/is_primary 结果"（`scripts/v05_search_bench.py:186-218`；`evidence/v0.5/search_benchmark_36q_after.json` 的 `fetch_probe`）。
3. **该指标与 `extract.py` 分层提取器无直接关系**：订阅采集走 `extract_article()`，主动搜索/研究走 `fetch_page()`，两条链路各有一套抽取实现（`collector_runner.py:94-117`、`providers.py:1891-2030`）。
4. **生产库里分层提取的 `extract_method` 遥测全部丢失**：`ExtractResult.as_metadata()` 定义了却**从未被调用**；`collector_runner` 只写 `extract_note/thin_content`（`extract.py:60-70` vs `collector_runner.py:257-258`）。实测 2571 篇中仅 265 篇有 `extract_method`（来自 `scripts/extract_report.py` 回写）。
5. **当前库实测完整正文率 = 1447/2571 = 56.28%**（`ok/partial/failed = 1447/777/347`），与 UI 公式 `ok/total*100`（`api/workspace.py:194`）一致；历史口径见 §2。
6. **日期提取确实没有用采集时间冒充发布时间**，但存在两个结构性漏洞：RSS 采集器把 `updated_parsed` 当 `published_at` 兜底（`collectors/rss.py:93`）；订阅链路从不写 `published_at_source`（实测 2298/2570 为 NULL）。
7. **`published_precision` 实际几乎全部为 `UNKNOWN`**（实测 2570/2571），`DAY/EXACT` 语义在订阅链路上没有落库。
8. **两套语言识别并存且阈值不同**：`processing/text.detect_language()`（纯脚本计数）与 `quality/lang.detect()`（脚本+停用词），另有第三份 `research/ingest.detect_language()`（`ingest.py:70-85`）。
9. **`extract.py` 的核心函数零 pytest 覆盖**：144 个测试函数，没有一处 import `processing.extract`，`quality_ok/readability_extract/strip_boilerplate/detect_access_barrier/parse_jsonld/page_diagnose/extract_pdf_text` 全部无单测；唯一验证是 `scripts/extract_report.py selftest`（非 pytest，证据 15/15 PASS）。
10. **L5 站点选择器层在实际配置下是死路径**：`config/adapters/*.yaml` 共 6 个，含 `content_selector` 的为 **0 个**（自测证据 `adapters_with_content_selector: 0`）。

---

## 1. Web 正文提取的实现方式（逐步 + 全部阈值）

### 1.1 入口与签名

```python
# backend/app/processing/extract.py:232-240
def extract_article(url: str = "", html: str | None = None, *,
                    feed_html: str | None = None,
                    fallback_summary: str | None = None,
                    title_hint: str | None = None,
                    pdf_bytes: bytes | None = None,
                    content_type: str | None = None,
                    ep_id: str | None = None,
                    dataset_like: bool = False,
                    min_chars: int = MIN_BODY_CHARS) -> ExtractResult
```

调用方:**只负责给 HTML/字节流**，抓取（SSRF、限速、大小上限）由 `fetcher()` 完成（`extract.py:243-247` 注释）。

### 1.2 分层顺序（真实执行顺序，与 docstring 略有差异）

docstring 写 L1..L8（`extract.py:4-15`），但代码里的 L2 被拆成 **L2 JSON-LD** 与 **L2b `<article>/<main>`**，`LAYERS` 元组也多了一个 `article_tag`（`extract.py:35-36`）：

```
L1  feed_fulltext   feed/API 自带全文              extract.py:255-265
L2  jsonld          JSON-LD articleBody            extract.py:281-298
L2b article_tag     <article>/<main>/role=main      extract.py:301-310
L3  trafilatura     通用抽取（主力）                extract.py:313-322
L4  readability     自写 bs4 打分兜底               extract.py:325-334
L5  site_selector   config/adapters 的 content_selector  extract.py:337-350
L6  pdf             pypdf/pdfminer/pdftotext       extract.py:384-400
L7  summary_fallback 摘要/meta description 回退     extract.py:403-420
L8  none            仅标题+链接 → status=failed     extract.py:423-435
```

**关键实现事实：L2/L2b/L3/L4/L5 不是"先成功先返回"，而是全部跑完后统一择优**（`extract.py:352-358`）：

```python
if passing:
    best = passing[0]
    for layer, text in passing[1:]:
        if len(text) > len(best[1]) * 1.05:      # 长 5% 以上才换层
            best = (layer, text)
```

即：**层序优先，长度只做 5% 的打破平局**。L1 与 L6 是"首个通过即返回"（`extract.py:259-264`、`389-393`），因此 L1 feed 命中后**永不尝试原页**。

### 1.3 各层算法与阈值

**L1 feed/API 全文**（`from_feed_html`，`extract.py:185-202`）
- 清洗：`_clean()` = `strip_boilerplate(clean_html_text())`（`extract.py:141-142`）。
- 阈值 `FEED_MIN_CHARS = 200`（`extract.py:39`）。通过 → `status=ok, method=feed_fulltext`；< 200 → `failed(code=thin)`；≥200 但不达标 → `partial(code=thin, quality=[原因])`。
- ⚠ 生产者侧还多一道门：`collector_runner.py:96` 要求 `item.content_html` 长度 > 400 才走 L1，否则直接抓原页。

**L2 JSON-LD**（`parse_jsonld`，`text.py:353-403`）
- 正则取 `<script type="application/ld+json">`，最多 **20** 个块（`text.py:377`）；剥离非法控制字符；解析失败静默跳过（`text.py:381-385`）。
- 递归 `@graph/mainEntity/hasPart/itemListElement`（`text.py:373-375`）；只接受类型白名单 `article/newsarticle/blogposting/scholarlyarticle/report/techarticle/webpage/liveblogposting/analysisnewsarticle`（`text.py:361-362`）。
- 取正文字段：`articleBody` 或 `text`（`text.py:391`），长度取最长者。
- **防"摘要冒充全文"三重门**（`extract.py:286-287`）：`len(jl_body) >= max(200, 400)` **且** `len(jl_body) >= 0.25 * visible_len` **且** 前 200 字不等于 `og/meta description` 前 200 字。

**L2b 结构化容器**（`structured_container_text`，`text.py:539-581`）
- 选择器顺序固定（`text.py:535-536`）：`article`, `main`, `[role="main"]`, `.article-body`, `.post-content`, `.entry-content`, `.article__body`, `#content`, `.content-body`。
- 先 `_prune_dom()` 去噪（删 16 类标签 + class/id 关键词命中噪音的容器，见 §5.1）。
- 每个选择器最多取 **3** 个节点（`text.py:558`），按 `h2/h3/h4/p/pre/blockquote/li/dd/td/th` 切块；跳过含子块的容器（`text.py:566-567`）、跳过纯链接块（`_is_link_list`）、**文本 < 20 字且不是标题**的行丢弃（`min_line_chars=20`，`text.py:540,569`）；同一选择器内取字符数最多的节点，**第一个产出非空文本的选择器即胜出**（`text.py:576-580`）。

**L3 trafilatura**（`_trafilatura`，`extract.py:159-166`）
```python
trafilatura.extract(html, include_comments=False, include_tables=True,
                    include_formatting=True, favor_recall=True,
                    deduplicate=True, url=url)
```
- `favor_recall=True` → **偏召回**（宁可多收，靠 `quality_ok()` 事后兜），因此 YAML dump 的版本为 `trafilatura 2.4.0`（自测证据 `env`）。

**L4 自写 readability**（`readability_extract`，`text.py:437-532`）——这是全层最"算法化"的一段：
1. `BeautifulSoup(html, "lxml")`，失败退 `html.parser`，再失败返回空（`text.py:447-453`）。
2. `_prune_dom()`（`text.py:454`）。
3. 候选块 = `p/pre/blockquote/h2/h3/h4/li/td/div`（`text.py:457`），逐条过滤（`text.py:458-471`）：
   - 文本长度 `< 25` → 跳过；`li/td` 且 `< 60` → 跳过；
   - `div` 且包含 `p/div/li/h2/h3` 子块 → 跳过（只给叶子计分，避免父容器重复计分）；
   - `_is_link_list()` 为真 → 跳过。
4. 打分（`text.py:469-471`）：
   ```python
   base = 1.0 + min(n / 100.0, 3.0) + txt.count("，") + txt.count(",")
   link_pen = 1.0 - min(1.0, 2.0 * link_density(txt))
   score = base * link_pen
   ```
5. 向上传播 **3 层**（父/祖父/曾祖），权重 `1.0 → 0.5 → 0.25`（`text.py:473-481`）。
6. class/id 关键词二次加减分：命中 `POSITIVE_ATTR_RE` **+25.0**，命中 `NEGATIVE_ATTR_RE` **−25.0**（`text.py:485-492`；正负词表见 `text.py:159-167`）。
7. 取最高分节点；再合并"同父兄弟"块（`text.py:499-510`）：兄弟得分 `>= max(10.0, best_score*0.25)`，或同 class 且文本 > 120 字。
8. 出文本：按 `h2/h3/h4/p/pre/blockquote/li/dd/td/th` 切块，丢弃 `< 20` 字非标题块（`text.py:521`）、纯链接块、与上一行完全相同的行（`text.py:525-527`）；最后 `strip_boilerplate()`。
9. 参数 `min_chars=150` 形同虚设：`len(text) < min_chars` 时**照样把文本返回**（`text.py:530-532`），最终是否采用由 `quality_ok()` 决定。

**L5 站点选择器**（`load_site_selectors` / `site_selector_for` / `_site_selector_text`，`extract.py:76-179`）
- 读 `config/adapters/*.yaml` 的 `content_selector`（顶层或 `config.content_selector`），按 `ep_id` / `domain` / URL host 建索引，带 **mtime 缓存**（`extract.py:42-43, 76-121`）；`www.` 前缀剥离、退一级域匹配（`extract.py:128-134`）。
- 命中后 `soup.select(selector)`，最多取 **5** 个节点，用 `\n\n` 连接 `get_text("\n")`（`extract.py:169-179`）。
- **实测：6 个 adapter 配置文件里 0 个带 `content_selector`** → 该层恒为"无 content_selector 配置（跳过）"（`extract.py:348-350`；自测证据 `adapters_with_content_selector: 0`）。

**L6 PDF**（`extract_pdf_text`，`text.py:625-690`）
- 上限：`max_bytes = 20MB`、`timeout_s = 60`、`max_pages = 300`（`text.py:625-626`）；先验 `%PDF` 头（`text.py:635-636`）。
- 后端探测顺序 `pypdf → PyPDF2 → pdfminer → pdftotext`（`text.py:611-622`）。
- 加密 PDF：只试空口令解密，失败即"合规跳过"（`text.py:643-647`）。
- 超时用 `ThreadPoolExecutor(max_workers=1)` + `future.result(timeout)`（`text.py:676-684`）。
- 仅在调用方传 `pdf_bytes` 时启用；`is_pdf_hint` 只影响 L8 的错误码（`extract.py:384-400`）。

**L7 回退**（`extract.py:402-420`）：候选池 = 各层 `candidates` + `fallback_summary` + `meta description`，取最长一份；**`MIN_FALLBACK_CHARS = 80`**（`extract.py:40, 412`）以上判 `partial`，`code = partial_<layer>`。

**L8 失败**（`extract.py:423-435`）：错误码优先级 `js_shell` > `pdf_unsupported` > `parse_fail`，`js_shell` 的判定来自 `page_diagnose`。

### 1.4 分段合并 / 样板删除 / 长度门槛汇总（一张表）

| 机制 | 参数 | 位置 |
|---|---|---|
| 正文最小长度 | `MIN_BODY_CHARS = 200` | `extract.py:38` |
| feed 全文最小长度 | `FEED_MIN_CHARS = 200` | `extract.py:39` |
| partial 回退最小长度 | `MIN_FALLBACK_CHARS = 80` | `extract.py:40` |
| 层间换层阈值 | 长 **5%** 以上 | `extract.py:356` |
| JSON-LD 可信最小长度 | `max(200, 400) = 400` | `extract.py:286` |
| JSON-LD 占可见文本比 | `>= 0.25` | `extract.py:287` |
| 容器层最短行 | `20` 字（标题除外） | `text.py:540,569` |
| readability 最短块 | `25` 字；`li/td` 需 `60` 字 | `text.py:461-464` |
| readability 兄弟合并 | `>= max(10, best*0.25)` 或同 class 且 >120 字 | `text.py:508-510` |
| 样板行删除 | 14 组正则 + 纯符号行 + `≥3` 个导航分隔符且 <160 字 + 全局去重 | `text.py:184-213` |
| 链接密度上限 | `0.35` | `text.py:256` |
| 样板行占比上限 | `0.5` | `text.py:256` |

---

## 2. 提取成功率的实测 / 历史口径与 `55.56%` 溯源复现

### 2.1 `55.56% (10/18)` 的确切来源（可复现）

**出处（文档）**：
- `docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md:13`：「抽样 18 条网页抓取中…有效正文率（`>=200` 字）为 **`55.56% (10/18)`**」
- `docs/v0.5/02_SEARCH_AND_CLUSTERING_BENCHMARK.md:40`：「抽样 18 条网页抓取有效正文率 (`clean_content >= 200 chars`) | — | **55.56% (10/18)** | HTTP 200 抓取率 `61.1%`」
- `docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md:18,118`：审计员把它当"文档诚实性"的正面证据复述一遍
- `evidence/v0.5/stage_d_gate_review.md:16,82`：`10/18 (55.6%)`，`html` retained `9/18`

**生成代码（machine truth）**：`scripts/v05_search_bench.py:186-218`

```python
for it in all_items[:18]:            # 抽样前18条
    cand = [r for r in it["results"] if r["decision"] == "ACCEPT" or r["is_primary"]]
    if not cand: continue
    target = cand[0]; attempted += 1
    pg = fetch_page(target["url"], timeout=15)
    text_ok += 1 if chars >= 200 else 0
res["fetch_probe"] = {..., "valid_body_rate": round(text_ok / max(1, attempted), 4)}
```

- **分子**：`chars >= 200` 的页面数 = **10**
- **分母**：`attempted` = 进入循环且存在 ACCEPT/is_primary 候选的查询数 = **18**（36 条查询取前 18 条，每条只测 1 个 URL）
- **判定对象**：`providers.fetch_page()` 抽出的 `chars`，**不是** `extract_article()` 的 `status == "ok"`

**原始证据复核**（本次直接解析 `evidence/v0.5/search_benchmark_36q_after.json`）：

```
attempted=18  ok=11  text_ge_200=10  html_retained=9  success_rate=0.6111  valid_body_rate=0.5556
detail 中 chars>=200 的 10 条：Q01 2441 / Q03 216220 / Q04 4998 / Q06 20155 / Q09 2690
                              / Q12 2771 / Q13 263 / Q15 401 / Q16 1467 / Q17 3403
```
10/18 = 0.5556，与文档一致，**该数字可复现、未编造**。

但必须记录三点口径问题（文档没有说，属于未披露的口径细节）：
1. **10 条里有 2 条其实是 jina_reader 兜底文本**：Q13（`iea.org`，HTTP 403 → jina，`chars=263`）与 Q15（`imf.org` PDF → jina，`chars=401`）。263 字更像页面说明而非报告正文，但按 `chars>=200` 规则仍计为"有效正文"（`error` 字段明确写着"已用 jina_reader 兜底"）。
2. **41.7%（5/12 失败）是 `doi.org` HTTP 403**（Q02/Q07/Q10/Q11/Q14），**11.1%（2/18）是 PDF 未解析**（Q05/Q08，`UNSUPPORTED_CONTENT_TYPE: application/pdf`）——即失败原因几乎全在"反爬 + PDF"，与抽取算法无关。
3. **与 before 不可比**：`evidence/v0.5/search_benchmark_36q_before.json` 的 `fetch_probe` 是 `attempted=11, ok=10, valid_body_rate=0.9091`。**分母从 11 变成 18、被抽中的 URL 也不同**（before 的 Q02 是一个 3118 字的正常页，after 的 Q02 是 `doi.org` 403）。文档把 before 一栏写成 `—`，因此不存在"退步"的误读，但也不存在"同一分母下的可比性"。审计员在 `06_INDEPENDENT_AUDIT_REPORT.md:118` 复述该数字时同样未标注分母变化。

### 2.2 真正的"正文提取成功率"（两条链路口径完全不同）

**(A) 订阅采集链路**（`extraction_status` 字段）
- 计算位置：`backend/app/api/workspace.py:192-194`
  ```python
  "success_rate": round((extract_ok / articles) * 100, 1) if articles else 0
  ```
  分子 = `extraction_status=='ok'`，分母 = `articles` **全表**（含 `partial`/`failed`/`FILTERED`/`duplicate_of`，不做任何剔除）。
- 前端标签「正文提取成功率」：`frontend/src/pages/Collect.tsx:148`。

**历史序列（文档记载，各有自己的分母）**：

| 时点 | 数字 | 分子/分母 | 出处 |
|---|---|---|---|
| v0.2.0 早期 | `ok 393 / partial 398 / failed 220` = **38.9%** | 393/1011 | `docs/03_COLLECTION_ENGINE.md:64`、`docs/08_TEST_REPORT.md:70`、`docs/00_PRODUCT_REQUIREMENTS.md:63` |
| v0.2.0 收尾 | `ok 524 / partial 531 / failed 239` = **40.5%** | 524/1294 | `evidence/acceptance_record.md:95` |
| v0.2.1 基线 | **44.2%**（`partial 531 / 36.6%`） | 未给分子 | `docs/v0.2.1/01_BASELINE_AUDIT.md:32-40,116` |
| v0.2.1 起点（另一个快照） | `688 / 555 / 292` = **44.8%** | 688/1535 | `docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:10-15` |
| v0.2.1 专项回测后 | `819 (53.4%)`（`partial 429 / failed 287`） | 819/1535（三项相加；文档只给 ok 的百分比） | `docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:59-63` |
| 同上，另一处表述 | 「**53.4%**（原 44.2%）」「44.2%→53.4%」 | 未给分母 | `docs/v0.2.1/10_KNOWN_LIMITATIONS.md:21`、`docs/v0.2.1/09_REGRESSION_TEST_REPORT.md:63`、`docs/v0.2.1/00_UPGRADE_SUMMARY.md:41,51` |
| **本次实测（当前库 2571 篇）** | **56.28%**（`1447/777/347`） | 1447/2571 | 本文只读查询 |

口径警告（重要，且文档内部互相打架）：
- `docs/v0.2.1/10_KNOWN_LIMITATIONS.md:21` 写「原 44.2%」，而 `05_EXTRACTION_OPTIMIZATION.md:10-15` 的起点表算出来是 44.8%（688/1535）；`docs/v0.2.1/08_QUALITY_BENCHMARK.md:429` 同名指标又写 `44.2 → 44.8`。同一指标两个"原值"，**未确认**哪个是最终口径。
- 目标 `≥70%` 从未达成，文档如实写明："**没有达到 70%，实际 53.4%**"（`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:67`）；`docs/12_NEXT_PHASE_HANDOFF.md:65` 至今仍是未勾选的 `- [ ] 正文提取成功率 ≥60%`。
- 关键结构性事实（文档自己说的）：**回测样本的 120 条里"可合法访问全文"的分母只有 83 条，其成功率 72/83 = 86.7%，但文档明确拒绝把它当产品指标**（`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:74-77`）。

**(B) 主动搜索/研究链路**
- 硬门：`text` 不足 200 字符即判 `TEXT_TOO_SHORT` 中止（`research/pipeline.py:512-515`）；`ingest_result` 同样 `len(body) < 200 → BODY_TOO_SHORT`（`ingest.py:133-134`）。
- 该链路的成功率只有 `fetch_probe` 这一个 18 条抽样（§2.1），以及 `stage_d_gate_review.md:82` 的 `61.1%` HTTP-200 率。**没有全量统计**。

### 2.3 日期准确性 / 语言相关的文档陈述（按要求逐条定位）

- 日期提取是否准：**v0.5 文档没有任何"日期准确率"量化指标**。`docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md` 只说"8 级日期提取"已实现并配回归测试（`07_KNOWN_ISSUES_AND_LIMITATIONS.md:11`），以及弱信号里 `UNKNOWN_DATE` 被硬隔离 `88` 篇（`06_INDEPENDENT_AUDIT_REPORT.md:65`）。
- 与日期有关的诚实披露只有两处：
  - `docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md:32`：「在库历史主动搜索旧文章中仍有 **`272`** 篇因原站缺失日期元数据而处于 `UNKNOWN_DATE`」
  - `docs/v0.4.1/07_KNOWN_LIMITATIONS.md:65-67`：「主动搜索导入文章 232 篇中 **232 篇没有发布时间**…这是当前最实质的信息质量风险」
- `88`（弱信号过滤口径）与 `272`（全库口径）不是同一分母，但两份文档并列写，**容易误读为互相矛盾**；本次实测：`published_at IS NULL = 361`、`time_state='UNKNOWN_DATE' = 251`，两个数都不等于 88 或 272（快照时点不同，**未确认**对齐关系）。
- 语言识别：文档中可核对的量化只有 `evidence/v0.2.1/p0_fix_record.md:71` 的「语言 **99.4%**」，对应的是 v0.2.1 基准集，v0.5 文档**没有**任何语言识别准确率指标。`docs/v0.5/*` 全文检索无"语言准确率"字样。

---

## 3. 原始发布时间提取（信号清单 / 优先级 / 歧义处理 / 是否用采集时间）

### 3.1 唯一实现

`backend/app/research/date_extractor.py:539-676`，返回 `{published_at, updated_at, source, precision, note}`；全部时间为 **UTC naive**（`date_extractor.py:22`）。`research/pipeline.py:112-121` 的 `detect_published_at()` 只是薄包装（`hit_date_confidence="FEED"`）。

### 3.2 全部信号清单

| # | 信号 | 具体字段/正则 | 代码 |
|---|---|---|---|
| 1 | 结构化 API 命中 | `hit_published_at` + `hit_date_confidence ∈ {HIGH,EXACT,API,CROSSREF,FEED,RSS}` | `:33`, `:579-586` |
| 1b | `hit_extra` 键序 | `crossref_published, published_online, published_print, issued, rss_pubdate, feed_published, api_published_at, published_at, publishedDate` | `:588-600` |
| 2 | JSON-LD | `datePublished > dateCreated > uploadDate`（同类节点按 `NewsArticle` 等类型优先级 `type_prio*10+idx`）；`dateModified` 另计入 `updated_at` | `:295-337` |
| 3 | Open Graph | `article:published_time, og:published_time, og:article:published_time, article:published, og:pubdate` | `:47-50`, `:340-369` |
| 3b | HTML `<meta>` | `pubdate, publishdate, publish_date, published_date, publish-date, parsely-pub-date, sailthru.date, dc.date, dc.date.issued, dcterms.issued, dcterms.created, dc.created, dcterms.date, citation_publication_date, citation_online_date, citation_date, prism.publicationdate, cxenseparse:recs:publishtime, date, article.published, datepublished` | `:55-62` |
| 4 | `<time datetime>` | 剥离 `footer/nav/aside` 后取 `itemprop=datePublished` 或 class/id 含 `pub/post/entry/date`；`modified/updated` 归 `updated_at` | `:40-41`, `:372-398` |
| 5 | 站点特征 | arXiv「Submitted on D Month YYYY」、arXiv ID `YYMM.NNNNN`（→ MONTH 精度） | `:407-427` |
| 5b | 中文署名 | `发布时间|发布日期|发表时间|发表日期|成文日期|发文日期|印发日期|公布日期|公开日期|刊发时间|上线时间` + 日期 | `:429-439` |
| 5c | 英文署名/文头 | `Published|Posted|Released|Issued|Updated and published|For Immediate Release|Press Release` | `:441-455` |
| 5d | 通讯社电头 | `SAN FRANCISCO, November 28, 2026 /PRNewswire/` | `:457-466` |
| 5e | 中文电头/文首日期 | 前 600 字内独立日期行，需满足"行首/前 80 字/含 电|讯|发布|来源" | `:468-486` |
| 6 | URL 路径 | `/(19xx|20[0-3]x)[-/]MM[-/]DD`，**要求完整年月日** | `:491-508` |
| 7 | htmldate | `htmldate.find_date(html[:250000], original_date=True)` | `:511-536` |
| 8 | HTTP `Last-Modified` | **只进 `updated_at`，绝不进 `published_at`** | `:554-563`, `:659-671` |

**feed 日期**：不在本模块内解析，而是由采集器写在 `CollectedItem.published_at` 上（`collectors/rss.py:93`、`api_adapters.py:161,214,266,327,380,426`），研究链路则以 `hit_published_at`+`confidence=FEED/RSS` 进入（第 1 级）。

### 3.3 优先级（实际瀑布，自上而下首个命中即返回）

1. 结构化命中（`confidence` 可信）→ `source ∈ {CROSSREF, RSS_META, API_METADATA}`
2. `hit_extra` 键序
3. JSON-LD → `JSON_LD`
4. OG / meta → `OPEN_GRAPH` / `HTML_META`
5. `<time>` → `TIME_TAG`
6. 站点特征/署名 → `SITE_ADAPTER` / `BYLINE`
7. URL 路径 → `URL_PATH`（precision=DAY）
8. htmldate → `HTMLDATE`
9. 仅 `Last-Modified` → `published_at=None, source=UNKNOWN`

### 3.4 歧义 / 无日期如何处理

- 合法性闸门 `_plausible()`（`:103-110`）：`year >= 1990`，且 `dt <= now + 2 天`（htmldate/URL 用 1 天；arXiv ID 用 32 天）。不合法 → 丢弃该信号，继续下一级。
- **版权年误判拦截**（`:525-533`）：htmldate 若给出 `01-01`，必须能在原文里找到 `YYYY-01-01 / January 1 / 1月1日` 等字面线索，否则弃用。注释直指"© 2026 → 2026-01-01"经典误报。
- **动态 `Last-Modified` 拦截**（`:557-563`）：与 `now` 相差 ≤ **300 秒**视为动态生成时间，直接忽略，且**不写入 `updated_at`**（`:660-665`）。
- **中文计划语气排除**（`:473-476`）：日期前缀出现 `将于|拟于|计划于|预计于|截至|自$|到$|至$` 或后缀以 `起/前/止` 开头则跳过。
- 全部失败 → `published_at=None, updated_at=None, source="UNKNOWN", precision="UNKNOWN"`（`:672-676`）。下游 `time_model.compute_time_state()` 判 `UNKNOWN_DATE`（`time_model.py:62-65`），且首页/简报/弱信号对其隔离（`value.py:660-664`、`assess_service.py:225-226`、`detector.py` 见审计报告 `:65`）。

### 3.5 是否用采集时间冒充发布时间——**代码层面：没有；但有两个真实漏点**

- **没有**：`date_extractor` 全文不引用 `collected_at`/`now` 作为发布时间（`_utc_now` 只用于 `_plausible` 与"动态头"判断，`:89-94`）。测试明确锁定该红线：`test_v042_evidence_gaps_dates.py:876-896`（动态/静态 Last-Modified 均不得变 `published_at`）、`:899-924`（无日期入库必须 `UNKNOWN_DATE` + `precision=UNKNOWN`）。文档亦如此承诺（`docs/v0.4/10_EVENT_INTEGRATION.md`、`pipeline.py:114`）。
- **漏点 1（feed 侧）**：`collectors/rss.py:93` `published_at=_to_dt(e.get("published_parsed")) or _to_dt(e.get("updated_parsed"))`。**当 entry 只有 `updated` 时，`updated` 被当成 `published_at`**，而同一值又写入 `updated_at`（`:94`）。代码里没有任何标记区分这两种来源，且订阅链路**不写 `published_at_source`**（见漏点 2），下游无法识别。RSS `updated` 常是 feed 重生成/抓取时间，因此这实质上是"以更新时间冒充发布时间"的通道——与 `docs/v0.5/07:11` 声称的"严格分离"存在张力。
- **漏点 2（血缘缺失）**：`collector_runner.py:248-265` 构造 `Article` 时**没有** `published_at_source` / `published_precision`。实测库内 `published_at_source`：`NULL 2298 / UNKNOWN 272 / API_METADATA 1`；`published_precision`：`UNKNOWN 2570 / DAY 1`。即订阅文章（占绝大多数）**无法追溯发布日期来自哪里**。
- **漏点 3（血缘洗白，需注意）**：`LocalCorpusProvider`（`providers.py:1709-1737`）把库内 `articles.published_at` 原样回吐为检索命中，并标 `date_confidence="HIGH"`（`:1734`）；`extract_publication_date` 第 1 级会无条件采信 HIGH（`:579-586`）。若原始 `published_at` 本身来自 RSS `updated` 兜底，则**回环后变成"高置信度结构化元数据"**，provenance 被抬高。
- **反向核对（正向证据）**：搜索提供方的低置信日期**确实被拦住**——`providers.py:182` 只定义 `HIGH/MEDIUM/LOW/UNKNOWN`，而 `TRUSTED_HIT_CONFIDENCE` 不含 MEDIUM/LOW（`date_extractor.py:33`），所以 `ddgs` 的 `LOW`（`:678-679`）、GDELT/GitHub 的 `MEDIUM`（`:798,1433`）不会进入第 1 级。这一处设计是干净的。

---

## 4. 语言识别：库/方法、支持语种、回退、Unicode 规范化、混语风险

### 4.1 三套实现（这是本层最容易被忽略的架构事实）

| 实现 | 方法 | 支持语种 | 写入哪个字段 | 位置 |
|---|---|---|---|---|
| `processing/text.detect_language()` | 纯 Unicode 脚本计数 | zh/ja/ko/ru/ar/en（**6 种**，拉丁字母一律 `en`） | `original_language`（采集时初值） | `text.py:72-97` |
| `quality/lang.detect()` | 脚本计数 + 停用词打分 | 脚本级 9 种（han/kana/hangul/cyrillic/arabic/hebrew/devanagari/thai/greek/latin）+ 拉丁语系 12 种（en/fr/de/es/pt/it/nl/sv/da/pl/tr/id） | `original_language`,`lang_method`,`lang_confidence`（覆盖前值） | `lang.py:69-114` |
| `research/ingest.detect_language()` | 极简正则 | zh/ja/ru/en/UNKNOWN | `original_language`,`lang_method="heuristic"` | `ingest.py:70-85` |

- 权威落点：`assess_service.assess_one()` 用 `lang_mod.detect(clean_content[:4000], title=...)` 覆盖 `original_language`（`assess_service.py:83-84,109-110,119`）。注释明确"覆盖 v0.2.0 的错误默认值"（`:119`）。
- 但 `ingest` 链路先写 `lang_method="heuristic"`（`ingest.py:190`），与 `lang.py` docstring 声明的枚举 `script/stopwords/feed/metadata`（`lang.py:10`）**不一致**。实测库内 `lang_method`：`stopwords 1993 / heuristic 273 / unknown 218 / script 87`。

### 4.2 阈值（`quality/lang.py`）

- 采样：`title + text[:4000]`，`n = len(sample)`（含空格）。
- kana > 3 → `ja`；hangul > 3 → `ko`；`han > 10 且 han/n > 0.15` → `zh`；cyrillic > 15 → `ru`；arabic > 15 → `ar`；hebrew/devanagari/thai > 15 → `he/hi/th`；greek > 15 → `el`（`lang.py:78-96`）。
- 拉丁：`latin_ratio < 0.15` → `None`；词数 < 8 → `None`；停用词命中率 `best_score < 0.04` → `None`；置信度 `min(1, 0.4 + best*4 + max(0, best-second)*3)`（`lang.py:99-114`）。
- **回退行为**：不确定时返回 `(None, "unknown", 0.2~0.3)`，**不默认 en**（`lang.py:11`）。落库时 `assess_service.py:119` 把 `None` 写成字符串 `"UNKNOWN"`。实测：`UNKNOWN 238`（9.3%）。

### 4.3 规范化与编码

- `clean_html_text()` 做 `unicodedata.normalize("NFKC")` + 空白折叠（`text.py:56-58`）；`normalize_for_hash()` 再做去零宽 + 去标点（`text.py:107-111`）。
- **但解码本身没有语言/编码检测**：`collectors/http.py:45-56` 只从 `Content-Type` 读 `charset`，缺失即按 `utf-8` + `errors="replace"`；`providers.py:2005-2013` 同样只读 header。**没有 BOM 嗅探、没有 `<meta charset>` 嗅探、没有 charset-normalizer**。→ GBK/Big5 页面若无 header charset，将整篇变成替换符，脚本计数全 0 → `detect()` 返回 `None`，同时 `chars` 长度仍然"够长"从而可能通过 200 字门槛。
- 对照：v0.6 新栈已经实现了 `header → BOM → meta → charset_normalizer` 四段式并记录 `encoding_source` 与 `high_replacement_char_ratio` 告警（`research/v0.6/source_engineering/src/se_v06/detect.py:40-104`）。

### 4.4 混语页面的具体风险

1. **`processing/text.detect_language` 的判定顺序把 ja 放在 zh 之前**（`text.py:85-90`）：任何中文页只要含 > 3 个假名（常见于日文转述、片假名品牌名、`の`）就被判 `ja`。而 `quality/lang.detect` 是 `kana > 3 → ja`（`lang.py:78`）——**同样的缺陷被继承**，没有"kana 占 CJK 比例"的守卫。
2. **zh 与 en 的竞争用 `en//4` 这种经验式比例**（`text.py:89`）：中英混排（中文正文 + 大段英文引用/数据表）容易判 `en`；`ingest.detect_language` 又用 `zh > 20 and zh > ja`（`ingest.py:78`），三套阈值互不相同，同一篇文章在不同链路可得到不同语言标签。
3. **`en` 是拉丁字母的垃圾桶**：`text.detect_language` 把 fr/es/de/pt/it/nl/… 全部判成 `en`（`text.py:95-96`）。实测库内 `en 2065 / 2571`（80.3%），而 `fr 75 / ja 66 / zh 49 / es 45 …`——`en` 占比高得可疑，**未确认**其中有多少实际是其他拉丁语系被误标（`lang.detect` 会纠正，但只有走过 `assess_one` 的行才被纠正；`heuristic 273` 行说明有 273 行走的是 ingest 的精简版）。
4. 语言标签影响下游：`quote_verifier._infer_lang()` 用 `cjk_ratio >= 0.15` 自行判 zh/en（`quote_verifier.py:134-144`），**不读 `original_language`**——所以跨语言引文核验走的是另一套语言判断，与库里标签可能不一致（见 §10）。

---

## 5. 内容清洗：剥什么、XSS 怎么处理、尺寸上限

### 5.1 提取期的 DOM 剪枝（`_prune_dom`，`text.py:406-425`）

1. 整标签删除 **16 类**：`script/style/noscript/iframe/svg/form/button/input/select/textarea/canvas/video/audio/nav/footer/aside/header/template`（`text.py:408-412`）。
2. class/id 命中 `NEGATIVE_ATTR_RE` **且不命中** `POSITIVE_ATTR_RE` 的容器 → `decompose()`（`text.py:414-425`）。负向词表覆盖 `cookie/consent/gdpr/banner/advert/…/outbrain/taboola/widget/cta/subscribe-box`（`text.py:159-164`），正向词表 `article/content/entry/post/body/story/main/text/prose/markdown/chapter/rich-text/blog/detail/paragraph/transcript`（`text.py:165-167`）。

### 5.2 文本期样板删除（`strip_boilerplate`，`text.py:184-213`）

- 14 组正则（Cookie、订阅、分享、相关阅读、导航/跳转、打印、版权、广告、图片说明、阅读全文……英中双语，`text.py:137-156`）。
- 纯符号行（`re.fullmatch(r"[\s\W_]{1,12}")`）、≤1 字符行、含 ≥3 个 `›»/|•·：:` 且 <160 字的菜单行、**完全重复行（全局 set 去重）**全部丢弃（`text.py:196-209`）。
- ⚠ 全局去重是"跨全文"的：正文里合法重复的短语/署名行（例如每个小节结尾的固定句）会被删掉第二、三次出现——这会**改变字符偏移**（见 §10）。

### 5.3 安全渲染路径

```python
# backend/app/processing/text.py:61-69
def sanitize_html(html: str) -> str:
    s = SCRIPT_STYLE_RE.sub("", html)
    s = re.sub(r"<iframe[^>]*>.*?</iframe>", "", s, flags=re.I | re.S)
    s = re.sub(r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)", "", s, flags=re.I)
    s = re.sub(r"javascript:", "", s, flags=re.I)
    return s
```
- 这是**正则白名单**，不是解析器白名单。`extract.py` 只在 L1 分支把 `sanitize_html` 结果放进 `ExtractResult.html`（`extract.py:192,199,261`），L2–L6 成功时 `html=""`（`extract.py:366,372,391`）——即"抽取成功时前端拿不到富文本，只有纯文本"。
- **已知缺口（代码事实，需按严重度评估）**：
  1. **实体编码的协议不会被拦**：`href="&#106;avascript:alert(1)"` 里不存在字面量 `javascript:`，正则不动它；`sanitize_html` 不做 HTML 实体解码，浏览器却会解码执行。
  2. `<object>/<embed>/<svg>/<link>/<meta http-equiv=refresh>/<base>` 未被删除（`_prune_dom` 会删 `svg`，但那是提取路径，不是 `sanitize_html`）。
  3. `<a href="data:text/html;base64,...">`、远程 `<img src>`（IP 泄露/追踪像素）未处理。
  4. `\son\w+\s*=` 要求属性前有空白；`<img/src=x onerror=…>` 这类畸形写法依赖浏览器容错，正则不一定覆盖。
  5. 无 `rel="noopener noreferrer"`、无 `target` 处理。
- 现有测试只覆盖一条：`test_text.py:24-25`（`onclick` 与 `<script>` 被移除）。

### 5.4 尺寸上限（逐个列出）

| 环节 | 上限 | 位置 |
|---|---|---|
| 采集响应体 | `max_bytes`（`fetcher()` 配置，边读边判） | `collectors/http.py:90-99` |
| `fetch_page`（研究链路） | 5 MB；`html` 截断 `[:350000]` | `providers.py:1914, 2021` |
| `fetch_html`（信源验证） | `HTML_MAX_BYTES = 2_000_000` | `providers.py:2046` |
| feed 条目 `content_html` | `[:200000]`（先 `sanitize_html`） | `rss.py:92` |
| feed `summary` | `[:1500]` | `rss.py:87` |
| 入库 `clean_content` | `[:200000]` | `collector_runner.py:260`、`ingest.py:192` |
| 入库 `raw_content` | `[:200000]` | `collector_runner.py:262` |
| PDF | 20 MB / 60 s / 300 页 | `text.py:625-626` |
| `source_metadata.extract_note` | `[:300]` | `extract.py:63` |
| `extract_quality_reasons` | 前 5 条 | `extract.py:67` |
| `extract_trace` | 前 8 条 | `extract.py:69` |
| 语言采样 | 4000 字（+标题） | `lang.py:70`；`text.py:76` 取 2000 |
| 价值评估正文 | 6000 字 | `value.py:294`；`detect_content_kind` 用 5000（`:186`） |

---

## 6. 质量过滤：什么决定一篇文章"被保留"

要分三个不同的问题，答案不同：

### 6.1 "是否入库"（入库前）

- **订阅链路**：几乎不拦。`rules.prefilter()`（`rules.py:20-48`）只在**标题也是垃圾**时丢弃：
  - 无标题 / `NAV_TITLES` 命中 / 标题 ≤2 字 → 丢；
  - `AD_MARKERS` 命中（`sponsored/advertisement/promo code/buy now/广告/推广/优惠券/限时特惠/点击购买`）→ 丢；
  - 标题含 `404|not found|页面不存在|访问出错` 且正文 <300 → 丢；
  - `body_len < 20 且标题 < 8 字` → 丢；
  - `EVENT_ONLY` 且正文 <400 → 丢；
  - `LOW_VALUE_TITLE`（`weekly digest|newsletter|roundup|每日速递|每周精选|本周要闻`）且正文 <600 → 丢。
  - **明确不因"正文过短"丢弃**（`rules.py:24-25` 注释 + `test_text.py:49-51` 断言）。
  - 丢弃结果 = `processing_status="FILTERED"`（`collector_runner.py:266-270`）。实测库内仅 **2** 篇。
- **研究链路**：`len(body) < 200` 直接拒收（`ingest.py:133-134`）。

### 6.2 "是否算完整正文"（`quality_ok`，`text.py:256-298`）

任一不满足即不通过（`reasons` 里给出原因，任一原因存在即 False）：

| 规则 | 阈值 | 行号 |
|---|---|---|
| 长度 | `n >= min_chars`（默认 200） | `:272-273` |
| 链接密度 | `link_density(t) <= 0.35`（`http(s)://` 与 markdown 链接字符占比） | `:274-276`、`:170-181` |
| 碎片化 | `nlines >= 8 且 短行(<20字)占比 >= 0.8 且 行均长 < 30` | `:281-282` |
| 句子结构 | `n >= min_chars 且 句末标点数 < max(1, n // 1000)` | `:283-285` |
| 样板行 | 命中 `BOILERPLATE_RES` 行数 / 总行数 `> 0.5` | `:287-289` |
| 重复行 | `nlines >= 10 且 重复率 > 0.4` | `:290-292` |
| 元数据页 | `metadata_heavy()`：`hits >= 3 且 命中字符占比 >= 0.3`（`Year/Cite/Download/Submitted on/doi:/pp./ISSN/…`，且行长 ≤120） | `:293-295`、`:216-234` |
| 附件落地页 | `landing_page_heavy(t) >= 2`（`PDF, 6.2MB`/`see all updates`/`applies to england`/`attachments`/`download the file` 等，且总长 ≤1500） | `:296-297`、`:237-253` |

### 6.3 "是否进首页 / 是否有价值"

- 价值评估 `value.assess()`（`value.py:277-429`）→ 六维（impact/novelty/evidence/long_term/uniqueness/completeness）→ `_decide_tier()` 硬门槛（`value.py:432-468`）：
  - `extraction_status=="failed" 且 completeness<25` → `U`；
  - `published_at is None 或 time_state=="UNKNOWN_DATE"` → `B`（若 domain_importance≥60）否则 `U`；
  - `FUTURE_DATE` → `B`（若 ≥65）否则 `U`；`confidence < 0.35` → `U`；
  - `MARKETING/EVENT_PROMO 且 impact<55` → `D`；`ROUTINE 且 global<45` → `C`；
  - `PAPER/DATASET/ROUTINE` 封顶 `B`（除非 `global≥72 且 novelty≥65 且有突破信号` → `A`）；
  - `S`：`global≥76 且 impact≥70 且 completeness≥45 且 confidence≥0.55`；
  - `A`：`global≥62 且 impact≥55 且 completeness≥32 且 confidence≥0.45`；
  - `B`：`domain≥58 或 global≥50`；`C`：`global≥34`；否则 `D`。
- 首页门槛（`value.py:629-720`）：`HOMEPAGE_MIN_GLOBAL = 62.0`、`HOMEPAGE_MIN_CONF = 0.5`、`HOMEPAGE_MIN_COMPLETE = 35.0`、`HOMEPAGE_MAX_ITEMS = 10`、`HOMEPAGE_PER_PUBLISHER = 2`、`HOMEPAGE_PER_DOMAIN = 3`；`BACKFILL` 一律拒；`UNKNOWN_DATE/FUTURE_DATE/DATE_CONFLICT` 进"待判断"；`U` 进"待判断"。
- 提取质量**如何反哺**评分：`extraction_status=="ok"` → `evidence_value +8`、`completeness +15`、`confidence +0.15`；`failed` → `evidence_value −12`（`value.py:356-360, 391-394, 409`）。**这是"提取器误差直接变成价值分误差"的传导通道**。
- 机构侧统计口径：`research/sources.py:733` `extract_rate = extracted / articles`，其中 `extracted` 只数 `extraction_status='ok'`（`:714`）；动态分 `0.5*high + 0.3*extract_rate + 0.2*events/5 − 0.3*dup`（`:737-738`）。

---

## 7. 真实站点上会压低提取产出的具体失败模式（逐条对应代码）

| 失败模式 | 代码里的探测/后果 | 证据 |
|---|---|---|
| **JS 渲染 / SPA 空壳** | `page_diagnose`：`js_shell = script_count>=12 且 text_chars<1200`；`js_likely = script_count>=15 且 text_ratio<0.15`（`text.py:604-606`）→ L8 返回 `code="js_shell"`（`extract.py:425-429`）。全程**无 Playwright/无渲染** | 文档归因：41% 的 partial 是 feed 只给摘要，其中相当部分正文页是 JS（`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:69-72`） |
| **登录墙 / 付费墙 / 验证码** | `detect_access_barrier()` → `status="skipped"`，**不抓、不重试、不走其他层**（`extract.py:272-278`）。判定：`isAccessibleForFree:false`、标题黑名单且 `vis_len<4000`、付费/登录/CAPTCHA 词表且 `vis_len<4000/3000`（`text.py:320-350`） | 实测 `55.56%` 样本中 5/18 是 `doi.org` 403 |
| **反爬 403 / TLS 指纹** | 订阅链路 `res.status >= 400` 直接 `failed`（`collector_runner.py:104-108`）；研究链路 403 后尝试 `jina_reader` 兜底（`providers.py:1983-2003`、`:2023-2027`） | `docs/v0.5/07:24`、`docs/v0.5/02:61` |
| **PDF-only** | 订阅链路**从不传 `pdf_bytes`** → `from_webpage()` → `extract_article(html=...)` → 无 L6（`extract.py:221-226`、`384-400`）；研究链路 `fetch_page` 对 `application/pdf` 直接 `UNSUPPORTED_CONTENT_TYPE`（`providers.py:2015-2018`） | Q05/Q08 两条（`evidence/v0.5/search_benchmark_36q_after.json`） |
| **表格密集** | trafilatura 传 `include_tables=True`，但 `readability_extract` 只吃 `td/th`（`text.py:457, 514`）；`quality_ok` 的"碎片化"规则（短行占比 ≥0.8 且行均 <30）**会杀掉纯表格页**（`:281-282`）；`metadata_heavy` 也会误伤（`:231-234`） | 代码事实 |
| **iframe 内正文** | `_prune_dom` 直接 `decompose()` 全部 `iframe`（`text.py:408-412`）；`sanitize_html` 也删（`text.py:66`） | 代码事实 |
| **懒加载（lazy-load / 分页）** | 无任何 `lazy`/`data-src`/分页抓取逻辑；`structured_container_text` 每个选择器只取前 3 个节点（`text.py:558`），`_site_selector_text` 只取前 5 个（`extract.py:176`） | 代码事实 |
| **GBK/Big5/无 charset 声明** | 解码只看 `Content-Type`，`errors="replace"`（`http.py:45-56`、`providers.py:2005-2013`）→ 整篇变 `\ufffd`；长度仍可能 ≥200，`quality_ok` 的"句子结构"规则会挡掉大部分（无句末标点），但**语言判成 UNKNOWN 且文本已毁** | 实测 `lang UNKNOWN 238` |
| **数据集/记录页冒充全文** | 有专门机制：`dataset_like` → 强制 `partial`（`extract.py:364-371`）；但订阅链路**从不传 `dataset_like`**（只有 `scripts/extract_report.py:212` 传） | 代码事实 |
| **附件落地页（gov.uk 式）** | `landing_page_heavy >= 2` → 不判 ok（`text.py:296-297`） | 代码事实 |
| **站点改版导致选择器失效** | L5 本应兜底，但**0 个 adapter 配了 `content_selector`** → 该兜底不存在 | 自测 `adapters_with_content_selector: 0`；`docs/11_KNOWN_LIMITATIONS.md:22-23` 已自认"选择器会随改版失效" |
| **超长页/巨型 HTML** | `fetch_page` html 截断 350k（`providers.py:2021`），`raw_content` 200k（`collector_runner.py:262`） | 代码事实 |
| **重定向到 PDF/非同域** | 研究链路逐跳 SSRF 校验（`providers.py:1968-1978`）；`content_type` 非文本即拒（`:2015-2018`） | 代码事实 |

---

## 8. 现有测试覆盖与**未覆盖**场景

### 8.1 存在什么

| 层 | 测试 | 内容 |
|---|---|---|
| 文本/URL | `backend/tests/test_text.py:9-51` | `canonical_url`、`clean_html_text`、`sanitize_html`（1 条）、`content_hash`、`sim_ratio`、`normalize_for_hash`、`rules.prefilter` |
| 语言 | `test_text.py:15-18`（3 断言）、`test_quality.py:75-92` | `detect_language` zh/en/ja；`lang.detect` fr/None/zh/ja/ru/es |
| 日期 | `test_v042_evidence_gaps_dates.py:799-896` | 8 级瀑布逐级断言：CROSSREF、JSON-LD `@graph`、OG、meta、`<time>`（含 footer 排除）、arXiv ID、中文署名、URL 路径、动态/静态 `Last-Modified` |
| 日期语义 | 同文件 `:899-924` | 无日期入库 → `UNKNOWN_DATE` + `precision=UNKNOWN`，不进 24h/简报/首页 |
| 引文核验 | `:175-233` | 逐字/规范化/翻译/伪装/空引文 6 例 |
| 时间模型/价值/首页 | `test_quality.py:22-71, 96-194` | 时间状态、简报窗口、领域不继承机构、层级门槛、配额 |
| 提取分层 | **不在 pytest 里**：`scripts/extract_report.py:822-929` 的 `selftest` | L1/L2/L4/L5(注入配置)/L5 未配置/L6 PDF/L7/L8/付费墙 skipped + 5 条 `quality_ok` 用例；证据 `evidence/v0.2.1/extraction_layer_selftest.json` = **15 passed / 0 failed** |

### 8.2 明确**没有**覆盖的（这是本层的最大工程风险）

1. **`processing/extract.py` 零 pytest**：全仓 `backend/tests/*` 中 144 个 `def test_`，**没有一处** `import` 或调用 `processing.extract`（`grep` 实证）。`extract_article()` 的任何回归只会被手工脚本发现。
2. **零单测**：`quality_ok`（只有 selftest 的 5 个固定串）、`readability_extract`（打分逻辑、兄弟合并、3 层传播全无断言）、`structured_container_text`、`strip_boilerplate`（14 组正则一条没测）、`metadata_heavy`、`landing_page_heavy`、`detect_access_barrier`（付费墙/登录/验证码/CAPTCHA 各分支）、`page_diagnose`（`js_shell`/`js_likely` 阈值）、`parse_jsonld`（`@graph`/坏 JSON/`articleBody` vs `description`）、`guess_meta`、`pdf_backend`/`extract_pdf_text`（加密、超限、超时、非 PDF 头）。
3. **层间择优逻辑无测试**：`passing[0]` + "长 5% 才换层"（`extract.py:352-358`）的行为没有任何断言；selftest 里 L5 用例的 `chosen_method` 实际是 `trafilatura`（`extraction_layer_selftest.json` `L5_site_selector_used.got.chosen_method = "trafilatura"`），说明"选择器赢出"这件事从未被真正验证。
4. **无编码/乱码用例**：没有任何 GBK/Big5/UTF-16/BOM/无 charset 的测试。
5. **无混语用例**：`zh+ja`、`zh+en` 长篇混排、纯片假名品牌名中文页，均无测试。
6. **无真实站点夹具**：所有 HTML 夹具都是 300~450 字的合成片段（`FIXTURES`），无真实 SPA、无懒加载、无表格页、无 gov.uk 附件落地页的真实快照。`research/v0.6/source_engineering/corpus/snapshots/` 目录存在但（本次查看）为空。
7. **无 PDF 真实样本**：selftest 用 `_mk_pdf()` 现造 995 字节 PDF（`extraction_layer_selftest.json` `fixture_bytes: 995`），覆盖不了真实 300 页报告的版面/表格/扫描件。
8. **无"提取→引文核验"端到端测试**：没有测试断言"`clean_content` 被 200k 截断后 `char_end` 是否仍精确"。
9. **无回归保护**：`extract_method` 遥测丢失（§0-4）这类问题不会被任何测试发现。

---

## 9. 若替换为 adapter stack（trafilatura / readability / bs4-selector / PyMuPDF / Playwright），需要改哪些点

### 9.1 现有调用点（精确到行）

**生产代码（唯一 3 个）**：
```python
# backend/app/services/collector_runner.py:97
ex = extract.from_feed_html(item.content_html, item.title)
# backend/app/services/collector_runner.py:106
ex = extract.from_webpage(item.url, res.text)          # → extract_article(url=..., html=...)
# backend/app/services/collector_runner.py:114
ex = extract.from_summary_only(item.summary)
```
`extract.from_webpage()` 只是 `extract_article(url, html)` 的别名（`extract.py:221-226`），因此**真正要替换的实现点只有一个：`extract_article()`**（`extract.py:232`）。

**脚本/评测**：`scripts/extract_report.py:191`（PDF 分支）、`:209`（HTML 分支，传 `fallback_summary/title_hint/dataset_like`）、`:836-906`（selftest 10 处）。

**第二条独立链路（必须一起改，否则只改一半）**：
```python
# backend/app/research/providers.py:1891
def _extract_with_trafilatura(html: str, url: str) -> tuple[str, str]
# 调用点
backend/app/research/providers.py:2020   text, title = _extract_with_trafilatura(html, current)
```
以及 jina 兜底（`providers.py:1996`、`:2024`）与 `fetch_page()` 的 5MB/350k 截断（`:1914`、`:2021`）。该链路没有分层判定，产物直接进 `pipeline.py:508-516` 的 200 字硬门。

### 9.2 需要保持不变的对外契约

若要最小化改动，替换层必须继续满足下列签名与语义（否则 `collector_runner` 与脚本会一起坏）：

```python
def extract_article(url: str = "", html: str | None = None, *,
                    feed_html: str | None = None,
                    fallback_summary: str | None = None,
                    title_hint: str | None = None,
                    pdf_bytes: bytes | None = None,
                    content_type: str | None = None,
                    ep_id: str | None = None,
                    dataset_like: bool = False,
                    min_chars: int = 200) -> ExtractResult          # extract.py:232-240
def from_feed_html(html: str, title_hint: str | None = None) -> ExtractResult   # :185
def from_webpage(url: str, html: str) -> ExtractResult                          # :221
def from_summary_only(summary: str, note: str = "...") -> ExtractResult         # :205
def from_fetch_error(error_type: str, message: str = "") -> ExtractResult       # :215
```
`ExtractResult` 的字段被下游吃：`status`（写 `articles.extraction_status`，`collector_runner.py:259`）、`content`（写 `clean_content`，`:260`）、`html`（`:99/107`）、`note`（写 `source_metadata.extract_note`，`:257`）、`language`/`title`/`published_hint`/`method`/`code`/`quality`/`trace`（`extract.py:47-58`）。**`status` 的取值集合 `{ok, partial, failed, skipped}` 有硬语义**：`ok` 影响 `value.py` 的 6 处加分、`sources.py:714` 的 `extract_rate`、`workspace.py:157` 的成功率分子。

### 9.3 建议的替换位点（不改调用方）

1. **保持 `extract_article()` 为唯一门面**，内部改为 adapter 注册表：`[PlaywrightRender, Trafilatura, ReadabilityLxml, Bs4Selector(站点), PyMuPDF, SummaryFallback]`，每个 adapter 返回 `(text, meta)` 并带 `elapsed_ms/cost`，用现有 `_try_layer()`（`extract.py:145-151`）记录 trace。
2. **新增 `content_type`/`pdf_bytes` 的真实传入**：`collector_runner._prepare_item()`（`:94-117`）当前丢了 `content_type` 与 PDF 字节——这是替换 PDF adapter 之前必须先补的**上游修复**。
3. **修掉 `extract_method` 遥测丢失**：把 `source_metadata` 构造从 `collector_runner.py:257-258` 改为合并 `ex.as_metadata()`（`extract.py:60-70`）。否则换任何 adapter 都无法从库里证明效果。
4. **第二条链路合并**：把 `providers._extract_with_trafilatura()`（`:1891-1911`）改成委托 `extract.extract_article()`，否则研究链路仍在用一套无判定、无 trace 的旧实现。
5. **`config/adapters/*.yaml` 补 `content_selector`**（当前 0/6），否则 bs4-selector adapter 永远空转（`extract.py:106-108`、`:337-350`）。
6. **v0.6 已有雏形可复用**：`research/v0.6/source_engineering/src/se_v06/html_extract.py` 已按 adapter 拆分（`extract_trafilatura:98`、`extract_readability:147`、`extract_bs4_heuristic:185`、`extract_selector:245`、`run_all:287`），`detect.py:40-104` 已是四段式解码，`dates.py:108` 是 HTML 日期入口，`pdf_extract.py` 为 PDF 适配层。**建议 v0.6 直接把这套作为 `extract_article()` 的实现体，而不是再写一遍。**

---

## 10. 会**静默污染**证据核验 / 弱信号评分的地方（按严重度）

### 10.1 会破坏"引文逐字核验"的

1. **`clean_content` 200k 截断**：`collector_runner.py:260`、`ingest.py:192` 都截 200000 字符；`quote_verifier.verify_quote()` 的全部偏移（`exact_substring`、`normalized_*_span`、`high_overlap_window`）都相对传入的 `article_text` 计算（`quote_verifier.py:427-608`）。**原文 20 万字之后的内容永远无法被核验**，且失败原因是 `quote_not_found_in_article`——看起来像"AI 编造"，实则"文本被截断"。实测库内 `signal_evidence_links` 42 条 `char_end` 均 < 200000（本次查询：`char_end>200000` 为 0），所以**当前尚未暴露**，属潜在风险。
2. **`strip_boilerplate` 的全局去重会改写偏移**：它不是只删噪声，还会删"重复出现的同文行"（`text.py:206-209`）。如果正文里同一句话在不同小节重复，第二次出现被删 → 保存的 `clean_content` 与被提取的原页不再逐字对应；引文若来自被删片段则核验失败。
3. **`clean_html_text` 的数值实体不还原**：`HTML_ESCAPE` 只覆盖 12 个命名实体（`text.py:28-29`），`&#8217;`、`&#x2014;`、`&ldquo;` 等**保持原样**。`quote_verifier` 做 NFKC + 引号归一（`quote_verifier.py:147-169`），但**不做 HTML 实体解码**——从渲染页面复制的引文（含真正的 `'`"`）与库里存着的 `&#8217;` 不匹配。
4. **`scripts/extract_report.py --apply` 会覆盖 `clean_content` 与 `content_hash`**（`:538` 附近写回）：历史证据行的 `char_start/char_end` 若指向旧正文，重提取后偏移全部失效。审计报告 `06:76-78` 的 `31/31`、`42/42`、`19/19` 是**当时快照**的核验结果，不保证重提取后仍成立。
5. **`sanitize_html` 不删 `data:`/实体协议**（§5.3）：若前端用 `html` 字段做富文本渲染，证据卡片可能被注入，但这属于展示层风险，不影响偏移。

### 10.2 会让"日期证据"变弱的

6. **RSS `updated` 冒充 `published`**（`rss.py:93`）：弱信号检测器依赖 `published_at` 做时间窗口与 `BACKFILL` 判定（`time_model.py:66-70`，`detector.py` 排除 `BACKFILL`/`UNKNOWN_DATE`），一个被刷新的旧条目会被当成"新发生"。
7. **`published_at_source`/`published_precision` 在订阅链路不落库**（实测 2298 NULL / 2570 UNKNOWN）：`events/dossier.py:68` 与 `api/homepage.py:76` 只能用 `"DAY" if published_at else "UNKNOWN"` 猜精度——**任何精度声明都是猜的**。
8. **`LocalCorpusProvider` 把库内日期以 `HIGH` 回吐**（`providers.py:1734`）→ `date_extractor.py:579-586` 直接采信，provenance 从"RSS updated 兜底"升级为"结构化 API 元数据"。
9. **URL 路径日期只有 DAY 精度但被当作日级真值**（`:491-508`）：`/2026/11/` 这类只到月的 URL **不会被匹配**（正则要求三段），但 `/2024/01/01/happy-new-year` 这类模板页会命中；脚本已排除 `uploads` 场景靠"必须完整年月日"隐式实现，**未确认**是否覆盖 `/news/2024/12/31/year-in-review` 这类"年末综述"页。
10. **事实层面不一致（需人工裁决）**：实测 `published_at IS NULL = 361`，但 `time_state='UNKNOWN_DATE' = 251`，且 `published_at IS NOT NULL AND time_state='UNKNOWN_DATE' = 0`。说明有 **110 篇 `published_at` 为空但 `time_state` 不是 `UNKNOWN_DATE`**——违反 `time_model.compute_time_state()` 的 `pub is None → UNKNOWN_DATE` 不变式（`time_model.py:62-65`）。**未确认**成因（疑似后续写入路径覆盖 `time_state` 而未同步 `published_at`，或迁移遗留）。这会让"时间状态"统计与"无日期文章数"两个口径互相矛盾。

### 10.3 会让"语言标签 / 数字核验"变弱的

11. **`en` 垃圾桶**（§4.4）：`text.detect_language` 把任何拉丁语系判成 `en`；若某条弱信号按语言分组统计，法语/西语会被并进 en。`heuristic 273` 行说明 ingest 链路只做了 zh/ja/ru/en 四分类。
12. **`numcheck` 的"可解释"放行过宽**：
    - `date_components()` 把日期拆成 `"11"`、`"28"` 这类分量字符串（`numcheck.py:65-76`），`attributable()` 先做 `str(int(v)) in src_dates`（`:86-87`）→ 生成文本里**任意** 11、28、2026 都能被"原文日期分量"解释；
    - `_close()` 容差 `max(|b|*0.02, 0.02)` + `round()` 双向比对 + `×100` 百分比互认（`:79-95`）→ 26.97 与 27、0.27 与 27 都放行；
    - 默认 `strict=False` 让**所有 ≤30 的无单位整数不判编造**（`:98-100, 117-118`）——这正是"编造小数字"最常见的形态；
    - `values()` 会把 1990~2100 的年份当普通数字放进集合，于是"2030 年"这类未来年份只要原文任意处出现过 2030 就算可追溯。
    结论：`numcheck` 是"不误杀"导向的宽松守门，**不能当作"数字全部可追溯"的证明**；文档中"数字可追溯"的表述应以 `suspect_tokens()` 的待复核量为准。
13. **价值分被提取状态直接拉动**：`extraction_status` 一处变化会同时改 `evidence_value`(+8/−12)、`completeness`(+15/+5)、`confidence`(+0.15)、`_decide_tier` 的 `U` 门槛（`value.py:356-360, 391-394, 409, 435-436`）。**当提取器把 300 字 feed 摘要判成 `ok` 时，一篇只有摘要的稿子会拿到"完整正文"的全部加分**；而由于 §0-4 的遥测缺失，事后无法用 `extract_method` 分辨。
14. **`ok` 的语义污染（最实质的一条）**：`from_feed_html()` 只要 `quality_ok(200 字)` 通过就返回 `status="ok"`（`extract.py:190-194`），而 `collector_runner.py:96` 的门槛是 `content_html > 400 字符`（HTML 长度，非文本长度）。**400 字符的 RSS description 很容易产出 200+ 字的"合格"文本** → 判 `ok`、拿满分、且永不尝试抓原页（L1 即返回）。历史上"完整正文率"口径的可信度依赖于此，而**没有任何证据能区分库里 1447 篇 `ok` 里有多少是 feed 摘要**（`extract_method` 缺失）。这是我在本次审计中最想标红的一处。

---

## 11. 本次实测的库内快照（只读查询，用于校准上述结论）

```
articles = 2571
extraction_status : ok 1447 / partial 777 / failed 347        → ok 率 56.28%
source_metadata.extract_method 存在：265 篇
    (trafilatura 214 / article_tag 46 / jsonld 2 / pdf 2 / readability 1)
    其余 2306 篇无 extract_method（含全部 777 partial 与 347 failed）
published_at_source : NULL 2298 / UNKNOWN 272 / API_METADATA 1
published_precision : UNKNOWN 2570 / DAY 1
published_at IS NULL : 361        time_state='UNKNOWN_DATE' : 251（其中 published_at 非空 0 篇）
time_state : BACKFILL 1391 / NEW 700 / UNKNOWN_DATE 251 / UPDATED 199 / FUTURE_DATE 30
original_language : en 2065 / UNKNOWN 238 / fr 75 / ja 66 / zh 49 / es 45 / ru 10 / pt 5 / ko 4 / el 4 / hi 3 / de 3
lang_method : stopwords 1993 / heuristic 273 / unknown 218 / script 87
duplicate_of 非空 75 篇；processing_status='FILTERED' 2 篇
signal_evidence_links：42 条有偏移，char_end>200000 的 0 条
config/adapters/*.yaml：6 个，含 content_selector 的 0 个
backend/tests：144 个 test 函数，import processing.extract 的 0 个
```

---

## 证据索引

**源码（backend/app）**
- `processing/extract.py:4-15` 分层说明；`:30-32` PAYWALL_MARKERS；`:35-36` LAYERS；`:38-40` MIN_BODY_CHARS/FEED_MIN_CHARS/MIN_FALLBACK_CHARS；`:46-70` ExtractResult 与 `as_metadata()`（**无调用方**）；`:76-135` 站点选择器加载；`:141-151` `_clean`/`_try_layer`；`:154-166` `_soup_article`/`_trafilatura`（161-163 trafilatura 参数）；`:169-179` `_site_selector_text`；`:185-202` `from_feed_html`；`:205-218` `from_summary_only`/`from_fetch_error`；`:221-226` `from_webpage`；`:232-240` `extract_article` 签名；`:255-265` L1；`:268-278` barrier→skipped；`:281-298` L2 及 `jl_credible`(286-287)；`:301-310` L2b；`:313-322` L3；`:325-334` L4；`:337-350` L5；`:352-358` 择优（5%）；`:364-371` dataset_like→partial；`:384-400` L6；`:403-420` L7；`:423-435` L8
- `processing/text.py:18-29` 正则与实体表；`:32-46` canonical_url；`:49-58` clean_html_text（56 NFKC）；`:61-69` sanitize_html；`:72-97` detect_language（85-96 阈值）；`:100-111` content_hash；`:137-156` BOILERPLATE_RES；`:159-167` NEG/POS ATTR；`:170-181` link_density；`:184-213` strip_boilerplate；`:216-234` metadata_heavy；`:237-253` landing_page_heavy；`:256-298` quality_ok；`:320-350` detect_access_barrier；`:353-403` parse_jsonld；`:406-425` _prune_dom；`:428-434` _is_link_list；`:437-532` readability_extract（461-471 打分、485-492 ±25、499-510 兄弟合并）；`:535-581` structured_container_text；`:584-608` page_diagnose（604/606 js 阈值）；`:611-622` pdf_backend；`:625-690` extract_pdf_text；`:693-712` guess_meta
- `processing/rules.py:11-17` 常量；`:20-48` prefilter；`:24-25`"正文过短不丢弃"注释
- `research/date_extractor.py:33` TRUSTED_HIT_CONFIDENCE；`:47-66` meta 键表；`:103-110` _plausible；`:113-262` _parse_flexible_date；`:295-337` JSON-LD；`:340-369` OG/meta；`:372-398` `<time>`；`:401-488` 站点/署名；`:491-508` URL；`:511-536` htmldate（525-533 © 年拦截）；`:554-563` Last-Modified 动态判定；`:579-600` 第 1 级；`:602-676` 第 2–8 级
- `quality/lang.py:18-29` SCRIPTS；`:32-53` STOPWORDS；`:69-114` detect（78-96 脚本阈值、99-113 拉丁打分）
- `quality/time_model.py:25-37` 状态与阈值（72h/6h/24h）；`:46-76` compute_time_state
- `quality/numcheck.py:17-21` 单位/数字正则；`:65-76` date_components；`:79-95` attributable/_close；`:98-100` _is_small_count；`:103-135` fabricated/suspect
- `quality/value.py:45-53` 弱信号词；`:175-274` detect_content_kind；`:277-429` assess（294 正文 6000 字、356-360/391-394/409 提取状态加分）；`:432-468` _decide_tier；`:629-720` homepage_gate
- `quality/assess_service.py:83-84` 语言覆盖；`:98-121` 返回字段；`:119` `original_language` 覆盖注释；`:225-236` load_candidates 时间条件
- `services/collector_runner.py:94-117` _prepare_item（L1/L2 门 + 不传 pdf/content_type）；`:248-265` Article 构造（缺 published_at_source/precision）；`:257-258` source_metadata 只写 extract_note/thin_content；`:260-262` 200k 截断；`:266-270` prefilter→FILTERED；`:288-305` assess_one
- `research/providers.py:1891-1911` `_extract_with_trafilatura`（第二套抽取）；`:1983-2003` 403→jina 兜底；`:2015-2018` PDF 不支持；`:2020-2027` 抽取与 jina 升格；`:1709-1737` LocalCorpus 以 HIGH 回吐日期（1734）；`:1914` 5MB；`:2021` html 350k
- `research/ingest.py:70-85` 第三套语言识别；`:133-134` 200 字硬门；`:145-161` 日期补抽取；`:190` `lang_method="heuristic"`；`:192` 200k 截断；`:202-203` 写 published_at_source/precision
- `research/pipeline.py:112-121` detect_published_at；`:508-516` 200 字门；`:519-535` 8 级日期；`:579-588` 入库带溯源
- `research/quote_verifier.py:81-121` 结果结构（snippet 必须等于切片）；`:387-608` verify_quote（427 精确、434-456 规范化、600-608 滑窗）
- `collectors/rss.py:87-96` summary 1500/200k、`published_at = published or **updated**`(93)、language(96)
- `collectors/html_list.py:43-68` 日期格式与"失败返 None"
- `collectors/http.py:45-56` 只用 header charset + replace
- `api/workspace.py:145-199` `/collections/status`，成功率公式(194)
- `research/sources.py:711-746` extract_rate(733) 与动态分(737)
- `api/homepage.py:76`、`events/dossier.py:68` 精度回退成 `DAY/UNKNOWN`

**脚本与证据**
- `scripts/v05_search_bench.py:186-218` fetch_probe 定义（189 抽样前 18、200 chars>=200、216 valid_body_rate）
- `evidence/v0.5/search_benchmark_36q_after.json` `fetch_probe`：attempted 18 / ok 11 / text_ge_200 10 / html_retained 9 / 0.5556；逐条 URL 与错误
- `evidence/v0.5/search_benchmark_36q_before.json` `fetch_probe`：attempted 11 / text_ge_200 10 / 0.9091（分母不同，不可比）
- `evidence/v0.5/stage_d_gate_review.md:16`、`:82` 10/18 表述
- `scripts/extract_report.py:186-240` 抓取探测与失败归因；`:209-216` 分层重跑；`:538` 写回 extract_method；`:800-929` selftest（10 层 + 5 质量用例）
- `evidence/v0.2.1/extraction_layer_selftest.json`：passed 15 / failed 0；`env` = `{pdf_backend: pypdf, trafilatura: 2.4.0, adapters_with_content_selector: 0}`

**文档**
- `docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md:11`（8 级日期"已实现并验证"）、`:13`（55.56% (10/18)）、`:24-25`（反爬/PDF 边界、不绕过）、`:32`（272 篇 UNKNOWN_DATE）
- `docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md:18`、`:118`（复述 55.56%）、`:65`（88 篇 UNKNOWN_DATE 被隔离）
- `docs/v0.5/02_SEARCH_AND_CLUSTERING_BENCHMARK.md:40`（55.56% 表格行）、`:61`（政府/学术站 >90%、综合 61.1%）
- `docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md:81`（去偏置遥测 88/267/112/119/113）
- `docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md:10-15`（起点 688/555/292=44.8%）、`:17-26`（失败原因分类）、`:44-55`（120 条回测）、`:57-63`（819=53.4%）、`:65-77`（未达 70%、72/83=86.7% 但不当指标）
- `docs/v0.2.1/10_KNOWN_LIMITATIONS.md:21`（53.4%，原 44.2%）
- `docs/v0.2.1/09_REGRESSION_TEST_REPORT.md:63`（44.2%→53.4%）；`docs/v0.2.1/00_UPGRADE_SUMMARY.md:41,51`；`docs/v0.2.1/01_BASELINE_AUDIT.md:32-40,116`；`docs/v0.2.1/08_QUALITY_BENCHMARK.md:429`
- `docs/03_COLLECTION_ENGINE.md:64`、`docs/08_TEST_REPORT.md:70`、`docs/00_PRODUCT_REQUIREMENTS.md:63`（393/398/220 = 38.9%）
- `docs/11_KNOWN_LIMITATIONS.md:20-23`（约 40%、partial 39.4%、6 个 html 适配器会失效）
- `evidence/acceptance_record.md:95,103`（524/531/239 = 40.5%）
- `docs/12_NEXT_PHASE_HANDOFF.md:16,65`（目标 70%/≥60% 未勾选）
- `docs/v0.4.1/07_KNOWN_LIMITATIONS.md:65-67`（232/232 无发布时间）；`docs/v0.4.1/06_INDEPENDENT_ACCEPTANCE.md:113`
- `research/v0.6/source_engineering/src/se_v06/html_extract.py:98,147,185,245,287`（adapter 雏形）；`detect.py:40-104`（四段式解码）；`dates.py:108`；`pdf_extract.py`
