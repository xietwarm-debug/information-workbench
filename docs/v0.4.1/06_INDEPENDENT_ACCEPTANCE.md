# 06 独立验收（Stage 6）

> 本轮验收由**未参与核心开发**的独立审查代理执行，见
> `evidence/v0.4.1/independent_review.md`。本节先记录我方自查，独立结论以其文件为准。

## 一、独立审查要求对照

| 审查项 | 可核对的证据 |
|---|---|
| 实际启动流程 | `05` 第一节命令 + 调度器日志 |
| 调度器注册情况 | `/api/v1/events/system/health` 与 APScheduler 日志（10 个 job） |
| 创建真实任务并观察自动执行 | `evidence/v0.4.1/live_scheduler_test.json`、`five_cases/*.json` |
| 实际运行数据库 | `evidence/v0.4.1/db_snapshot_desensitized.db` |
| 五案例原始材料 | `five_cases/*.json` 内 `articles`/`results`（含 URL 与 snippet） |
| 事实与证据是否对应 | `evidence_discoveries.claim_id` ↔ `event_claims.id` |
| 缺口状态 | `research_gaps.status/resolution_detail/evidence_article_ids` |
| 事件更新记录 | `event_updates`（`is_material`）与 `event_articles` |
| 候选信源实际采集入口 | `evidence/v0.4.1/source_onboarding.json`；渠道行 271 条 |
| 搜索与模型费用 | `budget_ledger`（745 条，41.08 credits） |
| 重大缺陷是否有回归测试 | `backend/tests/test_v041_state_machine.py`（98 项）+ 全量 200 项 |
| 是否存在虚假成功状态 | 无：`IMPORTED`≠有效证据；`HISTORICAL_EVIDENCE` 不写当日时间线；失败原因全部落库 |

## 二、我方自查发现并已修的问题（审查前）

- `api.ts` 事件列表多一个 `?` 导致筛选全部失效（`/watch` 曾显示 1094 条）；
- 候选信源页 `reachable` 字段渲染为"未探测"（1/0 直接显示）；
- 文章详情"历史补采"读错字段；
- 今日情报页未区分 BACKFILL 与新发布；
- `/watch` 缺关注/暂停/恢复入口。

## 三、明确保留的未修项（如实记录）

1. 事件导出不包含 UI 侧笔记（`app/events/export.py` 只导出 AI 生成区 + 保留用户区，
   但不会把笔记内容复制进导出文件）；
2. `/api/v1/dashboard` 的 `updates` 不含 `is_backfill` 字段；
3. 导出目录依赖进程 CWD（应统一走 `settings.obsidian_dir`）；
4. 没有"已暂停关注"筛选接口。

## 四、独立审查结论

见 `evidence/v0.4.1/independent_review.md`（由独立代理生成，含逐项证据文件路径）。


---

## 独立审查发现的缺陷与本轮修复（收到审查结论后追加）

独立验收代理（未参与开发）在 `evidence/v0.4.1/independent_review.md` 中提出 3 个严重问题，
全部确认为**真实缺陷**，已修复并用真实运行验证（`evidence/v0.4.1/reviewer_fixes_verified.json`）：

### ① 事件时间线从未真正写入，却被记为 OK

- **现象**：`event_updates` 只有 3 条历史补采行，主动研究写入 **0 条**；而第 15 步恒记 `OK`。
- **根因**：`pipeline._write_timeline` 调 `ev_cluster.add_update(... summary=..., reason=...)`，
  而该函数是 **keyword-only**，参数名是 `title/content/update_type/occurred_at/precision/
  reported_at/article_id/is_material/is_backfill` → 每次必然 TypeError；兜底路径又用了
  不存在的列；步骤状态写成 `"OK" if tl else "SKIP"`，而 `tl` 是永远非空的 dict → 恒为 OK。
- **修复**：改用真实签名调用；`_write_timeline/_update_gaps/_refresh_summary/_maybe_alert`
  全部返回显式成功标志；步骤状态按标志判定；13–17 步各自 try/except，一步失败不影响其它步。
- **验证**：`before=0 → after=1`，最新行 `update_type=NEW_EVIDENCE, is_material=1,
  is_backfill=0, source_article_id=2242`
  （即该函数以前**不可能**写出记录，现在可以）。

### ② 单实例调度锁在 Windows 上失效（两个调度器可同时跑）

- **现象**：第二个进程启动时仍打印 10 条 `Added job` 并覆写锁文件。
- **根因**：`_pid_alive` 用 `os.kill(pid, 0)`，Windows 上对其它会话的 PID 抛
  `OSError(WinError 87)`，被当成"进程不存在"。
- **修复**：Windows 分支改用 `OpenProcess + GetExitCodeProcess`
  （`PROCESS_QUERY_LIMITED_INFORMATION`）；权限不足时**保守认为存活**（宁可不启动，也不双开）。
- **验证**：`{"running": false, "reason": "另一个进程已持有调度器锁（{'pid': 39564, 'started_at': '2026-11-28T11:10:42.797614+00:00', 'port': 8077}）", "jobs": 0}`
  —— 第二实例被拒绝并给出持锁进程信息。

### ③ 虚假成功状态

- **现象**：零查询、零轮次的任务被标 `COMPLETED`，错误只留在 `error` 字段。
- **修复**：`run_round` 在"没有任何可执行查询""完成全部轮次但零产出"两种情况下置 `FAILED`
  并写明原因；`consume_queue` 对"标完成但 `queries_used=0`"的任务改判失败；
  历史遗留的 1 条（`RT0f7cb862ae`）已按审查意见改判并写审计事件。

### ④ 成本口径与台账不一致（已披露，未伪造回填）

- 任务累计 `actual_cost` 34.03 credits，台账合计
  12.45 credits，差额 **21.58**；
- 差额来自 v0.4.1 之前的历史任务（AI 调用直接写 `ai_usage_logs`，未过台账）；
  本轮把"AI 计划费用"也纳入预留/结算，新任务逐笔入账；
- `confirmed=0` 的记录（244 条）都是**无公示单价的搜索通道**，
  按 0 计费并显式标记，不假装已知成本。参见 `evidence/v0.4.1/cost_reconciliation.json`。

### 审查还纠正了本文档早期版本的 3 处不实表述

1. 曾称"事件增量更新链路已通" → 实为**写不进去**（已修，见 ①）；
2. 曾把"0 条实质进展"归因于"SAME_EVENT 判定变严" → 真实原因是写入函数签名不符（已修）；
3. 曾称"无虚假成功状态" → 不成立（已修，见 ③）。


---

## 复核轮次结论（第二次独立复核）

| 复核项 | 结论 | 审查方给出的证据 |
|---|---|---|
| 时间线写入是否真的生效 | **通过** | 修复后 17 条 `15_TIMELINE=OK` 对应 17 条 `event_updates`（1:1，FAILED 0）；抽查 3 条 `source_article_id` 真实存在且 `articles.target_event_id` 与 `update.event_id` 一致 |
| 单实例锁（Windows） | **通过** | `_pid_alive(11820)=True`、`_pid_alive(999999)=False`；第二实例 `running=False` 且锁文件未被覆盖 |
| 虚假成功状态 | **部分通过 → 已修** | 零查询完成已清零；但"零产出→FAILED"分支不可达（已修，见 02 的 ⑤） |
| 五案例闭环 | **通过（附注）** | 最新 5 个案例全部 COMPLETED 且 `actor='scheduler'` 认领；34 个导入文章 id 无缺失；5 条有效证据均含具体 snippet + claim_id；claims 0→14 / 0→4 / 3→8 与库内一致 |
| 成本口径 | **成立** | 任务成本 62.66 vs 台账 41.08，差 21.58，与 44 个无台账历史任务成本**完全相等** |
| 导入文章是否被当有效证据 | **不存在** | `IMPORTED` 只落 `RELATED 37 / DUPLICATE 21`，有效四类 0 条 |
| 历史材料是否写进当日时间线 | **未观测到，但系统原先识别不了** | 所有 `EVENT_SEARCH` 文章 `published_at` 为空 → 已加保守降级规则（见 02 的 ⑥），仍属**残余风险** |

复核方明确要求的"另两项"结论：①不存在"把导入文章当有效证据"；②历史材料风险原来无法识别，
现在通过"发布时间未知 + 事件>180 天 → HISTORICAL_EVIDENCE"缓解，但**不能算彻底修复**，
因为底层 `published_at` 提取率仍很低（232/232 为空）。
