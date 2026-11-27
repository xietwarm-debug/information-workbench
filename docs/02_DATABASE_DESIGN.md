# 02 数据库设计（Database Design）

## 1. 两层结构（不可合并）

```
A. 镜像层（Phase 1 成果，只读语义）
   publisher ──< channel ──< endpoint ──< adapter
        └──────────── evidence（指向 publisher / channel / endpoint）

B. 运行时层（本系统产生）
   endpoint ──< subscriptions
   endpoint ──< articles ──< article_analysis
                   ├──< user_article_state      (1:1)
                   ├──< notes
                   └──< topic_matches >── topics
   endpoint ──< collection_jobs / endpoint_status_history
   daily_briefs · ai_usage_logs · publisher_alias · candidate_publishers
   app_settings · import_meta · schema_version
```

**为什么必须分开**（任务书 §7）：Phase 1 的 `endpoint.status` 是"2026-11-27 那天的验证结论"，
而 `endpoint.collection_state` 是"本系统最近一次采集的结果"。混在一起会导致
"用昨天的验证结论覆盖今天的采集事实"，也会让重新导入 Phase 1 数据时冲掉运行时状态。

## 2. 关键字段与约束

| 表 | 关键约束 | 说明 |
|---|---|---|
| `publisher` | PK `pub_id`（P+hash10） | 1 170 行，来自 Phase 1 |
| `channel` | PK `ch_id`，FK `pub_id` ON DELETE CASCADE | 2 830 行 |
| `endpoint` | PK `ep_id`，FK `ch_id`，**UNIQUE(url, kind)** | 2 983 行；唯一约束是入库幂等的最后一道闸 |
| `articles` | **UNIQUE(ep_id, original_url)**，索引 (published_at, collected_at) | 防重复入库 |
| `article_analysis` | FK article_id，1 条文章保留"最新一次分析"（旧的先删） | 便于成本重算 |
| `subscriptions` | **UNIQUE(ep_id)** | 一个入口最多一个订阅配置 |
| `topic_matches` | **UNIQUE(topic_id, article_id)** | 主题匹配幂等 |
| `endpoint_status_history` | 追加式，只增不改 | 用于状态迁移分析 |

所有时间字段都存 UTC；`published_at` 与 `collected_at` 严格分离，未知就是 `NULL`
（前端显示"未知（未冒充采集时间）"）。

## 3. 中文全文检索方案（实测对比）

| 方案 | "中国半导体出口管制新规" 命中 "半导体" | 英文前缀 | 结论 |
|---|---|---|---|
| FTS5 `unicode61` | ❌ 0 | ✅ | 中文不可用 |
| FTS5 `trigram` | ✅ 1 | ✅（`semi*` 亦可用） | **采用** |

- 表：`articles_fts(article_id UNINDEXED, title, title_zh, summary, content, tokenize='trigram')`
- 维护：**应用层同步**（采集入库后、AI 分析更新标题/摘要后各同步一次），不用触发器——便于测试与排错
- 查询：`MATCH` → `bm25()` 排序；无命中时回退 `LIKE`（覆盖未进 FTS 的历史数据）
- 已知限制：2 字以下查询走 LIKE；不做同义词/分词，因此"电动车"不会命中"电动汽车"

## 4. 迁移机制

```powershell
cd backend
python -m alembic -c alembic.ini upgrade head      # 建表（基线 0001_baseline）
python -m alembic -c alembic.ini current           # 查看当前版本
python -m alembic -c alembic.ini revision --autogenerate -m "add xxx"   # 后续变更
```

- `migrations/env.py` 直接复用 `app.config.settings` 与 `app.db.Base`，避免"迁移指向另一个库"的经典事故
- 已修复的坑：SQLite 的 DDL 非事务性，`PRAGMA foreign_keys=ON` 会开启隐式事务，
  导致 `alembic_version` 写入被回滚 → 在 env.py 中显式 `connection.commit()` 两次（已实测 upgrade 幂等）
- **禁止**在升级路径中写 `DROP TABLE`；唯一会删表的是显式 `alembic downgrade base`

## 5. 幂等导入

`app/internal/import_sources.py`：
1. 以 `phase1_source_registry.sqlite` 为主源读 5 张表；
2. 与 `publishers.csv / channels.csv / endpoints.csv / adapters.csv` 逐表比对**行数与 ID 集合**；
3. 与 `source_registry.json` 再比对一次行数；
4. 按主键 `INSERT ... ON CONFLICT DO UPDATE`（ORM：`session.get` 后 setattr），**不删除任何行**；
5. 写 `import_report.json`（含校验和、交叉核对结果、问题清单、初始订阅数）。

实测：重复运行后仍是 1 170 / 2 830 / 2 983，无重复、无孤儿。

## 6. 视图与常用查询

```sql
-- 每领域覆盖
SELECT domain, COUNT(*) FROM publisher GROUP BY domain ORDER BY 2 DESC;
-- 运行时健康度（排除 Phase 1 状态）
SELECT collection_state, COUNT(*) FROM endpoint GROUP BY 1 ORDER BY 2 DESC;
-- 最近采集成功率
SELECT status, COUNT(*) FROM collection_jobs GROUP BY 1;
-- 正文提取质量
SELECT extraction_status, COUNT(*) FROM articles GROUP BY 1;
```

`sqlite3 data/runtime/workbench.db` 直接可用（SELECT 查询在 WAL 下不阻塞写入）。
