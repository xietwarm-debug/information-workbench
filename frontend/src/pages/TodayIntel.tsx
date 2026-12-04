import { useState } from "react";
import DailyReading from "./DailyReading";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import { EventDashboard, EventStats, WeakSignalItem } from "../types";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
} from "../components/UIPrimitives";
import { EpistemicBadge, EpistemicCallout, SourceIndependenceStrip } from "../components/EvidenceBadge";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatCredits,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import {
  EVENT_CONTRIBUTION_META,
  TONE_STYLES,
  claimStatusMeta,
  eventStatusMeta,
  eventTypeMeta,
  getEnumMeta,
  weakSignalStateMeta,
} from "../lib/labels";

/**
 * 今日情报态势（/）：晨间分诊工作台
 * 严格过滤历史补采（BACKFILL）与日期未载明条目，不混入 24h 实质变化。
 */
function EventBriefing() {
  const nav = useNavigate();
  const qc = useQueryClient();

  const dash = useQuery<EventDashboard>({
    queryKey: ["event-dashboard"],
    queryFn: api.eventDashboard,
    refetchInterval: 90_000,
  });
  const stats = useQuery<EventStats>({
    queryKey: ["events-stats"],
    queryFn: api.eventsStats,
    refetchInterval: 120_000,
  });
  const signalsQ = useQuery<{ items?: WeakSignalItem[]; summary?: Record<string, unknown> }>({
    queryKey: ["signals", "today-preview"],
    queryFn: () => api.getSignals({ limit: 3 }),
    retry: false,
    staleTime: 120_000,
  });

  const brief = useMutation({
    mutationFn: () => api.eventBrief({ window_hours: 24, ai: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["event-dashboard"] });
      qc.invalidateQueries({ queryKey: ["briefs"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });

  const d = dash.data;
  const st = stats.data;
  const backfillUpdates = Number(d?.stats?.updates_backfill ?? st?.updates_backfill ?? 0);

  // 按 event_id 去重，保证每个事件在实质进展区只出现一次
  const seen = new Set<string>();
  const updates = (d?.updates || []).filter((u) => {
    if (seen.has(u.event_id)) return false;
    seen.add(u.event_id);
    return true;
  });

  const maxDomainCount = Math.max(1, ...(d?.domains || []).map((x) => x.n));
  const previewSignals = signalsQ.data?.items ?? [];

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5">
      <PageHeader
        title="今日简报"
        subtitle={
          <span className="flex flex-wrap items-center gap-2">
            <span>查看最近一天的事件、证据和仍待核实的变化。</span>
            {d?.day && (
              <span className={clsx("chip font-mono", TABULAR_NUM_CLASS)}>
                {d.day} · UTC+8
              </span>
            )}
          </span>
        }
        actions={
          <>
            <button type="button" className="btn" onClick={() => nav("/home")}>
              按日期看文章
            </button>
            <button type="button" className="btn" onClick={() => nav("/events")}>
              看事件进展
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => brief.mutate()}
              disabled={brief.isPending}
            >
              {brief.isPending ? "生成中…" : "生成 24h 事件简报"}
            </button>
          </>
        }
      />

      {brief.error && <ErrorBanner error={brief.error} onRetry={() => brief.mutate()} />}
      {brief.data && (
        <div role="status" className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700">
          {brief.data.day} 事件简报已保存。
          {brief.data.stats.new_events === 0 && brief.data.stats.material_updates === 0
            ? "当天没有符合条件的新事件或实质进展。"
            : `当天有 ${brief.data.stats.new_events} 个新事件、${brief.data.stats.material_updates} 条实质进展。`}
          {!brief.data.narrative && (brief.data.ai_status === "AI_UNAVAILABLE"
            ? "AI 不可用，本次按规则汇总。"
            : brief.data.ai_status === "AI_FAILED" ? "AI 综述生成失败，已保留规则汇总。" : "本次按规则汇总。")}
          {brief.data.stats.new_event_items?.length > 0 && (
            <ul className="mt-2 list-inside list-disc">
              {brief.data.stats.new_event_items.map((item: { event_id: string; title: string }) => (
                <li key={item.event_id}>
                  <Link className="text-emerald-700 hover:underline dark:text-emerald-400" to={`/events/${item.event_id}`}>
                    {cleanTitle(item.title)}
                  </Link>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      {dash.error && <ErrorBanner error={dash.error} onRetry={() => dash.refetch()} />}

      {/* 顶栏等宽 KPI 指标条 */}
      {stats.isLoading && !st ? (
        <LoadingSkeleton variant="metrics" rows={6} />
      ) : (
        st && (
          <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-7">
            <MetricCard
              compact
              label="在库事件"
              value={st.events}
              sublabel={`多源印证 ${st.events_multi_source}`}
              onClick={() => nav("/events")}
            />
            <MetricCard
              compact
              label="24h 新发事件"
              value={d?.new_events.length ?? 0}
              tone={(d?.new_events.length ?? 0) > 0 ? "blue" : "slate"}
              sublabel="达重要性门槛"
            />
            <MetricCard
              compact
              label="24h 实质进展"
              value={updates.length}
              tone={updates.length > 0 ? "emerald" : "slate"}
              sublabel="已剔除同源转载"
            />
            <MetricCard
              compact
              label="已分流历史补采"
              value={backfillUpdates}
              tone={backfillUpdates > 0 ? "amber" : "slate"}
              sublabel="不混入今日突发"
            />
            <MetricCard
              compact
              label="待核实主张"
              value={d?.unconfirmed.length ?? 0}
              tone={(d?.unconfirmed.length ?? 0) > 0 ? "amber" : "slate"}
              sublabel="可发起主动求证"
              onClick={() => nav("/research")}
            />
            <MetricCard
              compact
              label="重点关注中"
              value={st.following}
              tone={st.following > 0 ? "indigo" : "slate"}
              sublabel="持续盯防队列"
              onClick={() => nav("/watch")}
            />
            <MetricCard
              compact
              label="弱信号线索"
              value={signalsQ.isError ? "待启用" : previewSignals.length}
              tone="amber"
              sublabel="v0.5 机会实验室"
              onClick={() => nav("/signals")}
            />
          </div>
        )
      )}

      {backfillUpdates > 0 && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-slate-200 bg-slate-100/70 px-3 py-2 text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900/70 dark:text-slate-300">
          <EpistemicBadge level="HISTORICAL" customLabel={`已隔离 ${backfillUpdates} 条历史补采`} />
          <span>
            今日采集入库但原始发布日期早于 24 小时窗口的历史材料，已从「24h 实质进展」中严格剔除，避免误报为今日突发。
          </span>
        </div>
      )}

      {brief.data?.narrative && (
        <EpistemicCallout
          kind="ai_synthesis"
          title="事件简报综述"
          badgeExtra={
            <span className={clsx("font-mono text-[11px] text-slate-500", TABULAR_NUM_CLASS)}>
              {formatCredits(brief.data.credits).text}
            </span>
          }
        >
          <p className="whitespace-pre-line">{cleanSummary(brief.data.narrative)}</p>
        </EpistemicCallout>
      )}

      {dash.isLoading && !d ? (
        <LoadingSkeleton variant="cards" rows={4} />
      ) : (
        <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
          {/* 左侧主战场（8 列）：24h 实质进展 + 今日新发事件 */}
          <div className="space-y-4 xl:col-span-8">
            {/* 已有事件的 24h 核实实质变化 */}
            <section className="card p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
                    24h 已核实实质进展
                  </h2>
                  <p className="text-[11px] text-slate-400 dark:text-slate-500">
                    按事件归并去重；已过滤同源转载、历史补采与无日期条目
                  </p>
                </div>
                <Link to="/events" className="text-xs text-emerald-700 hover:underline dark:text-emerald-400">
                  全部事件 →
                </Link>
              </div>

              {updates.length === 0 ? (
                <EmptyState
                  compact
                  title="过去 24 小时暂无达门槛的实质进展"
                  description="系统不会用同源转载或历史补采凑数。可前往事件中心查看全部演进中事件，或在主动研究发起定向追踪。"
                  action={
                    <button type="button" className="btn" onClick={() => nav("/events")}>
                      浏览事件中心
                    </button>
                  }
                />
              ) : (
                <div className="divide-y divide-slate-100 dark:divide-slate-800">
                  {updates.map((u) => {
                    const contribMeta = getEnumMeta(EVENT_CONTRIBUTION_META, u.update_type, "实质进展");
                    const stMeta = eventStatusMeta(u.event_status);
                    const evTitle = cleanTitle(u.event_title);
                    const upTitle = cleanTitle(u.update_title);
                    const showUpSub = upTitle && upTitle !== evTitle;
                    return (
                      <div
                        key={u.update_id}
                        onClick={() => nav(`/events/${u.event_id}`)}
                        className="group cursor-pointer py-2.5 first:pt-0 last:pb-0 transition-colors hover:bg-slate-50/70 dark:hover:bg-slate-800/40 rounded-md px-2 -mx-2"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className={clsx("chip", TONE_STYLES[contribMeta.tone].badge)}>
                              {contribMeta.label}
                            </span>
                            <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>
                              {stMeta.label}
                            </span>
                            {u.primary_domain && <span className="chip">{u.primary_domain}</span>}
                          </div>
                          <div className={clsx("flex items-center gap-2 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                            <span>{u.independent_source_count} 独立源</span>
                            {u.global_importance != null && (
                              <span className="font-mono font-medium text-slate-600 dark:text-slate-300">
                                重要度 {Math.round(u.global_importance)}
                              </span>
                            )}
                            <span>
                              {u.discovered_at
                                ? formatRelativeShanghai(u.discovered_at)
                                : "日期未载明"}
                            </span>
                          </div>
                        </div>
                        <div className="mt-1 text-[13.5px] font-medium text-slate-900 group-hover:text-emerald-700 dark:text-slate-100 dark:group-hover:text-emerald-300">
                          {evTitle}
                        </div>
                        {showUpSub && (
                          <div className="mt-0.5 text-xs text-slate-600 dark:text-slate-300">
                            {upTitle}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* 今日新识别的高价值事件 */}
            <section className="card p-4">
              <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
                    24h 新发重要事件
                  </h2>
                  <p className="text-[11px] text-slate-400 dark:text-slate-500">
                    多阶段聚类识别的新事件档案，附带独立来源计数
                  </p>
                </div>
                <button
                  type="button"
                  className="btn btn-ghost !py-1 text-xs"
                  onClick={() => nav("/research")}
                >
                  发起主动研究 →
                </button>
              </div>

              {(d?.new_events || []).length === 0 ? (
                <EmptyState
                  compact
                  title="过去 24 小时未产生新的达标事件"
                  description="事件由聚类管线基于高价值带正文文章生成，绝不为了填充版面而强行拆分。"
                />
              ) : (
                <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                  {(d?.new_events || []).map((e) => {
                    const stMeta = eventStatusMeta(e.event_status);
                    const tpMeta = eventTypeMeta(e.event_type);
                    const titleClean = cleanTitle(e.title_zh);
                    const sumClean = cleanSummary(e.summary, 160);
                    const showSum = Boolean(sumClean) && sumClean !== titleClean;
                    return (
                      <div
                        key={e.event_id}
                        onClick={() => nav(`/events/${e.event_id}`)}
                        className="cursor-pointer rounded-lg border border-slate-200/90 bg-slate-50/40 p-3 transition-colors hover:border-emerald-500/40 hover:bg-white dark:border-slate-800 dark:bg-slate-950/40 dark:hover:bg-slate-900"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <div className="flex flex-wrap items-center gap-1">
                            <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>
                              {stMeta.label}
                            </span>
                            <span className={clsx("chip", TONE_STYLES[tpMeta.tone].badge)}>
                              {tpMeta.label}
                            </span>
                            {e.primary_domain && <span className="chip">{e.primary_domain}</span>}
                          </div>
                          {e.global_importance != null && (
                            <span className={clsx("font-mono text-xs font-semibold text-slate-700 dark:text-slate-200", TABULAR_NUM_CLASS)}>
                              {Math.round(e.global_importance)}
                            </span>
                          )}
                        </div>
                        <div className="mt-1.5 text-[13.5px] font-medium leading-snug text-slate-900 dark:text-slate-50">
                          {titleClean}
                        </div>
                        {showSum && (
                          <div className="mt-1 line-clamp-2 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                            {sumClean}
                          </div>
                        )}
                        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                          <SourceIndependenceStrip
                            variant="compact"
                            articleCount={e.article_count}
                            primaryMaterialCount={(e as any).primary_material_count}
                            independentSourceCount={e.independent_source_count}
                            verifiedEvidenceCount={(e as any).verified_evidence_count}
                          />
                          <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                            {e.occurred_at
                              ? `发生日 ${formatPrecisionDate(e.occurred_at, "DAY")}`
                              : e.first_reported_at
                                ? `报道日 ${formatPrecisionDate(e.first_reported_at, "DAY")}`
                                : "日期未载明"}
                          </span>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* 尚待核实主张 + 后续观察 */}
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
              <section className="card p-4">
                <div className="mb-2 flex items-center justify-between">
                  <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    待独立核实主张
                  </h2>
                  <button
                    type="button"
                    className="text-[11px] text-emerald-700 hover:underline dark:text-emerald-400"
                    onClick={() => nav("/research")}
                  >
                    去核实 →
                  </button>
                </div>
                {(d?.unconfirmed || []).length === 0 ? (
                  <div className="text-xs text-slate-400">暂无待核实主张。</div>
                ) : (
                  <div className="space-y-2">
                    {(d?.unconfirmed || []).slice(0, 5).map((u) => {
                      const cm = claimStatusMeta(u.status);
                      return (
                        <div
                          key={u.claim_id}
                          onClick={() => nav(`/events/${u.event_id}`)}
                          className="cursor-pointer rounded-md border border-slate-100 p-2 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                        >
                          <div className="flex items-center gap-1.5 mb-1">
                            <span className={clsx("chip", TONE_STYLES[cm.tone].badge)}>
                              {cm.label}
                            </span>
                            {u.claimant && (
                              <span className="truncate text-[11px] text-slate-400">
                                {u.claimant}
                              </span>
                            )}
                          </div>
                          <div className="line-clamp-2 text-xs leading-relaxed text-slate-700 dark:text-slate-200">
                            {cleanSummary(u.claim_text)}
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </section>

              <section className="card p-4">
                <h2 className="mb-2 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  后续待验证节点（仅取档案事实）
                </h2>
                {(d?.watch_next || []).length === 0 ? (
                  <div className="text-xs text-slate-400">暂无排期观察节点。</div>
                ) : (
                  <div className="space-y-2">
                    {(d?.watch_next || []).slice(0, 5).map((w) => (
                      <div
                        key={w.claim_id}
                        onClick={() => nav(`/events/${w.event_id}`)}
                        className="cursor-pointer rounded-md border border-slate-100 p-2 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                      >
                        <div className="text-xs text-slate-800 dark:text-slate-100">
                          {cleanSummary(w.claim_text)}
                        </div>
                        <div className="mt-0.5 truncate text-[11px] text-slate-400">
                          {cleanTitle(w.event_title)}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            </div>
          </div>

          {/* 右侧态势栏（4 列）：关注预警 + 弱信号预览 + 领域分布 */}
          <div className="space-y-4 xl:col-span-4">
            {/* 我的重点关注预警 */}
            <section className="card p-4">
              <div className="mb-2.5 flex items-center justify-between">
                <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  重点关注事件动态
                </h2>
                <Link to="/watch" className="text-[11px] text-emerald-700 hover:underline dark:text-emerald-400">
                  管理关注 →
                </Link>
              </div>
              {(d?.personal || []).length === 0 ? (
                <div className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
                  {(st?.following ?? 0) > 0 ? (
                    <>
                      已重点关注 <span className={clsx("font-mono font-semibold text-slate-700 dark:text-slate-200", TABULAR_NUM_CLASS)}>{st?.following}</span> 个事件，过去 24 小时暂无新增实质进展（同源转载已自动过滤）。可前往{" "}
                      <Link to="/watch" className="text-emerald-700 hover:underline dark:text-emerald-400">
                        关注与专题
                      </Link>{" "}
                      查看全部盯防档案。
                    </>
                  ) : (
                    "尚未关注任何事件。前往事件档案点击「关注事件」即可在此追踪实质变化。"
                  )}
                </div>
              ) : (
                <div className="space-y-2">
                  {(d?.personal || []).map((p) => {
                    const sm = eventStatusMeta(p.event_status);
                    return (
                      <div
                        key={p.event_id}
                        onClick={() => nav(`/events/${p.event_id}`)}
                        className="cursor-pointer rounded-md border border-slate-100 p-2.5 hover:border-emerald-500/40 dark:border-slate-800 dark:hover:bg-slate-800/50"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className={clsx("chip", TONE_STYLES[sm.tone].badge)}>{sm.label}</span>
                          {p.last_material_update_at && (
                            <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                              {formatRelativeShanghai(p.last_material_update_at)}
                            </span>
                          )}
                        </div>
                        <div className="mt-1 text-xs font-medium text-slate-800 dark:text-slate-100">
                          {cleanTitle(p.title_zh)}
                        </div>
                        <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                          {p.last_update ? cleanSummary(p.last_update, 90) : "近期暂无实质进展"}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* v0.5 弱信号与机会实验室预览卡 */}
            <section className="card border-amber-500/30 bg-amber-50/30 p-4 dark:border-amber-400/20 dark:bg-amber-950/15">
              <div className="mb-2 flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <EpistemicBadge level="WEAK_SIGNAL" customLabel="弱信号实验室" />
                  <span className="text-[10px] font-mono text-amber-700 dark:text-amber-300">v0.5</span>
                </div>
                <Link to="/signals" className="text-[11px] font-medium text-amber-700 hover:underline dark:text-amber-300">
                  进入实验室 →
                </Link>
              </div>
              {signalsQ.isLoading ? (
                <div className="text-xs text-slate-400">读取早期线索…</div>
              ) : previewSignals.length > 0 ? (
                <div className="space-y-2">
                  {previewSignals.slice(0, 3).map((sig) => {
                    const sm = weakSignalStateMeta(sig.state);
                    return (
                      <div
                        key={sig.signal_id}
                        onClick={() => nav("/signals")}
                        className="cursor-pointer rounded-md border border-amber-500/25 bg-white/80 p-2 dark:border-amber-400/20 dark:bg-slate-900/80"
                      >
                        <div className="flex items-center justify-between gap-1.5">
                          <span className={clsx("chip", TONE_STYLES[sm.tone].badge)}>
                            {sm.label}
                          </span>
                          <span className={clsx("text-[10px] font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                            正 {sig.supporting_evidence_count ?? 0} / 反 {sig.counter_evidence_count ?? 0}
                          </span>
                        </div>
                        <div className="mt-1 text-xs font-medium text-slate-800 dark:text-slate-100">
                          {cleanTitle(sig.title)}
                        </div>
                      </div>
                    );
                  })}
                </div>
              ) : (
                <div className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                  弱信号实验室从 L1/L2 低关注度一手异动中提取早期假设，并强制同步检索反向证伪证据。点击进入查看样本门槛与扫描状态。
                </div>
              )}
            </section>

            {/* 十二领域 24h 活跃度 */}
            <section className="card p-4">
              <h2 className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                领域活跃度分布（24h）
              </h2>
              {(d?.domains || []).length === 0 ? (
                <div className="text-xs text-slate-400">过去 24 小时暂无领域动态。</div>
              ) : (
                <div className="space-y-2">
                  {(d?.domains || []).map((x) => {
                    const pct = Math.max(4, Math.round((x.n / maxDomainCount) * 100));
                    return (
                      <div
                        key={x.domain}
                        onClick={() => nav(`/events?domain=${encodeURIComponent(x.domain)}`)}
                        className="cursor-pointer group"
                      >
                        <div className="flex items-center justify-between text-xs">
                          <span className="truncate text-slate-700 group-hover:text-emerald-700 dark:text-slate-200 dark:group-hover:text-emerald-300">
                            {x.domain}
                          </span>
                          <span className={clsx("font-mono text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                            {x.n} {x.high > 0 ? `(高价值 ${x.high})` : ""}
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                          <div
                            className="h-full rounded-full bg-emerald-500/75 transition-all"
                            style={{ width: `${pct}%` }}
                          />
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </div>
      )}
    </div>
  );
}

export default function TodayIntel() {
  const [expanded, setExpanded] = useState(false);
  return <>
    <DailyReading />
    <details className="desk-fold desk-brief" onToggle={e => setExpanded(e.currentTarget.open)}>
      <summary>完整事件简报与历史回顾</summary>
      {expanded && <EventBriefing />}
    </details>
  </>;
}
