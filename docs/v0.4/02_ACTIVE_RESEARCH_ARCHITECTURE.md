# 02 主动研究架构

## 1. 全链路

```
订阅采集 ─┐
          ├─→ 文章库(articles) ─→ L2/L3 分析 ─→ 事件聚类 ─→ 事件档案(claims/timeline)
主动搜索 ─┘                                   │
                                              ▼
                                    信息缺口识别 (research_gaps)
                                              │
                                    搜索计划 (search_plans, AI/规则)
                                              │
                                    查询执行 (search_queries → providers)
                                              │
                                    结果筛选 (search_results + quality)
                                              │
                                    正文抓取 (fetch_page + SSRF 防护)
                                              │
                                    证据判断 (evidence judge)
                                              │
                    ┌─────────────────────────┴──────────────────┐
                    ▼                                            ▼
        归入事件(event_articles/updates)              独立建档(articles 保留)
                    │
              缺口状态更新 / 候选信源发现 / 研究报告
```

## 2. 边界（本轮明确不做）

完整自主研究代理、未来预测、投资决策、分布式搜索集群、世界知识图谱、因果推理、
自动商业机会判断、无限制自主探索。**所有搜索都由明确的信息需求驱动**（缺口/主题/用户提问）。

## 3. 有界性（硬约束，全部配置化）

| 维度 | QUICK | STANDARD | DEEP | TRACKING |
|---|---|---|---|---|
| 最大轮数 | 1 | 3 | 5 | 2 |
| 每轮最大查询 | 3 | 5 | 5 | 4 |
| 最大抓取页 | 3 | 6 | 10 | 4 |
| 预算(credits) | 1.0 | 2.5 | 5.0 | 1.5 |

另有：每日搜索次数/抓取页/credits 上限、单 provider 配额与冷却、单域名限速、
任务级 `budget_limit`（`run_round` 每次进入都检查，超预算直接 `BUDGET_EXHAUSTED`）。

## 4. 用户可控

暂停 / 继续 / 取消（`POST /research/tasks/{id}/pause|resume|cancel`）、
手动改缺口状态、批准或拒绝候选信源、随时查看每轮花费。

## 5. 与既有系统的关系

- **不建平行文章库**：搜索结果经 `research/ingest.py` 写入 `articles`，
  带 `discovery_method / search_task_id / search_query_id / target_event_id / evidence_gap_id / search_discovered_at`；
- 复用现有去重（canonical_url）、语言识别、FTS、事件聚类、证据体系；
- **不因任务目标强制归属**：只有证据判断 `relation==SAME_EVENT` 才挂到目标事件。
