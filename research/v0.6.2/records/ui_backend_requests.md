# v0.6.2 前端仍需要的后端配合（UI 侧记录，未改任何 backend 代码）

来源：Phase H 四项前端修复的实测过程（`research/v0.6.2/experiments/ui_acceptance_v062.py`，70/70 断言通过）。
每条都给出**当前前端如何降级**，所以缺字段不阻塞本轮交付，但会影响准确性与性能。

## 1. `content_completeness`（正文三态，UI-03）

- 期望：`GET /api/v1/articles`（卡片）与 `GET /api/v1/articles/{id}`（详情）都返回
  `content_completeness: "FULL" | "SUMMARY_ONLY" | "MISSING"`，取值与 `clean_content` 实际可用性一致。
- 现状：两处都没有该字段（`backend/app/api/common.py:38 article_card()`、`articles.py` 详情）。
- 前端降级：`frontend/src/lib/materialView.ts#contentStateOf` 用
  `extraction_status` + `clean_content.trim().length`（阈值 600 字）兼容判定，并在代码与 UI 文案注明「兼容判定」。
- 风险：`extraction_status=partial` 但正文实际 2 万字的条目会被判成「仅摘要」；反之 `ok` 但正文只有导语会被判成「完整原文」。

## 2. 卡片上的 `content_len`（用于列表级判定）

- 期望：`article_card()` 增加 `content_len: int`（= `length(clean_content)`）。
- 现状：卡片没有正文字数，前端只能靠 `extraction_status` 判断「无正文」，无法区分「ok 但正文极短」。
- 影响：UI-02 默认视图在列表页只能按状态判定；详情页判定更准（有 `clean_content`）。

## 3. `publisher_role` / `is_primary_material`（纯索引条目，UI-02）

- 期望：`article_card()` + 详情返回 `publisher_role`（`primary`/`index`/`aggregator`…）与
  `is_primary_material: bool`。
- 现状：`migrations/versions/0012_v06_publisher_role.py` 存在，但**当前运行库**
  （`data/runtime/v062_ui.db`，由 `workbench.db` 复制）中 `articles` 表没有 `publisher_role` 列
  （`PRAGMA table_info(articles)` 无该列），API 也不返回。
- 前端降级：`materialView.isIndexEntry()` 读到字段才生效，字段缺失时「索引条目」这一类**实际不会隐藏**，
  开关上的隐藏计数会是 0。前端已把该原因计入 `HideReason.index` 并展示，等字段落地即自动生效。

## 4. `registry_source_id`（出处一步可达，UI-03）

- 期望：`GET /api/v1/articles/{id}` 顶层返回 `registry_source_id`（字符串或 null）。
- 现状：只能从 `source_metadata.registry_source_id` 里取（`ingest_bridge` 写入），且仅注册中心采集链路的
  少数条目有值；本轮库内 2758 条里只有少量带该键。
- 前端降级：详情「出处」一行优先读 `data.registry_source_id`，退而读 `source_metadata.registry_source_id`，
  两者都没有时显示「此条非注册中心采集链路入库」，不伪造。
- 已在真实浏览器验证跳转：文章 2572 → `/sources/registry/src_smasq3bajhqrji35` 可达。

## 5. 受控领域枚举接口（UI-01）

- 期望：新增 `GET /api/v1/domains/facets`（或等价）返回**受控领域词表 + 计数**：
  `{items:[{value,label,count}], unknown_count}`，其中 `unknown_count` 覆盖「主域为空 + 历史主机名」。
- 现状：
  - `GET /sources/facets` 的 `domains` 是 `Publisher.domain`（**机构站点域名**），不能当领域菜单；
  - 文章主域分布只在 `GET /quality/distribution` 的 `by_primary_domain` 里，且键含 `(NULL)` 与
    `www.gov.uk`/`microsoft.com` 等历史主机名。
- 前端降级：`frontend/src/lib/domains.ts#useControlledDomains` 读 `by_primary_domain`，用
  `looksLikeHostname()`（含 `gov.uk`/`co.uk`/`com.cn` 等二级域）把主机名折叠进「未分类」，菜单已无主机名。

## 6. `domain` 过滤语义（UI-01 准确性，重要）

- 复现：`GET /api/v1/articles?domain=信息技术与人工智能&size=40`（URL 编码后）
  实测 `total=916`，首 40 条里混有「生命科学与医疗健康」「数学与基础科学」「商业、产业与企业动态」等 7 个不同领域。
- 原因（读码，未改动）：`backend/app/api/articles.py:150`
  `or_(Article.primary_domain == domain, Article.secondary_domains.like("%%%s%%" % domain))`，
  `secondary_domains` 是逗号串，`LIKE` 会把很多条目放宽进来。
- 期望：主域精确匹配（或明确区分 `domain_mode=primary|any`）；并提供「主域为空/主机名」专用过滤，
  例如 `domain_state=UNKNOWN`，让前端不必整页扫描。
- 前端降级：对服务端返回结果再做一次 `a.domain === 选中领域` 的**精确收敛**（当前实测 111 条全部命中）；「未分类」则最多扫描最近 5 页（≤1000 条）在客户端识别，并在界面明确标注扫描范围。

## 7. （可选）服务端材料视图参数

若后端提供 `readable_only=1`（排除未来/正文缺失）与 `exclude_future=1`，前端可去掉客户端过滤，
分页 `total` 与列表条数就会一致。当前前端为客户端隐藏，`total` 仍是后端全量计数。
