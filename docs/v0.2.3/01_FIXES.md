# 01 修复清单（v0.2.3 运行稳定性专项）

> 全部是**真实缺陷**，每条都给出"v0.2.2 怎么错的 / v0.2.3 怎么改的 / 怎么验证的"。

---

## 1. 队列饥饿（任务 1）— P0

### v0.2.2 的代码

```python
rows = s.execute(select(Article, ArticleAnalysisStage)...limit(limit * 8)).all()
for a, st in rows:
    if st is not None and st.status in ("DONE", "SKIPPED"):
        continue          # ← 在 Python 里丢
    out.append(a.article_id)
    if len(out) >= limit: break
```

排序是 `global_importance DESC`。一旦高重要性的文章**已经分析过**（这正是稳态运行的样子），
前 `limit*8` 行全是 DONE → 过滤后 `out` 为空 → **队列返回 0，但库里明明还有 800 多篇没分析**。
表现为"工作台不动了，重启也不动"。

### v0.2.3

条件全部下沉到 SQL：

```python
def _needs_work_cond(S, model, prompt_version, stage):
    cache_ok = and_(S.id.isnot(None), S.status == "DONE",
                    func.coalesce(S.content_hash, "") == func.coalesce(Article.content_hash, ""),
                    func.coalesce(S.prompt_version, "") == prompt_version,
                    func.coalesce(S.model, "") == model)
    return or_(S.id.is_(None), S.status.in_(("PENDING", "FAILED")),
               and_(S.status == "RUNNING", or_(S.updated_at.is_(None), S.updated_at < stale_cut)),
               and_(S.status == "DONE", ~cache_ok),
               and_(S.status == "SKIPPED", ~cache_ok), ...)
```

- `_base_queue_query()` 用 `LEFT JOIN stage` + 上述条件 + 优先级 `ORDER BY` + `LIMIT`；
- 新增 `count_queue(stage)`：`SELECT COUNT(*)` over the same subquery ——
  v0.2.2 的 `len(pick(1000))` 会被 1000 这个上限截断，状态页显示"1000"其实不准。

**验证**：`test_queue_not_starved_by_finished_rows`（30 条高优先级已完成 + 3 条待分析，
断言 3 条都能被取到）；实测 `l2_queue` 从"1000（假）"变成真实的 890。

## 2. 缓存失效不完整（任务 2）— P0

| 场景 | v0.2.2 | v0.2.3 |
|---|---|---|
| 正文更新 | DONE 记录里存的是**分析结束后**重新读取的哈希 → 若分析期间正文被更新，就会把新哈希写成"已分析"→ 永远不再分析 | RUNNING 时快照哈希，DONE 写回同一份；正文一变缓存即失效 |
| 换模型 | 比较 model → 失效，但队列被第 1 条问题挡住，实际不会重跑 | SQL 判定 + 队列可直接取到 → 真的会重跑 |
| 换提示词版本 | 同上 | 同上；`ai_benchmark`/`drain` 也按 `prompt_version` 判断是否已完成 |
| L3 因"层级不够"被 SKIPPED | 层级升到 S/A/B 后仍视为"已处理" | `and_(S.status == "SKIPPED", Article.value_tier.in_(DEEP_TIERS))` 重新纳入 |

**验证**：`test_cache_invalidation_matrix`（模型变 / 提示词变 / 正文变 → 必须重新排队；
三者都没变 → 不得重跑）、`test_skipped_l3_requeued_when_tier_upgraded`。

## 3. 失败被算成成功（任务 3）— P0

```python
result = {"ok": True, ...}                 # v0.2.2：先假定成功
...
except (AiCallError, Exception) as e:
    return {"ok": False, "fatal": False, ...}   # 非致命 → 上层 _run_queue 看到 ok=True
```

`_run_queue` 于是 `done += 1`。**失败被计成成功**，成功率虚高、失败的文章也不会被重试。

v0.2.3：`ok` 由阶段结果推导，并暴露 `did_work`（是否真的跑了至少一层并成功）：

```python
ran = [v for v in stage_results if not v.get("skipped")]
ok_stages = [v for v in ran if v.get("ok")]
if failed_stages and not ok_stages:
    result["ok"] = False; result["reason"] = ...   # 全失败 → 失败
```

**验证**：`test_failed_stage_not_counted_as_success`（monkeypatch 让模型必失败 → `analyzed == 0`）。

## 4. 成本记账（任务 4）— P0

三处独立缺陷：

| 缺陷 | 证据 | 修复 |
|---|---|---|
| **一次调用记两条账**：`chat_json` 先写 `ok=True`（带 tokens/credits），解析 JSON 失败后又写 `ok=False`（又带一遍） | 代码路径 `_log(... True ...)` → `except JSONDecodeError` → `_log(... False ...)` | 先解析、后落账；一次尝试一条记录 |
| **失败调用的花费没进预算**：`_today_usage_full()` 只 `WHERE ok IS TRUE`，而被截断/为空但已扣费的调用被忽略 | 实测 **96 次失败调用 / 40.11 credits 完全没算进预算**（启用新统计后总额从 137 → 183 credits） | 统计全部调用，并单列 `failed_credits_today` / `failed_calls_today` |
| **预算闸只在入口查一次**，重试可以打穿 | 每次尝试最多放大到 4096 tokens，3 次重试 | 每次尝试前 `_check_budget(spent_credits)` |

另外 `article_analysis.tokens_in/cost_usd` 原来是 `+=`，重跑一次就把花费记两遍 →
改为按 `article_analysis_stage` 的 DONE 记录**求和**（`_sync_analysis_cost_from_stages`）。

**验证**：`test_failed_attempt_cost_is_counted`、`test_one_log_per_attempt_no_double_count`
（2 次尝试 → 恰好 2 条账，credits 合计 0.6）、`test_budget_gate_blocks_before_call`
（预算已满时连 HTTP 都不发）。

## 5. API Key 只发往用户配置的地址（任务 5）— P0（安全）

| 版本 | 行为 |
|---|---|
| v0.2.1 | 候选列表含 `https://api.openai.com/v1` → 配了密钥就把 Bearer 发给第三方 |
| v0.2.2 | 改成"本机 4 个候选端口"循环探测 → 仍会把密钥发给用户**没有指定**的本机服务 |
| **v0.2.3** | **取消候选列表**：只探测 `IW_AI_BASE_URL` 这一个地址；`--base` 覆盖需显式，非本机还需 `--allow-remote` |

**验证**：`test_probe_uses_single_configured_address`（断言只发了 1 次请求，且 URL 以配置地址开头），
实测 `credentials_sent_to` 只有一个元素。

## 6. 僵死 RUNNING 与被强杀后的自愈（任务 8 的稳定性前提）

`release_stale_running()`：把超过 N 分钟（默认 15）没更新的 RUNNING 改回 PENDING，
并在 `auto_run()` 每轮开头调用；`queue_drain.py` 启动时也调用。

**验证**：`test_release_stale_running`（120 分钟前的不阻塞队列且能被回收，1 分钟前的不被抢）。
实测：drain 进程被手动强杀后重启，启动时回收了 3 条 RUNNING，队列立即恢复流动。

## 7. 附带的观测能力（任务 6 的数据来源）

`queue_status()` 新增：
- 真实队列长度（`count_queue`）与缓存失效条数（`stale_cache_l2/l3`）；
- `throughput_per_hour`：最近 1 小时完成的分析层数；
- `rate_series_10min`：最近 3 小时、每 10 分钟一个桶的 {调用数, 成功数, credits}；
- `history`：24h 调用/成功/失败/credits/平均时延/成功率 + 失败原因 Top5（按错误前缀归类）。

`GET /api/v1/analysis/status` 把它们与 `usage_snapshot()` 一起返回，前端「系统状态」的
AI 区块直接渲染（含速率条形图与失败原因列表）。
