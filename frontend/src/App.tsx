import { Suspense, lazy, useState } from "react";
import { NavLink, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "./api";
import TodayIntel from "./pages/TodayIntel";
import { CommandPalette, CommandPaletteTrigger } from "./components/CommandPalette";
import { LoadingSkeleton } from "./components/UIPrimitives";
import { TABULAR_NUM_CLASS, formatCompactCount } from "./lib/format";
import { useThemeMode } from "./lib/theme";
import { EventStats, Health, HomeData } from "./types";

const Today = lazy(() => import("./pages/Today"));
const EventCenter = lazy(() => import("./pages/EventCenter"));
const EventDetail = lazy(() => import("./pages/EventDetail"));
const WeakSignals = lazy(() => import("./pages/WeakSignals"));
const Research = lazy(() => import("./pages/Research"));
const ResearchTask = lazy(() => import("./pages/ResearchTask"));
const SourceCandidates = lazy(() => import("./pages/SourceCandidates"));
// ---- v0.6 信息源注册中心族（注册中心 / 详情 / 批量导入 / 健康总览 / 人工复核）
const Registry = lazy(() => import("./pages/Registry"));
const RegistrySource = lazy(() => import("./pages/RegistrySource"));
const RegistryImport = lazy(() => import("./pages/RegistryImport"));
const RegistryHealth = lazy(() => import("./pages/RegistryHealth"));
const RegistryReview = lazy(() => import("./pages/RegistryReview"));
const Watch = lazy(() => import("./pages/Watch"));
const Latest = lazy(() => import("./pages/Latest"));
const Topics = lazy(() => import("./pages/Topics"));
const Sources = lazy(() => import("./pages/Sources"));
const Notes = lazy(() => import("./pages/Notes"));
const Collect = lazy(() => import("./pages/Collect"));
const Settings = lazy(() => import("./pages/Settings"));
const ArticleDetailPane = lazy(() => import("./components/ArticleDetail"));

interface NavItem {
  to: string;
  label: string;
  matchPrefixes?: string[];
  badge?: string;
}

interface NavGroup {
  title: string;
  items: NavItem[];
}

const NAV_GROUPS: NavGroup[] = [
  {
    title: "态势与线索",
    items: [
      { to: "/", label: "今日态势" },
      { to: "/events", label: "事件情报中心", matchPrefixes: ["/events"] },
      { to: "/signals", label: "弱信号实验室", matchPrefixes: ["/signals"], badge: "v0.5" },
    ],
  },
  {
    title: "研究与求证",
    items: [
      { to: "/research", label: "主动研究工作台", matchPrefixes: ["/research"] },
      { to: "/latest", label: "全球信息流", matchPrefixes: ["/latest", "/stream", "/article"] },
    ],
  },
  {
    title: "追踪与沉淀",
    items: [
      { to: "/watch", label: "关注与专题", matchPrefixes: ["/watch", "/topics"] },
      { to: "/notes", label: "收藏与研究笔记", matchPrefixes: ["/notes"] },
    ],
  },
  {
    title: "信源与运维",
    items: [
      { to: "/sources", label: "权威信源库", matchPrefixes: ["/sources"] },
      { to: "/collect", label: "采集与分析调度", matchPrefixes: ["/collect"] },
      { to: "/settings", label: "系统与预算设置", matchPrefixes: ["/settings"] },
    ],
  },
];

const ROUTE_TITLES: { match: (path: string) => boolean; label: string }[] = [
  { match: (p) => p === "/", label: "今日情报态势" },
  { match: (p) => p === "/home", label: "每日简报与文章准入" },
  { match: (p) => p.startsWith("/events/"), label: "事件情报档案" },
  { match: (p) => p.startsWith("/events"), label: "事件情报中心" },
  { match: (p) => p.startsWith("/signals"), label: "弱信号与机会实验室" },
  { match: (p) => p.startsWith("/research/task/"), label: "研究任务详情" },
  { match: (p) => p.startsWith("/research"), label: "主动研究工作台" },
  { match: (p) => p.startsWith("/stream") || p.startsWith("/latest"), label: "全球信息流与阅读器" },
  { match: (p) => p.startsWith("/article/"), label: "原文深度阅读" },
  { match: (p) => p.startsWith("/watch"), label: "关注与专题追踪" },
  { match: (p) => p.startsWith("/topics"), label: "专题监测规则" },
  { match: (p) => p.startsWith("/notes"), label: "收藏与研究笔记" },
  // v0.6 注册中心族标题必须排在 `/sources` 之前（首个匹配生效）
  { match: (p) => p.startsWith("/sources/registry/"), label: "信源治理详情" },
  { match: (p) => p.startsWith("/sources/registry"), label: "信息源注册中心" },
  { match: (p) => p.startsWith("/sources/import"), label: "批量导入信息源" },
  { match: (p) => p.startsWith("/sources/health"), label: "信息源健康总览" },
  { match: (p) => p.startsWith("/sources/review"), label: "信源人工复核" },
  { match: (p) => p.startsWith("/sources/candidates"), label: "发现候选信源" },
  { match: (p) => p.startsWith("/sources"), label: "权威信源库" },
  { match: (p) => p.startsWith("/collect"), label: "采集与分析调度" },
  { match: (p) => p.startsWith("/settings"), label: "系统与预算设置" },
];

function Sidebar({ isDark, onToggleTheme }: { isDark: boolean; onToggleTheme: () => void }) {
  const loc = useLocation();
  const health = useQuery<Health>({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 60_000,
  });
  const home = useQuery<HomeData>({
    queryKey: ["home", "rail"],
    queryFn: () => api.home(),
    refetchInterval: 120_000,
  });
  const evStats = useQuery<EventStats>({
    queryKey: ["events-stats"],
    queryFn: api.eventsStats,
    refetchInterval: 120_000,
  });

  const s = home.data?.stats;
  const h = health.data;
  const healthLoading = health.isLoading && !h;
  const aiReady = Boolean(h?.ai?.configured && h?.ai?.enabled);
  const aiConfiguredOnly = Boolean(h?.ai?.configured && !h?.ai?.enabled);

  return (
    <aside className="flex w-[216px] shrink-0 flex-col border-r border-slate-200/90 bg-white dark:border-slate-800 dark:bg-slate-900">
      {/* 品牌区：加载态绝不闪现假版本号 v0.2 或 AI 未配置 */}
      <div className="border-b border-slate-200/80 px-3.5 py-3 dark:border-slate-800">
        <div className="flex items-center justify-between gap-2">
          <div className="min-w-0">
            <div className="text-[13px] font-semibold tracking-tight text-slate-900 dark:text-slate-50">
              信息工作台
            </div>
            <div className="mt-0.5 text-[10px] text-slate-400 dark:text-slate-500">
              {healthLoading ? (
                <span className="inline-flex items-center gap-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500 animate-pulse dark:bg-slate-800 dark:text-slate-400">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                  连接工作台…
                </span>
              ) : health.isError ? (
                <span className="inline-flex items-center gap-1 rounded bg-rose-500/10 px-1.5 py-0.5 text-[10px] text-rose-700 dark:text-rose-300">
                  后端未连接
                </span>
              ) : (
                <span className={clsx("font-mono", TABULAR_NUM_CLASS)} title="版本号由后端 /health 上报，未上报时不做推测">
                  工作台 v{h?.version || "未上报"}
                </span>
              )}
            </div>
          </div>

          <button
            type="button"
            onClick={onToggleTheme}
            title={isDark ? "切换至浅色暖白阅读模式" : "切换至深色黑曜石盯盘模式"}
            className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-slate-50 text-slate-600 transition-colors hover:bg-slate-100 hover:text-slate-900 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
          >
            {isDark ? (
              <svg className="h-3.5 w-3.5" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <circle cx="8" cy="8" r="3" stroke="currentColor" strokeWidth="1.4" />
                <path
                  d="M8 1.5V3M8 13V14.5M1.5 8H3M13 8H14.5M3.4 3.4L4.5 4.5M11.5 11.5L12.6 12.6M12.6 3.4L11.5 4.5M4.5 11.5L3.4 12.6"
                  stroke="currentColor"
                  strokeWidth="1.35"
                  strokeLinecap="round"
                />
              </svg>
            ) : (
              <svg className="h-3.5 w-3.5" viewBox="0 0 16 16" fill="none" aria-hidden="true">
                <path
                  d="M13.2 10.2A5.5 5.5 0 0 1 5.8 2.8 5.6 5.6 0 1 0 13.2 10.2Z"
                  stroke="currentColor"
                  strokeWidth="1.4"
                  strokeLinejoin="round"
                />
              </svg>
            )}
          </button>
        </div>
      </div>

      {/* 四大工作流导航分组 */}
      <nav className="min-h-0 flex-1 overflow-y-auto px-2 py-2.5 space-y-3.5">
        {NAV_GROUPS.map((grp) => (
          <div key={grp.title}>
            <div className="mb-1 px-2 text-[10px] font-semibold uppercase tracking-wider text-slate-400 dark:text-slate-500">
              {grp.title}
            </div>
            <div className="space-y-0.5">
              {grp.items.map((n) => {
                const customActive =
                  n.to === "/"
                    ? loc.pathname === "/" || loc.pathname === "/home"
                    : (n.matchPrefixes?.some((p) => loc.pathname.startsWith(p)) ??
                      loc.pathname === n.to);
                return (
                  <NavLink
                    key={n.to}
                    to={n.to}
                    end={n.to === "/"}
                    className={() =>
                      clsx(
                        "flex items-center justify-between gap-2 rounded-md px-2.5 py-1.5 text-[12.5px] transition-colors",
                        customActive
                          ? "bg-emerald-500/10 font-medium text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                          : "text-slate-600 hover:bg-slate-100/80 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/70 dark:hover:text-slate-50",
                      )
                    }
                  >
                    <span className="flex items-center gap-2 min-w-0 truncate">
                      <span
                        className={clsx(
                          "h-1.5 w-1.5 shrink-0 rounded-full",
                          customActive
                            ? "bg-emerald-600 dark:bg-emerald-400"
                            : "bg-slate-300 dark:bg-slate-600",
                        )}
                      />
                      <span className="truncate">{n.label}</span>
                    </span>
                    {n.badge && (
                      <span className="shrink-0 rounded border border-amber-500/35 bg-amber-500/10 px-1 py-0.2 font-mono text-[9px] text-amber-700 dark:text-amber-300">
                        {n.badge}
                      </span>
                    )}
                  </NavLink>
                );
              })}
            </div>
          </div>
        ))}
      </nav>

      {/* 底部实时状态遥测（等宽数字防折行，加载态骨架） */}
      <div className="border-t border-slate-200/80 bg-slate-50/60 px-3.5 py-2.5 text-[11px] text-slate-500 dark:border-slate-800 dark:bg-slate-950/50 dark:text-slate-400 space-y-1">
        <div className="flex items-center justify-between gap-2">
          <span>今日准入 / 候选</span>
          <span className={clsx("font-mono font-medium text-slate-700 dark:text-slate-200", TABULAR_NUM_CLASS)}>
            <span className="text-emerald-600 dark:text-emerald-400">{s?.selected ?? "—"}</span>
            <span className="mx-0.5 text-slate-400">/</span>
            <span>{s?.candidates ?? "—"}</span>
          </span>
        </div>
        <div className="flex items-center justify-between gap-2">
          <span>在库文章 / 事件</span>
          {healthLoading ? (
            <span className="h-3 w-14 rounded bg-slate-200 animate-pulse dark:bg-slate-800" />
          ) : (
            <span className={clsx("font-mono text-slate-700 dark:text-slate-200", TABULAR_NUM_CLASS)}>
              {formatCompactCount(h?.counts?.articles, "—")} · {evStats.data?.events ?? "—"}
            </span>
          )}
        </div>
        <div className="flex items-center justify-between gap-2">
          <span>调度器</span>
          {healthLoading ? (
            <span className="h-3 w-12 rounded bg-slate-200 animate-pulse dark:bg-slate-800" />
          ) : (
            <span
              className={clsx(
                "inline-flex items-center gap-1 whitespace-nowrap",
                h?.scheduler?.running
                  ? "text-emerald-700 dark:text-emerald-300"
                  : "text-slate-400 dark:text-slate-500",
              )}
            >
              <span
                className={clsx(
                  "h-1.5 w-1.5 rounded-full",
                  h?.scheduler?.running ? "bg-emerald-500" : "bg-slate-400",
                )}
              />
              {h?.scheduler?.running ? "运行中" : "未启动"}
            </span>
          )}
        </div>
        <div className="flex items-center justify-between gap-2">
          <span>模型状态</span>
          {healthLoading ? (
            <span className="h-3 w-12 rounded bg-slate-200 animate-pulse dark:bg-slate-800" />
          ) : (
            <span
              className={clsx(
                "whitespace-nowrap",
                aiReady
                  ? "text-emerald-700 dark:text-emerald-300"
                  : aiConfiguredOnly
                    ? "text-amber-700 dark:text-amber-300"
                    : "text-slate-400 dark:text-slate-500",
              )}
            >
              {aiReady ? "AI 已就绪" : aiConfiguredOnly ? "已配置未启用" : "未配置"}
            </span>
          )}
        </div>
      </div>
    </aside>
  );
}

function TopBar({
  onOpenPalette,
  isDark,
  onToggleTheme,
}: {
  onOpenPalette: () => void;
  isDark: boolean;
  onToggleTheme: () => void;
}) {
  const nav = useNavigate();
  const loc = useLocation();
  const [searchText, setSearchText] = useState("");
  const currentTitle =
    ROUTE_TITLES.find((r) => r.match(loc.pathname))?.label ?? "信息工作台";

  return (
    <header className="flex h-11 shrink-0 items-center justify-between gap-3 border-b border-slate-200/90 bg-white px-4 dark:border-slate-800 dark:bg-slate-900">
      <div className="flex items-center gap-2 min-w-0">
        <span className="truncate text-xs font-medium text-slate-600 dark:text-slate-300">
          {currentTitle}
        </span>
      </div>

      <div className="flex items-center gap-2">
        <CommandPaletteTrigger onClick={onOpenPalette} className="hidden md:inline-flex shrink-0" />

        <form
          className="flex items-center gap-1.5"
          onSubmit={(e) => {
            e.preventDefault();
            const q = searchText.trim();
            if (q) nav(`/stream?q=${encodeURIComponent(q)}`);
          }}
        >
          <input
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            className="input !w-44 sm:!w-56 !py-1 text-xs"
            placeholder="全文检索（中英文）…"
          />
          <button className="btn !py-1" type="submit">
            检索
          </button>
        </form>

        <button
          type="button"
          onClick={onToggleTheme}
          title={isDark ? "切换浅色模式" : "切换深色模式"}
          className="btn !py-1 !px-2 text-[11px] hidden sm:inline-flex"
        >
          {isDark ? "浅色" : "深色"}
        </button>
      </div>
    </header>
  );
}

/** 单条信息的可直接分享链接：/article/123 */
function ArticleDeepLink() {
  const { id } = useParams();
  const nav = useNavigate();
  const n = Number(id);
  if (!n || Number.isNaN(n)) {
    return <div className="p-6 text-sm text-slate-500">无效的信息 ID：{id}</div>;
  }
  return (
    <div className="h-full bg-slate-50 dark:bg-slate-950">
      <ArticleDetailPane articleId={n} onClose={() => nav(-1)} />
    </div>
  );
}

export default function App() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const { isDark, toggleDarkLight } = useThemeMode();

  return (
    <div className="flex h-screen overflow-hidden bg-slate-50 text-slate-900 dark:bg-[#0B0F17] dark:text-slate-50">
      <Sidebar isDark={isDark} onToggleTheme={toggleDarkLight} />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar
          onOpenPalette={() => setPaletteOpen(true)}
          isDark={isDark}
          onToggleTheme={toggleDarkLight}
        />
        <main className="min-h-0 flex-1 overflow-y-auto overflow-x-hidden">
          <Suspense fallback={<div className="p-5"><LoadingSkeleton variant="detail" label="加载视图中…" /></div>}>
            <Routes>
              <Route path="/" element={<TodayIntel />} />
              <Route path="/home" element={<Today />} />
              <Route path="/events" element={<EventCenter />} />
              <Route path="/events/:id" element={<EventDetail />} />
              <Route path="/signals" element={<WeakSignals />} />
              <Route path="/research" element={<Research />} />
              <Route path="/research/task/:id" element={<ResearchTask />} />
              <Route path="/sources/candidates" element={<SourceCandidates />} />
              {/* v0.6 注册中心族：详情路由先于列表路由声明，路径互不重叠 */}
              <Route path="/sources/registry" element={<Registry />} />
              <Route path="/sources/registry/:source_id" element={<RegistrySource />} />
              <Route path="/sources/import" element={<RegistryImport />} />
              <Route path="/sources/health" element={<RegistryHealth />} />
              <Route path="/sources/review" element={<RegistryReview />} />
              <Route path="/watch" element={<Watch />} />
              <Route path="/latest" element={<Latest />} />
              <Route path="/stream" element={<Latest />} />
              <Route path="/article/:id" element={<ArticleDeepLink />} />
              <Route path="/topics" element={<Topics />} />
              <Route path="/sources" element={<Sources />} />
              <Route path="/notes" element={<Notes />} />
              <Route path="/collect" element={<Collect />} />
              <Route path="/settings" element={<Settings />} />
              <Route
                path="*"
                element={
                  <div className="p-8 text-sm text-slate-500 dark:text-slate-400">
                    页面不存在，请按 <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">K</kbd> 跳转工作台视图。
                  </div>
                }
              />
            </Routes>
          </Suspense>
        </main>
      </div>
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} searchPath="/stream" />
    </div>
  );
}
