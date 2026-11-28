# 14 回归测试报告（v0.3）

## 1. 总览

| 项 | 数量 |
|---|---|
| 测试文件 | 7 个（`test_text` / `test_api` / `test_quality` / `test_api_v021` / `test_ai_v022` / `test_stability_v023` / **`test_events_v030`**） |
| 用例总数 | **86 passed** |
| v0.3 新增 | **29**（`test_events_v030.py`） |
| 失败 | 0（曾有 1 次失败：`test_claims_whitelist...` 暴露出读路径未校验独立来源，已修） |

运行方式：

```powershell
cd backend
python -X utf8 -m pytest tests -q -p no:cacheprovider
# 86 passed, 5 warnings in ~9s
```

测试环境使用**独立临时数据库**（`conftest.py` 里 `IW_DB_PATH=临时目录`），
绝不触碰真实运行时库；所有 AI 调用都被 monkeypatch 或 `IW_AI_ENABLED=false` 拦掉。

## 2. v0.3 新增的 29 项

> 其中 4 项是在**独立审查发现缺陷之后**补的回归：
> `test_locked_event_not_auto_merged`、`test_locked_status_not_overwritten_by_update`、
> `test_claims_whitelist_and_independent_sources`、`test_period_and_version_guards_block_wrong_merges`。

### 前置稳定性修复（6 项）
| 用例 | 验证点 |
|---|---|
| `test_stall_decision_reachable` | 停滞判据**可达**且能区分"队列空"与"队列非空却取不到" |
| `test_backfill_days_is_configurable` | 补采窗口读配置（改成 7 天即生效） |
| `test_governor_error_classification` | 7 类失败正确归类 |
| `test_governor_breaker_pause_and_resume` | 连续失败自动暂停 + 手动恢复清零 |
| `test_governor_budget_reservation_blocks_concurrent_overrun` | **并发请求被在途预留挡住**，不会同时越过上限 |
| `test_adaptive_plan_scales_with_backlog` | 积压↑批次↑；预算不足时 `l3=0`；批次和 ≤ 可负担次数 |

### 事件核心（5 项）
| 用例 | 验证点 |
|---|---|
| `test_parse_occurred_never_fabricates` | 解析不到日期 = `UNKNOWN`，**不编造** |
| `test_guess_event_type_rules` | 政策类不被"发布"抢走（强特征优先） |
| `test_time_window_varies_by_event_type` | 产品 45 天 < 政策 400 天 < 科研 900 天 |
| `test_type_mismatch_is_downweighted` | 类型不同显著降权（同机构不同事件） |
| `test_batch_release_rule_merges_same_day_documents` | 批量发布规则命中即判同一事件 |

### 聚类落地（6 项）
| 用例 | 验证点 |
|---|---|
| `test_cluster_creates_event_with_entities_and_history` | 建事件 + 实体 + 历史，`occurred_precision=UNKNOWN` |
| `test_similar_article_links_to_same_event` | 同发布者同标题系列并入同一事件（`article_count=2`） |
| `test_duplicate_echo_creates_no_update` | 转载**不生成进展** |
| `test_event_update_marked_material_and_status_moves` | 实质进展记账；**历史补采不计入** |
| `test_importance_not_max_of_articles` | 事件重要性不由"多一篇文章"抬高 |

### 人工干预（5 项）
| 用例 | 验证点 |
|---|---|
| `test_manual_edit_locks_event` | 改标题后锁定，自动流程不再覆盖 |
| `test_merge_and_split_and_undo` | 合并 → 撤销 → 拆分 全链路 |
| `test_remove_and_add_article` | 移除/补充证据 |
| `test_watch_and_unread` | 关注后新进展进入未读中心 |

### 档案/导出/简报（3 项）
| 用例 | 验证点 |
|---|---|
| `test_dossier_has_eight_sections_and_evidence_links` | 八段齐全；每条事实都带证据；争议保留双方 |
| `test_export_preserves_user_notes` | **导出不覆盖用户手写笔记**，自动区只有一份 |
| `test_event_brief_dedupes_events` | 简报按事件组织，规则模式下也能出 |

### API 契约（2 项）
| 用例 | 验证点 |
|---|---|
| `test_events_api_contract` | `/events/meta`、`/stats`、列表、`/dashboard` 字段齐全 |
| `test_events_api_manual_ops` | 详情 / PATCH 锁定 / 关注 / gaps / 导出 |

### 审查驱动的新增回归（4 项）
| 用例 | 覆盖的缺陷 |
|---|---|
| `test_locked_event_not_auto_merged` | P0-1：锁定事件被自动并入新文章 |
| `test_locked_status_not_overwritten_by_update` | P0-1：用户设定状态被自动改写 |
| `test_claims_whitelist_and_independent_sources` | P1：非法状态入库 / 同机构算独立佐证 / PLAN 进事实区 |
| `test_period_and_version_guards_block_wrong_merges` | P0-2：同指标不同月份、同产品不同版本被错合并 |

### 审查驱动的新增回归（4 项）
| 用例 | 覆盖的缺陷 |
|---|---|
| `test_locked_event_not_auto_merged` | P0-1：锁定事件被自动并入新文章 |
| `test_locked_status_not_overwritten_by_update` | P0-1：用户设定状态被自动改写 |
| `test_claims_whitelist_and_independent_sources` | P1：非法状态入库 / 同机构算独立佐证 / PLAN 进事实区 |
| `test_period_and_version_guards_block_wrong_merges` | P0-2：同指标不同月份、同产品不同版本被错合并 |

## 3. 原有功能回归

`test_api` / `test_api_v021` / `test_ai_v022` / `test_stability_v023` 全部通过，
说明采集、搜索、文章分析、队列、收藏、笔记等既有能力未被破坏。

另外本次改动**没有触碰** `articles` 表结构、`article_analysis`、搜索接口，
事件系统是纯增量（新表 + 新路由 + 新页面）。

## 4. 真实环境冒烟

`scripts/smoke_test.py`（真实库、只读为主）在本轮结束前执行，结果见
`evidence/smoke_test_result.json`。
