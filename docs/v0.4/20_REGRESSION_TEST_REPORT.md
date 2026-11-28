# 20 回归测试报告

## 总览

| 项 | 数量 |
|---|---|
| 测试文件 | 8 个（新增 `test_research_v040.py`） |
| 用例总数 | **102 passed / 0 failed** |
| v0.4 新增 | **16** |

运行：`cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider`

## v0.4 新增用例

| 用例 | 验证点 |
|---|---|
| `test_fts_chinese_index_and_search` | 中文标题进索引、**中文关键词真能搜到**、更新后跟随 |
| `test_fts_sync_pending_repairs_missing_rows` | 索引缺行可自动补齐 |
| `test_source_identity_groups_duplicates` | 同 DOI / 同 arXiv ID 归一组；不同路径不误并 |
| `test_event_identity_count_used_for_independence` | 同 DOI 两篇只算 1 个独立来源 |
| `test_semantic_recall_degrades_safely` | 向量不可用时安全降级 |
| `test_gap_analysis_and_status_machine` | 11 类缺口识别 + 状态机 + 幂等 + 非法状态拒绝 |
| `test_plan_rule_mode_and_query_dedup` | 规则计划 + 物化幂等 + 相似查询过滤 |
| `test_query_norm_and_similarity` | 查询规范化与相似度 |
| `test_quality_scoring_rules` | 官方提权、内容农场/社交/无关拒绝 |
| `test_ingest_dedup_and_provenance` | canonical 去重 + 溯源字段 + 正文过短拒绝 |
| `test_canonicalize_strips_tracking` | URL 规范化 |
| `test_task_lifecycle_and_budget_guard` | 暂停/取消/已关闭任务不得再跑（防绕过预算） |
| `test_runner_has_event_jobs` | 事件流水线真的接入调度 |
| `test_source_candidate_approval_flow` | 候选择信源批准写入正式库且不自动订阅 |
| `test_report_export_preserves_user_notes` | 报告重复导出不覆盖用户笔记 |
| `test_research_api_contract` | `/research/*` 接口契约 |

## 既有回归

v0.1–v0.3 的 86 项用例全部通过（采集/搜索/AI 分析/队列/事件/导出）。
