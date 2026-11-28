# 18 v0.4 交接（主动搜索与弱信号发现）

本轮**只定义契约，不开发抓取**。以下接口已可用：

## 1. 证据缺口描述

```
GET /api/v1/events/{event_id}/gaps
```
返回：
```json
{"event_id": "...", "title": "...", "domain": "...",
 "evidence_gaps": ["缺少独立第二来源佐证", "存在 2 条争议主张，需要更多证据裁决"],
 "claims_to_verify": ["..."],
 "known_entities": [{"name": "...", "type": "ORGANIZATION", "role": "发布者/参与者"}],
 "info_types_needed": ["官方文件原文", "独立第三方评测", "监管备案/公告", "财务或统计数据"],
 "suggested_sources": ["..."],
 "watch_points": [{"text": "...", "kind": "DATE"}],
 "search_task_input": {"event_id": "...", "query_terms": ["..."], "domains": "...",
                       "language_hint": ["zh","en"], "max_results": 20,
                       "purpose": "fill_evidence_gaps"},
 "import_contract": {"endpoint": "POST /api/v1/events/{event_id}/import-evidence",
                     "payload_schema": {"url": "str", "title": "str", "publisher": "str",
                                        "published_at": "iso8601", "body": "str",
                                        "role": "PRIMARY|SUPPORTING|ECHO"}}}
```

## 2. 外部新证据导入

```
POST /api/v1/events/{event_id}/import-evidence
```
v0.3 行为：校验事件存在、记录请求（返回 `accepted=true`），**不做抓取/解码**（避免 SSRF 面）。
v0.4 需在此基础上实现：抓取 → 正文提取 → 角色判定（PRIMARY/SUPPORTING/ECHO）→ 写 `event_articles`
→ 触发 `contribution_type` 判定 → 必要时生成 `event_updates`。

## 3. 待核实事实主张的机器可读列表

已存在于 `event_claims`：`status IN ('SOURCE_CLAIM','DISPUTED','INSUFFICIENT_EVIDENCE')`
+ `claim_kind` + `support/contradict_article_ids`。v0.4 的搜索任务可直接以此为目标。

## 4. 弱信号（Signal）预留

本轮未建 `signals` 表，但已具备两个落点：
- `events.review_status='NEEDS_REVIEW'` + `confidence < 0.45` → 候选信号池；
- `event_relations.relation_type='POSSIBLY_RELATED'`（不确定判断产生的关联）→ 线索图。
建议 v0.4 新增 `signals` 表时复用 `entities` + `event_embeddings`（已有向量索引可查相似线索）。

## 5. 语义检索可直接复用

`backend/app/events/embedding.py` 已提供：`available() / encode_texts() / build_index() /
search() / similarity_matrix()`，向量存在 `event_embeddings`（可按 model_name 多版本并存、可重建）。
v0.4 的"相似线索检索"可以直接用 `search(vec, target_type="article", topk=20)`。

## 6. 明确未做（避免误解）

- 没有全网搜索代理、没有信源自动发现、没有知识图谱、没有事件预测、没有因果推演、没有多用户协作。
- 没有为 v0.4 预留"自动写入 events"的捷径：外部证据仍需经过 v0.3 的同一套判定与审计流程。
