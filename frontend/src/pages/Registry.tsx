/**
 * frontend/src/pages/Registry.tsx
 *
 * /sources/registry —— 信息源注册中心（列表）
 *
 * 设计依据（research/v0.6/source_engineering/_notes/architecture_frontend_v06.md §6.1）：
 * - 布局范式 B（文档流整页滚动），复用既有 .card / 表格范式（Collect.tsx:204-315）；
 * - 全部筛选条件写入 URL search params（q / status / domain / access / tier / org / review / sort / page），
 *   使用 `{ replace: true }` 避免污染浏览器历史栈；
 * - 服务端分页（page / page_size，契约 §1），分面计数来自响应体 `facets`；
 * - 批量选择 + 批量探测（POST /registry/probe-batch），提交后仅 invalidate 重拉，不做本地假成功；
 * - 三态（加载 / 空 / 错误）齐备，并区分「筛选导致的空」与「注册中心确实没有信源」。
 */

import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import {
  FOCUS_RING,
  SourceTabBar,
  registryErrorState,
} from "../components/source/sourceTabs";
import { ScoreBadge, SectionTitle } from "../components/ui";
import {
  EmptyState,
  ErrorBanner,
  FilterChipBar,
  LoadingSkeleton,
  PageHeader,
} from "../components/UIPrimitives";
import { TABULAR_NUM_CLASS, cleanTitle, formatNumber, formatRelativeShanghai } from "../lib/format";
import {
  TONE_STYLES,
  accessModeMeta,
  domainCategoryMeta,
  endpointKindMeta,
  observedFormatMeta,
  qualityTierMeta,
  sourceStatusMeta,
} from "../lib/labels";
import type {
  RegistryOrganizationItem,
  RegistrySourceItem,
  RegistrySourcePage,
} from "../types";

const PAGE_SIZE = 25;

const STATUS_VALUES = [
  "candidate",
  "probed",
  "verified",
  "active",
  "degraded",
  "suspended",
  "dead",
  "retired",
] as const;

const SORT_OPTIONS: { value: string; label: string }[] = [
  { value: "quality_desc", label: "质量分从高到低" },
  { value: "quality_asc", label: "质量分从低到高" },
  { value: "name_asc", label: "名称 A→Z" },
  { value: "updated_desc", label: "最近更新优先" },
  { value: "status_asc", label: "按治理状态排序" },
  { value: "probe_desc", label: "最近探测优先" },
];

/** HTTP 状态码的中文解释（绝不把「HTTP 0」这类技术码直出给用户） */
function httpStatusLabel(code?: number | null): { text: string; tone: "emerald" | "rose" | "slate" } {
  if (code === null || code === undefined) return { text: "未记录响应码", tone: "slate" };
  if (code === 0) return { text: "响应为空", tone: "rose" };
  if (code >= 200 && code < 300) return { text: `HTTP ${code}`, tone: "emerald" };
  if (code >= 400) return { text: `HTTP ${code}`, tone: "rose" };
  return { text: `HTTP ${code}`, tone: "slate" };
}

function StatusChip({ status }: { status?: string | null }) {
  const meta = sourceStatusMeta(status);
  return (
    <span className={clsx("chip", TONE_STYLES[meta.tone].badge)} title={meta.desc}>
      {meta.label}
    </span>
  );
}

function QualityTierChip({ tier }: { tier?: string | null }) {
  if (!tier) return null;
  const meta = qualityTierMeta(tier);
  return (
    <span className={clsx("chip", TONE_STYLES[meta.tone].badge, TABULAR_NUM_CLASS)} title={meta.desc}>
      {meta.label}
    </span>
  );
}

export default function Registry() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const searchRef = useRef<HTMLInputElement | null>(null);

  const param = (key: string, fallback = "") => sp.get(key) ?? fallback;
  const q = param("q");
  const status = param("status");
  const domain = param("domain");
  const access = param("access");
  const tier = param("tier");
  const org = param("org");
  const reviewOnly = param("review") === "1";
  const sort = param("sort", "quality_desc");
  const page = Math.max(1, Number(param("page", "1")) || 1);

  /** 搜索框本地态 + 320ms 防抖写回 URL，避免逐字符触发请求 */
  const [searchInput, setSearchInput] = useState(q);
  useEffect(() => {
    const timer = window.setTimeout(() => {
      if ((sp.get("q") ?? "") === searchInput) return;
      const next = new URLSearchParams(sp);
      if (searchInput) next.set("q", searchInput);
      else next.delete("q");
      next.delete("page");
      setSp(next, { replace: true });
    }, 320);
    return () => window.clearTimeout(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchInput]);

  const patchParams = (patch: Record<string, string | null>, resetPage = true) => {
    const next = new URLSearchParams(sp);
    Object.entries(patch).forEach(([key, value]) => {
      if (!value) next.delete(key);
      else next.set(key, value);
    });
    if (resetPage) next.delete("page");
    setSp(next, { replace: true });
  };

  const list = useQuery<RegistrySourcePage>({
    queryKey: ["source-registry", { q, status, domain, access, tier, org, reviewOnly, sort, page }],
    queryFn: () =>
      api.registrySources({
        q: q || undefined,
        status: status || undefined,
        domain_category: domain || undefined,
        access_mode: access || undefined,
        tier: tier || undefined,
        organization_id: org || undefined,
        needs_review: reviewOnly ? "true" : undefined,
        sort,
        page,
        page_size: PAGE_SIZE,
      }),
  });

  const orgQ = useQuery<{ items: RegistryOrganizationItem[] }>({
    queryKey: ["registry-organizations"],
    queryFn: () => api.registryOrganizations({}),
    staleTime: 300_000,
    retry: false,
  });

  const [selected, setSelected] = useState<string[]>([]);
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);

  const items: RegistrySourceItem[] = list.data?.items ?? [];
  const facets = list.data?.facets ?? null;
  const total = list.data?.total ?? 0;
  const totalPages = Math.max(1, list.data?.pages ?? Math.ceil(total / PAGE_SIZE));
  const pageIds = useMemo(() => items.map((it) => it.source_id), [items]);
  const allSelected = pageIds.length > 0 && pageIds.every((id) => selected.includes(id));

  const hasFilters = Boolean(q || status || domain || access || tier || org || reviewOnly);
  const errState = list.error ? registryErrorState(list.error, "注册中心") : null;

  const probeBatch = useMutation({
    mutationFn: (ids: string[]) =>
      api.registryProbeBatch({ source_ids: ids, limit: ids.length }),
    onSuccess: (r: any, ids) => {
      setMsg({
        tone: "ok",
        text: `已排队 ${formatNumber(r?.queued ?? ids.length)} 个信源的探测任务（作业 ${r?.job_id ?? "v06_probe_batch"}），进度见「采集与分析调度」。`,
      });
      setSelected([]);
      qc.invalidateQueries({ queryKey: ["source-registry"] });
    },
    onError: (e: any) => {
      const info = registryErrorState(e, "批量探测");
      setMsg({
        tone: "err",
        text: info.disabled
          ? "批量探测提交失败：注册中心已关闭（REGISTRY_DISABLED）。"
          : info.notFound
            ? "批量探测提交失败：后端尚未提供 /registry/probe-batch（HTTP 404）。"
            : `批量探测提交失败：${e?.message ?? "未知错误"}`,
      });
    },
  });

  const toggleOne = (id: string) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]));

  const toggleAllPage = () => {
    setSelected((prev) => {
      if (allSelected) return prev.filter((id) => !pageIds.includes(id));
      const merged = new Set(prev);
      pageIds.forEach((id) => merged.add(id));
      return Array.from(merged);
    });
  };

  /** 键盘：/ 聚焦搜索、Ctrl/Cmd+A 全选当页、Esc 清空选择 */
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target && /^(INPUT|TEXTAREA|SELECT)$/.test(target.tagName);
      if (e.key === "/" && !typing) {
        e.preventDefault();
        searchRef.current?.focus();
        return;
      }
      if ((e.key === "a" || e.key === "A") && (e.ctrlKey || e.metaKey) && !typing) {
        e.preventDefault();
        toggleAllPage();
        return;
      }
      if (e.key === "Escape") setSelected([]);
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pageIds, allSelected]);

  const statusOptions = useMemo(() => {
    const counts = facets?.status ?? {};
    return [
      { value: "", label: "全部状态", tone: "emerald" as const, count: total },
      ...STATUS_VALUES.map((value) => {
        const meta = sourceStatusMeta(value);
        return {
          value: value as string,
          label: meta.label,
          tone: meta.tone,
          count: counts[value] ?? 0,
          tooltip: meta.desc,
        };
      }),
    ];
  }, [facets, total]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SourceTabBar value="registry" counts={{ registry: total || null }} />

      <div className="mx-auto w-full max-w-[1440px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="信息源注册中心 · SOURCE REGISTRY"
          title="信源注册与治理台账"
          subtitle="六层身份（机构 / 发布主体 / 信源 / 渠道 / 分组 / 独立性键）登记在案的全部信息源，含探测证据、质量分与治理状态。"
          actions={
            <>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => nav("/sources/import")}
              >
                批量导入
              </button>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => list.refetch()}
                disabled={list.isFetching}
              >
                {list.isFetching ? "刷新中…" : "刷新列表"}
              </button>
            </>
          }
        />

        {msg && (
          <div
            className={clsx(
              "rounded-lg border px-3 py-2 text-xs",
              msg.tone === "ok"
                ? "border-emerald-500/30 bg-emerald-50/70 text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200"
                : "border-rose-500/35 bg-rose-50/90 text-rose-800 dark:bg-rose-950/35 dark:text-rose-200",
            )}
            role="status"
          >
            {msg.text}
          </div>
        )}

        {/* ---- 筛选区 ---- */}
        <section className="card space-y-2 p-3">
          <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-4">
            <label className="sm:col-span-2">
              <span className="sr-only">搜索信源名称、机构或地址</span>
              <input
                ref={searchRef}
                className="input !py-1 text-xs"
                placeholder="搜索名称 / 机构 / 入口地址（按 / 聚焦）"
                value={searchInput}
                onChange={(e) => setSearchInput(e.target.value)}
                aria-label="搜索信源"
              />
            </label>
            <label>
              <span className="sr-only">按领域筛选</span>
              <select
                className="input !py-1 text-[11px]"
                value={domain}
                onChange={(e) => patchParams({ domain: e.target.value })}
                aria-label="按领域筛选"
              >
                <option value="">全部领域</option>
                {(Object.keys(facets?.domain_category ?? {}) as string[]).map((value) => {
                  const meta = domainCategoryMeta(value);
                  return (
                    <option key={value} value={value}>
                      {meta.label}（{formatNumber(facets?.domain_category?.[value] ?? 0)}）
                    </option>
                  );
                })}
              </select>
            </label>
            <label>
              <span className="sr-only">按接入方式筛选</span>
              <select
                className="input !py-1 text-[11px]"
                value={access}
                onChange={(e) => patchParams({ access: e.target.value })}
                aria-label="按接入方式筛选"
              >
                <option value="">全部接入方式</option>
                {(Object.keys(facets?.access_mode ?? {}) as string[]).map((value) => {
                  const meta = accessModeMeta(value);
                  return (
                    <option key={value} value={value}>
                      {meta.label}（{formatNumber(facets?.access_mode?.[value] ?? 0)}）
                    </option>
                  );
                })}
              </select>
            </label>
            <label>
              <span className="sr-only">按质量等级筛选</span>
              <select
                className="input !py-1 text-[11px]"
                value={tier}
                onChange={(e) => patchParams({ tier: e.target.value })}
                aria-label="按质量等级筛选"
              >
                <option value="">全部质量等级</option>
                {((Object.keys(facets?.tier ?? {}) as string[]).length
                  ? (Object.keys(facets?.tier ?? {}) as string[])
                  : ["A", "B", "C", "D", "E"]
                ).map((value) => (
                  <option key={value} value={value}>
                    {qualityTierMeta(value).label}
                    {facets?.tier?.[value] != null ? `（${formatNumber(facets.tier[value])}）` : ""}
                  </option>
                ))}
              </select>
            </label>
            <label>
              <span className="sr-only">按机构筛选</span>
              <select
                className="input !py-1 text-[11px]"
                value={org}
                onChange={(e) => patchParams({ org: e.target.value })}
                aria-label="按机构筛选"
                disabled={orgQ.isLoading}
              >
                <option value="">全部机构</option>
                {(orgQ.data?.items ?? []).map((o) => (
                  <option key={o.organization_id} value={o.organization_id}>
                    {cleanTitle(o.display_name ?? o.organization_id)}
                    {o.source_count != null ? `（${formatNumber(o.source_count)}）` : ""}
                  </option>
                ))}
                {org && !(orgQ.data?.items ?? []).some((o) => o.organization_id === org) && (
                  <option value={org}>{org}（当前筛选）</option>
                )}
              </select>
            </label>
            <label>
              <span className="sr-only">排序方式</span>
              <select
                className="input !py-1 text-[11px]"
                value={sort}
                onChange={(e) => patchParams({ sort: e.target.value })}
                aria-label="排序方式"
              >
                {SORT_OPTIONS.map((o) => (
                  <option key={o.value} value={o.value}>
                    {o.label}
                  </option>
                ))}
              </select>
            </label>
            <label className={clsx("inline-flex cursor-pointer items-center gap-1.5 whitespace-nowrap text-xs text-slate-600 dark:text-slate-300", FOCUS_RING)}>
              <input
                type="checkbox"
                checked={reviewOnly}
                onChange={(e) => patchParams({ review: e.target.checked ? "1" : null })}
              />
              <span>仅看待人工复核</span>
            </label>
          </div>

          <FilterChipBar
            label="状态："
            value={status}
            onChange={(value) => patchParams({ status: value })}
            hasActiveFilters={hasFilters}
            onReset={() => {
              setSearchInput("");
              setSp(new URLSearchParams(), { replace: true });
            }}
            options={statusOptions}
            rightSlot={
              <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                匹配 {list.data ? formatNumber(total) : "—"} 个信源 · 第 {page} / {totalPages} 页
              </span>
            }
          />
        </section>

        {list.error && errState && (
          <>
            <ErrorBanner error={list.error} title={errState.title} onRetry={() => list.refetch()} />
            <div className="text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
              {errState.hint}
            </div>
          </>
        )}

        {/* ---- 列表 ---- */}
        {list.isLoading && !list.data ? (
          <LoadingSkeleton variant="list" rows={8} label="载入注册中心台账…" />
        ) : items.length === 0 ? (
          <EmptyState
            kind={hasFilters ? "filtered" : "empty"}
            title={hasFilters ? "当前筛选条件下没有匹配的信源" : "注册中心尚无登记信源"}
            description={
              hasFilters
                ? "上述空结果由筛选条件导致，而非注册中心为空：请放宽状态 / 领域 / 接入方式，或点击「× 重置筛选」。"
                : "通过「批量导入」上传登记文件（先 dry-run 校验），或等待探测任务把候选信源转为已核验状态。"
            }
            action={
              hasFilters ? (
                <button
                  type="button"
                  className={clsx("btn", FOCUS_RING)}
                  onClick={() => {
                    setSearchInput("");
                    setSp(new URLSearchParams(), { replace: true });
                  }}
                >
                  清空全部筛选
                </button>
              ) : (
                <button
                  type="button"
                  className={clsx("btn btn-primary", FOCUS_RING)}
                  onClick={() => nav("/sources/import")}
                >
                  前往批量导入
                </button>
              )
            }
          />
        ) : (
          <section className="card overflow-hidden">
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
              <SectionTitle
                extra={
                  <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                    本页 {items.length} / 共 {formatNumber(total)} 条
                  </span>
                }
              >
                信源台账
              </SectionTitle>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="sticky top-0 z-10 bg-slate-50/95 text-slate-500 backdrop-blur dark:bg-slate-950/95 dark:text-slate-400">
                  <tr>
                    <th className="w-8 px-2 py-2 text-left font-medium">
                      <label className="inline-flex cursor-pointer items-center gap-1">
                        <input
                          type="checkbox"
                          checked={allSelected}
                          onChange={toggleAllPage}
                          aria-label="全选当页信源"
                          className={FOCUS_RING}
                        />
                      </label>
                    </th>
                    <th className="px-3 py-2 text-left font-medium">信源 / 机构 · 领域</th>
                    <th className="px-3 py-2 text-left font-medium">治理状态</th>
                    <th className="px-3 py-2 text-left font-medium">质量</th>
                    <th className="px-3 py-2 text-left font-medium">接入方式</th>
                    <th className="px-3 py-2 text-left font-medium">最近探测</th>
                    <th className="px-3 py-2 text-right font-medium">操作</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {items.map((it) => {
                    const probe = it.probe ?? {};
                    const http = httpStatusLabel(probe.http_status);
                    const domMeta = domainCategoryMeta(it.domain_category);
                    const kindMeta = endpointKindMeta(it.endpoint_kind);
                    const fmtMeta = observedFormatMeta(it.observed_format);
                    const isSel = selected.includes(it.source_id);
                    return (
                      <tr
                        key={it.source_id}
                        tabIndex={0}
                        aria-selected={isSel}
                        onClick={(e) => {
                          if ((e.target as HTMLElement).closest("input,button,a,select,textarea")) return;
                          nav(`/sources/registry/${encodeURIComponent(it.source_id)}`);
                        }}
                        onKeyDown={(e) => {
                          // 行内已有可交互控件（复选框 / 链接 / 按钮）时，让控件自己处理按键，
                          // 避免 Space 被行级处理器二次补偿导致勾选被抵消。
                          if ((e.target as HTMLElement).closest("input,button,a,select,textarea")) return;
                          if (e.key === "Enter") {
                            e.preventDefault();
                            nav(`/sources/registry/${encodeURIComponent(it.source_id)}`);
                          } else if (e.key === " ") {
                            e.preventDefault();
                            toggleOne(it.source_id);
                          } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                            e.preventDefault();
                            const tr = e.currentTarget as HTMLTableRowElement;
                            const rows = Array.from(
                              tr.parentElement?.querySelectorAll<HTMLTableRowElement>("tr[tabindex]") ?? [],
                            );
                            const idx = rows.indexOf(tr);
                            rows[idx + (e.key === "ArrowDown" ? 1 : -1)]?.focus();
                          }
                        }}
                        className={clsx(
                          "cursor-pointer transition-colors hover:bg-slate-50/70 dark:hover:bg-slate-800/40",
                          isSel && "bg-emerald-500/5 dark:bg-emerald-500/10",
                          FOCUS_RING,
                        )}
                      >
                        <td className="px-2 py-1.5 align-top">
                          <label className="inline-flex cursor-pointer items-center gap-1">
                            <input
                              type="checkbox"
                              checked={isSel}
                              onChange={() => toggleOne(it.source_id)}
                              aria-label={`选择 ${cleanTitle(it.display_name)}`}
                              className={FOCUS_RING}
                            />
                          </label>
                        </td>
                        <td className="px-3 py-1.5">
                          <div className="flex max-w-[320px] items-center gap-1.5">
                            <span className="truncate font-medium text-slate-800 dark:text-slate-100" title={it.display_name}>
                              {cleanTitle(it.display_name)}
                            </span>
                            {it.needs_manual_review && (
                              <span className={clsx("chip", TONE_STYLES.amber.badge)}>待人工复核</span>
                            )}
                            {(it.health?.drift_flags?.length ?? 0) > 0 && (
                              <span className={clsx("chip", TONE_STYLES.rose.badge, TABULAR_NUM_CLASS)}>
                                漂移 {it.health?.drift_flags?.length}
                              </span>
                            )}
                          </div>
                          <div className={clsx("mt-0.5 flex max-w-[320px] flex-wrap items-center gap-x-1.5 gap-y-0.5 text-[10.5px] text-slate-400", TABULAR_NUM_CLASS)}>
                            <span className="truncate">{cleanTitle(it.organization_name || "机构未登记")}</span>
                            <span>·</span>
                            <span className={clsx("chip", TONE_STYLES[domMeta.tone].badge)}>{domMeta.label}</span>
                            <span className="font-mono text-[10px]">{it.source_id}</span>
                          </div>
                        </td>
                        <td className="px-3 py-1.5">
                          <StatusChip status={it.status} />
                          {(it.health?.consecutive_failures ?? 0) > 0 && (
                            <span className={clsx("chip ml-1", TONE_STYLES.rose.badge, TABULAR_NUM_CLASS)}>
                              连续失败 {it.health?.consecutive_failures}
                            </span>
                          )}
                        </td>
                        <td className="px-3 py-1.5">
                          <div className="flex items-center gap-1">
                            <ScoreBadge score={it.quality?.score} />
                            <QualityTierChip tier={it.quality?.tier} />
                          </div>
                        </td>
                        <td className="px-3 py-1.5">
                          <div className="flex flex-wrap items-center gap-1">
                            <span className={clsx("chip", TONE_STYLES[kindMeta.tone].badge)} title={kindMeta.desc}>
                              {kindMeta.label}
                            </span>
                            <span className={clsx("chip", TONE_STYLES[fmtMeta.tone].badge)} title={fmtMeta.desc}>
                              {fmtMeta.label}
                            </span>
                            <span className="chip">{accessModeMeta(it.access_mode).label}</span>
                          </div>
                        </td>
                        <td className={clsx("px-3 py-1.5 text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                          <div className="whitespace-nowrap">
                            {probe.tested_at ? formatRelativeShanghai(probe.tested_at) : "尚未探测"}
                          </div>
                          <div className="mt-0.5 flex items-center gap-1">
                            <span className={clsx("chip", TONE_STYLES[http.tone].badge)}>{http.text}</span>
                            {probe.sample_count != null && (
                              <span className="chip">样本 {formatNumber(probe.sample_count)} 条</span>
                            )}
                          </div>
                          {probe.failure_reason && (
                            <div className="mt-0.5 max-w-[220px] truncate text-[10px] text-rose-600 dark:text-rose-400" title={probe.failure_reason}>
                              {probe.failure_reason}
                            </div>
                          )}
                        </td>
                        <td className="px-3 py-1.5 text-right">
                          <button
                            type="button"
                            className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                            onClick={() => nav(`/sources/registry/${encodeURIComponent(it.source_id)}`)}
                          >
                            详情 →
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 px-3 py-2 text-xs dark:border-slate-800">
              <div className={clsx("flex items-center gap-2 text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                <span>
                  已选 {selected.length} 个 · 第 {page} / {totalPages} 页（共 {formatNumber(total)} 条）
                </span>
                {selected.length > 0 && (
                  <>
                    <button
                      type="button"
                      className={clsx("btn btn-primary !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                      onClick={() => probeBatch.mutate(selected)}
                      disabled={probeBatch.isPending}
                    >
                      {probeBatch.isPending ? "提交中…" : `批量探测（${selected.length}）`}
                    </button>
                    <button
                      type="button"
                      className={clsx("btn btn-ghost !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                      onClick={() => setSelected([])}
                    >
                      清空选择
                    </button>
                  </>
                )}
              </div>
              <div className="flex items-center gap-1.5">
                <button
                  type="button"
                  className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                  disabled={page <= 1}
                  onClick={() => patchParams({ page: String(page - 1) }, false)}
                >
                  上一页
                </button>
                <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                  {page} / {totalPages}
                </span>
                <button
                  type="button"
                  className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                  disabled={page >= totalPages}
                  onClick={() => patchParams({ page: String(page + 1) }, false)}
                >
                  下一页
                </button>
              </div>
            </div>
          </section>
        )}

        <p className="text-[11px] leading-relaxed text-slate-400 dark:text-slate-500">
          键盘：<kbd className="kbd">/</kbd> 聚焦搜索 · <kbd className="kbd">↑</kbd>/<kbd className="kbd">↓</kbd> 逐行浏览 ·
          <kbd className="kbd">Space</kbd> 勾选 · <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">A</kbd> 全选当页 ·
          <kbd className="kbd">Enter</kbd> 打开详情 · <kbd className="kbd">Esc</kbd> 清空选择
        </p>
      </div>
    </div>
  );
}
