import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "./ui";
import {
  AnalysisQueue, AnalysisStatus, AnalysisUsage, BriefListItem, CollectionStatus, Health,
  QualityDistribution,
} from "../types";

/**
 * 系统状态区块：全部数字来自真实接口
 *   /health（数据库 / 调度器 / AI 是否可用）
 *   /collections/status（采集状态、入口状态）
 *   /analysis/usage（当日 tokens / 费用）、/analysis/queue（待分析数量）
 *   /briefs（最近简报生成时间）、/quality/distribution（质量分布 high_value_ratio / by_tier）
 */
export default function SystemStatus() {
  const qc = useQueryClient();
  const health = useQuery<Health>({
    queryKey: ["health"], queryFn: api.health, refetchInterval: 60_000,
  });
  const col = useQuery<CollectionStatus>({
    queryKey: ["collection-status"], queryFn: api.collectionStatus, refetchInterval: 60_000,
  });
  const usage = useQuery<AnalysisUsage>({
    queryKey: ["analysis-usage"], queryFn: api.analysisUsage, refetchInterval: 60_000,
  });
  const queue = useQuery<AnalysisQueue>({
    queryKey: ["analysis-queue"], queryFn: api.analysisQueue, refetchInterval: 60_000,
  });
  const aiStatus = useQuery<AnalysisStatus>({
    queryKey: ["analysis-status"], queryFn: api.analysisStatus, refetchInterval: 30_000,
  });
  const briefs = useQuery<{ items: BriefListItem[] }>({
    queryKey: ["briefs"], queryFn: () => api.briefs(3), refetchInterval: 120_000,
  });
  const dist = useQuery<QualityDistribution>({
    queryKey: ["quality-distribution", 7], queryFn: () => api.qualityDistribution(7),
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
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <SectionTitle extra={
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
            onClick={() => {
              health.refetch(); col.refetch(); usage.refetch();
              queue.refetch(); briefs.refetch(); dist.refetch(); aiStatus.refetch();
            }}>
            刷新
          </button>
        }>
          系统状态
        </SectionTitle>
      </div>

      <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
        {/* 数据库 */}
        <div className="card p-3">
          <SectionTitle>数据库</SectionTitle>
          {health.isLoading && <Loading label="读取健康状态…" />}
          {health.error && <ErrorBox error={health.error} />}
          {h && (
            <div className="space-y-1 text-2xs">
              <div className="flex items-center gap-1.5">
                <span className={`chip ${h.status === "ok"
                  ? "text-accent border-accent/40" : "text-amber-700 border-amber-400/50"}`}>
                  {h.status}
                </span>
                <span className="chip">完整性 {h.db.integrity}</span>
              </div>
              <Row k="路径" v={h.db.path} mono />
              <Row k="大小" v={`${Math.round(h.db.size_bytes / 1048576)} MB`} />
              <Row k="信息条数" v={String(h.counts.articles)} />
              <Row k="FTS 索引" v={`${h.db.fts_rows} 行（trigram）`} />
              <Row k="机构 / 渠道 / 入口" v={`${h.counts.publishers} / ${h.counts.channels} / ${h.counts.endpoints}`} />
            </div>
          )}
        </div>

        {/* 采集状态 */}
        <div className="card p-3">
          <SectionTitle extra={
            <span className={`chip ${h?.scheduler?.running ? "text-accent border-accent/40" : "text-ink-400"}`}>
              调度器 {h?.scheduler?.running ? "运行中" : "未启动"}
            </span>
          }>
            采集状态
          </SectionTitle>
          {col.isLoading && <Loading label="读取采集状态…" />}
          {col.error && <ErrorBox error={col.error} />}
          {c && (
            <div className="space-y-1 text-2xs">
              <Row k="启用订阅" v={`${c.subscriptions.enabled} / ${c.subscriptions.total}`} />
              <Row k="最近成功采集" v={c.last_success_at ? timeAgo(c.last_success_at) : "尚未采集"} />
              <Row k="正文提取成功率" v={`${c.extraction.success_rate}%（ok ${c.extraction.ok} / 部分 ${c.extraction.partial} / 失败 ${c.extraction.failed}）`} />
              <Row k="任务状态" v={Object.entries(c.job_states ?? {}).map(([k, v]) => `${k}:${v}`).join(" ")} />
              <div className="flex flex-wrap gap-1 pt-1">
                {Object.entries(c.endpoint_states ?? {}).map(([k, v]) => (
                  <span key={k} className={`chip ${k === "OK" ? "text-accent border-accent/40" : ""}`}>
                    {k}<span className="font-mono opacity-60">{v}</span>
                  </span>
                ))}
              </div>
              {c.failing_endpoints?.length > 0 && (
                <div className="text-3xs text-amber-700 dark:text-amber-400">
                  有 {c.failing_endpoints.length} 个入口最近失败（详见「采集管理」）
                </div>
              )}
            </div>
          )}
        </div>

        {/* AI 运行状态（v0.2.3：队列速度 / 成功率 / credits / 失败原因） */}
        <div className="card p-3">
          <SectionTitle extra={
            <span className={`chip ${h?.ai?.configured && h?.ai?.enabled
              ? "text-accent border-accent/40" : "text-amber-700 border-amber-400/50"}`}>
              {h?.ai?.configured ? (h.ai.enabled ? "可用" : "已配置但未启用") : "未配置"}
            </span>
          }>
            AI 运行状态
          </SectionTitle>
          {aiStatus.isLoading && <Loading label="读取运行状态…" />}
          {aiStatus.error && <ErrorBox error={aiStatus.error} />}
          {aS && (
            <div className="space-y-2 text-2xs">
              {/* 队列 */}
              <div className="grid grid-cols-2 gap-x-3 gap-y-1">
                <Row k="L2 待分析" v={String(aS.queue.l2_queue)} />
                <Row k="L3 待深度" v={String(aS.queue.l3_queue)} />
                <Row k="队列合计" v={String(aS.queue.queue_total)} />
                <Row k="处理速度" v={`${aS.queue.throughput_per_hour} 条/小时`} />
                <Row k="已分析" v={`${aS.queue.ai_verified}（L2 ${aS.queue.ai_level2} / L3 ${aS.queue.ai_level3}）`} />
                <Row k="覆盖率" v={`${aS.queue.coverage_pct}%`} />
                <Row k="缓存失效待重跑" v={`L2 ${aS.queue.stale_cache_l2} · L3 ${aS.queue.stale_cache_l3}`} />
                <Row k="补采保护" v={`超过 ${aS.queue.backfill_days_guard} 天不排队`} />
              </div>

              {/* 10 分钟速率条 */}
              {aS.rate_series_10min?.length > 0 && (
                <div>
                  <div className="text-3xs text-ink-400 mb-1">
                    最近 3 小时调用量（每 10 分钟，绿=成功 / 红=失败）
                  </div>
                  <div className="flex items-end gap-[2px] h-10">
                    {(() => {
                      const max = Math.max(
                        1, ...aS.rate_series_10min.map((b) => b.calls));
                      return aS.rate_series_10min.map((b, i) => {
                        const bad = Math.max(0, b.calls - b.ok);
                        return (
                          <div key={i} className="flex-1 flex flex-col justify-end"
                            title={`${b.t} 调用 ${b.calls}（成功 ${b.ok}，失败 ${bad}），${b.credits} credits`}>
                            {bad > 0 && (
                              <div className="bg-red-500/60 rounded-t-sm"
                                style={{ height: `${Math.max(2, (bad / max) * 40)}px` }} />
                            )}
                            {b.ok > 0 && (
                              <div className="bg-accent/70 rounded-sm"
                                style={{ height: `${Math.max(2, (b.ok / max) * 40)}px` }} />
                            )}
                            {b.calls === 0 && (
                              <div className="bg-ink-200 dark:bg-ink-700 rounded-sm" style={{ height: "2px" }} />
                            )}
                          </div>
                        );
                      });
                    })()}
                  </div>
                  <div className="flex justify-between text-3xs text-ink-400 mt-0.5">
                    <span>{aS.rate_series_10min[0]?.t}</span>
                    <span>{aS.rate_series_10min[aS.rate_series_10min.length - 1]?.t}</span>
                  </div>
                </div>
              )}

              {/* 成功率与成本 */}
              <div className="grid grid-cols-2 gap-x-3 gap-y-1 border-t border-ink-200/60 dark:border-ink-700/60 pt-1.5">
                <Row k="今日成功率" v={aS.usage.success_rate_pct != null
                  ? `${aS.usage.success_rate_pct}%（${aS.usage.ok_calls_today}/${aS.usage.calls_today}）`
                  : "—"} />
                <Row k="24h 成功率" v={aS.history.success_rate_24h_pct != null
                  ? `${aS.history.success_rate_24h_pct}%（${aS.history.ok_24h}/${aS.history.calls_24h}）`
                  : "—"} />
                <Row k="今日 credits" v={aS.usage.credit_limit
                  ? `${aS.usage.credits_today} / ${aS.usage.credit_limit}`
                  : String(aS.usage.credits_today ?? 0)} />
                <Row k="剩余 credits" v={String(aS.usage.remaining_credits ?? "—")} />
                <Row k="平均每调用" v={`${aS.usage.avg_credits_per_call ?? 0} credits`} />
                <Row k="还可处理" v={aS.usage.affordable_calls_left != null
                  ? `约 ${aS.usage.affordable_calls_left} 次调用` : "—"} />
                <Row k="失败调用" v={`${aS.usage.failed_calls_today ?? 0} 次`} />
                <Row k="失败已花费" v={`${aS.usage.failed_credits_today ?? 0} credits`} />
                <Row k="今日 tokens" v={`${aS.usage.tokens_today}（上限 ${aS.usage.token_limit}）`} />
                <Row k="24h credits" v={String(aS.history.credits_24h ?? "—")} />
              </div>

              {/* 失败原因 */}
              {aS.history.failure_reasons && aS.history.failure_reasons.length > 0 && (
                <div className="border-t border-ink-200/60 dark:border-ink-700/60 pt-1.5">
                  <div className="text-3xs text-ink-400 mb-1">失败原因（24h Top 5）</div>
                  <ul className="space-y-0.5">
                    {aS.history.failure_reasons.map(([reason, n]) => (
                      <li key={reason} className="flex justify-between gap-2 text-3xs">
                        <span className="truncate">{reason}</span>
                        <span className="font-mono text-ink-400">{n}</span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}

              <div className="text-3xs text-ink-400 leading-relaxed border-t border-ink-200/60 dark:border-ink-700/60 pt-1.5">
                模型 <span className="font-mono">{aS.queue.models.classify}</span> ·
                提示词 <span className="font-mono">{aS.queue.prompt_version}</span> ·
                地址 <span className="font-mono">{aS.usage.base_url}</span>
              </div>
            </div>
          )}
          {!aS && u && (
            <div className="space-y-1 text-2xs">
              <Row k="configured / enabled" v={`${u.configured} / ${u.enabled}`} mono />
              <Row k="今日 tokens" v={`${u.tokens_today}（上限 ${u.token_limit}）`} />
              {!u.configured && (
                <div className="text-3xs text-ink-400 leading-relaxed">
                  未配置模型：分析与简报只走规则，不会调用外部 API，也不会伪造内容。
                </div>
              )}
            </div>
          )}
        </div>

        {/* 待分析数量 */}
        <div className="card p-3">
          <SectionTitle>待分析数量</SectionTitle>
          {queue.isLoading && <Loading label="读取队列…" />}
          {queue.error && <ErrorBox error={queue.error} />}
          {q && (
            <div className="space-y-1 text-2xs">
              <Row k="待分析" v={String(q.pending)} />
              <Row k="已分析" v={String(q.analyzed)} />
              <Row k="失败" v={String(q.failed)} />
              {c?.ai?.analysis_rate != null && <Row k="分析覆盖率" v={`${c.ai.analysis_rate}%`} />}
              {q.items?.length > 0 && (
                <ul className="mt-1 space-y-0.5 text-3xs text-ink-400">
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
        <div className="card p-3">
          <SectionTitle extra={
            <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
              onClick={() => genBrief.mutate()} disabled={genBrief.isPending}>
              {genBrief.isPending ? "生成中…" : "生成今日简报"}
            </button>
          }>
            最近简报
          </SectionTitle>
          {briefs.isLoading && <Loading label="读取简报…" />}
          {briefs.error && <ErrorBox error={briefs.error} />}
          {lastBrief ? (
            <div className="space-y-1 text-2xs">
              <Row k="日期" v={lastBrief.brief_date} />
              <Row k="生成时间" v={`${timeAgo(lastBrief.generated_at)}（${lastBrief.generated_at}）`} />
              <Row k="AI 状态" v={lastBrief.ai_status} />
              <Row k="条目数" v={String(lastBrief.count)} />
              {lastBrief.backfill_rebuild && (
                <div className="text-3xs text-amber-700 dark:text-amber-400">
                  该简报为历史日期回溯生成（重建自历史补采）
                </div>
              )}
            </div>
          ) : (
            <div className="text-2xs text-ink-400">还没有生成过简报。</div>
          )}
          {genBrief.error && <ErrorBox error={genBrief.error} />}
        </div>

        {/* 质量分布 */}
        <div className="card p-3">
          <SectionTitle extra={<span className="text-3xs text-ink-400">近 {dist.data?.window_days ?? 7} 天</span>}>
            质量分布
          </SectionTitle>
          {dist.isLoading && <Loading label="读取质量分布…" />}
          {dist.error && <ErrorBox error={dist.error} />}
          {dist.data && (
            <div className="space-y-1.5 text-2xs">
              <Row k="高价值占比（S/A 且窗口内）" v={`${dist.data.high_value_ratio}%`} />
              <Row k="样本条数" v={String(dist.data.total)} />
              <div className="space-y-1 pt-0.5">
                {(["S", "A", "B", "C", "D", "U"] as const).map((t) => {
                  const n = dist.data?.by_tier?.[t] ?? 0;
                  const pct = dist.data?.total ? (100 * n) / dist.data.total : 0;
                  return (
                    <div key={t} className="flex items-center gap-1.5">
                      <span className="w-3 font-mono text-3xs text-ink-500">{t}</span>
                      <span className="h-1.5 flex-1 rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
                        <span className={`block h-full ${t === "S" ? "bg-signal-high"
                          : t === "A" ? "bg-accent" : t === "U" ? "bg-ink-400" : "bg-ink-300 dark:bg-ink-600"}`}
                          style={{ width: `${Math.max(pct, n > 0 ? 1.5 : 0)}%` }} />
                      </span>
                      <span className="font-mono text-3xs text-ink-400 w-16 text-right">
                        {n}（{pct.toFixed(1)}%）
                      </span>
                    </div>
                  );
                })}
              </div>
              <div className="text-3xs text-ink-400 leading-relaxed">
                {dist.data.tiers_legend?.S ? `S = ${dist.data.tiers_legend.S}` : ""}
              </div>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Row({ k, v, mono }: { k: string; v: string; mono?: boolean }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <span className="text-ink-400 shrink-0">{k}</span>
      <span className={`text-right break-all ${mono ? "font-mono text-3xs" : ""}`}>{v}</span>
    </div>
  );
}
