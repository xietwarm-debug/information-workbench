# 04 · 来源身份模型与数据治理（Source Identity & Governance）

> 目标：让"来源数量"的增长**不再等于**"独立信源数量"的增长。
> 结论先行：v0.5 的弱信号门槛是 `independent_source_count ≥ 2` 且 `publisher_entropy ≥ 0.45`。这两个数字都直接由"来源身份"推导。只要身份模型把**一个机构的多个入口当成多个机构**，门槛就会被来源扩充直接击穿。而 v0.5 现行的 `pub_id = sha1(domain)`（`backend/app/research/sources.py:557`）恰好就有这个漏洞（见 `00_EXISTING_SOURCE_SYSTEM_AUDIT.md` §4.4）。

---

## 1. 六层身份模型

| 层 | 字段 | 回答的问题 | 是否参与独立性计数 | 生成依据 |
|---|---|---|---|---|
| 机构 | `organization_id` | 谁是**法律/组织意义上**的主体？（母公司、部委、国际组织） | ✅ 信号级（最保守口径） | 机构规范域名（人工覆盖表）+ 名称 |
| 发布主体 | `publisher_id` | 谁**署名发布**？（子公司、国家分部、独立编辑部） | ⚠️ 仅当角色为 primary 且未与 org 归并 | 发布方规范域名 + 名称 |
| 采集入口 | `source_id` | 我们**从哪里取**？（一个可轮询端点／一个数据流） | ❌ 绝不参与 | 规范化后的端点 URL |
| 通道 | `channel_id` | 入口下的**栏目/语种/分类** | ❌ 绝不参与 | `source_id` + 栏目 slug |
| 独立性分组 | `source_group_id` | 这批入口是不是**同一份材料流**？（镜像、转载、多语种、多库收录、一稿多形态） | ✅ 事件级（默认口径） | 显式分组表（可审计） |
| 材料 | `material_id` | 这一条内容本身（文章/公告/论文记录/数据文件） | ❌（它是被计数的对象） | 规范化 URL（+ 日期） |

**硬性约束（工具中已实现校验）**：
- 一个 `source_id` 不得绑定两个 `publisher_id`（`registry.find_identity_conflicts`）；
- 一个 `endpoint` 规范化后不得出现在两条记录里（`registry.find_duplicate_endpoints`）；
- `source_group_id ≠ source_id` 时必须给出 `group_reason`（Stage G 校验器报 `GROUP_REASON_MISSING`）。

---

## 2. 新增：发布主体角色 `publisher_role`

六层模型解决"同一机构多入口"，但解决不了"索引库 vs 一手发布者"。因此本设计显式引入角色：

| 角色 | 含义 | 计入事件独立信源？ | 本实验样本数 |
|---|---|---|---|
| `primary` | 一手发布者（部委、交易所、期刊、公司官方、机构官方博客） | ✅ | 115 |
| `index` | 元数据索引/聚合器（Crossref、OpenAlex、PubMed、DOAJ、DBLP、HAL、arXiv 检索、HF Daily Papers、GitHub Search…） | ❌ | 20 |
| `republisher` | 转发/二手整理（行业媒体、协会转载） | ❌（可作发现通道） | 3 |
| `mirror` | 镜像站（同内容不同域名） | ❌ | 0（本轮样本未含纯镜像，规则已就绪） |
| `manual` | 只能人工使用（订阅制/协议禁止） | ❌ | 3 |

**为什么必须这样分**：一篇论文被 Crossref、OpenAlex、PubMed、Semantic Scholar 同时收录时，"4 个来源报道同一成果"是索引行为，不是独立印证。若把它们计为 4 个独立信源，任何学术类弱信号都会被系统性高估。这条规则直接进入弱信号门禁。

**独立性计数口径（三档，全部可复算）**：

```python
# 事件级（默认）：同一材料流只算一次
independent = len({source_group_id for s in sources if s.role in {"primary", "republisher"}… })
# 信号级（最保守）：同一机构只算一次
independent = len({organization_id for s in sources if s.role == "primary"})
# 发现通道（不计入独立性，只计数用于诊断）
discovery = len({source_id for s in sources if s.role == "index"})
```

实现：`se_v06/registry.py::independence_count(records, level="org"|"group")`。

---

## 3. ID 生成规则

```
<prefix>_<base32(sha256(规范化连接串))[:16]>
prefix ∈ {org, pub, src, chn, grp, mat}
```

| 类型 | 输入键（必须可复算） | 示例 |
|---|---|---|
| `organization_id` | 机构规范域名（人工覆盖表 `ORGANIZATION_DOMAINS`）+ 名称 | `org_...`（arXiv/Cornell 稳定） |
| `publisher_id` | 发布方规范域名 + 名称 | 分拆 Nature/Springer Nature 时不同 |
| `source_id` | `url_key(endpoint)`（去 scheme、去跟踪参数、排序 query） | http/https 同源同 ID |
| `channel_id` | `source_id` + 栏目 slug | arXiv cs.AI / cs.LG 同源不同通道 |
| `source_group_id` | 显式分组键 + 机构名 | 一组 mirror 同一个 grp |
| `material_id` | `url_key(canonical_url)` + 发布日期 | 同一公告 HTML/PDF 仅 URL 不同 → 需在规范化层加"形态折叠" |

**稳定性要求**：ID 一旦发布不得改变（下游事件、证据、任务表都引用它）。因此：
- 输入键只用**端点/域名/名称**这类外部事实，绝不用自增序号或插入时间；
- 机构改名不换 ID（ID 记在机构别名表里，`display_name` 可改）；
- 站点换域名时，旧 ID 通过 `source_aliases` 表指向新 `source_id`，不新建机构。

**为什么用 base32 而不是随机 UUID**：base32 可逆推输入键的哈希 → 同一输入必得同一 ID，跨机器、跨轮次、跨人去重都无需共享数据库；代价是"不能从 ID 读出语义"，这是有意的（避免把域名变更写进 ID）。

---

## 4. URL 规范化规则

按顺序执行（`registry.normalize_url`）：

1. 缺失 scheme → 补 `https://`
2. scheme/host 小写；host 去尾点、IDN → punycode
3. 去 userinfo；默认端口去掉（80/443）
4. 合并重复斜杠；去掉 `index.html` / `index.htm` / `index.php` / `default.aspx` / `default.html` / `default.asp` / `index.jsp`
5. 尾斜杠归一：目录型补 `/`，文件型（含扩展名）不加
6. 丢弃跟踪参数：`utm_*`、`fbclid`、`gclid`、`yclid`、`msclkid`、`mc_cid`、`mc_eid`、`_ga`、`_gl`、`spm`、`ref`、`ref_src`、`referrer`、`from`、`share_token`、`wt.mc_id`
7. 其余 query 参数**排序**后重新拼接（`?b=2&a=1` → `?a=1&b=2`）
8. 去 fragment

用于去重比较的 `url_key()` **额外抹掉 scheme**：`http://x/a` 与 `https://x/a` 视为同一资源（现实中同一个 feed 两种协议都能取）。

**刻意不做的归一化**（做了会误合并）：
- 不把 `/amp`、`?output=1`、`/print` 折叠到主文（它们是不同渲染，需 material 层处理）；
- 不把 `/zh/` 与 `/en/` 折叠（跨语言是不同 channel，不是同一材料）；
- 不做大小写不敏感的**路径**比较（Linux 服务器路径大小写敏感）；
- 不跨主机归并（host 级信任不能靠路径推断）。

---

## 5. 重复来源发现规则（R1–R5）

| 规则 | 判据 | 建议动作 | 实现 |
|---|---|---|---|
| R1 | 同一 registrable domain 下多个 `source_id` | 同机构多入口 → 保持独立 `source_id`，`organization_id` 相同 | `find_mirror_candidates` |
| R2 | 不同 domain 但 feed 标题相似度 ≥ 0.85（`SequenceMatcher`） | 转载/镜像嫌疑 → 人工复核后归并 `source_group_id` | 同上 |
| R3 | 端点路径完全相同、只有 host 不同 | 镜像站 → 人工确认后归并 | 同上 |
| R4 | 端点规范化后完全相同（含 http/https 折叠） | **重复登记** → 报 `DUPLICATE_ENDPOINT`，必须修 | `find_duplicate_endpoints` |
| R5 | 同一 `organization_id` 下 `publisher_id` > 3 个 | 母子公司 vs 镜像 需判断 | Stage G 校验器 |

**人工复核纪律**：R2/R3/R5 只**生成候选**，从不自动合并。合并是治理动作，必须留痕（谁、何时、依据什么证据），因为合并会直接改变独立性计数。

实测：`report` + `registry` 在 141 个入口上给出 R1 命中若干（同域名多入口，如 `arxiv.org` 的 4 个入口、`sec.gov` 的 4 个入口、`gov.uk` 的 3 个入口），R4 = 0（无重复登记）。

---

## 6. 关联机构合并规则（逐个场景）

| 场景 | 处理 | `group_reason` | 例子 |
|---|---|---|---|
| 同一机构多个栏目 | 共享 `organization_id`；不同 `channel_id`；`source_group_id` 视材料流而定 | `same_org_multi_channel` | arXiv cs.AI / cs.LG 共享 `grp:arxiv` |
| 同一机构跨语言版本 | 不同 `channel_id`，相同 `organization_id`，**同一 `source_group_id`** | `translation` | BBC 中文/英文（本轮未取）；HAL 的 fr/en |
| 同一研究成果被多库收录 | 各库是 `index` 角色；材料层用 DOI 归一 → `material_id` 相同；**不增加独立信源** | `same_research_multiple_indexes` | arXiv ↔ Crossref ↔ OpenAlex ↔ Semantic Scholar |
| 同一公告 HTML + PDF | 同 `source_id` 的两个 `alt_endpoints`；或两个 `source_id` 共享 `source_group_id` | `html_and_pdf_same_notice` | 交易所公告正文页 + 附件 PDF |
| GitHub 仓库 + 项目官网 | 通常**不合并**（不同材料：代码 vs 文档），但同属一个 `organization_id` | `code_repo_and_project_site` | huggingface.co 博客 + transformers releases |
| 母子公司 | 不同 `publisher_id`，共享 `organization_id`（合并到最终控股方） | `parent_subsidiary` | Springer Nature ← Nature / Cell Press |
| 数据镜像 / 通讯社转载 | 归并到同一 `source_group_id`，角色 `mirror` / `syndication` | `mirror_site` / `syndication` | 新华社通稿 ↔ 转载媒体 |

**边界案例（必须写清楚，否则会被滥用）**：
- **索引库不是"更全的来源"，是"不同的证据类型"**。索引能证明"存在这篇论文"，不能证明"论文的结论"。所以索引**不计入**独立信源，但**必须**参与材料去重（否则同一论文会被当 4 条材料）。
- **跨语言不是重复**，但**跨语言可以是同一材料流**。判定看"是否同一编辑部同一批次发布"：同一稿件的双语版 → 同一 group；独立的双语编辑部 → 不同 publisher，同一 org。

---

## 7. 状态机

| 状态 | 含义 | 进入条件（必须可验证） |
|---|---|---|
| `candidate` | 已登记，未探测 | 有 URL 与证据链接 |
| `probed` | 已探测，未达可用 | 有 `probe` 记录，`sample_obtained=false` |
| `verified` | 探测通过（**单次**） | `sample_parsed=true` 且 `robots=allowed` |
| `active` | 已进入生产调度 | 生产侧确认（**本轮研究不允许置为 active**） |
| `degraded` | 部分失败 | 端点 2xx 但样本未解析，或多次失败但未熔断 |
| `suspended` | 暂停 | robots 禁止 / ToS 冲突 / 人工决定 |
| `dead` | 已失效 | DNS 失败、404/410 连续 ≥3 次 |
| `retired` | 永久下线 | 人工决定，保留历史 |

**迁移白名单**（`registry.STATUS_TRANSITIONS`，不在表内一律拒绝并转人工）：

```
candidate → probed | retired
probed    → verified | likely_dead | retired | candidate
verified  → active | degraded | suspended | dead | retired
active    → degraded | suspended | dead | retired
degraded  → active | suspended | dead | retired
suspended → active | dead | retired
dead      → retired | verified
retired   → (终态)
```

**关键治理点**：`verified → active` 是唯一允许进入生产采集的边，且必须由生产侧（Antigravity）在**通过准入清单**后写入，研究与验证工具不得自行置为 `active`。本轮 141 个来源中 `active` = 0，这是刻意的。

---

## 8. 质量评价规则

六维加权（`registry.QUALITY_WEIGHTS`）：

| 维度 | 权重 | 0 分 | 1 分 | 本实验取值方式 |
|---|---|---|---|---|
| `access` 可采集性 | 0.25 | 需登录/被拒 | 结构化 feed 且无鉴权 | 端点可达 +0.85，feed/json +0.15，需鉴权 →0.35，JS 渲染 ≤0.45 |
| `metadata` 元数据 | 0.20 | 无日期无正文 | 日期+正文齐全 | feed 字段覆盖率 / JSON 覆盖率 / 详情页正文与日期 |
| `freshness` 时效 | 0.15 | 长期停更 | 高频更新 | feed 条目数 ≥10 → 0.9，否则 0.6；无 feed → 0.5（**未核实，保守取值**） |
| `authority` 权威性 | 0.20 | 匿名聚合 | 一手官方 | 按领域基线 + 顶级域加成（gov +0.05, edu +0.03） |
| `stability` 稳定性 | 0.10 | 从未成功 | 长期稳定 | **单次探测上限 0.5**；只有跨日多次一致才允许 ≥0.8 |
| `legal` 合规清晰度 | 0.10 | robots 禁止 | 明确开放许可 | robots 判定 + license 人工记录 |

分档：A ≥80 / B ≥65 / C ≥50 / D ≥30 / E <30。

**使用规则（防止指标被滥用）**：
1. 质量分**不能**替代独立性判断：100 个 A 级镜像仍是 1 个信源；
2. 质量分**不能**用于跨领域横比（政府公告与招聘板天然不同量级）；
3. `stability` 单次探测封顶 0.5 是硬规则，违反会被 Stage G 报 `LTS_OVERCLAIM`。

---

## 9. 人工复核机制

| 触发条件 | 复核内容 | 时限 | 记录字段 |
|---|---|---|---|
| `needs_manual_review=true`（样本未解析） | 打开页面确认是否改版/需 JS/需登录 | 3 个工作日 | `review_result`, `reviewer`, `reviewed_at` |
| R2/R3/R5 命中 | 判断镜像/母子公司/独立机构 | 5 个工作日 | `group_reason`, 证据链接 |
| robots 禁止 | 法务/授权路径确认 | 10 个工作日 | `legal.notes`, `access_mode` |
| 状态 `degraded` 持续 7 天 | 判定降级或退役 | 5 个工作日 | `status_changed_at` |
| 新领域来源首批 | 抽样 ≥20%，核对发布机构真实性 | 5 个工作日 | 抽样记录 |

**抽样纪律**：每批新来源至少抽 20%（不少于 10 个）**人工打开页面**核对：机构名是否真实、入口是否是官方、日期是否页面原始发布日、正文提取是否为正文。机器判定不能替代这一步——本轮即通过人工打开确认了数个"入口可达但内容为营销页/改版提示"的案例（例如某 AI 媒体 RSS 入口已变为推广页）。

复核清单落地为 `records/gemini_validation/manual_review.csv`（列含 `severity, code, candidate_id, field, message, review_result, reviewer, reviewed_at`），由 Stage G 工具自动生成空表供填写。

---

## 10. 与 v0.5 弱信号/证据核验的对接不变量

新增来源必须同时满足以下不变量，否则不得入库：

| 编号 | 不变量 | 破坏后果 | 守卫 |
|---|---|---|---|
| I1 | 每条材料必须有 `material_id`（来自 URL 或 DOI），且同一材料不得因入口不同而重复计数 | `independent_source_count` 虚高 | 材料去重 + `url_key` 折叠 |
| I2 | 独立性计数只使用 `primary` 角色 + `source_group_id`/`organization_id` | 索引库把 1 篇论文变成 4 个"独立信源" | `registry.independence_count` + role 过滤 |
| I3 | 镜像/转载/翻译必须显式归入同一 `source_group_id`，且有 `group_reason` | `publisher_entropy` 被抬过 0.45 门槛 | R2/R3 规则 + 复核 |
| I4 | `published_at` 缺失必须是 `NULL`，不得用采集时间填充 | 引文核验的时间窗错乱（v0.5 用时间窗筛证据） | `dates.py` 八级瀑布 + 禁用 now |
| I5 | 来源状态不得从 `verified` 直接跳到 `active` | 未经验证的源进入生产，污染信号 | 状态机白名单 |
| I6 | `stability` 与 `lts_stable` 不得由单次探测置真 | 把一次成功当长期稳定（v0.5 报告的老问题） | 单次上限 0.5 + `LTS_OVERCLAIM` 校验 |

---

## 11. 本轮实测的独立性膨胀评估

基于 141 个真实官方入口的程序化探测（`records/bench_run2.jsonl`，明细见 `02_COLLECTION_BENCHMARK.md`）：

| 口径 | 数量 | 说明 |
|---|---|---|
| 采集入口（naive "来源数"） | **141** | 直接数 endpoint 会得到这个数 |
| 独立发布主体 `publisher_id` | 122 | 抹掉同机构多入口 |
| 独立机构 `organization_id` | 109 | 抹掉母子公司/国家分部 |
| 独立分组 `source_group_id` | 127 | 抹掉"同一材料流"（如 arXiv 4 入口 → 1 组） |
| **仅 primary 角色的机构数** | 89 | **可计入信号独立性的真实上限** |
| 索引/转发/人工 角色入口 | 26 | 只作发现通道，不计独立性 |

**膨胀比**：141 / 89 ≈ **1.58×**。也就是说，如果按"一个入口 = 一个信源"计数，本样本的独立信源会被高估近 60%。对一个要求"至少 2 个独立信源"的弱信号门禁来说，1.58 倍的高估足以让大量单源信号伪装成"已佐证"。

**最危险的具体形态**（本轮样本中真实存在）：
- arXiv 一个机构 4 个入口（cs.AI RSS / cs.LG RSS / API / PDF）→ naive 计 4；
- SEC EDGAR 4 个入口（submissions / 8-K atom / daily index / full-text）→ naive 计 4；
- 同一篇论文经 arXiv、bioRxiv、Crossref、OpenAlex、Semantic Scholar、Europe PMC 六条链路出现 → naive 计 6，实际独立信源 1；
- 美联储 press_all 与 press_monetary 两个 feed 高度重叠 → naive 计 2，实际 1。

只有把上面这些折叠到 `source_group_id` / `organization_id`，`independent_source_count ≥ 2` 才重新具备判别力。

---

## 12. 治理产物与工具落点

| 产物 | 位置 | 生成方式 |
|---|---|---|
| 登记表（机器可校验） | `docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json` | `se_v06.registry_build` |
| 登记表（人读/表格） | `docs/v0.6/source_engineering/08_VALIDATED_EXPERIMENTAL_SOURCES.csv` | 同上 |
| Schema | `docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json` | 手写 + `jsonschema` 校验 |
| 排除清单 | 07 JSON 的 `excluded[]` | robots 禁止 / 协议禁止 / 无公开入口 |
| 复核队列 | `records/gemini_validation/manual_review.csv` | `se_v06.gemini_validate` |
| 质量分与分档 | 07 JSON 的 `quality{}` | `registry.quality_score` |

---

## 13. 局限

1. `organization_id` 依赖人工覆盖表 `ORGANIZATION_DOMAINS`（~150 条）。新机构需补表；否则回落到端点 registrable domain，可能把同一机构的不同域名拆成两个机构（保守方向，不会虚高，但会低估独立性）。
2. 分组表 `GROUP_ASSIGNMENTS` 是**显式白名单**，未覆盖的真实镜像不会被自动归并——宁可漏合并（保守）也不自动合并（危险）。因此 R2/R3 只生成候选。
3. 跨语言重复检测在文本层**不可用**（simhash 对翻译稿不敏感），只能靠身份层；本轮未采集双语对，故该能力**未实测**。
4. 材料层 `material_id` 的"HTML+PDF 同稿折叠"需要站点级规则（本轮仅设计，给出字段与流程，未做规模化实测）。
5. 质量分中的 `freshness` 与 `stability` 取值保守但**依据不足**（单次探测 + 未见更新历史），需生产运行后回填。
