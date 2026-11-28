# 02 队列调度与优先级（v0.2.3）

> 对应任务 7：在预算内消化现有待分析队列，**优先**处理近期发布、高价值候选和用户关注的信息，
> 避免无差别分析全部历史补采内容。

---

## 1. 优先级规则（SQL 层 ORDER BY）

```python
order_by(
    case((or_(topic_hit, starred), 0), else_=1),   # ① 用户关注 / 收藏
    case(FRESH_RANK, value=time_state, else_=2),   # ② 时间状态：NEW=0 UPDATED=1 ... BACKFILL=5
    case(TIER_RANK, value=value_tier, else_=5),    # ③ 价值层级：S=0 A=1 B=2 C=3 U=4 D=6
    Article.published_at.desc().nullslast(),       # ④ 越新越先
    Article.collected_at.desc(),
)
```

为什么是这个顺序：
1. **用户显式意图最强**：收藏过、或命中关注主题的文章，即使很旧也应该先处理；
2. **近期发布优先于历史补采**：`NEW/UPDATED` 排在 `BACKFILL` 之前 —— 否则一上来就去分析几周前的存量，
   今天的信息反而排不上；
3. **高价值层级优先**：`S/A/B` 先于 `C/U/D`（L2 阶段用的是规则初判层级，L3 阶段用的是 L2 后的层级）；
4. 最后才看发布时间。

## 2. 历史补采保护（避免无差别分析旧内容）

```python
def _backfill_guard():
    return or_(time_state IS NULL, time_state != "BACKFILL",
               published_at IS NULL, published_at >= now - BACKFILL_DAYS,
               topic_hit, starred)
```

- `BACKFILL_DAYS` 默认 **30 天**；`BACKFILL` 且发布时间早于 30 天前的文章**默认不排队**；
- 三个例外：用户收藏过（`user_article_state.starred`）、命中关注主题（`topic_matches`）、
  或本身没有发布时间；
- 该值同时写进状态接口（`queue.backfill_days_guard`），前端状态面板会显示"超过 30 天不排队"。

实测效果：队列从"1511 条待分析"降到 **890 条实际可排队**（其余 600 多条是过旧的补采，
不再消耗预算）。

## 3. 预算内持续消化（`scripts/queue_drain.py`）

| 参数 | 作用 |
|---|---|
| `--max-articles N` | 本次最多处理多少个作业 |
| `--budget-credits X` | 本次 credit 上限（同时受全局日上限约束，取较小值） |
| `--reserve-credits R` | 预留额度，避免把当日预算一次用干（默认 20） |
| `--workers K` | 并发数（实测 8 并发稳定，见 04 文档） |
| `--max-minutes M` | 时间上限 |
| `--max-consecutive-fail F` | 连续失败熔断（默认 8），避免持续烧钱 |
| `--l2-only` / `--l3-only` | 只跑某一层 |

每轮循环：
1. 重新执行 `pick_l2_queue()` / `pick_l3_queue()`（**不是**拿一份旧列表循环）；
2. 交错派发（8 条 L2 + 4 条 L3）；
3. 逐条记录 `article_id / level / ok / credits / elapsed_ms / 失败原因`；
4. 检查预算、时间、熔断、停滞。

### 停滞检测（任务 8 的核心）

```python
if not l2_ids and not l3_ids:
    if count_queue(2) + count_queue(3) > 0:
        stalls.append({"cycle": cycle, "reason": "queue_nonempty_but_pick_returned_0"})
        stop_reason = "STALL"        # 队列里明明有活却取不到 → 立刻暴露
    else:
        stop_reason = "queue_empty"  # 真的干完了
```

另外 `cyc["ok"] == 0 and cyc["fail"] == 0` 且本轮取到了作业，也记为 `all_skipped_no_progress`。
这两条判据专门用来抓"排序/缓存/失败导致的假停滞"。

## 4. 实测：优先级是否真的生效

| 观察 | 数据 |
|---|---|
| 队列最长的一项被处理的首批 | 全部是 `NEW/UPDATED` 或用户收藏（见 `queue_drain_*.json` 的 items 顺序） |
| 过旧补采是否被跳过 | `BACKFILL` 且 >30 天的 600+ 条没有进入队列 |
| L3 是否只挑高价值 | `pick_l3_queue` 用 `value_tier IN ('S','A','B')` 硬过滤 |

## 5. 与调度器的关系

调度器 `ai_batch` 每 15 分钟调用 `auto_run(limit_l2=6, limit_l3=3)`：

```python
def auto_run(limit_l2=6, limit_l3=3):
    released = release_stale_running()          # 自愈
    l2 = _run_queue(limit_l2, STAGE_BASIC)      # 小批量、持续补
    l3 = _run_queue(limit_l3, STAGE_DEEP)       # 只对 S/A/B
    return {...}
```

日常运行靠调度器"细水长流"（每小时约 24 条 L2 + 12 条 L3）；
需要一次性消化积压时用 `queue_drain.py`（本次验收用它跑了 500+ 篇）。
