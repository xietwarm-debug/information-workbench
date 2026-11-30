# v0.6.2 调度与预算修复复核（AUD-SCH-01 全链、AUD-SCH-02）

**一句话结论**：AUD-SCH-01 的"按 attempt 计账"在本地回环用例里已经成立（预算 1 + 两次 302 只发 1 次请求、`budget_used == stats["attempts"]` 逐档相等），AUD-SCH-02 的并发栅栏在"认领后、首个请求前暂停"的用例里做到外部请求 0，但 **50/100/200 负载实验被记录方自己标记为 `MEASURED_BUT_INCONCLUSIVE`**，吞吐与耗时数字不得作为发布结论。

关联 defect_id：**AUD-SCH-01**（全链：fetch 按 attempt 扣减 + 调度侧接线）、**AUD-SCH-02**（认领后暂停闸门）。

## 0. 数字来源

| 简称 | 完整路径 |
|---|---|
| 台账 | `docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json`（`AUD-SCH-01` 条目带 `partial_note`，`resolution_status=IN_PROGRESS`） |
| 片段·SCH-01 | `research/v0.6.2/register/AUD-SCH-01.partial.json`（自带 `budget_consistency_proof`、`load_test`） |
| 片段·SCH-02 | `research/v0.6.2/register/AUD-SCH-02.json`（自带 `concurrency_fence`） |
| `SCH-01.json` | `research/v0.6.2/records/sec_repro/AUD-SCH-01.partial.json`（脚本 `experiments/sec_repro.py`，本地回环 `/r1→/r2→/hop2`，`DailyRequestBudget(persist=False)`） |
| `adm_before` / `adm_after` | `research/v0.6.2/records/adm_repro/before.json` / `after.json` |
| `load_local.json` | `research/v0.6.2/records/adm_repro/load_local.json`（脚本 `experiments/load_local.py`，纯 127.0.0.1 假源） |
| 审计原文 | `E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\{05_ADMISSION_AND_SCHEDULER_AUDIT.md,10_DEFECT_REGISTER.json}` |

## 1. 计账规则：1 次真实尝试 = 1 次扣减

审计原文（摘要，`05_ADMISSION_AND_SCHEDULER_AUDIT.md`）："**AUD-SCH-01 P1**：3 次 HTTP 只记 1 次 daily，详情有单独 6 次配额而不扣 ctx.budget；所有适配器预算统一约束主张不成立"；`10_DEFECT_REGISTER.json` 记 `fetch.py:863`，验收条件"预算 1 遇到 302 只能发 1 次；重试、robots、详情、JS 都需计账"。

**规则落到代码的四个位置**：

| 环节 | 位置 | 事实 |
|---|---|---|
| 扣账点 | `backend/app/registry/fetch.py:877 _charge_attempt()` | 在 `get()` 的 `while` 循环内、`netguard.scoped_headers()` 之后、真正 `c.stream(...)` 之前调用；`budget.take(1)` + `daily.take(1)`，任一层耗尽即 `_bump("budget_denied")` 并返回 `REQUEST_BUDGET`，**不发请求**（`:887-898`） |
| 重定向/重试 | `fetch.py:1027`（每跳）+ `:1111-1114`（重试 `continue`） | 每一跳都重新扣账，所以"预算 1 + 302"第 2 跳被拒 |
| 取消钩子 | `fetch.py:858 _check_cancel()`，在 `_charge_attempt` 头部调用（`:885`） | 返回 True → `error_type/reason_code=CANCELLED`，已发请求允许读完 |
| 单一预算对象 | `backend/app/scheduler/registry_runner.py:479` 建 `RequestBudget(max_requests=snap["request_budget_per_run"])`；`:527` 喂 `AdapterContext.budget`；`:396-401` 详情抓取器共用且 `max_detail_fetches=min(6, budget.remaining)`；`:507-517` robots 复查吃同一份预算；`:494-496` `default_client(budget=…, cancel_check=…)` | 分页 / 详情 / robots / 入口共享同一 `RequestBudget`，v0.6.1 那个独立的 `max_detail_fetches=6` 配额被消除 |

**before 数字**（`SCH-01.json#before`）：`client_accepts_budget_kwarg=false`、`configured_budget=1`、`real_requests_sent=3`、`daily_used=1`、`per_source_budget_used=0`（这三个值就是缺口）、`stats` 只有 `{requests,bytes,errors,retries,blocked}` 五个键（**没有** `attempts`）；`daily_per_attempt`：3 次真实请求 `daily_used=1`；`cancel_check`：`client_accepts_cancel_check=false`、`cancel_calls=0`、`real_requests_sent=3`。

**after 数字**（`SCH-01.json#after`）：

| 用例 | 真实请求 | 扣账 | 其它 |
|---|---|---|---|
| 预算 1 + 两次 302 | **1**（before 3） | `budget_used=1`、`stats.attempts=1`、`budget_denied=1` | `reason_code=REQUEST_BUDGET`、`ok=false` |
| 每日预算按 attempt | 3 | `daily_used=3`（before 1） | `stats.attempts=3`、`budget_denied=0` |
| 取消钩子 | **1**（before 3） | `stats.attempts=1` | `cancel_calls=2`、`reason_code=CANCELLED` |

**三层刹车与"别退回旧口径"**：`fetch.py:8-9` 的模块注释写明预算是三层——每源 `RequestBudget`（默认 3 次）→ 每源 `HttpClient` 次数统计 → `DailyRequestBudget`（全局每日，跨进程持久化在 `app_settings`）。另外 `fetch.py:900-905` 保留了一个**兼容入口** `_take_daily()`，注释里直接警告："新的取回路径必须用 `_charge_attempt()`，否则会重新落到审计 AUD-SCH-01 的'按 get 扣一次'旧口径"。这条注释本身是"防回归"的书面约束，不是运行时断言。

Lead 独立复现同向：`lead_105828.R1_redirect_auth.budget_used_for_3_requests=1` → `lead_121510` 为 `3`。

## 2. `budget_used == stats["attempts"]` 的实测一致数字

| 档位 | 数字 | 出处（文件 + 字段） |
|---|---|---|
| 50 源 | `sum_http_attempts=78`、`sum_budget_used=78`、`budget_consistent=true` | `load_local.json` 的 `results[0]`（该档 `sources=50`、`ran=26`） |
| 100 源 | `sum_http_attempts=97`、`sum_budget_used=97`、`budget_consistent=true` | `load_local.json` 的 `results[1]`（`sources=100`、`ran=33`） |
| 200 源 | `sum_http_attempts=156`、`sum_budget_used=156`、`budget_consistent=true` | `load_local.json` 的 `results[2]`（`sources=200`、`ran=54`） |
| 单源成功例 | `server_requests=1`、`budget_used=1`、`http_attempts=1`、`budget_left=2` | 片段·SCH-01 `budget_consistency_proof.case_success_budget_3` |
| 单源重定向例 | `server_requests=1`、`budget_used=1`、`http_attempts=1`、`budget_denied=1`、`budget_left=0` | 片段·SCH-01 `budget_consistency_proof.case_redirect_budget_1` |
| 详情共享例 | 第一次 `budget_used=1, attempts=1, server_requests=1`；第二次返回 `None`（`detail_denied=1`，未发请求） | 片段·SCH-01 `budget_consistency_proof.case_detail_shares_budget` |
| 测试断言 | `out["budget_used"] == out["http_attempts"]` | `backend/tests/test_v062_budget.py:114 / 125 / 158 / 189`（本轮**未复跑**） |

代码侧的等式来源：`registry_runner.py:552-554` 取 `used = budget.used`、`attempts = client.stats["attempts"]`，`:584` 输出 `"budget_consistent": bool(used == attempts)`；`fetch.py:1044` 在**真实发出**时 `_bump("attempts")`。

为什么这个等式需要"取同一个对象"才可信：`fetch.py:847 budget_ref` 属性的注释写明它是 `self.budget` 的"**只读别名**"，理由是"调度侧需要在同一个对象上核对 `stats["attempts"]` 与预算扣减次数……另存一份必然会漂移"。所以调度器拿的是同一个 `RequestBudget` 实例，不是副本——这也是"Σbudget_used == Σattempts"在三档负载里能逐档相等的机制前提。

**必须同时读的一句**：`load_local.json` 同一档里 `server_requests=26` 而 `sum_http_attempts=78`。所以"一致"指的是**预算扣减次数 == 客户端 attempts 计数**，不是"== 服务端命中次数"。这个差值正是下一节 `MEASURED_BUT_INCONCLUSIVE` 的来源。

## 3. 并发栅栏：认领之后、请求之前

**审计原文（摘要）**：`05_ADMISSION_AND_SCHEDULER_AUDIT.md`——"**AUD-SCH-02 P1**：认领后停用，`execute_source` 仍执行适配器。暂停语义无法保证'停止新的请求'"；验收条件"并发排队中暂停后一切新网络请求为 0，已在途请求允许结束并记录"。

**做法（不是"认领前暂停"）**：

| 层 | 位置 | 行为 |
|---|---|---|
| 认领发生在 tick 内部 | `registry_runner.py:692 health_service.claim_due(...)` → `:706 _one()` | 认领与执行在同一个 `run_due_sources` 里，因此"认领后暂停"是真实窗口 |
| 执行器调用前停用 | `registry_runner.py:710 admission.pause_state(sid)`，不允许则 `:712 _release_cancelled()` + 返回 `cancelled/released` | 断言外部请求数的位置在这里之前 |
| 执行器三段闸门 | `execute_source`：`:452`（读快照前）、`:462`（快照后、legacy 转发前）、`:467`（转发前） | 任一不过 → `_paused_outcome()`（零请求） |
| 每次真实请求前 | `:495 admission.cancel_check(source_id, on_cancel=_on_cancel)` → `fetch.py:885 _charge_attempt` 头部复查 | 在途请求允许读完，新请求不发 |

**结果**（`adm_after.paused_execution`）：`adapter_collect_calls=0`、`external_http_requests=0`（before 都是 1）、`http_attempts=0`、`budget_used=0`、`reason_code=PAUSED_AFTER_CLAIM`、`claim_state=released`、`released=true`、`client_stats={}`（before：`outcome.ok=true`）。

**认领释放与留痕**：`registry_runner.py:629 _release_cancelled()` = `health_service.release_claim([sid])` + `admission.record_pause_trace(..., reason_code=PAUSED_AFTER_CLAIM)`，`admission.py:542` 把 `source_status_history.reason_code` 写成 `PAUSED_CANCEL`，且**不记失败**（`:633-634`：用户停用不是对端故障，记失败会污染 `consecutive_failures` 触发退避）。tick 计数器 `registry_runner.py:741-743` 输出 `cancelled` / `released`。测试 `test_v062_budget.py:230-252` 断言 `claimed==1`、`cancelled==1`、`released==1`、`row.claimed_at is None`、存在 `PAUSED_CANCEL` 行。

**收尾路径**：正常完成走 `_finish()` 且 `advance=True` 才 `advance_next_run`，否则 `release_claim`；暂停收尾固定走 `release_claim` 且**不推进** `next_run_at`（`registry_runner.py:622-625`、`:723-726`），所以"暂停的源不会被记成跑过一轮"。

**一处口径差异（如实记）**：`adm_after.paused_execution.db_after` 是 `{"enabled": false, "claimed_at": "2026-11-30 03:18:45.001671"}`——这份记录里 `claimed_at` 仍非空，与上面测试断言的 `claimed_at is None` 不是同一时点的读数（`adm_repro` 取的是执行器返回后的快照，未在同一事务里复核 `claim_due` 的列）。本文不把两者当同一事实，也不据此宣布"认领一定被释放"；能确定的只有 `outcome.released=true` / `claim_state=released` 与 `_release_cancelled` 的调用路径。

## 4. 50/100/200 本地负载：`MEASURED_BUT_INCONCLUSIVE`

数据全部读自 `load_local.json`（`deviations`：关掉主机礼貌限速、每日预算用 `persist=False` 内存实例、用全新空库而不是 108MB 语料副本；`external_network` 号称 0）。

| 源数 | ticks | claimed | ran | ok | failed | 超时跳过 | 服务端命中 | Σattempts | Σbudget_used | 每源平均请求 | 总耗时 ms | 每源 ms | budget_denied |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 50 | 4 | 148 | 26 | 26 | 0 | 122 | 26 | 78 | 78 | 0.52 | 225234 | 4504.68 | 26 |
| 100 | 5 | 200 | 33 | 33 | 0 | 167 | 33 | 97 | 97 | 0.33 | 276952 | 2769.52 | 32 |
| 200 | 8 | 320 | 54 | 54 | 0 | 266 | 54 | 156 | 156 | 0.27 | 441734 | 2208.67 | 51 |

三档的 `cancelled` 都是 0，`unexpected_external_requests` 都是 0，`budget_consistent` 都是 `true`（同文件）。

实验参数（同文件逐档字段）：`tick_limit=40`、`concurrency=4`、`requests_per_source_budget=3`、`detail_attempts=0`；50 档跑了 4 个 tick（40/40/37/31 次认领），100 档 5 个 tick（40×5），200 档 8 个 tick（40×8 = 320 次认领）。也就是说"claimed 148/200/320"是**多 tick 累计**，不是单 tick 承载量；这组数只能说明"有限队列在被反复 tick 推进"，不能换算成单 tick 吞吐。

这套负载是在**被改造过的环境**里跑的，所以连"过程证据"的适用范围都要收窄：主机礼貌限速被关掉（否则同一 loopback 主机桶会把全部假源串行化，测出来的会是限速器）、每日预算换成 `persist=False` 的内存实例（否则每次请求都写一次 `app_settings`，SQLite 写竞争会盖住调度行为）、并且用的是全新空库而不是语料副本（语料库的 FTS 索引会让每次入库变成秒级写入）。三条都写在 `load_local.json.deviations` 里——换言之，它证明的是"预算与计数逻辑在压力下不崩"，不证明真实语料库下的采集吞吐。

**状态标注：`MEASURED_BUT_INCONCLUSIVE`**（片段·SCH-01 `load_test.status` 原文："MEASURED_BUT_INCONCLUSIVE (per-source attempt tracing not finished)"）。必须如实写清的两条：

1. **每个 tick 都撞 50s 硬截止**：逐 tick `elapsed_ms` 分别为 60671 / 51907 / 52139 / 60453（50 档）、51953…60609（100 档）、51828…60750（200 档），全部 ≥ `registry_tick_deadline_sec` 的默认 50 s（`registry_runner.py:668`），因此每档的 `skipped_deadline` 高达 122 / 167 / 266——这些源是"没被开始"而不是"失败"。
2. **每源 `budget_used=3` 而服务端只命中 1 次**：50 档 26 个执行源打满 78 次尝试却只有 26 次真实命中（100 档 97 vs 33；200 档 156 vs 54），配合 `requests_per_source_budget=3`、`detail_attempts=0`，说明存在"每源 3 次尝试、其中 2 次未真正到达服务端却已按 attempt 扣账"的可疑路径（片段 `load_test.analysis` 把它指向 ingest 详情抓取侧，并写明"未能在时限内定位"）。

因此：**吞吐（ran/ok）、超时跳过数与总耗时只能作为过程证据，不得作为发布结论**。本文不据此声称任何容量上限。

## 5. `default_client` 兼容别名：为什么保留

`registry_runner.py:262-279` 保留了 `default_client(...)` 这个名字，新实现是 `:251 _build_client(...)`。保留理由写在 `:265-272` 的 docstring 里，我照抄要点：v0.6.1 的 `execute_source` 用模块级 `default_client(...)` 取客户端，"已有测试与外部调用点通过 `monkeypatch.setattr(registry_runner, "default_client", ...)` 替换它来隔离网络。v0.6.2 引入预算/取消能力后改名 `_build_client` 会让这些调用点失效（实测 2 个 v0.6.1 回归测试因此报 AttributeError）"，末尾一句是"**不允许**把测试改成新名字来'绕过'"。

配套的两处兼容处理：

- `_client_stats()`（`:282-291`）：`monkeypatch` 可能把 `default_client` 换成裸 `object()`（没有 `.stats`），因此"读不到就当空"，不改变真实计数语义。
- `_AttemptBudgetClient`（`:67`）按 `inspect.signature` 探测 fetch 是否已有 `budget` / `cancel_check`（`:229-230`），并用 `_caller_pre_takes()`（`:233-248`）读 `adapters.base.fetch_once` 源码判断它是否仍 `ctx.budget.take(1)`（`:243`）；仍预扣时"只退一次"（`:195`、`:214-216`），保证 `budget.used` 恒等于真实请求数，而不是一次请求扣两次。

现有调用点：`execute_source` 在 `registry_runner.py:494` 调 `default_client(budget=…, cancel_check=…, daily=…, sleep=True)`。

## 6. 复现方法（before 是怎么取到的）

- 预算/取消类用例由 `research/v0.6.2/experiments/sec_repro.py` 产出，before 用 `IW_REPRO_BACKEND` 指向 `git archive e7a4ead` 解出的 backend 副本运行，after 用工作区代码运行，两个 label 写进同一份 `SCH-01.json`（台账 `AUD-SEC-01` 的 `reproduction_evidence[].how_before_was_recorded` 记录了同一套方法）。
- 准入/暂停类用例由 `research/v0.6.2/experiments/adm_repro.py` 产出，before 的 `--backend` 指向 `E:\Work\search\_adm_baseline_backend`（`adm_before.backend` 字段），after 指向 `E:\Work\search\iw-v062\backend`（`adm_after.backend`），两次都用同一个库副本 `data/runtime/v062_adm.db`。
- 负载表由 `research/v0.6.2/experiments/load_local.py` 产出，库是临时目录下的新建空库（`load_local.json.db`）。

我没有重跑这三份脚本，也没有重跑 `test_v062_admission.py` / `test_v062_budget.py`；本文所有数字都是**读 JSON 原文件**得到的，测试"24 passed"一类结论只出现在台账/片段的 `test_results` 字段里，本文按"台账记录"转述，未独立验证。

## 7. 本文与台账不一致之处（如实记录）

1. **`MEASURED_BUT_INCONCLUSIVE` 只存在于片段**：`load_test` 与 `budget_consistency_proof` 两个键只在 `research/v0.6.2/register/AUD-SCH-01.partial.json` 里，合并后的台账 `AUD-SCH-01` 条目**没有**这两个键（也没有 `concurrency_fence` 对应的 SCH-02 字段）。如果只读台账，会看不到"负载实验结论未完成"这条关键限制。
2. **状态口径**：台账把 `AUD-SCH-01` 记为 `IN_PROGRESS` + `partial_note`（"部分完成：本组负责的代码侧已修……整条缺陷待最终回归后重新定级"），`AUD-SCH-02` 记为 `IN_PROGRESS` 且 `reproduction_status=OPEN`；片段分别是 `FIXED_PARTIAL_PENDING_MERGE` / `FIXED_PENDING_VERIFY`。本文按台账口径表述。
3. **"每源约 8.5s"与实测不符**：片段 `load_test.analysis` 写"每个源约 8.5s"，而 `load_local.json` 实测 `elapsed_ms_per_source` 是 4504.68 / 2769.52 / 2208.67（三档）。该句应为更早一轮的估计值，引用时应以 `load_local.json` 为准。
4. **改造范围**：台账 `modified_files` 只列 `registry_runner.py` 与两个新增测试/脚本，但 after 效果依赖安全组的 `fetch.py` 按 attempt 扣减与 `netguard.read_bounded`（台账 `remaining_risks` 第 1 条已承认"fetch 侧的按 attempt 扣减与有界读取器由安全组提供"）。也就是说 AUD-SCH-01 的验收横跨两条 owner 的改动，单看 `registry_runner.py` 无法复现上表数字。

**本文不主张的结论**：不主张"每 tick 能清空 N 个到期源"、不主张"跨进程暂停即时生效"（跨进程最多滞后一个缓存 TTL，默认 ≤500ms；`admission.py:428` 读 `registry_pause_check_cache_ms`）、不主张"legacy 转发路径内部也能逐请求复查"（只在转发前检查一次，台账 remaining_risks 第 3 条）。
