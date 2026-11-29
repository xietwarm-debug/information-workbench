# 信息工作台 v0.6 · 前端架构设计（信息源注册中心族页面）

> 状态：设计稿（DESIGN ONLY）。本文件只描述方案，未修改任何既有源码。
> 目标：在不重设计任何既有页面、不引入任何 UI 组件库、不新增图表库的前提下，用既有设计系统承载 v0.6 的「信息源注册中心 / 详情 / 批量导入 / 健康总览 / 人工复核」五个新页面。
> 所有被引用的范式均来自现有代码（file:line 可核对）。

---

## 1. 设计系统清单

### 1.1 颜色与 CSS 变量

主题走「双模式同一套语义令牌」：亮色 = 暖白纸张（`#F8FAFC` 画布），暗色 = 黑曜石（`#0B0F17` 画布）。变量定义在 `frontend/src/index.css:6-18`（`:root`）与 `index.css:20-32`（`html.dark`）：

| 变量 | 亮色 | 暗色 | 用途 |
|---|---|---|---|
| `--bg-canvas` | `#f8fafc` | `#0b0f17` | 页面底色（`index.css:40`） |
| `--bg-surface-1` | `#ffffff` | `#111827` | 卡片 / 侧栏 |
| `--bg-surface-2` | `#f1f5f9` | `#1e293b` | 次级分区、表头 |
| `--border-subtle` | `#e2e8f0` | `#1e293b` | 1px 描边层级 |
| `--text-primary` | `#0f172a` | `#f8fafc` | 主文本 |
| `--text-secondary` | `#475569` | `#cbd5e1` | 次级文本 |
| `--text-muted` | `#64748b` | `#94a3b8` | 弱化文本 |
| `--scrollbar-thumb` / `-hover` / `-track` | `#cbd5e1` / `#94a3b8` / 透明 | `#334155` / `#475569` / `#0b0f17` | 细滚动条（7px，`index.css:55-77`） |

业务色**不是**靠 CSS 变量，而是靠 Tailwind 语义色调表 `TONE_STYLES`（`frontend/src/lib/labels.ts:50-121`）：`emerald`（一手核实/正常）、`blue`（进展中）、`indigo`（多源印证）、`amber`（待核/预警）、`rose`（冲突/失败）、`violet`（AI 归纳）、`slate`（中性/历史）。每个 tone 提供 6 个令牌：`badge` / `solid` / `dot` / `text` / `border` / `surface`（`labels.ts:32-45`）。**新页面禁止自造颜色组合，一律 `TONE_STYLES[tone].badge`。**

`tailwind.config.js:3` 为 `darkMode: "class"`；`tailwind.config.js:13-21` 另定义 `ink/accent/signal` 调色板与 `fontSize` 扩展 `2xs`(11px)/`3xs`(10px)（`tailwind.config.js:22`）。注意：`accent`（`#2f6f5e`）等自定义色**在现有页面中几乎未被使用**，实际主色是 Tailwind 原生 `emerald-*`，新页面继续沿用 `emerald`。

### 1.2 间距、字号、圆角、描边、阴影

- 间距刻度：`p-4 lg:p-5`（文档型页面外层，`pages/Collect.tsx:93`、`pages/SourceCandidates.tsx:142`）；`p-3 / p-3.5 / p-4`（卡片内边距，`Sources.tsx:43`、`SourceCandidates.tsx:224`、`Collect.tsx:170`）；`gap-1.5 / gap-2 / gap-2.5 / gap-3`；行内 `space-y-0.5 / 1.5 / 2`。无 4 的倍数之外的自定义间距。
- 字号阶梯（全部为**任意值 px**，不写 `text-sm/xs` 以外的比例类）：页面标题 `text-[17px]`（`UIPrimitives.tsx:61`）；区块标题 `text-[11px] uppercase tracking-wider`（`ui.tsx:210`）；正文 `text-[13px] leading-relaxed`（`ui.tsx:271`）；辅助/元数据 `text-[11px]`、`text-[10.5px]`（`Sources.tsx:313`）、`text-[10px]`（chip 内）；指标数字 `text-[20px] font-mono leading-none`（`UIPrimitives.tsx:143`）。
- 圆角：`rounded-md`（按钮/输入/chip 的容器，`index.css:86,102`）、`rounded-lg`（卡片，`index.css:82`；指标卡 `UIPrimitives.tsx:119`）、`rounded-xl` 仅用于总览大卡（`UIPrimitives.tsx:836`）、`rounded` 用于内嵌小徽章。
- 描边：统一 `border border-slate-200/90 dark:border-slate-800`；分区线用 `border-b border-slate-200/80 dark:border-slate-800`（`App.tsx:120`、`UIPrimitives.tsx:49`）。**层级靠 1px 描边 + 背景微差，不靠阴影。**
- 阴影：仅 `shadow-sm`（`UIPrimitives.tsx:232`）与抽屉 `shadow-2xl`（`UIPrimitives.tsx:638`）。新页面不得新增更重的阴影。
- 数字排版铁律：`TABULAR_NUM_CLASS = "tabular-nums whitespace-nowrap"`（`lib/format.ts:27`），所有计数、分数、时间、ID 必须拼接该类，用于消灭「`L3 70\n7`」式折行（`UIPrimitives.tsx:9-11` 注释即为此缺陷记录）。

### 1.3 组件类（`@layer components`，`index.css:80-176`）

`.card`（`:81`）、`.btn` / `.btn-primary` / `.btn-ghost` / `.btn-on`（`:85-99`）、`.chip`（`:101`）、`.input`（`:105`，自带 `focus:ring-1 focus:ring-emerald-500/50`）、`.label`（`:109`）、`.prose-article`（`:113`）、`mark`（`:135`）、`.ai-block` / `.evi-block`（`:140-150`）、`.read-body-{serif|sans|s|m|l}`（`:153-170`）、`.kbd`（`:173`）。密度调整惯例为 `!py-0.5 !px-2 text-[11px]` 或 `!py-1 text-xs`（`Collect.tsx:272`、`Sources.tsx:335`）。

### 1.4 原语清单（新页面不得重复实现）

`components/ui.tsx`：

| 原语 | Props | 用法 |
|---|---|---|
| `TierBadge` | `{tier}`（`ui.tsx:29`） | `<TierBadge tier={p.tier_top} />`（`Sources.tsx:314`） |
| `ValueTierBadge` | `{tier,desc,small}`（`:43`） | 价值层级 S/A/B/C/D/U |
| `ContentKindChip` | `{kind,label}`（`:72`） | 内容类型 chip |
| `TimeStateChip` | `{state,label,reason}`（`:82`） | 时间状态 chip |
| `DomainMethodChip` | `{method}`（`:100`） | 领域判定方式 |
| `ScoreBadge` | `{score,reason,confidence}`（`:110`） | 质量分（≥70 rose / ≥45 amber / else blue） |
| `CountChip` | `{label,value,tone,title}`（`:134`） | 顶栏小计数 |
| `Empty` | `{title,hint,action}`（`:159`） | 轻量空态 |
| `Loading` | `{label}`（`:181`） | 行内加载 |
| `ErrorBox` | `{error}`（`:190`） | 内联错误块 |
| `SectionTitle` | `{children,extra}`（`:201`） | 卡片内小节标题 |
| `Highlight` | `{text,query}`（`:218`） | 搜索命中 `<mark>` |
| `Stat` | `{label,value,hint}`（`:232`） | 小指标块 |
| `AiBlock` / `AiTag` | `{title,children,tone,extra}`（`:252`）/ 无参（`:276`） | AI 结论与原文证据分色块 |
| `timeAgo` / `fmtDate` | 时间字符串（`:18`/`:22`） | 中文相对/精度时间 |

`components/UIPrimitives.tsx`：

| 原语 | Props | 用法 |
|---|---|---|
| `PageHeader` | `{eyebrow,title,subtitle,badges,actions,compact,className}`（`:37`） | 每页唯一 `h1`，`title` 自动过 `cleanTitle`（`:62`） |
| `MetricCard` | `{label,value,unit,sublabel,tone,unconfirmedNote,active,compact,onClick,title}`（`:97`） | 顶栏指标卡；`onClick` 时自动变 `<button>`（`:111`） |
| `SegmentedTabs<K>` | `{items:[{key,label,count,tone,disabled,tooltip}],value,onChange,size}`（`:194`） | 页内主视图切换，`role="tablist"`（`:210`）、`aria-selected`（`:224`） |
| `FilterChipBar<V>` | `{label,options:[{value,label,count,tone,tooltip}],value,onChange,hasActiveFilters,onReset,rightSlot}`（`:283`） | 多维筛选胶囊 + 「× 重置筛选」（`:326-334`） |
| `EmptyState` | `{kind:"empty"|"filtered"|"zero_evidence"|"unconfigured",title,description,action,secondaryAction,compact}`（`:354`） | 诚实诊断型空态 |
| `LoadingSkeleton` | `{variant:"list"|"metrics"|"detail"|"cards"|"split",rows,label}`（`:421`） | 结构对齐骨架 |
| `ErrorBanner` | `{error,title,onRetry,compact}`（`:529`） | `role="alert"`、展示 `HTTP n`（`:537`）、可重试 |
| `SlideDrawer` | `{open,onClose,title,subtitle,headerActions,footer,width:"md"|"lg"|"xl"}`（`:599`） | 右侧抽屉，Esc 关闭（`:609-619`）、`role="dialog" aria-modal`（`:631`） |
| `MasterDetailShell<T>` | `{items,getKey,selectedKey,onSelect,autoSelectFirst,masterWidthClass,masterHeader,masterFooter,renderMasterList,renderDetail,renderOverviewFallback,overviewSummary}`（`:725`） | 左列表右详情骨架，默认自动选中首项（`:747-753`） |

`components/EvidenceBadge.tsx`（详情页可直接复用）：`EpistemicBadge`（`:191`）、`QuoteMatchBadge`（`:274`）、`SourceIndependenceStrip`（`:349`）、`TimeSemanticsBar`（`:490`）、`EpistemicCallout`（`:631`）、`deriveEpistemicLevel`（`:57`）。

### 1.5 暗色模式机制

`lib/theme.ts`：`localStorage["iw-theme"]`（`:9`）+ `html.dark` class 切换（`:38-40`），并派发 `iw-theme-change` 事件（`:42`）做多组件同步；`main.tsx:17` 在启动时 `applyThemeMode(getStoredTheme())` 防止首屏闪烁；`App.tsx:368` 通过 `useThemeMode()` 取 `{mode,isDark,setTheme,toggleDarkLight}`。新页面**不需要**任何暗色适配代码，只需写 `dark:` 变体。

---

## 2. 布局与导航机制

### 2.1 应用外壳与滚动

`App.tsx:371`：`<div className="flex h-screen overflow-hidden ...">` —— 全局只有**外壳固定高**；`Sidebar` 宽 216px（`App.tsx:118` `w-[216px] shrink-0`），内部 `nav` 独立滚动（`App.tsx:175` `min-h-0 flex-1 overflow-y-auto`），底部遥测区固定（`App.tsx:227`）；`TopBar` 高 44px（`App.tsx:309` `h-11 shrink-0`）；主区域 `App.tsx:379` `min-h-0 flex-1 overflow-y-auto overflow-x-hidden`，内部 `Suspense` 骨架兜底（`App.tsx:380`）。

两种页面布局范式，新页面按需二选一（**不要新造第三种**）：

- **A 双栏固定高（主从）**：根 `flex h-full min-h-0 flex-col`，左栏 `w-[400px] shrink-0 ... overflow-y-auto`，右栏 `min-w-0 flex-1 overflow-y-auto`。实例：`Sources.tsx:190,218-220,292,357`；`SourceCandidates.tsx:118`。
- **B 文档流滚动（整页）**：根 `mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5`。实例：`Collect.tsx:93`；`SourceCandidates.tsx:142`；`Settings.tsx:94`（`max-w-[1200px]`）；`EventDetail.tsx:324`（`max-w-[1480px]` + 12 栅格）。

### 2.2 路由 / 侧栏 / 标题的声明方式（`App.tsx`）

- 页面组件**懒加载**：`const Sources = lazy(() => import("./pages/Sources"));`（`App.tsx:23`）。
- 侧栏是**唯一数据源** `NAV_GROUPS`（`App.tsx:41-72`），分组标题：态势与线索 / 研究与求证 / 追踪与沉淀 / 信源与运维（`App.tsx:64-71`）。高亮判定用 `matchPrefixes`（`App.tsx:32`、判定逻辑 `:183-187`）。
- 顶栏标题来自 `ROUTE_TITLES`（`App.tsx:74-91`），`TopBar` 用**首个匹配**（`App.tsx:305-306` `ROUTE_TITLES.find(...)`）。**顺序即优先级**：`/sources/candidates`（`:87`）必须排在 `/sources`（`:88`）之前，否则会被后者吞掉。
- **没有任何面包屑组件**：层级信息只由 `PageHeader` 的 `eyebrow`（`UIPrimitives.tsx:55-59`）+ 侧栏高亮 + 页内 `SegmentedTabs` 表达（`Sources.tsx:193-212`）。v0.6 沿用此约定，不新增 Breadcrumb。
- 路由表：`App.tsx:381-408`（含 `path="*"` 兜底，`:399-406`）。

**新增一个页面的确切改动模式（5 步，全部在 `App.tsx`）**：

```tsx
// 1) 懒加载（与 App.tsx:13-27 同风格，按字母序插入）
const SourceRegistry = lazy(() => import("./pages/SourceRegistry"));

// 2) 侧栏（若需要独立入口，插入 App.tsx:64-71 的「信源与运维」组）
{ to: "/sources/registry", label: "信息源注册中心",
  matchPrefixes: ["/sources/registry", "/sources/import", "/sources/health", "/sources/review"] }

// 3) 标题（必须插在 App.tsx:88 的 `/sources` 条目之前！）
{ match: (p) => p.startsWith("/sources/registry"), label: "信息源注册中心" },

// 4) 路由（App.tsx:381-408）
<Route path="/sources/registry" element={<SourceRegistry />} />
<Route path="/sources/registry/:source_id" element={<SourceRegistryDetail />} />

// 5) 无需改 main.tsx / index.css：QueryClient、Router、主题均已在外壳注册
```

> ⚠️ 侧栏冲突风险：既有条目 `{ to: "/sources", matchPrefixes: ["/sources"] }`（`App.tsx:67`）会对 `/sources/registry` 同样命中，造成双高亮。**v0.6 决策**：不新增侧栏条目，注册中心族页面通过「信源与运维 → 权威信源库」进入后，用页顶 `SegmentedTabs` 第二级切换（沿用 `Sources.tsx:193-216` 与 `SourceCandidates.tsx:120-140` 已有的双 Tab 范式，扩展为 5 个 Tab）。这样 `App.tsx` 只增加 5 条 `lazy`、5 条 `ROUTE_TITLES`、5 条 `<Route>`，不触碰 `NAV_GROUPS`，零高亮回归风险。

---

## 3. 数据获取与状态规范

### 3.1 `api.ts` 包装

- 基址 `const BASE = "/api/v1"`（`api.ts:1`）；统一 `req<T>(path, init?)`（`api.ts:14-37`）：默认 `Content-Type: application/json`，`!res.ok` 时解析 `body.error`/`body.detail`，抛 `ApiError(status, code, message)`（`api.ts:4-12,34`）。
- 查询串工具 `qs(params)`（`api.ts:39-48`）：自动丢弃 `undefined / null / "" / 空数组`，因此调用侧惯用 `q: q || undefined`（`Sources.tsx:156-163`）。
- 方法签名一律 `(params: Record<string, unknown>) => req<any>(...)`，写操作显式传 `method` + `JSON.stringify(payload)`（如 `api.ts:59,66-71,185-194`）。
- **`any` 返回 + `types.ts` 断言**是既有惯例：`useQuery<Page<PublisherCard>>`（`Sources.tsx:152`）、`(subs.data?.items ?? []) as Subscription[]`（`Collect.tsx:83`）。v0.6 新接口同样在 `api.ts` 用 `req<any>`，在 `types.ts` 声明 `SourceRegistryItem` 等接口。

### 3.2 查询键约定

`@tanstack/react-query` 全局默认：`staleTime: 15_000`、`retry: 1`、`refetchOnWindowFocus: false`（`main.tsx:9-13`）。键命名惯例为「资源名词 + 参数对象」：

- `["publishers", { q, domain, region, tier, sort, page }]`（`Sources.tsx:153`）
- `["publisher", active]`（`Sources.tsx:166`，`enabled: !!active`）
- `["source-candidates", status]`（`SourceCandidates.tsx:62`）
- `["facets"]` + `staleTime: 300_000`（`Sources.tsx:151`）
- 常驻轮询：`refetchInterval: 60_000`（`App.tsx:98` health）、`20_000`（`Collect.tsx:36,42`）

**v0.6 键规划**：`["source-registry", { q, group, org, status, qmin, sort, page }]`、`["source-registry-item", source_id]`、`["source-probes", source_id]`、`["source-transitions", source_id]`、`["source-drift", source_id]`、`["source-health"]`（`refetchInterval: 30_000`）、`["source-review-queue", { status }]`、`["source-import-dryrun", batchId]`。

### 3.3 三态渲染（实际写法，逐字可抄）

- 错误：`{list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()} />}`（`SourceCandidates.tsx:194`）；轻量处用 `{q.error && <ErrorBox error={q.error} />}`（`Sources.tsx:294`）。
- 加载：首屏骨架 `{list.isLoading && !list.data ? <LoadingSkeleton variant="list" rows={6} /> : ...}`（`SourceCandidates.tsx:196-197`）；指标区 `<LoadingSkeleton variant="metrics" rows={5} />`（`Collect.tsx:129`）；详情页整页 `variant="detail"`（`EventDetail.tsx:302`）。
- 空：`<EmptyState kind={status||hideHttpZero ? "filtered":"empty"} title=... description=... />`（`SourceCandidates.tsx:199-203`）——**有筛选时空态文案必须说明「是筛选导致的空」而非「没有数据」**，这是本项目的诚实性红线。
- 详情页守卫顺序固定：`isLoading → error → !data → 正常渲染`（`EventDetail.tsx:299-313`）。

### 3.4 变更与「乐观更新」

- 模式：`useMutation({ mutationFn, onSuccess: refresh })`，`refresh` 只做 `invalidateQueries`（`SourceCandidates.tsx:66-81`；`Sources.tsx:170-176`；`EventDetail.tsx:206-210`）。
- **项目内不存在 `onMutate` 乐观更新**（全仓 `*.tsx` 无 `onMutate` 命中）。v0.6 保持「提交 → invalidate → 重拉」：批量操作后以服务端返回的统计结果刷新列表，不做本地假成功。
- 危险操作（批量停用、批量批准）应有二次确认：现有代码暂无确认弹层，最接近的是 `SlideDrawer` 抽屉内确认（`UIPrimitives.tsx:599`）；v0.6 在 `BulkActionBar` 内用抽屉做「影响条数预览 + 确认」，避免引入 `window.confirm`。

### 3.5 通知机制（无全局 toast）

全仓**没有** toast / notification 库。实际做法是**页面局部消息条**：

- `const [msg, setMsg] = useState<string|null>(null)`（`Collect.tsx:30`），成功后 `setMsg(...)` 并 `qc.invalidateQueries()`（`Collect.tsx:46-53`），渲染为绿色内联条（`Collect.tsx:120-124`）。
- `Settings.tsx:25` 同法，消息放在 `PageHeader` 的 `actions` 槽位里（`Settings.tsx:99-105`）。
- `EventDetail.tsx:131` `actionMsg`，渲染为卡片内小提示（`EventDetail.tsx:419-423`）。

**v0.6 规则**：不新建全局 toast；每个页面的操作反馈沿用「局部 `msg` state + 单一绿/红条」，并把失败原因原样展示（不吞异常）。

---

## 4. 表格 / 筛选 / 分页 / 批量操作的既有范式

### 4.1 表格（`Collect.tsx:204-315`，唯一完整表格范式）

```tsx
<section className="card overflow-hidden">
  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
    <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
      常驻订阅列表（共 {items.length} 条）
    </span>
  </div>
  <div className="overflow-x-auto">
    <table className="w-full text-xs">
      <thead className="bg-slate-50 text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
        <tr>
          <th className="px-4 py-2 text-left font-medium">机构 / 渠道</th>
          ...
          <th className="px-4 py-2 text-right font-medium">操作</th>
        </tr>
      </thead>
      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
        <tr className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40"> ... </tr>
      </tbody>
    </table>
  </div>
  {/* 分页条：border-t + px-4 py-2（Collect.tsx:292-314） */}
</section>
```

要点：`text-xs` 全表；`th` 左对齐、数字/操作列 `text-right`（`Collect.tsx:222`）；首列内双层结构（主标题 `truncate font-medium` + 次行 `text-[11px] text-slate-400`，`Collect.tsx:230-237`）；单元格内数字拼 `TABULAR_NUM_CLASS`（`Collect.tsx:263`）。

**粘性表头**：现有表格无 `sticky`；仓库里唯一 sticky 实现是阅读器工具条 `sticky top-0 z-10 ... bg-white/95 backdrop-blur`（`ArticleDetail.tsx:209`）与事件页左栏 `lg:sticky lg:top-3`（`EventDetail.tsx:327`）。v0.6 注册中心长表沿用该组合写 `thead`：`sticky top-0 z-10 bg-slate-50/95 backdrop-blur dark:bg-slate-950/95`（不改共享文件，写在页面内）。

### 4.2 筛选

- 胶囊筛选：`<FilterChipBar label="状态：" value={status} onChange={...} hasActiveFilters={...} onReset={...} options={STATUS_OPTIONS.map(...)} rightSlot={<label>…<input type="checkbox"/>…</label>}/>`（`SourceCandidates.tsx:161-192`）。选项从枚举 meta 生成：`const meta = candidateStatusMeta(s); return { value: s, label: meta.label, tone: meta.tone }`（`:174-178`）。
- 下拉筛选：`<select className="input !py-1 text-[11px]">`，选项来自 facets 且带计数 `{f.value}（{f.count}）`（`Sources.tsx:232-276`），options 源为 `api.facets()`（`api.ts:64` → 后端 `backend/app/api/sources.py:323`）。
- 任一筛选变化都 `setPage(1)`（`Sources.tsx:228-230`、`SourceCandidates.tsx:166`）。
- **筛选参数是否在 URL？** 现有实现：**大部分在组件 `useState`（`Sources.tsx:135-140`）**，只有「当前选中的机构」写入 URL：`useSearchParams()` + `next.set("pub", pubId)` / `delete`，以 `{ replace: true }` 提交（`Sources.tsx:134,143-149`）；对 `sp.get("pub")` 的读取见 `:141,183`。`TopBar` 搜索也走 URL：`nav('/stream?q=...')`（`App.tsx:324`）。
- **v0.6 决策（增强而非改造）**：注册中心把**全部筛选**提升为 URL search params，键名固定 `q / group / org / status / qmin / sort / page`，仍用 `useSearchParams` 的既有写法（`{ replace: true }` 避免污染历史栈）。既有 `/sources`、`/sources/candidates` 页面不改动。

### 4.3 排序与分页

- 排序：`<select value={sort}>` 三档 `score|channels|name`（`Sources.tsx:277-285`），后端对应 `sort: str = Query("score")` 并在 SQL 层 `order_by(Publisher.score.desc().nullslast(), Publisher.name.asc())`（`backend/app/api/sources.py:37,64-69`）。**新接口的 `sort` 必须是白名单枚举字符串**，不接受任意列名。
- 分页：服务端分页用 `page/size`，`size: 40`（`Sources.tsx:162`），后端 `size: int = Query(40, ge=1, le=200)`（`sources.py:34`）；响应体 `Page<T> = {items,total,page,size,pages}`（`types.ts:176`）。分页条两种写法：紧凑型 `上一页 / {page} / {pages} / 下一页`（`Sources.tsx:331-353`），居中说明型 `第 {safePage} / {totalPages} 页（共 N 条）`（`SourceCandidates.tsx:418-440`）。
- 客户端分页（接口一次给全量时）用 `slice`：`SourceCandidates.tsx:100-102`、`Collect.tsx:85-87`。注册中心走**服务端分页**（数据量会超过 200）。

### 4.4 批量选择（现有最接近的范式）

`EventDetail.tsx:128` `const [selArticles, setSelArticles] = useState<number[]>([])`；行内复选框用 label 包裹（`EventDetail.tsx:1060-1073`），切换逻辑为不可变数组增删（`:1064-1070`）；选中数 >0 时出现操作条 `把选中的 {n} 篇拆为新事件`（`:1081-1090`）。这是全仓唯一的「多选 + 批量动作」实现，v0.6 的 `BulkActionBar` 直接照此结构，并补上：全选当页 checkbox、`Shift` 范围选择、选中数为 0 时不渲染操作条。

---

## 5. 中文化规范

- 两处字典，职责不同：
  - `frontend/src/lib/labels.ts`（1362 行）：**主字典**，枚举 → `{label, tone, desc}`（`labels.ts:23-30`），含 30+ 个 `*_META` 表（事件/主张/研究/采集/信源/弱信号等），并有扁平导出（`labels.ts:1019-1056`）、全局兜底 `GLOBAL_FALLBACK_META`（`:1065-1094`）、零裸枚举查询器 `getEnumMeta / getEnumLabel / getEnumTone`（`:1106-1158`）、快捷 Meta 函数（如 `endpointStatusMeta` `:1200`）。
  - `frontend/src/components/labels.ts`（103 行）：**早期简单映射**（`VALUE_TIER_LABEL` 等，`:9-101`），仅被 `components/ui.tsx:4-10` 引用。v0.6 **不再向此文件追加**，避免双字典分裂。
- 命名风格：常量 `SCREAMING_SNAKE_META`；键与后端枚举**原样一致**（含大小写变体，如 `ENDPOINT_STATUS_META` 同时有 `NEEDS_ADAPTER` 与 `ADAPTER_NEEDED`，`labels.ts:720-721`）；label 为 2~8 字中文短标签（「采集正常」「连续失败降级」），`desc` 为一句话解释（用于 `title` 悬浮）。色调必须取自 `SemanticTone`（`labels.ts:14-21`）。
- **新增标签的规则**（v0.6 必须遵守）：
  1. 新枚举一律在 `lib/labels.ts` 内新建 `XXX_META`，键 = 后端原值；
  2. 把该表展开进 `GLOBAL_FALLBACK_META`（`labels.ts:1065-1094` 的 `...XXX_META` 增行），否则跨表兜底失效；
  3. 增加语义快捷函数 `export const xxxStatusMeta = (v) => getEnumMeta(XXX_META, v, "中文兜底")`（参考 `:1200-1210`）；
  4. 页面**禁止**写 if/else 翻译、禁止直接渲染后端枚举（`getEnumMeta` 已做「裸大写枚举绝不外泄」保护，`labels.ts:1129-1136`）；
  5. 后端若已下发 `*_zh` 字段，优先用它（`getEnumLabel` 的 `preferredZh` 分支，`labels.ts:1147-1149`）。
- 自由文本里的枚举令牌用 `localizeTextTokens`（`labels.ts:1353-1362`）清洗（`EventDetail.tsx:73-77` 即用法）。
- 双语副标题（`eyebrow`）是既有视觉惯例，允许：`Collect.tsx:95`「订阅调度与分析队列 · COLLECTION & PIPELINE」、`Settings.tsx:96`、`SourceCandidates.tsx:145`。新页面沿用「中文短语 · ENGLISH PHRASE」格式。

### 5.1 现存英文泄漏清单（v0.6 一并修复）

| # | 位置 | 现象 | 建议 |
|---|---|---|---|
| 1 | `App.tsx:138` | 侧栏品牌副标题原样输出 `Workbench v0.5`（品牌主标题是「信息工作台」`App.tsx:124`） | 改为 `工作台 v0.5` 或 `Workbench` 保留但加中文前缀 |
| 2 | `pages/Sources.tsx:315` | 机构类型 `{p.type}` 直出英文（official/media…） | 新建 `PUBLISHER_TYPE_META` 走 `getEnumMeta` |
| 3 | `pages/Sources.tsx:317` | 国家代码 `{p.country ?? "—"}`（US/GB） | `LANGUAGE_LABEL` 式 `COUNTRY_LABEL` 映射 |
| 4 | `pages/Sources.tsx:374` | 详情页再次直出 `publisher.type` | 同上 #2 |
| 5 | `pages/Sources.tsx:376` | `{country} / {region}` 原始代码拼接 | 同 #3 |
| 6 | `pages/Sources.tsx:427` | 渠道 `{c.content_type}` 直出英文（blog/research） | 新建 `CHANNEL_CONTENT_TYPE_META` |
| 7 | `pages/Sources.tsx:214`、`:514`、`pages/Collect.tsx:187` | 中文句子里夹「Phase 1」 | 统一改「一期（Phase 1）」或全中文「一期」 |
| 8 | `pages/SourceCandidates.tsx:231` | `{c.source_tier}` 直接显示 `L1` 等原码 | 改用既有 `TierBadge`（`ui.tsx:29`） |
| 9 | `pages/SourceCandidates.tsx:189`、`:237` | 「HTTP 0」技术码直出给用户 | 改「响应为空 / 站点不可达」 |
| 10 | `pages/Collect.tsx:245,247,248` | `s.adapter.toUpperCase()`、未知 `s.collector` 直出英文枚举 | 兜底为「官方接口（自定义适配器）」+ 原文进 `title` |
| 11 | `pages/Settings.tsx:160` | 标签「API Base URL」纯英文 | 「接口基址（API Base URL）」 |
| 12 | `pages/Settings.tsx:302-303` | 「暖白纸张 (Light)」「黑曜石 (Obsidian Dark)」 | 英文括注可保留，但需与其余主题项（「跟随系统」）风格统一 |
| 13 | `pages/Settings.tsx:171-175` | 模型名英文直出（属标识符） | 前置「模型标识」并在 `title` 给中文释义 |

---

## 6. v0.6 新增页面设计方案

统一约定：五个页面共享页顶二级导航 `SegmentedTabs`（复用 `Sources.tsx:193-212` 写法），标签依次为「正式权威信源库 / 注册中心 / 批量导入 / 健康总览 / 人工复核」，切换用 `nav("/sources/…")`。为消除重复，新建 `components/source/sourceTabs.tsx` 导出 `SOURCE_TABS` 与 `<SourceTabBar value=... />`。

### 6.1 `/sources/registry` — 信息源注册中心

- 路由：`<Route path="/sources/registry" element={<SourceRegistry />} />`，文件 `pages/SourceRegistry.tsx`。
- 布局模式：**A 双栏固定高**（左列表 + 右速览），外层 `flex h-full min-h-0 flex-col`（`Sources.tsx:190`）。
- 组件树：
  ```
  SourceRegistry.tsx
  ├─ <SourceTabBar value="registry" />            components/source/sourceTabs.tsx
  ├─ 左栏 w-[440px] shrink-0 flex flex-col
  │  ├─ 筛选区：<input className="input"/> + 3×<select className="input !py-1"/>  (filters)
  │  ├─ <FilterChipBar label="状态：" .../>        UIPrimitives:283
  │  ├─ <PresenceFilterRow/>（分组/机构/质量分区间）components/source/PresenceFilterRow.tsx
  │  ├─ 列表：rows（.card 内部行，或 <table> 见 6.1 表格变体）
  │  ├─ <BulkActionBar selected count actions/>   components/source/BulkActionBar.tsx
  │  └─ 分页条                                     Sources.tsx:331-353
  └─ 右栏 flex-1 overflow-y-auto → <SourceQuickPeek/> 或 <EmptyState kind="empty"/>
  ```
- 状态与查询：`const [sp, setSp] = useSearchParams()`，键 `q/group/org/status/qmin/sort/page`（写法照 `Sources.tsx:143-149`）；`useQuery({queryKey:["source-registry", {q,group,org,status,qmin,sort,page}], queryFn: () => api.sourceRegistry({...})})`；`useQuery(["facets"])` 供分组/机构下拉（`staleTime:300_000`，`Sources.tsx:151`）；批量动作 `useMutation` + `invalidateQueries({queryKey:["source-registry"]})`。
- 三态：骨架 `<LoadingSkeleton variant="list" rows={8}/>`；错误 `<ErrorBanner error onRetry/>`；空 `<EmptyState kind={hasFilter?"filtered":"empty"}/>`（`SourceCandidates.tsx:194-203`）。
- 关键交互（键盘可达）：`/` 聚焦搜索框；`↑/↓` 在行间移动焦点（roving tabindex，行容器 `role="row"` + `tabIndex={0}`）；`Space` 切换当前行选中；`Shift+Space`/`Shift+Click` 范围选择；`Ctrl/Cmd+A` 全选当页（`preventDefault`）；`Enter` 进入 `/sources/registry/:source_id`；`Esc` 清空选择。所有操作按钮 ≥28px 高并带 `aria-label`。
- API：`GET /api/v1/sources/registry?q&group&org&status&quality_min&quality_max&sort&page&size` → `Page<SourceRegistryItem>`（`{items,total,page,size,pages}`，`types.ts:176`）；批量 `POST /api/v1/sources/registry/bulk` `{ids[], action:"enable"|"disable"|"probe"|"queue_review"}` → `{ok,failed[]}`。
- 字段：`source_id, canonical_name, name_zh, group_id, group_name, org_id, org_name, org_kind, status, quality_score, quality_dims{...}, access_mode, endpoint_count, last_probe_at, consecutive_failures, circuit_state, drift_flag, duplicate_of, updated_at`。
- 复用原语：`PageHeader, FilterChipBar, SegmentedTabs, MetricCard, LoadingSkeleton, ErrorBanner, EmptyState, ScoreBadge, TierBadge, SectionTitle`。
- 预估代码量：**380–460 行**（不含 `BulkActionBar` 90 行、`PresenceFilterRow` 110 行）。

### 6.2 `/sources/registry/:source_id` — 信源详情

- 路由：`<Route path="/sources/registry/:source_id" element={<SourceRegistryDetail />} />`，文件 `pages/SourceRegistryDetail.tsx`；`useParams()`（照 `EventDetail.tsx:120`）。
- 布局模式：**B 文档流**，`mx-auto max-w-[1480px] p-3 lg:p-4` + 12 栅格（`EventDetail.tsx:324-325`），左 2 列粘性锚点目录（`EventDetail.tsx:327-362`）+ 中 6 列主体 + 右 4 列质量/告警。
- 组件树：
  ```
  SourceRegistryDetail.tsx
  ├─ <SourceTabBar value="registry" />
  ├─ aside（lg:col-span-2 lg:sticky lg:top-3）
  │  ├─ 返回按钮 + 锚点目录（SECTIONS 常量，EventDetail.tsx:57-67 范式）
  │  └─ 操作卡：探测 / 启用禁用 / 标记复核 / 合并重复 / 导出
  ├─ 中栏 lg:col-span-6 space-y-3
  │  ├─ #identity  <SourceIdentityLayers layers/>   components/source/SourceIdentityLayers.tsx
  │  ├─ #access    <AccessModeCard/>（接入方式：RSS/API/HTML/adapter + 鉴权 + 频率）
  │  ├─ #probes    <ProbeTimeline items/>           components/source/ProbeTimeline.tsx
  │  ├─ #transitions <StatusTransitionLog items/>   components/source/StatusTransitionLog.tsx
  │  └─ #drift     <DriftAlertPanel alerts/>        components/source/DriftAlertPanel.tsx
  └─ 右栏 lg:col-span-4 space-y-3 → <QualityDimensionBars dims/>
  ```
- 状态与查询：4 个并行 `useQuery`（主档 `enabled: !!source_id`，照 `EventDetail.tsx:135-149`）：`["source-registry-item",id]`、`["source-probes",id]`、`["source-transitions",id]`、`["source-drift",id]`；操作 `useMutation` + 统一 `refresh()`（`EventDetail.tsx:206-210`）。
- 「身份六层」渲染约定：`identity_layers: [{layer:"name"|"org"|"domain"|"channel"|"endpoint"|"evidence", label, values:string[], confidence?:number, source_ref?:string}]`。缺失层**显示「该层信息尚未登记」**（`EmptyState compact`，`UIPrimitives.tsx:354`），不得用上层字段推测填充。
- 质量维度：条形（默认）——纯 `div` 宽度百分比 + `TABULAR_NUM_CLASS` 数值，颜色取 `TONE_STYLES[tone].dot/text`；雷达为**可选**手写内联 SVG（8 边形、`stroke="currentColor"`，无依赖）。**禁止引入任何图表库**（package.json 无 d3/recharts/chart.js）。
- 三态：整页 `LoadingSkeleton variant="detail"`（`EventDetail.tsx:302`）→ `ErrorBanner` → `!data` 显示「信源不存在」（`EventDetail.tsx:313` 范式）；区块级各自 `Loading`/`EmptyState compact`。
- 键盘：锚点目录为 `<a href="#id">` + `scrollIntoView({behavior:"smooth"})`（`EventDetail.tsx:343-350`，天然可 Tab 可达）；操作按钮禁用态用 `disabled`（`aria-disabled` 同步）；确认动作走 `SlideDrawer`（Esc 可退，`UIPrimitives.tsx:609-619`）+ 新增 `useFocusTrap`。
- API：`GET /sources/registry/{id}`（主档 + identity_layers + access + quality_dims）、`GET /sources/registry/{id}/probes`、`GET /sources/registry/{id}/transitions`、`GET /sources/registry/{id}/drift`；`POST /sources/registry/{id}/actions {action}`。
- 复用原语：`PageHeader`（可省，页内已有 h1）、`SectionTitle`、`ScoreBadge`、`TierBadge`、`AiBlock`（AI 摘要）、`TimeSemanticsBar`（`EvidenceBadge.tsx:490`）、`EpistemicBadge`、`SlideDrawer`、`Stat`、`CountChip`。
- 预估代码量：**560–680 行**（`SourceIdentityLayers` 130、`ProbeTimeline` 120、`StatusTransitionLog` 90、`DriftAlertPanel` 110、`QualityDimensionBars` 80）。

### 6.3 `/sources/import` — 批量导入（dry-run 优先）

- 路由：`<Route path="/sources/import" element={<SourceImport />} />`，文件 `pages/SourceImport.tsx`；布局 B（`mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5`，`Collect.tsx:93`）。
- 组件树：
  ```
  SourceImport.tsx
  ├─ <SourceTabBar value="import" />
  ├─ <PageHeader eyebrow="批量登记 · SOURCE IMPORT" ... actions={<进度 chip>}/>
  ├─ 上传卡：<input type="file" accept=".json,.csv"/> + 粘贴文本框（二次入口）+ 格式说明 <AiBlock tone="quote">
  ├─ 步骤指示（1 上传 → 2 校验 → 3 提交）用 <SegmentedTabs size="xs"/>
  ├─ <ImportDiffTable rows/>      components/source/ImportDiffTable.tsx
  │   └─ 行级状态 chip：新增 / 重复（duplicate_of）/ 冲突（字段不一致）/ 缺失必填
  └─ 提交区：<BulkActionBar>「提交 N 条（跳过 M 条）」+ 二次确认抽屉
  ```
- 状态与查询：`const [batchId,setBatchId]=useState<string|null>(null)`；`dryrun = useMutation({mutationFn: (payload)=>api.sourceImportDryRun(payload), onSuccess: r=>setBatchId(r.batch_id)})`；`commit = useMutation({mutationFn: ()=>api.sourceImportCommit({batch_id:batchId, decisions}) , onSuccess: ()=>{qc.invalidateQueries({queryKey:["source-registry"]}); setMsg(...)}})`。文件解析：**前端只做 JSON.parse / 极简 CSV 切分以预览**，权威校验以服务端 dry-run 为准。
- 三态：未上传 → `EmptyState kind="unconfigured"`「尚未选择文件」；解析中 `<LoadingSkeleton variant="list" rows={6}/>`；校验失败 `<ErrorBanner/>` + 逐行错误；校验通过 → 差异表。
- 高亮规则：新增 = `TONE_STYLES.emerald.badge`；重复 = `slate`；冲突 = `amber`（hover 展示两版本字段 diff）；缺失必填 = `rose` + 行禁用提交。全部落到 `chip`，不引入彩色整行背景（既有 UI 无此先例）。
- 键盘：`Ctrl/Cmd+Enter` 提交；`Alt+↑/↓` 在差异行间跳转；文件选择 `<input type="file">` 外包 `<label>` 使点击热区 ≥32px；表格行 `tabIndex=0`。
- API：`POST /sources/import/dry-run`（body: `{format:"json"|"csv", payload|file_base64}`）→ `{batch_id, summary{new,duplicate,conflict,missing}, rows[{row_no, raw, normalized, verdict, conflicts[], duplicate_of}]}`；`POST /sources/import/commit` `{batch_id, decisions{row_no:"accept"|"skip"|"overwrite"}}` → `{ok, created, updated, skipped, failed[]}`。
- 复用：`PageHeader, SegmentedTabs, ErrorBanner, LoadingSkeleton, EmptyState, BulkActionBar, SlideDrawer, AiBlock`。
- 预估代码量：**360–440 行**（`ImportDiffTable` 160）。

### 6.4 `/sources/health` — 健康总览（四象限）

- 路由：`<Route path="/sources/health" element={<SourceHealth />} />`，文件 `pages/SourceHealth.tsx`；布局 B。
- 组件树：
  ```
  SourceHealth.tsx
  ├─ <SourceTabBar value="health" />
  ├─ <PageHeader ... actions={<刷新/探测全部>}/>
  ├─ 顶部 4 张 <MetricCard compact/>（熔断数 / 退避中 / 失效 / 漂移）
  ├─ <HealthQuadrant quadrants/>   components/source/HealthQuadrant.tsx   ← 2×2 栅格
  │   ├─ 熔断（circuit_state=OPEN）
  │   ├─ 退避（backoff_seconds>0）
  │   ├─ 失效（连续失败≥阈值 / last_error 非空）
  │   └─ 漂移（drift_flag：选择器疑似改变 / 条目数突变）
  └─ 按机构聚合表：<table>（Collect.tsx:214-290 范式）+ 分组折叠
  ```
- 状态与查询：`useQuery({queryKey:["source-health"], queryFn: api.sourceHealth, refetchInterval: 30_000})`（轮询写法参照 `Collect.tsx:36`、`App.tsx:98`）；可按象限下钻 → `nav("/sources/registry?status=…")` 带 URL 参数（复用 6.1 的键）。
- 三态：`LoadingSkeleton variant="metrics"` + `variant="list"` 组合（`Collect.tsx:129`）；`ErrorBanner onRetry`；空态区分「确实无异常」（`kind="empty"`，文案「当前无异常信源」）与「未配置探测」（`kind="unconfigured"`）。
- 交互/键盘：象限卡为 `<button>`（点击下钻），`Enter/Space` 触发；聚合表支持 `↑/↓` 行焦点；表格外 `role="table"` 语义由原生 `table` 提供。
- API：`GET /sources/health/overview` → `{generated_at, totals{circuit_open,backoff,failed,drift}, quadrants[{key,label,tone,count,items[{source_id,canonical_name,org_name,last_error,consecutive_failures,backoff_seconds,since}]}], by_org[{org_id,org_name,total,unhealthy,drift}]}`。
- 复用：`MetricCard, SectionTitle, ErrorBanner, LoadingSkeleton, EmptyState, FilterChipBar`。
- 预估代码量：**280–340 行**（`HealthQuadrant` 120）。

### 6.5 `/sources/review` — 人工复核队列

- 路由：`<Route path="/sources/review" element={<SourceReview />} />`，文件 `pages/SourceReview.tsx`；布局 B（列表较长时切 A，建议 B + 服务端分页）。
- 组件树：
  ```
  SourceReview.tsx
  ├─ <SourceTabBar value="review" />
  ├─ <PageHeader eyebrow="人工复核 · HUMAN REVIEW" actions={<「一键标记全部通过」/>}/>
  ├─ <FilterChipBar label="复核状态：" options={PENDING/APPROVED/REJECTED/…} hasActiveFilters onReset/>
  ├─ 复核清单（.card 列，每行：来源 chip + 名称 + 触发原因 + 证据链接 + [通过][驳回][查看详情]）
  │   └─ 行内复选框（EventDetail.tsx:1060-1073 范式）
  └─ <BulkActionBar>「标记选中 N 条为已复核」+ 驳回原因输入（SlideDrawer 内）
  ```
- 状态与查询：`useQuery({queryKey:["source-review-queue", status], queryFn: ()=>api.sourceReviewQueue({status})})`；`markMut = useMutation({mutationFn:(p)=>api.sourceReviewMark(p.ids, p.verdict, p.note), onSuccess: ()=>{qc.invalidateQueries({queryKey:["source-review-queue"]}); qc.invalidateQueries({queryKey:["source-registry"]}); setMsg("已复核 N 条")}})`。
- 三态：`LoadingSkeleton variant="list" rows={6}`；`ErrorBanner`；空态 `kind={status?"filtered":"empty"}`，文案「复核队列已清空」（诚实：不显示假条目）。
- 键盘：`Space` 勾选、`Shift+Space` 范围、`Ctrl/Cmd+A` 当页全选、`Enter` 打开抽屉查看证据、`Esc` 关闭并保留选择；抽屉内 `Tab` 焦点闭环（`useFocusTrap`）。
- API：`GET /sources/review/queue?status&page&size` → `Page<SourceReviewItem>`（`{source_id, canonical_name, org_name, reason_code, reason_text, evidence_url, submitted_at, priority, verdict}`）；`POST /sources/review/mark` `{ids[], verdict:"approve"|"reject", note?}` → `{ok, updated, skipped[]}`。
- 复用：`PageHeader, FilterChipBar, SlideDrawer, BulkActionBar, EmptyState, ErrorBanner, LoadingSkeleton, ScoreBadge`。
- 预估代码量：**260–320 行**。

---

## 7. 与后端契约的对齐点

### 7.1 必须由后端确认的字段

- 信源主档：`source_id`（稳定主键）、`canonical_name`、`name_zh`、`group_id/group_name`、`org_id/org_name/org_kind`、`domain`、`status`、`status_label`（若后端能下发中文则前端优先用，见 `labels.ts:1147-1149`）、`quality_score`、`quality_dims[]{key,label,score,max_score}`、`access_mode`、`endpoint_count`、`last_probe_at`、`consecutive_failures`、`circuit_state`、`backoff_seconds`、`drift_flag`、`duplicate_of`、`updated_at`。
- 探测历史：`probes[]{probe_id, at, result:"OK"|"PARSE_ERROR"|"NETWORK_ERROR"|"AUTH_ERROR"|"EMPTY", http_status, items_found, duration_ms, note}` —— 结果枚举必须落在 `ENDPOINT_STATUS_META`（`labels.ts:715-730`）已有键内，否则新增键。
- 状态迁移：`transitions[]{from_status,to_status,at,actor:"system"|"user"|"scheduler",reason}`。
- 漂移：`drift[]{detected_at, kind:"selector_changed"|"item_count_drop"|"schema_change", detail, severity}`。
- 健康聚合：见 6.4；复核队列：见 6.5。

### 7.2 参数命名必须与既有 API 一致

现有约定（**逐字复用**）：分页 `page` / `size`（`api.publishers` → `Sources.tsx:161-162`；后端 `sources.py:34`），文本检索 `q`（`Sources.tsx:156`、`sources.py:35`），领域 `domain`、地区 `region`、等级 `tier`、机构 `pub_id`（`sources.py:35-38,198`），排序 `sort`（白名单 `score|channels|name`，`sources.py:37,64-69`），布尔 `subscribed`/`enabled`（`sources.py:38,221`）。

现有调用示例（可作为 v0.6 模板）：

```ts
// frontend/src/pages/Sources.tsx:152-164
const list = useQuery<Page<PublisherCard>>({
  queryKey: ["publishers", { q, domain, region, tier, sort, page }],
  queryFn: () => api.publishers({
    q: q || undefined, domain: domain || undefined, region: region || undefined,
    tier: tier || undefined, sort, page, size: 40,
  }),
});
```

因此 v0.6 注册中心必须写成 `GET /api/v1/sources/registry?q&group&org&status&quality_min&quality_max&sort&page&size`，**不要**用 `keyword/page_no/per_page/order_by` 等新词；`size` 上限 200（与 `Query(..., le=200)` 一致）。响应信封必须是 `{items,total,page,size,pages}`（`types.ts:176`），异常必须是 `{error:{code,message}}` 或 `{detail}`（`api.ts:23-30`）。

任务说明中的 `/api/v1/sources` 目前**并不存在**（现有只有 `/api/v1/sources/facets`，`api.ts:64` → `sources.py:323`）；若后端最终把注册中心挂在 `/sources` 下（如 `GET /sources` 直接返回注册列表），前端 API 方法名可保持 `api.sourceRegistry`，路径由 `api.ts` 内部映射，页面不受影响。

---

## 8. 可访问性与密度要求

- **最小点击区域**：图标按钮 28×28（既有基线 `h-7 w-7`，`App.tsx:148`）；表格行内文字按钮 ≥28px 高（`btn !py-0.5 !px-2 text-[11px]`，`Collect.tsx:272` 为当前最小值，新页面不得更小）；复选框 16×16 但必须用 `<label className="inline-flex items-center gap-1 cursor-pointer">` 包裹扩大热区（`EventDetail.tsx:1060-1073`）；文件上传区 ≥32px 高。
- **对比度**：正文一律 `text-slate-700`/`text-[13px]` 亮色 + `dark:text-slate-200`（`ui.tsx:271`）；彩色文字只用 `-700`（亮）/`-300`（暗），来自 `TONE_STYLES[].text`（`labels.ts:57,67,77,87,97,107,117`）；禁止用 `-400/-500` 承载正文（现仅用于 `text-slate-400` 元数据，`Sources.tsx:313`）。
- **焦点环**：`.input` 自带 `focus:ring-1 focus:ring-emerald-500/50`（`index.css:106`）；`.btn` **目前没有焦点样式**（`index.css:86`）——v0.6 新页面内所有交互元素显式加 `focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/60 focus-visible:ring-offset-1 dark:focus-visible:ring-offset-slate-900`；若统一到 `.btn`，则改 `index.css`（见第 9 节共享文件）。
- **键盘导航**：全局 `Ctrl/Cmd+K` 命令面板（`CommandPalette.tsx:220`）、`Esc` 关闭（`:223`）、`↑/↓/Enter` 列表导航（`:419-427`）是既有范式；抽屉 `Esc`（`UIPrimitives.tsx:609-619`）。新页面必须提供：可聚焦表格行、`Space` 选择、`/` 聚焦搜索、`Esc` 清空选择或关闭抽屉；并补 `role="dialog"` 内的焦点陷阱（现有 `SlideDrawer` 未做 trap，属既有缺陷，v0.6 用新 hook 补齐而不改共享组件）。
- **1366×768 可读性规则**（本项目真实分辨率）：侧栏 216px（`App.tsx:118`）+ 主区 ≈1150px；顶栏 44px（`App.tsx:309`），可视内容高 ≈724px。据此：① 表格 ≤8 列；② 首列（名称）固定 240–300px 并 `truncate`（`Collect.tsx:231` 用 `max-w-[300px]`）；③ 数字列 `text-right font-mono` + `TABULAR_NUM_CLASS`；④ 行高 28–32px（`py-1.5`/`py-2`），一屏 ≥18 行；⑤ 主从布局左栏宽 380–440px（`Sources.tsx:220` 用 400px、`MasterDetailShell` 默认 `lg:w-[380px] xl:w-[430px]`，`UIPrimitives.tsx:731`）；⑥ 详情页在 1366px 下 12 栅格取 2/6/4（`EventDetail.tsx:325-428` 同构），右栏在 `lg` 以下堆叠；⑦ 不使用水平滚动条作为主要浏览方式（`overflow-x-auto` 仅作兜底，`Collect.tsx:213`）。
- **动效克制**：仅 `transition-colors` + `animate-pulse` 骨架（`LoadingSkeleton`），无入场动画。

---

## 9. 文件所有权清单

### 9.1 新建文件（每文件单一 owner：`frontend-dev`）

| 文件 | 内容 | 预估 |
|---|---|---|
| `frontend/src/pages/SourceRegistry.tsx` | 注册中心列表页 | 380–460 |
| `frontend/src/pages/SourceRegistryDetail.tsx` | 信源详情页 | 560–680 |
| `frontend/src/pages/SourceImport.tsx` | 批量导入（dry-run） | 360–440 |
| `frontend/src/pages/SourceHealth.tsx` | 健康总览四象限 | 280–340 |
| `frontend/src/pages/SourceReview.tsx` | 人工复核队列 | 260–320 |
| `frontend/src/components/source/sourceTabs.tsx` | 五页共享二级导航 | 60 |
| `frontend/src/components/source/SourceIdentityLayers.tsx` | 身份六层 | 130 |
| `frontend/src/components/source/QualityDimensionBars.tsx` | 质量维度条形（+可选 SVG 雷达） | 80 |
| `frontend/src/components/source/ProbeTimeline.tsx` | 探测历史时间线 | 120 |
| `frontend/src/components/source/StatusTransitionLog.tsx` | 状态迁移记录 | 90 |
| `frontend/src/components/source/DriftAlertPanel.tsx` | 漂移告警 | 110 |
| `frontend/src/components/source/BulkActionBar.tsx` | 批量操作条 + 确认抽屉 | 90 |
| `frontend/src/components/source/ImportDiffTable.tsx` | 导入差异表 | 160 |
| `frontend/src/components/source/HealthQuadrant.tsx` | 四象限卡 | 120 |
| `frontend/src/components/source/PresenceFilterRow.tsx` | 分组/机构/质量分筛选行 | 110 |
| `frontend/src/components/source/useFocusTrap.ts` | 抽屉焦点陷阱 hook | 40 |

> 说明：`components/source/` 是本设计唯一的目录级新增（现有 `components/` 为扁平结构）。因其 11 个文件共享同一领域，集中放置可避免污染根目录；每个文件仍保持「单文件单 owner」。

### 9.2 需要改动的既有文件（**shared，serialize edits**：禁止并行编辑，按顺序单人改完再交付）

| 文件 | 改动内容 | 冲突风险 |
|---|---|---|
| `frontend/src/App.tsx` | 5 条 `lazy`（照 `:13-27`）+ 5 条 `ROUTE_TITLES`（**必须插在 `:88` 的 `/sources` 之前**）+ 5 条 `<Route>`（`:381-408`）；`NAV_GROUPS` 不改 | 高：多人同时插路由会冲突 |
| `frontend/src/api.ts` | 新增 `sourceRegistry / sourceRegistryItem / sourceProbes / sourceTransitions / sourceDrift / sourceRegistryBulk / sourceImportDryRun / sourceImportCommit / sourceHealth / sourceReviewQueue / sourceReviewMark`（照 `:185-197` 分组注释风格） | 中 |
| `frontend/src/types.ts` | 新增 `SourceRegistryItem / SourceIdentityLayer / SourceQualityDim / SourceProbe / SourceTransition / SourceDriftAlert / SourceHealthOverview / SourceReviewItem / SourceImportDryRun`（照 `:794-822` 风格） | 中 |
| `frontend/src/lib/labels.ts` | 新增 `SOURCE_STATUS_META / SOURCE_ACCESS_MODE_META / SOURCE_DRIFT_KIND_META / PUBLISHER_TYPE_META / CHANNEL_CONTENT_TYPE_META / COUNTRY_LABEL`，展开进 `GLOBAL_FALLBACK_META`（`:1065-1094`），加语义快捷函数（照 `:1200-1210`） | 高：全站共用字典 |
| `frontend/src/index.css`（可选） | `.btn` 增加 `focus-visible:ring-2`（`:86`），一次性修全站焦点可见性 | 高：影响所有页面 |
| `frontend/src/components/UIPrimitives.tsx`（可选） | `SegmentedTabs` 补 `←/→` roving tabindex（`:194-258`） | 中：改共享原语，需回归五处调用 |

`main.tsx`、`tailwind.config.js`、`components/ui.tsx`、`lib/theme.ts`、`lib/format.ts` **无需改动**。

### 9.3 明确不做的事

不引入任何 UI 组件库（无 shadcn/antd/MUI）、不引入图表库、不新增全局 Toast、不改造 `/sources` 与 `/sources/candidates` 的现有布局与筛选行为（英文泄漏修复属独立的文案级 PR，可在同一 owner 串行执行）。

---

_（设计稿结束。所有 file:line 引用基于当前工作树实读；v0.6 实施时若后端字段与第 7 节不一致，以第 7.1 节的字段清单反向驱动后端补齐。）_
