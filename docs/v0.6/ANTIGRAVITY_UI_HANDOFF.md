# ANTIGRAVITY · v0.6 前端视觉与交互优化交接

> 交接对象：Antigravity（仅负责产品体验优化）。
> 交付基线：分支 `dev/v0.6`，前端 `npm/vite` 构建通过（`tsc -b` 0 错），浏览器验收 5/5 通过。
> 阅读顺序：§1 现状 → §2 设计系统 → §3 新增页面 → §4 截图 → §5 已知问题 → §6 优先优化项 → §7 禁区 → §8 验收要求。
> **不需要重读后端源码**；需要后端行为时看 §7 的"契约速查"。

---

## 1. 本轮前端做了什么（一句话）

在**不改动任何既有页面**的前提下，新增 5 个"信息源注册中心"页面 + 1 个共享子导航组件，全部复用 v0.5 的设计系统；
顺带修掉了 1 处英文泄漏（侧栏版本号），为其余 8 处准备好了中文字典但未替换（见 §5.2）。

| 类型 | 文件 | 行数 |
|---|---|---|
| 页面 | `frontend/src/pages/Registry.tsx` | 691 |
| 页面 | `frontend/src/pages/RegistrySource.tsx` | 974 |
| 页面 | `frontend/src/pages/RegistryImport.tsx` | 726 |
| 页面 | `frontend/src/pages/RegistryHealth.tsx` | 479 |
| 页面 | `frontend/src/pages/RegistryReview.tsx` | 437 |
| 组件 | `frontend/src/components/source/sourceTabs.tsx` | 139 |
| 共享（追加） | `App.tsx` +20/−2 · `api.ts` +50 · `types.ts` +390 · `lib/labels.ts` +432 | — |

---

## 2. 新增路由清单

| 路由 | 页面组件 | 页面标题（`ROUTE_TITLES`） | 入口 |
|---|---|---|---|
| `/sources/registry` | `Registry.tsx`（lazy） | 信源注册中心 | 侧栏「信源」→ 二级标签 |
| `/sources/registry/:source_id` | `RegistrySource.tsx`（lazy） | 信源详情 | 列表行点击 |
| `/sources/import` | `RegistryImport.tsx`（lazy） | 批量导入信源 | 二级标签 |
| `/sources/health` | `RegistryHealth.tsx`（lazy） | 信源健康 | 二级标签 |
| `/sources/review` | `RegistryReview.tsx`（lazy） | 人工复核 | 二级标签 |

**实现细节（改路由时必看）**：5 个新路由必须插在 `App.tsx` 现有 `/sources` 路由**之前**
（`App.tsx:88` 附近，因为 `:306` 的 `/sources` 是首个匹配，放后面会被吃掉）。
二级导航由 `sourceTabs.tsx` 的 `SourceTabBar` 提供，只在 `/sources/*` 页面渲染，**没有改 `NAV_GROUPS`**（避免 `/sources` 前缀双高亮）。

---

## 3. 设计系统（必须沿用的部分）

### 3.1 颜色与主题
- CSS 变量在 `frontend/src/index.css:6-32`：`--bg-canvas`（`#f8fafc` / 暗色 `#0b0f17`）、`--bg-surface`、`--text-primary`、`--text-muted`、`--border-subtle` 等 11 个。
- 主题切换：`tailwind.config.js:3` `darkMode:"class"` + `lib/theme.ts`（写 `html.dark` + `localStorage["iw-theme"]`）。
- **语义色不走自定义色板**：一律用 `lib/labels.ts:50-121` 的 `TONE_STYLES`（7 个 tone × 6 个令牌：badge/solid/dot/text/border/surface）。

### 3.2 排版与密度
- 组件类在 `index.css:81-176`：`.card .btn .btn-primary .btn-ghost .btn-on .chip .input .label .kbd`。
- 层级靠 **1px 描边**区分，阴影只用 `shadow-sm`；圆角统一 `rounded-lg`（卡片）/`rounded-md`（控件）。
- 数字列必须用 `TABULAR_NUM_CLASS`（`lib/format.ts:27`：`tabular-nums whitespace-nowrap`）。
- 目标可读分辨率：**1366×768**（真实使用环境），表格不得横向溢出到不可操作。

### 3.3 可复用原语（新页面已全部复用，勿重复实现）
`ui.tsx`：`TierBadge` `ScoreBadge` `Empty` `SectionTitle` `AiBlock` 等 15 个
`UIPrimitives.tsx`：`PageHeader` `MetricCard` `SegmentedTabs` `FilterChipBar` `EmptyState` `LoadingSkeleton` `ErrorBanner` `SlideDrawer` `MasterDetailShell` 共 9 个
`EvidenceBadge.tsx`：5 个证据类徽章

### 3.4 数据与状态
- `api.ts` 的 `req()` 统一包装（错误抛 `ApiError`，含 `code`/`message`）。**注意**：`req()` 已改为对 `FormData` 不设 `Content-Type`（导入上传需要）。
- 查询键约定：`['registry', 'sources', filters]`、`['registry','source', id]`、`['registry','health']` …（与 `Registry*.tsx` 内的 `useQuery` 一致）。
- 三态：`LoadingSkeleton` / `EmptyState` / `ErrorBanner` 必须三选一出现，**不允许白屏**。
- 无全局 toast、无乐观更新（全仓无 `onMutate`）：反馈走页面内局部提示条（沿用 `Collect.tsx:30,120-124` 的 `msg` 模式）。

---

## 4. 各页面功能与用户操作流程

### 4.1 `/sources/registry` — 信源注册中心（列表）
- **能做什么**：按状态/领域/接入方式/质量档/机构/待复核筛选；搜索名称与 URL；排序（质量、名称、更新时间、状态、最近探测）；分页；勾选批量探测；点行进详情。
- **关键交互**：筛选条件即时生效（不跳页）；分面数字随筛选联动；批量操作按钮在未选中时禁用并给出原因。
- **数据**：`GET /registry/sources`（含 `facets`、`total`、`pages`）。
- **空态**：注册中心为空时提示"先去批量导入"并给跳转按钮（不要显示"暂无数据"了事）。

### 4.2 `/sources/registry/:source_id` — 信源详情
- **信息层级**（自上而下）：页头（名称 + 状态徽章 + 质量分/档）→ 六层身份块（机构/发布主体/采集入口/通道/独立性分组/独立性键）→ 接入与适配器（接入方式、实测格式、robots、适配器名与降级路径）→ 质量六维条形图 → 探测历史时间线（最近 20 次：时间/HTTP/格式/条目数/正文长度/判定）→ 状态迁移历史 → 复核项 → 漂移事件 → 操作区。
- **可执行动作**：立即探测、暂停/恢复、修改备注、改分组（需填理由）、改接入方式。
- **交互要求**：所有写操作成功后必须在原地看到结果（刷新该源数据），失败要显示后端 `code` 与中文说明；状态机不允许的迁移（409 `INVALID_STATUS_TRANSITION`）要翻译成"该状态不能直接变成 X，请先……"。

### 4.3 `/sources/import` — 批量导入
- **流程**：选择文件（JSON/CSV）→ 自动 dry-run → 展示汇总（总数/有效/错误/警告/重复/新建/更新）→ 问题列表按 code 分组 → **errors > 0 时提交按钮禁用**并说明原因 → 提交 → 显示"已创建 N / 更新 N / 待探测 N" → 可跳到健康页观察探测结果。
- **必须显示**：上传文件的指纹/批次号、历史批次表（时间、文件、状态、结果）。
- **诚实性要求**：dry-run 结果不得用示例数据填充；接口 503（`REGISTRY_DISABLED`）时显示"注册中心已关闭"并提供开启方式说明。

### 4.4 `/sources/health` — 健康总览
- **四块**：总量卡（健康/降级/暂停/失效）→ 按领域表（源数/健康/降级）→ 按机构表（最差在前，含平均质量分）→ 失败 TopN 与未处理漂移（含 before/after 数值）。
- **交互**：点机构/失败项跳到对应源的详情；漂移项显示检测时间与规则名。

### 4.5 `/sources/review` — 人工复核队列
- **能做**：按严重度筛选、逐条决策（有效/无效/需更多信息 + 备注）、查看汇总计数。
- **要求**：每条必须显示 `code` 的中文解释（字典在 `lib/labels.ts` 的 `*_META`），不要只显示英文 code；决策后该行原地变灰并显示复核人/时间。

---

## 5. 当前截图

见 `docs/v0.6/ui_screenshots/`（1366×900 全页截图，真实数据：141 源已导入运行时库）：

| 文件 | 页面 |
|---|---|
| `01_registry_list.png` | 注册中心列表（27 行可见） |
| `02_registry_detail.png` | 信源详情（含探测历史） |
| `03_registry_import.png` | 批量导入（初始态，未上传文件） |
| `04_registry_health.png` | 健康总览 |
| `05_registry_review.png` | 人工复核队列（2 条待处理） |
| `06_sources_existing.png` | v0.5 既有信源页（设计系统基准，未改动） |
| `07_today.png` | v0.5 今日视图（未改动，用于对比密度） |

截图索引：`docs/v0.6/ui_screenshots/INDEX.md`。
生成脚本：`research/v0.6/source_engineering/experiments/ui_screenshots.py`（可重跑）。

---

## 6. 已知视觉与交互问题（诚实清单）

| # | 问题 | 位置 | 影响 | 建议 |
|---|---|---|---|---|
| 1 | 列表页在 1366 宽下同时展示 9 列时略挤（来源名与机构名会截断） | `Registry.tsx` 表格 | 需横向滚动才能看全 | 收缩为 6 列 + 展开行，或用 `MasterDetailShell` 两栏 |
| 2 | 详情页信息块较长，首屏看不到探测历史 | `RegistrySource.tsx` | 需滚动 1.5 屏 | 右侧 sticky 摘要（质量分 + 最近探测），或折叠"身份"块 |
| 3 | 导入页未上传文件时页面偏空（只有上传区 + 历史表） | `RegistryImport.tsx` | 首次使用略显空 | 增加"支持格式说明 + 示例片段（可复制）" |
| 4 | 健康页按机构表在数据多时较长，无搜索 | `RegistryHealth.tsx` | 找特定机构需滚动 | 加机构搜索框或分页 |
| 5 | 复核页无批量决策（只能逐条） | `RegistryReview.tsx` | 17 条需点 17 次 | 加"全选 + 批量标记为有效" |
| 6 | 页面内提示条（`msg`）位于内容流中，滚动位置不同时可能看不见 | 全部新页面 | 操作反馈可能错过 | 统一改为右上角浮层（但需与既有页面一致，建议先做组件再全站替换） |
| 7 | 二级标签（`SourceTabBar`）与侧栏「信源」同时高亮 | `sourceTabs.tsx` + `App.tsx` | 层级观感重复 | 优化侧栏在 `/sources/*` 下的选中态样式 |
| 8 | `.btn` 系列无可见 `focus` 环（暗色下尤其弱） | `index.css:81-176` | 键盘可达性不足 | 统一加 `focus-visible:ring-2 ring-offset-2` |

**这些不影响"能用"，但影响"好用"**，也正是本轮留给 Antigravity 的空间。

---

## 7. 中文化：已修 / 待修

**已修**：侧栏版本号硬编码 `Workbench v0.5` → 动态显示（`App.tsx`）。

**已备好字典但未替换**（改动在你们不拥有的文件里，改动量都是一行）：
`Sources.tsx:315/317/374/376`（publisher `type`、`country` 原码）、`Sources.tsx:427`（channel `content_type`）、
`Sources.tsx:214,514` 与 `Collect.tsx:187`（"Phase 1" 中英混排）、`SourceCandidates.tsx:231`（裸 `L1` 原码，应用 `TierBadge`）、
`SourceCandidates.tsx:189/237`（"HTTP 0"）、`Collect.tsx:245-248`（未知 collector/adapter 直出）、`Settings.tsx:160/302-303`（英文标签）。

可用函数：`publisherTypeLabel()`、`countryLabel()`、`channelContentTypeLabel()`、`tierLabel()`、`issueCodeLabel()`、`driftKindLabel()`（均在 `lib/labels.ts`）。

---

## 8. 推荐优先优化的页面（按投入产出比）

1. **`/sources/registry` 列表**（最高频入口）：列数收敛 + 行内关键指标对齐 + 键盘导航。
2. **`/sources/registry/:source_id` 详情**：首屏信息重排（身份折叠、探测历史提前）+ 动作按钮分组。
3. **`/sources/import`**：格式说明与示例、错误分组折叠、提交后的进度反馈。
4. `/sources/health`：机构表搜索与"只看异常"开关。
5. `/sources/review`：批量决策。

---

## 9. 不允许修改的后端业务逻辑（红线）

| 禁区 | 原因 |
|---|---|
| 状态机白名单（`candidate→probed→verified→active` 等） | 直接决定"未验证来源不得进入生产采集" |
| `independence_key` / `publisher_role` / 独立性计数公式 | 直接决定弱信号 `independent_source_count`，改错会污染信号 |
| 探测的限速/预算/robots 判定 | 合规红线；前端不得绕过或重试放大 |
| 导入校验的 issue code 语义与"errors>0 禁止提交" | 这是来源质量门 |
| `probe_runs` / `status_history` / `import_batches` 的只追加语义 | 审计可追溯 |
| `lts_stable` 恒为 null 的约定 | 禁止把单次探测说成长期稳定 |

**可以改**：布局、排版、间距、配色（在既有 token 内）、文案、交互流程、加载与空态、图表呈现、键盘可达性、响应式。
**不能改**：接口契约字段名与语义、错误码含义、状态机、独立性口径。

---

## 10. UI 优化后的验收要求

1. `tsc -b` 0 错误、`vite build` 成功；
2. 5 个页面仍能加载真实数据（服务端 141 源），三态齐全；
3. 1366×768 下：列表页无横向溢出（或提供明确的横向滚动容器），操作按钮完整可见；
4. 键盘：Tab 可遍历全部交互元素，焦点环可见；Esc 关闭抽屉/弹层；
5. 对比度：正文 ≥ 4.5:1（暗色模式同要求）；
6. 不得出现 `undefined` / `NaN` / `[object Object]`；
7. `POST /registry/probe` 类写操作仍能正确反馈成功与失败（409/429/503 各有中文说明）；
8. 提供优化前后的截图各一张（同分辨率、同数据状态）；
9. `research/v0.6/source_engineering/experiments/ui_acceptance.py` 必须继续 5/5 PASS（该脚本是回归口）。

---

## 11. 后端契约速查（够用即可，不必读源码）

```
GET  /api/v1/registry/sources?status=&domain_category=&access_mode=&tier=&q=&sort=&page=&page_size=
     → {items[], total, page, page_size, pages, facets{status,domain_category,access_mode,tier}}
GET  /api/v1/registry/sources/{id}            → {source, identity, probes[], status_history[], review_items[], drift_events[]}
PATCH/api/v1/registry/sources/{id}            → {source, changed[]}   409=INVALID_STATUS_TRANSITION
POST /api/v1/registry/sources/{id}/probe      → {probe_run_id, cached, result{levels{...}, ...}}  429=PROBE_RATE_LIMITED
GET  /api/v1/registry/health/overview         → {totals{healthy,degraded,suspended,dead,probing}, by_domain_category[], by_organization[], top_failures[]}
GET  /api/v1/registry/health/drift            → {items[{kind,detected_at,before,after,severity}]}
GET  /api/v1/registry/independence/summary    → {naive_source_count, organization_count, primary_only_organization_count, inflation_ratio, ...}
POST /api/v1/registry/import/dry-run          → {batch_id, summary{...}, issues[], preview[], probe_tasks}
POST /api/v1/registry/import/{batch_id}/commit→ {created, updated, skipped, probe_queued}
GET  /api/v1/registry/review?state=open       → {items[], total}
POST /api/v1/registry/review/{item_id}        → {item}
错误统一：{"error":{"code","message","detail"}}；REGISTRY_DISABLED=503
```
