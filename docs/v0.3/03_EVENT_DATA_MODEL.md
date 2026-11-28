# 03 事件数据模型（v0.3）

迁移：`0006_events`（**纯新增表，不改动任何既有表**，因此升级不会破坏用户数据）。
回滚：`alembic downgrade 0005_ai_stages` 仅删除 v0.3 新增表。

## 1. 表清单（13 张）

| 表 | 作用 | 关键字段 |
|---|---|---|
| `events` | 事件主表 | event_id / title_zh / event_type / event_status / occurred_at + **occurred_precision** / first_reported_at / last_material_update_at / global_importance / personal_relevance / confidence / entity_key / locked_by_user / merged_into |
| `event_articles` | 事件↔文章（多对多） | relation_type(PRIMARY/SUPPORTING/ECHO/BACKGROUND/EVIDENCE) / match_confidence / match_reason / **contribution_type** / is_manual / clustering_version |
| `event_updates` | 事件进展 | update_type / occurred_at / occurred_precision / reported_at / discovered_at / is_material / **is_backfill** / evidence_article_ids |
| `event_claims` | 事实主张 | claim_text / claim_kind(FACT/NUMBER/DATE/PLAN/OPINION) / claimant / **status(7 态)** / support_article_ids / contradict_article_ids / independent_support_count / propagation_group |
| `entities` | 轻量实体 | entity_type(ORG/COMPANY/PERSON/PRODUCT/TECHNOLOGY/COUNTRY/REGION/REGULATION/PROJECT/OTHER) / aliases |
| `event_entities` | 事件↔实体 | role（发布者/对象/参与者/受影响方）/ is_primary |
| `event_relations` | 事件↔事件 | FOLLOW_UP / RESPONSE / POLICY_ADJUSTMENT / RELATED_IMPACT / CONTRADICTS / POSSIBLY_RELATED（**不提供 CAUSES**：没有证据不标因果） |
| `event_watchlist` | 关注与通知 | notify_level(ALL/MATERIAL/OFFICIAL/NEW_EVIDENCE/DISPUTE) / last_notified_at |
| `event_history` | 变更历史 | field / old_value / new_value / reason / actor(system/user) |
| `clustering_jobs` | 聚类任务记录 | job_type / decision / confidence / reason / candidates / credits / tokens / latency / ok / error |
| `user_event_state` | 用户状态 | read_at / starred / following / tags / note |
| `event_embeddings` | 向量索引（可重建） | target_type / target_id / model_name / model_version / dim / vector / text_hash |
| `ai_service_state` | 模型服务熔断状态（P0 用） | consecutive_failures / breaker_level / paused_until / probe_started_at / err_* 分类计数 |

## 2. 为什么这样设计

1. **事件时间必须允许未知**：`occurred_precision ∈ {EXACT, DATE, MONTH, RANGE, UNKNOWN}`，
   `occurred_at`/`occurred_end_at` 可为空。系统**没有任何**"猜日期"的代码路径。
2. **主张 ≠ 事实**：`event_claims.status` 7 种状态；`claimant` 记录"谁说的"；
   `support_article_ids` / `contradict_article_ids` 分开存 → 冲突双方都保留。
3. **转载与独立证据区分**：`contribution_type=DUPLICATE` + `relation_type=ECHO`
   不计入 `independent_source_count`，也不生成进展。
4. **人工修改优先**：`events.locked_by_user` + `event_history`；自动流程遇到锁定事件不覆盖。
5. **可回溯/可重跑**：所有自动判断都写 `clustering_version`、`match_confidence`、`match_reason`，
   并在 `clustering_jobs` 里留下完整判断输入输出。
6. **可重建**：`event_embeddings` 只是派生数据，删表可重建；事件本身不依赖向量。

## 3. 迁移安全性

- 仅 `CREATE TABLE` / `CREATE INDEX`，**没有** ALTER 既有表、没有 DELETE/UPDATE；
- 外键只有一条：`event_articles.article_id → articles.article_id ON DELETE CASCADE`；
- SQLite 限制：唯一约束必须在建表时内联（本迁移已按此实现，避免了 `ALTER ... ADD CONSTRAINT` 报错）；
- 升级前自动备份见 `docs/v0.3/01`。
