/**
 * frontend/src/pages/RegistryHealth.tsx
 *
 * /sources/health —— 信息源健康总览（四态聚合 + 开放漂移）
 *
 * 设计依据（architecture_frontend_v06.md §6.4 + api_contract_v06.md §5）：
 * - 顶部指标卡可点击下钻到注册中心（携带 status 筛选），复用 §4.2 的 URL 参数键；
 * - 按领域 / 按机构（异常优先降序）两张聚合表，数字列统一 tabular-nums；
 * - 失败 Top 榜与开放漂移事件（含 before / after 值）；
 * - 30s 轮询（沿用 Collect.tsx 的 refetchInterval 惯例）；
 * - 三态齐备：后端未启动或 503 时展示诚实错误，绝不编造健康数据。
 */

import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { FOCUS_RING, SourceTabBar, registryErrorState } from "../components/source/sourceTabs";
import { SectionTitle } from "../components/ui";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
} from "../components/UIPrimitives";
import { TABULAR_NUM_CLASS, cleanTitle, formatNumber, formatRelativeShanghai } from "../lib/format";
import {
  TONE_STYLES,
  domainCategoryMeta,
  driftKindMeta,
  healthStateMeta,
  issueSeverityMeta,
} from "../lib/labels";
import type {
  RegistryDriftEvent,
  RegistryDriftPage,
  RegistryHealthOverview,
} from "../types";

function KvChips({ data }: { data?: Record<string, unknown> | null }) {
  if (!data || Object.keys(data).length === 0) {
    return <span className="text-[11px] text-slate-400">未记录具体取值</span>;
  }
  return (
    <span className="flex flex-wrap items-center gap-1">
      {Object.entries(data).map(([k, v]) => (
        <span key={k} className="chip max-w-[220px] truncate font-mono" title={`${k}: ${String(v)}`}>
          {k}：{String(v)}
        </span>
      ))}
    </span>
  );
}

export default function RegistryHealth() {
  const nav = useNavigate();
  const [receivedAt, setReceivedAt] = useState<string | null>(null);

  const overview = useQuery<RegistryHealthOverview>({
    queryKey: ["source-health"],
    queryFn: api.registryHealth,
    refetchInterval: 30_000,
  });

  const drift = useQuery<RegistryDriftPage>({
    queryKey: ["source-drift"],
    queryFn: () => api.registryDrift({ limit: 50 }),
    refetchInterval: 60_000,
    retry: false,
  });

  useEffect(() => {
    if (overview.dataUpdatedAt) setReceivedAt(new Date().toISOString());
  }, [overview.dataUpdatedAt]);

  const totals = overview.data?.totals ?? {};
  const errState = overview.error ? registryErrorState(overview.error, "健康总览") : null;

  const orgRows = useMemo(() => {
    const rows = [...(overview.data?.by_organization ?? [])];
    // 最差优先：异常数降序，其次平均质量升序
    rows.sort((a, b) => {
      const failingDiff = (b.failing ?? 0) - (a.failing ?? 0);
      if (failingDiff !== 0) return failingDiff;
      return (a.avg_quality ?? 0) - (b.avg_quality ?? 0);
    });
    return rows;
  }, [overview.data]);

  const driftItems: RegistryDriftEvent[] = drift.data?.items ?? [];

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SourceTabBar value="health" counts={{ health: totals.sources ?? null }} />

      <div className="mx-auto w-full max-w-[1440px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="信源运行健康 · SOURCE HEALTH"
          title="信息源健康总览"
          subtitle="健康 / 降级 / 暂停 / 失效四态聚合，按领域与机构定位系统性失效，并列出开放的格式漂移事件。"
          actions={
            <>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => {
                  overview.refetch();
                  drift.refetch();
                }}
                disabled={overview.isFetching}
              >
                {overview.isFetching ? "刷新中…" : "刷新指标"}
              </button>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => nav("/sources/registry?status=degraded")}
              >
                查看降级信源
              </button>
            </>
          }
        />

        {overview.error && errState && (
          <>
            <ErrorBanner error={overview.error} title={errState.title} onRetry={() => overview.refetch()} />
            <p className="text-[11px] text-slate-500 dark:text-slate-400">{errState.hint}</p>
          </>
        )}

        {overview.isLoading && !overview.data ? (
          <>
            <LoadingSkeleton variant="metrics" rows={6} />
            <LoadingSkeleton variant="list" rows={5} />
          </>
        ) : (
          overview.data && (
            <>
              <section className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-6">
                <MetricCard
                  compact
                  label="登记信源总数"
                  value={formatNumber(totals.sources ?? 0)}
                  sublabel={
                    receivedAt
                      ? `采集于 ${formatRelativeShanghai(overview.data.generated_at ?? receivedAt)}`
                      : undefined
                  }
                  onClick={() => nav("/sources/registry")}
                  title="点击进入注册中心台账"
                />
                <MetricCard
                  compact
                  label="健康"
                  value={formatNumber(totals.healthy ?? 0)}
                  tone="emerald"
                  onClick={() => nav("/sources/registry?status=active")}
                  title="点击查看状态为「正式启用」的信源"
                />
                <MetricCard
                  compact
                  label="降级"
                  value={formatNumber(totals.degraded ?? 0)}
                  tone="amber"
                  onClick={() => nav("/sources/registry?status=degraded")}
                  title="点击查看降级信源"
                />
                <MetricCard
                  compact
                  label="暂停"
                  value={formatNumber(totals.suspended ?? 0)}
                  tone="amber"
                  onClick={() => nav("/sources/registry?status=suspended")}
                  title="点击查看人工暂停的信源"
                />
                <MetricCard
                  compact
                  label="失效"
                  value={formatNumber(totals.dead ?? 0)}
                  tone="rose"
                  onClick={() => nav("/sources/registry?status=dead")}
                  title="点击查看失效信源"
                />
                <MetricCard
                  compact
                  label="探测中"
                  value={formatNumber(totals.probing ?? 0)}
                  tone="blue"
                  sublabel={`开放漂移 ${formatNumber(overview.data.drift_open ?? 0)} 条`}
                />
              </section>

              <div className="grid gap-3 lg:grid-cols-2">
                {/* ---- 按领域 ---- */}
                <section className="card overflow-hidden">
                  <div className="border-b border-slate-200 px-3 py-2 dark:border-slate-800">
                    <SectionTitle extra={<span className="text-[10px] text-slate-400">健康率 = 健康 / 信源数</span>}>
                      按领域聚合
                    </SectionTitle>
                  </div>
                  {(overview.data.by_domain_category?.length ?? 0) === 0 ? (
                    <div className="p-3">
                      <EmptyState
                        compact
                        kind="empty"
                        title="没有领域聚合数据"
                        description="后端未返回 by_domain_category：可能尚未登记任何信源。"
                      />
                    </div>
                  ) : (
                    <div className="overflow-x-auto">
                      <table className="w-full text-xs">
                        <thead className="bg-slate-50 text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
                          <tr>
                            <th className="px-3 py-1.5 text-left font-medium">领域</th>
                            <th className="px-3 py-1.5 text-right font-medium">信源数</th>
                            <th className="px-3 py-1.5 text-right font-medium">健康</th>
                            <th className="px-3 py-1.5 text-right font-medium">降级</th>
                            <th className="px-3 py-1.5 text-left font-medium">健康率</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {(overview.data.by_domain_category ?? []).map((row) => {
                            const meta = domainCategoryMeta(row.domain_category);
                            const rate =
                              row.sources > 0 ? Math.round(((row.healthy ?? 0) / row.sources) * 100) : null;
                            return (
                              <tr key={row.domain_category} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                                <td className="px-3 py-1">
                                  <button
                                    type="button"
                                    className={clsx("chip", TONE_STYLES[meta.tone].badge, FOCUS_RING)}
                                    onClick={() =>
                                      nav(`/sources/registry?domain=${encodeURIComponent(row.domain_category)}`)
                                    }
                                    title="点击在注册中心按该领域筛选"
                                  >
                                    {meta.label}
                                  </button>
                                </td>
                                <td className={clsx("px-3 py-1 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                                  {formatNumber(row.sources)}
                                </td>
                                <td className={clsx("px-3 py-1 text-right font-mono text-emerald-700 dark:text-emerald-300", TABULAR_NUM_CLASS)}>
                                  {formatNumber(row.healthy ?? 0)}
                                </td>
                                <td className={clsx("px-3 py-1 text-right font-mono text-amber-700 dark:text-amber-300", TABULAR_NUM_CLASS)}>
                                  {formatNumber(row.degraded ?? 0)}
                                </td>
                                <td className="px-3 py-1">
                                  <div className="flex items-center gap-1.5">
                                    <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                                      <div
                                        className={clsx(
                                          "h-full rounded-full",
                                          rate === null
                                            ? "bg-slate-300 dark:bg-slate-700"
                                            : rate >= 80
                                              ? TONE_STYLES.emerald.dot
                                              : rate >= 50
                                                ? TONE_STYLES.amber.dot
                                                : TONE_STYLES.rose.dot,
                                        )}
                                        style={{ width: `${rate ?? 0}%` }}
                                      />
                                    </div>
                                    <span className={clsx("font-mono text-[10.5px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                                      {rate === null ? "—" : `${rate}%`}
                                    </span>
                                  </div>
                                </td>
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>

                {/* ---- 按机构（最差优先） ---- */}
                <section className="card overflow-hidden">
                  <div className="border-b border-slate-200 px-3 py-2 dark:border-slate-800">
                    <SectionTitle extra={<span className="text-[10px] text-slate-400">异常数降序 · 最差优先</span>}>
                      按机构聚合
                    </SectionTitle>
                  </div>
                  {orgRows.length === 0 ? (
                    <div className="p-3">
                      <EmptyState
                        compact
                        kind="empty"
                        title="没有机构聚合数据"
                        description="后端未返回 by_organization，或当前没有登记机构。"
                      />
                    </div>
                  ) : (
                    <div className="max-h-[360px] overflow-auto">
                      <table className="w-full text-xs">
                        <thead className="sticky top-0 z-10 bg-slate-50/95 text-slate-500 backdrop-blur dark:bg-slate-950/95 dark:text-slate-400">
                          <tr>
                            <th className="px-3 py-1.5 text-left font-medium">机构</th>
                            <th className="px-3 py-1.5 text-right font-medium">信源</th>
                            <th className="px-3 py-1.5 text-right font-medium">异常</th>
                            <th className="px-3 py-1.5 text-right font-medium">平均质量</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                          {orgRows.map((row) => (
                            <tr key={row.organization_id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                              <td className="px-3 py-1">
                                <div className="max-w-[240px] truncate text-slate-800 dark:text-slate-100">
                                  {cleanTitle(row.organization_name ?? row.organization_id)}
                                </div>
                                <div className="max-w-[240px] truncate font-mono text-[10px] text-slate-400">
                                  {row.organization_id}
                                </div>
                              </td>
                              <td className={clsx("px-3 py-1 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                                {formatNumber(row.sources)}
                              </td>
                              <td
                                className={clsx(
                                  "px-3 py-1 text-right font-mono",
                                  TABULAR_NUM_CLASS,
                                  (row.failing ?? 0) > 0 ? "text-rose-700 dark:text-rose-300" : "text-slate-500",
                                )}
                              >
                                {formatNumber(row.failing ?? 0)}
                              </td>
                              <td className={clsx("px-3 py-1 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                                {row.avg_quality != null ? formatNumber(row.avg_quality, 1) : "未评分"}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </section>
              </div>

              {/* ---- 失败 Top ---- */}
              <section className="card p-3.5">
                <SectionTitle
                  extra={
                    <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                      {overview.data.top_failures?.length ?? 0} 个
                    </span>
                  }
                >
                  连续失败 Top 榜
                </SectionTitle>
                {(overview.data.top_failures?.length ?? 0) === 0 ? (
                  <EmptyState
                    compact
                    kind="empty"
                    title="当前没有连续失败的信源"
                    description="全部信源最近一次探测均未出现连续失败（这是如实结果，不是空缺）。"
                  />
                ) : (
                  <ul className="space-y-1">
                    {overview.data.top_failures?.map((f) => (
                      <li
                        key={f.source_id}
                        className="rounded-md border border-slate-100 px-2.5 py-1.5 text-[11px] dark:border-slate-800"
                      >
                        <div className={clsx("flex flex-wrap items-center gap-1.5", TABULAR_NUM_CLASS)}>
                          <span className={clsx("chip", TONE_STYLES.rose.badge)}>
                            连续失败 {formatNumber(f.consecutive_failures ?? 0)}
                          </span>
                          <Link
                            className={clsx("max-w-[280px] truncate font-medium text-slate-800 hover:text-emerald-700 hover:underline dark:text-slate-100 dark:hover:text-emerald-300", FOCUS_RING)}
                            to={`/sources/registry/${encodeURIComponent(f.source_id)}`}
                          >
                            {cleanTitle(f.display_name ?? f.source_id)}
                          </Link>
                          <span className="font-mono text-[10px] text-slate-400">{f.source_id}</span>
                          {f.backoff_until && (
                            <span className={clsx("chip", TONE_STYLES.amber.badge)}>
                              退避至 {formatRelativeShanghai(f.backoff_until)}
                            </span>
                          )}
                        </div>
                        {f.last_error && (
                          <div className="mt-0.5 truncate text-rose-700 dark:text-rose-300" title={f.last_error}>
                            最近错误：{f.last_error}
                          </div>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </section>

              {/* ---- 开放漂移 ---- */}
              <section className="card p-3.5">
                <SectionTitle
                  extra={
                    <button
                      type="button"
                      className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                      onClick={() => drift.refetch()}
                      disabled={drift.isFetching}
                    >
                      {drift.isFetching ? "刷新中…" : "刷新漂移"}
                    </button>
                  }
                >
                  开放漂移事件（before → after）
                </SectionTitle>

                {drift.error && (
                  <ErrorBanner error={drift.error} title="漂移事件未能载入" onRetry={() => drift.refetch()} compact />
                )}
                {drift.isLoading && !drift.data && <LoadingSkeleton variant="list" rows={3} />}
                {!drift.isLoading && !drift.error && driftItems.length === 0 && (
                  <EmptyState
                    compact
                    kind="empty"
                    title="当前没有开放的漂移事件"
                    description="最近探测的格式、条目数、日期字段与正文长度均在基线范围内。"
                  />
                )}
                <ul className="space-y-1.5">
                  {driftItems.map((d, i) => {
                    const kind = driftKindMeta(d.kind);
                    const sev = issueSeverityMeta(d.severity);
                    return (
                      <li
                        key={`${d.drift_id ?? d.source_id ?? "d"}-${i}`}
                        className="rounded-md border border-slate-100 px-2.5 py-1.5 text-[11px] dark:border-slate-800"
                      >
                        <div className={clsx("flex flex-wrap items-center gap-1.5", TABULAR_NUM_CLASS)}>
                          <span className={clsx("chip", TONE_STYLES[kind.tone].badge)}>{kind.label}</span>
                          <span className={clsx("chip", TONE_STYLES[sev.tone].badge)}>严重度 {sev.label}</span>
                          <Link
                            className={clsx("max-w-[260px] truncate font-medium text-slate-800 hover:text-emerald-700 hover:underline dark:text-slate-100 dark:hover:text-emerald-300", FOCUS_RING)}
                            to={d.source_id ? `/sources/registry/${encodeURIComponent(d.source_id)}` : "/sources/registry"}
                          >
                            {cleanTitle(d.display_name ?? d.source_id ?? "未命名信源")}
                          </Link>
                          <span className="font-mono text-slate-500 dark:text-slate-400">
                            {d.detected_at ? formatRelativeShanghai(d.detected_at) : "时间未载明"}
                          </span>
                        </div>
                        <div className="mt-1 flex flex-wrap items-start gap-1.5">
                          <span className="text-[10px] text-slate-400">变化前</span>
                          <KvChips data={d.before ?? d.detail ?? null} />
                          <span className="text-[10px] text-slate-400">变化后</span>
                          <KvChips data={d.after ?? null} />
                        </div>
                      </li>
                    );
                  })}
                </ul>
                <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[10.5px] text-slate-400">
                  <span>状态口径：</span>
                  {["healthy", "degraded", "suspended", "dead", "probing"].map((state) => {
                    const meta = healthStateMeta(state);
                    return (
                      <span key={state} className={clsx("chip", TONE_STYLES[meta.tone].badge)} title={meta.desc}>
                        {meta.label}
                      </span>
                    );
                  })}
                </div>
              </section>
            </>
          )
        )}

        {!overview.data && !overview.isLoading && !overview.error && (
          <EmptyState
            kind="empty"
            title="暂无健康数据"
            description="后端返回了空响应：可能尚未登记任何信源或探测任务尚未运行。"
          />
        )}
      </div>
    </div>
  );
}
