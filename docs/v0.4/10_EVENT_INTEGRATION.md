# 10 搜索结果与事件系统集成（§15）

## 1. 统一文章库（不建平行库）

`research/ingest.py` 写入 `articles`，新增字段：
`discovery_method`（SUBSCRIPTION/EVENT_SEARCH/TOPIC_SEARCH/SOURCE_DISCOVERY/MANUAL/BACKFILL）、
`search_task_id`、`search_query_id`、`search_provider`、`original_source_id`、
`acquisition_reason`、`target_event_id`、`evidence_gap_id`、`search_discovered_at`。

## 2. 复用既有流水线

canonical_url 去重 → 语言识别（`detect_language`）→ FTS 同步 → 时间状态判定
（≤3 天 = NEW，否则 BACKFILL，避免历史材料冒充今日新闻）→ 后续 L2/L3 分析与事件聚类。

## 3. 不强制归属

- 证据判断 `SAME_EVENT` → 挂 `event_articles`（`relation_type` 按是否原文取 PRIMARY/EVIDENCE）
- `RELATED_EVENT` → 保持独立文章，可后续由聚类建立关联事件
- 其他 → 只入库，不挂事件

## 4. 事件更新

新增证据会：写 `evidence_discoveries`、更新缺口状态、`recompute_event_stats`
（独立来源按原始材料组数计）；实质进展才写 `event_updates`（重复转载不写）。
