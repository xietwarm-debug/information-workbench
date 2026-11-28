import io

PATH = r"E:\Work\search\information-workbench\frontend\src\pages\ResearchTask.tsx"

CONTENT = """import { useState } from "react";
import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import {
  RESEARCH_DISCOVERY_TYPE_LABEL, RESEARCH_GAP_STATUS_LABEL, RESEARCH_GAP_TYPE_LABEL,
  RESEARCH_MODE_LABEL, RESEARCH_TASK_STATUS_LABEL, RESEARCH_TASK_TYPE_LABEL,
  ResearchReport, ResearchTaskDetail,
} from "../types";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

/** sqlite 原样返回的 JSON 列可能是字符串，统一解析成字符串数组 */
function jsonList(v: unknown): string[] {
  if (Array.isArray(v)) return v.map((x) => String(x)).filter(Boolean);
  if (typeof v === "string" && v.trim()) {
    try {
      const p = JSON.parse(v);
      if (Array.isArray(p)) return p.map((x) => String(x)).filter(Boolean);
    } catch {
      /* 非 JSON：按纯文本处理 */
    }
    return [v];
  }
  return [];
}

const num = (v: unknown, digits = 2): string =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(digits);

function Row({ k, v }: { k: string; v: ReactNode }) {
  return (
    <div className="flex justify-between gap-3 text-2xs py-0.5">
      <span className="text-ink-400 shrink-0">{k}</span>
      <span className="text-ink-700 dark:text-ink-200 text-right">{v}</span>
    </div>
  );
}

/**
 * 研究任务详情（v0.4）：计划 / 查询 / 结果 / 证据发现 / 缺口 / 执行与报告
 * 关键约束：effective_new_info=false 时必须显著提示"本次没有发现实质新证据"。
 */
export default function ResearchTask() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [report, setReport] = useState<ResearchReport | null>(null);
  const [exported, setExported] = useState<any>(null);
  const [discovered, setDiscovered] = useState<any>(null);

  const q = useQuery<ResearchTaskDetail>({
    queryKey: ["research-task", id], queryFn: () => api.researchTask(id), enabled: !!id,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["research-task", id] });
    qc.invalidateQueries({ queryKey: ["research-overview"] });
  };

  const run = useMutation({
    mutationFn: (rounds: number | null) => api.runResearchTask(id, rounds),
    onSuccess: refresh,
  });
  const pause = useMutation({ mutationFn: () => api.pauseResearchTask(id), onSuccess: refresh });
  const resume = useMutation({ mutationFn: () => api.resumeResearchTask(id), onSuccess: refresh });
  const cancel = useMutation({ mutationFn: () => api.cancelResearchTask(id), onSuccess: refresh });
  const mkReport = useMutation({
    mutationFn: () => api.researchTaskReport(id),
    onSuccess: (r) => { setReport(r); setExported(null); refresh(); },
  });
  const exportReport = useMutation({
    mutationFn: (rid: string) => api.exportResearchReport(rid),
    onSuccess: (r) => setExported(r),
  });
  const discover = useMutation({
    mutationFn: () => api.discoverResearchSources(id),
    onSuccess: (r) => { setDiscovered(r); refresh(); },
  });

  if (q.isLoading) return <div className="p-4"><Loading label="读取研究任务…" /></div>;
  if (q.error) return <div className="p-4"><ErrorBox error={q.error} /></div>;
  const d = q.data;
  if (!d) return <div className="p-4 text-2xs text-ink-400">任务不存在。</div>;

  const t = d.task;
  const plan = d.plans[0];
  const cost = Number(t.actual_cost || 0);
  const budget = Number(t.budget_limit || 0);
  const pct = budget > 0 ? Math.min(100, Math.round((cost / budget) * 100)) : 0;
  const running = t.status === "RUNNING" || t.status === "QUEUED";
  const busy = run.isPending;

  return (
    <div className="p-3 space-y-2">
      <SectionTitle extra={
        <div className="flex items-center gap-1.5">
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs" onClick={() => nav("/research")}>
            返回主动研究
          </button>
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs" onClick={() => q.refetch()}
            disabled={q.isFetching}>
            {q.isFetching ? "刷新中…" : "刷新"}
          </button>
        </div>
      }>
        研究任务详情
      </SectionTitle>

      {/* 头部 */}
      <div className="card p-3">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className="chip text-3xs text-accent border-accent/40">
                {RESEARCH_TASK_STATUS_LABEL[t.status] || t.status}
              </span>
              <span className="chip text-3xs">{RESEARCH_TASK_TYPE_LABEL[t.task_type] || t.task_type}</span>
              <span className="chip text-3xs">{RESEARCH_MODE_LABEL[t.mode] || t.mode}</span>
              <span className="chip text-3xs">优先级 P{t.priority}</span>
              <span className="chip text-3xs font-mono text-ink-400">{t.task_id}</span>
              {t.target_event_id && (
                <button className="chip text-3xs font-mono text-accent border-accent/40"
                  onClick={() => nav(`/events/${t.target_event_id}`)}>
                  事件 {t.target_event_id}
                </button>
              )}
            </div>
            <h1 className="text-[15px] font-semibold leading-snug mt-1">
              {t.question || "（未填写提问：按事件缺口自动生成计划）"}
            </h1>
            <div className="text-3xs text-ink-400 mt-0.5">
              创建 {timeAgo(t.created_at)}
              {t.started_at && <> · 开始 {timeAgo(t.started_at)}</>}
              {t.completed_at && <> · 结束 {timeAgo(t.completed_at)}</>}
            </div>
          </div>
          <div className="shrink-0 text-right">
            <div className="font-mono text-[17px] leading-none">
              {num(cost)} <span className="text-3xs text-ink-400">/ {num(budget)} credits</span>
            </div>
            <div className="mt-1 h-1.5 w-32 ml-auto rounded bg-ink-100 dark:bg-ink-800 overflow-hidden">
              <div className="h-1.5 rounded bg-accent" style={{ width: pct + "%" }} />
            </div>
            <div className="text-3xs text-ink-400 mt-0.5">预算使用 {pct}%</div>
          </div>
        </div>
        <div className="mt-2 grid grid-cols-2 md:grid-cols-6 gap-2">
          {([
            ["轮次", t.current_iteration + " / " + t.max_iterations],
            ["查询数", String(t.queries_used)],
            ["抓取页数", String(t.pages_fetched)],
            ["新增文章", String(t.new_articles)],
            ["新增证据", String(t.new_evidence)],
            ["解决缺口", String(t.gaps_resolved)],
          ] as [string, string][]).map(([k, v]) => (
            <div key={k} className="rounded-md border border-ink-200 dark:border-ink-800 px-2 py-1">
              <div className="text-3xs text-ink-400">{k}</div>
              <div className="font-mono text-2xs text-ink-800 dark:text-ink-100">{v}</div>
            </div>
          ))}
        </div>
        {t.summary && <div className="text-2xs text-ink-600 dark:text-ink-300 mt-1.5">{t.summary}</div>}
        {t.error && (
          <div className="text-2xs text-red-600 dark:text-red-400 mt-1">错误：{t.error}</div>
        )}
      </div>

      {/* 无实质新证据：显著提示，不允许用文字摘要冒充成果 */}
      {!d.effective_new_info && (
        <div className="rounded-lg border border-amber-400/60 bg-amber-50 dark:bg-amber-950/30 px-3 py-2">
          <div className="text-[13px] font-semibold text-amber-800 dark:text-amber-300">
            本次没有发现实质新证据
          </div>
          <div className="text-3xs text-amber-700 dark:text-amber-400 mt-0.5 leading-relaxed">
            effective_new_info = false：本次执行没有新增文章，也没有记录到新的证据发现。
            下面的查询记录与计划只说明"搜过什么"，不代表已经核实了任何主张。
          </div>
        </div>
      )}

      <div className="grid grid-cols-12 gap-2 items-start">
        {/* 左：计划 / 查询 / 结果 / 发现 / 缺口 */}
        <div className="col-span-12 lg:col-span-8 space-y-2">
          <div className="card p-3">
            <SectionTitle extra={
              <span className="text-3xs text-ink-400">
                共 {d.plans.length} 份{plan ? "｜当前 v" + plan.version : ""}
              </span>
            }>
              搜索计划
            </SectionTitle>
            {!plan && (
              <div className="text-2xs text-ink-400">
                还没有生成搜索计划。点右侧「执行一轮」后由 planner 依据事件缺口生成。
              </div>
            )}
            {plan && (
              <div className="space-y-1">
                <div className="text-2xs leading-relaxed text-ink-800 dark:text-ink-100">
                  {plan.goal || "（计划未写目标）"}
                </div>
                <div className="flex flex-wrap gap-1 mt-1">
                  {jsonList(plan.keywords_zh).map((k) => (
                    <span key={"zh-" + k} className="chip text-3xs">中文 · {k}</span>
                  ))}
                  {jsonList(plan.keywords_en).map((k) => (
                    <span key={"en-" + k} className="chip text-3xs">EN · {k}</span>
                  ))}
                  {jsonList(plan.keywords_local).map((k) => (
                    <span key={"lo-" + k} className="chip text-3xs">本地 · {k}</span>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-x-4 mt-1">
                  <Row k="最多查询" v={plan.max_queries + " 条"} />
                  <Row k="最多抓取" v={plan.max_pages + " 页"} />
                  <Row k="计划预算" v={num(plan.budget) + " credits"} />
                  <Row k="计划花费" v={num(plan.credits) + " credits"} />
                </div>
                {jsonList(plan.claims_to_verify).length > 0 && (
                  <div className="text-3xs text-ink-500 mt-1">
                    待核实主张：{jsonList(plan.claims_to_verify).join("；")}
                  </div>
                )}
                <div className="text-3xs text-ink-500 mt-1">
                  成功条件：{plan.success_criteria || "—"}
                </div>
                <div className="text-3xs text-ink-500">终止条件：{plan.stop_criteria || "—"}</div>
              </div>
            )}
          </div>

          <div className="card p-3">
            <SectionTitle extra={<span className="text-3xs text-ink-400">{d.queries.length} 条</span>}>
              已执行查询
            </SectionTitle>
            {d.queries.length === 0 ? (
              <div className="text-2xs text-ink-400">还没有执行过查询。</div>
            ) : (
              <div className="overflow-auto">
                <table className="w-full text-3xs">
                  <thead>
                    <tr className="text-ink-400">
                      <th className="text-left font-normal py-0.5">查询</th>
                      <th className="text-left font-normal">语言</th>
                      <th className="text-left font-normal">服务</th>
                      <th className="text-left font-normal">结果数</th>
                      <th className="text-left font-normal">有效数</th>
                      <th className="text-left font-normal">状态</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.queries.map((x) => (
                      <tr key={x.query_id} className="border-t border-ink-100 dark:border-ink-800">
                        <td className="py-1 pr-2 max-w-[320px] break-words">
                          {x.query}
                          {x.error && <div className="text-red-600 dark:text-red-400">{x.error}</div>}
                        </td>
                        <td className="pr-2 text-ink-500">{x.language || "—"}</td>
                        <td className="pr-2 text-ink-500">{x.provider || "—"}</td>
                        <td className="pr-2 font-mono">{x.results_count}</td>
                        <td className="pr-2 font-mono">{x.valid_results}</td>
                        <td>{x.status}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card p-3">
            <SectionTitle extra={
              <span className="text-3xs text-ink-400">
                {d.results.length} 条｜接受 {d.results.filter((r) => r.decision === "ACCEPT").length}
              </span>
            }>
              搜索结果与判断
            </SectionTitle>
            {d.results.length === 0 ? (
              <div className="text-2xs text-ink-400">
                还没有搜索结果。搜索服务不可用或查询未执行时，这里就是空的——不会补任何假结果。
              </div>
            ) : (
              <div className="max-h-[420px] overflow-auto">
                <table className="w-full text-3xs">
                  <thead>
                    <tr className="text-ink-400">
                      <th className="text-left font-normal py-0.5">标题</th>
                      <th className="text-left font-normal">域名</th>
                      <th className="text-left font-normal">质量分</th>
                      <th className="text-left font-normal">判断</th>
                      <th className="text-left font-normal">原文</th>
                    </tr>
                  </thead>
                  <tbody>
                    {d.results.map((r) => (
                      <tr key={r.result_id} className="border-t border-ink-100 dark:border-ink-800 align-top">
                        <td className="py-1 pr-2">
                          <a href={r.url} target="_blank" rel="noreferrer"
                            className="text-ink-800 dark:text-ink-100 hover:text-accent break-words">
                            {r.title || r.url}
                          </a>
                          {r.reject_reason && (
                            <div className="text-ink-400 mt-0.5">拒绝原因：{r.reject_reason}</div>
                          )}
                        </td>
                        <td className="pr-2 text-ink-500">{r.domain || "—"}</td>
                        <td className="pr-2 font-mono text-ink-500">{num(r.quality_score)}</td>
                        <td className="pr-2">
                          <span className={`chip text-3xs ${r.decision === "ACCEPT"
                            ? "text-emerald-700 border-emerald-300 dark:text-emerald-400"
                            : "text-ink-400"}`}>{r.decision}</span>
                        </td>
                        <td>{r.is_primary ? "是" : "否"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          <div className="card p-3">
            <SectionTitle extra={<span className="text-3xs text-ink-400">{d.discoveries.length} 条</span>}>
              已发现证据
            </SectionTitle>
            {d.discoveries.length === 0 ? (
              <div className="text-2xs text-ink-400">
                本次没有发现新证据（evidence_discoveries 为空）。这就是 effective_new_info=false 的原因。
              </div>
            ) : (
              <div className="space-y-1">
                {d.discoveries.map((x) => (
                  <div key={x.article_id} className="text-2xs border-b border-ink-100 dark:border-ink-800 pb-1">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <button className="font-mono text-3xs text-accent underline decoration-dotted"
                        onClick={() => nav(`/article/${x.article_id}`)}>#{x.article_id}</button>
                      <span className="chip text-3xs">
                        {RESEARCH_DISCOVERY_TYPE_LABEL[x.discovery_type] || x.discovery_type}
                      </span>
                      <span className={`chip text-3xs ${x.is_independent
                        ? "text-emerald-700 border-emerald-300 dark:text-emerald-400" : ""}`}>
                        {x.is_independent ? "独立来源" : "非独立"}
                      </span>
                    </div>
                    <div className="text-ink-700 dark:text-ink-200 mt-0.5 leading-snug">
                      {x.original_title || "（标题为空）"}
                    </div>
                    {x.note && <div className="text-3xs text-ink-400">{x.note}</div>}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card p-3">
            <SectionTitle extra={<span className="text-3xs text-ink-400">{d.gaps.length} 条</span>}>
              事件证据缺口
            </SectionTitle>
            {d.gaps.length === 0 ? (
              <div className="text-2xs text-ink-400">
                该事件还没有登记缺口（可在事件详情页点「分析证据缺口」）。
              </div>
            ) : (
              <div className="space-y-1">
                {d.gaps.map((g) => (
                  <div key={g.gap_id} className="text-2xs">
                    <span className="chip text-3xs mr-1">{RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}</span>
                    <span className="chip text-3xs mr-1">
                      {RESEARCH_GAP_STATUS_LABEL[g.status] || g.status}
                    </span>
                    <span className="text-ink-700 dark:text-ink-200">{g.description}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* 右：操作 / 执行结果 / 报告 / 用量 */}
        <div className="col-span-12 lg:col-span-4 space-y-2">
          <div className="card p-2">
            <div className="text-3xs text-ink-400 mb-1">操作</div>
            <div className="grid grid-cols-2 gap-1.5">
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => run.mutate(1)} disabled={busy}>执行一轮</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => run.mutate(null)} disabled={busy}>跑到底</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => pause.mutate()} disabled={pause.isPending}>暂停</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => resume.mutate()} disabled={resume.isPending}>继续</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => cancel.mutate()} disabled={cancel.isPending}>取消</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => discover.mutate()} disabled={discover.isPending}>
                {discover.isPending ? "发现中…" : "发现候选信源"}
              </button>
            </div>
            <button className="btn btn-primary w-full !py-0.5 text-3xs mt-1.5"
              onClick={() => mkReport.mutate()} disabled={mkReport.isPending}>
              {mkReport.isPending ? "生成中…" : "生成研究报告"}
            </button>
            <div className="text-3xs text-ink-400 mt-1 leading-relaxed">
              {running ? "任务仍在队列/运行中；执行期间请不要重复点击。" : "任务已结束的轮次不可逆。"}
            </div>
          </div>

          {run.isPending && (
            <div className="card p-2 text-2xs text-ink-500">
              正在执行研究轮次（真实的搜索与抓取，可能需要几十秒）…
            </div>
          )}
          {run.error && (
            <div className="card p-2 text-2xs text-red-600 dark:text-red-400">
              执行失败：{(run.error as Error).message}
            </div>
          )}
          {run.data && (
            <div className="card p-2">
              <div className="text-2xs font-medium">本次执行结果</div>
              <div className="text-3xs text-ink-500 mt-0.5">
                {run.data.rounds} 轮｜状态 {run.data.status ?? "—"}｜花费 {num(run.data.actual_cost)} credits
                ｜新增文章 {run.data.new_articles ?? 0}｜新增证据 {run.data.new_evidence ?? 0}
              </div>
              {(run.data.detail || []).map((r: any, i: number) => (
                <div key={i} className="text-3xs text-ink-400 mt-0.5">
                  第 {r.round ?? i + 1} 轮：查询 {r.queries?.length ?? 0} 条｜结果 {r.results ?? 0}
                  ｜接受 {r.accepted ?? 0}｜导入 {r.imported ?? 0}
                  {r.stopped ? "｜停止 " + r.stopped : ""}
                  {r.error ? "｜错误 " + r.error : ""}
                </div>
              ))}
            </div>
          )}

          {discovered && (
            <div className="card p-2 text-2xs">
              候选信源：本次新建 {discovered.created ?? 0} 个
              {(discovered.items || []).map((x: any) => (
                <div key={x.candidate_id} className="text-3xs text-ink-500 mt-0.5">
                  {x.domain}（{x.tier || "—"}）
                </div>
              ))}
              <button className="text-3xs text-accent underline decoration-dotted mt-1"
                onClick={() => nav("/sources/candidates")}>去候选信源页审阅</button>
            </div>
          )}

          {report && (
            <div className="card p-2.5">
              <div className="text-2xs font-medium">
                报告已生成（{report.ai_status === "AI" ? "AI 撰写摘要" : "AI 不可用，仅结构化档案"}）
                · 花费 {num(report.credits)} credits
              </div>
              <div className="text-3xs text-ink-400 mt-0.5">
                报告 ID：<span className="font-mono">{report.report_id}</span>
              </div>
              <div className="mt-1 max-h-[420px] overflow-auto whitespace-pre-wrap rounded border border-ink-100 dark:border-ink-800 p-2 text-3xs leading-relaxed text-ink-700 dark:text-ink-200">
                {report.markdown || "（报告正文为空）"}
              </div>
              <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
                <button className="btn btn-ghost !py-0.5 text-3xs"
                  onClick={() => exportReport.mutate(report.report_id)}
                  disabled={exportReport.isPending}>
                  {exportReport.isPending ? "导出中…" : "导出报告"}
                </button>
                {exported?.path && (
                  <span className="text-3xs text-ink-500 break-all">
                    已导出 {exported.chars ?? 0} 字符 → {exported.path}
                  </span>
                )}
              </div>
            </div>
          )}

          <div className="card p-2">
            <div className="text-3xs text-ink-400 mb-1">本任务用量</div>
            {d.usage.length === 0 && <div className="text-3xs text-ink-400">还没有用量记录。</div>}
            {d.usage.map((u) => (
              <div key={u.kind} className="flex justify-between text-3xs py-0.5">
                <span className="text-ink-500">{u.kind}</span>
                <span className="font-mono text-ink-400">{u.n} 次 · {num(u.credits)} credits</span>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
"""

io.open(PATH, "w", encoding="utf-8", newline="\n").write(CONTENT)
s = io.open(PATH, encoding="utf-8").read()
for probe in ["本次没有发现实质新证据", "搜索计划", "已执行查询", "导出报告", "发现候选信源"]:
    print("probe", probe, probe in s)
print("lines:", s.count(chr(10)))
