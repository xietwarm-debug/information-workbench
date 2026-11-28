# 06 事实与证据系统（v0.3）

## 1. 三个概念严格分开

| 概念 | 表 | 含义 |
|---|---|---|
| **Claim**（事实主张） | `event_claims` | 某来源对现实作出的具体陈述，**不一定已证实** |
| **Evidence**（证据） | `event_articles` + `claim.support_article_ids` | 支持/反驳/补充该陈述的原始文章 |
| **Update**（进展） | `event_updates` | 事件层面的实质变化记录 |

一篇文章可以同时是多个事件的证据；一条主张可以有多个支持证据、也可以有反驳证据。

## 2. 主张状态机（7 态）

| 状态 | 含义 | 系统如何判定 |
|---|---|---|
| `DIRECTLY_SUPPORTED` | 原始材料直接支持 | 证据文章角色为 PRIMARY 且内容直接陈述 |
| `CORROBORATED` | 获得**独立**来源佐证 | 支持文章 ≥2 且来自不同发布机构 |
| `SOURCE_CLAIM` | 目前仅有单一来源陈述 | 默认值；1 个来源 |
| `DISPUTED` | 存在明确争议 | 同时存在支持与反驳文章 |
| `INSUFFICIENT_EVIDENCE` | 证据不足 | 主张涉及数字/日期但无对应原文 |
| `CORRECTED` | 已被修正 | 后续进展类型为 `CORRECTION` |
| `RETRACTED` | 已被撤回 | 原文明确撤回/删除 |

**强制降级规则**：模型给出 `CORROBORATED` 但支持的独立来源 <2 → 自动降为 `SOURCE_CLAIM`
（`dossier.extract_claims_for_event` 里实现，防止"多站转载=多来源"的错觉）。

## 3. 转载识别（本轮的核心防线）

| 信号 | 判定 |
|---|---|
| 规范化 URL 相同 | 同一篇 |
| 标题词面 Jaccard ≥0.90 | 转载/镜像（含跨语言同稿） |
| 同机构同批次模板化标题（分省数据集等） | 同一发布批次，不视为独立证据 |

命中后：`relation_type=ECHO`、`contribution_type=DUPLICATE`、
**不计入 `independent_source_count`**、**不生成 `event_updates`**、**不触发关注提醒**。

## 4. 官方声明 ≠ 事实

- `claimant` 字段强制记录"谁说的"；
- 官方公告只能证明"该机构这样说了"；
- 企业的性能宣传、投资承诺、未来计划 → `claim_kind ∈ {PLAN, OPINION}`，
  在档案里只出现在"推断的潜在影响 / 后续观察"，**不得进入"已确认事实"**；
- 事实区只展示 `DIRECTLY_SUPPORTED` / `CORROBORATED`（`dossier.build_dossier` 与导出共用同一口径）。

## 5. 冲突处理

- 支持与反驳证据**都存在时**：状态 `DISPUTED`，两侧文章 ID 都保留；
- 档案"争议与不确定性"区并列展示，**不选边**；
- 后续出现可靠证据时更新状态（`CORRECTED` / `RETRACTED`），旧值写入 `event_history`；
- 系统不会为了"统一摘要"删掉冲突 —— `recompute_event_stats` 只计数，不改写主张。

## 6. 证据覆盖率（验收指标）

`v3_eval.py` 计算：有主张的事件中，**带至少一条可回溯证据的主张**占比。
实测结果见 `11_CLUSTERING_BENCHMARK.md`（目标 100%）。
