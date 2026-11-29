/**
 * frontend/src/pages/RegistryReview.tsx
 *
 * /sources/review —— 人工复核队列
 *
 * 设计依据（architecture_frontend_v06.md §6.5 + api_contract_v06.md §8）：
 * - 顶部计数器来自 /registry/review/summary（待处理 / 今日已裁决 / 按问题码）；
 * - 严重度筛选胶囊 + 逐条裁决（有效 valid / 无效 invalid / 需补充证据 needs_more）+ 备注；
 * - 裁决走 SlideDrawer（Esc 可退）→ POST /registry/review/{item_id}，成功后仅 invalidate 重拉；
 * - 空态区分「筛选导致的空」与「队列已清空」，绝不显示假条目。
 */

import { useMemo, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { FOCUS_RING, SourceTabBar, registryErrorState } from "../components/source/sourceTabs";
import { SectionTitle } from "../components/ui";
import {
  EmptyState,
  ErrorBanner,
  FilterChipBar,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SlideDrawer,
} from "../components/UIPrimitives";
import { TABULAR_NUM_CLASS, cleanTitle, formatNumber, formatRelativeShanghai } from "../lib/format";
import {
  TONE_STYLES,
  issueCodeMeta,
  issueSeverityMeta,
  reviewDecisionMeta,
  reviewStateMeta,
} from "../lib/labels";
import type {
  RegistryReviewItem,
  RegistryReviewQueuePage,
  RegistryReviewSummaryData,
} from "../types";

const SEVERITY_VALUES = ["", "error", "warning", "info"] as const;

const DECISIONS: { value: "valid" | "invalid" | "needs_more"; label: string }[] = [
  { value: "valid", label: "判定有效" },
  { value: "invalid", label: "判定无效" },
  { value: "needs_more", label: "需补充证据" },
];

const PAGE_LIMIT = 100;

export default function RegistryReview() {
  const nav = useNavigate();
  const qc = useQueryClient();

  const [severity, setSeverity] = useState<string>("");
  const [msg, setMsg] = useState<{ tone: "ok" | "err"; text: string } | null>(null);
  const [pending, setPending] = useState<{
    item: RegistryReviewItem;
    decision: "valid" | "invalid" | "needs_more";
  } | null>(null);
  const [note, setNote] = useState("");

  const summary = useQuery<RegistryReviewSummaryData>({
    queryKey: ["source-review-summary"],
    queryFn: api.registryReviewSummary,
    refetchInterval: 60_000,
    retry: false,
  });

  const queue = useQuery<RegistryReviewQueuePage>({
    queryKey: ["source-review-queue", severity],
    queryFn: () =>
      api.registryReviewQueue({
        state: "open",
        severity: severity || undefined,
        limit: PAGE_LIMIT,
      }),
  });

  const items: RegistryReviewItem[] = queue.data?.items ?? [];
  const total = queue.data?.total ?? items.length;

  const markMut = useMutation({
    mutationFn: (payload: { item: RegistryReviewItem; decision: string; note: string }) =>
      api.registryReviewMark(payload.item.item_id, {
        decision: payload.decision,
        note: payload.note || undefined,
      }),
    onSuccess: (_r, payload) => {
      setMsg({
        tone: "ok",
        text: `已提交裁决：${reviewDecisionMeta(payload.decision).label}（复核项 #${payload.item.item_id}）。`,
      });
      setPending(null);
      setNote("");
      qc.invalidateQueries({ queryKey: ["source-review-queue"] });
      qc.invalidateQueries({ queryKey: ["source-review-summary"] });
      qc.invalidateQueries({ queryKey: ["source-registry"] });
    },
    onError: (e: any) => {
      setMsg({ tone: "err", text: `裁决提交失败：${e?.message ?? "未知错误"}` });
    },
  });

  const severityCounts = useMemo(() => {
    const counts: Record<string, number> = {};
    items.forEach((it) => {
      const key = (it.severity ?? "info").toLowerCase();
      counts[key] = (counts[key] ?? 0) + 1;
    });
    return counts;
  }, [items]);

  const byCode = useMemo(() => {
    const entries = Object.entries(summary.data?.by_code ?? {});
    return entries.sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0));
  }, [summary.data]);

  const errState = queue.error ? registryErrorState(queue.error, "复核队列") : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SourceTabBar value="review" counts={{ review: summary.data?.open ?? null }} />

      <div className="mx-auto w-full max-w-[1440px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="人工复核 · HUMAN REVIEW"
          title="信源复核队列"
          subtitle="校验规则与探测证据提出的问题在此逐条裁决：有效即确认成立，无效则要求整改，证据不足则退回补充。"
          actions={
            <>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => {
                  queue.refetch();
                  summary.refetch();
                }}
                disabled={queue.isFetching}
              >
                {queue.isFetching ? "刷新中…" : "刷新队列"}
              </button>
              <button
                type="button"
                className={clsx("btn", FOCUS_RING)}
                onClick={() => nav("/sources/registry?review=1")}
              >
                查看待复核信源
              </button>
            </>
          }
        />

        {msg && (
          <div
            role="status"
            className={clsx(
              "rounded-lg border px-3 py-2 text-xs",
              msg.tone === "ok"
                ? "border-emerald-500/30 bg-emerald-50/70 text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200"
                : "border-rose-500/35 bg-rose-50/90 text-rose-800 dark:bg-rose-950/35 dark:text-rose-200",
            )}
          >
            {msg.text}
          </div>
        )}

        {/* ---- 汇总计数器 ---- */}
        {summary.error && (
          <ErrorBanner
            error={summary.error}
            title="复核计数器未能载入"
            onRetry={() => summary.refetch()}
            compact
          />
        )}
        {summary.isLoading && !summary.data ? (
          <LoadingSkeleton variant="metrics" rows={3} />
        ) : (
          <section className="space-y-2">
            <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
              <MetricCard
                compact
                label="待处理复核项"
                value={formatNumber(summary.data?.open ?? 0)}
                tone={(summary.data?.open ?? 0) > 0 ? "amber" : "emerald"}
                sublabel="state=open"
              />
              <MetricCard
                compact
                label="今日已裁决"
                value={formatNumber(summary.data?.resolved_today ?? 0)}
                tone="emerald"
              />
              <MetricCard
                compact
                label="当前队列条数"
                value={formatNumber(total)}
                sublabel={`上限 ${PAGE_LIMIT} 条`}
              />
              <MetricCard
                compact
                label="问题码种类"
                value={formatNumber(byCode.length)}
                tone="indigo"
                sublabel="按 code 归组统计"
              />
            </div>
            {byCode.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                <span>待处理问题码分布：</span>
                {byCode.slice(0, 10).map(([code, count]) => (
                  <span key={code} className={clsx("chip", TONE_STYLES.slate.badge, TABULAR_NUM_CLASS)} title={code}>
                    {issueCodeMeta(code).label} {formatNumber(count)}
                  </span>
                ))}
              </div>
            )}
          </section>
        )}

        <FilterChipBar
          label="严重度："
          value={severity}
          onChange={(value) => setSeverity(value)}
          hasActiveFilters={Boolean(severity)}
          onReset={() => setSeverity("")}
          options={SEVERITY_VALUES.map((value) => {
            if (!value) return { value: "", label: "全部", tone: "emerald" as const, count: total };
            const meta = issueSeverityMeta(value);
            return {
              value,
              label: meta.label,
              tone: meta.tone,
              count: severity === "" ? severityCounts[value] ?? 0 : undefined,
              tooltip: meta.desc,
            };
          })}
          rightSlot={
            <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
              队列共 {formatNumber(total)} 条，展示 {formatNumber(items.length)} 条
            </span>
          }
        />

        {queue.error && errState && (
          <>
            <ErrorBanner error={queue.error} title={errState.title} onRetry={() => queue.refetch()} />
            <p className="text-[11px] text-slate-500 dark:text-slate-400">{errState.hint}</p>
          </>
        )}

        {queue.isLoading && !queue.data ? (
          <LoadingSkeleton variant="list" rows={6} label="载入复核队列…" />
        ) : items.length === 0 ? (
          <EmptyState
            kind={severity ? "filtered" : "empty"}
            title={severity ? "该严重度下没有复核项" : "复核队列已清空"}
            description={
              severity
                ? "空结果由当前严重度筛选导致：请切换为「全部」查看其他复核项。"
                : "当前没有待处理的复核项（如实结果）。新的校验问题会在导入 dry-run 或探测异常后自动入队。"
            }
            action={
              severity ? (
                <button type="button" className={clsx("btn", FOCUS_RING)} onClick={() => setSeverity("")}>
                  查看全部复核项
                </button>
              ) : (
                <button
                  type="button"
                  className={clsx("btn btn-primary", FOCUS_RING)}
                  onClick={() => nav("/sources/import")}
                >
                  前往批量导入校验
                </button>
              )
            }
          />
        ) : (
          <div className="space-y-1.5">
            {items.map((item) => {
              const sev = issueSeverityMeta(item.severity);
              const code = issueCodeMeta(item.code);
              const state = reviewStateMeta(item.state);
              return (
                <article key={item.item_id} className="card p-3">
                  <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className={clsx("flex flex-wrap items-center gap-1.5", TABULAR_NUM_CLASS)}>
                        <span className={clsx("chip", TONE_STYLES[sev.tone].badge)} title={sev.desc}>
                          {sev.label}
                        </span>
                        <span className="chip" title={item.code ?? undefined}>
                          {code.label}
                        </span>
                        <span className="chip">#{item.item_id}</span>
                        <span className={clsx("chip", TONE_STYLES[state.tone].badge)}>{state.label}</span>
                        {item.created_at && (
                          <span className="font-mono text-[10px] text-slate-400">
                            入队 {formatRelativeShanghai(item.created_at)}
                          </span>
                        )}
                        {item.reviewer && <span className="chip">复核人 {item.reviewer}</span>}
                      </div>

                      <div className="mt-1 flex flex-wrap items-baseline gap-2">
                        {item.source_id ? (
                          <Link
                            className={clsx("text-[13px] font-medium text-slate-900 hover:text-emerald-700 hover:underline dark:text-slate-50 dark:hover:text-emerald-300", FOCUS_RING)}
                            to={`/sources/registry/${encodeURIComponent(item.source_id)}`}
                          >
                            {cleanTitle(item.display_name ?? item.source_id)}
                          </Link>
                        ) : (
                          <span className="text-[13px] font-medium text-slate-900 dark:text-slate-50">
                            {cleanTitle(item.display_name ?? "未关联信源")}
                          </span>
                        )}
                        {item.source_id && (
                          <span className="font-mono text-[10px] text-slate-400">{item.source_id}</span>
                        )}
                        {item.field && <span className="chip">字段 {item.field}</span>}
                      </div>

                      <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                        {item.message ?? "该复核项未提供说明文本。"}
                      </p>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                      {DECISIONS.map((d) => {
                        const meta = reviewDecisionMeta(d.value);
                        return (
                          <button
                            key={d.value}
                            type="button"
                            className={clsx(
                              "btn !py-1 text-[11px]",
                              d.value === "valid" && "btn-primary",
                              FOCUS_RING,
                            )}
                            title={meta.desc}
                            onClick={() => {
                              setPending({ item, decision: d.value });
                              setNote("");
                            }}
                            disabled={markMut.isPending}
                          >
                            {d.label}
                          </button>
                        );
                      })}
                      <button
                        type="button"
                        className={clsx("btn btn-ghost !py-1 text-[11px]", FOCUS_RING)}
                        onClick={() =>
                          item.source_id && nav(`/sources/registry/${encodeURIComponent(item.source_id)}`)
                        }
                        disabled={!item.source_id}
                      >
                        查看信源 →
                      </button>
                    </div>
                  </div>
                </article>
              );
            })}
            {total > items.length && (
              <div className={clsx("pt-1 text-center text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                队列共 {formatNumber(total)} 条，本页展示前 {formatNumber(items.length)} 条；
                完成裁决后剩余项会自动补位。
              </div>
            )}
          </div>
        )}

        <p className="text-[11px] leading-relaxed text-slate-400 dark:text-slate-500">
          裁决一律写入后端复核审计，不存在「本地标记成功」；若接口报错，错误原因将原样显示在页面顶部。
        </p>
      </div>

      {/* ---- 裁决抽屉（含备注） ---- */}
      <SlideDrawer
        open={Boolean(pending)}
        onClose={() => setPending(null)}
        title={pending ? `裁决复核项 #${pending.item.item_id}` : "裁决复核项"}
        subtitle={
          pending
            ? `${issueCodeMeta(pending.item.code).label} · ${cleanTitle(
                pending.item.display_name ?? pending.item.source_id ?? "未关联信源",
              )}`
            : undefined
        }
        footer={
          <div className="flex items-center justify-end gap-1.5">
            <button type="button" className={clsx("btn", FOCUS_RING)} onClick={() => setPending(null)}>
              取消
            </button>
            <button
              type="button"
              className={clsx("btn btn-primary", FOCUS_RING)}
              disabled={markMut.isPending || !pending}
              onClick={() => {
                if (!pending) return;
                markMut.mutate({ item: pending.item, decision: pending.decision, note });
              }}
            >
              {markMut.isPending ? "提交中…" : "确认提交裁决"}
            </button>
          </div>
        }
      >
        {pending && (
          <div className="space-y-2.5">
            <div className={clsx("flex flex-wrap items-center gap-1.5 text-[11px]", TABULAR_NUM_CLASS)}>
              <span className={clsx("chip", TONE_STYLES[issueSeverityMeta(pending.item.severity).tone].badge)}>
                严重度 {issueSeverityMeta(pending.item.severity).label}
              </span>
              <span className={clsx("chip", TONE_STYLES[reviewDecisionMeta(pending.decision).tone].badge)}>
                拟定结论：{reviewDecisionMeta(pending.decision).label}
              </span>
            </div>
            <div className="rounded-md border border-slate-200 bg-slate-50/70 px-2.5 py-2 text-xs leading-relaxed text-slate-700 dark:border-slate-800 dark:bg-slate-950/40 dark:text-slate-200">
              {pending.item.message ?? "该复核项未提供说明文本。"}
            </div>
            <label className="block">
              <span className="label">复核备注（可选，写入审计日志）</span>
              <textarea
                className={clsx("input mt-1 min-h-[120px] text-xs", FOCUS_RING)}
                value={note}
                onChange={(e) => setNote(e.target.value)}
                placeholder="例如：已人工打开官方入口核对，公告列表可正常访问；证据链接补充后放行。"
              />
            </label>
            <div className="text-[11px] leading-relaxed text-slate-400">
              提交后本项会从待处理队列移除；若结论为「需补充证据」，该信源会保留在待复核状态。
            </div>
          </div>
        )}
      </SlideDrawer>
    </div>
  );
}
