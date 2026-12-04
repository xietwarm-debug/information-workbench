import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import clsx from "clsx";
import { looksLikeHostname } from "../lib/domains";
import { api } from "../api";
import { EventListItem, EventMeta, EventStats } from "../types";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SegmentedTabs,
} from "../components/UIPrimitives";
import { SourceIndependenceStrip, TimeSemanticsBar } from "../components/EvidenceBadge";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatCredits,
} from "../lib/format";
import {
  EVENT_REVIEW_STATUS_META,
  TONE_STYLES,
  eventStatusMeta,
  eventTypeMeta,
  getEnumMeta,
} from "../lib/labels";

/**
 * 事件情报中心（/events）
 * 紧凑水平筛选工具栏 + 四维独立性漏斗 + 零裸露英文枚举
 */
export default function EventCenter() {
  const qc = useQueryClient();
  const [sp] = useSearchParams();
  const [f, setF] = useState<Record<string, string>>(() => ({
    sort: "recent_change",
    limit: "40",
    domain: sp.get("domain") || "",
  }));

  const meta = useQuery<EventMeta>({
    queryKey: ["events-meta"],
    queryFn: api.eventsMeta,
    staleTime: 600_000,
  });
  const stats = useQuery<EventStats>({
    queryKey: ["events-stats"],
    queryFn: api.eventsStats,
    refetchInterval: 60_000,
  });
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
  const resetFilters = () => setF({ sort: "recent_change", limit: "40" });
  const hasFilters = Boolean(
    f.q || f.domain || f.event_type || f.status || f.following_only || f.min_sources,
  );

  const total = list.data?.total ?? 0;
  const off = parseInt(f.offset || "0", 10);
  const lim = parseInt(f.limit || "40", 10);

  const domainOptions = useMemo(() => Object.keys(stats.data?.by_domain || {}).filter(domain => !looksLikeHostname(domain)), [stats.data]);
  const m = meta.data;
  const st = stats.data;

  return (
    <div className="mx-auto max-w-[1200px] space-y-4 p-4 lg:p-5">
      <PageHeader
        title="事件进展"
        subtitle="选一个事件，按时间查看进展和相关报道。"
        actions={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => cluster.mutate()}
              disabled={cluster.isPending}
            >
              {cluster.isPending ? "识别聚类中…" : "识别一批新事件"}
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => doExport.mutate()}
              disabled={doExport.isPending}
            >
              {doExport.isPending ? "导出中…" : "导出全部档案"}
            </button>
          </>
        }
      />

      {/* 等宽指标栏 */}
      {st && <details className="atlas-disclosure"><summary>事件档案统计</summary>
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-8">
          <MetricCard compact label="事件总数" value={st.events} />
          <MetricCard compact label="多源印证" value={st.events_multi_source} tone="indigo" />
          <MetricCard compact label="有实质进展" value={st.events_with_updates} tone="emerald" />
          <MetricCard compact label="归并文章数" value={st.articles_clustered} />
          <MetricCard compact label="折叠转载" value={st.duplicate_links} />
          <MetricCard compact label="事实主张" value={st.claims} tone="blue" />
          <MetricCard
            compact
            label="待人工复核"
            value={st.events_pending_review}
            tone={st.events_pending_review > 0 ? "amber" : "slate"}
          />
          <MetricCard
            compact
            label="重点关注"
            value={st.following}
            tone={st.following > 0 ? "indigo" : "slate"}
          />
        </div>
      </details>}

      {/* 紧凑水平筛选工具栏（杜绝 100% 宽度纵向堆叠下拉框） */}
      <div className="card p-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <input
            aria-label="搜索事件" className="input !w-56 !py-1 text-xs"
            placeholder="搜索事件标题 / 概述…"
            value={f.q || ""}
            onChange={(e) => set("q", e.target.value)}
          />
          <select
            className="input !w-auto min-w-[116px] !py-1 text-xs"
            aria-label="事件领域" value={f.domain || ""}
            onChange={(e) => set("domain", e.target.value)}
          >
            <option value="">全部领域</option>
            {domainOptions.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
          <SegmentedTabs
            size="xs"
            value={
              f.following_only === "true"
                ? "following"
                : f.min_sources === "2"
                  ? "multi"
                  : "all"
            }
            onChange={(v) => {
              if (v === "following") {
                setF((p) => ({ ...p, following_only: "true", min_sources: "", offset: "0" }));
              } else if (v === "multi") {
                setF((p) => ({ ...p, min_sources: "2", following_only: "", offset: "0" }));
              } else {
                setF((p) => ({ ...p, min_sources: "", following_only: "", offset: "0" }));
              }
            }}
            items={[
              { key: "all", label: "全部" },
              { key: "multi", label: "仅多源印证" },
              { key: "following", label: "仅我关注" },
            ]}
          />

          {hasFilters && (
            <button
              type="button"
              className="btn btn-ghost !py-1 text-xs text-slate-500"
              onClick={resetFilters}
            >
              × 重置筛选
            </button>
          )}
        </div>
        <details className="event-more"><summary>类型、状态与排序</summary><div>          <select
            className="input !w-auto min-w-[124px] !py-1 text-xs"
            aria-label="事件类型" value={f.event_type || ""}
            onChange={(e) => set("event_type", e.target.value)}
          >
            <option value="">全部事件类型</option>
            {(m?.event_types || []).map((t) => (
              <option key={t.value} value={t.value}>
                {eventTypeMeta(t.value).label}
              </option>
            ))}
          </select>
          <select
            className="input !w-auto min-w-[116px] !py-1 text-xs"
            aria-label="事件状态" value={f.status || ""}
            onChange={(e) => set("status", e.target.value)}
          >
            <option value="">全部演进状态</option>
            {Array.from(
              new Map(
                (m?.statuses || []).map((t) => [eventStatusMeta(t.value).label, t]),
              ).values(),
            ).map((t) => (
              <option key={t.value} value={t.value}>
                {eventStatusMeta(t.value).label}
              </option>
            ))}
          </select>
          <select
            className="input !w-auto min-w-[116px] !py-1 text-xs"
            aria-label="事件排序" value={f.sort || "recent_change"}
            onChange={(e) => set("sort", e.target.value)}
          >
            <option value="recent_change">按最近变化</option>
            <option value="importance">按全局重要度</option>
            <option value="personal">按个人相关性</option>
            <option value="time">按发生时间</option>
            <option value="evidence">按证据充分度</option>
            <option value="updated">按最近更新</option>
          </select>

        </div></details>
      </div>

      {(cluster.error || doExport.error) && <ErrorBanner error={cluster.error || doExport.error} />}
      {cluster.data && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200">
          本轮聚类完成：处理 {cluster.data.articles} 篇，新建事件 {cluster.data.created}，并入{" "}
          {cluster.data.linked}，实质进展 {cluster.data.updates}，折叠重复 {cluster.data.duplicates}
          ，消耗 {formatCredits(cluster.data.credits).text}
        </div>
      )}

      {doExport.data && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200">
          已导出事件档案至 Obsidian 目录（共处理 {doExport.data.exported ?? doExport.data.count ?? "全部"} 条）。
        </div>
      )}

      {list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()} />}

      {list.isLoading && !list.data ? (
        <LoadingSkeleton variant="list" rows={6} />
      ) : (list.data?.items || []).length === 0 ? (
        <EmptyState
          kind={hasFilters ? "filtered" : "empty"}
          title={hasFilters ? "当前筛选条件下没有匹配事件" : "暂未建立事件档案"}
          description="事件由增量聚类管线基于高价值带正文文章生成。你可以放宽筛选条件，或点击右上「识别一批新事件」。"
          action={
            hasFilters ? (
              <button type="button" className="btn" onClick={resetFilters}>
                重置筛选
              </button>
            ) : (
              <button type="button" className="btn btn-primary" onClick={() => cluster.mutate()}>
                识别一批新事件
              </button>
            )
          }
        />
      ) : (
        <div className="space-y-2.5">
          {(list.data?.items || []).map((e: EventListItem) => {
            const typeMeta = eventTypeMeta(e.event_type);
            const statusMeta = eventStatusMeta(e.event_status);
            const reviewMeta = getEnumMeta(EVENT_REVIEW_STATUS_META, e.review_status, "自动聚类");
            const cleanEventTitle = cleanTitle(e.title_zh, "（未命名事件）");
            const cleanEventSummary = cleanSummary(e.summary, 220);
            const showSummary =
              Boolean(cleanEventSummary) && cleanEventSummary !== cleanEventTitle;

            return (
              <div
                key={e.event_id}

                className="event-row"
              >
                <div className="flex flex-col gap-3 sm:flex-row sm:items-start sm:justify-between">
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {e.primary_domain && <span className="chip">{e.primary_domain}</span>}
                      <span className={clsx("chip", TONE_STYLES[typeMeta.tone].badge)}>
                        {typeMeta.label}
                      </span>
                      <span className={clsx("chip", TONE_STYLES[statusMeta.tone].badge)}>
                        {statusMeta.label}
                      </span>
                      {e.following && (
                        <span className={clsx("chip", TONE_STYLES.amber.badge)}>★ 已关注</span>
                      )}
                      {e.review_status === "NEEDS_REVIEW" && (
                        <span className={clsx("chip", TONE_STYLES[reviewMeta.tone].badge)}>
                          {reviewMeta.label}
                        </span>
                      )}

                    </div>

                    <h3 className="mt-1.5 text-[14.5px] font-semibold leading-snug text-slate-900 dark:text-slate-50">
                      <Link to={`/events/${e.event_id}`}>{cleanEventTitle}</Link>
                    </h3>

                    {showSummary && (
                      <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                        {cleanEventSummary}
                      </p>
                    )}

                    <details className="event-evidence"><summary>来源与时间依据</summary><div className="mt-2.5 flex flex-wrap items-center gap-2.5">
                      <SourceIndependenceStrip
                        variant="compact"
                        articleCount={e.article_count}
                        primaryMaterialCount={e.primary_material_count}
                dedupedMaterialCount={e.deduped_material_count}
                analysisMaterialCount={e.analysis_material_count}
                unknownRoleMaterialCount={e.unknown_role_material_count}
                        independentSourceCount={e.independent_source_count}
                independentOrganizationCount={e.independent_organization_count}
                        verifiedEvidenceCount={e.verified_evidence_count}
                      />
                      <TimeSemanticsBar
                        variant="compact"
                        occurred_at={e.occurred_at}
                        occurred_precision={e.occurred_precision}
                        published_at={e.first_reported_at}
                        published_precision={e.first_reported_at ? "DAY" : "UNKNOWN"}
                        last_material_update_at={e.last_material_update_at}
                      />
                    </div></details>
                  </div>

                  <div className="flex shrink-0 items-center gap-3 sm:flex-col sm:items-end sm:gap-1 sm:text-right">
                    <div>
                      <div className={clsx("font-mono text-lg font-semibold leading-none text-slate-800 dark:text-slate-100", TABULAR_NUM_CLASS)}>
                        {e.global_importance != null ? Math.round(e.global_importance) : "—"}
                      </div>
                      <div className="mt-0.5 text-[10px] text-slate-400">重要度</div>
                    </div>
                    <div className={clsx("text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                      实质进展 {e.material_update_count} · 主张 {e.claim_count}
                    </div>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}

      {total > lim && (
        <div className="flex items-center justify-center gap-3 pt-1 text-xs">
          <button
            type="button"
            className="btn !py-1"
            disabled={off === 0}
            onClick={() => setF((p) => ({ ...p, offset: String(Math.max(0, off - lim)) }))}
          >
            上一页
          </button>
          <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
            {off + 1}–{Math.min(off + lim, total)} / {total}
          </span>
          <button
            type="button"
            className="btn !py-1"
            disabled={off + lim >= total}
            onClick={() => setF((p) => ({ ...p, offset: String(off + lim) }))}
          >
            下一页
          </button>
        </div>
      )}
    </div>
  );
}
