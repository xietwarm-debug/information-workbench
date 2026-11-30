# 05 · 采集与正文质量（Phase D）

> 关联缺陷：**AUD-COL-01（P1）/ AUD-COL-02（P1）/ AUD-COL-03（P1）** + UI-01 写入侧
> 数字来源：`research/v0.6.2/records/col_repro/`、`records/col_repro/*`、验收库 `data/runtime/v062_acceptance.db`、
> `research/v0.6.2/corpus_v062/`（13 个真实冻结样本）、台账 `01_DEFECT_RESOLUTION_REGISTER.json`

**一句话结论**：正文不再是"抓到了但被丢掉"——feed 自带的 `summary`/`content:encoded` 真实文本被透传，
摘要降为兜底，缺正文的材料进**可重试、可恢复、公平轮转**的补全队列并**版本化回填**；
内容完整性用六态 `content_grade` 表达，摘要永不冒充全文。

> 本轮**没有**用"提高请求预算"来掩盖问题：审计给的验收条件是"预算=1、3 条空正文、至多 3 轮全部补全、
> 第四轮 0 请求"，我们在这个约束下通过，而不是把 `max_detail_fetches` 调大。

---

## 1. AUD-COL-01：feed 正文被适配器丢弃

| 指标 | before | after | 证据 |
|---|---|---|---|
| `CollectedItem.summary` | **0 字** | **26 字**（fixture 摘要原文） | `col_repro/col01.json` |
| `CollectedItem.content_html` | **0 字** | **861 字**（`content:encoded` 原文） | 同上 |
| 报告的 `text_chars` | 861（HTML 长度，**虚报**） | **803**（= `clean_content` 实际长度） | 同上 |
| 详情请求数 | — | **0**（有全文即不抓详情） | 同上 |
| 落库 `clean_content` 是否含正文尾部句子 | 否（空） | **是** | `test_v062_collection.py` |

---

## 2. AUD-COL-02：重复旧条目耗尽详情预算 + 成功正文不回填

审计原始反例：固定顺序列表、详情预算=1、3 条初始空正文。

| 轮次 | before 行为 | after 行为 |
|---|---|---|
| 第 1 轮 | 请求列表第 1 条（旧材料）→ 抓回 2342 字正文 → duplicate 分支丢弃 | 请求第 1 条 → **回填成功**（`-0`） |
| 第 2 轮 | 又打第 1 条 → 又丢弃 | 请求第 2 条（`-1`） |
| 第 3 轮 | 又打第 1 条 → 3 条仍全空 | 请求第 3 条（`-2`）；**3 条全部 1706 字** |
| 第 4/5 轮 | **继续请求**（永远打前几条） | **0 请求**（队列 DONE×3, due=0） |

请求序列实测：`[1, 1, 1, 0, 0]`（前 3 轮各 1 次、命中 3 条**不同**条目）。

**机制**（`backend/app/registry/{ingest_bridge.py,fulltext_backfill.py}`）：

1. **先去重再决定是否抓详情**：`_ingest_one()` 先做 URL/guid/内容指纹去重；duplicate 分支**一次请求都不发**，
   只补 `material_links` 边并把缺正文的既有材料**入队**。
2. **已有完整正文的旧材料不再消耗预算**（`is_fillable(grade)==False` → 不入队、不请求）。
3. **持久化补全队列 `article_content_queue`**：`state / attempts / consecutive_failures /
   next_attempt_at / lease_until`；领取排序 `attempts ASC, COALESCE(last_attempt_at,'') ASC, id ASC`，
   乐观并发更新 `state` 防止同一行被两个 worker 领两次。
4. **可恢复**：失败 → `RETRY` + 指数退避；`attempts` 到 `max_attempts` → `DEAD`（无无限重试）；
   `INFLIGHT` 靠租约，过期由 `recover_stale()` 收回。
5. **正文版本化回填** `apply_fulltext()`：写 `article_content_versions`（旧正文/旧指纹/前后分级/字符数/
   method/source + `published_at_snapshot`/`time_state_snapshot`/`provenance_snapshot`），
   只改 `clean_content`/`raw_content`/`content_hash`/分数字段，**绝不改** `published_at`/`updated_at`/
   `time_state`/`source_identity`/溯源。
6. **引用与检索不被静默破坏**：FTS 在提交后 `fts_sync()`；`evidence_discoveries.char_start/char_end`
   按新正文重新定位 `raw_quote`，定位不到 → `quote_verified=0` + `quote_match_kind='reanchor_failed'`（留痕不删）。

**公平性证明**：5 条材料 × 预算 2 × 2 轮 → 4 次请求命中 **4 个不同 URL**，`attempts` 分布差 ≤1。

---

## 3. AUD-COL-03：任意非空摘要阻止抓原文

| 情形 | before | after |
|---|---|---|
| 18 字摘要 + 可用详情（预算 1） | `partial` / 18 字 / **详情调用 0 次** / 预算未用 | **`FULLTEXT` / 1706 字 / 1 次请求 / 预算用尽** |
| 详情失败 | —— | 保留 `SUMMARY` + `partial`（27 字），**不冒充全文** |
| 重试上限 | 无上限（可能无限） | `max_attempts` 到顶 → `DEAD`，累计请求恒为 2 |

---

## 4. 内容完整性：六态 `content_grade`

| 取值 | 定义 | 判据 | 当前库分布（2758 篇） |
|---|---|---|---|
| `FULLTEXT` | 完整原文 | 详情页/feed 全文提取成功，≥200 字且段落结构完整 | **1493** |
| `PARTIAL` | 部分原文 | 提取到正文但明显截断/被登录墙截断 | **7** |
| `SUMMARY` | 仅摘要 | 只有 feed 摘要/RSS description | **789** |
| `STRUCTURED` | 原始结构化数据 | SDMX/JSON/OCDS 等数据点（不是新闻正文） | 0（本库无此类材料） |
| `METADATA` | 仅元数据 | 只有标题/日期/链接，无正文 | **443** |
| `MISSING` | 正文缺失 | 应有正文但没有 | 0（并入 METADATA 统计） |
| `NULL` | 未分级 | 迁移前遗留、未跑分级 | **26** |

写入点：`ingest_bridge.grade_of()` 是唯一折算函数；`source_metadata` 同时冗余
`content_grade / content_source / summary_chars / detail_fetched`。
**`extraction_status='partial'` 的旧语义保持不变**（第三方只读旧字段时会看到模糊语义，
需改读 `content_grade` —— 已列入 `12_KNOWN_LIMITATIONS.md`）。

---

## 5. D4：受影响数据修复（在副本上做）

| 指标 | 结果 |
|---|---|
| 演练库 | `data/runtime/v062_col_repair.db`（一致性备份副本） |
| dry-run | 25 个候选，`would_spend` ≤120 |
| apply | **attempted 10 / succeeded 10（100%）** |
| 正文版本记录 | 10 条 |
| 真实请求 | **10 次**（aclanthology.org，200×10，≥2s/主机） |
| 空正文材料 | **448 → 438** |
| `FULLTEXT` 材料 | **1491 → 1501** |
| 发布时间 / 溯源漂移 | **0 / 0**（10 条逐条比对） |

脚本：`research/v0.6.2/scripts/fulltext_repair.py`（幂等、`--dry-run/--apply/--limit`）。

---

## 6. D5：采集质量验收（13 个真实冻结样本，回放零网络）

| 指标 | 值 | 口径 |
|---|---|---|
| 条目获取率 | **1.0** | 每个样本都取到条目 |
| 完整正文获取率（仅 feed 路径） | **0.117**（33/282） | 只用 feed 自带正文、不抓详情 |
| 摘要获取率 | **0.816** | 有 description/summary |
| 原始结构化数据获取率 | **1.0** | 结构化样本（JSON/OCDS）字段完整 |
| **有效证据材料比例** | **0.074**（21/282） | 见下方判据 |
| 请求消耗 | 冻结构建 13 / 回放 0 / 台账合计 66（≤120） | 全部记录在 `records/http_ledger.jsonl` |
| 重复请求率 | **0.288** | 失败重试所致（逐 URL 统计） |
| 正文补全成功率 | 回放 **0.5**；实网 D4 **1.0** | 队列口径 |

**"有效证据材料"的判据（不用"字符数 > 0"）**：
`FULLTEXT` ∧ `clean_content ≥ 200 字` ∧ 段落数 ≥ 3 ∧ 导航/样板文字占比 ≤ 0.15 ∧
包含从原始 markup 推出的**尾部锚句**（即正文最后一段必须在提取结果里出现）。

---

## 7. UI-01 写入侧（站点域名不再写进研究领域）

| 指标 | before | after |
|---|---|---|
| `articles.primary_domain` 取值 | 17 个，其中 **4 个是主机名**（www.gov.uk 43 / microsoft.com 5 / ourworldindata.org 5 / carbonbrief.org 4） | **12 个受控领域 + 132 NULL**，主机形态 **0** |
| `articles.source_host` | 无此列 | 新建（迁移 `0014_v062_fulltext`），回填 **2757 / 2758** |
| 迁移行数 | — | `domain` 步骤改动 **57 行**，二次执行 0 改动 |

写入侧改动在 `ingest_bridge.py`（本 Phase 负责）；存量迁移在 `scripts/migrate_v062.py --steps domain`（Phase F）。

---

## 8. 迁移与回归

| 项目 | 值/结果 |
|---|---|
| 新增迁移 | `backend/migrations/versions/0014_v062_fulltext.py`（队列 + 正文版本 + `articles.source_host`/`content_grade`） |
| 迁移验证 | 副本上 `alembic upgrade head` 通过；验收库 `v062_acceptance.db` 已到 `0015`（content_grade 已回填） |
| 新增测试 | `backend/tests/test_v062_collection.py`（17 例） |
| 全量测试 | **551 passed / 1 skipped**（基线 361） |

---

## 9. 残余风险

1. 队列的**主机级限速只在修复脚本里强制**（≥2s/主机）；调度路径的限速依赖 Phase B 的 client 配置。
2. `reanchor` 对"同一引文在正文出现多次"取首次命中并标 `reanchor_ambiguous`，未做语义消歧。
3. `article_content_versions` 会随回填线性增长，**无自动清理策略**。
4. 未在真实运行库上开启调度回路长跑（只做了离线修复演练 10/10 与单元/反例验收）。
5. `PARTIAL` 与 `SUMMARY` 的边界依赖提取器的截断判据，长文网站可能出现误判。
