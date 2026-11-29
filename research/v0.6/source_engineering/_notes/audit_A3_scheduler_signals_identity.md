# 审计 A3：调度 / 预算 / 信源身份 / 弱信号层

> 仓库：`E:\Work\search\information-workbench`（分支 `research/v0.6-source-engineering`）
> 任务：只读审计。本报告未修改任何被审计文件；唯一产出为本文件。
> 引用格式：`path:line` 均以 `read` 工具返回的行号为准。
> 标注约定：凡本报告给出数字，均来自源码常量或由源码公式代入的算术推演；无法从源码/文档确认者一律标 `未确认`；未复核的运行库统计标 `未复核（需连库）`。

---

## 0. 结论摘要（先看这一段）

1. 调度层是 **APScheduler BackgroundScheduler**，共 **11 个 job**，采集入口速率硬上限是 **每 5 分钟 12 个订阅**（`scheduler/runner.py:103-104`），并发 **4**（`config.py:69`）。排序事实上是 **`ep_id` 字典序**（`services/collector_runner.py:376`），`Subscription.priority` 字段存在但在调度路径中 **完全未被读取**。
2. 单源层面的"退避/熔断/优先级"几乎没有：只有 **连续失败计数 + 达阈值后永久停用订阅**（`collector_runner.py:84-91`，默认 5 次）。`retry_backoff_seconds` 是死配置（`internal/schema.py:38`，全仓无读取点）。
3. 预算分两套且互不统一：**AI credit/token 上限**（`analysis/governor.py`、`analysis/client.py`）与 **研究任务调用级预留台账**（`research/budget.py`）。HTTP 抓取 **不计费**（`pipeline.py:488` 以 `0.0` 预留 FETCH），外部搜索以 `0.01` 预留但 **一律 `actual=0.0, confirmed=False`** 结算（`loop.py:379-402`）。
4. 信源身份（"同一发布机构"）今天的唯一判据是 **`Publisher.pub_id`，缺失时回退根域名**，而 `pub_id` 在建源时是 **按域名哈希生成**（`research/sources.py:557`）。同一机构多个域名 = 多个 `pub_id` = 多个"独立信源"。这与 `sources.py:7` 模块注释自称的"同一机构的多个 URL 不算多个机构"**直接矛盾**。
5. 弱信号门槛是 `independent_source_count >= 2` 且 `publisher_entropy >= 0.45`（`signals/detector.py:587`）。这两个量都以 `pub_id` 为粒度 → **同一机构 3 个渠道即可越门禁**（算术推演见 §6）。
6. **存在一处实体缺陷**：`runner.py` 的 4 个 `except` 分支调用未定义的 `log.exception`（`runner.py:251,267,282,300`，该文件无 `import logging`/`logger` 定义）→ 异常路径会抛 `NameError`。
7. **存在一处一致性缺陷**：`detector.py:464` 的 `mat_key` 直接用 `articles.source_identity or "AID:<id>"`，而订阅采集链路 **从不写 `source_identity`**（全仓仅 `compute_event_counts(persist=True)` 与 `assign_identity()` 写，见 §4.4）。这使 `distinct_materials`、`reprint_filtered`、`low_media_noise`、`novelty` 在尚未聚类的文章上系统性偏高。
8. 文档与代码有 3 处实质性出入（§4.6、§5.6、§8.5），其中 `06_INDEPENDENT_AUDIT_REPORT.md:130` 对状态码的判断与代码相反。

---

## 1. Job 调度：什么调度器、哪些 job、确切周期、锁与幂等、选源逻辑、排序、单轮上限

### 1.1 调度器

- `backend/app/scheduler/runner.py:2` 文件头即写明 `runner.py —— 调度器（APScheduler）`。
- 实际类型：`from apscheduler.schedulers.background import BackgroundScheduler`（`runner.py:22`），触发器用 `CronTrigger` / `IntervalTrigger`（`runner.py:23-24`）。
- 实例化：`BackgroundScheduler(timezone="Asia/Shanghai", job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 120})`（`runner.py:328-329`）。
- 逐 job 覆盖：`sch.add_job(..., max_instances=1, coalesce=True, misfire_grace_time=300, ...)`（`runner.py:361-362`）。即 **同一 job 永不并发**，错过窗口 5 分钟内容忍补跑，超时则丢弃。

### 1.2 11 个 job 与确切周期（`runner.py:331-359`）

| job id | 函数 | 触发器 | 确切间隔/时刻 | 单轮上限（源码） |
|---|---|---|---|---|
| `collect_due` | `_job_collect` | `IntervalTrigger(minutes=every)` | `every = int(interval_minutes or 5)` → **5 分钟**（`runner.py:330,333`） | `limit = 12`（`runner.py:103-104`） |
| `ai_batch` | `_job_ai` | `IntervalTrigger(minutes=_ai_interval())` | `max(2, ai_runtime_config()["schedule_minutes"])`，默认 **10 分钟**（`runner.py:123-129`） | `plan["l2"]`/`plan["l3"]`，上限 `l2_batch=12`/`l3_batch=6`（`config.py:91-92`，`governor.py:254-255`） |
| `event_cluster` | `_job_event_cluster` | `IntervalTrigger(minutes=_cfg_int("event_interval_minutes", 20))` | **20 分钟**（`runner.py:336-337`） | `event_cluster_batch=8`；若 `l2_queue>300` 则 `batch*0.5` → 4（`runner.py:157-162`） |
| `event_facts` | `_job_event_facts` | 同上，`facts_interval_minutes` | **30 分钟**（`runner.py:339-341`） | `event_facts_batch=4`，`budget_credits=3.0`，`min_importance=25.0`（`runner.py:178-180`） |
| `research_worker` | `_job_research_worker` | `research_interval_minutes` | **10 分钟**（`runner.py:342-344`） | `research_batch=2` 个任务（`runner.py:248`） |
| `watched_search` | `_job_watched_search` | `watch_interval_minutes` | **180 分钟**（`runner.py:345-347`） | `watch_batch=2`、`watch_days=1`（`runner.py:263-264`） |
| `source_verify` | `_job_source_verify` | `verify_interval_minutes` | **120 分钟**（`runner.py:348-350`） | `verify_batch=3` 个候选（`runner.py:279`） |
| `weak_signals` | `_job_weak_signals` | `signals_interval_minutes` | **180 分钟**（`runner.py:351-353`） | `limit=20` 条信号（`runner.py:294`） |
| `fts_sync` | `_job_fts_sync` | `fts_sync_interval_minutes` | **60 分钟**（`runner.py:354-356`） | `sync_pending(limit=800)`（`runner.py:191`；`search/fts_service.py:53` 默认 500，此处显式 800） |
| `topic_match` | `_job_topics` | `IntervalTrigger(minutes=60)` | **60 分钟**（硬编码） | `run_topic_matching(days=7)`（`runner.py:116`） |
| `daily_brief` | `_job_brief` | `CronTrigger(hour=8, minute=10)` | **每日 08:10（Asia/Shanghai）**（`runner.py:358`） | 无参数 |

`cfg` 覆盖链：`_cfg_int()` → `ai_runtime_config()` → DB 设置 > `settings.*` 默认（`runner.py:307-313`；`services/settings_service.py:48-117`）。

### 1.3 单实例锁与幂等

- 锁对偶：**锁文件 + PID 存活检查**。锁文件 `settings.data_dir / "scheduler.lock"`（`runner.py:28`）。
- `acquire_lock()`（`runner.py:68-84`）：若锁文件存在且 `pid != os.getpid()` 且 `_pid_alive(pid)` → 返回 False（本进程只提供 API，不调度）；否则写入 `{"pid", "started_at", "port"}`。异常吞掉后返回 False（保守：不调度）。
- `_pid_alive()`（`runner.py:36-65`）：Windows 走 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION=0x1000, ...)` + `GetExitCodeProcess` 比对 `STILL_ACTIVE=259`；POSIX 走 `os.kill(pid, 0)`；异常时 `return bool(pid)`（"不确定就认为存活"）。
- `release_lock()`（`runner.py:87-92`）：仅当 `_owner_pid == os.getpid()` 才删除锁文件。
- 幂等性依赖 APScheduler 的 `max_instances=1` + `coalesce=True`（`runner.py:328-329,361-362`），**不是**业务层幂等。业务幂等靠下游：`claim_next()` 用 `BEGIN IMMEDIATE` 原子认领（`research/tasks.py:186-203`）；`verify_candidate()` 幂等（先 `s.delete(old)` 再写渠道，`research/sources.py:414-424`）；`scan_and_persist()` 按 `(concept_key, discovery_mode)` upsert（`signals/service.py:57-62`）。
- **缺口**：`stop()`（`runner.py:375-386`）后 `_scheduler=None`，但 `_state["paused"]` 不复位；`pause()/resume()` 只改内存 flag（`runner.py:389-396`），**进程重启即丢失**（不持久化）。
- **缺口**：进程启动路径 `main.py:71-78` 只做 `create_all()` / `ensure_defaults()` / `start_scheduler()`，**没有**调用 `research/tasks.py:259 recover_after_restart()`；该函数仅在 `scripts/v05_live_acceptance.py:76` 与测试中被调用（grep `recover_after_restart` 全仓 16 处，`backend/app` 内只有定义处 `tasks.py:259`）。因此"重启后 RUNNING 任务转 RETRY_WAIT + 预算台账对账"在生产启动路径上 **未接线**。

### 1.4 一个 job 如何挑要采集的信源（关键）

`_job_collect`（`runner.py:95-108`）：

```python
due = collector_runner.due_subscriptions()
if not due: ...
limit = 12
res = collector_runner.run_many(due[:limit], trigger="scheduler")
```

`due_subscriptions()`（`services/collector_runner.py:359-376`）逐条逻辑：

1. `select(Subscription).where(Subscription.enabled.is_(True))` —— **只看 `enabled`**，不看 `Endpoint.status`、不看 `collection_state`。
2. `ep = s.get(Endpoint, sub.ep_id)`；`ep is None` → `continue`。
3. `ep.last_run_at is None` → 立即到期。
4. 否则 `if (now - last) >= timedelta(minutes=max(5, sub.frequency_minutes or 360))` → 到期（**低频下限 5 分钟**）。
5. **`return sorted(ids)`（`collector_runner.py:376`）—— 按 `ep_id` 字符串字典序返回**。

排序结论（必须直说）：
- 调度路径的"排序"是 **`ep_id` 字典序**，不是 `priority`，不是"最久未采"，不是"最近失败优先"。`Subscription.priority`（`models.py:175`，注释"数字越小越优先"）在 `due_subscriptions` 与 `run_many` 中 **零引用**；唯一读取点是**手工** `POST /collections/run?due_only=false` 分支（`api/workspace.py:219-222`）与列表排序（`api/sources.py:226`）。
- 后果：当同时到期的订阅数 > 12 时，靠前的 `ep_id` 每轮必被选中，靠后的会被反复挤出（因为它们一旦被采就更新 `last_run_at` 而退出队列——但**新晋到期的高 `ep_id` 源在拥塞时长期饥饿**）。本轮数上限是 `12`。

`run_many()`（`collector_runner.py:341-356`）：`conc = limit_concurrency or int(coll.get("max_concurrency", settings.max_concurrency))` → 默认 4（`config.py:69`；`internal/schema.py:37` 也写 4）；`ThreadPoolExecutor(max_workers=max(1, conc))`，按 `ep_ids` 列表顺序 `submit`；DB 写全部串行化在 `WRITE_LOCK = threading.RLock()`（`collector_runner.py:41`，使用点 `145,160,195`）。

---

## 2. 是否存在"每源轮询间隔 / 优先级 / 退避 / 熔断 / 失败计数 / 死源检测"？逐项枚举

| 能力 | 是否存在 | 证据 | 说明/缺口 |
|---|---|---|---|
| 每源轮询间隔 | **存在** | `models.py:174` `frequency_minutes default=360`；生效点 `collector_runner.py:374` `max(5, sub.frequency_minutes or 360)` | 静态配置，无自适应；实测粒度受 5 分钟 tick 与 12 条/轮上限约束 |
| 优先级 | **字段存在、调度不用** | `models.py:175`；`due_subscriptions` 无引用（`collector_runner.py:359-376`） | 仅手工运行路径用（`api/workspace.py:222`） |
| 失败计数 | **存在** | `models.py:128` `consecutive_failures`；`collector_runner.py:69-81`：成功状态 `OK/EMPTY/LOW_FREQUENCY` → 清零，否则 `+1`；另有 `EndpointStatusHistory` 每次写一行 | 无按错误类型区分（`NETWORK_ERROR` / `PARSE_ERROR` / `AUTH_ERROR` 同样计入） |
| 熔断 / 自动暂停 | **存在（仅订阅级永久停用）** | `collector_runner.py:84-91`：`max_fail = int(coll.get("max_consecutive_failures", 5) or 5)`，`>= max_fail` 时 `sub.enabled = False` | **永久**停用，无自动半开探测/无自动恢复；需人工恢复（`api/sources.py:284-295`） |
| 指数退避 | **不存在** | `internal/schema.py:38` 有 `"retry_backoff_seconds": 60`，全仓 **无任何读取点**（grep 命中 1 处即该定义） | 死配置 |
| 死源检测（长期零产出） | **半存在：仅人工报表建议** | `research/sources.py:739-741` `suggestion` 取值含 `"可能已停止维护" if not d["last_seen"]`；入口仅 `GET /api/v1/research/...quality_snapshot`（`api/research.py:373-374`），**不在任何 job 中** | 无自动下线/降频；`EMPTY` 状态仍计入成功并清零失败数（`collector_runner.py:73`）→ 一个永久返回空 feed 的源永远不会被判死 |
| 端点级连接超时 | **存在** | `config.py:66` `http_timeout=25` | |
| 端点级响应大小上限 | **存在** | `config.py:67` `max_response_bytes=5_000_000`（5MB），`collectors/http.py:145-147` 流式超限即中断 | |
| 端点级 ETag / Last-Modified 缓存 | **存在** | `collectors/http.py:126-129` 发 `If-None-Match`/`If-Modified-Since`；`304` → `from_cache`（`http.py:153`）；游标 `Endpoint.cursor`（`models.py:134`，`collector_runner.py:218-219`） | |
| 每源并发限流（同域） | **存在但非严格** | `collectors/http.py:112-118` `_throttle()`：`gap = settings.per_domain_interval_sec`（1.5s），`time.sleep(wait)` 后写 `_last_hit[host]` | 见 §7：先 sleep 后记账、共享实例、无锁 |
| 单源抓正文预算 | **存在** | `collector_runner.py:126,187-192`：`max_body_fetch_per_run` 默认 **8**，每抓一次 `budget -= 1` | 上限是"每端点每次运行" |
| 单源条目上限 | **存在** | `collector_runner.py:172-173`（`max_items` 覆盖）；`collectors/rss.py:80` `limit = int(cfg.get("max_items") or 60)`；建源默认 `{"max_items": 60}`（`research/sources.py:646`） | 60/源/次 |
| AI 侧熔断 | **存在** | `analysis/governor.py:103-148`：`threshold = breaker_threshold`（默认 6，`config.py:96`），`cooldown=15min`（`config.py:97`），`breaker_level = min(4, level+1)`，`backoff = cooldown * 2**(level-1)` | 只作用于 LLM 调用，与采集无关 |

---

## 3. 预算/成本控制：计量什么、确切上限、如何持久化、耗尽后怎样

### 3.1 计量对象

**(A) LLM 调用（唯一真正有硬上限的付费路径）**

- 计量字段：`AiUsageLog`（`models.py:433` 起）记录 `tokens_in / tokens_out / cost_usd / credits / latency / ok`；写入点 `analysis/client.py:123-128`。
- 日汇总：`analysis/client.py:66-95` `_today_usage_full()` → `(tokens, cost_usd, credits)`；`usage_snapshot()`（`client.py:98-117`）返回 `remaining_credits`、`remaining_tokens`、`affordable_calls_left`。
- 硬上限（`config.py`）：`ai_daily_token_limit = 800_000`（`:84`）、`ai_daily_cost_limit_usd = 2.0`（`:85`）、`ai_daily_credit_limit = 500.0`（`:86`）、`ai_max_input_chars = 6000`（`:87`）、`ai_max_output_tokens = 6000`（`:88`）、`ai_timeout = 90`（`:82`）、`ai_retries = 2`（`:116`）。
- 三重闸门：
  1. `client.py:158-172` `_check_budget()`：`tokens_today >= daily_token_limit` → `AiBudgetExceeded`；`credits_today + extra >= daily_credit_limit` → 同上。
  2. `governor.acquire_slot()`（`governor.py:182-211`）：**把在途预留计入**再判 `credits_today + in_flight + expected_credits > limit`；预留自增在 `_reserve_lock` 内完成，注释明确说明修的是 v0.2.3 的 check-then-act 竞态（`governor.py:204-210`）。
  3. 熔断：`governor.record_result()`（`governor.py:103-148`）。
- 单次调用预估：`expect = cfg["expected_credits_per_call"]`（`client.py:177`），默认 `0.3`（`config.py:99`）。

**(B) 主动研究任务（调用级台账，包含"无定价"的诚实标注）**

- `SearchTask.budget_limit` 默认 **5.0** credits（`research_models.py:75`），`actual_cost`（`:76`）。
- 模式预算 `MODE_LIMITS`（`research/loop.py:26-30`）：

```
"QUICK":    {"rounds": 1, "queries": 3, "pages": 3,  "budget": 1.0}
"STANDARD": {"rounds": 3, "queries": 5, "pages": 6,  "budget": 2.5}
"DEEP":     {"rounds": 5, "queries": 5, "pages": 10, "budget": 5.0}
"TRACKING": {"rounds": 2, "queries": 4, "pages": 4,  "budget": 1.5}
```

- 计量种类（`budget.reserve(..., kind=...)` 实参）：`"AI"`（`research/pipeline.py:228`、`planner.py:145`）、`"SEARCH"`（`loop.py:381`）、`"FETCH"`（`pipeline.py:488`）。
- **"SEARCH" 的实际成本恒为 0**：`est_s = 0.01` 预留（`loop.py:379-381`），结算 `budget_mod.settle(task_id, est_s, 0.0, "SEARCH", ok=..., confirmed=False, detail="... 无公示定价按0计")`（`loop.py:397-402`）。即：搜索计入**调用次数与未确认标记**，不计入已确认花费。
- **HTTP 抓取完全不计费**：`fetch_rsv = budget_mod.reserve(task_id, 0.0, "FETCH", detail="fetch_page")`（`pipeline.py:488`）—— 预留 0。调度器的 RSS/HTML 采集（`collector_runner.py`）**不经过任何预算 API**。

### 3.2 预算如何持久化与强制

- 账本表 `budget_ledger`（DDL 在 `research/budget.py:60-85`，含 `reservation_id / reserved / actual / released / confirmed / settled / ok / detail`），并通过 `PRAGMA table_info` 做旧库在线补列（`budget.py:78-83`）。
- 累加落库：`settle()` 在同一把 `_lock` 内完成 `UPDATE search_tasks SET actual_cost = ROUND(COALESCE(actual_cost,0)+?, 6)`（`budget.py:232-238`）+ `UPDATE budget_ledger SET settled=1 ...`（`budget.py:241-249`）。
- 不变量（文件头 `budget.py:4-14` 自述，代码可核对）：
  - 零竞态窗口：`reserve()` 与 `settle()` 全程持 `_lock`（`budget.py:25,122,186`）。
  - 幂等结算：`_settled_rids` 内存集合 + 台账 `settled` 列双保险（`budget.py:187-188,202-205`），二次 settle 返回 `noop=True`。
  - 超支保护：`if act_amt > res_amt + 1e-9: released = 0.0; final_detail = "overrun(+%.4f)"`（`budget.py:220-227`）。
  - 全局联动：`kind == "AI"` 时叠加 `governor.daily_credit_remaining()`（`budget.py:132-140`）。
  - 重启对账：`reconcile_unsettled()` 把所有 `settled=0` 行冲销为 `released=reserved, ok=0`（`budget.py:315-356`）。
  - 诚实口径：`summarise()` 区分 `CONFIRMED` / `PARTIAL_UNCONFIRMED`（`budget.py:379-395`）。
- 强制点（"不预留就不许发请求"）：
  - 预留失败抛 `BudgetExceeded`（`budget.py:32-37,142-156`），并**先写一条 ok=0 的拒单台账**。
  - 消费端把 `BudgetExceeded` 映射为终态 `BUDGET_EXHAUSTED`（`tasks.py:371-377`；`loop.py:279-283,383-387,509-514`）。

### 3.3 耗尽后发生什么

| 层级 | 行为 | 证据 |
|---|---|---|
| LLM 单次调用 | 抛 `AiBudgetExceeded`，不发起 HTTP | `client.py:158-187` |
| `ai_batch` job | `usage_snapshot()["configured"]` 为假直接 return；`plan["health"]=="PAUSED"` 则本轮跳过（`skipped: "AI_BREAKER_OPEN"`） | `runner.py:204-205,215-219` |
| `event_cluster` job | `usage_snapshot().remaining_credits < 1.0` → `skipped: "BUDGET_LOW"` | `runner.py:151-156` |
| `event_facts` job | `budget = min(budget_credits, left)`（`facts_job.py:82`），每轮累计到 `report["credits"] >= budget` 即 break（`facts_job.py:92`） | 同上 |
| 研究任务 | 预算 ≤ 0.05 直接 `BUDGET_EXHAUSTED` 并 return（`loop.py:248-251`） | |
| 弱信号扫描 | **零 LLM 成本**（纯 SQL + 正则 + 本地引文核验），预算耗尽不影响 `weak_signals` job | `runner.py:288` 注释 + `detector.py` 全文件无 AI client 调用 |
| 采集 | **不受任何预算约束** | `collector_runner.py` 无 budget 引用 |

**未确认**：README/文档是否声明过"HTTP 抓取纳入预算"，本报告未逐篇核对。

---

## 4. 信源身份（Source Identity）今天如何判定"同一发布机构"

### 4.1 数据模型上的身份锚点

| 层 | 字段 | 位置 |
|---|---|---|
| 机构 | `Publisher.pub_id`（主键，`String(16)`）、`name`、`domain`、`second_domains`、`tier_top`、`score` | `models.py:32-66` |
| 渠道 | `Channel.pub_id`（FK，非空）、`domain`、`tier` | `models.py:69-100` |
| 入口 | `Endpoint.pub_id`（可空）、`domain`、`url`，唯一约束 `uq_endpoint_url_kind` | `models.py:103-139` |
| 订阅 | `Subscription.pub_id`（可空）、`ep_id` 唯一 | `models.py:166-181` |
| 文章 | `Article.pub_id / ch_id / ep_id`、`primary_domain`、`source_identity`、`source_identity_kind`、`duplicate_of`、`relation_group` | `models.py:184-227` |

注意：`Article.pub_id` 可为 NULL —— 主动研究导入路径显式写 `pub_id=None, ch_id=None, ep_id=None`（`research/ingest.py:187`）。

### 4.2 建源时 `pub_id` 如何生成（**这是全层最重要的一处**）

`research/sources.py:517-518`：

```python
def _sid(prefix: str, *parts: str) -> str:
    return prefix + hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:10]
```

`onboard_candidate()`（`research/sources.py:521-683`）：

```python
dom = (c.domain or "").strip()                       # :541
pid = (pub_id or _sid("P", dom or pubname))[:16]     # :557  ← 按【域名】哈希
ch_id = _sid("C", pid, feed["url"] if feed else "main")   # :558
ep_id = _sid("E", feed["url"]) if feed else None          # :559
```

即：**`pub_id` 的语义是"域名"，不是"组织"**。只有 `pub_id` 被显式传入时才能跨域归一（`:526` 的 `pub_id: str | None = None`，调用方 `approve()` 不传，`research/sources.py:686-692`）。

同一函数还做了一次"复用真实归属"的补救（`sources.py:562-573`）：若 `endpoint` 表已有 `url + kind='rss'`，则沿用其 `ep_id/ch_id/pub_id`。这只对"同一条 feed URL 已存在于 Phase 1 库"有效，**对同机构的不同域名无效**。

候选侧同样按域名归一：
- `_cid(domain)` = `"SC" + sha1(domain)[:18]`（`sources.py:69-70`）；
- `discover_from_results()` 用 `seen` 去重（`sources.py:101-110`），`domain` 为键。

**结论**：`sources.py:7` 的注释"同一机构的多个 URL 不算多个机构（按域名归一）"在**同域多路径**层面成立（同域 → 同 `pub_id`），在**跨域同机构**层面 **不成立**（`xinhuanet.com` 与 `news.cn`、`gov.uk` 与 `www.gov.uk` 之外的镜像域、机构总部域与地区子域若被写成不同根域 → 不同 `pub_id`）。`pub_id` 是 16 字符前缀截断的 sha1（`:557`），碰撞风险可忽略，但**语义错误**是结构性的。

### 4.3 文章级原始材料身份：`compute_identity()`

文件：`backend/app/events/source_identity.py`。

**(a) 识别顺序（`compute_identity`，`source_identity.py:134-203`）**

1. Zenodo record：`_ZENODO_REC_RE`（`:29`）→ `"DOI:10.5281/zenodo.<n>"`，kind=`DOI`（`:146-148`）。
2. 头部文本（`url + canonical_url + title`，`:145`）中的 DOI：`_DOI_RE = \b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)`（`:28`）→ `"DOI:<doi小写>"`（`:149-151`）。
3. arXiv：`_ARXIV_RE`（`:30`）→ `"ARXIV:<id>"`（`:152-154`）。
4. 结构化 `meta["doi"] / meta["arxiv_id"]`（`:155-161`）。
5. **正文前 450 字符**内再找 DOI/arXiv（`lead_meta = (body or "")[:450]`，`:163-169`）—— 注释说明是为了"不含后文引用里的他人 DOI"（`:162`）。
6. 电头剥离 + 前 350 字符指纹（详见 (b)）。
7. URL 路径指纹：`"URL:<host>:<sha1(path)[:16]>"`，kind=`URL`（`:199-200`）。
8. 标题指纹：`"TITLE:<sha1(title[:120] + '|' + lead[:400])[:24]>"`，kind=`TITLE_FINGERPRINT`（`:129-131,201-202`）。
9. 兜底 `"UNKNOWN:<article_id>"`（`:203`）。

**(b) 转载/通稿归并（`source_identity.py:182-196`）**

```python
lead_norm = _normalized_lead_chars(body, limit=350)     # :184
tris = {lead_norm[i:i+3] ...} if len >= 3               # :185
has_wire_or_press = bool(_PRESS_HINTS.search(body[:1500]) or _EN_WIRE_PREFIX_RE.search(body[:200])
                         or _ZH_DATELINE_PREFIX_RE.search(body[:200])
                         or host.startswith(("prnewswire","businesswire","globenewswire","accesswire")))  # :186-191
if (has_wire_or_press and len(lead_norm) >= 40 and len(tris) >= 15) or (len(lead_norm) >= 60 and len(tris) >= 28):
    return "REPRINT:" + sha1(lead_norm)[:24], ("PRESS_RELEASE" if has_wire_or_press else "REPRINT")  # :192-196
```

规范化步骤（有序）：
1. `unicodedata.normalize("NFKC", body)`；
2. 最多 3 轮剥离电头：`_EN_DATELINE_PREFIX_RE`（`FOR IMMEDIATE RELEASE|PRESS RELEASE|...`，`:39-42`）→ `_EN_WIRE_PREFIX_RE`（`JAKARTA, Nov 28 (Reuters) -`、`-- (PRNewswire) --` 等，`:43-52`）→ `_ZH_DATELINE_PREFIX_RE`（`【…讯】`、`新华社…电`、`来源：…`，`:53-60`）；
3. 去全部非 `[a-z0-9\u4e00-\u9fff]` 字符并小写（`:125`）；
4. 取前 350 字符（`:123-126`）。

标题规范化：`_norm_title` = NFKC + 小写 + 空白折叠 + 仅保留 `[a-z0-9\u4e00-\u9fff ]`（`:104-108`）。

**两点必须指出**：
- 第二条件 `len(lead_norm) >= 60 and len(tris) >= 28` **不需要任何通稿线索**：任何 ≥60 个规范化字符且三元组多样性 ≥28 的文章，都会得到 `REPRINT:<sha1(前350规范化字符)>`。同一组织跨站发布同一稿件会正确合并；但**不同组织共用同一段开头样板文**（订阅提示、版权声明、通用免责声明被抽取为正文字首）也会被合并 → **反向的欠计数**。
- 阈值是**字符级**的，**没有跨语言能力**：中文译文与英文原文的 `lead_norm` 完全不同，必然落不到同一个 `REPRINT` 指纹（`:196` 之后走 `URL:`/`TITLE:` 分支）。译文 = 独立材料。

### 4.4 独立性计数算法（严格二分图匹配）

**发布机构键（`publisher_key_of`，`source_identity.py:220-230`）**：

```python
if article.pub_id:                       return f"PUB:{article.pub_id}"      # :221-222
dom = root_domain_of(canonical_url or original_url)
if dom:                                  return f"DOM:{dom}"                  # :223-225
s_pub = meta.get("search_publisher")
if s_pub:                                return f"NAME:{s_pub.lower()}"        # :226-229
return f"AID:{article.article_id}"                                              # :230
```

`root_domain_of()`（`:82-101`）：取 hostname → 小写去尾点 → 剥掉 `_GENERIC_SUBDOMAINS`（`www/m/mobile/amp/news/press/media/blog/en/zh/cn/...`，`:76-79`）→ 依 `_TWO_PART_SUFFIXES`（`co.uk/gov.cn/com.hk/...`，`:62-75`）判断末两段还是末三段 → 返回根域。**不做任何机构级归并**（无 `PublisherAlias`/`second_domains` 参与）。

**材料键（`material_key_of`，`:206-217`）**：优先 `article.source_identity`，为空则**内存中**调用 `compute_identity()`（不落库），再兜底 `canonical_url` / `AID:`。

**匹配（`_max_bipartite_matching`，`:233-260`）**：匈牙利 DFS，左集 = `material_key`，右集 = `publisher_key`，返回最大匹配基数 `matched`。注释（`:235-237`）明确三条语义：同 DOI 双站=1、同通稿多站=1、同机构多文=1、双源双机构=2。

`count_independent_sources_for_articles(article_ids, session=None)`（`:263-288`）：对去重后的 `article_id` 列表逐篇 `s.get(Article, aid)`，构造 `(material_key_of, publisher_key_of)` 对，返回匹配基数。**注释直接写"绝不用 `len(article_ids)`"（`:264`）**。

**事件级四维计数（`compute_event_counts`，`:291-391`）**：

| 指标 | 计算 | 行号 |
|---|---|---|
| `article_count` | `EventArticle` 行数（能取到 Article 的） | `:342-346` |
| `primary_material_count` | `len({material_key})` | `:347,359,377` |
| `independent_source_count` | `_max_bipartite_matching(pairs)` | `:374` |
| `verified_evidence_count` | `len(verified_materials)`，其中"核实"= `article_id ∈ verified_ed_aids`（`EvidenceDiscovery.quote_verified=True`，`:313-321`）**或**（`article_id ∈ verified_claim_aids` 且 `value_tier ∈ {S,A}` 或 `source_tier == 'L1'` 或 `relation_type == 'PRIMARY'`，`:326-336,362-370`） | `:379` |

持久化：`persist=True` 时写回 `Event.article_count/primary_material_count/independent_source_count/verified_evidence_count`（`:381-385`）；同时**顺手补写** `article.source_identity`（`:349-358`）。

调用方：`events/cluster.py:463-512 recompute_event_stats()`（在 `create_event` `:367`、`add_update` `:459`、`_link_article` 后的 `:733` 被调）；`events/dossier.py:142`；`research/ingest.py:286,296`。

**弱信号侧的独立性计数**：`signals/detector.py:579`

```python
aid_list = [int(x["article_id"]) for x in r_arts]
ind_sources = si.count_independent_sources_for_articles(aid_list)
distinct_mats = len({x["mat_key"] for x in r_arts})
reprint_filtered = max(0, raw_mentions - distinct_mats)
```

注意此处**两个口径并存**：
- `ind_sources` → `si.count_independent_sources_for_articles()` → 内部用 `material_key_of()`（缺 `source_identity` 时**现场计算**）。
- `mat_key` → `rec["mat_key"] = rec["source_identity"] or f"AID:{aid}"`（`detector.py:464`）→ **缺 `source_identity` 时退化为"每篇一个材料"**。

### 4.5 `source_identity` 的写入点（关键一致性缺陷）

全仓对 `articles.source_identity` 的赋值只有 2 处（grep `source_identity\s*=`）：

- `events/source_identity.py:356`（`compute_event_counts(persist=True)` 内部）、`:407`（`assign_identity()`）。
- 被动带上该字段的写入：`research/ingest.py:206`（主动研究导入时算好传入）。

**订阅采集主链路 `services/collector_runner.py:248-265` 构造 `Article(...)` 时未传 `source_identity`** → 该列为 NULL，直到：
1. 该文章被聚进事件（`compute_event_counts` 才补写）；或
2. 有人手工跑 `source_identity.backfill()`（`:412-429`，唯一调用者 `assign_identity`）。

未被聚类的订阅文章 → `source_identity` 永久为 NULL。**后果**：`detector.py:464` 的 `mat_key` 退化为 `AID:<id>`，使：
- `distinct_mats` 偏高（同源转载被当成不同材料）；
- `reprint_filtered = raw_mentions - distinct_mats` 恒为 0；
- `scoring` 的 `s_low_noise = 1 - 0.75*reprint_ratio - 0.25*max(0, 1-l1_l2_ratio)`（`scoring.py:79`）被抬高；
- `r_rate = distinct_mats / recent_total_mats`（`detector.py:610`）与 `growth_ratio` 偏高。

而 `05/06` 两篇文档都声称该 NULL 状态"不会造成任何独立信源虚增"（`06_INDEPENDENT_AUDIT_REPORT.md:52` P3-3）—— 对 `ind_sources` 成立，对上述 4 个量 **不成立**。

### 4.6 文档 vs 代码：身份层的出入

| 文档说法 | 代码事实 |
|---|---|
| `06:52` 称下游会调用 `ensure_article_identity()` | 全仓 **无** `ensure_article_identity` 定义/调用（grep 0 命中）；只有 `material_key_of()` 的**内存内**惰性计算（`source_identity.py:206-217`） |
| `06:60` 称"单篇未聚类事件无法立项为弱信号" | 成立，但机制是 `raw_mentions < 2` 才 `continue`（`detector.py:575-576`）—— 两篇同一文章的不同镜像即可通过 `raw_mentions>=2`，再由 `ind_sources` 拦截；文档把两道闸压成了一道 |
| `sources.py:7` "同一机构的多个 URL 不算多个机构（按域名归一）" | 按**域名**归一 ≠ 按**机构**归一（`sources.py:557`） |

---

## 5. 弱信号门禁：确切条件与常量

### 5.1 入口参数（`signals/detector.py:315-325`，`signals/service.py:26-37`）

```python
as_of=None, recent_days=7, baseline_days=28,
discovery_mode="LIVE", domain_filter=None,
min_independent_sources=2, strict_collected=False, limit=20
```

调度器实参：`scan_and_persist(discovery_mode="LIVE", verify_counter=True, limit=20)`（`runner.py:294`）；`min_independent_sources` 用默认 2。

### 5.2 逐条门禁（按代码执行顺序）

| # | 门禁 | 常量/条件 | 位置 | 计数落点 |
|---|---|---|---|---|
| G1 | 营销/重复/低价值内容剔除 | `duplicate_of IS NOT NULL` 或 `content_kind in {MARKETING, EVENT_PROMO}` 或 `value_tier == 'D'` | `detector.py:434-437` | `telemetry["marketing_or_dup_filtered"]` |
| G2 | 主动搜索回声隔离 | `discovery_method != 'SUBSCRIPTION'` 一律剔除 | `detector.py:438-441` | `telemetry["active_search_filtered"]` |
| G3 | 无日期隔离 | `published_at IS NULL` 或 `time_state == 'UNKNOWN_DATE'` | `detector.py:447-449` | `telemetry["unknown_date_filtered"]` |
| G4 | 零未来泄漏 | `pub_dt > as_of_dt`；`strict_collected` 时再加 `collected_at > as_of_dt` | `detector.py:452-454` | `telemetry["future_after_cutoff_masked"]` |
| G5 | `FUTURE_DATE` 直接丢 | `tstate == "FUTURE_DATE"` | `detector.py:456-457` | — |
| G6 | LIVE 模式排除 BACKFILL | `discovery_mode.upper()=="LIVE" and tstate=="BACKFILL"` | `detector.py:469-471` | `telemetry["backfill_recent_filtered"]` |
| G7 | **全局诚实弃权** | `recent_total_mats < 6` → 返回 `abstained=True`，理由"低于最低统计门槛 6 份" | `detector.py:485-496` | — |
| G8 | 概念最小提及 | `raw_mentions < 2` → 跳过 | `detector.py:575-576` | — |
| G9 | **独立信源门槛** | `if ind_sources < min_independent_sources (**2**)` | `detector.py:587`、`:322` | `telemetry["single_source_bursts_suppressed"]`（`:588`） |
| G10 | **机构香农熵门槛** | `pub_entropy < **0.45**` | `detector.py:587` | 同上；抑制样例快照上限 8 条（`:589`，要求 `raw_mentions>=3`） |
| G11 | 常青话题剔除 | `b_mats >= 3 and growth_ratio < **1.25**` | `detector.py:616-618` | — |
| G12 | 最小样本：基线总量 | `b_rate = b_mats / baseline_total_mats if baseline_total_mats >= **10** else 0.0` | `detector.py:611` | — |
| G13 | Laplace 平滑 | `smoothed_base = max(b_rate, 0.8 / max(20, baseline_total_mats or recent_total_mats))` | `detector.py:613` | — |
| G14 | **逐字引语硬门槛** | `if verified_quotes == 0: continue`（Gate Guardrail #3） | `detector.py:666-670` | — |
| G15 | 新源折减 | `new_pub_share > 0.75` → `s_indep *= 0.72`（`scoring.py:68-69`）、`raw_nov *= 0.70`（`scoring.py:92-93`） | 见左 | — |
| G16 | 候选去重 | 文章集合重合度 `>= 0.70` 视为重复，保留高分者；总输出 `limit=20` | `detector.py:820-834` | — |

**熵的定义**（`detector.py:274-283`）：

```python
def _shannon_entropy(counts: Counter) -> float:
    total = sum(counts.values())
    if total <= 0 or len(counts) <= 1: return 0.0
    ent = 0.0
    for c in counts.values():
        p = c / total; ent -= p * math.log(p)
    return round(ent, 4)     # 自然对数，单位 nat
```

`pub_Counter = Counter(x["pub_key"] for x in r_arts)`（`detector.py:583`），其中 `pub_key = rec["pub_id"] or rec["pub_name"] or f"PUB:{aid}"`（`detector.py:465`）。

**注意：两处"发布机构"口径不同**
- 熵门禁用 `pub_id → pub_name → PUB:aid`（`detector.py:465`）；
- 二分图用 `pub_id → DOM:root_domain → NAME:search_publisher → AID:aid`（`source_identity.py:220-230`）。

一个 `pub_id` 为 NULL 但 `pub_name` 相同的两篇文章，在熵里算 1 个桶，在二分图里算 1 个 `DOM:` 桶（若根域不同则算 2）。这不一致，且没有任何注释/文档说明。

### 5.3 引语核验如何做（G14 的实现）

`_extract_verified_quote()`（`detector.py:286-312`）：在 `clean_content` 里按 `_SENT_SPLIT_RE` 切句并筛长度 `24..360`（`:292`），取第一条含任一概念关键词的句子（`:299-303`），再交 `quote_verifier.verify_quote(chosen, None, body)`（`:309`）。`quote_verifier` 的红线是 `snippet == article_text[char_start:char_end]`（`research/quote_verifier.py:7,99-121`），并做关键数字/年份/百分比必须出现在原文的前置校验（`quote_verifier.py:410-417`）。

### 5.4 评分与状态机常量（`signals/scoring.py`）

8 维权重（`scoring.py:138-147`）：

```python
primary_density 0.17 | source_independence 0.20 | low_media_noise 0.10 | novelty 0.15
cross_domain_resonance 0.10 | actionability 0.10 | temporal_momentum 0.08 | counter_resilience 0.10
```

关键子公式：
- 独立性：`ind_base = clamp((ind-1)/4.0)`；`ent_norm = clamp(entropy / log(max(2, ind+1)))`；`s_indep = clamp(0.65*ind_base + 0.35*ent_norm)`（`scoring.py:65-67`）。
- 置信度上限：`sample_cap = clamp(0.32 + 0.13*min(ind,4) + 0.12*verified_quote_ratio, 0.20, 0.88)`；`confidence = clamp(0.55*weighted + 0.45*sample_cap, 0.15, 0.88)`（`scoring.py:167-172`）。
- 反例惩罚：`falsifies>=2 → weighted*=0.38`；`==1 → *=0.62`（`scoring.py:159-162`）。

生命周期（`scoring.py:200-229`）：

```python
if counter_falsifies_count >= 2 or (>=1 and independent_source_count <= 2): "FALSIFIED"
if counter_falsifies_count == 1 or (counter_weakens >= 2 and counter_weakens >= ind): "WEAKENING"
if independent_source_count < 2: "CLUE"
if verified_quote_count == 0: "PENDING_VERIFICATION"
if ind >= 4 and score_total >= 68.0 and counter_checked and falsifies == 0: "TREND_CANDIDATE"
if ind >= 3 and growth_ratio >= 1.5 and score_total >= 58.0: "STRENGTHENING"
if ind >= 2 and score_total >= 46.0: "OBSERVING"
return "PENDING_VERIFICATION"
```

### 5.5 事件侧门槛（用于对照）

- `CORROBORATED` 必须 `independent_support_count >= 2`，否则降回 `SOURCE_CLAIM`（`events/dossier.py:115-116`；写路径 `research/pipeline.py:970-975`）。
- `PLAN/OPINION` 类主张不得为 `DIRECTLY_SUPPORTED/CORROBORATED`（`dossier.py:99-100`；`pipeline.py:986`；与 `docs/v0.4/09_EVIDENCE_VERIFICATION.md:20-23` 一致）。
- 事件重要性加成：`evidence_bonus = min(8.0, 2.5 * max(0, independent_source_count - 1))`（`cluster.py:496`）。
- 生命周期：`(material_update_count >= 1) or (independent_source_count >= 2)` → `DEVELOPING`（`cluster.py:528-529`）。

### 5.6 文档 vs 代码：弱信号层的出入

| 文档 | 代码 |
|---|---|
| `04_WEAK_SIGNAL_SYSTEM_DESIGN.md:48` 权重"22%/16%/14%/14%/10%/8%/8%/8%" | `scoring.py:138-147` 为 17/20/10/15/10/10/8/10 —— **数值不符** |
| `04:49` 状态链 `CANDIDATE → NEEDS_VERIFICATION → OBSERVING ...` | `scoring.py:19-29` 实际枚举 `CLUE, PENDING_VERIFICATION, OBSERVING, STRENGTHENING, TREND_CANDIDATE, WEAKENING, FALSIFIED, ARCHIVED, INSUFFICIENT_DATA` |
| `06_INDEPENDENT_AUDIT_REPORT.md:130`（P3-1）称"后端实际状态码为 `CANDIDATE` 与 `NEEDS_VERIFICATION`" | **与代码相反**：后端返回 `CLUE` / `PENDING_VERIFICATION`（`scoring.py:220,222,229`）。该审计结论本身错误 |
| `04:41`、`06:66` 称新接入源"最高 45% 折减" | 代码是 `×0.72`（28%）与 `×0.70`（30%）（`scoring.py:69,93`）。"45%" **未在代码中找到**，`未确认` 其来源 |

---

## 6. 若新增 150 个信源（60% 属 ~30 个组织，含镜像/译文/多渠道），哪些计算会被高估、为什么

前提：150 × 60% = **90 个新源落在 30 个组织**（人均 3 个渠道/域名），另 60 个是独立组织。

### 6.1 `independent_source_count`（事件 & 弱信号）—— **最主要的高估点**

高估链条（每一步都有代码依据）：

1. 每域名一个 `pub_id`：`pid = _sid("P", dom or pubname)`（`sources.py:557`）。
2. 每 feed 一个 `ep_id`：`_sid("E", feed["url"])`（`:559`），`endpoint` 唯一键是 `(url, kind)`（`models.py:138`）→ **同域多 feed = 多 endpoint，但同 pub_id**（这一层是正确的）。
3. 同一组织的第二个域名 → **新 `Publisher`**（`:578-590`，`source="V041_CANDIDATE_ONBOARD"`）→ `articles.pub_id` 不同 → `publisher_key_of` 返回不同 `PUB:` 键（`source_identity.py:221-222`）。
4. 材料键若因译文/改写/电头未剥离而不同（`compute_identity` 走 `URL:`/`TITLE:` 分支，`:199-202`）→ `(material, publisher)` 对互不相同。
5. 二分图匹配 = **min(不同材料数, 不同发布者数)** 的最大匹配（`source_identity.py:233-260`）→ **一篇通稿在 3 个域名各发一次译文 = 3**。

算术推演（按 `scoring.py:65-67` 公式代入，非实测）：
- 同一组织 2 渠道双发：`ind=2`，`entropy=ln2=0.693` → `ind_base=0.25`，`ent_norm=0.693/ln3=0.631`，`s_indep=0.65*0.25+0.35*0.631=0.383` → **`>=2` 且熵 `0.693 >= 0.45`，G9/G10 双门禁全部通过**。
- 3 渠道：`ind=3`，`entropy=ln3=1.099` → `ind_base=0.5`，`ent_norm=1.099/ln4=0.793`，`s_indep=0.602`（贡献加权 0.20 → **12.0 分**）。
- 事件侧：`independent_source_count=3` → `evidence_bonus = 2.5*(3-1) = 5.0` 重要性分（`cluster.py:496`，上限 8.0）；同时 `>=2` 直接触发 `refresh_lifecycle → DEVELOPING`（`cluster.py:528`）。

即：**一条只有 1 家机构发布的通稿，只要该机构占 2 个域名，就能同时拿到"独立来源 2"、事件升级、以及弱信号立项**。

### 6.2 `publisher_entropy`（单一机构刷屏抑制被绕过的机制）

`pub_Counter` 的键是 `pub_id`（`detector.py:465,583`）。一个组织 3 个 `pub_id` 各发 1 篇 → `Counter = {p1:1, p2:1, p3:1}` → `entropy = ln3 = 1.0986 ≥ 0.45`。而该门禁的设计意图（`detector.py:12-13` 注释、`04_WEAK_SIGNAL_SYSTEM_DESIGN.md:40` 的 GOV.UK 案例"熵 0.00"）正是要拦这种"单机构连发"。**门禁拦的是"同一 `pub_id` 连发"，不是"同一机构连发"**。

已入库的 `suppressed_examples` 只记录被拦下的 8 条（`detector.py:589`），**被错误放行的不会被记录** —— 没有反向审计样本。

### 6.3 `distinct_materials` / `reprint_filtered` / `low_media_noise`

`detector.py:464` 的 `mat_key = source_identity or AID:<id>` + 订阅采集不写 `source_identity`（§4.5）⇒ 新增 150 源带来的新文章在**首次被聚类进事件之前**全部是 `AID:` 键：
- `distinct_mats` = 篇数（同源转载不合并）；
- `reprint_filtered = raw_mentions - distinct_mats = 0`；
- `s_low_noise = 1 - 0.75*0 - 0.25*max(0, 1-l1_l2_ratio)` → 若 L1/L2 占比高则逼近 **1.0**（`scoring.py:78-79`，权重 0.10 → 最高 **10 分**白送）。

150 源 × 60 条/次（`rss.py:80`）= 最多 9,000 条/轮入库，而 `event_cluster` 消化能力是 `event_cluster_batch=8`/20 分钟（`runner.py:157`）≈ 24 篇/小时，且 `l2_queue > 300` 时还会被砍半（`runner.py:160-161`）。⇒ **未聚类存量会持续扩大，`AID:` 退化的文章占比同步扩大**，上述高估是**随时间加剧**的，不是一次性偏差。

### 6.4 `r_rate` / `growth_ratio` / `novelty`（归一化的双刃）

`detector.py:610-614`：

```python
r_rate = distinct_mats / max(1, recent_total_mats)
b_rate = b_mats / max(1, baseline_total_mats) if baseline_total_mats >= 10 else 0.0
smoothed_base = max(b_rate, 0.8 / max(20, baseline_total_mats or recent_total_mats))
growth_ratio = round(r_rate / smoothed_base, 2)
```

- 新增 150 源 → `recent_total_mats`（分母）上升。若新增源产出是**弥散**的（每源少量不同主题），**每个概念**的 `r_rate` 被稀释 → `growth_ratio` 下降 → `scoring.s_novelty`（`scoring.py:90`）、`s_momentum`（`:117`）、以及 `decide_lifecycle_state` 的 `growth_ratio >= 1.5`（`:225`）**同时被压**。这是"信源扩容导致信号变少"的正确方向，但幅度完全由"新增源产量/主题弥散度"决定，系统**不做任何分源分层归一化**。
- 反之，若 30 个组织围绕同一批议题集中发稿（现实很常见），`distinct_mats` 涨得比分母快 → `growth_ratio` 虚高。此时唯一护栏是 `new_pub_share > 0.75` 的 28%/30% 折减（`scoring.py:69,93`），而 `new_pub_share` 的分子分母都基于 `pub_key`（`detector.py:621-622`）—— 依旧是 `pub_id` 粒度，**不区分"同一机构的新域名"和"真正的新机构"**。

### 6.5 `l1_l2_ratio` / `score_primary_density` / 搜索侧权威加成

- `l1_l2_ratio = count(source_tier in {L1,L2}) / raw_mentions`（`detector.py:625-626`）。新建源时 `source_tier = "L1" if quality.is_official(dom) else "L2"`（`sources.py:120`、`:583`）。`is_official()`（`research/quality.py:108-121`）判 `.gov/.edu/.int/...` TLD 或 `OFFICIAL_HOSTS` 名单（`:26-42`）或 `_phase1_domains()`（`:71-97`，`SELECT homepage FROM publisher WHERE tier_top='L1'`）。
- ⇒ **新增的 150 个 L1 源会进入 `_phase1_domains()` 缓存集合**（进程内 `_PHASE1_DOMAINS`，`:68`，只在首次加载后缓存、无 TTL/失效钩子），从此该域名树在**搜索结果打分**里获得 `+0.22`（`quality.py:204-206`）与"官方/学术/权威机构域名"理由，并在 `discover_from_results()` 里被标为 `L1`（`sources.py:120`）。**自举**：新源会提高后续发现的新源被判为 L1 的概率。
- 同时 `score_result` 对"该域名已有材料"只扣 **0.12**（`quality.py:207-209`），且判断依据是 `known_domains` —— **同机构不同域名视为互不相干**，镜像站的重复材料仍会被 ACCEPT。

### 6.6 吞吐/队列（扩容后最先崩的地方）

| 环节 | 容量 | 150 源需求 | 依据 |
|---|---|---|---|
| 采集 | 12 端点 / 5 分钟 = **144/小时** | 350 源 × (60/6h) ≈ 3,500 篇/小时（若 `frequency_minutes=360`） | `runner.py:103-104`；`rss.py:80` |
| 抓正文 | 8 篇/端点/次（`max_body_fetch_per_run`） | 12 端点 × 8 = 96 次/轮 | `collector_runner.py:126,187-192` |
| 事件聚类 | 8 篇/20 分钟 ≈ 24/小时，积压 >300 时降为 4/20 分钟 ≈ 12/小时 | 3,500/小时 | `runner.py:157-162` |
| L2/L3 AI 分析 | ≤ 12 + 6 每 10 分钟 ≈ 108/小时（预算允许时） | 3,500/小时 | `config.py:91-92`；`governor.py:279-280` |
| 候选信源验证 | 3 个/120 分钟 = **36/天** | 150 个新候选需 **> 4 天** | `runner.py:279`；`sources.py:759-767` |
| 弱信号扫描 | 每 180 分钟全表扫描一次（`SELECT ... FROM articles a LEFT JOIN ...` 无 WHERE 窗口，`detector.py:359-371`） | 文章数线性增长，扫描耗时线性增长 | 同上 |

`verify_pending()` 的选择器还带 `ORDER BY CASE source_tier WHEN 'L1' THEN 0 ELSE 1 END, quality_score DESC LIMIT ?`（`sources.py:763-767`）—— 新 L1 候选会挤占已验证队列，但每轮仍只有 3 个。

### 6.7 明确不成立的"弥补机制"

- **没有** `PublisherAlias` / `second_domains` 参与身份判定。`models.py:423-431` 有 `PublisherAlias(pub_id, ...)` 表，`Publisher.second_domains`（`:43`）字段也存在，但 `publisher_key_of()`（`source_identity.py:220-230`）与 `root_domain_of()`（`:82-101`）**都不读它们**（grep 全仓 `second_domains` 仅出现在 `api/sources.py:49` 的查询过滤与 `models.py` 定义）。
- **没有** 跨语言材料合并（`compute_identity` 无任何翻译/多语指纹逻辑）。
- **没有** 组织级（group/owner）层级：`Publisher` 是最上层实体，无 parent 字段（`models.py:32-66`）。

---

## 7. 采集路径的限速 / 礼貌性 / robots.txt

### 7.1 结论速览

| 项 | 状态 | 证据 |
|---|---|---|
| `robots.txt` 解析 | **完全没有** | 全仓 `grep "robots\.txt|robotparser|robots"` → **0 命中** |
| 按域限速 | 有（仅调度器采集路径） | `collectors/http.py:112-118`；间隔 `settings.per_domain_interval_sec` 默认 **1.5s**（`config.py:68`） |
| 全局并发上限 | 有 | `config.py:69` `max_concurrency=4`；`collector_runner.py:345-347` |
| 自定义 User-Agent | 有 | `config.py:64-65` `InformationWorkbench/0.2 (+personal research; local use)`；`http.py:103` |
| 条件请求（省带宽） | 有 | `http.py:126-129`（ETag / If-Modified-Since） |
| 响应大小上限 | 有 | `config.py:67` 5MB；`http.py:145-147` |
| 重定向上限 | 有 | `http.py:132` `for _hop in range(6)`（即最多 5 次重定向），每跳重做 SSRF 校验（`:137-138`） |
| SSRF 防护 | 有 | `http.py:59-87` `_is_blocked_host` + `validate_url`；`providers.py:2082` `check_url_allowed(current)` 每跳 |
| **研究/验证路径的限速** | **没有** | `research/providers.py:2049-2077` `fetch_html()` 每次 `httpx.Client(...)` 新建，**无 `_throttle`、无 per-domain 记录**；`sources.py:281-285` `_probe_many(urls, workers=6)` 直接 6 并发打同一站点 |
| **重试策略** | **没有**（无重试循环） | `http.py:154-158` 超时/网络错误直接抛 `FetchError`；`research/providers.py` 只有 `check_url_allowed`、无 retry |

### 7.2 限速实现的三个具体缺陷

`collectors/http.py:112-118`：

```python
def _throttle(self, host: str) -> None:
    gap = settings.per_domain_interval_sec
    last = self._last_hit.get(host, 0.0)
    wait = gap - (time.time() - last)
    if wait > 0:
        time.sleep(wait)
    self._last_hit[host] = time.time()
```

1. **check-then-act 无锁**：`_shared` 是进程级单例（`http.py:161-168`），被 `run_many` 的 4 个线程共用（`collector_runner.py:347`）。两个线程可同时读到旧 `last` 并同时 `sleep` 后写回 → 实际允许同域并发 ≥2，1.5s 退化为约 0.75s。
2. **先 sleep 后记账**：`self._last_hit[host] = time.time()` 在 sleep 之后（`:118`），把等待时间也算进间隔，等于实际间隔 ≥ gap 的假设不成立。
3. **重定向后的新域不重新限速**：`_throttle(host)` 只在 `get()` 入口调用一次（`:124`），`for _hop in range(6)` 循环内换 `current` 后没有再 `_throttle`（`:132-140`）。

另：`probe_url()`（`sources.py:251-254`）经 `fetch_html()` 走的是**完全无限速**的 httpx 客户端 → `source_verify` job 每 2 小时对 3 个候选、每个候选最多 `max_probes=8` 个入口 + 3 个主页候选 + 2 个栏目页，可以 6 并发无间隔地打同一域名（`sources.py:281-285,288,316,356-368,380`）。

### 7.3 与"礼貌性"相关的另一面

- UA 是自定义标识（`config.py:64-65`），但 `providers.py:2071` 用的是 `BROWSER_UA`（伪装浏览器 UA，注释称"政府站点普遍拒绝非浏览器 UA"，`providers.py:2056`）。同仓两套 UA 策略并存。
- 无 `Crawl-delay`、无 `Retry-After` 处理：`probe_url` 记录的 `_RESTRICTED_STATUS` 含 `429: "限流"`（`sources.py:65-66`），但仅用于**分类打标**（`sources.py:329-331`），**不产生任何退避**。

---

## 8. 信源身份建模不佳会破坏什么（v0.5 证据核验 / 反证伪）

### 8.1 "证据独立性"的根被替换

v0.5 的全部可靠性声明都建立在 `source_identity` 二分图上：
- `04_WEAK_SIGNAL_SYSTEM_DESIGN.md:9` 把"`source_identity` 二分图独立信源计数"列为"可信底座"三件套之一；
- `06_INDEPENDENT_AUDIT_REPORT.md:60` 明确"同 DOI、同 arXiv 多版本及剥离电头后的同源通稿均折叠为单一材料"。

但 `06:62` 的"在库 15 条信号 100% 满足 `independent_source_count >= 2` 且 `entropy >= 0.45`"**只证明了门禁被执行**，**没有证明 `pub_id` 的组织语义正确**。`pub_id` 由域名哈希生成（`sources.py:557`），审计未挑战这一点。

### 8.2 会被直接抬高的量化指标

| 指标 | 依赖 | 高估后后果 | 依据 |
|---|---|---|---|
| `Event.independent_source_count` | 二分图 | 事件重要性 `+2.5/源`（上限 8）；`>=2` 即 `DEVELOPING`；`significance_level` 升级 | `source_identity.py:374`；`cluster.py:496-499,528` |
| `EventClaim.status = CORROBORATED` | `independent_support_count >= 2` | **把同一组织的多渠道发稿升级为"获独立来源佐证"** —— 这直接违反 `docs/v0.4/09_EVIDENCE_VERIFICATION.md:20`"≥2 个不同原始材料（同机构两篇不算）"的明文规则：代码判的是 `pub_id`，不是机构 | `dossier.py:115`；`pipeline.py:968-975` |
| `Event.verified_evidence_count` | `verified_materials` 按 `material_key` 去重 | 同源多域名 → 计多次"已核实证据" | `source_identity.py:362-372` |
| `WeakSignal.independent_source_count` / `publisher_entropy` | 同 §5.2 | G9/G10 双门禁失效 → **伪信号立项** | `detector.py:579,583-587` |
| `WeakSignal.score_independence` | 上述两值 | 权重 0.20，虚假 +12 分；并抬高 `sample_cap`（`0.13*min(ind,4)`）与 `confidence` | `scoring.py:65-67,167-172` |
| `EvidenceDiscovery.is_independent` | LLM 判定（`prompts.py:389,465` 输出 `is_independent`）→ `pipeline.py:1059,1095,1108` | **注意：此字段不是算出来的，是模型自评的**，与 `source_identity` 无强绑定；`research/stats.py:70` 却用它统计"独立证据" | `pipeline.py:294,424` |
| `signals/snapshots.independent_source_count` | 快照记录 | 审计追踪链被污染（快照本身"忠实"记录了一个错值） | `service.py:203-212` |

### 8.3 反证伪（falsifier）会被双向削弱

`falsifier.py:330-337`：

```python
weak_aids = [c.article_id for c in existing_ce if c.impact == "WEAKENS" and c.article_id]
fals_aids  = [c.article_id for c in existing_ce if c.impact == "FALSIFIES" and c.article_id]
weak_ind = si.count_independent_sources_for_articles(weak_aids, session=s) + non_art_weak
fals_ind = si.count_independent_sources_for_articles(fals_aids, session=s) + non_art_fals
```

- **削弱（欠计数）**：同一机构的 3 个域名转载同一条反例 → `fals_ind` 从 1 变 3 → `decide_lifecycle_state` 的 `falsifies >= 2` 直接判 `FALSIFIED`（`scoring.py:213-214`）+ `weighted *= 0.38`（`:159-160`）。**一条单一来源的"反例"就能把信号判死**。
- **反向（过计数）**：若真正的两个独立机构的反对材料恰好用了同一篇通稿（`REPRINT:` 相同），`fals_ind = 1` → 信号只降到 `WEAKENING`（`scoring.py:215-218`）。这属于设计意图，但强度被 `pub_id` 粒度问题放大：机构 A 的 2 个域名转载机构 B 的稿件 → 2 个 pub × 1 材料 → 匹配 1（因为材料键相同）→ 实际上这里二分图**救了一次**。
- `_extract_counter_quote()` 的独立性判定还有一处逻辑不对称：`is_external_to_support = (aid not in linked_aids) and (ident not in sup_identities)`（`falsifier.py:237`），非外部一律降级 `impact="NONE"`（`:240`），`check_type` 记为 `LIMITATION`（`:244`）。也就是"支撑文章自己的局限章节"永远不计为反例 —— 这是**故意的保守**，但同时意味着：若身份建模把两篇不同来源的文章错判为同一 `ident`，则**外部反例被误降级为 `LIMITATION`**，信号抗压度虚高。

### 8.4 引文核验（`quote_verifier`）本身不受身份建模影响，但它的"通过率"会被身份建模污染

`docs/v0.4/09_EVIDENCE_VERIFICATION.md:23` 与 `06:76-78` 都引用"引文精确偏移 100% 匹配"作为质量证据。该比例是**机械的字符切片校验**（`quote_verifier.py:99-121`），与身份无关 —— 所以它会**一直保持 100%**，即使独立信源数被系统性夸大。**这是本层最危险的"指标互不覆盖"关系**：审计用 A 指标（引文偏移）的绿灯，去背书 B 指标（独立信源）的结论。

### 8.5 一处文档层面的名不副实

`06_INDEPENDENT_AUDIT_REPORT.md:52` 称身份字段的惰性填充"不会造成任何独立信源虚增（详见 P3-3）"，并把 P3-3 定性为"不影响数据正确性的 P3 级细微观察"（`:126`）。按 §4.5 与 §6.3 的分析，该 NULL 状态影响 4 个评分输入（`distinct_mats`、`reprint_filtered`、`s_low_noise`、`growth_ratio`），且随采集量增长而扩大 —— 至少应定为 P2。

---

## 9. 哪些模块可原样复用、哪些必须重构（面向 200 源生产系统）

### 9.1 可原样复用（语义正确，规模无关）

| 模块 | 理由 |
|---|---|
| `research/quote_verifier.py` | 纯函数、无状态、无 DB、无网络。字符偏移语义严格（`snippet == text[start:end]`，`:99-121`），跨语言转译有明确的"硬锚定"规则（`:551-558`）。与信源规模无关。 |
| `signals/scoring.py` | 纯函数（`compute_scores` / `decide_lifecycle_state`），输入全部为标量，无 I/O。**但输入的正确性取决于上游**（见 9.2）。 |
| `research/budget.py` | 调用级预留/结算语义完整：零竞态（`_lock` 全程）、幂等（`reservation_id` + `settled`）、超支保护（`overrun(+x)`）、重启对账（`reconcile_unsettled`）。**唯一要求**：把 `reconcile_unsettled()` 接到启动路径（当前未接，§1.3）。 |
| `signals/falsifier.py` 的 `_extract_counter_quote` / `_STRONG_FALSIFY_RE` / `_COUNTER_CUES_RE` | 纯规则 + 引文核验，可复用。 |
| `collectors/http.py` 的 SSRF / 大小上限 / 逐跳重定向校验 | 安全语义正确（`_is_blocked_host` + `validate_url` + `range(6)` 逐跳）。**但 `_throttle` 需重写**（§7.2）。 |
| `research/tasks.py` 状态机（`TRANSITIONS` / `set_status` / `checkpoint` / `claim_next`） | 8 状态白名单 + 审计事件，`BEGIN IMMEDIATE` 原子认领。可复用（`max_priority` 形参未使用，属无害遗留）。 |

### 9.2 必须重构（按严重度排序）

**(R1) 组织级身份层 —— 最高优先级**

- 现状：`Publisher` 是顶层实体、`pub_id = sha1(domain)`（`sources.py:557`）、`root_domain_of` 只做后缀归一（`source_identity.py:82-101`）、`PublisherAlias` 与 `second_domains` 未被身份判定读取。
- 需要：`Organisation(org_id)` 一层 + `Publisher.org_id`；`publisher_key_of()` 改为 `ORG:<org_id>` 优先；`root_domain_of` 改为查映射表而非正则；把 `second_domains` / `PublisherAlias` 真正接入。**这是 §6.1/6.2/8.2 全部高估的根因。**
- 影响面：`source_identity.py:220-230`、`detector.py:465`、`sources.py:557`。

**(R2) 材料身份补写 —— 次高**

- 现状：`collector_runner.py:248-265` 不写 `source_identity`；`detector.py:464` 用 `AID:` 兜底（§4.5）。
- 需要：入库时同步 `assign_identity()`（或在 `_prepare_item` 之后统一算一次）；同时把 `detector.py:464` 改为调用 `si.material_key_of` 语义（现场算），避免 `AID:` 兜底。

**(R3) 调度选源 —— 中等**

- 现状：`due_subscriptions` 无 `priority`、`ORDER BY` 缺失、`sorted(ids)` 字典序（`collector_runner.py:376`），无"最久未采优先"、无 per-run 分配公平性。
- 需要：`ORDER BY priority ASC, last_run_at ASC NULLS FIRST`；单轮上限 12 需随源数放开或做加权轮转（weighted round-robin）；`max_concurrency=4` 需与 200 源匹配评估。
- 同时 `retry_backoff_seconds`（`internal/schema.py:38`）要么接线要么删掉。

**(R4) 采集限速与礼貌性 —— 中等**

- 需要：`_throttle` 加锁或改用 token bucket；重定向换域后重新限速；`research/providers.py:fetch_html` 与 `_probe_many` 补 per-domain 限速；补 `robots.txt` 读取与 `Crawl-delay` 尊重；处理 `429 / Retry-After`。

**(R5) 弱信号的 pub_key 口径统一 —— 中等**

- 现状：熵门禁用 `pub_id→pub_name→PUB:aid`（`detector.py:465`），二分图用 `pub_id→DOM→NAME→AID`（`source_identity.py:220-230`）。两者对同一批文章可能给出不同"机构数"。
- 需要：物理上统一为一次 `org_key()` 调用。

**(R6) 归一化分母的组织语义 —— 中低**

- `recent_total_mats`（`detector.py:476`）与 `baseline_total_mats`（`:477`）以**材料数**为分母，扩容后会稀释所有信号的 `growth_ratio`。建议改为"活跃 org 数"或做分层归一（按 tier/org 分层抽样）。

**(R7) 事件聚类吞吐 —— 中低（但会阻塞 R2 的收益）**

- `event_cluster_batch=8`/20min（`runner.py:157`）对 200 源明显不足；积压 >300 时还砍半（`runner.py:160-161`）。需要按输入速率反推动态 batch（`governor.adaptive_plan` 已有类似机制可复用，`governor.py:246-296`）。

**(R8) `runner.py` 的 `log.exception`（4 处）与启动对账缺失 —— 低成本必修**

- `runner.py:251,267,282,300`：`log` 未定义 → 异常路径 `NameError`，把真实异常掩盖成"另一个异常"。
- `main.py:71-78`：补 `research/tasks.recover_after_restart()`。
- `runner.py:389-396`：`pause()` 状态需持久化。

### 9.3 可以复用但需参数化的

- `signals/detector.py`：逻辑（时间门禁、回声隔离、弃权）可复用；但 `min_independent_sources=2` 与 `pub_entropy >= 0.45`（`:322,587`）必须在 R1 落地后重新标定 —— 当前 0.45 是"`pub_id` 粒度下的经验值"，改为 org 粒度后同一数值会变得**更严**。
- `research/sources.py`：`verify_candidate()` 的探测/分类逻辑（`NEEDS_ADAPTER` / `ACCESS_RESTRICTED` / `VERIFY_FAILED`）可用；但 `_sid("P", dom)`（`:557`）必须换成 org 解析，`verify_pending(limit=3)`（`:759`）需提量。

---

## 10. 该层所有会约束规模的常量/硬上限

### 10.1 调度（`backend/app/scheduler/runner.py`）

| 常量/参数 | 值 | 行 |
|---|---|---|
| `collect_due` 间隔 | 5 分钟（`interval_minutes or 5`） | `:330` |
| 单轮采集端点数 | `limit = 12` | `:103` |
| `ai_batch` 间隔 | `max(2, schedule_minutes=10)` 分钟 | `:127` |
| `event_cluster` 间隔 / 批量 | 20 分钟 / `event_cluster_batch=8`；积压>300 时 ×0.5 | `:337,157-161` |
| `event_facts` 间隔 / 批量 / 预算 | 30 分钟 / 4 / 3.0 credits / `min_importance=25.0` | `:340,178-180` |
| `research_worker` 间隔 / 批量 | 10 分钟 / 2 任务 | `:343,248` |
| `watched_search` 间隔 / 天数 / 批量 | 180 分钟 / 1 天 / 2 | `:346,263-264` |
| `source_verify` 间隔 / 批量 | 120 分钟 / 3 | `:349,279` |
| `weak_signals` 间隔 / limit | 180 分钟 / 20 | `:352,294` |
| `fts_sync` 间隔 / limit | 60 分钟 / 800 | `:355,191` |
| `topic_match` 间隔 | 60 分钟（硬编码） | `:357` |
| `daily_brief` | Cron 08:10 Asia/Shanghai | `:358` |
| `job_defaults` | `coalesce=True, max_instances=1, misfire_grace_time=120` | `:328-329` |
| 逐 job | `max_instances=1, coalesce=True, misfire_grace_time=300` | `:361-362` |
| 采集 task 上限（`_cfg_int` 下限） | `max(1, int(...))` | `:311` |

### 10.2 采集（`backend/app/services/collector_runner.py`）

| 常量 | 值 | 行 |
|---|---|---|
| 到期判定下限 | `max(5, sub.frequency_minutes or 360)` 分钟 | `:374` |
| 每 run 正文抓取预算 | `max_body_fetch_per_run = 8` | `:126` |
| 自动暂停阈值 | `max_consecutive_failures = 5` | `:86` |
| 并发 | `max_concurrency`（`config.py:69`）= 4 | `:345` |
| 近似重复标题阈值 | `TITLE_DUP_THRESHOLD = 0.93`、窗口 `NEAR_WINDOW_DAYS = 3` | `processing/dedup.py:25,27` |
| 跨信源相关阈值 | `CROSS_TITLE_THRESHOLD = 0.82` | `dedup.py:26` |
| 近似重复候选扫描 | `q.limit(200)` | `dedup.py:66` |
| 相关组候选扫描 | `q.limit(300)` | `dedup.py:89` |
| RSS 单次条目 | `max_items or 60` | `collectors/rss.py:80` |
| 建源默认订阅 | `frequency_minutes=360, priority=60, config={"max_items": 60}` | `research/sources.py:525,646` |

### 10.3 HTTP（`config.py` / `collectors/http.py` / `research/providers.py`）

| 常量 | 值 | 行 |
|---|---|---|
| `http_timeout` | 25 s | `config.py:66` |
| `max_response_bytes` | 5,000,000 | `config.py:67` |
| `per_domain_interval_sec` | 1.5 | `config.py:68` |
| `max_concurrency` | 4 | `config.py:69` |
| 重定向跳数 | `range(6)` = 最多 5 次 | `http.py:132` |
| `User-Agent` | `InformationWorkbench/0.2 (+personal research; local use)` | `config.py:64-65` |
| `probe_url` 超时 | 20 s | `sources.py:251` |
| `_probe_many` workers | 6 | `sources.py:281` |
| `verify_candidate` max_probes | 8 | `sources.py:288` |
| 主页候选探测数 | `home_candidates[:3]` | `sources.py:316` |
| 常见 feed 兜底路径 | `COMMON_FEED_PATHS[:6]` | `sources.py:365-368` |
| `extract_feed_links` 上限 | `[:14]` | `sources.py:200` |
| `extract_section_links` 上限 | `limit=4`；调用处 `limit=3` | `sources.py:203,351` |
| 候选渠道落库上限 | `channels[:14]` | `sources.py:419` |
| `verification_log` 保留 | `[-20:]` | `sources.py:343,429,475,676` |
| `fetch_html` 超时 / 重定向上限 | `timeout=20` / `max_redirects=4`；总预算 `timeout*3` | `providers.py:2049-2050,2069` |
| `fetch_page` 总预算 | `timeout*2` | `providers.py:1937` |

### 10.4 AI 预算（`config.py` / `governor.py` / `client.py`）

| 常量 | 值 | 行 |
|---|---|---|
| `ai_daily_token_limit` | 800,000 | `config.py:84` |
| `ai_daily_cost_limit_usd` | 2.0 | `config.py:85` |
| `ai_daily_credit_limit` | 500.0 | `config.py:86` |
| `ai_max_input_chars` | 6,000 | `config.py:87` |
| `ai_max_output_tokens` | 6,000 | `config.py:88` |
| `ai_timeout` / `ai_retries` | 90 s / 2 | `config.py:82,116` |
| `ai_max_concurrency` | **4**（`:83` 定义 2，`:94` 再次赋 4，后者生效） | `config.py:83,94` |
| `ai_l2_batch` / `ai_l3_batch` | 12 / 6 | `config.py:91-92` |
| `ai_schedule_minutes` | 10 | `config.py:93` |
| `ai_max_queue` | 5,000 | `config.py:95` |
| `ai_breaker_threshold` / `cooldown` | 6 / 15 分钟；`breaker_level` 上限 4；退避 `cooldown*2^(level-1)` | `config.py:96-97`；`governor.py:137-139` |
| `ai_backfill_days` | 30 | `config.py:98` |
| `ai_expected_credits_per_call` | 0.3 | `config.py:99` |
| 输入/输出单价 | 0.15 / 0.60 USD per Mtok | `config.py:117-118` |

### 10.5 研究预算（`research/loop.py` / `research/tasks.py` / `research_models.py`）

| 常量 | 值 | 行 |
|---|---|---|
| `MODE_LIMITS` | QUICK 1/3/3/1.0；STANDARD 3/5/6/2.5；DEEP 5/5/10/5.0；TRACKING 2/4/4/1.5 | `loop.py:26-30` |
| 预算耗尽阈值 | `remaining <= 0.05` | `loop.py:248` |
| 单次搜索预估 | `est_s = 0.01`（`actual=0.0, confirmed=False`） | `loop.py:379,397-402` |
| 单次查询结果数 | `max_results or 8` | `loop.py:391` |
| `SearchTask.budget_limit` 默认 | 5.0 credits | `research_models.py:75` |
| 认领重试 | 6 次，`sleep(0.25*(n+1))` | `tasks.py:173-180` |
| `release_stale` 心跳阈值 / 上限 | 15 分钟；`attempts >= 3` → `FAILED` | `tasks.py:230,244` |
| 关注对象扫描 | `LIMIT 50` 事件；`limit=2` 建任务；`next_run_at` +1/+2 分钟 | `tasks.py:422,432,247,278` |

### 10.6 弱信号（`signals/detector.py` / `scoring.py` / `falsifier.py`）

| 常量 | 值 | 行 |
|---|---|---|
| 窗口 | `recent_days=7`，`baseline_days=28`（`max(7, ...)`） | `detector.py:318-319,341-342` |
| `as_of` 上限 | `now + 12h` 封顶 | `detector.py:335-337` |
| 弃权门槛 | `recent_total_mats < 6` | `detector.py:485` |
| 最小提及 | `raw_mentions < 2` | `detector.py:575` |
| 独立信源门槛 | `min_independent_sources = 2` | `detector.py:322` |
| 机构熵门槛 | `pub_entropy < 0.45` | `detector.py:587` |
| 基线最小样本 | `baseline_total_mats >= 10` 否则 `b_rate=0` | `detector.py:611` |
| Laplace 平滑常数 | `0.8 / max(20, ...)` | `detector.py:613` |
| 常青剔除 | `b_mats >= 3 and growth_ratio < 1.25` | `detector.py:617` |
| 引语句子长度窗 | `24..360` 字符 | `detector.py:292` |
| 证据条目上限 | `>= 8` 停止；提示语句长度 `[:900]` 正文截断 | `detector.py:663,506` |
| 抑制样例上限 | `raw_mentions >= 3`、最多 8 条 | `detector.py:589` |
| 候选去重重合度 | `>= 0.70` | `detector.py:828` |
| 输出上限 | `limit=20` | `detector.py:324,833` |
| 朴素基线 | `rc < 4` 剔除；`top_n=10` | `detector.py:896,857` |
| 评分权重 | 0.17/0.20/0.10/0.15/0.10/0.10/0.08/0.10 | `scoring.py:138-147` |
| 置信度上限 | `0.15..0.88` | `scoring.py:172` |
| 新源占比折减 | `> 0.75` → `×0.72` / `×0.70` | `scoring.py:68-69,92-93` |
| 生命周期阈值 | `68.0` / `58.0` / `46.0`；`growth_ratio 1.5`；`ind 4/3/2` | `scoring.py:223-228` |
| 反例条款上限 | 每个 anchor `LIMIT 25`；`new_counter_items >= 6` 停止；`anchor_terms[:4]` 循环、`[:6]` 截断 | `falsifier.py:210,270,194,147` |
| 反例句长窗 | `25..380` 字符 | `falsifier.py:45` |

### 10.7 身份与文本规范化（`events/source_identity.py`）

| 常量 | 值 | 行 |
|---|---|---|
| DOI 正则 | `10.\d{4,9}/[-._;()/:A-Za-z0-9]+` | `:28` |
| arXiv 正则 | `\d{4}\.\d{4,5}(v\d+)?` | `:30` |
| DOI/arXiv 正文扫描窗 | `body[:450]` | `:163` |
| 电头剥离轮数 | `for _ in range(3)` | `:113` |
| 电头指纹长度 | `limit=350` | `:123,184` |
| 通稿指纹触发 | `(press and len>=40 and tris>=15) or (len>=60 and tris>=28)` | `:192-194` |
| 指纹截断 | `sha1(...)[:24]` | `:195` |
| 标题指纹 | `title[:120] + "|" + lead[:400]`，`sha1[:24]` | `:130-131` |
| URL 指纹 | `sha1(path)[:16]` | `:200` |
| 通用子域集合 | 16 个（`www,m,mobile,amp,news,press,media,blog,blogs,ir,investor,investors,docs,en,zh,cn`） | `:76-79` |
| 两段后缀集合 | 41 个 | `:62-75` |
| 字符串列宽 | `source_identity String(64)`、`pub_id String(16)`、`signal_id String(28)`、`concept_key String(180)` | `models.py:226,34`；`signal_models.py:38-39` |

### 10.8 其它规模相关

- `fts_service.sync_pending(limit=800)`（`runner.py:191`；默认 500 `fts_service.py:53`）。
- `events/cluster.py:28` `MIN_BODY_CHARS = 400`；`:29` `ELIGIBLE_TIERS = ("S","A","B","C")` —— 只有这四档价值等级的文章才进聚类，D/U 档永不建事件。
- `events/cluster.py:593` `matching.recall_candidates(..., limit=20)`；`:597` 审计保留 `cands[:12]`；`matching.py:552-617` 召回上限。
- `analysis/pipeline.py:644` `auto_run(limit_l2=6, limit_l3=3)` 默认值（被 `governor.adaptive_plan` 覆盖）。
- `research/sources.py:97` `LIMIT ?` 为 `limit*3`（默认 60 行）；`:502` `LIMIT %d`（默认 50）；`:508` 每候选渠道 `LIMIT 8`。
- `research/sources.py:621-635` 每候选最多 1 个 endpoint 被接入；`:638-655` 每 endpoint 1 行订阅（`Subscription.ep_id` 唯一，`models.py:170`）。

---

## 11. 未确认 / 需要连库或运行验证的项

1. 运行库 `workbench.db` 中各数字（`weak_signals` 15 条、`independent_source_count` 分布、最低熵 0.4506、`1,410` 个事件回填率 100%、`2,544/2,571` 篇文章有 identity）—— 本报告只核对"代码能否产生这些数"，**未连库复核**（`未复核`）。
2. `06:66` "45% 折减" 的出处 —— 代码中找不到该数值（`未确认`）。
3. `Scheduler.pause()` 在进程重启后是否被误判为"运行中" —— 需运行两进程验证（代码上是内存 flag，`runner.py:31-32,389-396`，据此判断为会丢失，但未实测）。
4. 语义召回/embedding 在 200 源规模下的内存与耗时 —— 不在本层（`events/embedding.py`），未审计。
5. `PublisherAlias` 表是否有历史数据可用于组织归并 —— 未连库，`未确认`。

---

## 证据索引

### backend/app/scheduler/runner.py

| 行 | 内容 |
|---|---|
| 2 | `runner.py —— 调度器（APScheduler）` |
| 22-24 | `BackgroundScheduler` / `CronTrigger` / `IntervalTrigger` 导入 |
| 28 | `LOCK_FILE = settings.data_dir / "scheduler.lock"` |
| 36-65 | `_pid_alive()`：Windows `OpenProcess(0x1000)` + `GetExitCodeProcess` + `STILL_ACTIVE=259`；异常时 `return bool(pid)` |
| 68-84 | `acquire_lock()`：读锁文件 pid → 存活则不接管；写 `{"pid","started_at","port"}` |
| 87-92 | `release_lock()`：仅 owner 删除 |
| 95-108 | `_job_collect()`：`due = due_subscriptions()`，`limit = 12`，`run_many(due[:12])` |
| 123-129 | `_ai_interval()`：`max(2, schedule_minutes)`，默认 10 |
| 151-156 | `remaining_credits < 1.0` → `skipped: "BUDGET_LOW"` |
| 157-162 | `event_cluster_batch=8`；`l2_queue>300` → `batch*0.5` |
| 178-180 | `event_facts_batch=4`、`event_facts_budget=3.0`、`min_importance=25.0` |
| 191 | `fts_service.sync_pending(limit=800)` |
| 248 | `consume_queue(max_tasks=research_batch=2)` |
| 251 | `log.exception(...)` —— **`log` 未定义** |
| 263-264 | `schedule_watched(days=watch_days=1, limit=watch_batch=2)` |
| 267 | `log.exception(...)` —— `log` 未定义 |
| 279 | `verify_pending(limit=verify_batch=3)` |
| 282 | `log.exception(...)` —— `log` 未定义 |
| 294 | `scan_and_persist(discovery_mode="LIVE", verify_counter=True, limit=20)` |
| 300 | `log.exception(...)` —— `log` 未定义 |
| 307-313 | `_cfg_int()`：DB > env > default |
| 328-330 | `BackgroundScheduler(timezone="Asia/Shanghai", job_defaults{coalesce, max_instances=1, misfire_grace_time=120})`；`every = interval_minutes or 5` |
| 331-359 | 11 个 job 的完整 plan（含全部间隔） |
| 360-362 | `add_job(..., max_instances=1, coalesce=True, misfire_grace_time=300)` |
| 375-396 | `stop()` / `pause()` / `resume()`：内存 flag，不持久化 |

### backend/app/services/collector_runner.py

| 行 | 内容 |
|---|---|
| 41 | `WRITE_LOCK = threading.RLock()` |
| 69-81 | `_record_state()`：成功清零 / 失败 +1，写 `EndpointStatusHistory` |
| 84-91 | `_maybe_autopause()`：`max_consecutive_failures`（默认 5）→ `sub.enabled = False` |
| 94-117 | `_prepare_item()`：feed 全文优先 → `fetcher().get()` → summary |
| 120-126 | `body_budget = max_body_fetch_per_run`（默认 8） |
| 187-192 | 每抓一次正文 `budget -= 1` |
| 238-247 | `find_exact()` + `content_hash` 双重去重 |
| 248-265 | `Article(...)` 构造 —— **未设置 `source_identity`** |
| 276-285 | `find_near_duplicate`（同 pub）/ `find_related_group`（跨 pub） |
| 341-356 | `run_many`：`conc = max_concurrency or settings.max_concurrency`；ThreadPool |
| 359-376 | `due_subscriptions()`：仅 `enabled`，`max(5, frequency or 360)`，`return sorted(ids)` |

### backend/app/collectors/http.py

| 行 | 内容 |
|---|---|
| 59-78 | `_is_blocked_host()`（私有/环回/链路本地/保留地址） |
| 81-87 | `validate_url()` |
| 98-107 | `Fetcher.__init__`：`timeout=settings.http_timeout`，UA/ACCEPT 头 |
| 112-118 | `_throttle()`：`per_domain_interval_sec`（1.5）先 sleep 后记账，无锁 |
| 120-158 | `get()`：条件请求、`range(6)` 逐跳 SSRF、流式大小上限 |
| 161-168 | `_shared` 进程级单例 |

### backend/app/research/budget.py

| 行 | 内容 |
|---|---|
| 4-14 | 6 条不变量声明 |
| 25-29 | `_lock`、`_reserved`、`_settled_rids`、`_active_rids` |
| 32-37 | `BudgetExceeded` |
| 60-85 | `budget_ledger` DDL + 在线补列 |
| 108-112 | `remaining()` |
| 115-172 | `reserve()`：持锁 check+写 `settled=0` 行；AI 叠加 governor |
| 132-140 | `kind == "AI"` → `governor.daily_credit_remaining()` |
| 142-156 | 拒单也写台账（`ok=0`） |
| 175-281 | `settle()`：幂等 / `BEGIN IMMEDIATE` / 累加 `actual_cost` / `overrun` |
| 187-205 | `reservation_id` 幂等（`noop=True`） |
| 220-230 | 超支保护 `overrun(+x)`，`released=0.0` |
| 284-312 | `release_all(settle_abandoned=)` |
| 315-356 | `reconcile_unsettled()` |
| 359-407 | `summarise()`：`CONFIRMED` / `PARTIAL_UNCONFIRMED` |

### backend/app/research/tasks.py

| 行 | 内容 |
|---|---|
| 24-39 | 8 状态 + `TRANSITIONS` 白名单 |
| 146-165 | `checkpoint()`：非 RUNNING/PENDING → `TaskStopped` |
| 169-180 | `claim_next()`：6 次重试，`sleep(0.25*(n+1))` |
| 183-213 | `_claim_once()`：`BEGIN IMMEDIATE`，`ORDER BY priority ASC, created_at ASC`；形参 `max_priority` **未使用** |
| 216-227 | `heartbeat()` |
| 230-256 | `release_stale(max_minutes=15)`；`attempts>=3` → `FAILED` |
| 259-286 | `recover_after_restart()`（**未接入 app 启动**） |
| 318-407 | `consume_queue(max_tasks)`；`BudgetExceeded` → `BUDGET_EXHAUSTED` |
| 411-442 | `schedule_watched`：`LIMIT 50` 事件，`limit` 建任务 |

### backend/app/research/loop.py

| 行 | 内容 |
|---|---|
| 26-30 | `MODE_LIMITS`（rounds/queries/pages/budget） |
| 248-251 | `remaining <= 0.05` → `BUDGET_EXHAUSTED` |
| 379-402 | `est_s = 0.01`；`settle(actual=0.0, confirmed=False, "无公示定价按0计")` |

### backend/app/research/sources.py

| 行 | 内容 |
|---|---|
| 7 | 注释"同一机构的多个 URL 不算多个机构（按域名归一）" |
| 34-36 | `_NOT_SOURCE` 排除清单 |
| 61-63 | `COMMON_FEED_PATHS`（10 个） |
| 65-66 | `_RESTRICTED_STATUS`（含 `429: "限流"`） |
| 69-70 | `_cid(domain)` |
| 80-86 | `_org_name(host)`：从域名推机构名 |
| 89-130 | `discover_from_results()`：按 domain `seen` 去重；L1/L2 分档（`:120`） |
| 251-285 | `probe_url()` / `_probe_many(workers=6)` |
| 288-435 | `verify_candidate()`：主页→入口抽取→`max_probes=8`→`channels[:14]` |
| 414-424 | 幂等：先删旧渠道行 |
| 517-518 | `_sid(prefix, *parts)` = `prefix + sha1(parts)[:10]` |
| 521-683 | `onboard_candidate()` |
| 557 | `pid = (pub_id or _sid("P", dom or pubname))[:16]` ← **按域名建 pub_id** |
| 558-559 | `ch_id` / `ep_id` 由 `pub_id`+`feed_url` 派生 |
| 562-573 | 复用已有 `(url, kind='rss')` endpoint 的真实 `pub_id` |
| 578-590 | 新建 `Publisher(... tier_top=tier, score=90.0 if L1 else 70.0 ...)` |
| 638-655 | 建 `Subscription(frequency_minutes, priority, collector="rss", config={"max_items":60})` |
| 707-756 | `quality_snapshot()`：`dynamic_score = 0.5*hi + 0.3*extract + 0.2*min(1,events/5) - 0.3*dup` |
| 739-741 | 建议值含 `"可能已停止维护"`（仅报表） |
| 759-781 | `verify_pending(limit=3)`：`ORDER BY CASE source_tier WHEN 'L1' THEN 0 ELSE 1 END, quality_score DESC`（`:763-767`） |

### backend/app/research/ingest.py

| 行 | 内容 |
|---|---|
| 24-35 | `canonicalize()`：去 `utm_/gclid/fbclid/ref=/spm=`、去尾斜杠、统一 scheme |
| 133-134 | `len(body) < 200` → `BODY_TOO_SHORT` |
| 163-167 | 无发布时间 → `UNKNOWN_DATE` + `precision=UNKNOWN` |
| 176-183 | 缺失身份时调 `si.compute_identity()` |
| 186-208 | `Article(pub_id=None, ch_id=None, ep_id=None, ..., source_identity=...)` |
| 272-297 | `link_to_event()`：写 `EventArticle` → `recompute_event_stats` → `compute_event_counts` |

### backend/app/research/quality.py

| 行 | 内容 |
|---|---|
| 19-23 | `OFFICIAL_TLD` 列表 |
| 26-42 | `OFFICIAL_HOSTS` 名单 |
| 45-49 | `FARM_PATTERNS` |
| 50-54 | `SPAM_HOSTS` |
| 71-97 | `_phase1_domains()`：`WHERE tier_top='L1'`，进程级缓存无失效 |
| 108-121 | `is_official()`：TLD → HOSTS → phase1 |
| 128-133 | `_token_in_hay()` 词边界校验 |
| 161-238 | `score_result()`：起始 0.45；official `+0.22/+0.08`（`:204-206`）；known_domain `-0.12`（`:207-209`）；ACCEPT 门 `score>=0.45 and rel>=0.20`（`:228`） |
| 241-263 | `query_tokens()` 上限 14 |

### backend/app/events/source_identity.py

| 行 | 内容 |
|---|---|
| 4-14 | 三项能力声明（identity / 独立性二分图 / 四维计数） |
| 28-36 | `_DOI_RE` / `_ZENODO_REC_RE` / `_ARXIV_RE` / `_ISSN_RE` / `_PRESS_HINTS` |
| 39-60 | 英/中电头剥离正则 |
| 62-79 | `_TWO_PART_SUFFIXES` / `_GENERIC_SUBDOMAINS` |
| 82-101 | `root_domain_of()` |
| 104-108 | `_norm_title()` |
| 111-120 | `_strip_datelines()`：3 轮 |
| 123-126 | `_normalized_lead_chars(limit=350)` |
| 129-131 | `_fingerprint()` |
| 134-203 | `compute_identity()`：DOI→ARXIV→meta→正文前 450→REPRINT→URL→TITLE→UNKNOWN |
| 192-196 | REPRINT 触发条件与 `PRESS_RELEASE`/`REPRINT` 分型 |
| 206-217 | `material_key_of()`（内存内惰性计算，不落库） |
| 220-230 | `publisher_key_of()`：`PUB:` → `DOM:` → `NAME:` → `AID:` |
| 233-260 | `_max_bipartite_matching()`（匈牙利 DFS） |
| 263-288 | `count_independent_sources_for_articles()` |
| 291-391 | `compute_event_counts()`：四维计数 + `persist` 回写 + 顺手补 `source_identity`（`:349-358`） |
| 362-372 | `verified_materials` 判定（`quote_verified` 或 S/A/L1/PRIMARY 主张） |
| 394-409 | `assign_identity()` |
| 412-429 | `backfill()`（`assign_identity` 的唯一调用者） |

### backend/app/signals/detector.py

| 行 | 内容 |
|---|---|
| 4-19 | 七重去偏置护盾声明 |
| 37-63 | `GENERIC_CONCEPT_STOPWORDS`（约 130 项） |
| 66-210 | `STRUCTURAL_SIGNAL_PROBES`（11 个跨域探针） |
| 247-271 | `_is_specific_concept()` 具体性判定 |
| 274-283 | `_shannon_entropy()`（自然对数） |
| 286-312 | `_extract_verified_quote()` |
| 315-325 | `detect_candidates()` 签名（含 `min_independent_sources=2`） |
| 341-342 | 窗口计算 |
| 359-371 | **全表扫描** `FROM articles a LEFT JOIN publisher ...`（无时间 WHERE） |
| 434-441 | G1/G2 门禁 |
| 443-474 | G3/G4/G5/G6 时间门禁 |
| 462-465 | `rec["mat_key"] = source_identity or f"AID:{aid}"`；`rec["pub_key"] = pub_id or pub_name or PUB:aid` |
| 476-483 | `recent_total_mats` / `baseline_total_mats` / `baseline_pubs` |
| 485-496 | G7 弃权（`< 6`） |
| 575-576 | G8 `raw_mentions < 2` |
| 579-582 | `ind_sources` / `distinct_mats` / `reprint_filtered` |
| 583-587 | `pub_Counter` / `pub_entropy` / **G9+G10 门禁** |
| 588-604 | 抑制样例生成（`>=3` 篇且最多 8 条） |
| 610-618 | `r_rate` / `b_rate` / `growth_ratio` / 常青剔除 |
| 621-622 | `new_pub_share` |
| 625-630 | `l1_l2_ratio` / `inst_types` / `dom_Counter` |
| 643-670 | 证据挑选与 G14（`verified_quotes == 0` → continue） |
| 672-673 | `span_days` |
| 680-697 | `scoring.compute_scores(...)` 实参 |
| 756-763 | `decide_lifecycle_state(...)` |
| 765-766 | `signal_id = "WS" + sha1(ckey|mode)[:16]` |
| 797-810 | `debiasing_check` 落库内容 |
| 820-834 | 去重（`>=0.70`）与 `limit` |
| 836-847 | 返回（含 `abstained` / `telemetry`） |
| 852-912 | `naive_keyword_baseline()`（对照组） |

### backend/app/signals/scoring.py

| 行 | 内容 |
|---|---|
| 19-29 | `SIGNAL_STATES` 实际枚举 |
| 36-56 | `compute_scores()` 签名 |
| 58 | `s_primary = 0.60*l1_l2 + 0.40*verified_quote` |
| 65-69 | `s_indep`；`new_pub_share>0.75 → ×0.72` |
| 78-79 | `s_low_noise = 1 - 0.75*reprint_ratio - 0.25*max(0,1-l1_l2)` |
| 86-94 | `s_novelty`；`×0.70` 折减 |
| 98-100 | `s_cross` |
| 104-107 | `s_action` |
| 116-118 | `s_momentum` |
| 122-136 | `s_resilience`（`falsifies>=2 → 0.08`） |
| 138-147 | 8 维权重 |
| 159-164 | 反例整体乘数 `0.38` / `0.62`；`score_total = weighted*100` |
| 167-172 | `sample_cap` / `confidence` |
| 200-229 | `decide_lifecycle_state()` 全部阈值 |

### backend/app/signals/falsifier.py

| 行 | 内容 |
|---|---|
| 25-37 | `_COUNTER_CUES_RE` / `_STRONG_FALSIFY_RE` |
| 41-58 | `_extract_counter_quote()`：`25..380` 字符句 |
| 153-182 | 检查关联事件的 `DISPUTED/RETRACTED/CORRECTED` 主张 |
| 194-213 | 每个 anchor `LIKE` 检索 `LIMIT 25` |
| 237-245 | `is_external_to_support` → `eff_impact` / `ctype` |
| 270-271 | `new_counter_items >= 6` 停止 |
| 331-337 | `weak_ind` / `fals_ind`（**再次经二分图**）+ `non_art_*` |
| 370-379 | 重算状态 |

### backend/app/signals/service.py

| 行 | 内容 |
|---|---|
| 26-37 | `scan_and_persist()` 签名（`min_independent_sources=2`） |
| 54-165 | 按 `(concept_key, discovery_mode)` upsert |
| 214-217 | `verify_counter` 逐条同步执行 falsifier |
| 336-337 | 空池自动 bootstrap |

### backend/app/events/cluster.py

| 行 | 内容 |
|---|---|
| 28-29 | `MIN_BODY_CHARS = 400` / `ELIGIBLE_TIERS` |
| 95 | 索引取 `a.source_identity` |
| 463-512 | `recompute_event_stats()`：调 `compute_event_counts` 后写四维与重要性 |
| 496-498 | `evidence_bonus = min(8.0, 2.5*(ind-1))`；`update_bonus = min(6.0, 1.5*material)` |
| 516-543 | `refresh_lifecycle()`：`ind >= 2` → `DEVELOPING` |
| 593 | `recall_candidates(limit=20)` |
| 804-846 | `cluster_batch(limit=50)`，逐篇串行 |

### backend/app/events/matching.py

| 行 | 内容 |
|---|---|
| 25-31 | `AUTO_SAME=0.74` / `JUDGE_LOW=0.42` / `ECHO_TITLE=0.90` / `BOUNDARY_CAP` |
| 294-343 | `score_pair()` 加权（`W_TITLE` 等） |
| 353 | `same_pub`（按 `norm_text(publisher)` 比对） |
| 358-373 | `identity_match`：DOI/ARXIV → `0.94 SAME_EVENT`；`PRESS_RELEASE/REPRINT` 且 `not same_pub` → `0.92 SAME_EVENT` |
| 379-397 | 硬负例边界（版本/周期/对象槽） |

### backend/app/events/dossier.py

| 行 | 内容 |
|---|---|
| 86-120 | `_effective_claim_info()`；`:115-116` `CORROBORATED` 必须 `ind_cnt >= 2` |
| 93 | `si.count_independent_sources_for_articles(sup_ids)` |
| 136-142 | `build_dossier()` 同步四维计数 |

### backend/app/models.py

| 行 | 内容 |
|---|---|
| 32-66 | `Publisher`（含 `domain`、`second_domains`、`tier_top`、`score`） |
| 103-139 | `Endpoint`（含 `consecutive_failures`、`last_run_at`、`etag`、`cursor`；`uq_endpoint_url_kind`） |
| 166-181 | `Subscription`（`frequency_minutes=360`、`priority=100`、`ep_id` 唯一） |
| 184-229 | `Article`（`pub_id` 可空、`source_identity`、`source_identity_kind`、`discovery_method`、`duplicate_of` 等） |
| 423-431 | `PublisherAlias`（**未被身份判定使用**） |

### backend/app/signal_models.py

| 行 | 内容 |
|---|---|
| 32-121 | `WeakSignal`：8 维分、`independent_source_count`、`publisher_entropy`、`debiasing_json`、`uq_weak_signal_concept_mode` |
| 124-152 | `SignalEvidenceLink`（`source_identity`、`char_start/char_end`、`uq_signal_article_role`） |
| 155-182 | `SignalCounterEvidence`（`impact` NONE/WEAKENS/FALSIFIES） |
| 185-198 | `SignalSnapshot` |
| 201-229 | `OpportunityHypothesisRow`（定性，禁 TAM/ROI） |

### backend/app/config.py

| 行 | 内容 |
|---|---|
| 64-71 | 采集参数（UA / 25s / 5MB / 1.5s / 4 / scheduler_enabled / block_private_networks） |
| 82-99 | AI 参数（token 80 万 / 2 USD / 500 credits / 6000 字符 / 6000 输出 / 90s / 2 次重试 / l2 12 / l3 6 / 10 分钟 / 队列 5000 / 熔断 6·15min / 30 天 / 0.3 预估） |
| 100-118 | v0.4/v0.4.1 调度参数（`event_cluster_batch=8`、`event_facts_batch=4`、`event_facts_budget=3.0`、各间隔、`verify_batch=3`、单价） |

### backend/app/analysis/governor.py / client.py

| 行 | 内容 |
|---|---|
| governor 103-148 | 熔断：`threshold` / `cooldown` / `breaker_level ≤ 4` / 指数退避 |
| governor 182-211 | `acquire_slot()`：在途预留 + 预算三合一，`_reserve_lock` 内 check-and-increment |
| governor 226-242 | `daily_credit_remaining()` |
| governor 246-296 | `adaptive_plan()`：按积压（>500 / >100）与健康度缩放 batch |
| client 158-172 | `_check_budget()`：token 与 credit 双上限 |
| client 177-187 | `expect=expected_credits_per_call` → `acquire_slot` |
| client 229-260 | usage 落账 `AiUsageLog` |

### docs

| 文件:行 | 内容 |
|---|---|
| `docs/v0.5/04_WEAK_SIGNAL_SYSTEM_DESIGN.md:9` | 把 `source_identity` 二分图列为可信底座 |
| `:12` | 铁律 1："`independent_source_count < 2` 一律禁止立项" |
| `:13-14` | 时间门禁与主动搜索回声隔离 |
| `:15` | 引文逐字核验硬门槛 |
| `:38-44` | 七重护盾（含 `entropy >= 0.45`、常青 `<1.25x`、弃权 `<6`） |
| `:41` | "最高 45% 的新奇度折减"（**代码为 30%/28%，`未确认`**） |
| `:48` | 8 维权重 22/16/14/14/10/8/8/8（**与 `scoring.py:138-147` 不符**） |
| `:49` | 状态链 `CANDIDATE→NEEDS_VERIFICATION→...`（**与 `scoring.py:19-29` 不符**） |
| `:57` | 语料说明：2,538 篇，2026-11-27..28 采集 |
| `:65-69` | W1..W4 回放表（屏蔽 1,130/980/839/650 篇，引文 31/31） |
| `:97` | "已注册第 11 个定时任务 `weak_signals`（每 180 分钟）" |
| `docs/v0.5/05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md:21` | `publishers = 1,171`、`subscriptions = 75` |
| `:22` | 注册 11 个定时任务 + `budget.reconcile_unsettled()` 0 泄漏 |
| `:25` | `unsettled_calls=0`、`has_unconfirmed_cost=true`、`PARTIAL_UNCONFIRMED` |
| `:26` | 15 条 LIVE 信号、伪造 TAM/ROI = 0 |
| `docs/v0.5/06_INDEPENDENT_AUDIT_REPORT.md:16` | 15 条信号 100% 满足 `ind>=2` 且 `entropy>=0.45`（最低 0.4506）—— `未复核（需连库）` |
| `:52` | 称 `ensure_article_identity()` 存在于下游（**全仓无此函数**）；称该 NULL"不会造成任何独立信源虚增" |
| `:60` | "同 DOI、同 arXiv、同通稿折叠为单一材料" |
| `:62` | 在库 `independent_source_count < 2 or entropy < 0.45` 违规 0 条 |
| `:64-66` | 267 篇 EVENT_SEARCH / 88 篇无日期 / 112 篇 BACKFILL / 113 组单源抑制 |
| `:76-78` | 引文偏移 31/31、42/42、19/19 |
| `:126` | 把 P3-1..P3-5 定性为非阻断 P3 |
| `:130` | P3-1 称"后端实际状态码为 `CANDIDATE` 与 `NEEDS_VERIFICATION`"（**与代码相反**） |
| `docs/v0.4/09_EVIDENCE_VERIFICATION.md:7-9` | 证据判断 6+ 维度（含 `is_independent`） |
| `:20` | "`CORROBORATED` 必须来自 **≥2 个不同原始材料**（同机构两篇不算）" |
| `:22-23` | "没找到反证 ≠ 已证明"；生产库 `CORROBORATED` 0 条 |

### 其它

| 位置 | 内容 |
|---|---|
| `backend/app/main.py:71-78` | 启动只做 `create_all` / `ensure_defaults` / `start_scheduler`（**无 `recover_after_restart`**） |
| `backend/app/internal/schema.py:37-39` | `collection` 默认：`max_concurrency=4`、`per_domain_interval_sec=1.5`、`default_frequency_minutes=360`、`retry_backoff_seconds=60`（**死配置**）、`max_consecutive_failures=5` |
| `backend/app/api/workspace.py:212-229` | 手工采集：`due` 分支 `[:limit]`；非 due 分支 `order_by(Subscription.priority)` |
| `backend/app/research/pipeline.py:968-975` | 主张 `independent_support_count >= 2` → `CORROBORATED` |
| `backend/app/research/pipeline.py:488` | `reserve(task_id, 0.0, "FETCH")` —— HTTP 不计费 |
| `backend/app/research_models.py:75-76` | `budget_limit=5.0`、`actual_cost` |
| `backend/app/processing/dedup.py:25-27,66,89` | 去重阈值与扫描上限 |
| `backend/app/research/quote_verifier.py:7,99-121,410-417,551-558` | 引文偏移红线 / 数字锚定 / 跨语言硬锚定 |
