import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import { ErrorBanner, LoadingSkeleton } from "../components/UIPrimitives";
import { formatPrecisionDate } from "../lib/format";

function ReportBody({ markdown }: { markdown: string }) {
  const header = markdown.match(/^---\r?\n([\s\S]*?)\r?\n---(?:\r?\n|$)/);
  const body = markdown.slice(header?.[0].length || 0);
  return <div className="desk-report-text">
    {body.split(/\r?\n/).map((line, index) => {
      if (/^#{1,6}\s/.test(line)) return <h3 key={index}>{line.replace(/^#{1,6}\s+/, "")}</h3>;
      return <div key={index}>{line || <br/>}</div>;
    })}
    {header && <details><summary>报告归档信息</summary><pre>{header[1]}</pre></details>}
  </div>;
}

export default function ReportShelf() {
  const [page,setPage] = useState(1);
  const [id,setId] = useState("");
  const list = useQuery({queryKey:["saved-reports",page],queryFn:() => api.savedReports(page)});
  const full = useQuery({queryKey:["saved-report",id],queryFn:() => api.savedReport(id),enabled:!!id});
  return <section className="desk-reports">
    {list.isLoading && <LoadingSkeleton variant="list" rows={3}/>}
    {list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()}/>}
    {list.data?.total===0 && <p className="desk-blank">还没有保存的研究报告。打开已有任务，即可根据任务中的证据生成报告。</p>}
    {list.data?.items.map(r => <article key={r.report_id} className="desk-note">
      <button className="desk-report-title" aria-expanded={r.report_id===id} onClick={() => setId(id===r.report_id ? "" : r.report_id)}>{r.title || "未命名报告"}</button>
      <small>{formatPrecisionDate(r.created_at)}{r.review_status==="NEEDS_REVIEW" || r.taxonomy_version!=="v0.6.4" ? " · 历史报告待复核" : ""}</small>
      {r.report_id===id && <>{full.isLoading && <p role="status">正在读取报告…</p>}{full.error && <ErrorBanner error={full.error} onRetry={() => full.refetch()}/>}
        {full.data && <><ReportBody markdown={full.data.markdown || "这份报告没有保存正文。"}/><Link to={`/research/task/${encodeURIComponent(r.task_id)}`}>查看研究任务与证据 →</Link></>}</>}
    </article>)}
    {list.data && list.data.total>20 && <div className="desk-pages"><button className="btn" disabled={page===1} onClick={() => setPage(page-1)}>上一页</button>第 {page} 页<button className="btn" disabled={page*20>=list.data.total} onClick={() => setPage(page+1)}>下一页</button></div>}
  </section>;
}
