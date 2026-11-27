# 01 系统架构（System Architecture）

## 1. 总体形态

单机单体：**一个 Python 进程（FastAPI + APScheduler）+ 一个 SQLite 文件 + 一份构建好的前端静态文件**。
没有消息队列、没有 Redis、没有微服务 —— 个人系统不需要这些，复杂度会直接吃掉可用性。

```
┌──────────────────────────── 浏览器 ────────────────────────────┐
│ React18 + TS + Vite + Tailwind + TanStack Query（7 个页面）      │
└───────────────────────────┬────────────────────────────────────┘
                            │ 同源 /api/v1（生产：FastAPI 直接托管 dist）
┌───────────────────────────▼────────────────────────────────────┐
│ FastAPI（app/main.py）                                          │
│  api/articles   信息流/详情/搜索/仪表盘                          │
│  api/sources    机构/渠道/入口/订阅/facets                       │
│  api/workspace  主题/简报/采集/任务/收藏/笔记/导出/AI             │
│  api/system     健康/设置/统计/备份恢复                          │
├─────────────────────────────────────────────────────────────────┤
│ services        collector_runner（采集闭环）· topics_service     │
│ collectors      rss · api_adapters(6 个) · html_list(选择器驱动) │
│ processing      text(规范化/语言/哈希) · extract(trafilatura) ·   │
│                 dedup(三层) · rules(初筛)                        │
│ analysis        client(OpenAI 兼容) · pipeline(4 任务) · brief    │
│ scheduler       APScheduler + 单实例锁（每 5/15/60 分钟 + 每日 8:10）│
│ exports         obsidian（Markdown/不覆盖）                      │
├─────────────────────────────────────────────────────────────────┤
│ SQLite（WAL + foreign_keys + FTS5 trigram）                     │
│   镜像层：publisher / channel / endpoint / adapter / evidence    │
│   运行时层：subscriptions / articles / article_analysis / ...     │
└─────────────────────────────────────────────────────────────────┘
```

## 2. 关键架构决策（ADR 摘要）

| # | 决策 | 备选 | 为什么这样选 |
|---|---|---|---|
| ADR-1 | 用**同步** SQLAlchemy + `run_in_threadpool` | async SQLAlchemy | 单机万级数据量；同步代码更容易被 CLI/调度器/API 共用；async 只带来复杂度 |
| ADR-2 | 写入**全局串行锁** | 多写并发 | SQLite 单库多写必然 `database is locked`；网络采集仍并发，只串行化 DB 事务 |
| ADR-3 | 采集**分两阶段**（无锁网络 → 加锁写库） | 一把锁包全部 | 既保住并发收益，又彻底消除锁冲突（实测从 4/8 失败降为 0） |
| ADR-4 | FTS5 用 **trigram** 分词 | unicode61 / 外部分词器 | 实测 unicode61 无法命中"半导体"这类中文子串；trigram 可（见 02 文档） |
| ADR-5 | **不引入 Miniflux / changedetection 作为运行时依赖** | 复用现成服务 | 会带来第二个数据库、第二套调度、额外容器；本项目用一个采集器接口即可覆盖，减少维护面 |
| ADR-6 | Phase 1 数据**只读镜像 + 运行时字段分离** | 直接改 Phase 1 表 | 保留原始研究成果与验证状态；采集健康状态写在 `endpoint.collection_state` |
| ADR-7 | AI 失败绝不影响入库 | 事务内调用模型 | 模型不可用是常态；原文必须先落库 |
| ADR-8 | 前端构建产物由后端托管 | 独立前端服务 | 同源、零跨域、一条命令启动、Docker 单容器 |

## 3. 数据流（一次采集）

```
调度器(每5min) → due_subscriptions() 选出到期入口
   → run_many(并发 4) → run_one(ep_id)
        A 无锁阶段：读配置 → collector.collect()  → 抓正文（预算 max_body_fetch_per_run）
        B 加锁阶段：精确去重 → 插入占位 → 近似去重标记 → 关系组 → 规则初筛
                    → collection_jobs / endpoint_state / status_history
        C 提交后：FTS5 同步（避免与写事务争锁）
   → 前端 /api/v1/articles 可见；/api/v1/collections/status 反映健康度
```

## 4. 进程与并发

- Uvicorn 单 worker（个人使用足够；多 worker 会重复调度器）
- 调度器单实例：`data/runtime/scheduler.lock`（PID + 存活检查），拿不到锁的进程只提供 API
- 采集并发：`IW_CONCURRENCY`（默认 4），单域名限速 1.5s，HTTP 超时 25s，响应上限 5MB
- AI 并发：`IW_AI_MAX_CONCURRENCY`（默认 2，当前串行实现更安全）

## 5. 扩展接口（已预留，未实现）

| 预留点 | 位置 | 说明 |
|---|---|---|
| 新采集器 | `collectors/base.py::Collector` | 实现 `collect()` 返回 `CollectorResult` 即可接入 |
| 新 API 适配器 | `collectors/api_adapters.py::ADAPTERS` | 注册 `adapter_key` 即可被订阅引用 |
| 新网页适配器 | `config/adapters/html_*.yaml` | 纯配置，无需改代码 |
| 候选信源池 | `candidate_publishers` 表 | Phase 3 的主动发现落点 |
| 迁移到 PostgreSQL | `db.py` 单点 + Alembic | 已避免 SQLite 专有语法（FTS 除外） |
