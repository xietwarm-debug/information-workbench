import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { ErrorBox, Loading, SectionTitle } from "./ui";
import {
  TABULAR_NUM_CLASS,
  formatCompactCount,
  formatCredits,
  formatNumber,
  formatRelativeShanghai,
} from "../lib/format";
import {
  BRIEF_AI_STATUS_META,
  COLLECTION_JOB_STATUS_META,
  ENDPOINT_STATUS_META,
  TONE_STYLES,
  getEnumMeta,
} from "../lib/labels";
import {
  AnalysisQueue,
  AnalysisStatus,
  AnalysisUsage,
  BriefListItem,
  CollectionStatus,
  Health,
  QualityDistribution,
} from "../types";

/**
 * 系统状态区块：全部数字来自真实接口，零裸露英文枚举
 */
export default function SystemStatus() {
  const qc = useQueryClient();
  const health = useQuery<Health>({
    queryKey: ["health"],
    queryFn: api.health,
    refetchInterval: 60_000,
  });
  const col = useQuery<CollectionStatus>({
    queryKey: ["collection-status"],
    queryFn: api.collectionStatus,
    refetchInterval: 60_000,
  });
  const usage = useQuery<AnalysisUsage>({
    queryKey: ["analysis-usage"],
    queryFn: api.analysisUsage,
    refetchInterval: 60_000,
  });
  const queue = useQuery<AnalysisQueue>({
    queryKey: ["analysis-queue"],
    queryFn: api.analysisQueue,
    refetchInterval: 60_000,
  });
  const aiStatus = useQuery<AnalysisStatus>({
    queryKey: ["analysis-status"],
    queryFn: api.analysisStatus,
    refetchInterval: 30_000,
  });
  const briefs = useQuery<{ items: BriefListItem[] }>({
    queryKey: ["briefs"],
    queryFn: () => api.briefs(3),
    refetchInterval: 120_000,
  });
  const dist = useQuery<QualityDistribution>({
    queryKey: ["quality-distribution", 7],
    queryFn: () => api.qualityDistribution(7),
    staleTime: 120_000,
  });

  const genBrief = useMutation({
    mutationFn: () => {
      const d = new Date();
      const pad = (n: number) => String(n).padStart(2, "0");
      const day = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
      return api.generateBrief(day, { window_hours: 24, ai: true });
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["briefs"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });

  const h = health.data;
  const c = col.data;
  const u = usage.data;
  const q = queue.data;
  const aS = aiStatus.data;
  const lastBrief = briefs.data?.items?.[0];

  return (
    <div className="space-y-2.5">
      <SectionTitle
        extra={
          <button
            type="button"
            className="btn btn-ghost !py-0.5 !px-2 text-[11px]"
            onClick={() => {
              health.refetch();
              col.refetch();
              usage.refetch();
              queue.refetch();
              briefs.refetch();
              dist.refetch();
              aiStatus.refetch();
            }}
          >
            刷新全站遥测
          </button>
        }
      >
        运行态全景遥测
      </SectionTitle>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {/* 数据库 */}
        <div className="card p-3.5">
          <SectionTitle>数据库与索引</SectionTitle>
          {health.isLoading && <Loading label="读取健康状态…" />}
          {health.error && <ErrorBox error={health.error} />}
          {h && (
            <div className="space-y-1.5 text-xs">
              <div className="flex items-center gap-1.5">
                <span
                  className={clsx(
                    "chip",
                    h.status === "ok" ? TONE_STYLES.emerald.badge : TONE_STYLES.amber.badge,
                  )}
                >
                  {h.status === "ok" ? "服务正常" : "状态降级"}
                </span>
                <span className="chip">
                  完整性 {h.db.integrity === "ok" ? "通过" : h.db.integrity}
                </span>
              </div>
              <Row k="数据库路径" v={h.db.path} truncate title={h.db.path} mono />
              <Row
                k="数据库体积"
                v={`${Math.round(h.db.size_bytes / 1048576)} MB`}
                tabular
              />
              <Row k="在库文章" v={formatNumber(h.counts.articles)} tabular />
              <Row k="FTS 全文索引" v={`${formatNumber(h.db.fts_rows)} 行`} tabular />
              <Row
                k="机构 / 渠道 / 入口"
                v={`${formatNumber(h.counts.publishers)} / ${formatNumber(h.counts.channels)} / ${formatNumber(h.counts.endpoints)}`}
                tabular
              />
            </div>
          )}
        </div>

        {/* 采集状态 */}
        <div className="card p-3.5">
          <SectionTitle
            extra={
              <span
                className={clsx(
                  "chip",
                  h?.scheduler?.running ? TONE_STYLES.emerald.badge : "text-slate-400",
                )}
              >
                调度器 {h?.scheduler?.running ? "运行中" : "未启动"}
              </span>
            }
          >
            采集健康度
          </SectionTitle>
          {col.isLoading && <Loading label="读取采集状态…" />}
          {col.error && <ErrorBox error={col.error} />}
          {c && (
            <div className="space-y-1.5 text-xs">
              <Row
                k="启用订阅"
                v={`${c.subscriptions.enabled} / ${c.subscriptions.total}`}
                tabular
              />
              <Row
                k="最近成功采集"
                v={c.last_success_at ? formatRelativeShanghai(c.last_success_at) : "尚未采集"}
              />
              <Row
                k="正文提取率"
                v={`${c.extraction.success_rate}%（完整 ${c.extraction.ok} · 残缺 ${c.extraction.partial} · 失败 ${c.extraction.failed}）`}
                tabular
              />
              <div className="flex flex-wrap gap-1 pt-1">
                {Object.entries(c.job_states ?? {}).map(([k, v]) => {
                  const meta = getEnumMeta(COLLECTION_JOB_STATUS_META, k, k);
                  return (
                    <span key={k} className={clsx("chip", TONE_STYLES[meta.tone].badge, TABULAR_NUM_CLASS)}>
                      {meta.label} {v}
                    </span>
                  );
                })}
              </div>
              <div className="flex flex-wrap gap-1 pt-0.5">
                {Object.entries(c.endpoint_states ?? {}).map(([k, v]) => {
                  const meta = getEnumMeta(ENDPOINT_STATUS_META, k, k);
                  return (
                    <span key={k} className={clsx("chip", TONE_STYLES[meta.tone].badge, TABULAR_NUM_CLASS)}>
                      {meta.label} {v}
                    </span>
                  );
                })}
              </div>
            </div>
          )}
        </div>

        {/* AI 运行状态 */}
        <div className="card p-3.5">
          <SectionTitle
            extra={
              <span
                className={clsx(
                  "chip",
                  h?.ai?.configured && h?.ai?.enabled
                    ? TONE_STYLES.emerald.badge
                    : TONE_STYLES.amber.badge,
                )}
              >
                {h?.ai?.configured ? (h.ai.enabled ? "AI 已就绪" : "已配置未启用") : "未配置"}
              </span>
            }
          >
            AI 队列与成本
          </SectionTitle>
          {aiStatus.isLoading && <Loading label="读取运行状态…" />}
          {aiStatus.error && <ErrorBox error={aiStatus.error} />}
          {aS && (
            <div className="space-y-2 text-xs">
              <div className="grid grid-cols-2 gap-x-3 gap-y-1">
                <Row k="L2 待初筛" v={formatNumber(aS.queue.l2_queue)} tabular />
                <Row k="L3 待深析" v={formatNumber(aS.queue.l3_queue)} tabular />
                <Row k="处理速率" v={`${aS.queue.throughput_per_hour} 条/时`} tabular />
                <Row k="分析覆盖率" v={`${aS.queue.coverage_pct}%`} tabular />
              </div>

              {aS.rate_series_10min?.length > 0 && (
                <div>
                  <div className="mb-1 text-[10px] text-slate-400">
                    近 3 小时调用速率（每 10 分钟）
                  </div>
                  <div className="flex h-9 items-end gap-[2px]">
                    {(() => {
                      const max = Math.max(1, ...aS.rate_series_10min.map((b) => b.calls));
                      return aS.rate_series_10min.map((b, i) => {
                        const bad = Math.max(0, b.calls - b.ok);
                        return (
                          <div
                            key={i}
                            className="flex flex-1 flex-col justify-end"
                            title={`${b.t} 调用 ${b.calls}（成功 ${b.ok}，失败 ${bad}），${b.credits} credits`}
                          >
                            {bad > 0 && (
                              <div
                                className="rounded-t-sm bg-rose-500/70"
                                style={{ height: `${Math.max(2, (bad / max) * 36)}px` }}
                              />
                            )}
                            {b.ok > 0 && (
                              <div
                                className="rounded-sm bg-emerald-500/75"
                                style={{ height: `${Math.max(2, (b.ok / max) * 36)}px` }}
                              />
                            )}
                            {b.calls === 0 && (
                              <div className="rounded-sm bg-slate-200 dark:bg-slate-800" style={{ height: "2px" }} />
                            )}
                          </div>
                        );
                      });
                    })()}
                  </div>
                </div>
              )}

              <div className="grid grid-cols-2 gap-x-3 gap-y-1 border-t border-slate-100 pt-1.5 dark:border-slate-800">
                <Row
                  k="今日成功率"
                  v={
                    aS.usage.success_rate_pct != null
                      ? `${aS.usage.success_rate_pct}% (${aS.usage.ok_calls_today}/${aS.usage.calls_today})`
                      : "—"
                  }
                  tabular
                />
                <Row
                  k="今日 credits"
                  v={
                    aS.usage.credit_limit
                      ? `${formatCredits(aS.usage.credits_today, { showUnit: false }).text} / ${aS.usage.credit_limit}`
                      : formatCredits(aS.usage.credits_today).text
                  }
                  tabular
                />
                <Row k="历史24h失败" v={`${aS.history.failed_24h ?? 0} 次`} tabular />
                <Row k="今日 tokens" v={formatCompactCount(aS.usage.tokens_today)} tabular />
              </div>
            </div>
          )}
          {!aS && u && (
            <div className="space-y-1 text-xs">
              <Row k="配置状态" v={u.configured ? (u.enabled ? "已启用" : "未启用") : "未配置"} />
              <Row k="今日 tokens" v={`${formatNumber(u.tokens_today)} / ${formatNumber(u.token_limit)}`} tabular />
            </div>
          )}
        </div>

        {/* 当前队列（区分历史累计与当前队列失败） */}
        <div className="card p-3.5">
          <SectionTitle>当前分析队列</SectionTitle>
          {queue.isLoading && <Loading label="读取队列…" />}
          {queue.error && <ErrorBox error={queue.error} />}
          {q && (
            <div className="space-y-1.5 text-xs">
              <Row k="队列待处理" v={formatNumber(q.pending)} tabular />
              <Row k="已完成文章" v={formatNumber(q.analyzed)} tabular />
              <Row k="当前队列失败文章" v={formatNumber(q.failed)} tabular />
              {c?.ai?.failures != null && (
                <Row k="历史累计调用失败" v={formatNumber(c.ai.failures)} tabular />
              )}
              {q.items?.length > 0 && (
                <ul className="mt-1 space-y-0.5 border-t border-slate-100 pt-1.5 text-[11px] text-slate-400 dark:border-slate-800">
                  {q.items.slice(0, 3).map((it) => (
                    <li key={it.article_id} className="truncate">
                      <span className="font-mono">#{it.article_id}</span> {it.title}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </div>

        {/* 最近简报 */}
        <div className="card p-3.5">
          <SectionTitle
            extra={
              <button
                type="button"
                className="btn btn-ghost !py-0.5 !px-2 text-[11px]"
                onClick={() => genBrief.mutate()}
                disabled={genBrief.isPending}
              >
                {genBrief.isPending ? "生成中…" : "生成今日简报"}
              </button>
            }
          >
            每日简报快照
          </SectionTitle>
          {briefs.isLoading && <Loading label="读取简报…" />}
          {briefs.error && <ErrorBox error={briefs.error} />}
          {lastBrief ? (
            <div className="space-y-1.5 text-xs">
              <Row k="简报日期" v={lastBrief.brief_date} tabular />
              <Row k="生成时间" v={formatRelativeShanghai(lastBrief.generated_at)} />
              <Row
                k="编排状态"
                v={getEnumMeta(BRIEF_AI_STATUS_META, lastBrief.ai_status, "已生成").label}
              />
              {lastBrief.review_status === "NEEDS_REVIEW" && <Row k="材料分类" v="历史简报待复核" />}
              <Row k="入选条目" v={formatNumber(lastBrief.count)} tabular />
              {lastBrief.backfill_rebuild && (
                <div className="text-[11px] text-amber-700 dark:text-amber-300">
                  历史日期回溯重建（含历史补采材料）
                </div>
              )}
            </div>
          ) : (
            <div className="text-xs text-slate-400">尚未生成过每日简报。</div>
          )}
          {genBrief.error && <ErrorBox error={genBrief.error} />}
        </div>

        {/* 质量分布 */}
        <div className="card p-3.5">
          <SectionTitle extra={<span className="text-[11px] text-slate-400">近 {dist.data?.window_days ?? 7} 天</span>}>
            价值层级分布
          </SectionTitle>
          {dist.isLoading && <Loading label="读取质量分布…" />}
          {dist.error && <ErrorBox error={dist.error} />}
          {dist.data && (
            <div className="space-y-1.5 text-xs">
              <Row k="高价值占比（S/A）" v={`${dist.data.high_value_ratio}%`} tabular />
              <Row k="窗口样本总量" v={formatNumber(dist.data.total)} tabular />
              <div className="space-y-1 pt-1">
                {(["S", "A", "B", "C", "D", "U"] as const).map((t) => {
                  const n = dist.data?.by_tier?.[t] ?? 0;
                  const pct = dist.data?.total ? (100 * n) / dist.data.total : 0;
                  return (
                    <div key={t} className="flex items-center gap-2">
                      <span className="w-3 font-mono text-[11px] text-slate-500">{t}</span>
                      <span className="h-1.5 flex-1 overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                        <span
                          className={clsx(
                            "block h-full rounded-full",
                            t === "S"
                              ? "bg-rose-500"
                              : t === "A"
                                ? "bg-emerald-500"
                                : t === "B"
                                  ? "bg-sky-500"
                                  : "bg-slate-300 dark:bg-slate-600",
                          )}
                          style={{ width: `${Math.max(pct, n > 0 ? 2 : 0)}%` }}
                        />
                      </span>
                      <span className={clsx("w-20 text-right font-mono text-[11px] text-slate-500", TABULAR_NUM_CLASS)}>
                        {n} ({pct.toFixed(1)}%)
                      </span>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Row({
  k,
  v,
  mono,
  tabular,
  truncate,
  title,
}: {
  k: string;
  v: string;
  mono?: boolean;
  tabular?: boolean;
  truncate?: boolean;
  title?: string;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3">
      <span className="shrink-0 text-slate-400 dark:text-slate-500">{k}</span>
      <span
        title={title}
        className={clsx(
          "text-right text-slate-700 dark:text-slate-200",
          mono && "font-mono text-[11px]",
          tabular && TABULAR_NUM_CLASS,
          truncate ? "min-w-0 truncate max-w-[220px]" : "break-words",
        )}
      >
        {v}
      </span>
    </div>
  );
}
