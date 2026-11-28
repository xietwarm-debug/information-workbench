# 10 事件级简报与知识归档（v0.3）

## 1. 事件级每日简报

代码：`backend/app/events/brief.py`；接口：`POST /api/v1/events/brief/build`。

六个板块（全部基于 `events` / `event_updates` / `event_claims`，不读文章流）：

| 板块 | 取数条件 |
|---|---|
| 今日新事件 | `created_at ∈ 窗口` 且 `global_importance ≥ 40` 且窗口内无实质进展（避免把"旧事件刚建索引"当新事件） |
| 重要事件新进展 | `is_material=1 AND is_backfill=0 AND discovered_at ∈ 窗口` |
| 分领域动态 | 按 `primary_domain` 聚合窗口内活跃事件 |
| 我的关注 | `user_event_state.following=1` 且窗口内 `last_material_update_at` |
| 尚待确认 | `SOURCE_CLAIM / DISPUTED / INSUFFICIENT_EVIDENCE` 且重要性 ≥40 |
| 后续观察 | `claim_kind ∈ {PLAN, DATE}` |

AI 叙事（`SYSTEM_EVENT_BRIEF`）：160–260 字，只能使用给定事件；
要么归纳主线，要么明确说"信息分散、无明显主线"。
AI 不可用时 `ai_status=AI_UNAVAILABLE`，结构化板块照常输出（`RULE_ONLY`）。

**严禁**：重复转载冒充新进展 / 历史补采说成当天事件 / 凑数生成不存在的领域动态 / 无依据预测。

## 2. Obsidian 事件档案导出

代码：`backend/app/events/export.py`；接口：`POST /api/v1/events/{id}/export`（单事件）、
`POST /api/v1/events/export`（批量/按领域）。

目录结构：

```
<export_dir>/events/<领域>/
    EV<...>-<事件标题>.md
```

Markdown 结构：

```markdown
---
event_id / title / domain / event_type / status / importance /
occurred_at / occurred_precision / first_reported_at /
last_material_update_at / article_count / independent_sources / tags / iw_generated_at
---
<!-- IW:AUTO:BEGIN -->
# 事件标题
> 一句话概述
**领域** / **类型** / **状态** / **重要性** / **发生时间（精度）** / **首次公开** / **涉及主体**

## 已确认事实      （仅 DIRECTLY_SUPPORTED / CORROBORATED，带证据编号）
## 最新变化        （仅实质进展）
## 事件时间线      （发生/报道/进展，补采标注）
## 不同来源        （各来源角色与篇数）
## 争议与不确定性
## 影响分析        （已经发生 / 推断的潜在影响 分区）
## 后续观察
## 证据清单        （日期 + 链接 + 来源 + 角色 + 标题）
## 关联事件
<!-- IW:AUTO:END -->

## 我的笔记
（用户手写区，系统更新永不覆盖）
```

### 不覆盖用户笔记的实现

```python
if AUTO_BEGIN in old and AUTO_END in old:
    pre  = old.split(AUTO_BEGIN)[0]      # frontmatter 保留
    post = old.split(AUTO_END, 1)[1]     # 用户笔记保留
    return pre + auto_block + post
```

回归测试 `test_export_preserves_user_notes`：
写入笔记 → 再次导出 → 断言笔记仍在、且自动区域只有一份。

## 3. 增量更新

- 每次导出都重新装配档案（数据来自数据库，不是文件）；
- 文件已存在时只替换受控区域 → 支持 Obsidian 里反复刷新而不丢手写内容；
- 稳定 `event_id` 写在 frontmatter，重命名事件不会产生重复文件（文件名会变，可手动迁移）。
