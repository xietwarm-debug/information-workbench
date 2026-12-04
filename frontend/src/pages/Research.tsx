import ReportShelf from "./ReportShelf";
import "../reading-desk.css";
import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import { ResearchOverview, ResearchTask } from "../types";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,

  SegmentedTabs,
} from "../components/UIPrimitives";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatCredits,
  formatNumber,
  formatRelativeShanghai,
  formatUsd,
} from "../lib/format";
import {
  DISCOVERY_METHOD_META,
  TONE_STYLES,
  candidateStatusMeta,
  getEnumMeta,
  localizeTextTokens,
  providerKindLabel,
  providerNameLabel,
  providerStatusMeta,
  researchGapStatusMeta,
  researchGapTypeMeta,
  researchModeMeta,
  researchTaskStatusMeta,
  researchTaskTypeMeta,
} from "../lib/labels";

const MODES = ["QUICK", "STANDARD", "DEEP", "TRACKING"] as const;
const EVENT_TASK_TYPES = [
  "GAP_FILL",
  "PRIMARY_SOURCE",
  "INDEPENDENT",
  "FOLLOWUP",
  "COUNTER_EVIDENCE",
] as const;
const OPEN_STATUSES = ["OPEN", "SEARCHING", "PARTIALLY_RESOLVED"];
const ACTIVE_STATUSES = ["RUNNING", "PENDING", "QUEUED", "RETRY_WAIT"];
const TERMINAL_STATUSES = ["COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"];

type LaunchKind = "event" | "manual" | "topic" | "url";

function TaskCard({
  t,
  eventTitleFallback,
  onOpen,
  onOpenEvent,
  onPause,
  onResume,
  onCancel,
}: {
  t: ResearchTask;
  eventTitleFallback?: string | null;
  onOpen: () => void;
  onOpenEvent?: () => void;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
}) {
  const stMeta = researchTaskStatusMeta(t.status);
  const typeMeta = researchTaskTypeMeta(t.task_type);
  const modeMeta = researchModeMeta(t.mode);
  const isRunningOrWaiting = ACTIVE_STATUSES.includes(t.status);
  const isPaused = t.status === "PAUSED";
  const isTerminal = TERMINAL_STATUSES.includes(t.status);

  const resolvedEventTitle = cleanTitle(t.event_title || eventTitleFallback || "", "");
  const costInfo = formatCredits(t.budget?.spent ?? t.actual_cost, {
    confirmed: !t.budget?.has_unconfirmed_cost,
  });

  return (
    <div className="card p-3.5 transition-colors hover:border-slate-300 dark:hover:border-slate-700">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>{stMeta.label}</span>
            {t.review_status === "NEEDS_REVIEW" && <span className="chip">历史任务结论待复核</span>}
          {t.partial_failure && (
            <span className={clsx("chip", TONE_STYLES.amber.badge)}>
              部分步骤异常（{t.failed_steps?.length ?? 1}）
            </span>
          )}

        </div>

        <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
          创建于 {t.created_at ? formatRelativeShanghai(t.created_at) : "—"}
        </span>
      </div>

      {t.target_event_id && (
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs">
          <span className="text-slate-400">关联事件：</span>
          <button
            type="button"
            onClick={onOpenEvent}
            className="text-left font-medium text-emerald-700 hover:underline dark:text-emerald-400"
          >
            {resolvedEventTitle || t.target_event_id}
          </button>
          {resolvedEventTitle && (
            <span className="font-mono text-[10px] text-slate-400">({t.target_event_id})</span>
          )}
        </div>
      )}

      <button
        type="button"
        onClick={onOpen}
        className="mt-1 block text-left text-[13.5px] font-semibold leading-snug text-slate-900 hover:text-emerald-700 dark:text-slate-50 dark:hover:text-emerald-300"
      >
        {cleanTitle(
          t.question ||
            (resolvedEventTitle ? `围绕「${resolvedEventTitle}」自动规划补证检索` : "按事件缺口自动生成检索计划"),
        )}
      </button>

      <details className="desk-fold research-metadata"><summary>执行记录</summary>
      <div className="flex flex-wrap gap-2">          <span className={clsx("chip", TONE_STYLES[typeMeta.tone].badge)}>{typeMeta.label}</span>
          <span className={clsx("chip", TONE_STYLES[modeMeta.tone].badge)}>{modeMeta.label}</span>
          <span
            className={clsx(
              "chip font-mono",
              t.priority <= 1 ? TONE_STYLES.rose.badge : TONE_STYLES.slate.badge,
            )}
          >
            P{t.priority}
          </span>
<span>{t.task_id}</span></div>
      <div
        className={clsx(
          "mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400",
          TABULAR_NUM_CLASS,
        )}
      >
        <span>
          轮次 {t.current_iteration}/{t.max_iterations}
        </span>
        <span title={costInfo.tooltip}>
          花费 {costInfo.text} / {formatNumber(t.budget?.budget_limit ?? t.budget_limit, 2)} credits
          {costInfo.unconfirmedLabel && (
            <span className="ml-1 rounded bg-amber-500/15 px-1 py-[1px] text-[10px] text-amber-700 dark:text-amber-300">
              {costInfo.unconfirmedLabel}
            </span>
          )}
        </span>
        <span>查询 {t.queries_used} 条</span>
        <span>抓取 {t.pages_fetched} 页</span>
        <span>
          新入库 {t.new_articles} 篇 · 有效证据 {t.new_evidence} 条
        </span>
      </div>

      </details>
      {t.summary && (
        <div className="mt-1.5 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
          {cleanSummary(t.summary, 240)}
        </div>
      )}
      {t.error && (
        <div className="mt-1 text-xs text-rose-600 dark:text-rose-400">异常：{t.error}</div>
      )}

      <div className="mt-2.5 flex flex-wrap items-center gap-2">
        <button type="button" className="btn !py-1 text-xs" onClick={onOpen}>
          查看任务 →
        </button>

        {/* 仅对运行中/待执行任务显示暂停与取消 */}
        {isRunningOrWaiting && (
          <>
            <button type="button" className="btn btn-ghost !py-1 text-xs" onClick={onPause}>
              暂停
            </button>
            <button
              type="button"
              className="btn btn-ghost !py-1 text-xs text-rose-600 dark:text-rose-400"
              onClick={onCancel}
            >
              取消
            </button>
          </>
        )}

        {/* 仅对已暂停任务显示继续与取消 */}
        {isPaused && (
          <>
            <button type="button" className="btn btn-primary !py-1 text-xs" onClick={onResume}>
              恢复执行
            </button>
            <button
              type="button"
              className="btn btn-ghost !py-1 text-xs text-rose-600 dark:text-rose-400"
              onClick={onCancel}
            >
              取消
            </button>
          </>
        )}

        {/* 终态任务严禁出现暂停/恢复/取消按钮 */}
        {isTerminal && t.new_articles === 0 && t.new_evidence === 0 && t.status === "COMPLETED" && (
          <span className="text-[11px] text-amber-700 dark:text-amber-300">
            本轮未捕获实质新增证据
          </span>
        )}
      </div>
    </div>
  );
}

/**
 * 主动研究工作台（/research）
 * 支持全部 4 种研究模式（关联事件补证 / 自由问题深度检索 / 主题机构追踪 / 指定 URL 核验）。
 */
export default function Research() {
  const nav = useNavigate();
  const [params, setParams] = useSearchParams();
  const reports = params.get("view") === "reports";
  const qc = useQueryClient();

  const [launchKind, setLaunchKind] = useState<LaunchKind>("manual");
  const [taskType, setTaskType] = useState("GAP_FILL");
  const [mode, setMode] = useState("STANDARD");
  const [eventId, setEventId] = useState("");
  const [budget, setBudget] = useState("");
  const [question, setQuestion] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [topicOrOrg, setTopicOrOrg] = useState("");
  const [runNow, setRunNow] = useState(false);
  const [created, setCreated] = useState<any>(null);

  const ov = useQuery<ResearchOverview>({
    queryKey: ["research-overview"],
    queryFn: api.researchOverview,
    refetchInterval: 30_000,
  });
  const evs = useQuery({
    queryKey: ["events", "research-picker"],
    queryFn: () => api.events({ sort: "recent_change", limit: 60 }),
    staleTime: 60_000,
  });

  const eventTitleMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const e of evs.data?.items || []) {
      if (e.event_id && e.title_zh) map[e.event_id] = cleanTitle(e.title_zh);
    }
    return map;
  }, [evs.data]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["research-overview"] });
    qc.invalidateQueries({ queryKey: ["research-task"] });
  };

  const canSubmit = useMemo(() => {
    if (launchKind === "event") return Boolean(eventId);
    if (launchKind === "manual") return Boolean(question.trim());
    if (launchKind === "topic") return Boolean(topicOrOrg.trim() || question.trim());
    if (launchKind === "url") return Boolean(targetUrl.trim());
    return false;
  }, [launchKind, eventId, question, topicOrOrg, targetUrl]);

  const create = useMutation({
    mutationFn: () => {
      let effType = taskType;
      let effEventId: string | null = null;
      let effQuestion: string | null = question.trim() || null;
      const extra: Record<string, unknown> = {};

      if (launchKind === "event") {
        effEventId = eventId || null;
      } else if (launchKind === "manual") {
        effType = "MANUAL";
      } else if (launchKind === "topic") {
        effType = "TOPIC";
        const subj = topicOrOrg.trim();
        effQuestion = subj
          ? question.trim()
            ? `${subj}：${question.trim()}`
            : `追踪主题与机构最新一手动态：${subj}`
          : effQuestion;
        if (subj) extra.org = subj;
      } else if (launchKind === "url") {
        effType = "MANUAL";
        const u = targetUrl.trim();
        extra.target_url = u;
        effQuestion = question.trim() ? `${question.trim()}（指定核验网址：${u}）` : `核验指定网址原文：${u}`;
      }

      return api.createResearchTask({
        task_type: effType,
        mode,
        event_id: effEventId,
        question: effQuestion,
        budget: budget.trim() ? Number(budget) : null,
        run: runNow,
        ...extra,
      });
    },
    onSuccess: (r) => {
      setCreated(r);
      refresh();
    },
  });

  const fromGap = useMutation({
    mutationFn: (g: { gap_id: string; event_id: string | null; description?: string }) =>
      api.createResearchTask({
        task_type: "GAP_FILL",
        mode: "STANDARD",
        gap_id: g.gap_id,
        event_id: g.event_id,
        question: g.description || null,
        run: false,
      }),
    onSuccess: (r) => {
      setCreated(r);
      refresh();
    },
  });

  const pause = useMutation({ mutationFn: (id: string) => api.pauseResearchTask(id), onSuccess: refresh });
  const resume = useMutation({ mutationFn: (id: string) => api.resumeResearchTask(id), onSuccess: refresh });
  const cancel = useMutation({ mutationFn: (id: string) => api.cancelResearchTask(id), onSuccess: refresh });
  const approve = useMutation({
    mutationFn: (cid: string) => api.approveSourceCandidate(cid),
    onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: (cid: string) => api.rejectSourceCandidate(cid, "用户在主动研究工作台拒绝"),
    onSuccess: refresh,
  });

  const d = ov.data;
  const tasks = d?.tasks ?? [];
  const active = tasks.filter((t) => ACTIVE_STATUSES.includes(t.status));
  const paused = tasks.filter((t) => t.status === "PAUSED");
  const closed = tasks.filter((t) => TERMINAL_STATUSES.includes(t.status));
  const openGapsCount = OPEN_STATUSES.reduce((n, s) => n + (d?.gaps?.by_status?.[s] ?? 0), 0);
  const resolvedGaps = (d?.gaps?.resolved ?? 0) + (d?.gaps?.partial ?? 0);
  const candCount = d?.candidates?.length ?? 0;
  const todayQueries = d?.today_usage?.SEARCH?.n ?? 0;
  const todayFetches = d?.today_usage?.FETCH?.n ?? 0;
  const todayAiCalls = d?.today_usage?.AI?.n ?? 0;
  const creditsToday = d?.ai_usage?.credits_today ?? null;

  return (
    <div className="desk desk-research space-y-4">
      <header className="desk-mast"><h1>研究手记</h1><button className="desk-action" onClick={() => ov.refetch()} disabled={ov.isFetching}>{ov.isFetching ? "更新中…" : "刷新任务"}</button></header>
      <nav aria-label="研究视图" className="desk-tabs"><button aria-pressed={!reports} onClick={() => setParams({})}>研究任务</button><button aria-pressed={reports} onClick={() => setParams({view:"reports"})}>历史研究报告</button></nav>
      {reports ? <ReportShelf /> : <>
      {[pause, resume, cancel, approve, reject, fromGap].map((action,index) => action.error ? <ErrorBanner key={index} error={action.error}/> : null)}
      {ov.error && <ErrorBanner error={ov.error} onRetry={() => ov.refetch()} />}

      {/* 新建研究任务：4 模式切换，彻底解决必须先选事件的问题 */}
      <details className="desk-fold research-compose"><summary>提出研究问题</summary>
      <section className="card p-4">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
              选择研究方式
            </h2>
            <p className="text-[11px] text-slate-500 dark:text-slate-400">
              写下想核实的问题后，可以先保存任务，再决定何时执行。
            </p>
          </div>
          <SegmentedTabs<LaunchKind>
            value={launchKind}
            onChange={setLaunchKind}
            items={[
              { key: "manual", label: "自由问题深度检索" },
              { key: "event", label: "关联事件补证" },
              { key: "topic", label: "主题 / 机构追踪" },
              { key: "url", label: "指定网址核验" },
            ]}
          />
        </div>

        <form
          className="grid grid-cols-1 gap-2.5 md:grid-cols-12 items-end"
          onSubmit={(e) => {
            e.preventDefault();
            if (canSubmit) create.mutate();
          }}
        >
          {launchKind === "event" && (
            <>
              <div className="md:col-span-4">
                <label className="mb-1 block text-[11px] font-medium text-slate-500">
                  目标事件档案（必选）
                </label>
                <select
                  className="input !py-1.5 text-xs"
                  value={eventId}
                  onChange={(e) => setEventId(e.target.value)}
                >
                  <option value="">请选择要补证的事件…</option>
                  {(evs.data?.items || []).map((e: any) => (
                    <option key={e.event_id} value={e.event_id}>
                      {cleanTitle(e.title_zh, "(无标题)").slice(0, 44)} · {e.event_id}
                    </option>
                  ))}
                </select>
              </div>
              <div className="md:col-span-2">
                <label className="mb-1 block text-[11px] font-medium text-slate-500">
                  研究类型
                </label>
                <select
                  className="input !py-1.5 text-xs"
                  value={taskType}
                  onChange={(e) => setTaskType(e.target.value)}
                >
                  {EVENT_TASK_TYPES.map((v) => (
                    <option key={v} value={v}>
                      {researchTaskTypeMeta(v).label}
                    </option>
                  ))}
                </select>
              </div>
            </>
          )}

          {launchKind === "topic" && (
            <div className="md:col-span-3">
              <label className="mb-1 block text-[11px] font-medium text-slate-500">
                目标主题或机构名称
              </label>
              <input
                className="input !py-1.5 text-xs"
                value={topicOrOrg}
                onChange={(e) => setTopicOrOrg(e.target.value)}
                placeholder="例如：欧盟 AI 办公室 / 固态电池量产"
              />
            </div>
          )}

          {launchKind === "url" && (
            <div className="md:col-span-4">
              <label className="mb-1 block text-[11px] font-medium text-slate-500">
                待核验一手网页 / PDF / 公报网址
              </label>
              <input
                className="input !py-1.5 text-xs font-mono"
                value={targetUrl}
                onChange={(e) => setTargetUrl(e.target.value)}
                placeholder="https://..."
              />
            </div>
          )}

          <div
            className={clsx(
              launchKind === "manual"
                ? "md:col-span-6"
                : launchKind === "topic"
                  ? "md:col-span-3"
                  : "md:col-span-2",
            )}
          >
            <label className="mb-1 block text-[11px] font-medium text-slate-500">
              {launchKind === "manual"
                ? "想研究什么问题？"
                : "补充提问（可选，留空自动规划）"}
            </label>
            <input
              className="input !py-1.5 text-xs"
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder={
                launchKind === "manual"
                  ? "例如：2026 年欧盟电池护照条例的强制实施时间线与豁免条件原文？"
                  : "输入具体核实要点…"
              }
            />
          </div>

          <details className="desk-fold md:col-span-3"><summary>深度与预算</summary>
          <div>
            <label className="mb-1 block text-[11px] font-medium text-slate-500">检索深度</label>
            <select
              className="input !py-1.5 text-xs"
              value={mode}
              onChange={(e) => setMode(e.target.value)}
            >
              {MODES.map((v) => (
                <option key={v} value={v}>
                  {researchModeMeta(v).label}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-1">
            <label className="mb-1 block text-[11px] font-medium text-slate-500">预算</label>
            <input
              className="input !py-1.5 text-xs font-mono"
              value={budget}
              inputMode="decimal"
              placeholder="默认"
              onChange={(e) => setBudget(e.target.value)}
            />
          </div>

          </details>
          <div className="md:col-span-3 flex items-center justify-end gap-3 pt-1">
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer whitespace-nowrap">
              <input
                type="checkbox"
                checked={runNow}
                onChange={(e) => setRunNow(e.target.checked)}
              />
              <span>立即执行</span>
            </label>
            <button
              type="submit"
              className="btn btn-primary !py-1.5 text-xs"
              disabled={create.isPending || !canSubmit}
            >
              {create.isPending ? "创建中…" : "创建研究任务"}
            </button>
          </div>
        </form>

        {create.error && <ErrorBanner compact error={create.error} className="mt-2.5" />}

        {created && (
          <div className="mt-3 rounded-lg border border-emerald-500/35 bg-emerald-500/10 p-2.5 text-xs">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span>
                已创建研究任务 <span className="font-mono font-semibold">{created.task_id}</span>
                {created.gaps_detected != null && ` · 识别缺口 ${created.gaps_detected} 个`}
              </span>
              <button
                type="button"
                className="font-medium text-emerald-700 underline dark:text-emerald-300"
                onClick={() => nav(`/research/task/${created.task_id}`)}
              >
                查看任务 →
              </button>
            </div>
          </div>
        )}
      </section>

      </details>
      {tasks.length === 0 && !ov.isLoading && !ov.error && (
        <EmptyState
          title="尚未发起任何主动研究任务"
          description="选择「提出研究问题」，开始一次独立调查。"
        />
      )}

      {/* 任务队列分层：进行中 / 已暂停 / 已结束 */}
      {active.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            队列与执行中任务（{active.length}）
          </h2>
          <div className="space-y-2">
            {active.map((t) => (
              <TaskCard
                key={t.task_id}
                t={t}
                eventTitleFallback={t.target_event_id ? eventTitleMap[t.target_event_id] : null}
                onOpen={() => nav(`/research/task/${t.task_id}`)}
                onOpenEvent={
                  t.target_event_id ? () => nav(`/events/${t.target_event_id}`) : undefined
                }
                onPause={() => pause.mutate(t.task_id)}
                onResume={() => resume.mutate(t.task_id)}
                onCancel={() => cancel.mutate(t.task_id)}
              />
            ))}
          </div>
        </section>
      )}

      {paused.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-amber-600 dark:text-amber-400">
            已暂停任务（{paused.length}）
          </h2>
          <div className="space-y-2">
            {paused.map((t) => (
              <TaskCard
                key={t.task_id}
                t={t}
                eventTitleFallback={t.target_event_id ? eventTitleMap[t.target_event_id] : null}
                onOpen={() => nav(`/research/task/${t.task_id}`)}
                onOpenEvent={
                  t.target_event_id ? () => nav(`/events/${t.target_event_id}`) : undefined
                }
                onPause={() => pause.mutate(t.task_id)}
                onResume={() => resume.mutate(t.task_id)}
                onCancel={() => cancel.mutate(t.task_id)}
              />
            ))}
          </div>
        </section>
      )}

      {closed.length > 0 && (
        <section className="space-y-2">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            近期完结任务（{closed.length}）
          </h2>
          <div className="space-y-2">
            {closed.slice(0, 8).map((t) => (
              <TaskCard
                key={t.task_id}
                t={t}
                eventTitleFallback={t.target_event_id ? eventTitleMap[t.target_event_id] : null}
                onOpen={() => nav(`/research/task/${t.task_id}`)}
                onOpenEvent={
                  t.target_event_id ? () => nav(`/events/${t.target_event_id}`) : undefined
                }
                onPause={() => pause.mutate(t.task_id)}
                onResume={() => resume.mutate(t.task_id)}
                onCancel={() => cancel.mutate(t.task_id)}
              />
            ))}
          </div>
        </section>
      )}

      <details className="desk-fold"><summary>证据缺口、候选来源与运行详情</summary>
      {/* 6 个等宽 KPI 指标卡 */}
      {ov.isLoading && !d ? (
        <LoadingSkeleton variant="metrics" rows={6} />
      ) : (
        <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 lg:grid-cols-6">
          <MetricCard
            compact
            label="队列与进行中"
            value={active.length}
            tone={active.length > 0 ? "blue" : "slate"}
            sublabel={`已暂停 ${paused.length} · 已结束 ${closed.length}`}
          />
          <MetricCard
            compact
            label="待补证据缺口"
            value={openGapsCount}
            tone={openGapsCount > 0 ? "amber" : "slate"}
            sublabel={`累计登记 ${d?.gaps?.total ?? 0}`}
          />
          <MetricCard
            compact
            label="已闭环缺口"
            value={resolvedGaps}
            tone="emerald"
            sublabel={`完全 ${d?.gaps?.resolved ?? 0} · 部分 ${d?.gaps?.partial ?? 0}`}
          />
          <MetricCard
            compact
            label="发现候选信源"
            value={candCount}
            tone="indigo"
            sublabel="点击前往审阅入库"
            onClick={() => nav("/sources/candidates")}
          />
          <MetricCard
            compact
            label="今日搜索/抓取"
            value={`${todayQueries} / ${todayFetches}`}
            sublabel={`AI 核验调用 ${todayAiCalls} 次`}
          />
          <MetricCard
            compact
            label="今日 AI credits"
            value={creditsToday === null ? "—" : formatCredits(creditsToday, { showUnit: false }).text}
            sublabel={
              d?.ai_usage?.credit_limit ? `日上限 ${d.ai_usage.credit_limit}` : "未设日上限"
            }
          />
        </div>
      )}

      {/* 下半部：待核实缺口 + 新发现候选信源 + 搜索通道健康状态 */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <section className="card p-4 space-y-2.5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            高优先级待补证缺口
          </h2>
          {(d?.open_gaps || []).length === 0 ? (
            <div className="text-xs text-slate-400">
              当前没有开放缺口。前往任意事件详情页点击「扫描证据缺口」即可生成定向补证任务。
            </div>
          ) : (
            <div className="space-y-2">
              {(d?.open_gaps || []).slice(0, 10).map((g) => {
                const gt = researchGapTypeMeta(g.gap_type);
                const gs = researchGapStatusMeta(g.status);
                const evTitle = cleanTitle(
                  g.event_title || (g.event_id ? eventTitleMap[g.event_id] : "") || "",
                  "",
                );
                return (
                  <div
                    key={g.gap_id}
                    className="rounded-lg border border-slate-200/80 bg-slate-50/40 p-2.5 dark:border-slate-800 dark:bg-slate-950/40"
                  >
                    <div className="flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-wrap items-center gap-1">
                        <span
                          className={clsx(
                            "chip font-mono",
                            g.priority <= 1 ? TONE_STYLES.rose.badge : TONE_STYLES.amber.badge,
                          )}
                        >
                          P{g.priority}
                        </span>
                        <span className={clsx("chip", TONE_STYLES[gt.tone].badge)}>
                          {gt.label}
                        </span>
                        <span className={clsx("chip", TONE_STYLES[gs.tone].badge)}>
                          {gs.label}
                        </span>
                      </div>
                      <button
                        type="button"
                        className="btn !py-0.5 !px-2 text-[11px]"
                        onClick={() =>
                          fromGap.mutate({
                            gap_id: g.gap_id,
                            event_id: g.event_id,
                            description: g.description,
                          })
                        }
                        disabled={fromGap.isPending}
                      >
                        用此缺口立项
                      </button>
                    </div>
                    {g.event_id && (
                      <button
                        type="button"
                        onClick={() => nav(`/events/${g.event_id}`)}
                        className="mt-1 block text-left text-[11px] font-medium text-emerald-700 hover:underline dark:text-emerald-400"
                      >
                        {evTitle || g.event_id}
                      </button>
                    )}
                    <div className="mt-1 text-xs leading-snug text-slate-700 dark:text-slate-200">
                      {localizeTextTokens(cleanSummary(g.description))}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        <section className="card p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              研究发现的候选信源
            </h2>
            <button
              type="button"
              className="text-xs text-emerald-700 hover:underline dark:text-emerald-400"
              onClick={() => nav("/sources/candidates")}
            >
              全部候选 →
            </button>
          </div>
          {(d?.candidates || []).length === 0 ? (
            <div className="text-xs text-slate-400">
              尚未捕获候选信源。任务完成后可在任务详情页点击「发现候选信源」。
            </div>
          ) : (
            <div className="space-y-2">
              {(d?.candidates || []).slice(0, 6).map((c) => {
                const cs = candidateStatusMeta(c.status);
                const dm = getEnumMeta(DISCOVERY_METHOD_META, c.discovered_from, "主动研究");
                return (
                  <div
                    key={c.candidate_id}
                    className="rounded-lg border border-slate-200/80 bg-slate-50/40 p-2.5 dark:border-slate-800 dark:bg-slate-950/40"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="truncate text-xs font-semibold text-slate-900 dark:text-slate-50">
                          {cleanTitle(c.name)}
                          <span className="ml-1.5 font-mono text-[11px] font-normal text-slate-400">
                            {c.domain || "—"}
                          </span>
                        </div>
                        <div className={clsx("mt-0.5 flex flex-wrap gap-2 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                          <span>等级 {c.source_tier || "—"}</span>
                          <span>来源 {dm.label}</span>
                          <span>质量分 {c.quality_score != null ? formatNumber(c.quality_score, 2) : "—"}</span>
                        </div>
                      </div>
                      <span className={clsx("chip", TONE_STYLES[cs.tone].badge)}>{cs.label}</span>
                    </div>
                    <div className="mt-2 flex items-center gap-1.5">
                      <button
                        type="button"
                        className="btn !py-0.5 !px-2 text-[11px]"
                        onClick={() => approve.mutate(c.candidate_id)}
                        disabled={c.status === "APPROVED" || approve.isPending}
                      >
                        批准入库
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost !py-0.5 !px-2 text-[11px]"
                        onClick={() => reject.mutate(c.candidate_id)}
                        disabled={c.status === "REJECTED" || reject.isPending}
                      >
                        驳回
                      </button>
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>

      {/* 外部检索通道健康与诚实报价 */}
      <section className="card p-4">
        <h2 className="mb-2.5 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          外部搜索通道状态
        </h2>
        {(d?.providers || []).length === 0 ? (
          <div className="text-xs text-slate-400">
            未检测到已配置的搜索通道，任务仅能停留在排队状态。
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left text-[11px] text-slate-400 dark:border-slate-800">
                  <th className="py-1.5 font-medium">通道名称</th>
                  <th className="py-1.5 font-medium">类型</th>
                  <th className="py-1.5 font-medium">运行状态</th>
                  <th className="py-1.5 font-medium">今日用量 / 配额</th>
                  <th className="py-1.5 font-medium">单次费用</th>
                  <th className="py-1.5 font-medium">最近异常</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                {(d?.providers || []).map((p) => {
                  const pMeta = providerStatusMeta(p.enabled ? p.status : "DISABLED");
                  const hasUnitPrice = p.cost_per_call > 0;
                  const costFmt = formatUsd(hasUnitPrice ? p.cost_per_call : null, {
                    confirmed: hasUnitPrice,
                    digits: 4,
                  });
                  return (
                    <tr key={p.name}>
                      <td className="py-2 pr-3">
                        <div className="font-medium text-slate-800 dark:text-slate-100">
                          {providerNameLabel(p.name)}
                          {p.requires_credentials && (
                            <span className="ml-1 text-[10px] font-normal text-slate-400">（需密钥）</span>
                          )}
                        </div>
                        <div className="font-mono text-[10px] text-slate-400">{p.name}</div>
                      </td>
                      <td className="py-2 pr-3 text-slate-500">
                        {providerKindLabel(p.name, p.kind)}
                      </td>
                      <td className="py-2 pr-3">
                        <span className={clsx("chip", TONE_STYLES[pMeta.tone].badge)}>
                          {pMeta.label}
                        </span>
                      </td>
                      <td className={clsx("py-2 pr-3 font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                        {p.used_today} / {p.daily_quota ?? "不限"}
                      </td>
                      <td className={clsx("py-2 pr-3 font-mono", TABULAR_NUM_CLASS)}>
                        {hasUnitPrice ? (
                          <span>{costFmt.text}</span>
                        ) : (
                          <span className={clsx("chip", TONE_STYLES.amber.badge)} title={costFmt.tooltip}>
                            无公开单价 / 待外部确认
                          </span>
                        )}
                      </td>
                      <td className="py-2 text-rose-600 dark:text-rose-400 break-words max-w-[260px]">
                        {p.last_error || "—"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </section>
      </details>
      </>}
    </div>
  );
}
