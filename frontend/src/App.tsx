import { Suspense, lazy, useEffect, useState } from "react";
import { Link, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";


import TodayIntel from "./pages/TodayIntel";
import { CommandPalette } from "./components/CommandPalette";
import { LoadingSkeleton } from "./components/UIPrimitives";

import { useThemeMode } from "./lib/theme";
import "./shell.css";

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

type Destination = { label: string; to: string; paths: string[] };
const sections: Destination[] = [
  { label: "今日", to: "/", paths: ["/", "/home"] },
  { label: "发现", to: "/latest", paths: ["/latest", "/stream", "/article"] },
  { label: "研究", to: "/research", paths: ["/research", "/events", "/watch", "/signals", "/topics"] },
  { label: "知识库", to: "/notes", paths: ["/notes"] },
  { label: "设置", to: "/settings", paths: ["/settings", "/sources", "/collect"] },
];
const subpages: Record<string, [string, string][]> = {
  "/research": [["/research", "任务与报告"], ["/events", "事件进展"], ["/watch", "我的关注"], ["/signals", "研究线索"], ["/topics", "追踪专题"]],
  "/settings": [["/settings", "偏好与备份"], ["/sources", "来源目录"], ["/collect", "获取新信息"]],
};

function Navigation({ openSearch, isDark, toggleTheme }: {
  openSearch: () => void; isDark: boolean; toggleTheme: () => void;
}) {
  const { pathname } = useLocation();
  const matches = (path: string) => pathname === path || pathname.startsWith(path + "/");
  const current = sections.find(section => section.paths.some(matches));
  useEffect(() => {
    document.title = current ? current.label + " · 信息工作台" : "信息工作台";
  }, [current]);
  return <>
    <header className="atlas-header">
      <Link to="/" className="atlas-brand" aria-label="信息工作台首页"><i aria-hidden="true" />信息工作台</Link>
      <nav className="atlas-nav" aria-label="主导航">
        {sections.map(section => <Link key={section.to} to={section.to}
          aria-current={section === current ? "page" : undefined}>{section.label}</Link>)}
      </nav>
      <div className="atlas-tools">
        <button type="button" onClick={openSearch} className="atlas-search">
          <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="10" cy="10" r="6.5"/><path d="m15 15 5 5"/></svg>
          搜索<kbd>Ctrl K</kbd>
        </button>
        <button type="button" className="atlas-theme" onClick={toggleTheme}
          aria-label={isDark ? "切换浅色模式" : "切换深色模式"} title={isDark ? "切换浅色模式" : "切换深色模式"}>
          <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="8"/><path fill="currentColor" stroke="none" d="M12 4a8 8 0 0 0 0 16Z"/></svg>
        </button>
      </div>
    </header>
    {current && subpages[current.to] && <nav className="atlas-subnav" aria-label={current.label + "栏目"}>
      {subpages[current.to].map(([path, label]) => <Link key={path} to={path} aria-current={matches(path) ? "page" : undefined}>{label}</Link>)}
    </nav>}
  </>;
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
      <ArticleDetailPane articleId={n} onClose={() => window.history.state?.idx > 0 ? nav(-1) : nav('/latest')} />
    </div>
  );
}

export default function App() {
  const [paletteOpen, setPaletteOpen] = useState(false);
  const { isDark, toggleDarkLight } = useThemeMode();

  return (
    <div className="atlas-shell">
      <a href="#workspace" className="atlas-skip">跳到正文</a>
      <Navigation openSearch={() => setPaletteOpen(true)} isDark={isDark} toggleTheme={toggleDarkLight} />
      <main id="workspace" tabIndex={-1} className="atlas-workspace">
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
      <CommandPalette open={paletteOpen} onOpenChange={setPaletteOpen} searchPath="/stream" />
    </div>
  );
}
