# 01 基线与前置稳定性修复（v0.3 Stage 0）

## 1. 开发前用真实数据库重新核对（不沿用 v0.2.3 报告数字）

| 指标 | v0.2.3 报告 | v0.3 开工实测 | 差异原因 |
|---|---|---|---|
| 文章总数 | 1 704 | **1 732** | 期间调度器又采集了 28 篇 |
| 有 AI 结论 | 592 | **602** | 调度器每 10 分钟自动补跑 |
| L3 深度结论 | 220 | **225** | 同上 |
| 回归测试 | 57 | 57（本次新增后 **82**） | 本次新增 25 项 |

基线备份：`data/runtime/backups/workbench_20261128_132644.db`（36.8 MB），迁移前自动备份可用。

## 2. 任务书 4.1：调度吞吐参数化 + 动态调节

**问题**：`auto_run(limit_l2=6, limit_l3=3)` 写死在调度器里，间隔 15 分钟写死。
按此速度，900+ 待分析文章需要 37 小时以上，且不随积压/健康度/预算变化。

**修复**（全部可配置，`.env` 或设置表均可覆盖）：

| 参数 | 环境变量 | 默认 | 说明 |
|---|---|---|---|
| L2 批次 | `IW_AI_L2_BATCH` | 12 | 每轮基础分析上限 |
| L3 批次 | `IW_AI_L3_BATCH` | 6 | 每轮深度分析上限 |
| 调度间隔 | `IW_AI_SCHEDULE_MINUTES` | 10 | 分钟 |
| 最大并发 | `IW_AI_MAX_CONCURRENCY` | 4 | 不盲目加大 |
| 队列积压阈值 | `IW_AI_MAX_QUEUE` | 5000 | 超过视为 OVERLOADED |
| 每日 credits | `IW_AI_DAILY_CREDIT_LIMIT` | 1500 | 真实扣费口径 |
| 失败重试 | `IW_AI_RETRIES` | 2 | 客户端重试次数 |
| 熔断阈值 | `IW_AI_BREAKER_THRESHOLD` | 6 | 连续失败次数 |
| 熔断冷却 | `IW_AI_BREAKER_COOLDOWN_MINUTES` | 15 | 指数退避基数 |

**动态调节**（`governor.adaptive_plan`）：

```
scale = 1.0（健康）/ 0.4（降级）
       × 2.0（积压 > 500）/ 1.5（积压 > 100）
l2 = min(l2_max, round(l2_max × scale), 可负担次数)
l3 = min(l3_max, round(l3_max × scale), 可负担次数 // 2)
预算不足 → 按比例收缩，且优先保 L2；只够 1 次时不做 L3
并发      = max_concurrency（降级时减半）
```

实测（`tests/test_events_v030.py::test_adaptive_plan_scales_with_backlog`）：
积压 600 时批次大于积压 5 时；预算 0.2 credits 时 `l3=0`；批次之和不超过可负担次数。

## 3. 任务书 4.2：停滞检测的不可达分支（真 bug）

```python
# v0.2.3 的错误写法
if not l2_ids and not l3_ids:
    report["stop_reason"] = "queue_empty"
    break                                    # ← 先无条件 break
if not l2_ids and not l3_ids and count_queue() > 0:
    report["stalls"].append(...)             # ← 永远不可达
```

后果：**队列非空却取不到作业**（排序/缓存/补采保护/僵死 RUNNING 挡住）会被误报成"队列已空"，
停滞检测形同虚设 —— 这正是任务书点名要求检查的问题。

修复：抽出纯函数，先判 backlog 再决定：

```python
def stall_decision(picked: int, backlog: int) -> tuple[str | None, str]:
    if picked > 0: return None, ""
    if backlog > 0: return "STALL", "队列非空（N 条）但本轮取不到作业：…"
    return "queue_empty", "队列已空"
```

回归测试：`test_stall_decision_reachable`（断言 `stall_decision(0,120)` 必须返回 `STALL`）。

## 4. 任务书 4.3：预算控制

| 问题 | 修复 | 验证 |
|---|---|---|
| 重试费用重复记账 | 一次尝试一条账（v0.2.3 已修，本轮回归固化） | `test_one_log_per_attempt_no_double_count`（v0.2.3 套件） |
| 并发请求缺少预算预留 | `governor.acquire_slot()`：`已花费 + 在途预留 + 本次预估 > 上限` 即拒绝；结束后 `release_slot()` | `test_governor_budget_reservation_blocks_concurrent_overrun` |
| 失败请求消耗统计 | 全部调用（含失败）计入 credits，并单列 `failed_credits_today` | v0.2.3 已修 + 本轮状态接口透出 |
| 实际 vs 预估差异 | 预留按 `expected_credits_per_call`，落账用真实 `usage.credit`；预留只影响准入，不影响记账 | 同上 |
| 预算不足时优先高价值 | `adaptive_plan` 收缩批次且优先保 L2；`queue_drain --reserve-credits` 预留额度；`page_priority` 排序保证关注/近期优先 | `test_adaptive_plan_scales_with_backlog` |

**没有为了测试绕过预算**：本轮所有真实运行都在 1 500 credits 日预算内（明细见 `13_COST_AND_PERFORMANCE.md`）。

## 5. 任务书 4.4：历史补采窗口

原来 `pipeline.BACKFILL_DAYS = 30` 是模块常量，没有接配置。
现在 `pipeline.backfill_days()` 读 `ai.backfill_days`（`.env: IW_AI_BACKFILL_DAYS`），
默认 30 天，状态接口透出 `queue.backfill_days_guard`。
回归测试：`test_backfill_days_is_configurable`（改为 7 → 函数返回 7）。

## 6. 任务书 4.5：模型服务熔断

新增 `backend/app/analysis/governor.py` + `ai_service_state` 表：

| 能力 | 实现 |
|---|---|
| 连续失败检测 | `record_result(ok=False)` 累计 `consecutive_failures` |
| 自动暂停 | 达到 `breaker_threshold` → `paused_until = now + cooldown × 2^(level-1)`（指数退避，level ≤ 4） |
| 冷却时间 | `breaker_cooldown_minutes`（默认 15，逐级翻倍） |
| 试探恢复 | 冷却期内每 3 分钟放行一次探测请求；成功则立即恢复（`probe_started_at`） |
| 手动恢复 | `POST /api/v1/events/system/resume`；暂停 `POST /api/v1/events/system/pause` |
| 失败原因统计 | 7 类：`NETWORK_TIMEOUT / AUTH / RATE_LIMIT / MODEL_UNAVAILABLE / PARSE_ERROR / BUDGET / OTHER`，分别计数（`err_*` 列） |
| 状态查询 | `GET /api/v1/events/system/health` |

回归测试：`test_governor_error_classification`（7 类映射）、
`test_governor_breaker_pause_and_resume`（连续 3 次失败暂停、恢复后清零）。

## 7. 前置修复完成后的口径

> 前置修复只做"让系统不卡、不超预算、能自愈"所必需的改动，没有顺带重构。
> 之后进入 v0.3 事件系统开发，不再单独做稳定性研究。
