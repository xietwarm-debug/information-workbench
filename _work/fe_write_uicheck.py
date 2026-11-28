import io

OUT = r"E:\Work\search\information-workbench\evidence\v0.4\ui_check.md"

MD = """# v0.4 主动研究 · 前端 UI 检查

生成时间：2026-11-28 15:15（Asia/Shanghai）
环境：Windows + Edge（Playwright `channel="msedge"`，headless，viewport 1680x1150）
被测服务：后端 `http://127.0.0.1:8077`（FastAPI 直接托管 `frontend/dist` 构建产物）
构建：`cd frontend && npm run build` **成功**（tsc -b 无 TS 错误，vite build 通过）

## 1 本次改动文件（仅这些）

| 文件 | 说明 |
| --- | --- |
| `frontend/src/pages/Research.tsx` | 新增：主动研究首页 `/research` |
| `frontend/src/pages/ResearchTask.tsx` | 新增：任务详情 `/research/task/:id` |
| `frontend/src/pages/SourceCandidates.tsx` | 新增：候选信源 `/sources/candidates` |
| `frontend/src/types.ts` | 追加 v0.4 类型与中文标签映射（未删原有内容） |
| `frontend/src/api.ts` | 追加 research 接口方法（未删原有内容） |
| `frontend/src/App.tsx` | 导航加「主动研究 ◐」（事件中心之后）+ 3 条路由 |
| `frontend/src/pages/EventDetail.tsx` | 右栏新增「证据完整性」「主动研究」卡片 |

未改动 backend。

## 2 截图（均在 `evidence/v0.4/screenshots/`）

| 文件 | 内容 |
| --- | --- |
| `10_research_home.png` | `/research` 首页全页（已含 1 个真实排队任务） |
| `10_research_home_empty_state.png` | 创建任务之前的首页（空态：「还没有研究任务」） |
| `11_research_new_task_form.png` | 「新建研究任务」表单区块（事件下拉/类型/模式/预算/提问/立即执行） |
| `12_source_candidates.png` | `/sources/candidates` 候选信源页（空态 + 状态筛选） |
| `13_event_detail_research.png` | 事件详情页全页（右栏证据完整性 + 主动研究按钮组） |
| `14_event_gap_analyze.png` | 「分析证据缺口」真实结果（识别 6 / 新建 0 / 更新 6 + 缺口列表） |
| `15_research_task_created.png` | 通过表单新建任务成功后（显示任务 ID + 去任务页） |
| `16_research_task_detail.png` | `/research/task/RTb1964f12df8e154e59` 任务详情全页 |
| `17_research_current_task.png` | 首页「当前任务（进行中 / 排队中）」区块 |
| `18_research_task_report.png` | 生成报告后的报告区块（报告 ID + Markdown + 导出按钮） |

## 3 自动检查结果

- **console error：0 条**（三次 Playwright 运行，监听 `console` type=error 与 `pageerror`，结果均为 `[]`）。
- `/research` 页面文本包含：`主动研究` ✅ / `缺口` ✅ / `候选信源` ✅ / `搜索服务状态` ✅ / `新建研究任务` ✅ / `当前任务` ✅
- `/sources/candidates` 页面文本包含：`候选信源` ✅ / `状态筛选` ✅ / `还没有候选信源` ✅（接口返回空 → 显示空态）
- 事件详情（`EV3c2a5bfd42e84796fc`）包含：`证据完整性` ✅ `查找原始来源` ✅ `补全缺失证据` ✅ `搜索独立验证` ✅ `搜索最新进展` ✅ `深入研究` ✅ `分析证据缺口` ✅
- 任务详情页包含：`研究任务详情` ✅ `搜索计划` ✅ `已执行查询` ✅ `搜索结果与判断` ✅ `已发现证据` ✅ `事件证据缺口` ✅ `本次没有发现实质新证据` ✅ `还没有执行过任何一轮` ✅ `生成研究报告` ✅ `发现候选信源` ✅

## 4 页面实际渲染出的数字（全部来自真实接口）

首页 6 个计数（`GET /research/overview`）：

| 卡片 | 值 | 副说明 |
| --- | --- | --- |
| 进行中任务 | 1 | 运行 0 · 排队 1 |
| 开放缺口 | 13 | 共 13 个缺口（创建任务时后端 `ensure_gaps_for_event` 又为所选事件补了 7 个） |
| 已解决缺口 | 0 | 完全解决 0 · 部分 0 |
| 候选信源 | 0 | 接口 `candidates` 为空（显示空态） |
| 今日查询数 | 0 | 抓取 0 次 · AI 调用 0 次（`search_usage_logs` 今日为空） |
| 今日 AI credits | 524.6 | 上限 1500（`ai_usage.credits_today`，成功率 87%） |

创建任务前的同组数字为：进行中 0 / 开放缺口 6 / 已解决 0 / 候选信源 0 / 今日查询 0 / AI credits 524.6。

缺口示例（真实行，按 priority 排序）：`P2 缺少准确时间（OPEN）EV3c2a5bfd42e84796fc`、`P2 缺少准确时间（OPEN）EVeea27be385376cef85`。

事件 `EV3c2a5bfd42e84796fc` 的「证据完整性」（`GET /events/{id}` + `GET /research/gaps?event_id=`）：
现有材料 5 篇 / 独立原始材料 5 个 / 已确认事实 0 条 / 未核实主张 0 条 / 争议 0 条 / 未解决缺口 6 个。

任务 `RTb1964f12df8e154e59` 头部（`GET /research/tasks/{id}`）：排队中 · 补全缺失证据 · 标准 · 优先级 P1 ·
花费 0.00 / 2.50 credits · 轮次 0/3 · 查询 0 · 抓取 0 页 · 新增文章 0 · 新增证据 0 · 解决缺口 0。

同一页面 `POST /research/tasks/{id}/report`：报告 ID `RR2ecd360699be0e2057`，`ai_status=AI_UNAVAILABLE`（AI 未启用），
credits 0.00，Markdown 为结构化档案（1 研究问题 … 12 信息覆盖限制），「导出报告」按钮出现。

## 5 空态与「不编造」的事实

- 首页在没有任何任务时显示「还没有研究任务」+ 说明（`10_research_home_empty_state.png`）。
- 候选信源为 0 时显示「还没有候选信源」，并说明候选只能由研究任务产生。
- 搜索服务为空（`search_providers` 无记录）时显示「还没有配置搜索服务…系统不会用模型记忆冒充搜索结果」。
- 任务详情在 `effective_new_info=false` 时显示醒目的黄色横幅「**本次没有发现实质新证据**」，
  并额外注明「轮次 0/3，还没有执行过任何一轮」——不用文字摘要冒充成果。

## 6 已知限制 / 未验证部分

1. `search_providers` 表为空，`backend/app/research/providers.py` 也不存在，因此**没有真正执行查询**：
   「执行一轮 / 跑到底」路径未在本轮验证（点了会走 `_router()` 失败 → 任务 `FAILED`，错误文案为「搜索服务不可用：…」）。
   为避免消耗 planner 的 AI credits 并留下失败任务，本轮未点击执行。
2. 「导出报告」（`POST /research/reports/{report_id}/export`）未点击：`IW_OBSIDIAN_DIR` 在 `.env` 中被注释掉（默认空），
   调用会在进程工作目录下创建 `research/` 并从那里写文件，属于越权副作用，留待配置导出目录后再验证。
3. 为验证真实渲染，通过页面表单真实创建了 1 个研究任务 `RTb1964f12df8e154e59`（事件 `EVeea27be385376cef85`，
   未勾选「立即执行」）；数据库因此多 1 条 `search_tasks`、1 条 `research_reports` 与 7 条 `research_gaps`。
   如需清理可在任务页点「取消」。
"""

io.open(OUT, "w", encoding="utf-8", newline="\n").write(MD)
s = io.open(OUT, encoding="utf-8").read()
for probe in ["主动研究", "本次没有发现实质新证据", "524.6", "10_research_home.png"]:
    print("probe", probe, probe in s)
print("lines:", s.count(chr(10)), "chars:", len(s))
