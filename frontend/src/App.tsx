import { NavLink, Route, Routes, useLocation, useNavigate, useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import Today from "./pages/Today";
import TodayIntel from "./pages/TodayIntel";
import EventCenter from "./pages/EventCenter";
import EventDetail from "./pages/EventDetail";
import Research from "./pages/Research";
import ResearchTask from "./pages/ResearchTask";
import SourceCandidates from "./pages/SourceCandidates";
import Watch from "./pages/Watch";
import Latest from "./pages/Latest";
import Topics from "./pages/Topics";
import Sources from "./pages/Sources";
import Notes from "./pages/Notes";
import Collect from "./pages/Collect";
import Settings from "./pages/Settings";
import ArticleDetailPane from "./components/ArticleDetail";
import { Health, HomeData } from "./types";

const NAV = [
  { to: "/", label: "今日情报", icon: "◉" },
  { to: "/events", label: "事件中心", icon: "◈" },
  { to: "/research", label: "主动研究", icon: "◐" },
  { to: "/latest", label: "最新信息", icon: "▤" },
  { to: "/watch", label: "关注与研究", icon: "◍" },
  { to: "/sources", label: "信源库", icon: "▦" },
  { to: "/notes", label: "收藏与笔记", icon: "★" },
  { to: "/collect", label: "采集与分析", icon: "⚙" },
  { to: "/settings", label: "系统设置", icon: "⋯" },
];

function Sidebar() {
  const health = useQuery<Health>({
    queryKey: ["health"], queryFn: api.health, refetchInterval: 60_000,
  });
  // 首页计数直接取自今日情报准入结果（不再用 /dashboard 的"大数字"）
  const home = useQuery<HomeData>({
    queryKey: ["home", "rail"], queryFn: () => api.home(), refetchInterval: 120_000,
  });
  const s = home.data?.stats;
  return (
    <aside className="w-[212px] shrink-0 border-r border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col">
      <div className="px-4 py-3.5 border-b border-ink-100 dark:border-ink-800">
        <div className="text-[13px] font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          信息工作台
        </div>
        <div className="text-3xs text-ink-400 mt-0.5">
          Information Workbench v{health.data?.version ?? "0.2"}
        </div>
      </div>
      <nav className="flex-1 py-2">
        {NAV.map((n) => (
          <NavLink key={n.to} to={n.to} end={n.to === "/"}
            className={({ isActive }) =>
              `flex items-center gap-2 px-4 py-1.5 text-[13px] transition-colors
               ${isActive
                ? "bg-accent-mute/70 dark:bg-accent/10 text-accent dark:text-accent-soft font-medium border-r-2 border-accent"
                : "text-ink-600 dark:text-ink-300 hover:bg-ink-50 dark:hover:bg-ink-800"}`}>
            <span className="w-3 text-center text-2xs opacity-60">{n.icon}</span>
            {n.label}
          </NavLink>
        ))}
      </nav>
      <div className="px-4 py-3 border-t border-ink-100 dark:border-ink-800 text-3xs text-ink-400 space-y-1">
        <div className="flex justify-between">
          <span>今日入选</span>
          <span className="font-mono text-accent">{s?.selected ?? "—"}</span>
        </div>
        <div className="flex justify-between">
          <span>今日候选</span><span className="font-mono">{s?.candidates ?? "—"}</span>
        </div>
        <div className="flex justify-between">
          <span>待判断</span><span className="font-mono">{s?.pending ?? "—"}</span>
        </div>
        <div className="flex justify-between">
          <span>信息总量</span><span className="font-mono">{health.data?.counts?.articles ?? "—"}</span>
        </div>
        <div className="flex justify-between items-center">
          <span>调度器</span>
          <span className={health.data?.scheduler?.running ? "text-accent" : "text-ink-400"}>
            {health.data?.scheduler?.running ? "运行中" : "未启动"}
          </span>
        </div>
        <div className="flex justify-between items-center">
          <span>AI</span>
          <span className={health.data?.ai?.configured && health.data?.ai?.enabled
            ? "text-accent" : "text-ink-400"}>
            {health.data?.ai?.configured
              ? (health.data.ai.enabled ? "已启用" : "已配置未启用") : "未配置"}
          </span>
        </div>
      </div>
    </aside>
  );
}

function TopBar() {
  const nav = useNavigate();
  const loc = useLocation();
  return (
    <header className="h-11 shrink-0 border-b border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex items-center px-4 gap-3">
      <div className="text-2xs text-ink-400">
        {NAV.find((n) => (n.to === "/" ? loc.pathname === "/" : loc.pathname.startsWith(n.to)))?.label
          ?? "信息工作台"}
      </div>
      <form className="ml-auto flex items-center gap-1.5" onSubmit={(e) => {
        e.preventDefault();
        const fd = new FormData(e.currentTarget);
        const q = String(fd.get("q") || "").trim();
        if (q) nav(`/latest?q=${encodeURIComponent(q)}`);
      }}>
        <input name="q" className="input !w-64 !py-1 text-xs" placeholder="搜索标题 / 正文 / 机构（中英文）" />
        <button className="btn" type="submit">搜索</button>
      </form>
    </header>
  );
}

/** 单条信息的可直接分享链接：/article/123 */
function ArticleDeepLink() {
  const { id } = useParams();
  const nav = useNavigate();
  const n = Number(id);
  if (!n || Number.isNaN(n)) {
    return <div className="p-6 text-sm text-ink-500">无效的信息 id：{id}</div>;
  }
  return (
    <div className="h-full bg-ink-50 dark:bg-ink-950">
      <ArticleDetailPane articleId={n} onClose={() => nav(-1)} />
    </div>
  );
}

export default function App() {
  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main className="min-h-0 flex-1 overflow-hidden">
          <Routes>
            <Route path="/" element={<TodayIntel />} />
            <Route path="/home" element={<Today />} />
            <Route path="/events" element={<EventCenter />} />
            <Route path="/events/:id" element={<EventDetail />} />
            <Route path="/research" element={<Research />} />
            <Route path="/research/task/:id" element={<ResearchTask />} />
            <Route path="/sources/candidates" element={<SourceCandidates />} />
            <Route path="/watch" element={<Watch />} />
            <Route path="/latest" element={<Latest />} />
            <Route path="/article/:id" element={<ArticleDeepLink />} />
            <Route path="/topics" element={<Topics />} />
            <Route path="/sources" element={<Sources />} />
            <Route path="/notes" element={<Notes />} />
            <Route path="/collect" element={<Collect />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<div className="p-6 text-sm text-ink-500">页面不存在</div>} />
          </Routes>
        </main>
      </div>
    </div>
  );
}
