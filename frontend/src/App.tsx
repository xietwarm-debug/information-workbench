import { NavLink, Outlet, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "./api";
import Today from "./pages/Today";
import Latest from "./pages/Latest";
import Topics from "./pages/Topics";
import Sources from "./pages/Sources";
import Notes from "./pages/Notes";
import Collect from "./pages/Collect";
import Settings from "./pages/Settings";

const NAV = [
  { to: "/", label: "今日情报", icon: "◉" },
  { to: "/latest", label: "最新信息", icon: "▤" },
  { to: "/topics", label: "关注主题", icon: "◇" },
  { to: "/sources", label: "信源库", icon: "▦" },
  { to: "/notes", label: "收藏与笔记", icon: "★" },
  { to: "/collect", label: "采集管理", icon: "⚙" },
  { to: "/settings", label: "系统设置", icon: "⋯" },
];

function Sidebar() {
  const health = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 60_000 });
  const d = useQuery({ queryKey: ["dashboard-side"], queryFn: api.dashboard, refetchInterval: 120_000 });
  const c = d.data?.counts;
  return (
    <aside className="w-[212px] shrink-0 border-r border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 flex flex-col">
      <div className="px-4 py-3.5 border-b border-ink-100 dark:border-ink-800">
        <div className="text-[13px] font-semibold tracking-tight text-ink-900 dark:text-ink-50">
          信息工作台
        </div>
        <div className="text-3xs text-ink-400 mt-0.5">Information Workbench v{health.data?.version ?? "0.2"}</div>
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
          <span>信息</span><span className="font-mono">{c?.articles ?? "—"}</span>
        </div>
        <div className="flex justify-between">
          <span>24h 新增</span><span className="font-mono">{c?.last_24h_collected ?? "—"}</span>
        </div>
        <div className="flex justify-between">
          <span>启用订阅</span><span className="font-mono">{c?.active_subscriptions ?? "—"}</span>
        </div>
        <div className="flex justify-between items-center">
          <span>调度器</span>
          <span className={health.data?.scheduler?.running ? "text-accent" : "text-ink-400"}>
            {health.data?.scheduler?.running ? "运行中" : "未启动"}
          </span>
        </div>
        <div className="flex justify-between items-center">
          <span>AI</span>
          <span className={health.data?.ai?.configured ? "text-accent" : "text-ink-400"}>
            {health.data?.ai?.configured ? "已配置" : "未配置"}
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

export default function App() {
  return (
    <div className="flex h-screen overflow-hidden">
      <Sidebar />
      <div className="flex min-w-0 flex-1 flex-col">
        <TopBar />
        <main className="min-h-0 flex-1 overflow-hidden">
          <Routes>
            <Route path="/" element={<Today />} />
            <Route path="/latest" element={<Latest />} />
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
