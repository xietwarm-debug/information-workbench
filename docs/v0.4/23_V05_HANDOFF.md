# 23 v0.5 交接（弱信号与机会发现）

## 已积累的结构化数据（v0.5 可直接用）

| 数据 | 位置 | 用途 |
|---|---|---|
| 事件与实质变化 | `events` / `event_updates`（`is_material`） | 变化强度与时序 |
| 新出现实体 | `entities` / `event_entities` | 新主体/新技术识别 |
| 证据与独立性 | `event_claims` / `articles.source_identity` | 置信度与独立性 |
| 信息缺口 | `research_gaps`（类型+状态+尝试记录） | 覆盖盲区 |
| 搜索与发现记录 | `search_tasks`/`search_results`/`evidence_discoveries` | 发现过程可追溯 |
| 信源动态质量 | `source_quality_history` | 长期变化率 |
| 首次发现时间 | `first_discovered_at` / `search_discovered_at` / `created_at` | 弱信号的时间基线 |

## 建议的 v0.5 接口（本轮已预留字段，未实现逻辑）

```python
# 1) 弱信号候选：低关注 + 高价值 + 有证据
GET /api/v1/research/signals?min_importance=60&max_articles=2&since_days=30

# 2) 变化速率：同一主题/实体的新事件密度
#    数据源：events.created_at + entities + primary_domain

# 3) 覆盖缺口：某领域长期没有 PRIMARY 来源 → COVERAGE_GAP
#    已实现检测函数骨架：gaps.GAP_QUERY_HINTS['COVERAGE_GAP']
```

## 明确未做（避免误解）

趋势预测、商业机会评分、跨事件因果链、自动投资建议 —— 都不在本轮范围，
也不应用"看起来像信号"的代理指标强行替代。

## 已知技术债

1. 主题级主动搜索只完成接口（未批量验证）；
2. 跨语言转载的传播链未还原（只识别同 DOI/同稿逐字）；
3. `articles_fts` 仍是 trigram 分词，短词靠 LIKE 兜底；
4. 中文通道搜索质量明显低于英文；
5. 商业搜索 API 未验证（无凭据）。
