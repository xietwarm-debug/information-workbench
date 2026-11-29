# Information Workbench v0.5 开发总览与阶段交付报告 (`00_DEVELOPMENT_SUMMARY.md`)

> **交付分支**：`dev/v0.5` ｜ **目标版本**：`v0.5.0`（含 `v0.4.2` 核心可靠性与证据闭环修复）  
> **产品定位**：本地优先、一手信息优先、严格原文溯源与反确认偏误的**个人全球情报与主动研究工作台**

---

## 1. 五阶段全链路执行总览（Stage A → Stage E）

| 阶段 | 核心交付内容 | 关键量化结果 | 详细文档与证据 |
|---|---|---|---|
| **Stage A**<br/>系统重审计与 v0.4.2 缺陷清零 | 重新审计 `workbench.db` 真实状态并截取 13 张基线截图；彻底修复 §7.1 引文字符级核验、§7.2 唯一 `gap_id` 解决、§7.3 `HISTORICAL_EVIDENCE` 全链路一致、§7.4 二分图独立信源与四维计数、§7.5 部分失败显式暴露、§7.6 运行中任务 7 处检查点暂停/取消、§7.7 持锁 `BEGIN IMMEDIATE` 原子预算台账、§7.8 八级发布时间提取与 `UNKNOWN_DATE` 隔离，以及 `/health` 提速（`>1.5s → 58ms`）、双字中文检索与导出/备份路径穿越拦截。 | Alembic 迁移 `0009` 平滑落地；全库 `2,538` 篇文章重算 `source_identity`、`1,404` 个事件回填四维计数；测试增至 `222 passed`。 | [01_CORE_DEFECT_FIXES_REPORT.md](file:///e:/Work/search/information-workbench/docs/v0.5/01_CORE_DEFECT_FIXES_REPORT.md)<br/>[stage_a_defect_inventory.md](file:///e:/Work/search/information-workbench/evidence/v0.5/stage_a_defect_inventory.md) |
| **Stage B**<br/>多源搜索与事件聚类升级 | 建立 10 类场景 36 条真实查询冻结基准；修复 CJK 触发官方源全局误熔断与 arXiv 过严短语引号；新增免密权威通道（`OpenAlex`、`Algolia HN`、`GDELT`、`LocalCorpus`）+ 英文词边界校验 + L1 权威度 RRF 重排。保持原冻结聚类基准 SHA1 零改动，升级多通道混合召回与七类关系硬负例/AI 裁判。 | 搜索有结果查询 `30/36 → 36/36`，客观目标权威域名命中率 **`11.11% → 77.78%`**；冻结 335 篇聚类精确率 `44.44% → 99.36%`、召回率 `2.47% → 95.68%`（非系列子集召回 `50.00%` 如实并列披露）。 | [02_SEARCH_AND_CLUSTERING_BENCHMARK.md](file:///e:/Work/search/information-workbench/docs/v0.5/02_SEARCH_AND_CLUSTERING_BENCHMARK.md) |
| **Stage C**<br/>全站产品体验与视觉重设计 | 建立 7 层认知确定性视觉系统（`EpistemicBadge`）、四维独立性漏斗条（`SourceIndependenceStrip`）、五维北京时间对照条（`TimeSemanticsBar`）、`Ctrl+K` 全局命令面板、主从双栏自适应布局及浅色暖白/深色黑曜石双主题；彻底清理裸露开发者枚举，并经三轮真实浏览器渲染审查闭环打磨。 | 覆盖全站 14 个核心路由、`1440×900` 与 `1280×800` 双视口、明暗双模式；13 张 Before 与 16 张 After 宿主核实截图归档；0 控制台报错。 | [03_PRODUCT_AND_VISUAL_DESIGN.md](file:///e:/Work/search/information-workbench/docs/v0.5/03_PRODUCT_AND_VISUAL_DESIGN.md)<br/>[screenshots/](file:///e:/Work/search/information-workbench/evidence/v0.5/screenshots/) |
| **Stage D**<br/>独立门禁审查与 v0.5 弱信号及机会发现 | 先由独立门禁审计代理完成源码挑战并收口 `D-1..D-6` 全部边界项；随后构建 Alembic `0010` 五表模型、七重去偏置检测器（香农机构熵 `>=0.45`、二分图独立源 `>=2`、剔除转载/补采/主动搜索回声与诚实弃权）、八维透明评分、本地+主动反向证伪引擎、零 TAM/ROI 伪造的定性机会假设抽屉与保笔记 Obsidian 导出。 | 4 个冻结历史窗口回放 **0 未来泄漏**、引文逐字偏移匹配 **`31/31 (100%)`**，`W1/W2` 早期检出信号获未来 4 家独立源跟进印证；实时语料检出 15 条信号、抑制 113 组单源假热点，TAM/ROI 违规 **`0`**。 | [stage_d_gate_review.md](file:///e:/Work/search/information-workbench/evidence/v0.5/stage_d_gate_review.md)<br/>[04_WEAK_SIGNAL_SYSTEM_DESIGN.md](file:///e:/Work/search/information-workbench/docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md)<br/>[signal_replay_eval.json](file:///e:/Work/search/information-workbench/evidence/v0.5/signal_replay_eval.json) |
| **Stage E**<br/>端到端真实验收、独立终审与 GitHub 交付 | 在真实 `workbench.db` 与 `cn:deepseek-v4-flash` 上实测健康检查、11 任务调度器与重启恢复、在线订阅采集、主动研究运行中暂停/恢复、弱信号与导出、路径穿越/SSRF 拦截；由未参与编码的独立验收代理执行最终源码与运行证据审计。 | 7 大端到端运行检查 `all_passed = true`；全量回归 `222 passed`；独立审计报告与已知限制清单完整齐备。 | [05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md](file:///e:/Work/search/information-workbench/docs/v0.5/05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md)<br/>[06_INDEPENDENT_AUDIT_REPORT.md](file:///e:/Work/search/information-workbench/docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md)<br/>[07_KNOWN_ISSUES_AND_LIMITATIONS.md](file:///e:/Work/search/information-workbench/docs/v0.5/07_KNOWN_ISSUES_AND_LIMITATIONS.md) |

---

## 2. 关键架构演进脉络

```mermaid
flowchart TD
    Sub["1,171 家机构常驻订阅采集<br/>(RSS / 官方 API / HTML)"] --> Extract["正文提取 + 8 级原始发布时间识别<br/>(严格分离 UNKNOWN_DATE / BACKFILL)"]
    Search["有界主动研究与多源搜索路由<br/>(Official / OpenAlex / Crossref / HN / DDGS / GDELT)"] --> Verify["quote_verifier 字符级原文核验<br/>(VERBATIM / TRANSLATION / 禁 [:400] 截断)"]
    Extract --> Identity["source_identity 原始材料指纹<br/>(DOI / arXiv / 剥电头通稿 REPRINT)"]
    Verify --> Identity
    Identity --> Cluster["多阶段事件聚类与七类关系裁判<br/>(四维独立性计数 + gap_id 精确补证)"]
    Identity --> Signal["v0.5 七重去偏置弱信号引擎<br/>(独立源 ≥ 2 · 机构熵 ≥ 0.45 · 隔离搜索回声)"]
    Signal --> Falsify["主动反向证伪扫描 (falsifier)<br/>(争议主张 + 外部局限/反例降权至 FALSIFIED)"]
    Falsify --> Opp["定性机会假设推演抽屉<br/>(痛点 / 依赖 / 证伪条件 · 严禁伪造 TAM/ROI)"]
    Cluster --> Archive["个人知识资产沉淀 (Obsidian MD)<br/>(AI 自动区与人工手写研判区严格隔离)"]
    Opp --> Archive
```

---

## 3. 分阶段 Git 提交记录（`dev/v0.5`）

1. `1db5326` — `chore(audit): capture v0.4.1 baseline metrics, UI screenshots, and Stage A defect audit`
2. `a7f69e3` — `fix(core): v0.4.2 evidence verification, gap IDs, independence, budget & checkpoints`
3. `227f425` — `feat(search,events): upgrade multi-source search routing, authority reranking, and multi-stage event clustering`
4. `c53076f` — `feat(ui,gate): complete Stage C workbench redesign, UI polish, and Stage D quality gate fixes`
5. `50d7bfb` — `feat(signals): implement v0.5 debiased weak signal detection, counter-evidence falsification, opportunity lab, and historical replay`
6. 最终交付提交 — 收录全站二轮视觉打磨、真实运行验收报告、独立终审报告与根文档升级。
