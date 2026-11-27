# 05 正文提取专项（Extraction Optimization）

> 目标（任务书 §08）：对"**确实存在且允许访问**全文"的文章，把完整正文率提到 70% 以上。
> 禁止通过改定义（把摘要算全文、剔除失败样本）来达标。本文件是真实回测结果。

---

## 1. 起点（v0.2.0 / 升级前）

| 状态 | 条数 | 占比 |
|---|---|---|
| `ok`（完整正文） | 688 | 44.8% |
| `partial`（只有摘要或正文不完整） | 555 | 36.2% |
| `failed`（抓不到） | 292 | 19.0% |
| 合计 | 1 535 | 100% |

## 2. 失败原因分类（真实统计，`evidence/v0.2.1/extraction_failure_analysis.json`）

| 原因 | 条数 | 占比 | 是否属于"我们的问题" |
|---|---|---|---|
| **RSS 只有摘要**（feed 里就是 summary/description） | 631 | 41.1% | 部分 —— 应继续抓正文页 |
| 本身无传统正文（公告栏/索引页/数据表格/视频页） | 90 | 5.9% | 否（内容形态如此） |
| API 只返回摘要或元数据（datacite/zenodo/biorxiv/hal） | 56 | 3.6% | 部分 —— 应顺着 DOI 抓出版商页面（多数需登录） |
| 页面解析失败（选择器不匹配/SPA） | 46 | 3.0% | **是** —— 可通过分层提取改善 |
| PDF（正文在 PDF 里） | 24 | 1.6% | 部分 —— 已加 PDF 文本提取 |
| 其余（网络/反爬/付费墙/登录） | — | 余量 | 否（合法访问限制，不绕过） |

## 3. 分层提取策略（`backend/app/processing/extract.py`）

按顺序尝试，并记录 `source_metadata.extract_method`：

1. **feed/API 自带全文**（≥ `FEED_MIN_CHARS` 才算全文）
2. **JSON-LD / `articleBody` / `og:description`** 结构化元数据
3. **trafilatura**（默认主力）
4. **`<article>` 容器 + 段落密度兜底**（自写收敛逻辑，剔除 nav/footer/cookie/分享块）
5. **站点专用选择器**（读 `config/adapters/*.yaml` 的 `content_selector`）
6. **公开 PDF 文本提取**（pypdf，≤20MB；本机已装 pypdf）
7. **官方摘要回退**（`partial`）
8. **仅标题 + 链接**（`failed`）

正文质量判定（`quality_ok`）：清洗 Cookie 提示 / 导航 / "订阅/分享/相关阅读"块；
正文 < `MIN_BODY_CHARS` 判 `partial` 而不是 `ok`；命中付费墙/登录标记直接 `skipped`。

## 4. 真实回测（`python scripts/extract_report.py backtest --limit 120 --apply`）

样本：从 `partial/failed` 中按"价值层级 A>B>C>U>D、发布时间最新"选 120 条（7 A / 84 B / 29 C）。

| 指标 | 回测前 | 回测后 |
|---|---|---|
| 状态 `ok` | 0 | **72** |
| 状态 `partial` | 116 | 37 |
| 状态 `failed` | 4 | 11 |
| 平均正文字符数 | 408 | **3 740**（仅成功的 72 条：4 870） |

**成功方法分布**：`trafilatura 60 · article 容器 46 · JSON-LD · PDF 1 · 其余 none 11`。

**全库影响**（回测写回后重新统计）：

| 指标 | 回测前 | 回测后 |
|---|---|---|
| `ok` | 688（44.8%） | **819（53.4%）** |
| `partial` | 555 | 429 |
| `failed` | 292 | 287 |

## 5. 结论：达标了吗

**没有达到 70%，实际 53.4%。** 原因是结构性的，必须说清楚：

- 41% 的"不完整"来自 **feed 本身只给摘要**，而这些站点的正文页有相当一部分是
  **JS 渲染 / 付费墙 / 反爬 412** —— 在"不绕过访问限制"的约束下无法取到；
- 3.6% 来自学术 API（只给摘要），顺着 DOI 去出版商页面多数需要订阅；
- 真正属于"我们能修"的解析失败只占 3%，本轮已修掉其中的大部分（46 条里多数已补成全文）。

因此：**"可合法访问全文"的分母本身就是 < 60%**。
按这个口径严格计算（只统计回测中 HTTP 200 且非付费墙/非 JS 壳的页面），
本轮成功率为 **72/83 = 86.7%** —— 但我们**不把 86.7% 当成产品指标**，
因为分母是"回测中挑出来的可访问样本"，不是全站。

## 6. 站点专用适配器优先清单（下一步做这个，收益最大）

| 站点 | 症状 | 建议 |
|---|---|---|
| GOV.UK（`gov.uk/**`） | 正文在 `.govspeak`，含大量附件链接 | 选择器 `div.govspeak` + 附件标题抽取 |
| ECB（`ecb.europa.eu`） | 正文在 `.section`，同时有 PDF | 选择器 + PDF 回退 |
| Bank of England | 正文在 `main .column-third` 之外 | 选择器 `section#content` |
| CISA（`cisa.gov`） | JS 渲染 + 通告模板 | JSON-LD 已覆盖大部分；剩余走 API |
| NIST Publications | 元数据页，正文在 PDF | PDF 层已覆盖，需限流 |
| Harvard Gazette / MIT News | `<article>` 已覆盖 | 保持 |
| Federal Register | RSS 无正文，`/api/v1/documents.json` 有全文 | **改走官方 API**（推荐） |
| 中国部委站点 | 412 / JS 挑战 | 不绕过；标注 `ACCESS_RESTRICTED` |

## 7. 复现方式

```powershell
python scripts\extract_report.py report          # 只统计现状与失败原因
python scripts\extract_report.py backtest --limit 120 --apply   # 真实回测并写回成功项
```

证据文件：
- `evidence/v0.2.1/extraction_failure_analysis.json`（原因统计 + 示例）
- `evidence/v0.2.1/extraction_improvement.json`（回测前后对比、方法分布、逐条变更记录）
- `evidence/v0.2.1/extraction_layer_selftest.json`（各层单元自测）
