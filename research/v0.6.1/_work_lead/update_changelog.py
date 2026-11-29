"""给 CHANGELOG 增加 v0.6.1 条目，并把 README 版本号更新为 v0.6.1。"""
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")

entry = """## v0.6.1 — 2026-11-29

> 主题：**把外部研究成果变成可运行、可追溯的采集能力** —— 251 条外部来源 → 真实验证 51% 可用 →
> 融合去重成 390 条统一登记表 → 首批启用 10 个已证实来源 → 真实采到 187 条新材料并走完事件与弱信号链路。
> 分支 `dev/v0.6.1`（基于 `dev/v0.6`），未合并 main。

### 交付质量审计（Stage A）
- 逐项复核外部交付 10 份文件 / 251 条记录 / 44 字段：**JSON↔CSV 11,044 单元 0 差异**（唯一可无条件采信的属性）。
- 查实系统性缺陷：`09_IMPLEMENTATION_HANDOFF.md` 是 `00` 的复制件（行重合 92%，无任何 DDL/映射）；
  `source_group_id` 是**主题关联**而非同源转载（37 个多记录组中 24 组跨 publisher、14 组跨国家）；
  质量分 8 项分量 7 项饱和（88% ≥80 分、32.3% S 级但 `SAMPLE_VALIDATED=0`）；
  4 条用第三方站（apis.io）冒充官方；83/251 `source_id` 不合规。**未发现伪造数据。**

### 数据融合（Stage B）
- 141 + 251 = 392 → **390**（跨库端点完全相同仅 1 对）；`self_built` 140 / `gemini` 188 / `merged` 62。
- 44 个字段逐字段映射（25 个有损，全部落 `provider_payload` 原文），**0 字段静默丢失、0 条无法映射**。
- 424 条身份冲突（`org_us_gov` 一组织挂 34 个 publisher 等）→ 95 行人工审核队列。
- 独立性口径：拒绝采用上游 `source_group_id`/`organization_id`，降级为 `provider_group_hint`。

### 真实网络验证（Stage C）
- **251 条全部发起真实请求**：L1 89.6% / L2 77.3% / L3 66.5% / **L4 51.0%**（128 条）。
- 端点修正实验：从记录自身派生候选端点（GitHub `releases.atom`、备用端点、API 基址），
  **19 条被修正（15 条达 L4）**，L4 由 113 提升到 128。
- 9 条 robots 禁止、22 条 403、5 条 DNS 失效——一律如实记录，不绕过。

### 适配器补齐（Stage D）
- 新增 `sdmx`（SDMX-JSON / SDMX-ML 2.1 → 数据点：value/unit/period/status，真实 ECB+Eurostat+World Bank 样本）、
  `github_releases`（atom 优先、REST 兜底、prerelease 不猜）、`changelog_diff`（指纹三态差分）。
- `json_generic` 补 7 处缺口；`html` 支持 8+ 种日期格式与编码链；声明 kind 13 → 16。

### 安全与质量门禁（Stage E）
- **IP 钉扎**消除 DNS TOCTOU（每跳+每次重试重新解析，Host/SNI 保留）；总 deadline 30s；MIME 白名单+magic 校验。
- 统一 `redact()`；导入分批短事务（2000 条 → 10 片、最长 0.45s）；JS 渲染默认禁用（零请求）。
- 独立性守卫：`INDEX_AS_PUBLISHER_SUSPECT`（实测 13 条）、`INDEPENDENCE_KEY_CROWDED`、`assert_signal_safety`。
- **修复 v0.6 遗留缺陷**：`registry_sources.enabled` 服务端默认 1 导致导入即全开（实测 390/390），
  现改为显式 `False` + `enable_batch.py --reset` 归零。

### 材料入库（Stage G 关键修复）
- 新增 `registry/ingest_bridge.py`：适配器条目 → `articles` + `material_links`，复用 v0.5 的
  去重语义（canonical URL / 内容哈希 / 近似重复），逐条 SAVEPOINT，记录 `registry_source_id`/provider 溯源。
- **修复"入库但不可用"隐蔽缺陷**：Atom 无 `<content>`、RSS 无摘要时正文长度为 0，下游聚类直接跳过；
  增加受预算约束的详情页兜底（同一 HttpClient，SSRF/限速/预算不变）。

### 分批准入与端到端验收（Stage F/G）
- 核心订阅候选 **50**（Tier1 10 + Tier2 40），全部 `status=verified` + primary + 结构化或有日期列表；
  **默认全关，首批只开 10 个**（含 4 个外部交付源）。
- 真实采集：10 源 → 9 成功 1 需映射 → **187 条新材料**、227 条 `material_links`、
  `published_at` 缺失 0、185 条标 `BACKFILL`（不进实时热点）。
- 事件聚类 38 篇 → 38 事件；弱信号 20 候选 → **新增 0、更新 20**（未制造虚假热点）。
- 追加验证：暂停来源零新增请求；失败 → 熔断 open/退避 12h → 成功一次即恢复计数与熔断。
- 测试：后端 **355 passed**（新增 55 例）、研究工具 **50 passed**、浏览器验收 **5/5 PASS**。

### 已知限制
见 `docs/v0.6.1/08_KNOWN_LIMITATIONS.md`：单次探测≠长期稳定（`lts_stable` 恒 null）、
只启用 10 个源（规模结论仍来自仿真）、正文覆盖 52/187、SDMX 3.0 未实现、无账号体系仅限本机。

"""

p = REPO / "CHANGELOG.md"
s = p.read_text(encoding="utf-8")
anchor = "## v0.6.0 — 2026-11-29"
assert anchor in s
s = s.replace(anchor, entry + anchor, 1)
p.write_text(s, encoding="utf-8", newline="\n")
print("CHANGELOG updated")

r = REPO / "README.md"
rs = r.read_text(encoding="utf-8")
rs = rs.replace("> **v0.6.0** ｜", "> **v0.6.1** ｜", 1)
r.write_text(rs, encoding="utf-8", newline="\n")
print("README bumped")
