import { useState } from "react";
import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import { ResearchReport, ResearchTaskDetail } from "../types";
import {
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SlideDrawer,
} from "../components/UIPrimitives";
import {
  EpistemicBadge,
  EpistemicCallout,
  QuoteMatchBadge,
} from "../components/EvidenceBadge";
import { SectionTitle } from "../components/ui";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatCredits,
  formatNumber,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import {
  DISCOVERY_TYPE_META,
  EXTRACTION_STATUS_META,
  PIPELINE_STEP_META,
  TONE_STYLES,
  evidenceClassMeta,
  getEnumMeta,
  languageLabel,
  localizeTextTokens,
  providerNameLabel,
  researchGapStatusMeta,
  researchGapTypeMeta,
  researchModeMeta,
  researchTaskStatusMeta,
  researchTaskTypeMeta,
  searchDecisionMeta,
  usageKindLabel,
} from "../lib/labels";

function jsonList(v: unknown): string[] {
  if (Array.isArray(v)) return v.map((x) => String(x)).filter(Boolean);
  if (typeof v === "string" && v.trim()) {
    try {
      const p = JSON.parse(v);
      if (Array.isArray(p)) return p.map((x) => String(x)).filter(Boolean);
    } catch {
      /* 非 JSON */
    }
    return [v];
  }
  return [];
}

function parseStepPairs(raw: unknown): { step: string; status: string }[] {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw.map((it: any) =>
      typeof it === "string"
        ? { step: it, status: "OK" }
        : { step: String(it.step || ""), status: String(it.status || "OK") },
    );
  }
  if (typeof raw === "string") {
    return raw
      .split(";")
      .map((seg) => seg.trim())
      .filter(Boolean)
      .map((seg) => {
        const [step, status] = seg.split("=").map((s) => s.trim());
        return { step: step || seg, status: status || "OK" };
      });
  }
  return [];
}

function Row({ k, v }: { k: string; v: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-3 py-1 text-xs">
      <span className="shrink-0 text-slate-400">{k}</span>
      <span className="text-right text-slate-700 dark:text-slate-200">{v}</span>
    </div>
  );
}

/**
 * 研究任务审计详情页（/research/task/:id）
 * - 完整披露 partial_failure / failed_steps
 * - 诚实披露调用级预算账本（PARTIAL_UNCONFIRMED 绝不伪造零成本）
 * - 17 步流水线追踪抽屉 + 原文逐字引语证据核验
 */
export default function ResearchTask() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();

  const [report, setReport] = useState<ResearchReport | null>(null);
  const [exported, setExported] = useState<any>(null);
  const [discovered, setDiscovered] = useState<any>(null);
  const [traceOpen, setTraceOpen] = useState(false);

  const q = useQuery<ResearchTaskDetail>({
    queryKey: ["research-task", id],
    queryFn: () => api.researchTask(id),
    enabled: !!id,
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
    onSuccess: (r) => {
      setReport(r);
      setExported(null);
      refresh();
    },
  });
  const exportReport = useMutation({
    mutationFn: (rid: string) => api.exportResearchReport(rid),
    onSuccess: (r) => setExported(r),
  });
  const discover = useMutation({
    mutationFn: () => api.discoverResearchSources(id),
    onSuccess: (r) => {
      setDiscovered(r);
      refresh();
    },
  });

  if (q.isLoading) {
    return (
      <div className="mx-auto max-w-[1440px] p-4">
        <LoadingSkeleton variant="detail" />
      </div>
    );
  }
  if (q.error) {
    return (
      <div className="mx-auto max-w-[1440px] p-4">
        <ErrorBanner error={q.error} onRetry={() => q.refetch()} />
      </div>
    );
  }
  const d = q.data;
  if (!d) return <div className="p-6 text-sm text-slate-500">研究任务不存在。</div>;

  const t = d.task;
  const plan = d.plans[0];
  const budgetLedger = d.budget ?? t.budget ?? null;
  const spent = Number(budgetLedger?.spent ?? t.actual_cost ?? 0);
  const budgetLimit = Number(budgetLedger?.budget_limit ?? t.budget_limit ?? 0);
  const pct = budgetLimit > 0 ? Math.min(100, Math.round((spent / budgetLimit) * 100)) : 0;
  const hasUnconfirmed =
    budgetLedger?.cost_status === "PARTIAL_UNCONFIRMED" || Boolean(budgetLedger?.has_unconfirmed_cost);

  const partialFailure = Boolean(d.partial_failure ?? t.partial_failure);
  const failedSteps = d.failed_steps ?? t.failed_steps ?? [];
  const eventTitle = cleanTitle(d.event_title || t.event_title || "", "");

  const isRunningOrWaiting = ["RUNNING", "PENDING", "QUEUED", "RETRY_WAIT"].includes(t.status);
  const isPaused = t.status === "PAUSED";
  const isTerminal = ["COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"].includes(t.status);
  const canRun = !isTerminal && !isPaused;
  const busy = run.isPending;

  const stMeta = researchTaskStatusMeta(t.status);
  const typeMeta = researchTaskTypeMeta(t.task_type);
  const modeMeta = researchModeMeta(t.mode);

  const resultsWithSteps = d.results.filter((r) => Boolean(r.steps || r.extraction_status || r.failure_reason));
  const EFFECTIVE_SET = new Set([
    "NEW_FACT_EVIDENCE",
    "INDEPENDENT_CORROBORATION",
    "CONTRADICTING_EVIDENCE",
    "CORRECTION_EVIDENCE",
  ]);
  const verifiedEffectiveCount = d.discoveries.filter((x) => {
    const cls = x.final_evidence_class || x.effective_class || x.evidence_class || "";
    return Boolean(x.quote_verified) && EFFECTIVE_SET.has(cls);
  }).length;

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5">
      <PageHeader
        eyebrow={
          <span className="flex flex-wrap items-center gap-1.5">
            <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>{stMeta.label}</span>
            {t.review_status === "NEEDS_REVIEW" && <span className="chip">历史任务结论待复核</span>}
            <span className={clsx("chip", TONE_STYLES[typeMeta.tone].badge)}>{typeMeta.label}</span>
            <span className={clsx("chip", TONE_STYLES[modeMeta.tone].badge)}>{modeMeta.label}</span>
            <span className="font-mono text-[10px] text-slate-400">{t.task_id}</span>
          </span>
        }
        title={cleanTitle(
          t.question || (eventTitle ? `围绕「${eventTitle}」开展定向补证` : "按事件缺口自动生成研究计划"),
        )}
        subtitle={
          <div className="flex flex-wrap items-center gap-3">
            {t.target_event_id && (
              <button
                type="button"
                className="font-medium text-emerald-700 hover:underline dark:text-emerald-400"
                onClick={() => nav(`/events/${t.target_event_id}`)}
              >
                关联事件：{eventTitle || t.target_event_id} →
              </button>
            )}
            <span className={TABULAR_NUM_CLASS}>
              创建 {t.created_at ? formatRelativeShanghai(t.created_at) : "—"}
              {t.started_at && ` · 启动 ${formatRelativeShanghai(t.started_at)}`}
              {t.completed_at && ` · 结束 ${formatRelativeShanghai(t.completed_at)}`}
            </span>
          </div>
        }
        actions={
          <>
            <button type="button" className="btn" onClick={() => nav("/research")}>
              ← 返回工作台
            </button>
            <button type="button" className="btn" onClick={() => setTraceOpen(true)}>
              17 步核验流水线 ({resultsWithSteps.length})
            </button>
            <button
              type="button"
              className="btn"
              onClick={() => q.refetch()}
              disabled={q.isFetching}
            >
              {q.isFetching ? "刷新中…" : "刷新"}
            </button>
          </>
        }
      />

      {/* 部分步骤异常告警横幅 */}
      {partialFailure && (
        <EpistemicCallout
          kind="conflict"
          title="部分候选材料处理步骤发生非致命中断"
          badgeExtra={
            <span className="font-mono text-[11px]">{failedSteps.length} 个异常步骤</span>
          }
        >
          <div>
            部分候选页面在提取或核验环节发生中断，已严格记录失败轨迹，未将未完成校验的材料混入已核实证据：
          </div>
          {failedSteps.length > 0 && (
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {failedSteps.map((step, idx) => (
                <span key={`${step}-${idx}`} className={clsx("chip", TONE_STYLES.rose.badge)}>
                  {getEnumMeta(PIPELINE_STEP_META, step, step).label}
                </span>
              ))}
            </div>
          )}
        </EpistemicCallout>
      )}

      {/* 无实质新证据警示 */}
      {!d.effective_new_info && (
        <EpistemicCallout
          kind="hypothesis"
          title="本次检索暂未产出经原文逐字核实的实质新增证据"
        >
          <div>
            系统严格要求原句字符区间匹配通过后方可计入有效核实证据，禁止将未核实摘要或同源转载冒充新事实。下方清单完整保留检索与初筛记录供人工复核。
            {t.current_iteration === 0 && " 当前轮次为 0，请点击右侧「执行一轮」启动真实检索。"}
          </div>
        </EpistemicCallout>
      )}

      {/* 顶部等宽计数条 */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
        <MetricCard compact label="执行轮次" value={`${t.current_iteration} / ${t.max_iterations}`} />
        <MetricCard compact label="已执行查询" value={t.queries_used} />
        <MetricCard compact label="抓取原始页" value={t.pages_fetched} />
        <MetricCard compact label="新增入库文章" value={t.new_articles} tone={t.new_articles > 0 ? "blue" : "slate"} />
        <MetricCard
          compact
          label="有效核实证据"
          value={verifiedEffectiveCount}
          tone={verifiedEffectiveCount > 0 ? "emerald" : "slate"}
          sublabel={d.discoveries.length > verifiedEffectiveCount ? `含 ${d.discoveries.length - verifiedEffectiveCount} 条历史待核验记录` : undefined}
        />
        <MetricCard
          compact
          label="解决证据缺口"
          value={t.gaps_resolved}
          tone={t.gaps_resolved > 0 ? "emerald" : "slate"}
        />
      </div>

      {t.error && <ErrorBanner error={t.error} title="任务执行异常中止" />}

      <div className="grid grid-cols-12 items-start gap-3">
        {/* 左栏（8 列）：已发现证据 / 搜索计划 / 查询 / 搜索结果与筛选原因 / 缺口 */}
        <div className="col-span-12 space-y-3 lg:col-span-8">
          {/* ① 已发现证据（最核心产物置顶） */}
          <section className="card p-4">
            <SectionTitle extra={<span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>{d.discoveries.length} 条记录</span>}>
              已发现并核验的证据清单
            </SectionTitle>
            {d.discoveries.length === 0 ? (
              <div className="text-xs text-slate-400">
                暂未产出有效证据记录（evidence_discoveries 为空）。
              </div>
            ) : (
              <div className="space-y-2.5">
                {d.discoveries.map((x, idx) => {
                  const effClass = x.final_evidence_class || x.effective_class || x.evidence_class;
                  const ecMeta = evidenceClassMeta(effClass);
                  const dtMeta = getEnumMeta(DISCOVERY_TYPE_META, x.discovery_type, "发现证据");
                  const quoteText = x.snippet || x.raw_quote;
                  return (
                    <div
                      key={`${x.article_id}-${idx}`}
                      className="rounded-lg border border-slate-200/80 bg-slate-50/40 p-3 dark:border-slate-800 dark:bg-slate-950/40"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <button
                            type="button"
                            className="font-mono text-xs font-medium text-emerald-700 underline decoration-dotted dark:text-emerald-400"
                            onClick={() => nav(`/article/${x.article_id}`)}
                          >
                            文章 #{x.article_id}
                          </button>
                          <span className={clsx("chip", TONE_STYLES[ecMeta.tone].badge)}>
                            {ecMeta.label}
                          </span>
                          {x.discovery_type &&
                            x.discovery_type !== effClass &&
                            dtMeta.label !== ecMeta.label && (
                              <span className={clsx("chip", TONE_STYLES[dtMeta.tone].badge)}>
                                {dtMeta.label}
                              </span>
                            )}
                          <EpistemicBadge
                            status={x.quote_verified ? "VERIFIED_PRIMARY" : effClass}
                            quoteVerified={x.quote_verified}
                            independentSourceCount={x.is_independent ? 2 : 1}
                          />
                          <QuoteMatchBadge
                            matchKind={x.quote_match_kind}
                            quoteVerified={x.quote_verified}
                            charStart={x.char_start}
                            charEnd={x.char_end}
                          />
                        </div>
                        <span
                          className={clsx(
                            "chip",
                            x.is_independent ? TONE_STYLES.indigo.badge : TONE_STYLES.slate.badge,
                          )}
                        >
                          {x.is_independent ? "独立信源" : "非独立/同源"}
                        </span>
                      </div>

                      <div className="mt-1.5 text-[13px] font-medium text-slate-900 dark:text-slate-50">
                        {cleanTitle(x.original_title)}
                        {x.original_url && (
                          <a
                            href={x.original_url}
                            target="_blank"
                            rel="noreferrer noopener"
                            className="ml-2 text-[11px] font-normal text-emerald-700 underline dark:text-emerald-400"
                          >
                            原文 ↗
                          </a>
                        )}
                      </div>

                      {quoteText && (
                        <blockquote className="mt-2 rounded-r border-l-[3px] border-l-emerald-500 bg-emerald-50/45 px-2.5 py-1.5 font-serif text-xs italic text-slate-700 dark:bg-emerald-950/20 dark:text-slate-200">
                          “{quoteText}”
                        </blockquote>
                      )}

                      {x.note && (
                        <div className="mt-1.5 text-[11px] text-slate-500 dark:text-slate-400">
                          核验注记：{cleanSummary(x.note)}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* ② 搜索计划 */}
          <section className="card p-4">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">共 {d.plans.length} 份{plan ? ` · v${plan.version}` : ""}</span>}>
              有界搜索计划
            </SectionTitle>
            {!plan ? (
              <div className="text-xs text-slate-400">
                尚未生成检索计划。点击右侧「执行一轮」将由规划器基于目标生成查询矩阵。
              </div>
            ) : (
              <div className="space-y-2 text-xs">
                <div className="font-medium text-slate-800 dark:text-slate-100">
                  {cleanSummary(plan.goal) || "（计划未填写目标）"}
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {jsonList(plan.keywords_zh).map((k) => (
                    <span key={`zh-${k}`} className="chip">
                      中文 · {k}
                    </span>
                  ))}
                  {jsonList(plan.keywords_en).map((k) => (
                    <span key={`en-${k}`} className="chip">
                      EN · {k}
                    </span>
                  ))}
                  {jsonList(plan.keywords_local).map((k) => (
                    <span key={`lo-${k}`} className="chip">
                      当地语 · {k}
                    </span>
                  ))}
                </div>
                <div className="grid grid-cols-2 gap-x-6 border-t border-slate-100 pt-2 dark:border-slate-800">
                  <Row k="查询上限" v={`${plan.max_queries} 条`} />
                  <Row k="抓取上限" v={`${plan.max_pages} 页`} />
                  <Row k="计划预算" v={formatCredits(plan.budget).text} />
                  <Row k="规划开销" v={formatCredits(plan.credits).text} />
                </div>
                {plan.success_criteria && (
                  <div className="text-[11px] text-slate-500">成功准则：{plan.success_criteria}</div>
                )}
                {plan.stop_criteria && (
                  <div className="text-[11px] text-slate-500">熔断条件：{plan.stop_criteria}</div>
                )}
              </div>
            )}
          </section>

          {/* ③ 已执行查询 */}
          <section className="card p-4">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">{d.queries.length} 条</span>}>
              已执行查询记录
            </SectionTitle>
            {d.queries.length === 0 ? (
              <div className="text-xs text-slate-400">尚未发起外部检索查询。</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-left text-[11px] text-slate-400 dark:border-slate-800">
                      <th className="py-1.5 font-medium">查询词</th>
                      <th className="py-1.5 font-medium">语种</th>
                      <th className="py-1.5 font-medium">通道</th>
                      <th className="py-1.5 font-medium">命中 / 有效</th>
                      <th className="py-1.5 font-medium">状态</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {d.queries.map((x) => {
                      const qMeta = researchTaskStatusMeta(x.status);
                      return (
                        <tr key={x.query_id}>
                          <td className="py-2 pr-3 max-w-[340px] break-words text-slate-800 dark:text-slate-100">
                            {x.query}
                            {x.error && (
                              <div className="mt-0.5 text-[11px] text-rose-600 dark:text-rose-400">
                                {x.error}
                              </div>
                            )}
                          </td>
                          <td className="py-2 pr-3 text-slate-500">{languageLabel(x.language)}</td>
                          <td className="py-2 pr-3 text-[11px] text-slate-500">
                            {x.provider ? providerNameLabel(x.provider) : x.results_count > 0 ? "多路聚合路由" : "未触发"}
                          </td>
                          <td className={clsx("py-2 pr-3 font-mono", TABULAR_NUM_CLASS)}>
                            {x.results_count} / {x.valid_results}
                          </td>
                          <td className="py-2">
                            <span className={clsx("chip", TONE_STYLES[qMeta.tone].badge)}>
                              {qMeta.label}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* ④ 搜索结果与采纳/剔除审计 */}
          <section className="card p-4">
            <SectionTitle
              extra={
                <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                  共 {d.results.length} 条 · 采纳 {d.results.filter((r) => r.decision === "ACCEPT").length}
                </span>
              }
            >
              搜索命中筛选与准入审计
            </SectionTitle>
            {d.results.length === 0 ? (
              <div className="text-xs text-slate-400">暂无检索命中记录。</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-left text-[11px] text-slate-400 dark:border-slate-800">
                      <th className="py-1.5 font-medium">结果标题与剔除依据</th>
                      <th className="py-1.5 font-medium">域名</th>
                      <th className="py-1.5 font-medium">质量分</th>
                      <th className="py-1.5 font-medium">决策</th>
                      <th className="py-1.5 font-medium">性质</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                    {d.results.map((r) => {
                      const decMeta = searchDecisionMeta(r.decision);
                      return (
                        <tr key={r.result_id} className="align-top">
                          <td className="py-2 pr-3 max-w-[360px]">
                            <a
                              href={r.url}
                              target="_blank"
                              rel="noreferrer noopener"
                              className="font-medium text-slate-800 hover:text-emerald-700 dark:text-slate-100 dark:hover:text-emerald-300 break-words"
                            >
                              {cleanTitle(r.title || r.url)}
                            </a>
                            {r.reject_reason && (
                              <div className="mt-0.5 text-[11px] text-slate-400">
                                筛选说明：{r.reject_reason}
                              </div>
                            )}
                          </td>
                          <td className="py-2 pr-3 font-mono text-[11px] text-slate-500">
                            {r.domain || "—"}
                          </td>
                          <td className={clsx("py-2 pr-3 font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                            {r.quality_score != null ? formatNumber(r.quality_score, 2) : "—"}
                          </td>
                          <td className="py-2 pr-3">
                            <span className={clsx("chip", TONE_STYLES[decMeta.tone].badge)}>
                              {decMeta.label}
                            </span>
                          </td>
                          <td className="py-2 text-[11px] text-slate-500 whitespace-nowrap">
                            {r.primary_candidate ? "一手材料候选（待核验）" : "常规来源"}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* ⑤ 关联事件证据缺口 */}
          {d.gaps.length > 0 && (
            <section className="card p-4">
              <SectionTitle extra={<span className="text-[11px] text-slate-400">{d.gaps.length} 个</span>}>
                关联事件信息缺口
              </SectionTitle>
              <div className="space-y-2">
                {d.gaps.map((g) => {
                  const gt = researchGapTypeMeta(g.gap_type);
                  const gs = researchGapStatusMeta(g.status);
                  return (
                    <div key={g.gap_id} className="flex flex-wrap items-start gap-2 text-xs">
                      <span className={clsx("chip shrink-0", TONE_STYLES[gs.tone].badge)}>
                        {gs.label}
                      </span>
                      <span className={clsx("chip shrink-0", TONE_STYLES[gt.tone].badge)}>
                        {gt.label}
                      </span>
                      <span className="text-slate-700 dark:text-slate-200">{localizeTextTokens(cleanSummary(g.description))}</span>
                    </div>
                  );
                })}
              </div>
            </section>
          )}
        </div>

        {/* 右栏（4 列）：执行控制 + 诚实调用级预算账本 + 研究报告 */}
        <aside className="col-span-12 space-y-3 lg:col-span-4">
          {/* 操作控制区（终端状态绝不误亮暂停/继续/取消） */}
          <section className="card p-3.5 space-y-2.5">
            <SectionTitle>任务执行控制</SectionTitle>
            <div className="grid grid-cols-2 gap-1.5">
              <button
                type="button"
                className="btn !py-1.5 text-xs"
                onClick={() => run.mutate(1)}
                disabled={busy || !canRun}
              >
                {busy ? "执行中…" : "执行一轮"}
              </button>
              <button
                type="button"
                className="btn !py-1.5 text-xs"
                onClick={() => run.mutate(null)}
                disabled={busy || !canRun}
              >
                执行至上限
              </button>
              {isRunningOrWaiting && (
                <>
                  <button
                    type="button"
                    className="btn !py-1.5 text-xs"
                    onClick={() => pause.mutate()}
                    disabled={pause.isPending}
                  >
                    暂停检查点
                  </button>
                  <button
                    type="button"
                    className="btn !py-1.5 text-xs text-rose-600 dark:text-rose-400"
                    onClick={() => cancel.mutate()}
                    disabled={cancel.isPending}
                  >
                    取消任务
                  </button>
                </>
              )}
              {isPaused && (
                <>
                  <button
                    type="button"
                    className="btn btn-primary !py-1.5 text-xs"
                    onClick={() => resume.mutate()}
                    disabled={resume.isPending}
                  >
                    恢复执行
                  </button>
                  <button
                    type="button"
                    className="btn !py-1.5 text-xs text-rose-600 dark:text-rose-400"
                    onClick={() => cancel.mutate()}
                    disabled={cancel.isPending}
                  >
                    取消任务
                  </button>
                </>
              )}
              <button
                type="button"
                className="btn !py-1.5 text-xs col-span-2"
                onClick={() => discover.mutate()}
                disabled={discover.isPending}
              >
                {discover.isPending ? "扫描高价值域名…" : "从结果发现候选权威信源"}
              </button>
            </div>
            <button
              type="button"
              className="btn btn-primary w-full !py-1.5 text-xs"
              onClick={() => mkReport.mutate()}
              disabled={mkReport.isPending}
            >
              {mkReport.isPending ? "编撰报告中…" : "生成可溯源研究报告"}
            </button>
            {run.error && <ErrorBanner compact error={run.error} />}
          </section>

          {/* 诚实调用级预算账本 */}
          <section className="card p-3.5 space-y-2">
            <SectionTitle
              extra={
                hasUnconfirmed ? (
                  <span className={clsx("chip", TONE_STYLES.amber.badge)}>
                    费用待外部确认
                  </span>
                ) : (
                  <span className={clsx("chip", TONE_STYLES.emerald.badge)}>
                    已核对账本
                  </span>
                )
              }
            >
              调用级预算账本
            </SectionTitle>

            <div className="flex items-baseline justify-between">
              <div className={clsx("font-mono text-lg font-semibold text-slate-900 dark:text-slate-50", TABULAR_NUM_CLASS)}>
                {formatCredits(spent, { confirmed: !hasUnconfirmed, digits: 3 }).text}
              </div>
              <div className={clsx("font-mono text-xs text-slate-400", TABULAR_NUM_CLASS)}>
                上限 {formatNumber(budgetLimit, 2)} credits ({pct}%)
              </div>
            </div>

            <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
              <div
                className={clsx(
                  "h-full rounded-full transition-all",
                  hasUnconfirmed ? "bg-amber-500" : "bg-emerald-500",
                )}
                style={{ width: `${pct}%` }}
              />
            </div>

            {hasUnconfirmed && (
              <div className="rounded-md border border-amber-500/35 bg-amber-50/70 px-2.5 py-2 text-[11px] leading-relaxed text-amber-800 dark:bg-amber-950/25 dark:text-amber-300">
                含外部无报价检索调用（费用待外部确认）：部分检索通道未提供单次公开报价或存在未结算调用（
                {budgetLedger?.unconfirmed_calls ?? 0} 次），系统拒绝将其伪装为 $0.000 已确认零成本。
              </div>
            )}

            <div className="border-t border-slate-100 pt-2 dark:border-slate-800">
              <Row
                k="已确认模型实耗"
                v={formatCredits(budgetLedger?.confirmed_spent ?? spent, { digits: 3 }).text}
              />
              <Row
                k="当前剩余可用预算"
                v={formatCredits(budgetLedger?.remaining ?? Math.max(0, budgetLimit - spent), { digits: 3 }).text}
              />
              {budgetLedger?.failed_calls != null && budgetLedger.failed_calls > 0 && (
                <Row k="异常/失败调用数" v={`${budgetLedger.failed_calls} 次（已计入实耗）`} />
              )}
            </div>

            {budgetLedger?.by_kind && Object.keys(budgetLedger.by_kind).length > 0 ? (
              <div className="space-y-1 border-t border-slate-100 pt-2 dark:border-slate-800">
                <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                  按调用类型明细
                </div>
                {Object.entries(budgetLedger.by_kind).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between text-[11px]">
                    <span className="text-slate-600 dark:text-slate-300">{usageKindLabel(k)}</span>
                    <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                      {v.calls} 次 · {formatNumber(v.actual, 3)} credits
                      {v.unconfirmed > 0 ? ` (待确认 ${v.unconfirmed})` : ""}
                    </span>
                  </div>
                ))}
              </div>
            ) : (
              d.usage.length > 0 && (
                <div className="space-y-1 border-t border-slate-100 pt-2 dark:border-slate-800">
                  {d.usage.map((u) => (
                    <div key={u.kind} className="flex items-center justify-between text-[11px]">
                      <span className="text-slate-600 dark:text-slate-300">
                        {usageKindLabel(u.kind)}
                      </span>
                      <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                        {u.n} 次 · {formatNumber(u.credits, 3)} credits
                      </span>
                    </div>
                  ))}
                </div>
              )
            )}
          </section>

          {discovered && (
            <section className="card p-3.5 text-xs">
              <div className="font-medium text-slate-800 dark:text-slate-100">
                发现候选信源：新增 {discovered.created ?? 0} 个
              </div>
              {(discovered.items || []).map((x: any) => (
                <div key={x.candidate_id} className="mt-1 text-[11px] text-slate-500">
                  {x.domain}（{x.tier || "—"}）
                </div>
              ))}
              <button
                type="button"
                className="mt-2 text-xs text-emerald-700 underline dark:text-emerald-400"
                onClick={() => nav("/sources/candidates")}
              >
                前往候选信源库审阅 →
              </button>
            </section>
          )}

          {d.reports?.map((saved) => (
            <div key={saved.report_id} className="panel p-3 text-sm">
              <h3 className="font-medium">{saved.title}</h3>
              {saved.taxonomy_version !== "v0.6.4" || saved.review_status === "NEEDS_REVIEW" ? (
                <p className="mt-1 text-amber-700">历史报告待复核 · {saved.review_note || "由旧材料分类生成"}</p>
              ) : <p>材料分类版本 {saved.taxonomy_version}</p>}
              {saved.markdown && <details className="mt-2"><summary>阅读保存的报告</summary><pre className="mt-2 whitespace-pre-wrap">{saved.markdown}</pre></details>}
            </div>
          ))}
          {report && (
            <section className="card p-3.5 space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs font-semibold text-slate-900 dark:text-slate-50">
                  研究报告已生成
                </span>
                <span className={clsx("chip", report.ai_status === "AI" ? TONE_STYLES.violet.badge : TONE_STYLES.slate.badge)}>
                  {report.ai_status === "AI" ? "AI 辅助综述" : "纯结构化证据档案"}
                </span>
              </div>
              <div className="max-h-[420px] overflow-y-auto whitespace-pre-wrap rounded-md border border-slate-200 bg-slate-50/70 p-2.5 text-xs leading-relaxed text-slate-700 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-200">
                {report.markdown || "（报告正文为空）"}
              </div>
              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  className="btn !py-1 text-xs"
                  onClick={() => exportReport.mutate(report.report_id)}
                  disabled={exportReport.isPending}
                >
                  {exportReport.isPending ? "导出中…" : "导出报告到 Obsidian"}
                </button>
                {exported?.path && (
                  <span className="text-[11px] text-emerald-700 dark:text-emerald-300 break-all">
                    已导出 → {exported.path}
                  </span>
                )}
              </div>
            </section>
          )}
        </aside>
      </div>

      {/* 17 步证据核验流水线抽屉 */}
      <SlideDrawer
        open={traceOpen}
        onClose={() => setTraceOpen(false)}
        title="17 步证据核验流水线审计轨迹"
        subtitle={`任务 ${t.task_id} · 共追踪 ${resultsWithSteps.length} 条抓取候选`}
        width="xl"
      >
        {resultsWithSteps.length === 0 ? (
          <div className="text-xs text-slate-500">
            当前暂无逐页流水线步骤轨迹（当检索命中进入页面抓取与正文提取后，每一步状态将在此实时留痕）。
          </div>
        ) : (
          <div className="space-y-3">
            {resultsWithSteps.map((r) => {
              const stepPairs = parseStepPairs(r.steps);
              const extMeta = r.extraction_status
                ? getEnumMeta(EXTRACTION_STATUS_META, r.extraction_status, r.extraction_status)
                : null;
              return (
                <div
                  key={r.result_id}
                  className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="min-w-0 flex-1">
                      <div className="truncate text-xs font-semibold text-slate-900 dark:text-slate-50">
                        {cleanTitle(r.title || r.url)}
                      </div>
                      <div className="truncate font-mono text-[10px] text-slate-400">{r.url}</div>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {extMeta && (
                        <span className={clsx("chip", TONE_STYLES[extMeta.tone].badge)}>
                          {extMeta.label}
                        </span>
                      )}
                      {r.published_at && (
                        <span className="chip font-mono">
                          {formatPrecisionDate(r.published_at, "DAY")}
                        </span>
                      )}
                    </div>
                  </div>
                  {r.failure_reason && (
                    <div className="mt-1.5 text-[11px] text-rose-600 dark:text-rose-400">
                      异常原因：{r.failure_reason}
                    </div>
                  )}
                  {stepPairs.length > 0 && (
                    <div className="mt-2 flex flex-wrap gap-1">
                      {stepPairs.map((sp, i) => {
                        const sm = getEnumMeta(PIPELINE_STEP_META, sp.step, sp.step);
                        const okTone =
                          sp.status === "FAILED"
                            ? "rose"
                            : sp.status === "SKIP" || sp.status === "SKIPPED"
                              ? "slate"
                              : "emerald";
                        return (
                          <span
                            key={`${sp.step}-${i}`}
                            className={clsx("chip", TONE_STYLES[okTone].badge)}
                            title={`${sp.step} = ${sp.status}`}
                          >
                            {sm.label}
                          </span>
                        );
                      })}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </SlideDrawer>
    </div>
  );
}
