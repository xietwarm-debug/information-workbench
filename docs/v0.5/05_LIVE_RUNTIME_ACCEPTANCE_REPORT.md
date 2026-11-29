# Stage E：真实运行链路端到端验收报告 (`05_LIVE_RUNTIME_ACCEPTANCE_REPORT.md`)

> 分支：`dev/v0.5` ｜ 自动化验收脚本：[scripts/v05_live_acceptance.py](file:///e:/Work/search/information-workbench/scripts/v05_live_acceptance.py) ｜ 机器可读证据：[live_acceptance_report.json](file:///e:/Work/search/information-workbench/evidence/v0.5/live_acceptance_report.json)

---

## 1. 验收环境与前置条件

- **操作系统与运行时**：Windows 本地单机环境，Python 虚拟环境 `.venv`，SQLite WAL + FTS5 trigram。
- **工作区数据库**：`data/runtime/workbench.db`（Alembic 版本已平滑迁移至 `0010_v05_weak_signals`，启动前原始基线已在线备份至 `backups/workbench_v0.4.1_baseline_before_v0.5.db`）。
- **产品运行时模型**：严格保留本地 `.env` 配置的 `cn:deepseek-v4-flash`（本地 OpenAI 兼容网关 `http://127.0.0.1:7863/v1`），未替换为开发模型。
- **自动化回归测试套件**：`pytest backend/tests -q` 全量 **`222 passed, 0 failed`**（由 `v0.4.1` 的 `204` 项新增 `18` 项核心并发、引文核验、缺口状态机、弱信号去偏置与门禁回归测试）。
- **前端生产构建**：`tsc -b && vite build` 零错误通过（耗时 `1.21s`）。

---

## 2. 七大真实运行链路实测结果（`all_passed = true`）

| 验收维度 | 实测方式 | 实测关键指标与证据 | 结论 |
|---|---|---|---|
| **1. 健康检查、性能与库表完整性** (`1_health_and_db`) | 请求 `GET /api/v1/health` | HTTP `200`，响应耗时 **`58.8 ms`**（修复前因全表扫描超 `1.5s`）；版本 `0.5.0`；`db_integrity = "ok"`；`fts_rows = 2,539`；`publishers = 1,171`、`channels = 2,832`、`endpoints = 2,985`、`subscriptions = 75`。 | **通过** |
| **2. 后台调度器与异常重启自愈** (`2_scheduler_and_recovery`) | 启动 APScheduler + 调用 `tasks.recover_after_restart()` | 成功获取 Windows 进程级单实例锁并注册 **11 个定时任务**（`collect_due`, `ai_batch`, `event_cluster`, `event_facts`, `research_worker`, `watched_search`, `source_verify`, `weak_signals`, `fts_sync`, `topic_match`, `daily_brief`）；残留运行态任务回收与 `budget.reconcile_unsettled()` 预算对账均为 `0` 泄漏。 | **通过** |
| **3. 真实外部订阅源在线采集** (`3_live_collection`) | 调用 `POST /api/v1/collections/run?limit=1&due_only=false` | 真实请求 `api:datacite`（端点 `Ee4466d7de6`，作业 `#397`），HTTP `200`，抓取 `10` 条，去重过滤 `3` 条，**成功入库并提取正文 `7` 篇新材料**（耗时 `8.85s`）。 | **通过** |
| **4. 真实 `cn:deepseek-v4-flash` 调用与统一 AI Governor** (`4_live_ai_and_governor`) | 通过 `analysis.client.chat_json` 发起真实推理调用并核对 `/api/v1/analysis/usage` | 模型返回结构化 JSON `{"probe": "ok", "lang": "zh"}`（延迟 `1,088 ms`），消耗 `0.01 credits`，`ai_usage_logs` 计数由 `29 → 30` 实时落账，无双记账或漏记。 | **通过** |
| **5. 主动研究运行中暂停/恢复与调用级预算台账** (`5_live_active_research`) | 创建任务 `RT0ca5012772adbb43a8` → 置 `RUNNING` → `POST /pause` → 校验 `checkpoint()` 熔断 → `POST /resume` → 跑完 1 轮真实外部搜索与页面抓取 | `RUNNING -> PAUSED` 后 `tasks.checkpoint()` 立即抛出 `TaskStopped` 阻断后续外部请求；恢复后执行 1 轮检索与页面抓取，预算账本记录 `unsettled_calls = 0`，对无单价外部搜索诚实标注 `has_unconfirmed_cost = true`、`cost_status = "PARTIAL_UNCONFIRMED"`。 | **通过** |
| **6. v0.5 弱信号、反向证伪、定性假设与保笔记导出** (`6_live_weak_signals_and_export`) | 依次调用 `/api/v1/signals`、`/{id}`、`/{id}/verify-counter`、`/{id}/hypothesis`、`/{id}/export` | 检出 `15` 条跨独立信源实时弱信号；样本 `WSb9e45542a8c08e95`（WTO 服务贸易国内规制与 301 关税重构）完成反向证伪扫描、`AI_GROUNDED` 定性假设生成（**伪造 TAM/ROI 违规 = `0`**）并成功导出 Obsidian Markdown 档案（二次导出保留用户手写笔记已在回归测试中严格验证）。 | **通过** |
| **7. 安全护栏抽检（路径穿越与 SSRF）** (`7_security_guardrails`) | 测试 `obsidian.resolve_export_dir("../../Windows/System32")`、`POST /api/v1/backup?target=../../evil.db` 与 `fetch_page("http://127.0.0.1:8079/...")` | 导出目录路径穿越被 `INVALID_EXPORT_DIR` 拦截；非法备份路径返回 HTTP `400 INVALID_BACKUP_PATH`；内网回环地址抓取被 `BLOCKED: 私有/保留 IP 被拒绝：127.0.0.1` 阻断。 | **通过** |

---

## 3. 真实浏览器全站视觉与交互终验摘要

在启动完整生产态服务（`uvicorn app.main:app --host 127.0.0.1 --port 8079` + `IW_SCHEDULER=true`）后，通过内置浏览器对全站 14 个核心路由、双色主题（浅色暖白纸张 / 深色黑曜石 `#0B0F17`）与双桌面视口（`1440×900`、`1280×800`）完成了两轮交互巡检：

- **JS 控制台未捕获异常**：**`0`**
- **HTTP `>=400` 失败接口请求**：**`0`**
- **关键交互逐项核实**：`Ctrl+K` 全局命令面板启闭、顶栏与侧栏亮暗主题切换、事件详情四维独立性漏斗与五维时间条无裁剪、弱信号右栏机会假设定性推演侧滑抽屉（7 大定性模块即时展开）、主动研究 17 步核验流水线抽屉、候选信源「待探测」与采集器全中文化标签均真实可用。
- **前后对比截图归档**：`evidence/v0.5/screenshots/before/`（13 张）与 `evidence/v0.5/screenshots/after/`（16 张）。
