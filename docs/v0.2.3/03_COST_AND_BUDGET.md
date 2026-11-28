# 03 成本、预算与记账口径（v0.2.3）

> 对应任务 4：**成本重复记账 / 失败调用费用遗漏 / 预算控制**。
> 这一版把"钱到底花在哪"算清楚了 —— 结论是 v0.2.2 至少漏记了 17% 的花费。

---

## 1. 三处记账缺陷与修法

### 1.1 一次调用记两条账（重复记账）

```python
# v0.2.2
_log(task, model, article_id, tin, tout, cost, latency, True, None, credits=credits, stage=stage)
try:
    parsed = json.loads(_extract_json(content))
except json.JSONDecodeError as e:
    _log(task, model, article_id, tin, tout, cost, latency, False, last_err,
         credits=credits, stage=stage)     # ← 同一次调用又记一遍
```

**修法**：先解析、后落账，一次尝试一条记录：

```python
parsed, parse_err = None, None
if not content.strip():
    parse_err = "空输出（finish_reason=%s, reasoning_tokens=%s）" % (...)
else:
    try: parsed = json.loads(_extract_json(content))
    except json.JSONDecodeError as e: parse_err = "输出不是合法 JSON（...）"
_log(..., ok=parsed is not None, error=parse_err, credits=credits, stage=stage)
```

**验证**：`test_one_log_per_attempt_no_double_count` —— 伪造"第 1 次返回截断 JSON、第 2 次成功"，
断言恰好 2 条账、credits 合计 0.6（0.3 × 2）、其中 1 条 ok。

### 1.2 失败调用的花费完全没进预算

```python
# v0.2.2
.where(L.called_at >= day_start, L.ok.is_(True))     # ← 只统计成功的
```

模型返回了内容但被截断/为空时，**反代照样扣 credit**（`usage.credit` 有值），
所以"只算 ok=True"会系统性低估花费。

**修法**：tokens / credits 统计全部调用，成功与失败分列：

```sql
SELECT SUM(tokens_in), SUM(tokens_out), SUM(cost_usd), SUM(credits), COUNT(*),
       SUM(CASE WHEN ok THEN 1 ELSE 0 END), SUM(CASE WHEN NOT ok THEN 1 ELSE 0 END),
       SUM(CASE WHEN NOT ok THEN credits ELSE 0 END)
FROM ai_usage_logs WHERE called_at >= :day_start
```

**实测影响（同一天、同一批调用）**：

| 口径 | credits | 说明 |
|---|---|---|
| 旧口径（只算 ok） | 137.4 | 漏掉失败调用的真实花费 |
| **新口径（全部）** | **183.2** | 增加 45.8 credits |
| 其中失败调用花费 | **40.11**（当次）→ 全天 67.67 | 175 次失败调用 |

也就是说 **17% 的真实花费在 v0.2.2 里是不可见的**，预算闸自然偏低。

**验证**：`test_failed_attempt_cost_is_counted`（写一条 ok=False 且 credits=0.5 的账，
断言 `credits` 与 `failed_credits` 都增加）。

### 1.3 预算闸只在入口检查一次

```python
# v0.2.2：只在函数入口查一次
tokens_today, cost_today, credits_today = _today_usage_full()
if credits_today >= cfg["daily_credit_limit"]: raise AiBudgetExceeded(...)
for attempt in range(cfg["retries"] + 3):
    ...  # 每次重试可能把 max_tokens 翻倍，累计可以打穿预算
```

**修法**：

```python
def _check_budget(extra_credits=0.0): ...      # 进入循环前 + 每次尝试前都调用
for attempt in ...:
    _check_budget(spent_credits)               # spent_credits 累计本次已花的 credits
```

**验证**：`test_budget_gate_blocks_before_call` —— 把当日 credits 设为 10 000（已超限），
断言抛 `AiBudgetExceeded` **且没有任何 HTTP 请求发出**。

### 1.4 附带修掉：`article_analysis` 的成本累加

```python
# v0.2.2
ex.tokens_in = (ex.tokens_in or 0) + r["tokens_in"]     # 每重跑一次就翻倍
```

**修法**：`_sync_analysis_cost_from_stages()` —— 以 `article_analysis_stage` 的 DONE 记录求和：

```python
rows = stage_rows(article_id, status="DONE")
ex.tokens_in  = sum(r.tokens_in  for r in rows)
ex.tokens_out = sum(r.tokens_out for r in rows)
ex.cost_usd   = round(sum(r.cost_usd for r in rows), 6)
```

## 2. 真实花费（本轮验收）

| 项目 | 数值 |
|---|---|
| 24h 调用总数 | 1 754（成功 1 579 / 失败 175） |
| 24h credits | **397.71** |
| 平均每次调用 | 0.2267 credits |
| 失败调用花费 | **67.67 credits（17.0%）** |
| L2 单篇 | ≈0.13–0.19 credits（0.19 是长文） |
| L3 单篇 | ≈0.34–0.50 credits |
| 两轮 drain 合计 | 178.38 credits / 736 作业（0.242 credits/作业） |
| 日预算 | 1 500 credits（`IW_AI_DAILY_CREDIT_LIMIT`） |
| 剩余 | **1 102 credits ≈ 4 861 次调用** |
| 24h 平均时延 | 7 856 ms |

按这个口径，**跑满 1 500 credits 大约能处理 6 000 次调用**（约 3 500 篇 L2 + 1 200 篇 L3）。

## 3. 预算策略（v0.2.3）

| 闸门 | 默认 | 行为 |
|---|---|---|
| `IW_AI_DAILY_CREDIT_LIMIT` | 1 500 | 真实扣费口径；达到即 `AiBudgetExceeded`，**不静默降级** |
| `IW_AI_DAILY_TOKEN_LIMIT` | 20 000 000 | token 上限（与 credits 双闸） |
| `IW_AI_DAILY_COST_LIMIT_USD` | 2.0 | 按 token 单价**估算**的美元，仅参考（与 credit 口径不同，已在文档注明） |
| `queue_drain --budget-credits` | 调用方指定 | 单次运行上限，取"本次"与"当日剩余"的较小值 |
| `queue_drain --reserve-credits` | 20 | 预留额度，避免一次把当日预算用干 |
| 连续失败熔断 | 8 | 连续 8 次失败即停止本次 drain，避免持续烧钱 |

## 4. 状态接口里的成本字段

`GET /api/v1/analysis/status` → `usage`：

```json
{"credits_today": 397.71, "credit_limit": 1500.0, "remaining_credits": 1102.29,
 "calls_today": 1754, "ok_calls_today": 1579, "failed_calls_today": 175,
 "failed_credits_today": 67.67, "success_rate_pct": 90.0,
 "avg_credits_per_call": 0.2267, "affordable_calls_left": 4861,
 "tokens_today": 2860000, "token_limit": 20000000}
```

前端「AI 运行状态」面板直接显示：今日 credits / 上限、剩余 credits、平均每调用、
还可处理多少次、失败调用次数与"失败已花费"。
