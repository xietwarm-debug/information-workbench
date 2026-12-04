import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api } from "../api";
import type { ArticleCard, Page, EventDashboard } from "../types";
import ArticleList from "../components/ArticleList";
import { ErrorBanner, LoadingSkeleton } from "../components/UIPrimitives";
import { cleanTitle } from "../lib/format";
import { useControlledDomains } from "../lib/domains";
import { recentReading } from "../lib/recentReading";
import "../reading-desk.css";

export default function DailyReading() {
  const nav = useNavigate();
  const articles = useQuery<Page<ArticleCard>>({
    queryKey: ["articles", "daily-reading"],
    queryFn: () => api.articles({ material_view: "readable", unread_only: true, sort: "time", size: 3 }),
    staleTime: 60_000,
  });
  const dash = useQuery<EventDashboard>({queryKey: ["event-dashboard"], queryFn: api.eventDashboard});
  const domains = useControlledDomains();
  const reading = recentReading().find(entry => entry.progress < 100);
  const [guide, setGuide] = useState(() => {
    try { return !localStorage.getItem("iw-guide-dismissed"); } catch { return true; }
  });
  const day = new Intl.DateTimeFormat("zh-CN", { timeZone:"Asia/Shanghai", month:"long", day:"numeric", weekday:"long" }).format(new Date());
  const update = dash.data?.updates[0];
  const event = dash.data?.new_events[0];
  return <div className="desk">
    <header className="desk-mast"><div><span className="desk-date">{day}</span><h1>今日阅读</h1></div>
      <Link className="desk-action" to="/collect">获取新信息 <span aria-hidden="true">↗</span></Link></header>
    <div className="desk-layout">
      <section className="desk-edition">
        <div className="desk-section-heading"><h2>从这几篇开始</h2><Link to="/latest">全部文章 →</Link></div>
        <p className="desk-caption">按发布时间排列的未读一手材料。点标题预览摘要或正文节选。</p>
        {articles.isLoading && <LoadingSkeleton variant="list" rows={3}/>}
        {articles.error && <ErrorBanner error={articles.error} onRetry={() => articles.refetch()}/>}
        {articles.data && (articles.data.items.length ? <ArticleList items={articles.data.items} onPreview={() => {}} onSelect={id => nav(`/article/${id}`)}/> :
          <p className="desk-blank">暂时没有符合条件的未读材料。<Link to="/latest">浏览资料库 →</Link></p>)}
      </section>
      <aside className="desk-margin">
        {guide && <section className="desk-guide"><div className="desk-section-heading"><h2>第一次来？</h2>
          <button aria-label="关闭首次使用提示" onClick={() => {setGuide(false); try { localStorage.setItem("iw-guide-dismissed","1"); } catch {} }}>×</button></div>
          <p>点文章标题先看节选。遇到值得细读的材料，可以收藏，也可以留到稍后阅读。</p>
          <Link to="/latest">去发现文章 →</Link></section>}
        <section><h2>继续阅读</h2>{reading ? <Link className="desk-entry" to={`/article/${reading.id}`}>{reading.title}<small>上次读到 {reading.progress}%</small></Link> :
          <p>打开过的文章会在这里保留阅读位置。</p>}<Link to="/notes?tab=read_later">我的稍后阅读 →</Link></section>
        <section><h2>事件进展</h2>{dash.isLoading ? <p>正在读取最近进展…</p> : dash.error ? <ErrorBanner error={dash.error} onRetry={() => dash.refetch()}/> :
          update ? <Link className="desk-entry" to={`/events/${update.event_id}`}>{cleanTitle(update.update_title || update.event_title)}</Link> :
          event ? <Link className="desk-entry" to={`/events/${event.event_id}`}>{cleanTitle(event.title_zh)}</Link> : <p>过去 24 小时暂无已核实的重要变化。</p>}
          <Link to="/watch">查看我的关注 →</Link></section>
        {domains.items.length > 0 && <section><h2>探索领域</h2><div className="desk-topics">{domains.items.slice(0,5).map(f => <Link key={f.value} to={`/latest?domain=${encodeURIComponent(f.value)}`}>{f.value}</Link>)}</div></section>}
      </aside>
    </div>
  </div>;
}
