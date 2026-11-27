# 06 API 参考（API Reference）

- 基础路径：`/api/v1`
- 交互式文档：`/api/docs`（Swagger UI）、`/api/redoc`、`/api/openapi.json`
- 全部返回 JSON；分页结构统一为 `{items,total,page,size,pages}`
- 统一错误结构：`{"detail": {"code": "...", "message": "...", "detail": ...}}`
  （未捕获异常返回 `{"error": {"code":"INTERNAL_ERROR", ...}}`）
- 中文路径参数与查询参数均按 UTF-8 处理

## 1. 信息流与搜索

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/dashboard` | 统计 + 24h 领域分布 + 重要度 Top12 + 最近采集 |
| GET | `/articles` | 列表。参数：`page,size,sort(time\|importance\|collected),q,domain,subdomain,country,region,lang,content_type,pub_id,ch_id,tier,min_score,read,starred,since_hours,unread_only` |
| GET | `/articles/{article_id}` | 详情：含正文、渠道、机构、分析、相关组 |
| PATCH | `/articles/{article_id}/state` | 设置 `read/read_later/starred/not_interested/tags` |
| GET | `/search` | `q`（FTS5 trigram，<3 字回退 LIKE）、`limit,domain,tier`；返回 `method` 说明所用方案 |

示例：

```bash
curl "http://127.0.0.1:8077/api/v1/articles?domain=信息技术与人工智能&sort=importance&size=5"
curl "http://127.0.0.1:8077/api/v1/search?q=半导体"
```

## 2. 信源库

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/publishers` | 机构列表：`q,domain,country,region,type,tier,sort(score\|channels\|name),subscribed` |
| GET | `/publishers/{pub_id}` | 机构详情：渠道 + 入口 + 证据 + 订阅状态 + 文章数 |
| GET | `/channels` | 渠道列表：`q,pub_id,domain,tier,content_type,collectable` |
| GET | `/endpoints` | 入口列表：`kind,collection_state,phase1_status,domain,pub_id,q` |
| GET | `/sources/facets` | 领域/国家/地区/类型/等级/运行时状态计数（供筛选器） |
| GET | `/adapters` | 适配器记录 |

## 3. 订阅与采集

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/subscriptions` | 订阅列表（含运行时状态、上次成功、失败次数） |
| POST | `/subscriptions` | `{ep_id, collector?, frequency_minutes?, priority?, adapter?, config?}`；API 端点无适配器时返回 422 `NO_ADAPTER` |
| PATCH | `/subscriptions/{id}` | 改 `enabled/frequency_minutes/priority/config/note` |
| DELETE | `/subscriptions/{id}` | 退订（不动信源库） |
| POST | `/subscriptions/{id}/collect` | 立即采集该订阅 |
| POST | `/endpoints/{ep_id}/collect` | 立即采集某入口 |
| POST | `/collections/run` | `{ep_ids?, due_only, limit, trigger}` 批量采集 |
| GET | `/collections/status` | 订阅数、入口状态分布、任务状态、提取成功率、领域分布、异常入口、AI 用量 |
| GET | `/jobs` | 任务日志（`status,ep_id` 过滤，分页） |
| GET | `/health/endpoints` | 异常入口清单 |

## 4. 主题 / 简报 / 收藏 / 笔记 / 导出

| 方法 | 路径 | 说明 |
|---|---|---|
| GET/POST | `/topics` | 列出 / 创建（`name,include_keywords,exclude_keywords,domains,regions,pub_ids,run_now,days`） |
| PATCH/DELETE | `/topics/{id}` | 更新 / 删除 |
| POST | `/topics/run?topic_id=` | 重跑匹配（近 N 天） |
| GET | `/topics/{id}/articles` | 主题信息流（含 `match_reason`） |
| GET | `/briefs` `/{day}` | 简报列表 / 某日简报 |
| POST | `/briefs/generate?day=&window_hours=&ai=` | 生成（`ai_status` 会如实反映 RULE_ONLY / AI_ENHANCED / FAILED） |
| POST | `/briefs/{day}/export` | 导出 Markdown |
| GET | `/collections?kind=starred\|read_later\|unread\|read\|not_interested` | 收藏与状态列表 |
| GET/POST | `/notes` `/{article_id}` | 笔记读取与保存 |
| POST | `/exports/articles` | `{article_id?,article_ids?,starred_only?,out_dir?,include_content?,overwrite?}`；返回 `written/conflicts` |
| GET | `/exports/preview/{article_id}` | 预览 Markdown（不落盘） |

## 5. AI

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/analysis/run` | `{limit?, article_id?}`；无密钥时返回 `AI_NOT_CONFIGURED` |
| GET | `/analysis/usage` | 当日 tokens/费用/剩余额度/是否已配置 |
| GET | `/analysis/queue` | 待处理/已完成/失败计数 + 队列头部 |

## 6. 系统

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/health` | 版本、DB 完整性、FTS 行数、实体计数、AI 状态、调度器状态 |
| GET | `/settings` | 设置 + AI 配置（**永不返回密钥**） |
| PUT | `/settings` | 允许键：`scoring_weights,collection,ui,export,ai` |
| GET | `/stats` | 机构/渠道/文章的多维分布 + Phase 1 导入报告 |
| POST | `/backup` | 在线备份（SQLite backup API） |
| GET | `/backups` | 备份列表 |
| POST | `/restore` | `{file}`；会先自动备份当前库，再暂停调度器后恢复 |

## 7. 性能与分页

- `size` 上限 200；`/articles` 默认按 `(published_at,collected_at)` 复合索引排序
- 搜索先 FTS 取 500 个候选 ID，再与筛选条件做一次 SQL join（避免全表扫描）
- 信源库列表使用 `COUNT` 子查询分页，1 170 行规模下 P95 < 80ms
