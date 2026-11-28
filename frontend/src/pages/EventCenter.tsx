import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { EventListItem, EventMeta, EventStats } from "../types";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

/**
 * 事件中心：事件列表 + 多维筛选 + 排序（v0.3）
 * 所有数字来自 /events 与 /events/stats，不做任何前端估算。
 */
export default function EventCenter() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [f, setF] = useState<Record<string, string>>({ sort: "recent_change", limit: "40" });
  const meta = useQuery<EventMeta>({ queryKey: ["events-meta"], queryFn: api.eventsMeta, staleTime: 600_000 });
  const stats = useQuery<EventStats>({ queryKey: ["events-stats"], queryFn: api.eventsStats, refetchInterval: 60_000 });
  const list = useQuery({
    queryKey: ["events", f],
    queryFn: () => api.events(f),
    refetchInterval: 60_000,
  });
  const cluster = useMutation({
    mutationFn: () => api.eventCluster({ limit: 40 }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["events"] });
      qc.invalidateQueries({ queryKey: ["events-stats"] });
    },
  });
  const doExport = useMutation({ mutationFn: () => api.eventExport({ limit: 0 }) });

  const set = (k: string, v: string) => setF((p) => ({ ...p, [k]: v, offset: "0" }));
  const total = list.data?.total ?? 0;
  const off = parseInt(f.offset || "0", 10);
  const lim = parseInt(f.limit || "40", 10);

  const domainOptions = useMemo(() => Object.keys(stats.data?.by_domain || {}), [stats.data]);
  const m = meta.data;

  return (
    <div className="p-4 space-y-3">
      <SectionTitle extra={
        <div className="flex items-center gap-2">
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
            onClick={() => cluster.mutate()} disabled={cluster.isPending}>
            {cluster.isPending ? "识别中…" : "识别一批新事件"}
          </button>
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
            onClick={() => doExport.mutate()} disabled={doExport.isPending}>
            {doExport.isPending ? "导出中…" : "导出全部事件档案"}
          </button>
        </div>
      }>
        事件中心
      </SectionTitle>

      {stats.data && (
        <div className="grid grid-cols-2 md:grid-cols-4 lg:grid-cols-8 gap-2">
          {[
            ["事件总数", stats.data.events],
            ["多来源事件", stats.data.events_multi_source],
            ["有实质进展", stats.data.events_with_updates],
            ["已归入事件的文章", stats.data.articles_clustered],
            ["重复转载关联", stats.data.duplicate_links],
            ["事实主张", stats.data.claims],
            ["待人工复核", stats.data.events_pending_review],
            ["关注中", stats.data.following],
          ].map(([label, val]) => (
            <div key={String(label)} className="card p-2">
              <div className="text-3xs text-ink-400">{label}</div>
              <div className="font-mono text-[15px] text-ink-800 dark:text-ink-100">{String(val)}</div>
            </div>
          ))}
        </div>
      )}

      {/* 筛选 */}
      <div className="card p-2 flex flex-wrap items-center gap-1.5 text-2xs">
        <input className="input !py-1 !w-48 text-2xs" placeholder="搜索事件标题/概述…"
          value={f.q || ""} onChange={(e) => set("q", e.target.value)} />
        <select className="input !py-1 text-2xs" value={f.domain || ""} onChange={(e) => set("domain", e.target.value)}>
          <option value="">全部领域</option>
          {domainOptions.map((d) => <option key={d} value={d}>{d}</option>)}
        </select>
        <select className="input !py-1 text-2xs" value={f.event_type || ""} onChange={(e) => set("event_type", e.target.value)}>
          <option value="">全部类型</option>
          {(m?.event_types || []).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </select>
        <select className="input !py-1 text-2xs" value={f.status || ""} onChange={(e) => set("status", e.target.value)}>
          <option value="">全部状态</option>
          {(m?.statuses || []).map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
        </select>
        <select className="input !py-1 text-2xs" value={f.sort || "recent_change"} onChange={(e) => set("sort", e.target.value)}>
          <option value="recent_change">最近变化</option>
          <option value="importance">重要性</option>
          <option value="personal">个人相关性</option>
          <option value="time">发生时间</option>
          <option value="evidence">证据充分度</option>
          <option value="updated">最近更新</option>
        </select>
        <label className="flex items-center gap-1 text-3xs text-ink-500">
          <input type="checkbox" checked={f.following_only === "true"}
            onChange={(e) => set("following_only", e.target.checked ? "true" : "")} />
          仅关注
        </label>
        <label className="flex items-center gap-1 text-3xs text-ink-500">
          <input type="checkbox" checked={f.min_sources === "2"}
            onChange={(e) => set("min_sources", e.target.checked ? "2" : "")} />
          仅多来源
        </label>
      </div>

      {cluster.data && (
        <div className="text-3xs text-ink-500">
          本轮识别：处理 {cluster.data.articles} 篇，新建 {cluster.data.created}，合并 {cluster.data.linked}，
          新进展 {cluster.data.updates}，重复 {cluster.data.duplicates}，花费 {cluster.data.credits?.toFixed(2)} credits
        </div>
      )}

      {list.isLoading && <Loading label="读取事件…" />}
      {list.error && <ErrorBox error={list.error} />}

      <div className="space-y-2">
        {(list.data?.items || []).map((e: EventListItem) => (
          <div key={e.event_id} className="card p-3 hover:border-accent/40 cursor-pointer"
            onClick={() => nav(`/events/${e.event_id}`)}>
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5 flex-wrap">
                  <span className="chip text-3xs">{e.primary_domain || "未分类"}</span>
                  <span className="chip text-3xs">{m?.event_types.find((t) => t.value === e.event_type)?.label || e.event_type}</span>
                  <span className="chip text-3xs text-accent border-accent/40">
                    {m?.statuses.find((t) => t.value === e.event_status)?.label || e.event_status}
                  </span>
                  {e.following && <span className="chip text-3xs text-amber-700 border-amber-400/50">关注</span>}
                  {e.review_status === "NEEDS_REVIEW" && (
                    <span className="chip text-3xs text-red-600 border-red-300">待复核</span>
                  )}
                </div>
                <div className="mt-1 text-[13px] font-medium text-ink-900 dark:text-ink-50 leading-snug">
                  {e.title_zh || "(无标题)"}
                </div>
                <div className="text-2xs text-ink-500 dark:text-ink-400 mt-0.5 line-clamp-2">
                  {e.summary || "—"}
                </div>
              </div>
              <div className="shrink-0 text-right text-3xs text-ink-400 space-y-0.5">
                <div className="font-mono text-[15px] text-ink-700 dark:text-ink-200 leading-none">
                  {e.global_importance != null ? Math.round(e.global_importance) : "—"}
                </div>
                <div>重要性</div>
                <div className="pt-1">
                  证据 {e.independent_source_count} 来源 / {e.article_count} 篇
                </div>
                <div>进展 {e.material_update_count} 条</div>
              </div>
            </div>
            <div className="mt-1.5 flex items-center gap-3 text-3xs text-ink-400 flex-wrap">
              <span>发生：{e.occurred_at ? e.occurred_at.slice(0, 10) : (e.occurred_precision === "UNKNOWN" ? "未知" : e.occurred_precision)}</span>
              <span>首次公开：{e.first_reported_at ? e.first_reported_at.slice(0, 10) : "—"}</span>
              <span>最近实质进展：{e.last_material_update_at ? timeAgo(e.last_material_update_at) : "—"}</span>
            </div>
          </div>
        ))}
        {(list.data?.items || []).length === 0 && !list.isLoading && (
          <div className="card p-6 text-center text-2xs text-ink-400">
            还没有事件。点右上「识别一批新事件」开始聚类（只处理有价值、有正文的文章）。
          </div>
        )}
      </div>

      {total > lim && (
        <div className="flex items-center justify-center gap-2 text-2xs">
          <button className="btn btn-ghost !py-0.5" disabled={off === 0}
            onClick={() => setF((p) => ({ ...p, offset: String(Math.max(0, off - lim)) }))}>
            上一页
          </button>
          <span className="text-ink-400 font-mono">{off + 1}–{Math.min(off + lim, total)} / {total}</span>
          <button className="btn btn-ghost !py-0.5" disabled={off + lim >= total}
            onClick={() => setF((p) => ({ ...p, offset: String(off + lim) }))}>
            下一页
          </button>
        </div>
      )}
    </div>
  );
}
