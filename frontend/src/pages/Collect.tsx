import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { SectionTitle } from "../components/ui";
import {
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
} from "../components/UIPrimitives";
import {
  TABULAR_NUM_CLASS,
  cleanTitle,
  formatNumber,
  formatRelativeShanghai,
  formatUsd,
} from "../lib/format";
import {
  BRIEF_AI_STATUS_META,
  COLLECTION_JOB_STATUS_META,
  TONE_STYLES,
  endpointStatusMeta,
  getEnumMeta,
} from "../lib/labels";
import { CollectionStatus, Job, Subscription } from "../types";

export default function Collect() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const [subPage, setSubPage] = useState(1);

  const status = useQuery<CollectionStatus>({
    queryKey: ["collection-status"],
    queryFn: api.collectionStatus,
    refetchInterval: 20_000,
  });
  const subs = useQuery({ queryKey: ["subscriptions"], queryFn: api.subscriptions });
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => api.jobs({ size: 25 }),
    refetchInterval: 20_000,
  });
  const queue = useQuery({ queryKey: ["analysis-queue"], queryFn: api.analysisQueue });

  const runMut = useMutation({
    mutationFn: () => api.collectRun({ due_only: true, limit: 12 }),
    onMutate: () => setMsg(null),
    onSuccess: ({ attempted, results, new_articles }) => {
      const skipped = results.filter((item) => item.skipped);
      const denied = skipped.filter((item) => item.error_type === "ADMISSION").length;
      const failed = results.filter((item) => !item.ok && !item.skipped);
      const succeeded = results.filter((item) => item.ok).length;
      const reasons = [
        denied > 0 && `${denied} 个订阅尚未取得采集许可或无法唯一对应到已登记来源。`,
        failed[0]?.error && `首个错误：${failed[0].error}`,
      ].filter(Boolean).join(" ");
      setMsg(attempted === 0 ? "当前没有已启用且到期的订阅。" :
        `检查 ${attempted} 个订阅，成功 ${succeeded}，跳过 ${skipped.length}，失败 ${failed.length}，新增 ${new_articles ?? 0} 篇。${reasons}`);
      qc.invalidateQueries();
    },
    onError: (e: any) => setMsg("采集失败：" + (e?.message ?? "")),
  });
  const oneMut = useMutation({
    mutationFn: (id: number) => api.collectSubscription(id),
    onMutate: () => setMsg(null),
    onSuccess: (r: any) => {
      setMsg(
        r.ok
          ? `采集完成：新增 ${r.new}，重复 ${r.duplicates}`
          : r.skipped
            ? (r.error_type === "ADMISSION" ? "已跳过。该订阅尚未取得采集许可或无法唯一对应到已登记来源。" : `已跳过：${r.reason ?? r.error ?? "当前不可采集"}`)
            : `采集失败：${r.error ?? r.error_type}`,
      );
      qc.invalidateQueries();
    },
    onError: (e) => setMsg(`采集失败：${e.message}`),
  });
  const toggleMut = useMutation({
    mutationFn: (p: { id: number; enabled: boolean }) =>
      api.updateSubscription(p.id, { enabled: p.enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["subscriptions"] }),
  });
  const aiMut = useMutation({
    mutationFn: () => api.analysisRun({ limit: 3 }),
    onSuccess: (r: any) => {
      setMsg(
        r.ok
          ? `AI 分析完成：成功 ${r.analyzed}，失败 ${r.failed}`
          : `AI 未执行：${r.message ?? r.reason}`,
      );
      qc.invalidateQueries();
    },
  });

  const c = status.data;
  const items = (subs.data?.items ?? []) as Subscription[];
  const jobItems = (jobs.data?.items ?? []) as Job[];
  const SUB_PAGE_SIZE = 20;
  const totalSubPages = Math.max(1, Math.ceil(items.length / SUB_PAGE_SIZE));
  const pagedSubs = items.slice((subPage - 1) * SUB_PAGE_SIZE, subPage * SUB_PAGE_SIZE);

  const totalAiCalls = c ? Object.values(c.ai.calls_by_task ?? {}).reduce((a, b) => a + b, 0) : 0;
  const totalJobs = c ? Object.values(c.job_states ?? {}).reduce((a, b) => a + b, 0) : 0;

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5">
      <PageHeader
        eyebrow="订阅调度与分析队列 · COLLECTION & PIPELINE"
        title="采集与分析调度"
        subtitle="管理常驻 RSS/API 订阅、正文提取率、异常端点降级诊断，以及 L2/L3 模型分析队列健康度。"
        actions={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => aiMut.mutate()}
              disabled={aiMut.isPending}
            >
              {aiMut.isPending ? "分析中…" : "运行 AI 分析 (3 条)"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => runMut.mutate()}
              disabled={runMut.isPending}
            >
              {runMut.isPending ? "采集中…" : "立即采集（到期+启用）"}
            </button>
          </>
        }
      />

      {msg && (
        <div role="status" className="rounded-lg border border-slate-300 px-3 py-2 text-sm dark:border-slate-700">
          {msg}
        </div>
      )}

      {status.error && <ErrorBanner error={status.error} onRetry={() => status.refetch()} />}

      {status.isLoading && !c ? (
        <LoadingSkeleton variant="metrics" rows={5} />
      ) : (
        c && (
          <>
            {/* 顶部 5 指标卡 */}
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-5">
              <MetricCard
                compact
                label="启用订阅"
                value={`${c.subscriptions.enabled} / ${c.subscriptions.total}`}
                tone="emerald"
              />
              <MetricCard
                compact
                label="最近成功采集"
                value={c.last_success_at ? formatRelativeShanghai(c.last_success_at) : "尚未采集"}
              />
              <MetricCard
                compact
                label="正文提取成功率"
                value={`${c.extraction.success_rate}%`}
                tone="blue"
                sublabel={`完整 ${c.extraction.ok} · 残缺 ${c.extraction.partial} · 失败 ${c.extraction.failed}`}
              />
              <MetricCard
                compact
                label="历史累计 AI 调用"
                value={formatNumber(totalAiCalls)}
                tone={c.ai.failures > 0 ? "amber" : "indigo"}
                sublabel={`历史累计失败 ${formatNumber(c.ai.failures)} 次`}
              />
              <MetricCard
                compact
                label="调度作业总计"
                value={formatNumber(totalJobs)}
                sublabel={`异常端点 ${c.failing_endpoints.length} 个`}
              />
            </div>

            {/* 入口健康分布 + 领域分布 */}
            <div className="grid gap-3 md:grid-cols-2">
              <section className="card p-4">
                <SectionTitle>入口运行时健康分布</SectionTitle>
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(c.endpoint_states).map(([k, v]) => {
                    const sm = endpointStatusMeta(k);
                    return (
                      <span
                        key={k}
                        title={sm.desc}
                        className={clsx("chip", TONE_STYLES[sm.tone].badge, TABULAR_NUM_CLASS)}
                      >
                        {sm.label} {formatNumber(v)}
                      </span>
                    );
                  })}
                </div>
                <div className="mt-2 text-[11px] leading-relaxed text-slate-400">
                  「尚未探测」指 Phase 1 已登记但本系统尚未执行首次抓取的入口。
                </div>
              </section>

              <section className="card p-4">
                <SectionTitle>在库文章按领域分布</SectionTitle>
                <div className="flex flex-wrap gap-1.5">
                  {c.articles_by_domain.map((d) => (
                    <span key={d.domain} className={clsx("chip", TABULAR_NUM_CLASS)}>
                      {d.domain} {formatNumber(d.count)}
                    </span>
                  ))}
                </div>
              </section>
            </div>

            {/* 订阅列表（分页展示，无嵌套固定高度裁剪） */}
            <section className="card overflow-hidden">
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
                <span className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  常驻订阅列表（共 {items.length} 条）
                </span>
                <span className="text-[11px] text-slate-400">
                  默认仅启用核心信源中已验证可采集的入口
                </span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-2 text-left font-medium">机构 / 渠道</th>
                      <th className="px-3 py-2 text-left font-medium">采集器</th>
                      <th className="px-3 py-2 text-left font-medium">状态</th>
                      <th className="px-3 py-2 text-left font-medium">周期</th>
                      <th className="px-3 py-2 text-left font-medium">上次运行</th>
                      <th className="px-4 py-2 text-right font-medium">操作</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {pagedSubs.map((s) => {
                      const sm = endpointStatusMeta(s.collection_state);
                      return (
                        <tr key={s.id} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                          <td className="px-4 py-2">
                            <div className="max-w-[300px] truncate font-medium text-slate-800 dark:text-slate-100">
                              {cleanTitle(s.publisher)}
                            </div>
                            <div className="max-w-[300px] truncate text-[11px] text-slate-400">
                              {cleanTitle(s.channel)} · {s.domain}
                            </div>
                          </td>
                          <td className="px-3 py-2">
                            <span className="chip">
                              {s.collector === "rss"
                                ? "RSS 订阅"
                                : s.collector === "html"
                                  ? `网页列表${s.adapter ? ` · ${s.adapter}` : ""}`
                                  : s.collector?.startsWith("api:")
                                    ? `官方接口 · ${s.collector.slice(4).toUpperCase()}`
                                    : s.collector === "api"
                                      ? `官方接口${s.adapter ? ` · ${s.adapter.toUpperCase()}` : ""}`
                                      : s.collector}
                            </span>
                          </td>
                          <td className="px-3 py-2">
                            <div className="flex items-center gap-1">
                              <span className={clsx("chip", TONE_STYLES[sm.tone].badge)}>
                                {sm.label}
                              </span>
                              {s.consecutive_failures > 0 && (
                                <span className={clsx("chip", TONE_STYLES.rose.badge, TABULAR_NUM_CLASS)}>
                                  ×{s.consecutive_failures}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className={clsx("px-3 py-2 font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                            {s.frequency_minutes}m
                          </td>
                          <td className={clsx("px-3 py-2 text-slate-400", TABULAR_NUM_CLASS)}>
                            {s.last_run_at ? formatRelativeShanghai(s.last_run_at) : "—"}
                          </td>
                          <td className="px-4 py-2 text-right whitespace-nowrap">
                            <button
                              type="button"
                              className="btn !py-0.5 !px-2 text-[11px]"
                              onClick={() => oneMut.mutate(s.id)}
                              disabled={oneMut.isPending}
                            >
                              采集
                            </button>
                            <button
                              type="button"
                              className="btn btn-ghost ml-1 !py-0.5 !px-2 text-[11px]"
                              onClick={() => toggleMut.mutate({ id: s.id, enabled: !s.enabled })}
                            >
                              {s.enabled ? "停用" : "启用"}
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              {totalSubPages > 1 && (
                <div className="flex items-center justify-between border-t border-slate-200 px-4 py-2 text-xs dark:border-slate-800">
                  <button
                    type="button"
                    className="btn !py-0.5 !px-2 text-[11px]"
                    disabled={subPage <= 1}
                    onClick={() => setSubPage((p) => p - 1)}
                  >
                    上一页
                  </button>
                  <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                    {subPage} / {totalSubPages} 页
                  </span>
                  <button
                    type="button"
                    className="btn !py-0.5 !px-2 text-[11px]"
                    disabled={subPage >= totalSubPages}
                    onClick={() => setSubPage((p) => p + 1)}
                  >
                    下一页
                  </button>
                </div>
              )}
            </section>

            {/* 最近作业与异常端点 */}
            <div className="grid gap-3 md:grid-cols-2">
              <section className="card p-4">
                <SectionTitle>最近采集作业（25 条）</SectionTitle>
                <div className="overflow-x-auto">
                  <table className="w-full text-xs">
                    <thead>
                      <tr className="border-b border-slate-200 text-left text-[11px] text-slate-400 dark:border-slate-800">
                        <th className="py-1.5 font-medium">时间</th>
                        <th className="py-1.5 font-medium">入口</th>
                        <th className="py-1.5 font-medium">结果</th>
                        <th className="py-1.5 text-right font-medium">新增 / 重复</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                      {jobItems.map((j) => {
                        const jm = getEnumMeta(COLLECTION_JOB_STATUS_META, j.status, "作业状态");
                        return (
                          <tr key={j.id}>
                            <td className={clsx("py-1.5 text-slate-400", TABULAR_NUM_CLASS)}>
                              {j.started_at ? formatRelativeShanghai(j.started_at) : "—"}
                            </td>
                            <td className="py-1.5 font-mono text-[11px] text-slate-500">
                              {j.ep_id || "—"}
                            </td>
                            <td className="py-1.5">
                              <span className={clsx("chip", TONE_STYLES[jm.tone].badge)}>
                                {jm.label}
                              </span>
                            </td>
                            <td className={clsx("py-1.5 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                              {j.new_articles} / {j.duplicates}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              </section>

              <section className="card p-4">
                <SectionTitle>异常入口诊断（{c.failing_endpoints.length}）</SectionTitle>
                {c.failing_endpoints.length === 0 ? (
                  <div className="text-xs text-slate-400">暂无连续失败的采集入口。</div>
                ) : (
                  <ul className="space-y-2">
                    {c.failing_endpoints.map((f) => {
                      const sm = endpointStatusMeta(f.state);
                      return (
                        <li
                          key={f.ep_id}
                          className="rounded-md border border-slate-100 p-2 text-xs dark:border-slate-800"
                        >
                          <div className="flex flex-wrap items-center gap-1.5">
                            <span className={clsx("chip", TONE_STYLES[sm.tone].badge)}>
                              {sm.label}
                            </span>
                            <span className={clsx("chip", TONE_STYLES.rose.badge, TABULAR_NUM_CLASS)}>
                              ×{f.failures}
                            </span>
                            <span className="truncate font-medium text-slate-800 dark:text-slate-100">
                              {cleanTitle(f.publisher)}
                            </span>
                          </div>
                          <div className="mt-1 truncate text-[11px] text-slate-400" title={f.error || f.url}>
                            {f.error || f.url}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </section>
            </div>

            {/* AI 队列与历史调用口径澄清面板 */}
            <section className="card p-4 space-y-2">
              <SectionTitle
                extra={
                  <span className="text-[11px] text-slate-400">
                    严格区分「当前队列失败文章」与「历史累计 AI 调用失败」
                  </span>
                }
              >
                AI 分析队列与预算口径说明
              </SectionTitle>
              <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4">
                <MetricCard
                  compact
                  label="当前队列待分析"
                  value={queue.data?.pending ?? "—"}
                  tone="blue"
                />
                <MetricCard
                  compact
                  label="已完成分析文章"
                  value={queue.data?.analyzed ?? "—"}
                  tone="emerald"
                />
                <MetricCard
                  compact
                  label="当前队列失败文章"
                  value={queue.data?.failed ?? "—"}
                  tone={(queue.data?.failed ?? 0) > 0 ? "amber" : "slate"}
                  sublabel="等待重试或人工排查的文章数"
                />
                <MetricCard
                  compact
                  label="历史累计调用失败"
                  value={c.ai.failures}
                  tone={c.ai.failures > 0 ? "rose" : "slate"}
                  sublabel="自建库起全部失败 API 请求次数"
                />
              </div>

              <div className={clsx("flex flex-wrap items-center gap-2 pt-1 text-xs text-slate-500", TABULAR_NUM_CLASS)}>
                <span
                  className={clsx(
                    "chip",
                    c.ai.usage?.configured && c.ai.usage?.enabled
                      ? TONE_STYLES.emerald.badge
                      : TONE_STYLES.amber.badge,
                  )}
                >
                  {c.ai.usage?.configured
                    ? c.ai.usage?.enabled
                      ? "AI 模型已就绪"
                      : "已配置未启用"
                    : "未配置模型"}
                </span>
                <span className="chip">
                  今日 tokens {formatNumber(c.ai.usage?.tokens_today)} / {formatNumber(c.ai.usage?.token_limit)}
                </span>
                <span className="chip">
                  今日费用 {formatUsd(c.ai.usage?.cost_usd_today ?? 0, { digits: 4 }).text} / ${c.ai.usage?.cost_limit_usd ?? "—"}
                </span>
                {c.ai.analysis_rate !== undefined && (
                  <span className="chip">分析覆盖率 {c.ai.analysis_rate}%</span>
                )}
                {c.brief?.last_generated_at && (
                  <span className="chip">
                    最近简报 {formatRelativeShanghai(c.brief.last_generated_at)}
                    {c.brief.review_status === "NEEDS_REVIEW" && " · 历史简报待复核"}
                    {c.brief.ai_status
                      ? ` · ${getEnumMeta(BRIEF_AI_STATUS_META, c.brief.ai_status, "已生成").label}`
                      : ""}
                  </span>
                )}
              </div>
            </section>
          </>
        )
      )}
    </div>
  );
}
