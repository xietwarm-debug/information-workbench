import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { Empty, ErrorBox, Loading, SectionTitle, Stat, timeAgo } from "../components/ui";
import { CollectionStatus, Job, Subscription } from "../types";

export default function Collect() {
  const qc = useQueryClient();
  const [msg, setMsg] = useState<string | null>(null);
  const status = useQuery<CollectionStatus>({
    queryKey: ["collection-status"], queryFn: api.collectionStatus, refetchInterval: 20_000 });
  const subs = useQuery({ queryKey: ["subscriptions"], queryFn: api.subscriptions });
  const jobs = useQuery({ queryKey: ["jobs"], queryFn: () => api.jobs({ size: 25 }),
    refetchInterval: 20_000 });
  const queue = useQuery({ queryKey: ["analysis-queue"], queryFn: api.analysisQueue });

  const runMut = useMutation({
    mutationFn: () => api.collectRun({ due_only: false, limit: 12 }),
    onSuccess: (r: any) => {
      setMsg(`本轮尝试 ${r.attempted} 个入口，成功 ${r.ok}，新增 ${r.new_articles} 条`);
      qc.invalidateQueries();
    },
    onError: (e: any) => setMsg("采集失败：" + (e?.message ?? "")),
  });
  const oneMut = useMutation({
    mutationFn: (id: number) => api.collectSubscription(id),
    onSuccess: (r: any) => {
      setMsg(r.ok ? `采集完成：新增 ${r.new}，重复 ${r.duplicates}` : `采集失败：${r.error ?? r.error_type}`);
      qc.invalidateQueries();
    },
  });
  const toggleMut = useMutation({
    mutationFn: (p: { id: number; enabled: boolean }) =>
      api.updateSubscription(p.id, { enabled: p.enabled }),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["subscriptions"] }),
  });
  const aiMut = useMutation({
    mutationFn: () => api.analysisRun({ limit: 3 }),
    onSuccess: (r: any) => {
      setMsg(r.ok ? `AI 分析：成功 ${r.analyzed}，失败 ${r.failed}` : `AI 未执行：${r.message ?? r.reason}`);
      qc.invalidateQueries();
    },
  });

  const c = status.data;
  const items = (subs.data?.items ?? []) as Subscription[];
  const jobItems = (jobs.data?.items ?? []) as Job[];

  return (
    <div className="h-full overflow-y-auto p-4 space-y-4">
      <div className="flex items-center gap-2">
        <h1 className="text-sm font-semibold">采集管理</h1>
        <button className="btn btn-primary" onClick={() => runMut.mutate()} disabled={runMut.isPending}>
          {runMut.isPending ? "采集中…" : "立即采集（到期+启用）"}
        </button>
        <button className="btn" onClick={() => aiMut.mutate()} disabled={aiMut.isPending}>
          {aiMut.isPending ? "分析中…" : "运行 AI 分析（3 条）"}
        </button>
        {msg && <span className="text-2xs text-accent">{msg}</span>}
      </div>

      {status.isLoading && <Loading />}
      {status.error && <ErrorBox error={status.error} />}
      {c && (
        <>
          <div className="grid grid-cols-2 gap-2 md:grid-cols-5">
            <Stat label="启用订阅" value={`${c.subscriptions.enabled}/${c.subscriptions.total}`} />
            <Stat label="上次成功" value={c.last_success_at ? timeAgo(c.last_success_at) : "尚未采集"} />
            <Stat label="正文提取成功率"
              value={`${c.extraction.success_rate}%`}
              hint={`ok ${c.extraction.ok} / 部分 ${c.extraction.partial} / 失败 ${c.extraction.failed}`} />
            <Stat label="AI 调用" value={Object.values(c.ai.calls_by_task ?? {}).reduce((a, b) => a + b, 0)}
              hint={`失败 ${c.ai.failures}`} />
            <Stat label="任务" value={Object.values(c.job_states ?? {}).reduce((a, b) => a + b, 0)}
              hint={Object.entries(c.job_states ?? {}).map(([k, v]) => `${k}:${v}`).join(" ")} />
          </div>

          <div className="grid gap-2 md:grid-cols-2">
            <div className="card p-3">
              <SectionTitle>入口运行时状态（10 类健康状态）</SectionTitle>
              <div className="flex flex-wrap gap-1">
                {Object.entries(c.endpoint_states).map(([k, v]) => (
                  <span key={k} className="chip">
                    {k}<span className="font-mono opacity-60">{v}</span>
                  </span>
                ))}
              </div>
              <div className="mt-2 text-3xs text-ink-400">
                说明：NOT_VERIFIED 表示 Phase 1 已登记但本系统尚未采集过（Phase 1 的原始验证状态仍保留在端点记录里）。
              </div>
            </div>
            <div className="card p-3">
              <SectionTitle>文章按领域分布</SectionTitle>
              <div className="flex flex-wrap gap-1">
                {c.articles_by_domain.map((d) => (
                  <span key={d.domain} className="chip">
                    {d.domain}<span className="font-mono opacity-60">{d.count}</span>
                  </span>
                ))}
              </div>
            </div>
          </div>

          <div className="card">
            <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800 flex items-center justify-between">
              <SectionTitle>订阅（{items.length}）</SectionTitle>
              <span className="text-3xs text-ink-400">默认首批只启用核心信源中已验证可采集的入口</span>
            </div>
            <div className="max-h-[340px] overflow-y-auto">
              <table className="w-full text-2xs">
                <thead className="sticky top-0 bg-ink-50 dark:bg-ink-900 text-ink-500">
                  <tr>
                    <th className="text-left px-3 py-1.5 font-medium">机构 / 渠道</th>
                    <th className="text-left px-2 py-1.5 font-medium">类型</th>
                    <th className="text-left px-2 py-1.5 font-medium">状态</th>
                    <th className="text-left px-2 py-1.5 font-medium">频率</th>
                    <th className="text-left px-2 py-1.5 font-medium">上次</th>
                    <th className="text-right px-3 py-1.5 font-medium">操作</th>
                  </tr>
                </thead>
                <tbody>
                  {items.map((s) => (
                    <tr key={s.id} className="border-t border-ink-100 dark:border-ink-800">
                      <td className="px-3 py-1.5">
                        <div className="font-medium truncate max-w-[280px]">{s.publisher}</div>
                        <div className="text-ink-400 truncate max-w-[280px]">{s.channel} · {s.domain}</div>
                      </td>
                      <td className="px-2 py-1.5">
                        <span className="chip">{s.collector}{s.adapter ? `:${s.adapter}` : ""}</span>
                      </td>
                      <td className="px-2 py-1.5">
                        <span className={`chip ${s.collection_state === "OK" ? "text-accent border-accent/40" : ""}`}>
                          {s.collection_state}
                        </span>
                        {s.consecutive_failures > 0 && (
                          <span className="chip text-red-600 border-red-400/40 ml-1">×{s.consecutive_failures}</span>
                        )}
                      </td>
                      <td className="px-2 py-1.5 font-mono">{s.frequency_minutes}m</td>
                      <td className="px-2 py-1.5 text-ink-400">{s.last_run_at ? timeAgo(s.last_run_at) : "—"}</td>
                      <td className="px-3 py-1.5 text-right whitespace-nowrap">
                        <button className="btn !py-0 !px-1.5 text-3xs" onClick={() => oneMut.mutate(s.id)}
                          disabled={oneMut.isPending}>采集</button>
                        <button className="btn !py-0 !px-1.5 text-3xs ml-1"
                          onClick={() => toggleMut.mutate({ id: s.id, enabled: !s.enabled })}>
                          {s.enabled ? "停用" : "启用"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid gap-2 md:grid-cols-2">
            <div className="card p-3">
              <SectionTitle>最近任务</SectionTitle>
              <div className="max-h-72 overflow-y-auto">
                <table className="w-full text-2xs">
                  <thead className="text-ink-500"><tr>
                    <th className="text-left py-1 font-medium">时间</th>
                    <th className="text-left py-1 font-medium">入口</th>
                    <th className="text-left py-1 font-medium">结果</th>
                    <th className="text-right py-1 font-medium">新增/重复</th>
                  </tr></thead>
                  <tbody>
                    {jobItems.map((j) => (
                      <tr key={j.id} className="border-t border-ink-100 dark:border-ink-800">
                        <td className="py-1 text-ink-400">{timeAgo(j.started_at)}</td>
                        <td className="py-1 font-mono text-3xs">{j.ep_id}</td>
                        <td className="py-1">
                          <span className={`chip ${j.status === "SUCCESS" ? "text-accent border-accent/40"
                            : j.status === "FAILED" ? "text-red-600 border-red-400/40" : ""}`}>{j.status}</span>
                          {j.error_type && <span className="ml-1 text-3xs text-ink-400">{j.error_type}</span>}
                        </td>
                        <td className="py-1 text-right font-mono">{j.new_articles}/{j.duplicates}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="card p-3">
              <SectionTitle>异常入口（需要处理）</SectionTitle>
              {c.failing_endpoints.length === 0 ? (
                <div className="text-2xs text-ink-400">暂无连续失败的入口</div>
              ) : (
                <ul className="space-y-1.5 max-h-72 overflow-y-auto">
                  {c.failing_endpoints.map((f) => (
                    <li key={f.ep_id} className="text-2xs">
                      <div className="flex items-center gap-1">
                        <span className="chip text-red-600 border-red-400/40">{f.state}</span>
                        <span className="chip">×{f.failures}</span>
                        <span className="font-medium truncate">{f.publisher}</span>
                      </div>
                      <div className="text-3xs text-ink-400 truncate">{f.error || f.url}</div>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>

          <div className="card p-3">
            <SectionTitle extra={<span className="text-3xs text-ink-400">未配置模型时不会调用，也不会伪造结果</span>}>
              AI 分析队列（待处理 {queue.data?.pending ?? "—"}，已完成 {queue.data?.analyzed ?? "—"}
              ，失败 {queue.data?.failed ?? "—"}）
            </SectionTitle>
            <div className="flex flex-wrap items-center gap-1.5 text-2xs text-ink-500">
              <span className={`chip ${c.ai.usage?.configured && c.ai.usage?.enabled
                ? "text-accent border-accent/40" : "text-amber-700 border-amber-400/50"}`}>
                {c.ai.usage?.configured
                  ? (c.ai.usage?.enabled ? "模型可用" : "已配置未启用") : "未配置模型"}
              </span>
              <span className="chip">今日 tokens {c.ai.usage?.tokens_today ?? "—"}
                <span className="text-ink-400">/{c.ai.usage?.token_limit ?? "—"}</span></span>
              <span className="chip">今日费用 ${(c.ai.usage?.cost_usd_today ?? 0).toFixed(4)}
                <span className="text-ink-400">/${c.ai.usage?.cost_limit_usd ?? "—"}</span></span>
              {c.ai.analysis_rate !== undefined && <span className="chip">分析覆盖率 {c.ai.analysis_rate}%</span>}
              {c.quality && (
                <span className="chip">高价值 S/A {c.quality.high_value_count}（{c.quality.high_value_ratio}%）</span>
              )}
              {c.brief?.last_generated_at && (
                <span className="chip">最近简报 {timeAgo(c.brief.last_generated_at)}</span>
              )}
            </div>
            <div className="mt-1 text-3xs text-ink-400">
              完整的系统状态（数据库 / 采集 / AI / 待分析 / 质量分布）在「系统设置」页顶部一屏可见。
            </div>
          </div>
        </>
      )}
    </div>
  );
}
