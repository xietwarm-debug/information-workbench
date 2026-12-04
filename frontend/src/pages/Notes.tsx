import { useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import { ErrorBanner, LoadingSkeleton } from "../components/UIPrimitives";
import { cleanTitle, formatPrecisionDate } from "../lib/format";
import { recentReading } from "../lib/recentReading";
import type { ArticleCard, Page } from "../types";
import "../reading-desk.css";

const sections = [
  ["starred","收藏"], ["read_later","稍后阅读"], ["notes","我的笔记"],
  ["recent","最近阅读"], ["unread","未读"], ["not_interested","已屏蔽"],
];
type Note = {id: number; article_id: number | null; title: string | null; content: string; updated_at: string; archived_to?: string};

export default function Notes() {
  const [params, setParams] = useSearchParams();
  const tab = sections.find(([key]) => key === params.get("tab"))?.[0] || "starred";
  const page = Math.max(1, Math.trunc(Number(params.get("page"))) || 1);
  const navigate = useNavigate();
  const isCollection = tab !== "notes" && tab !== "recent";
  const [recent] = useState(recentReading);
  const list = useQuery<Page<ArticleCard>>({
    queryKey:["collections",tab,page], queryFn:() => api.collections({kind:tab,page,size:20}), enabled:isCollection,
  });
  const notes = useQuery<{items:Note[]}>({queryKey:["notes"], queryFn:api.notes, enabled:tab === "notes"});
  const send = useMutation({mutationFn:() => api.exportArticle({starred_only:true,limit:200})});
  const setPage = (value:number) => setParams({tab,page:String(value)});
  return <div className="desk">
    <header className="desk-mast"><h1>我的知识库</h1><Link to="/research?view=reports" className="desk-action">研究报告 ↗</Link></header>
    <nav className="desk-tabs" aria-label="知识库分类">{sections.map(([key,label]) => <button key={key} aria-pressed={tab===key} onClick={() => setParams({tab:key})}>{label}</button>)}</nav>
    {isCollection && <>
      {list.isLoading && <LoadingSkeleton variant="list" rows={3}/>}
      {list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()}/>}
      {list.data && (list.data.items.length ? <ArticleList items={list.data.items} onPreview={() => {}} onSelect={id => navigate(`/article/${id}`)}/> :
        <div className="desk-blank">{tab==="starred" ? "收藏过的文章会保存在这里。" : tab==="read_later" ? "在文章预览中点「稍后阅读」，就可以留到有空时再读。" : "这个分类还没有文章。"} <Link to="/latest">去发现文章 →</Link></div>)}
      {list.data && (page>1 || list.data.total>20) && <div className="desk-pages"><button className="btn" disabled={page<=1} onClick={() => setPage(page-1)}>上一页</button>第 {page} 页<button className="btn" disabled={page*20>=list.data.total} onClick={() => setPage(page+1)}>下一页</button></div>}
    </>}
    {tab==="notes" && <>
      {notes.isLoading && <LoadingSkeleton variant="list" rows={3}/>}
      {notes.error && <ErrorBanner error={notes.error} onRetry={() => notes.refetch()}/>}
      {notes.data && (notes.data.items.length ? notes.data.items.map(n => <details className="desk-note" key={n.id}>
        <summary>{cleanTitle(n.title, "未命名笔记")}</summary>
        <small>{formatPrecisionDate(n.updated_at)}{n.archived_to && " · 已导出"}</small>
        <p>{n.content || "这条笔记还没有内容。"}</p>{n.article_id && <Link to={`/article/${n.article_id}`}>打开关联文章 →</Link>}
      </details>) : <p className="desk-blank">阅读时记下的想法，会连同文章出处保存在这里。<Link to="/latest">选择文章 →</Link></p>)}
    </>}
    {tab==="recent" && (recent.length ? recent.map(r => <Link key={r.id} className="desk-entry desk-note" to={`/article/${r.id}`}>{r.title}<small>上次读到 {r.progress}% · {formatPrecisionDate(new Date(r.at).toISOString())}</small></Link>) : <p className="desk-blank">这个浏览器还没有阅读记录。<Link to="/latest">选择文章 →</Link></p>)}
    <details className="desk-fold mt-6"><summary>导出收藏到 Obsidian</summary><p className="desk-caption">将最多 200 篇收藏文章导出为 Markdown 文件。</p>
      <button className="btn" disabled={send.isPending} onClick={() => send.mutate()}>{send.isPending ? "正在导出…" : "导出收藏"}</button>
      {send.error && <ErrorBanner error={send.error}/>}
      {send.data && <p role="status">已导出 {send.data.written} 篇至 {send.data.dir}。跳过 {send.data.conflicts?.length ?? 0} 个已有冲突文件。</p>}
    </details>
  </div>;
}
