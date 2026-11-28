# v0.4.1 前端实际操作检查（Playwright / msedge）

- 环境：Windows 11 + PowerShell，后端 `http://127.0.0.1:8077`（uvicorn，调度器已启用），
  数据库 `data/runtime/workbench.db`；前端 `frontend/dist` 由后端同端口托管。
- 方法：Playwright `channel="msedge"`，viewport 1680×1000，headless，
  **真实点击 + 真实接口**（不使用 mock），每次操作后核对 SQLite 行是否变化。
- 脚本：`_work/sux_ux.py`（A~E 全流程）、`_work/sux_watch_target.py`（C 精确复测）、
  `_work/sux_open_link.py`（A 原文链接真实打开）
- 结果：**5 个场景全部通过**（其中 C、D 修复后通过，E 有 1 个后端缺口未修，见"未修复问题"）
- 截图目录：`evidence/v0.4.1/screenshots/`
  - 修前基线：`before_*.png`
  - 修后复测（最终）：`after3_*.png`，补充 `C4/C5_*.png`、`A4_*.png`
- 前端构建：`npm run build` → `dist/assets/index-eOhAI5vT.js`（tsc 无错误）

---

## 场景 A：今日情报 `/` — ✅ 通过

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 能看见今日重要变化 | ✅ | 计数条：事件总数 1096 / 今日新事件 12 / 今日实质进展 0 / 关注中 2；「今日新出现的事件」渲染 12 张事件卡（中文标题、领域、来源数） |
| 能区分历史补采（BACKFILL）与新发布 | ✅（修复后） | 新增 `历史补采进展 3` 计数 + 说明文字："历史补采（BACKFILL）3 条：今天才入库、但发布于更早时间的进展，**不计入今日实质进展**"；数据来自 `/events/dashboard → stats.updates_backfill`（真实字段，不伪造）。文章版 `/home` 也保留 `历史补采` chip（`/home` 修前即通过） |
| 有中文标题 | ✅ | 事件卡标题全为中文（例："全基因组cfDNA转录起始位点片段化谱检测癌症，无需癌种特异选择"） |
| 能点开原始链接 | ✅ | `/` 事件卡 → 事件详情（`/events/EV94e6daaaf95e69fc90`）→「原始证据」里的 `原文` 链接 `target=_blank`，真实点击后新标签打开 `https://www.biorxiv.org/content/10.64898/2026.06.22.733692`（目标站点在无头浏览器下返回 Cloudflare 拦截页，属 biorxiv 反爬，与本系统无关） |

截图：`after3_A1_today.png`、`after3_A2_event_from_card.png`、`after3_A3_today_articles.png`、`A4_event_with_original_link.png`、`A4_original_link_opened.png`（修前：`before_A1..A3`）

问题与修复：
- ❌ 修前：事件版今日情报**没有**任何"历史补采 / BACKFILL"标识，`backfill_distinguish=false`
  → 只有切到「文章版今日情报」才能看到。**已修**：`frontend/src/pages/TodayIntel.tsx` 增加
  「历史补采进展」计数 + 口径说明，字段取后端真实 `stats.updates_backfill`。
- ❌ 修前：文章版「历史补采」恒为 0（前端读 `stats.backfill`，后端实际返回
  `backfill_collected_today=269`）**已修**：`Today.tsx` 改为 `stats.backfill ?? backfill_collected_today ?? 0`。
- ℹ️ 今日情报文章版 `top_changes` 为空（`selected=0`、`pending=111`、
  `empty_reason="没有达到 S/A 级门槛的信息"`）：不是前端 bug，是价值判定门槛的真实结果，
  页面已明确说明并指向「最新信息 / 尚待判断候选」。

## 场景 B：事件详情 `/events/<id>` — ✅ 通过

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 看事实 / 证据 / 未解决缺口 | ✅ | 页面含「已确认事实」「原始证据（N 篇）」「证据缺口」「事件时间线」；右侧「证据完整性」显示"未解决缺口 N 个"，缺口列表来自 `research_gaps` |
| 点「主动研究」真的建任务（去 DB 核实） | ✅ | 点击「查找原始来源」→ `POST /api/v1/research/tasks` 返回 `task_id=RT83744b123120a8d9b2, mode=STANDARD, status=PENDING, gaps_detected=7`；DB 核实 `search_tasks` 新增 1 行（`target_event_id=EV94e6daaaf95e69fc90`） |
| 能看研究带来的变化 | ✅ | 点击后页面出现该任务（任务 ID + 识别缺口数 + 「去任务页执行 →」），并显示"缺口分析：识别 7 · 新建 N" |

事件 id 使用真实数据 `EV94e6daaaf95e69fc90`。截图：`after3_B1_event_detail.png`、`after3_B2_after_research_click.png`

未发现无效按钮/错误提示（console error 0、failed request 0）。

## 场景 C：持续关注 `/watch` — ✅ 通过（修复后）

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 能关注事件 | ✅ | `/watch` 新增「关注新事件 / 恢复关注」输入框（回车即关注）；事件详情页「关注此事件」也可用；DB `event_watchlist` 出现该事件行 |
| 能暂停 / 恢复 | ✅ | 「我关注的事件」每行新增「暂停」按钮；暂停后 DB `event_watchlist` 中该行**消失**（`following=false`），同时「已暂停关注（1）」出现「恢复」按钮，点恢复后 DB 行**重新出现**（`sux_watch_target.py` 精确按标题定位目标事件行验证：`paused_our_event=true, resumed_our_event=true`） |
| 能看到新增进展 | ✅ | 「未读变化（1 个关注事件有新进展）」区块 + 「我关注的事件（2）」列表（与 DB `user_event_state.following=1` 数量一致） |

截图：`after3_C1_watch.png`、`after3_C2_watch_paused.png`、`after3_C3_watch_resumed.png`、`C4_pause_target_event.png`、`C5_resume_target_event.png`（修前：`before_C1_watch.png`）

问题与修复：
- ❌ 修前「我关注的事件（1094）」= 全部事件，`pause/resume` 控件为 0 个。
  **根因 1（真 bug，前端）**：`frontend/src/api.ts` 里 `events: (q) => req("/events?" + qs(q))`，
  而 `qs()` 自己已带 `?` → 实际请求 `GET /api/v1/events??following_only=true…`，
  参数名被解析成 `?following_only`，FastAPI 忽略未知参数 → 走默认 `following_only=false`。
  **已修**：改为 `req("/events" + qs(q))`。修后请求为 `…/events?following_only=true&…`，
  返回 `total=2`，页面显示「我关注的事件（2）」。
  **根因 2（缺失功能）**：`/watch` 原本没有任何关注/暂停/恢复入口（只能回事件详情页切换）。
  **已修**：`frontend/src/pages/Watch.tsx` 增加关注输入框 + 每行「暂停」+ 已暂停区的「恢复」。

## 场景 D：候选信源 `/sources/candidates` — ✅ 通过

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 能看到推荐原因 | ✅ | 每条候选显示「发现原因：主动研究任务 RT0ef5d6c86711c991f2 的原始材料/高质量结果命中」+「命中材料」 |
| 能看到验证证据 | ✅ | 每条渠道显示 `RSS/WEB` 类型、URL、`可达/不可达`、`条目 N`，并新增「验证证据：HTTP 200｜可解析出 30 条」明细行 |
| 有批准按钮 | ✅ | 每张卡都有「验证 / 批准进信源库 / 拒绝」三个按钮（本次列表 50 条候选、50 个批准按钮）；状态筛选可选 `已验证（VERIFIED）`（8 条） |

截图：`after3_D1_candidates.png`、`after3_D2_verified_only.png`（修前：`before_D1_candidates.png`）

问题与修复：
- ❌ 修前所有渠道的「可达性」恒显示「未探测」：后端 `reachable` 是 SQLite 的 `1/0`（JSON 里是数字），
  前端用 `ch.reachable === true` 严格比较 → 两边都不命中。
  **已修**：`SourceCandidates.tsx` 改为 `== null / 真值判断`，现在 1 → 「可达」、0 → 「不可达」。
- ✅ 同时把后端 `research/sources.py::list_candidates()` 的渠道查询补上 `name/note` 字段
  （修前该接口只返回 url/kind/reachable/items_found，「HTTP 200｜可解析出 75 条」这类
  验证证据无法展示）。该字段需要后端重启后生效（本次运行期间后端已重启，接口已返回 note）。
- ℹ️ 「批准进信源库」的产品语义（保留 v0.4 规则，有测试断言）：批准 = 建机构档案
  （publisher + channel），**不自动订阅**；要一次到位建 endpoint + 订阅，用
  `onboard_candidate(cid, subscribe=True)` / `approve(cid, subscribe=True)`
  （本次 4 个信源即用 `scripts/v41_onboard_source.py` 完成完整接入）。
  本次**未点击**该按钮做破坏性验证，避免把未验证的候选（如 getai.app 聚合页）自动接进采集。

## 场景 E：导出到 Obsidian（`POST /events/{id}/export`）— ⚠️ 基本通过，1 个后端缺口未修

| 检查项 | 结果 | 证据 |
| --- | --- | --- |
| 文件含原始链接 | ✅ | 证据清单 `- [2026-11-27](https://www.biorxiv.org/...)\ ｜ medRxiv ｜ 原始发布 ｜ 标题` |
| 文件含事实 | ✅ | `## 已确认事实` |
| 文件含时间线 | ✅ | `## 事件时间线`（含「（历史补采）」标记能力） |
| 文件含未解决问题 | ✅ | `## 争议与不确定性` / `## 后续观察` |
| 用户笔记不被覆盖 | ✅ | 先手写追加 `HAND_NOTE_…` 到 `## 我的笔记`，再从 UI 第二次导出，文件里 `HAND_NOTE_…` 仍在（`hand_note_preserved=true`），`<!-- IW:AUTO:BEGIN/END -->` 受控区只重写自动部分 |
| UI 里保存的笔记是否进入导出文件 | ❌ **否** | 在事件页 textarea 写笔记 → 「保存笔记」（DB `user_event_state.note` 已落库）→ 导出，md 的「我的笔记」区仍是空的（`ui_note_in_file=false`） |

截图：`after3_E1_after_export.png`、`after3_E2_after_reexport.png`
导出文件：`backend/events/生命科学与医疗健康/EV94e6daaaf95e69fc90-全基因组cfDNA转录起始位点片段化谱检测癌症无需癌种特异选择.md`

**未修（后端）**：`backend/app/events/export.py::render_markdown()` 只把文件里已有的笔记区原样保留，
从不把 DB 中的 `user_event_state.note` 写入首次导出 → 用户在 UI 写的笔记不会出现在新导出的笔记里。
建议：`export_event()` 首次创建文件时用 DB note 填充 `## 我的笔记`；已有文件仍只重写 AUTO 区（不覆盖手写内容）。
本次未改动：`app/events/*` 由事件子系统维护，且任务要求后端问题先列入报告。

---

## 修复清单（本次实际改动）

前端（已 `npm run build` 通过，`dist/assets/index-eOhAI5vT.js`）：
1. `src/api.ts`：`events()` 请求路径 `"/events?" + qs()` → `"/events" + qs()`
   （双重 `?` 导致 `following_only` 等**所有**筛选参数失效，`/watch`、事件中心筛选都受影响）。
2. `src/pages/Watch.tsx`：新增「关注新事件/恢复关注」输入框、每行「暂停」、已暂停区「恢复」。
3. `src/pages/TodayIntel.tsx`：新增「历史补采进展」计数 + BACKFILL 口径说明。
4. `src/pages/Today.tsx`：历史补采计数改读后端真实字段 `backfill_collected_today`。
5. `src/pages/SourceCandidates.tsx`：`reachable` 1/0 兼容修复；展示渠道「验证证据」note。
6. `src/types.ts`：`EventStats` 增 `updates_backfill/updates_total`、`HomeStats` 增
   `backfill_collected_today`、`SourceCandidateChannel` 增 `name/note`。

后端（任务 A 范围内）：
7. `app/research/providers.py`：新增 `fetch_html()`（httpx 原始 HTML，浏览器 UA / 20s / 2MB / 逐跳 SSRF）。
8. `app/research/sources.py`：`verify_candidate()` 重写（原始 HTML 抽 feed + 真实探测 + 4 种状态 + 落
   `source_candidate_channels`）；新增 `onboard_candidate()`/`add_verified_channel()`/`verified_feeds()`；
   `approve()` 改为完整接入；`list_candidates()` 返回渠道 `name/note`。

## 发现但未修复的问题（后端，建议下一轮）

1. **导出不含 UI 笔记**（见场景 E）：`app/events/export.py`。
2. `/events/dashboard` 的 `updates` 未带 `is_backfill`，前端无法给单条进展打「补采」标记
   （目前只能用聚合计数 `stats.updates_backfill`）：`app/api/events.py::events_dashboard` +
   `app/events/brief.py::collect_sections`。
3. 事件导出目录依赖进程 CWD：`settings.obsidian_dir` 为空时相对路径落在 `backend/events/`，
   与仓库根 `events/`、`frontend` 预期不一致 → 建议 `settings.obsidian_dir` 给绝对默认值。
4. `/watch` 无法列出「已暂停关注」的事件（`user_event_state.following=0` 无接口可按此筛选），
   前端只能会话内记忆；建议加 `following=paused` 之类筛选参数。
5. 候选渠道的 `name` 偶尔取到 `<link type>` 值（如 `application/rss+xml`），可读性差
   （`sources.py` 抽取时把 `typ` 当 name 传入），建议优先用 feed 标题。
