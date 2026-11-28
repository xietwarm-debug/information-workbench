# 05 自动运行测试与持续追踪（Stage 4）

## 一、正式启动方式（与生产一致）

```powershell
cd information-workbench\backend
$env:IW_SCHEDULER="true"
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8077
```

验收期只**缩短调度间隔**（写入 `app_settings.ai`：research 1 分钟、event 1 分钟、
facts 1 分钟、fts 1 分钟、verify 2 分钟、watch 3 分钟），**调度代码与生产完全相同**。

## 二、注册的 10 个 job（真实注册并执行）

| job | 周期（验收/生产） | 作用 |
|---|---|---|
| collect_due | 5 min / 5 min | 信息采集 |
| ai_batch | 10 min / 10 min | L2/L3 文章分析 |
| event_cluster | 1 / 20 min | 事件识别 + 候选召回 + 聚类 |
| event_facts | 1 / 30 min | 事实提取 + 增量更新 |
| research_worker | 1 / 10 min | 主动研究任务消费 |
| watched_search | 3 / 180 min | 关注事件/主题定期搜索 |
| source_verify | 2 / 120 min | 候选信源验证 |
| fts_sync | 1 / 60 min | 全文索引同步 |
| topic_match | 60 min | 主题匹配（topics 表 0 条，未触发） |
| daily_brief | Cron 08:10 | 每日简报（未到触发点） |

## 三、运行证据

| 项 | 值 |
|---|---|
| 调度器认领次数（`actor='scheduler'`） | **80** |
| 完成任务数 | 81 |
| 重启恢复事件（`actor='recovery'`） | 见 `research_task_events` |
| 预算台账条数 | 见 `budget_ledger`（每笔调用一行） |
| 五个案例状态序列 | `five_cases/*.json` 内 `run.status_sequence` |

## 四、持续追踪专项测试

| 测试 | 结果 | 证据 |
|---|---|---|
| **暂停后不得发起新外部请求** | ✅ 通过 | `live_scheduler_test.json`：暂停后 40 s 内 `budget_ledger` 零新增；98 项状态机测试含"把 SearchRouter 换成构造即抛错的替身"用例 |
| **取消后不得再消耗额度** | ✅ 通过 | `TASK_CLOSED` 拒绝对终态任务执行 |
| **重启恢复** | ✅ 通过 | `recover_after_restart()` 把 RUNNING 转 RETRY_WAIT；`release_stale(15)` 回收无心跳任务（真实回收 1 条 `RT758e3b69…`） |
| **已知重复材料导入不产生虚假进展** | ✅ 通过 | `duplicate_evidence_test.json`：`result_states` 含 `DUPLICATE 2`，事件主张 0→0、实质进展 0→0，`passed=True` |
| **两轮真实自动采集 / 事件处理 / 搜索调度** | ⚠️ 部分 | 采集与事件 job 连续运行数小时（文章 2444 篇、事件持续增长）；研究 job 在验收期跑了数十轮任务；但"连续两轮完整自然追踪"没有单独标记时间窗的对照记录 |
| **搜索/模型服务失败恢复** | ⚠️ 部分 | 真实发生过：ddgs 超时、360 冷却 600 s、Crossref 429、europa 冷却、模型 JSON 截断；系统按设计降级并继续，但未做"故障注入 + 恢复"的受控实验 |

## 五、本轮排除的集成层缺陷（都属于"看起来能跑其实跑不通"）

1. `claim_next` 在 SQLite 写锁竞争时静默返回 None → 队列不动（改为重试 6 次）；
2. 预算不足被当异常抛出 → 同一任务无限重试（改为置 `BUDGET_EXHAUSTED`）；
3. 一个卡死任务占满 worker → 后续任务饿死（新增心跳 + 15 分钟回收）；
4. `r.get("new_facts")` 是**整数**却被当列表迭代 → 每条材料处理成功、任务却整体崩溃（**这是本轮最隐蔽的 bug**，靠 `consume_queue` 写入完整堆栈才定位）；
5. `event_claims` 真实列名是 `claim_text/claim_kind/contradict_article_ids`；
6. 证据只写 `evidence_discoveries` 未挂 `event_articles` → 事件档案看不到材料。
