import io

PATH = r"E:\Work\search\information-workbench\frontend\src\pages\Research.tsx"

CONTENT = """import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import {
  RESEARCH_CANDIDATE_STATUS_LABEL, RESEARCH_GAP_TYPE_LABEL, RESEARCH_MODE_LABEL,
  RESEARCH_TASK_STATUS_LABEL, RESEARCH_TASK_TYPE_LABEL, ResearchOverview, ResearchTask,
} from "../types";
import { Empty, ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

const MODES = ["QUICK", "STANDARD", "DEEP", "TRACKING"];
const TASK_TYPES = ["GAP_FILL", "PRIMARY_SOURCE", "INDEPENDENT", "FOLLOWUP", "MANUAL"];
const OPEN_STATUSES = ["OPEN", "SEARCHING", "PARTIALLY_RESOLVED"];
const ACTIVE_STATUSES = ["RUNNING", "QUEUED"];
const CLOSED_STATUSES = ["COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"];

const prioCls = (p: number): string =>
  p <= 1 ? "text-red-600 border-red-300 dark:text-red-400"
    : p === 2 ? "text-amber-700 border-amber-400/50 dark:text-amber-400" : "";

const statusCls = (s: string): string =>
  s === "RUNNING" ? "text-accent border-accent/40"
    : s === "COMPLETED" ? "text-emerald-700 border-emerald-300 dark:text-emerald-400"
      : s === "FAILED" || s === "BUDGET_EXHAUSTED"
        ? "text-red-600 border-red-300 dark:text-red-400"
        : s === "PAUSED" ? "text-amber-700 border-amber-400/50 dark:text-amber-400" : "";

const num = (v: unknown, digits = 2): string =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(digits);

/** 一个研究任务卡（当前任务与已完成任务共用） */
function TaskCard({ t, onOpen, onPause, onResume, onCancel }: {
  t: ResearchTask;
  onOpen: () => void;
  onPause: () => void;
  onResume: () => void;
  onCancel: () => void;
}) {
  const active = ACTIVE_STATUSES.includes(t.status) || t.status === "PAUSED";
  return (
    <div className="card p-2.5">
      <div className="flex items-center gap-1.5 flex-wrap">
        <span className={`chip text-3xs ${statusCls(t.status)}`}>
          {RESEARCH_TASK_STATUS_LABEL[t.status] || t.status}
        </span>
        <span className={`chip text-3xs ${prioCls(t.priority)}`} title="优先级 P0 最高">P{t.priority}</span>
        <span className="chip text-3xs">{RESEARCH_TASK_TYPE_LABEL[t.task_type] || t.task_type}</span>
        <span className="chip text-3xs">{RESEARCH_MODE_LABEL[t.mode] || t.mode}</span>
        <span className="chip text-3xs font-mono text-ink-400">{t.task_id}</span>
        {t.target_event_id && (
          <span className="chip text-3xs font-mono text-ink-400">事件 {t.target_event_id}</span>
        )}
      </div>
      <button className="text-[13px] font-medium mt-1 leading-snug text-left hover:underline decoration-dotted"
        onClick={onOpen}>
        {t.question || "（未填写提问：按事件缺口自动生成搜索计划）"}
      </button>
      <div className="text-3xs text-ink-400 mt-0.5 flex flex-wrap gap-x-3 gap-y-0.5">
        <span>轮次 {t.current_iteration}/{t.max_iterations}</span>
        <span>花费 {num(t.actual_cost)} / {num(t.budget_limit)} credits</span>
        <span>查询 {t.queries_used} 条</span>
        <span>抓取 {t.pages_fetched} 页</span>
        <span>新增文章 {t.new_articles} · 新增证据 {t.new_evidence}</span>
        <span>创建于 {timeAgo(t.created_at)}</span>
      </div>
      {t.summary && <div className="text-3xs text-ink-500 mt-1 leading-relaxed">{t.summary}</div>}
      {t.error && <div className="text-3xs text-red-600 dark:text-red-400 mt-0.5">错误：{t.error}</div>}
      <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
        <button className="btn btn-ghost !py-0.5 text-3xs" onClick={onOpen}>打开任务页</button>
        <button className="btn btn-ghost !py-0.5 text-3xs" onClick={onPause}
          disabled={!(t.status === "RUNNING" || t.status === "QUEUED")}>暂停</button>
        <button className="btn btn-ghost !py-0.5 text-3xs" onClick={onResume}
          disabled={t.status !== "PAUSED"}>继续</button>
        <button className="btn btn-ghost !py-0.5 text-3xs" onClick={onCancel}
          disabled={!active}>取消</button>
        {t.new_articles === 0 && t.new_evidence === 0 && t.status === "COMPLETED" && (
          <span className="text-3xs text-amber-700 dark:text-amber-400">本次没有发现实质新证据</span>
        )}
      </div>
    </div>
  );
}

/**
 * 主动研究首页（v0.4）
 * 所有计数与列表都来自 GET /research/overview，不做前端估算，也不编造缺口与信源。
 */
export default function Research() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [taskType, setTaskType] = useState("GAP_FILL");
  const [mode, setMode] = useState("STANDARD");
  const [eventId, setEventId] = useState("");
  const [budget, setBudget] = useState("");
  const [question, setQuestion] = useState("");
  const [runNow, setRunNow] = useState(false);
  const [created, setCreated] = useState<any>(null);

  const ov = useQuery<ResearchOverview>({
    queryKey: ["research-overview"], queryFn: api.researchOverview, refetchInterval: 30_000,
  });
  const evs = useQuery({
    queryKey: ["events", "research-picker"],
    queryFn: () => api.events({ sort: "recent_change", limit: 50 }),
    staleTime: 60_000,
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["research-overview"] });
    qc.invalidateQueries({ queryKey: ["research-task"] });
  };

  const create = useMutation({
    mutationFn: () => api.createResearchTask({
      task_type: taskType,
      mode,
      event_id: eventId || null,
      question: question.trim() ? question.trim() : null,
      budget: budget.trim() ? Number(budget) : null,
      run: runNow,
    }),
    onSuccess: (r) => { setCreated(r); refresh(); },
  });
  const fromGap = useMutation({
    mutationFn: (g: { gap_id: string; event_id: string | null }) => api.createResearchTask({
      task_type: "GAP_FILL", mode: "STANDARD", gap_id: g.gap_id,
      event_id: g.event_id, run: false,
    }),
    onSuccess: (r) => { setCreated(r); refresh(); },
  });
  const pause = useMutation({ mutationFn: (id: string) => api.pauseResearchTask(id), onSuccess: refresh });
  const resume = useMutation({ mutationFn: (id: string) => api.resumeResearchTask(id), onSuccess: refresh });
  const cancel = useMutation({ mutationFn: (id: string) => api.cancelResearchTask(id), onSuccess: refresh });
  const approve = useMutation({
    mutationFn: (cid: string) => api.approveSourceCandidate(cid), onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: (cid: string) => api.rejectSourceCandidate(cid, "用户在主动研究首页拒绝"),
    onSuccess: refresh,
  });

  const d = ov.data;
  const tasks = d?.tasks ?? [];
  const running = tasks.filter((t) => t.status === "RUNNING");
  const queued = tasks.filter((t) => t.status === "QUEUED");
  const active = tasks.filter((t) => ACTIVE_STATUSES.includes(t.status));
  const paused = tasks.filter((t) => t.status === "PAUSED");
  const closed = tasks.filter((t) => CLOSED_STATUSES.includes(t.status));
  const openGaps = OPEN_STATUSES.reduce((n, s) => n + (d?.gaps?.by_status?.[s] ?? 0), 0);
  const resolvedGaps = (d?.gaps?.resolved ?? 0) + (d?.gaps?.partial ?? 0);
  const candCount = d?.candidates?.length ?? 0;
  const todayQueries = d?.today_usage?.SEARCH?.n ?? 0;
  const todayFetches = d?.today_usage?.FETCH?.n ?? 0;
  const todayAiCalls = d?.today_usage?.AI?.n ?? 0;
  const creditsToday = d?.ai_usage?.credits_today ?? null;

  const cards: [string, string, string][] = [
    ["进行中任务", String(running.length + queued.length), `运行 ${running.length} · 排队 ${queued.length}`],
    ["开放缺口", String(openGaps), `共 ${d?.gaps?.total ?? 0} 个缺口`],
    ["已解决缺口", String(resolvedGaps), `完全解决 ${d?.gaps?.resolved ?? 0} · 部分 ${d?.gaps?.partial ?? 0}`],
    ["候选信源", String(candCount), "待验证 / 已验证 / 已批准"],
    ["今日查询数", String(todayQueries), `抓取 ${todayFetches} 次 · AI 调用 ${todayAiCalls} 次`],
    ["今日 AI credits", creditsToday === null ? "—" : String(creditsToday),
      d?.ai_usage?.credit_limit ? `上限 ${d.ai_usage.credit_limit}` : "未设上限"],
  ];

  return (
    <div className="p-4 space-y-3">
      <SectionTitle extra={
        <button className="btn btn-ghost !py-0.5 !px-2 text-3xs" onClick={() => ov.refetch()}
          disabled={ov.isFetching}>
          {ov.isFetching ? "刷新中…" : "刷新"}
        </button>
      }>
        主动研究
      </SectionTitle>

      {ov.isLoading && <Loading label="读取研究总览…" />}
      {ov.error && <ErrorBox error={ov.error} />}

      {/* 6 个真实计数卡 */}
      <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-2">
        {cards.map(([label, value, hint]) => (
          <div key={label} className="card p-2">
            <div className="text-3xs text-ink-400">{label}</div>
            <div className="font-mono text-[15px] text-ink-800 dark:text-ink-100">{value}</div>
            <div className="text-3xs text-ink-400 mt-0.5">{hint}</div>
          </div>
        ))}
      </div>

      {/* 新建研究任务 */}
      <div className="card p-2.5">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">新建研究任务</div>
        <div className="text-3xs text-ink-400 mt-0.5">
          研究任务是**有界**的：每次执行都有查询上限、抓取上限与 credits 预算，并记录每一条查询与结果。
        </div>
        <form className="mt-1.5 flex flex-wrap items-end gap-1.5"
          onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
          <div className="min-w-[240px] flex-1">
            <div className="text-3xs text-ink-400 mb-0.5">事件（必选）</div>
            <select className="input !py-1 text-2xs" value={eventId}
              onChange={(e) => setEventId(e.target.value)}>
              <option value="">请选择事件…</option>
              {(evs.data?.items || []).map((e: any) => (
                <option key={e.event_id} value={e.event_id}>
                  {e.event_id} · {(e.title_zh || "(无标题)").slice(0, 48)}
                </option>
              ))}
            </select>
          </div>
          <div>
            <div className="text-3xs text-ink-400 mb-0.5">研究类型</div>
            <select className="input !py-1 text-2xs" value={taskType}
              onChange={(e) => setTaskType(e.target.value)}>
              {TASK_TYPES.map((v) => (
                <option key={v} value={v}>{RESEARCH_TASK_TYPE_LABEL[v] || v}</option>
              ))}
            </select>
          </div>
          <div>
            <div className="text-3xs text-ink-400 mb-0.5">模式</div>
            <select className="input !py-1 text-2xs" value={mode}
              onChange={(e) => setMode(e.target.value)}>
              {MODES.map((v) => <option key={v} value={v}>{RESEARCH_MODE_LABEL[v] || v}</option>)}
            </select>
          </div>
          <div>
            <div className="text-3xs text-ink-400 mb-0.5">预算（credits）</div>
            <input className="input !py-1 !w-24 text-2xs" value={budget} inputMode="decimal"
              placeholder="默认按模式" onChange={(e) => setBudget(e.target.value)} />
          </div>
          <div className="min-w-[220px] flex-1">
            <div className="text-3xs text-ink-400 mb-0.5">提问（可选，留空则按缺口自动计划）</div>
            <input className="input !py-1 text-2xs" value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="例如：这项政策的生效时间与豁免条款原文在哪里？" />
          </div>
          <label className="flex items-center gap-1 text-3xs text-ink-500 pb-1.5">
            <input type="checkbox" checked={runNow} onChange={(e) => setRunNow(e.target.checked)} />
            立即执行
          </label>
          <button className="btn btn-primary !py-1 text-2xs" type="submit"
            disabled={create.isPending || !eventId}>
            {create.isPending ? "创建中…" : "新建研究任务"}
          </button>
        </form>
        {evs.error && <div className="text-3xs text-red-600 mt-1">事件列表读取失败，无法选择事件。</div>}
        {!eventId && <div className="text-3xs text-ink-400 mt-1">先选择一个事件：本版本只支持事件定向研究。</div>}
        {create.error && (
          <div className="text-3xs text-red-600 dark:text-red-400 mt-1">
            创建失败：{(create.error as Error).message}
          </div>
        )}
        {created && (
          <div className="mt-1.5 rounded-md border border-ink-200 dark:border-ink-800 p-2 text-2xs">
            <div>
              已创建任务 <span className="font-mono">{created.task_id}</span>
              {created.gaps_detected != null && <> · 事件缺口 {created.gaps_detected} 个</>}
              <button className="text-accent underline decoration-dotted ml-2"
                onClick={() => nav(`/research/task/${created.task_id}`)}>去任务页</button>
            </div>
            {created.run && (
              <div className="text-3xs text-ink-500 mt-0.5">
                已执行 {created.run.rounds} 轮 · 状态 {created.run.status ?? "—"} ·
                新增文章 {created.run.new_articles ?? 0} · 新增证据 {created.run.new_evidence ?? 0} ·
                花费 {num(created.run.actual_cost)} credits
              </div>
            )}
          </div>
        )}
      </div>

      {tasks.length === 0 && !ov.isLoading && (
        <div className="card">
          <Empty title="还没有研究任务"
            hint="用上面的表单选择事件并新建任务。任务不会自动产生"结论"：只有真正抓到新材料才会记为新增证据。" />
        </div>
      )}

      {/* 当前任务 */}
      {active.length > 0 && (
        <div className="space-y-2">
          <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">
            当前任务（进行中 / 排队中）
          </div>
          {active.map((t) => (
            <TaskCard key={t.task_id} t={t}
              onOpen={() => nav(`/research/task/${t.task_id}`)}
              onPause={() => pause.mutate(t.task_id)}
              onResume={() => resume.mutate(t.task_id)}
              onCancel={() => cancel.mutate(t.task_id)} />
          ))}
        </div>
      )}

      {paused.length > 0 && (
        <div className="space-y-2">
          <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">已暂停任务</div>
          {paused.map((t) => (
            <TaskCard key={t.task_id} t={t}
              onOpen={() => nav(`/research/task/${t.task_id}`)}
              onPause={() => pause.mutate(t.task_id)}
              onResume={() => resume.mutate(t.task_id)}
              onCancel={() => cancel.mutate(t.task_id)} />
          ))}
        </div>
      )}

      {/* 最近完成任务 */}
      {closed.length > 0 && (
        <div className="space-y-2">
          <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">最近完成任务</div>
          {closed.slice(0, 6).map((t) => (
            <TaskCard key={t.task_id} t={t}
              onOpen={() => nav(`/research/task/${t.task_id}`)}
              onPause={() => pause.mutate(t.task_id)}
              onResume={() => resume.mutate(t.task_id)}
              onCancel={() => cancel.mutate(t.task_id)} />
          ))}
        </div>
      )}

      {/* 重要待核实缺口 */}
      <div className="space-y-2">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">
          重要待核实缺口（按优先级）
        </div>
        {(d?.open_gaps || []).length === 0 && (
          <div className="card p-3 text-2xs text-ink-400">
            还没有开放缺口。缺口由「分析证据缺口」按事件档案规则识别，不会凭空生成。
          </div>
        )}
        {(d?.open_gaps || []).slice(0, 12).map((g) => (
          <div key={g.gap_id} className="card p-2.5">
            <div className="flex items-center gap-1.5 flex-wrap">
              <span className={`chip text-3xs ${prioCls(g.priority)}`}>P{g.priority}</span>
              <span className="chip text-3xs">{RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}</span>
              <span className="chip text-3xs">{g.status}</span>
              {g.event_id && (
                <button className="chip text-3xs font-mono text-accent border-accent/40"
                  onClick={() => nav(`/events/${g.event_id}`)}>{g.event_id}</button>
              )}
            </div>
            <div className="text-2xs mt-1 text-ink-800 dark:text-ink-100 leading-snug">{g.description}</div>
            <div className="mt-1 flex items-center gap-2 flex-wrap">
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => fromGap.mutate({ gap_id: g.gap_id, event_id: g.event_id })}
                disabled={fromGap.isPending}>
                用此缺口建任务
              </button>
              <span className="text-3xs text-ink-400">
                最后检索：{g.last_searched_at ? timeAgo(g.last_searched_at) : "尚未检索"}
              </span>
            </div>
          </div>
        ))}
      </div>

      {/* 新发现候选信源 */}
      <div className="space-y-2">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">新发现候选信源</div>
        {(d?.candidates || []).length === 0 && (
          <div className="card p-3 text-2xs text-ink-400">
            还没有候选信源。研究任务执行后可在任务页点「发现候选信源」，候选需人工批准才进入信源库。
          </div>
        )}
        {(d?.candidates || []).map((c) => (
          <div key={c.candidate_id} className="card p-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="text-2xs font-medium truncate">
                  {c.name}
                  <span className="font-mono text-3xs text-ink-400 ml-1.5">{c.domain || "—"}</span>
                </div>
                <div className="text-3xs text-ink-400 mt-0.5 flex flex-wrap gap-x-2">
                  <span>一手等级 {c.source_tier || "—"}</span>
                  <span>发现来源 {c.discovered_from || "—"}</span>
                  <span>质量分 {num(c.quality_score)}</span>
                </div>
                {c.reason && (
                  <div className="text-3xs text-ink-500 mt-0.5 leading-relaxed">{c.reason}</div>
                )}
              </div>
              <span className="chip text-3xs shrink-0">
                {RESEARCH_CANDIDATE_STATUS_LABEL[c.status] || c.status}
              </span>
            </div>
            <div className="mt-1 flex items-center gap-1.5">
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => approve.mutate(c.candidate_id)}
                disabled={c.status === "APPROVED" || approve.isPending}>批准</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => reject.mutate(c.candidate_id)}
                disabled={c.status === "REJECTED" || reject.isPending}>拒绝</button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => nav("/sources/candidates")}>查看全部候选</button>
            </div>
          </div>
        ))}
      </div>

      {/* 搜索服务状态 */}
      <div className="space-y-2">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">搜索服务状态</div>
        {(d?.providers || []).length === 0 ? (
          <div className="card p-3 text-2xs text-ink-400">
            还没有配置搜索服务（search_providers 为空）。配置前任务只会停在「排队中」，
            执行时会返回「搜索服务不可用」——系统不会用模型记忆冒充搜索结果。
          </div>
        ) : (
          <div className="card p-2 overflow-auto">
            <table className="w-full text-3xs">
              <thead>
                <tr className="text-ink-400">
                  <th className="text-left font-normal py-0.5">服务</th>
                  <th className="text-left font-normal">类型</th>
                  <th className="text-left font-normal">状态</th>
                  <th className="text-left font-normal">今日用量</th>
                  <th className="text-left font-normal">单次成本</th>
                  <th className="text-left font-normal">最近错误</th>
                </tr>
              </thead>
              <tbody>
                {(d?.providers || []).map((p) => (
                  <tr key={p.name} className="border-t border-ink-100 dark:border-ink-800">
                    <td className="py-1 pr-2 font-medium">
                      {p.name}
                      {p.requires_credentials && <span className="text-ink-400">（需凭据）</span>}
                    </td>
                    <td className="pr-2 text-ink-500">{p.kind}</td>
                    <td className="pr-2">
                      <span className={`chip text-3xs ${p.enabled && p.status === "OK"
                        ? "text-emerald-700 border-emerald-300 dark:text-emerald-400"
                        : "text-ink-500"}`}>
                        {p.enabled ? (p.status === "OK" ? "可用" : p.status) : "已禁用"}
                      </span>
                    </td>
                    <td className="pr-2 font-mono text-ink-500">{p.used_today}/{p.daily_quota}</td>
                    <td className="pr-2 font-mono text-ink-500">{num(p.cost_per_call, 3)} USD</td>
                    <td className="text-red-600 dark:text-red-400 break-all">
                      {p.last_error || "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        <div className="text-3xs text-ink-400">
          今日用量（search_usage_logs）：搜索 {todayQueries} 次 · 抓取 {todayFetches} 次 · AI {todayAiCalls} 次
          {d?.ai_usage?.success_rate_pct != null && <> · AI 成功率 {d.ai_usage.success_rate_pct}%</>}
          {d?.ai_usage?.remaining_credits != null && <> · 剩余 {d.ai_usage.remaining_credits} credits</>}
        </div>
      </div>
    </div>
  );
}
"""

io.open(PATH, "w", encoding="utf-8", newline="\n").write(CONTENT)
s = io.open(PATH, encoding="utf-8").read()
for probe in ["主动研究", "缺口", "候选信源", "还没有研究任务", "立即执行"]:
    print("probe", probe, probe in s)
print("lines:", s.count(chr(10)))
