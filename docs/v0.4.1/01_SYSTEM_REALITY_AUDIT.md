# 01 系统真实状态审计（Stage 0）

审计脚本：`scripts/v41_audit.py`，原始输出 `evidence/v0.4.1/stage0_audit.json`。
审计前已备份数据库（`backups/workbench-pre-v041-*.db`）并打 Git 检查点。

## 一、启动与调度器（修复前）

| 项 | 修复前真实状态 |
|---|---|
| 正式启动方式 | `uvicorn app.main:app`（后端 8077，前端 dist 由后端托管） |
| 调度器 | 能启动，但**只注册 4 个 job**：`collect_due` / `ai_batch` / `topic_match` / `daily_brief` |
| 代码里存在但**未注册**的 job | `event_cluster` / `event_facts` / `fts_sync` |
| 代码里**根本不存在**的 job | `research_worker`（研究任务消费者）/ `watched_search` / `source_verify` |

**这是连续两个版本"调度没修好"的根因**：v0.4 的 `add_job` 补丁锚点与真实代码不匹配，
替换静默失败，而当时只验证了"函数存在 + 测试通过"，没有验证"job 真的注册并执行"。

## 二、数据库与迁移

| 项 | 值 |
|---|---|
| 迁移版本 | `0007_research`（审计时为 0007，本轮升到 0008） |
| articles | 2026 |
| events / 多篇文章 / 多独立来源 | 993 / 20 / 18 |
| claims / updates | 124 / 3 |
| 研究任务（按状态） | {"COMPLETED": 65, "QUEUED": 23, "RUNNING": 5} |
| 缺口（按状态） | {"OPEN": 241, "PARTIALLY_RESOLVED": 13} |
| 候选信源（按状态） | {"ACCESS_RESTRICTED": 2, "DISCOVERED": 55, "NEEDS_ADAPTER": 6} |
| 候选渠道记录 | 0 |

## 三、数据溯源（§11 的核心缺陷）

| 字段 | 有值率（108 篇主动搜索文章） |
|---|---|
| search_task_id | 108 / 108 |
| search_query_id | 108 / 108（**但存的是 result_id，历史缺陷**） |
| search_result_id | **0 / 108** |
| search_provider | **0 / 108** |
| published_at | **0 / 108** |

## 四、功能真实性矩阵（修复前 → 修复后）

| 功能 | 修复前 | 修复后 | 依据 |
|---|---|---|---|
| 信息采集 | REAL_WORKING | REAL_WORKING | 调度日志 + 文章增长 |
| L2/L3 分析 | REAL_WORKING | REAL_WORKING | `ai_usage_logs` 真实调用 |
| 事件识别/聚类 | **MANUAL_ONLY** | **REAL_WORKING** | v0.4.1 注册 `event_cluster`，日志有执行 |
| 候选召回 | **MANUAL_ONLY** | **REAL_WORKING** | 同上（同一 job 内） |
| 事实提取 | **MANUAL_ONLY** | **REAL_WORKING** | v0.4.1 注册 `event_facts` |
| 事件增量更新 | **CODE_ONLY** | **PARTIAL_WORKING** | 链路已通，但需新证据触发 |
| 主动搜索任务消费 | **CODE_ONLY（无消费者）** | **REAL_WORKING** | 调度器自动认领，见 live 测试 |
| 关注事件定期搜索 | **NOT_IMPLEMENTED** | **REAL_WORKING** | `watched_search` 已注册并执行 |
| 关注主题定期搜索 | **NOT_IMPLEMENTED** | **PARTIAL_WORKING** | job 已注册，但 topics 表为 0 条数据 |
| 候选信源验证 | **CODE_ONLY** | 见 `12` 节（sources-ux 修复） | `source_verify` 已注册 |
| 每日简报 | REAL_WORKING | REAL_WORKING | `daily_brief` Cron 08:10 |
| 研究任务状态机 | **BROKEN**（无合法转换、暂停无效） | **REAL_WORKING** | 98 项状态机测试 + 实跑 |
| 调用级预算 | **NOT_IMPLEMENTED** | **REAL_WORKING** | `budget_ledger` 780 条 |
| 搜索→证据→事实链路 | **PARTIAL_WORKING** | **REAL_WORKING** | 17 步逐条留痕 |
| 前端研究页面 | PARTIAL_WORKING | 见 `05`/`06` | 截图 + 实际点击 |

## 五、服务状态

| 服务 | 状态 |
|---|---|
| 模型服务 | 可用（今日 1006.8 credits） |
| 搜索：ddgs | 间歇可用（常 13–30s 超时） |
| 搜索：official_site | 可用，但对泛查询会退化成"站内热门页"，必须靠相关性硬下限拦截 |
| 搜索：crossref | 可用（偶发 429） |
| 搜索：so360 | 可用但会被限流（连续 3 次失败进 600s 冷却） |
| 搜索：bing_html | 已默认关闭（结果与查询无关） |
| 搜索：searxng/brave/tavily/exa/serper | 不可用（无凭据/未自建），**未发出任何请求** |
