# 08 事件关注与持续追踪（v0.3）

## 1. 关注粒度（§19）

| 层级 | 存储 | 作用 |
|---|---|---|
| 单个事件 | `user_event_state.following` + `event_watchlist.notify_level` | 该事件的实质进展提醒 |
| 长期主题 | 复用既有 `topics` + `topic_matches` | 主题下聚合多个事件 |

通知级别（`notify_level`）：
`ALL`（所有实质进展）/ `MATERIAL`（仅重大）/ `OFFICIAL`（仅官方确认）/
`NEW_EVIDENCE`（仅新增独立证据）/ `DISPUTE`（仅争议与纠正）。

**默认不通知重复转载**：`DUPLICATE` 与 `ECHO` 不进提醒通道。

## 2. 关注更新中心（`/watch`）

回答一个问题："从上次打开到现在，我关注的事情发生了什么变化？"

- `GET /api/v1/events/unread?hours=N`：关注事件中 `last_material_update_at > read_at` 的条目，
  附 `new_updates` 数量与最新一条进展标题；
- 同时展示"我关注的事件"列表与"待人工复核"队列；
- 打开事件详情（`mark_read=true`）后自动写 `read_at`，未读列表随之减少。

## 3. 增量更新链路

```
新文章采集 → L2 分析（已有） → 事件聚类（增量）
        ├─ 命中已有事件 → 写 event_articles（contribution_type 判定）
        │                  └─ 实质变化 → 写 event_updates + 更新 last_material_update_at + 通知
        └─ 未命中 → 新建事件（EMERGING）
```

**幂等**：同一篇文章重复处理会被 `ALREADY_CLUSTERED` 拦掉；
每轮只与已有事件比较，不重跑历史。

## 4. 事件级简报（§20）

`events/brief.py::build_event_brief(day, window_hours, ai)` 输出六个板块：

1. 今日新事件（`created_at` 落在窗口内 **且** 不是纯补采）
2. 重要事件新进展（`is_material=1 AND is_backfill=0`）
3. 分领域动态（按事件领域统计）
4. 我的关注（关注事件的近期变化）
5. 尚待确认（`SOURCE_CLAIM`/`DISPUTED`/`INSUFFICIENT_EVIDENCE` 的主张）
6. 后续观察（`claim_kind ∈ {PLAN, DATE}`）

硬约束：同一事件只出现一次；没有证据的板块留空而不凑数；
AI 叙事失败时 `ai_status=AI_UNAVAILABLE`，仍输出结构化板块（规则版）。

## 5. 与每日简报表的关系

写入既有 `daily_briefs` 表（`top_changes` / `domain_updates` / `watchlist` / `personal` / `stats`），
不新增表、不破坏 v0.2 的简报读取路径。

## 6. 实测

真实运行中的关注/未读/简报数字见 `12_REAL_WORLD_EVENT_CASES.md` 与 `evidence/v0.3/real_run.json`。
