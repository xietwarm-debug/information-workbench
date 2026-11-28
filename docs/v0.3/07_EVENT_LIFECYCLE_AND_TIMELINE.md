# 07 事件生命周期与时间线（v0.3）

## 1. 状态机（§14）

```
EMERGING ──(出现实质进展)──► DEVELOPING ──(累计进展 + 近期活跃)──► DEVELOPING
     │                            │
     └──(7 天内无进展)──► MONITORING ──(60 天无进展)──► DORMANT
                                                          │
                            (出现新的实质进展) ◄───────────┘  回到 DEVELOPING
用户可手动：MILESTONE_REACHED / CLOSED / ARCHIVED（并锁定）
```

实现：`cluster.refresh_lifecycle(event_id)`，依据 `last_material_update_at`
与 `material_update_count` 推进；**锁定事件（`locked_by_user`）不参与自动推进**。

### 明确禁止的推断（都不在代码里）
- ❌ 长时间没有报道 ⇒ 事件已解决
- ❌ 媒体关注度下降 ⇒ 事件结束
- ❌ 文章数量多 ⇒ 事件重要
- ❌ 持续主题 ⇒ 一个永不结束的事件

## 2. 五种时间严格分开（§13）

| 时间 | 字段 | 来源 |
|---|---|---|
| 事件实际发生 | `events.occurred_at` + `occurred_precision` + `occurred_end_at` | 从标题/摘要**解析**；解析不到 = `UNKNOWN` |
| 信息首次公开 | `events.first_reported_at` | 该事件所有文章中最早的 `published_at` |
| 后续报道 | `event_articles.published_at` | 每篇证据 |
| 系统采集 | `articles.collected_at` | 采集时间 |
| 未来计划 | `event_claims.claim_kind=DATE/PLAN` | 只进"后续观察" |

**精度枚举**：`EXACT / DATE / MONTH / RANGE / UNKNOWN`。
解析器（`core.parse_occurred`）只识别 `2026年3月14日`、`2026-03-14`、`14 March 2026`、`2026年3月`
四类明确写法；**没有任何"推测日期"的分支**。回归测试 `test_parse_occurred_never_fabricates`。

## 3. 时间线节点

`dossier.build_dossier()` 产出三类节点并标注类型：

- `OCCURRED`（发生，来自 `occurred_at`，带精度）
- `REPORTED`（报道，来自证据文章；首篇为"信息首次公开"，其余为"后续报道"）
- `UPDATE`（进展，来自 `event_updates`，带 `is_material` 与 `is_backfill`）

每个节点带 `article_id`（可跳原文）与 `is_backfill`（是否历史补采）。
**补采节点会显示"（补采）"并且不计入"最新变化"** —— 补充历史证据 ≠ 现实发生了新变化。

## 4. 时间线准确率（验收指标）

`v3_eval.py` 校验：凡是 `occurred_precision != UNKNOWN` 的事件，
其 `occurred_at` 的日期必须能在该事件的证据文章标题/摘要里找到对应字符串，
否则计入 `timeline_accuracy.bad`。实测结果见 `11_CLUSTERING_BENCHMARK.md`。

## 5. 实质变化检测（§15）

`event_articles.contribution_type` 取值：
`NEW_FACT / CORROBORATION / CORRECTION / CONTRADICTION / STATUS_CHANGE / NEW_ACTOR /
NEW_IMPACT / NEW_MILESTONE / ANALYSIS / DUPLICATE / HISTORICAL_BACKFILL`

只有满足 `is_material=1 AND is_backfill=0` 的进展才会：
1. 出现在档案"最新变化"；
2. 更新 `last_material_update_at`；
3. 可能让沉寂事件回到 `DEVELOPING`；
4. 触发关注提醒（`event_watchlist.last_notified_at`）。

`DUPLICATE` 与 `HISTORICAL_BACKFILL` **永远不触发**第 1–4 条。

## 6. 变更历史

`event_history` 记录：创建、状态变化、字段修改（用户/系统）、合并、拆分、增删文章、撤销。
自动重聚类不会覆盖 `locked_by_user` 的事件；合并/拆分均可撤销（`/events/{id}/undo`）。
