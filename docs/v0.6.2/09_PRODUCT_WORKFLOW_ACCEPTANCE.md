# 09 · 产品工作流验收（Phase H）

> 关联缺陷：**UI-01（P2）** + 审计 `12_ANTIGRAVITY_UI_HANDOFF.md` 的 4 项前端修复
> 证据：`research/v0.6.2/records/ui_acceptance_v062.json`（70 项断言）、`records/ui_shots/`（25 张截图）、
> `research/v0.6.2/records/ui_backend_requests.md`、`docs/v0.6.2/14_ANTIGRAVITY_UI_HANDOFF.md`

**一句话结论**：4 项前端修复全部落地并**用真实浏览器 + 真实后端**验收：70/70 断言通过、25 张截图、
四种视口×主题组合无横向溢出与 JS 异常，且**完成了一次真实用户任务**（找材料 → 读原文 → 核对出处 →
写笔记 → 保存 → 刷新后仍在）。**没有重做视觉体系**，只改实际缺陷。

---

## 1. 领域筛选数据来源（UI-01 前端侧）

| 指标 | before | after |
|---|---|---|
| 领域菜单取值 | **17 个，其中 4 个是主机名**（`carbonbrief.org` / `microsoft.com` / `ourworldindata.org` / `www.gov.uk`，共 57 条文章） | **13 项**（12 受控领域 + 「未分类」）；主机名 **0** |
| 后端 facets 行为 | `/sources/facets` 给的是机构域名，`domain` 参数模糊匹配（实测 `domain=信息技术与人工智能` → total=916、混 7 个领域） | 菜单改读受控词表 `by_primary_domain`，前端做精确收敛 |
| 「未分类」 | 无 | 取到 3 条原 `www.gov.uk` 原文（可点开核对） |
| 受控领域筛选 | —— | 选「政治、政策与法律」→ 111 条全部同域（不再串领域） |
| 后端数据侧（迁移后） | `primary_domain LIKE '%.%'` = **57** | **0**（验收库 `v062_acceptance.db` 实测） |

前端新增 `frontend/src/lib/domains.ts`：主机名正则（含 `gov.uk` / `co.uk` / `com.cn` 等二段后缀）
命中即折叠进「未分类」——即使后端仍返回主机形式的值也不会漏进菜单。

---

## 2. 默认可读一手材料视图

| 指标 | 实测（最新 200 条样本） |
|---|---|
| 需隐藏的条目 | 未来发布 **30** 条、正文缺失（`extraction_status != ok`）**146** 条 |
| 默认视图行为 | 隐藏「预定未来」+「正文缺失」+「纯索引」；**仅摘要保留但标注**「仅摘要」 |
| 默认视图断言 | 所有行 `state ∈ {FULL, SUMMARY_ONLY}`，无 `MISSING`、无 `FUTURE` |
| 「显示全部材料」开关 | 存在；点击后全部材料回来（40/40，其中 12 条 MISSING 复现） |
| 隐藏计数提示 | 「已隐藏 36 条（未来 30 · 无正文 12）」 |
| 历史补采材料 | 沿用既有 `TimeStateChip` 标识 `BACKFILL`（不新造样式） |

新增：`frontend/src/lib/materialView.ts`、`components/MaterialViewBar.tsx`；改动 `Latest/Today/EventDetail`。

---

## 3. 正文三态与出处

| 项 | 实测 |
|---|---|
| 三态标记 | 列表与详情均显示「完整原文 / 仅摘要 / 正文缺失」，由 `ContentStateChip` 统一渲染 |
| 摘要不再挂「完整正文」 | 详情页标题按 `content_grade` 三态化，仅摘要时给出明确提示 |
| HTML 实体清理 | 正文渲染前 `decodeHtmlEntities()`（`&amp;` 等不再裸露） |
| 出处一步可达 | 原始 URL 可见可点 + `registry_source_id` → `/sources/registry/<id>`；实测文章 **2572** → `src_smasq3bajhqrji35`（`https://arxiv.org/abs/2611.34942v1`） |
| 非完整原文样本 | 文章 **2350**（`MISSING`）正确标注 |

**没有**把"字符匹配"表述成"事实已证实"——三态只描述**内容完整性**，与证据核验是两件事。

---

## 4. 阅读与保存工作流验收（真实任务）

| 组合 | 结果 |
|---|---|
| 浅色 / 深色 × 1366×768 / 1920×1080 | 4 组 × 4 态（normal / loading / empty / error）= **16 张** |
| 功能态 | `show_all` / `domain_unknown` / `domain_controlled` / `detail` / `registry` = **5 张** |
| 笔记持久化 | 浅色 1366 与深色 1920 各 2 张 = **4 张** |
| 合计 | **25 张**（`records/ui_shots/`，命名 `theme_width_state.png`） |
| 布局断言 | 四组合 `scrollWidth == innerWidth`（无横向溢出）、`leaks=[]`、`errs=[]`（无未捕获异常、无渲染泄漏） |
| 空态 / 失败态 | 空态给出说明与恢复动作；失败态显示 `role=alert` 错误横幅并可重试（不白屏） |

**真实用户任务（两遍：浅色 1366、深色 1920）**：

1. 在 `/latest` 找「近 7 天、S/A 档、正文可读」材料 → 命中 12 条可读条目；
2. 打开目标文章（实测 `article_id=235`，`clean_content` 870 字，`value_tier=A`，领域「能源、资源与生态环境」）；
3. 点「原始 URL」核对出处，确认 `registry_source_id` 可跳注册中心详情；
4. 写研究笔记并保存 → 提示「已保存至本地笔记库」（内容含渠道依据：英国政府部门在 gov.uk 发布的原始公告与统计）；
5. **刷新页面** → 笔记仍在（`UI验收笔记 light-1366 1796008232`）；
6. 用服务端接口二次核对（`GET /notes/235`）→ 内容一致。

截图：`light_1366_task_*.png` / `dark_1920_task_*.png`。

---

## 5. 构建结果

| 项 | 结果 |
|---|---|
| `tsc -b` | **0 错误** |
| `vite build` | 通过；`index` 359.37 → **359.42 kB**（gzip 114.77 → 114.78） |
| 分包变化 | `Latest` 10.22 → 13.75 kB；`ArticleDetail` 20.58 → 23.11 kB；`EventDetail` 29.63 → 29.95 kB |
| dist 总大小 | 744,399 B |

---

## 6. 需要后端配合的字段（已记录，未在本轮强改）

`research/v0.6.2/records/ui_backend_requests.md`：

1. 卡片/列表返回**顶层** `content_completeness`（现用 `content_grade` + `extraction_status` 兼容判定）；
2. 卡片返回 `content_len`（避免前端为了判"可读"再拉详情）；
3. 卡片返回 `publisher_role` / `is_primary_material`（当前库无该列，前端只能按"缺字段"处理，索引条目计数为 0）；
4. 顶层 `registry_source_id`（现从 `source_metadata` 取）；
5. 受控领域的 **facets 接口**（现在前端自己按词表收敛）；
6. `domain` 参数**精确匹配** + `domain_state=UNKNOWN` 过滤；
7. 可选 `readable_only=1` 服务端过滤（减少前端隐藏计数与服务端 total 不一致）。

---

## 6.5 独立回归审计对前端的复核（`10_INDEPENDENT_REGRESSION_REPORT.md`）

审计方自己重跑了浏览器验收并做了**它自己的**真实用户任务（自选 ECB 一手新闻稿 article 1386）：
10/12 项通过 —— 找到 → 打开（`FULL`，8502 字符）→ 核对出处 → 写笔记保存 → 刷新仍在、
且 `GET /notes/1386` 服务端一致。两项未过：**默认视图 40 条只显示 4 条**（隐藏比例偏高）、
**registry-link 在部分卡片缺失**。前者是"默认隐藏"过激，后者是第 6 节第 4 项的后端字段未就绪所致，
均已记入 14 号交接文档的待优化清单。

## 7. 未完成 / 已知问题（同步到 `14_ANTIGRAVITY_UI_HANDOFF.md`）

1. 「未分类」选项只扫描最近 ≤1000 条，更深的历史未覆盖。
2. 「未分类」计数与分页 total 存在服务端/客户端口径差（因第 7 项后端过滤未实现）。
3. 索引条目隐藏依赖后端字段第 3 项，当前实际计数为 0（未生效）。
4. 「仅摘要是否默认隐藏」待产品确认（当前保留并标注）。
5. 阅读器正文未做结构化（标题层级/引用块），仍按纯文本段落渲染。
6. 未做双主题的**新视觉设计**（本轮明确不做）。
