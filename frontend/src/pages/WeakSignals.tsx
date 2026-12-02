import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import clsx from "clsx";
import { api, ApiError } from "../api";
import { WeakSignalDetail, WeakSignalItem } from "../types";
import {
  EmptyState,
  ErrorBanner,
  FilterChipBar,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SlideDrawer,
} from "../components/UIPrimitives";
import { EpistemicBadge, EpistemicCallout } from "../components/EvidenceBadge";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatNumber,
  formatPercent,
  formatRelativeShanghai,
} from "../lib/format";
import {
  TONE_STYLES,
  WEAK_SIGNAL_KIND_META,
  WEAK_SIGNAL_STATE_META,
  claimStatusMeta,
  eventStatusMeta,
  getEnumMeta,
  localizeTextTokens,
  weakSignalStateMeta,
} from "../lib/labels";

const SIGNAL_STATES = [
  "",
  "CANDIDATE",
  "NEEDS_VERIFICATION",
  "OBSERVING",
  "STRENGTHENING",
  "TREND_CANDIDATE",
  "WEAKENING",
  "FALSIFIED",
] as const;

const TWELVE_DOMAINS = [
  "信息技术与人工智能",
  "生命科学与医疗健康",
  "数学与基础科学",
  "经济、金融与资本市场",
  "政治、政策与法律",
  "工程、制造与基础设施",
  "能源、资源与生态环境",
  "商业、产业与企业动态",
  "国际关系与地缘政治",
  "教育与社会发展",
  "人文、历史与文化",
  "人口与社会趋势",
];

const DEFAULT_DIMENSION_LABELS: Record<string, string> = {
  primary_density: "一手信源密度",
  source_independence: "独立信源分散度",
  low_media_noise: "低媒体泡沫度",
  novelty: "实体/路径新颖度",
  cross_domain_resonance: "跨领域共振度",
  actionability: "可验证推演性",
  temporal_momentum: "时间演进斜率",
  counter_resilience: "反例抗压度",
};

function normalizeDimensions(
  raw: WeakSignalItem["dimensions"],
): { key: string; label: string; score: number; explanation?: string | null }[] {
  if (!raw) return [];
  if (Array.isArray(raw)) {
    return raw.map((d) => ({
      key: d.key,
      label: d.label || DEFAULT_DIMENSION_LABELS[d.key] || d.key,
      score: Number(d.score ?? 0),
      explanation: d.explanation,
    }));
  }
  return Object.entries(raw).map(([k, v]) => ({
    key: k,
    label: DEFAULT_DIMENSION_LABELS[k] || k,
    score: Number(v ?? 0),
  }));
}

/**
 * 弱信号与机会发现实验室（/signals — v0.5）
 *
 * 严格遵循认知诚实原则：
 * - 绝不编造假趋势或伪造 TAM / ROI 量化预测；
 * - 若后端 /api/v1/signals 返回空列表或尚未激活（404），诚实展示样本门槛与去偏置约束说明；
 * - 强制同屏呈现正向支撑与反向证伪记录，支持一键发起反向证伪检索与机会假设抽屉。
 */
export default function WeakSignals() {
  const nav = useNavigate();
  const qc = useQueryClient();

  const [domainFilter, setDomainFilter] = useState("");
  const [stateFilter, setStateFilter] = useState("");
  const [searchQ, setSearchQ] = useState("");
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hypothesisDrawerOpen, setHypothesisDrawerOpen] = useState(false);
  const [actionFeedback, setActionFeedback] = useState<string | null>(null);

  const listQ = useQuery<{ items?: WeakSignalItem[]; summary?: Record<string, any> }>({
    queryKey: ["signals", domainFilter, stateFilter, searchQ],
    queryFn: () =>
      api.getSignals({
        domain: domainFilter || undefined,
        state: stateFilter || undefined,
        q: searchQ.trim() || undefined,
      }),
    retry: false,
  });

  const isEndpointMissing =
    listQ.error instanceof ApiError && (listQ.error.status === 404 || listQ.error.status === 501);

  const items: WeakSignalItem[] = listQ.data?.items ?? [];
  const effectiveSelectedId = selectedId ?? items[0]?.signal_id ?? null;

  const detailQ = useQuery<WeakSignalDetail>({
    queryKey: ["signal-detail", effectiveSelectedId],
    queryFn: () => api.getSignalDetail(effectiveSelectedId as string),
    enabled: !!effectiveSelectedId,
    retry: false,
  });

  const scanMut = useMutation({
    mutationFn: () => api.scanSignals({ domain: domainFilter || undefined }),
    onSuccess: (r: any) => {
      setActionFeedback(
        r?.message || `信号扫描完成：检出 ${r?.detected ?? r?.created ?? 0} 条候选弱信号`,
      );
      qc.invalidateQueries({ queryKey: ["signals"] });
    },
    onError: (e: any) => setActionFeedback(`扫描暂未完成：${e?.message || "服务暂未就绪"}`),
  });

  const counterMut = useMutation({
    mutationFn: (id: string) => api.verifySignalCounterEvidence(id),
    onSuccess: (r: any) => {
      setActionFeedback(
        r?.task_id
          ? `已立项反向证伪检索任务 ${r.task_id}`
          : "已完成本地反例扫描与抗压评分重算",
      );
      qc.invalidateQueries({ queryKey: ["signal-detail", effectiveSelectedId] });
      qc.invalidateQueries({ queryKey: ["signals"] });
    },
    onError: (e: any) => setActionFeedback(`反向核验失败：${e?.message || "请求异常"}`),
  });

  const hypMut = useMutation({
    mutationFn: (id: string) => api.createOpportunityHypothesis(id),
    onSuccess: () => {
      setActionFeedback("已生成结构化机会假设（仅含定性痛点与证伪条件，不含虚构财务预测）");
      qc.invalidateQueries({ queryKey: ["signal-detail", effectiveSelectedId] });
      qc.invalidateQueries({ queryKey: ["signals"] });
      setHypothesisDrawerOpen(true);
    },
    onError: (e: any) => setActionFeedback(`生成假设失败：${e?.message || "请求异常"}`),
  });

  const exportMut = useMutation({
    mutationFn: (id: string) => api.exportSignalObsidian(id),
    onSuccess: (r: any) =>
      setActionFeedback(r?.path ? `已导出弱信号档案 → ${r.path}` : "已导出至 Obsidian Vault"),
  });

  const patchMut = useMutation({
    mutationFn: (p: { id: string; patch: Record<string, unknown> }) => api.patchSignal(p.id, p.patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["signals"] });
      qc.invalidateQueries({ queryKey: ["signal-detail", effectiveSelectedId] });
    },
  });

  const launchResearchMut = useMutation({
    mutationFn: (id: string) => api.launchSignalResearch(id, { mode: "STANDARD", counter: false }),
    onSuccess: (r: any) => {
      if (r?.task_id) {
        nav(`/research/task/${encodeURIComponent(r.task_id)}`);
      }
    },
  });

  const activeSummary = useMemo(() => {
    if (effectiveSelectedId) {
      return detailQ.data ?? items.find((it) => it.signal_id === effectiveSelectedId) ?? null;
    }
    return null;
  }, [effectiveSelectedId, detailQ.data, items]);

  const dims = normalizeDimensions(activeSummary?.dimensions);
  const summaryStats = listQ.data?.summary ?? {};

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5">
      <PageHeader
        eyebrow={
          <span className="flex items-center gap-1.5">
            <EpistemicBadge level="WEAK_SIGNAL" customLabel="v0.5 弱信号实验室" />
            <span>早期结构性线索与定性假设推演</span>
          </span>
        }
        title="弱信号与机会发现实验室"
        subtitle="从低媒体噪声、高一手源密度的早期异动中提炼可检验假设；强制同时追踪正向支撑与反向证伪证据，严禁伪造预测数字。"
        actions={
          <>
            <button
              type="button"
              className="btn"
              onClick={() => listQ.refetch()}
              disabled={listQ.isFetching}
            >
              {listQ.isFetching ? "刷新中…" : "刷新信号池"}
            </button>
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => scanMut.mutate()}
              disabled={scanMut.isPending || isEndpointMissing}
            >
              {scanMut.isPending ? "扫描聚类中…" : "执行去偏置信号扫描"}
            </button>
          </>
        }
      />

      {actionFeedback && (
        <div className="rounded-lg border border-amber-500/35 bg-amber-50/70 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/25 dark:text-amber-200">
          {actionFeedback}
        </div>
      )}

      {/* 顶部去偏置概况 KPI */}
      <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-4 lg:grid-cols-5">
        <MetricCard
          compact
          label="线索池总量"
          value={isEndpointMissing ? "待激活" : items.length}
          tone="amber"
        />
        <MetricCard
          compact
          label="持续增强 / 候选"
          value={
            summaryStats.strengthening_count ??
            items.filter((x) => x.state === "STRENGTHENING" || x.state === "TREND_CANDIDATE")
              .length
          }
          tone="indigo"
        />
        <MetricCard
          compact
          label="已被反例证伪"
          value={
            summaryStats.falsified_count ??
            items.filter((x) => x.state === "FALSIFIED").length
          }
          tone="rose"
        />
        <MetricCard
          compact
          label="最低独立源门槛"
          value={summaryStats.min_independent_sources ?? "≥ 2 源"}
          sublabel="跨机构去偏置要求"
        />
        <MetricCard
          compact
          label="平均一手材料占比"
          value={summaryStats.min_primary_ratio ?? "暂无样本"}
          sublabel="遏制同源营销回声"
        />
      </div>

      {/* 筛选toolbar：12 领域 + 生命周期状态 + 搜索 */}
      <div className="card p-3 space-y-2.5">
        <div className="flex flex-wrap items-center gap-2">
          <input
            className="input !w-60 !py-1 text-xs"
            placeholder="检索信号标题、实体或假设…"
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
          />
          <select
            className="input !w-auto min-w-[140px] !py-1 text-xs"
            value={domainFilter}
            onChange={(e) => setDomainFilter(e.target.value)}
          >
            <option value="">全部 12 领域</option>
            {TWELVE_DOMAINS.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>
        </div>

        <FilterChipBar
          label="生命周期："
          value={stateFilter}
          onChange={setStateFilter}
          hasActiveFilters={Boolean(stateFilter || domainFilter || searchQ)}
          onReset={() => {
            setStateFilter("");
            setDomainFilter("");
            setSearchQ("");
          }}
          options={SIGNAL_STATES.map((s) => {
            if (!s) return { value: "", label: "全部阶段", tone: "amber" as const };
            const meta = weakSignalStateMeta(s);
            return { value: s, label: meta.label, tone: meta.tone, tooltip: meta.desc };
          })}
        />
      </div>

      {/* 当后端尚未开启或数据未满足样本门槛时的诚实诊断态 */}
      {isEndpointMissing ? (
        <div className="card p-6 space-y-4">
          <EpistemicCallout
            kind="hypothesis"
            title="弱信号引擎接口暂未激活或正在初始化（HTTP 404 / Experimental State）"
          >
            前端实验室视图已就绪并严格遵循认知诚实原则，绝不在后端数据未就绪时伪造虚假趋势或模拟信号卡片。
          </EpistemicCallout>
          <div className="grid gap-3 md:grid-cols-3 text-xs">
            <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <div className="font-semibold text-slate-800 dark:text-slate-100">
                1. 去偏置准入门槛
              </div>
              <p className="mt-1 leading-relaxed text-slate-500 dark:text-slate-400">
                候选信号必须剥离同源通稿转发，按独立信源与材料角色计算证据密度，防止营销泡沫混入。
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <div className="font-semibold text-slate-800 dark:text-slate-100">
                2. 强制反向证伪检索
              </div>
              <p className="mt-1 leading-relaxed text-slate-500 dark:text-slate-400">
                每条弱信号必须同步触发「反向证伪」任务，主动检索失败案例与否定依据，克制确认偏误。
              </p>
            </div>
            <div className="rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <div className="font-semibold text-slate-800 dark:text-slate-100">
                3. 定性机会假设纪律
              </div>
              <p className="mt-1 leading-relaxed text-slate-500 dark:text-slate-400">
                机会抽屉仅输出定性的痛点、目标用户、现有方案与证伪条件，严格禁止模型编造虚假 TAM / ROI 数字。
              </p>
            </div>
          </div>
        </div>
      ) : listQ.error ? (
        <ErrorBanner error={listQ.error} onRetry={() => listQ.refetch()} />
      ) : listQ.isLoading ? (
        <LoadingSkeleton variant="split" />
      ) : items.length === 0 ? (
        <EmptyState
          kind="zero_evidence"
          title="当前信号池尚无达到去偏置门槛的弱信号"
          description={
            <div className="space-y-1.5">
              <p>
                系统要求同时满足独立信源样本门槛与一手资料比例，才会生成弱信号线索；样本不足时拒绝用大语言模型硬凑趋势。
              </p>
              <p className="text-[11px] text-slate-400">
                建议：先在「采集管理」积累更多 L1/L2 原文并在「事件中心」完成聚类，随后点击上方「执行去偏置信号扫描」。
              </p>
            </div>
          }
          action={
            <button
              type="button"
              className="btn btn-primary"
              onClick={() => scanMut.mutate()}
              disabled={scanMut.isPending}
            >
              {scanMut.isPending ? "扫描中…" : "立即尝试扫描信号"}
            </button>
          }
        />
      ) : (
        /* 主从双栏：左列表 + 右 8 维评分 / 反向证伪 / 溯源 / 机会抽屉 */
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-12 items-start">
          {/* 左栏列表（5 列） */}
          <div className="lg:col-span-5 space-y-2">
            {items.map((sig) => {
              const stMeta = weakSignalStateMeta(sig.state);
              const kindMeta = sig.signal_kind
                ? getEnumMeta(WEAK_SIGNAL_KIND_META, sig.signal_kind, sig.signal_kind)
                : null;
              const isSelected = effectiveSelectedId === sig.signal_id;
              return (
                <button
                  key={sig.signal_id}
                  type="button"
                  onClick={() => setSelectedId(sig.signal_id)}
                  className={clsx(
                    "card w-full p-3.5 text-left transition-colors",
                    isSelected
                      ? "border-amber-500/60 bg-amber-500/[0.06] dark:border-amber-400/50 dark:bg-amber-500/10"
                      : "hover:border-slate-300 dark:hover:border-slate-700",
                  )}
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>
                        {stMeta.label}
                      </span>
                      {kindMeta && (
                        <span className={clsx("chip", TONE_STYLES[kindMeta.tone].badge)}>
                          {kindMeta.label}
                        </span>
                      )}
                      {sig.review_status === "NEEDS_REVIEW" && <span className="chip">历史信号待复核</span>}
                      {sig.domain && <span className="chip">{sig.domain}</span>}
                    </div>
                    {sig.score_total != null && (
                      <span className={clsx("font-mono text-sm font-semibold text-amber-700 dark:text-amber-300", TABULAR_NUM_CLASS)}>
                        {formatNumber(sig.score_total, 1)}
                      </span>
                    )}
                  </div>

                  <div className="mt-1.5 text-[13.5px] font-semibold leading-snug text-slate-900 dark:text-slate-50">
                    {cleanTitle(sig.title)}
                  </div>
                  {sig.summary && cleanSummary(sig.summary) !== cleanTitle(sig.title) && (
                    <div className="mt-1 line-clamp-2 text-xs text-slate-600 dark:text-slate-300">
                      {cleanSummary(sig.summary, 160)}
                    </div>
                  )}

                  <div className={clsx("mt-2 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                    <span className="flex items-center gap-2">
                      <span className="text-emerald-700 dark:text-emerald-300">
                        支撑 {sig.supporting_evidence_count ?? 0}
                      </span>
                      <span>·</span>
                      <span
                        className={
                          (sig.counter_evidence_count ?? 0) > 0
                            ? "text-rose-600 dark:text-rose-400 font-medium"
                            : ""
                        }
                      >
                        反例 {sig.counter_evidence_count ?? 0}
                      </span>
                      <span>·</span>
                      <span>独立源 {sig.independent_source_count ?? 0}</span>
                    </span>
                    {sig.confidence != null && (
                      <span>
                        置信 {formatPercent(sig.confidence, { isRatio: sig.confidence <= 1 })}
                      </span>
                    )}
                  </div>
                </button>
              );
            })}
          </div>

          {/* 右栏详情（7 列） */}
          <div className="lg:col-span-7 space-y-3">
            {activeSummary && (
              <>
                <section className="card p-4 space-y-3">
                  <div className="space-y-2.5">
                    <div className="w-full">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <EpistemicBadge
                          level={activeSummary.state === "FALSIFIED" ? "FALSIFIED" : "WEAK_SIGNAL"}
                          confidence={activeSummary.confidence}
                          contradictCount={activeSummary.counter_evidence_count}
                        />
                        <span
                          className={clsx(
                            "chip",
                            TONE_STYLES[weakSignalStateMeta(activeSummary.state).tone].badge,
                          )}
                        >
                          {weakSignalStateMeta(activeSummary.state).label}
                        </span>
                        {activeSummary.review_status === "NEEDS_REVIEW" && <span className="chip">历史信号待复核</span>}
                        {activeSummary.hypothesis_review_status === "NEEDS_REVIEW" && <span className="chip">历史机会假设待复核</span>}
                        <span className="font-mono text-[10px] text-slate-400">
                          {activeSummary.signal_id}
                        </span>
                      </div>
                      <h2 className="mt-2 text-base font-semibold leading-snug text-slate-900 dark:text-slate-50">
                        {cleanTitle(activeSummary.title)}
                      </h2>
                      {activeSummary.summary && (
                        <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                          {cleanSummary(activeSummary.summary)}
                        </p>
                      )}
                    </div>

                    <div className="flex flex-wrap items-center gap-1.5 border-t border-slate-100 pt-2.5 dark:border-slate-800">
                      <button
                        type="button"
                        className={clsx(
                          "btn !py-1 text-xs",
                          (activeSummary as any).following && "btn-on",
                        )}
                        onClick={() =>
                          patchMut.mutate({
                            id: activeSummary.signal_id,
                            patch: { following: !(activeSummary as any).following },
                          })
                        }
                      >
                        {(activeSummary as any).following ? "★ 已关注" : "☆ 关注"}
                      </button>
                      <button
                        type="button"
                        className="btn !py-1 text-xs"
                        onClick={() => counterMut.mutate(activeSummary.signal_id)}
                        disabled={counterMut.isPending}
                      >
                        {counterMut.isPending ? "核验中…" : "反向证伪核验"}
                      </button>
                      <button
                        type="button"
                        className="btn !py-1 text-xs"
                        onClick={() => launchResearchMut.mutate(activeSummary.signal_id)}
                        disabled={launchResearchMut.isPending}
                      >
                        发起深度研究
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary !py-1 text-xs"
                        disabled={!(detailQ.data ?? activeSummary)?.opportunity_enabled}
                        title={!(detailQ.data ?? activeSummary)?.opportunity_enabled ? "机会生成未完成独立验证，当前已禁用" : undefined}
                        onClick={() => {
                          setHypothesisDrawerOpen(true);
                          if (!(detailQ.data ?? (activeSummary as WeakSignalDetail))?.hypothesis && !hypMut.isPending) {
                            hypMut.mutate(activeSummary.signal_id);
                          }
                        }}
                      >
                        {!(detailQ.data ?? activeSummary)?.opportunity_enabled ? "机会生成已禁用" : (detailQ.data ?? (activeSummary as WeakSignalDetail))?.hypothesis
                          ? "查看机会假设"
                          : hypMut.isPending
                            ? "机会推演中…"
                            : "机会假设抽屉"}
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost !py-1 text-xs"
                        onClick={() => exportMut.mutate(activeSummary.signal_id)}
                        disabled={exportMut.isPending}
                      >
                        导出 MD
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost !py-1 text-xs text-slate-400 hover:text-rose-600"
                        title="忽略此弱信号线索"
                        onClick={() =>
                          patchMut.mutate({
                            id: activeSummary.signal_id,
                            patch: { ignored: true },
                          })
                        }
                      >
                        忽略
                      </button>
                    </div>
                  </div>

                  {/* 四问结构化认知解释（发生了什么 / 为何早期 / 潜在重要性 / 不确定性） */}
                  {((activeSummary as any).what_changed || (activeSummary as any).uncertainty_note) && (
                    <div className="grid grid-cols-1 gap-2 rounded-lg border border-slate-200/80 bg-slate-50/60 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/50 sm:grid-cols-2">
                      {(activeSummary as any).what_changed && (
                        <div>
                          <span className="font-semibold text-slate-700 dark:text-slate-200">发生了什么变化：</span>
                          <span className="text-slate-600 dark:text-slate-300">{cleanSummary((activeSummary as any).what_changed)}</span>
                        </div>
                      )}
                      {(activeSummary as any).why_early && (
                        <div>
                          <span className="font-semibold text-slate-700 dark:text-slate-200">为何属于早期线索：</span>
                          <span className="text-slate-600 dark:text-slate-300">{cleanSummary((activeSummary as any).why_early)}</span>
                        </div>
                      )}
                      {(activeSummary as any).why_important && (
                        <div>
                          <span className="font-semibold text-slate-700 dark:text-slate-200">潜在重要性：</span>
                          <span className="text-slate-600 dark:text-slate-300">{cleanSummary((activeSummary as any).why_important)}</span>
                        </div>
                      )}
                      {(activeSummary as any).uncertainty_note && (
                        <div>
                          <span className="font-semibold text-amber-700 dark:text-amber-300">不确定性与边界：</span>
                          <span className="text-slate-600 dark:text-slate-300">{cleanSummary((activeSummary as any).uncertainty_note)}</span>
                        </div>
                      )}
                    </div>
                  )}

                  {/* 8 维可解释评分条 */}
                  {dims.length > 0 && (
                    <div className="border-t border-slate-100 pt-3 dark:border-slate-800">
                      <div className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                        8 维度可解释信号评估
                      </div>
                      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                        {dims.map((dim) => {
                          const normPct =
                            dim.score <= 1 ? Math.round(dim.score * 100) : Math.round(dim.score);
                          return (
                            <div key={dim.key} className="space-y-1">
                              <div className="flex items-center justify-between text-xs">
                                <span className="text-slate-600 dark:text-slate-300">
                                  {dim.label}
                                </span>
                                <span className={clsx("font-mono text-slate-700 dark:text-slate-200", TABULAR_NUM_CLASS)}>
                                  {normPct}%
                                </span>
                              </div>
                              <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100 dark:bg-slate-800">
                                <div
                                  className="h-full rounded-full bg-amber-500/85"
                                  style={{ width: `${Math.min(100, Math.max(2, normPct))}%` }}
                                />
                              </div>
                              {dim.explanation && (
                                <div className="text-[10.5px] text-slate-400">
                                  {localizeTextTokens(dim.explanation.replace(/source_identity/g, "原始材料指纹"))}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </section>

                {/* 反向验证与证伪记录面板 */}
                <section className="card p-4 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-rose-700 dark:text-rose-300">
                      反向验证与证伪记录（Counter-Evidence）
                    </h3>
                    <span className={clsx("font-mono text-xs text-slate-400", TABULAR_NUM_CLASS)}>
                      {activeSummary.counter_evidences?.length ??
                        activeSummary.counter_evidence_count ??
                        0}{" "}
                      条反例
                    </span>
                  </div>
                  {activeSummary.falsification_notes && (
                    <div className="rounded border border-rose-500/30 bg-rose-500/[0.06] px-2.5 py-2 text-xs text-rose-800 dark:text-rose-200">
                      {cleanSummary(activeSummary.falsification_notes)}
                    </div>
                  )}
                  {(activeSummary.counter_evidences || []).length === 0 ? (
                    <div className="text-xs text-slate-400">
                      暂未记录明确反向证伪案例。建议点击上方「发起反向证伪检索」主动搜寻反对依据与限制约束。
                    </div>
                  ) : (
                    <div className="space-y-2">
                      {(activeSummary.counter_evidences || []).map((ce, idx) => (
                        <div
                          key={ce.id ?? idx}
                          className="rounded-lg border border-rose-500/25 bg-rose-50/40 p-2.5 text-xs dark:border-rose-400/20 dark:bg-rose-950/20"
                        >
                          {ce.title && (
                            <div className="font-medium text-slate-900 dark:text-slate-50">
                              {localizeTextTokens(cleanTitle(ce.title))}
                            </div>
                          )}
                          <div className="mt-0.5 text-slate-700 dark:text-slate-200">
                            {cleanSummary(ce.summary)}
                          </div>
                          <div className="mt-1 flex flex-wrap gap-2 text-[10.5px] text-slate-400">
                            {ce.source && <span>来源：{ce.source}</span>}
                            {ce.article_id && (
                              <button
                                type="button"
                                className="text-emerald-700 underline dark:text-emerald-400"
                                onClick={() => nav(`/article/${ce.article_id}`)}
                              >
                                原文 #{ce.article_id}
                              </button>
                            )}
                          </div>
                        </div>
                      ))}
                    </div>
                  )}
                </section>

                {/* 关联事件、文章与主张溯源 */}
                <section className="card p-4 space-y-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                    底层证据溯源（事件 · 原文 · 事实主张）
                  </h3>

                  {((detailQ.data?.linked_events?.length ?? 0) > 0 ||
                    (activeSummary.linked_event_ids?.length ?? 0) > 0) && (
                    <div>
                      <div className="mb-1 text-[11px] font-medium text-slate-500">关联事件</div>
                      <div className="flex flex-wrap gap-1.5">
                        {detailQ.data?.linked_events
                          ? detailQ.data.linked_events.map((ev) => (
                              <button
                                key={ev.event_id}
                                type="button"
                                onClick={() => nav(`/events/${ev.event_id}`)}
                                className="btn !py-1 text-xs"
                              >
                                <span>{cleanTitle(ev.title_zh || ev.event_id)}</span>
                                <span className="chip">{eventStatusMeta(ev.event_status).label}</span>
                              </button>
                            ))
                          : activeSummary.linked_event_ids?.map((eid) => (
                              <button
                                key={eid}
                                type="button"
                                onClick={() => nav(`/events/${eid}`)}
                                className="btn !py-1 font-mono text-xs"
                              >
                                {eid}
                              </button>
                            ))}
                      </div>
                    </div>
                  )}

                  {((detailQ.data?.linked_articles?.length ?? 0) > 0 ||
                    (activeSummary.linked_article_ids?.length ?? 0) > 0) && (
                    <div>
                      <div className="mb-1 text-[11px] font-medium text-slate-500">支撑原文</div>
                      <div className="space-y-1.5">
                        {detailQ.data?.linked_articles
                          ? detailQ.data.linked_articles.map((art) => (
                              <div
                                key={art.article_id}
                                className="rounded border border-slate-100 p-2 text-xs dark:border-slate-800"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <button
                                    type="button"
                                    onClick={() => nav(`/article/${art.article_id}`)}
                                    className="font-medium text-left text-emerald-700 hover:underline dark:text-emerald-400"
                                  >
                                    #{art.article_id} · {cleanTitle(art.title_zh || art.title)}
                                  </button>
                                  {art.source_tier && <span className="chip">{art.source_tier}</span>}
                                </div>
                                {art.quote && (
                                  <blockquote className="mt-1 border-l-2 border-emerald-500/40 pl-2 font-serif text-[11px] italic text-slate-600 dark:text-slate-300">
                                    “{art.quote}”
                                  </blockquote>
                                )}
                                <div className="mt-0.5 text-[10px] text-slate-400">
                                  {art.publisher || "—"} ·{" "}
                                  {art.published_at
                                    ? formatRelativeShanghai(art.published_at)
                                    : "日期未载明"}
                                </div>
                              </div>
                            ))
                          : activeSummary.linked_article_ids?.map((aid) => (
                              <button
                                key={aid}
                                type="button"
                                onClick={() => nav(`/article/${aid}`)}
                                className="btn mr-1.5 !py-0.5 font-mono text-xs"
                              >
                                文章 #{aid}
                              </button>
                            ))}
                      </div>
                    </div>
                  )}

                  {(detailQ.data?.linked_claims?.length ?? 0) > 0 && (
                    <div>
                      <div className="mb-1 text-[11px] font-medium text-slate-500">关联主张</div>
                      <div className="space-y-1">
                        {detailQ.data?.linked_claims?.map((c) => (
                          <div key={c.claim_id} className="text-xs text-slate-700 dark:text-slate-200">
                            <span className="chip mr-1.5">{claimStatusMeta(c.status).label}</span>
                            {cleanSummary(c.text)}
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </section>
              </>
            )}
          </div>
        </div>
      )}

      {/* 机会假设定性研判抽屉（严禁出现虚假 TAM / ROI 数字） */}
      <SlideDrawer
        open={hypothesisDrawerOpen}
        onClose={() => setHypothesisDrawerOpen(false)}
        title="机会假设定性推演抽屉"
        subtitle={
          activeSummary
            ? `${cleanTitle(activeSummary.title)} · 仅基于现有证据定性推演，不包含虚构财务预测`
            : undefined
        }
        width="lg"
      >
        {(() => {
          const hyp = (detailQ.data ?? activeSummary)?.hypothesis;
          if (!hyp) {
            return (
              <div className="space-y-3 text-xs">
                <EpistemicCallout kind="hypothesis" title="尚未生成结构化机会假设">
                  点击下方按钮将基于该弱信号的正反证据提炼定性痛点、目标用户、证据缺口与证伪条件（绝不编造市场规模或投资回报率）。
                </EpistemicCallout>
                {activeSummary && (
                  <button
                    type="button"
                    className="btn btn-primary"
                    onClick={() => hypMut.mutate(activeSummary.signal_id)}
                    disabled={hypMut.isPending}
                  >
                    {hypMut.isPending ? "推演中…" : "立即提炼定性机会假设"}
                  </button>
                )}
              </div>
            );
          }
          const blocks: [string, string[]][] = [
            ["核心痛点（Pain Points）", hyp.pain_points || []],
            ["目标用户与受益方（Target Users）", hyp.target_users || []],
            ["现有替代方案（Existing Solutions）", hyp.existing_solutions || []],
            ["关键证据缺口（Evidence Gaps）", hyp.evidence_gaps || []],
            ["执行与落地风险（Risks）", hyp.risks || []],
            ["证伪条件（Falsification Conditions）", hyp.falsification_conditions || []],
            ["后续求证问题（Follow-up Questions）", hyp.followup_questions || []],
          ];
          return (
            <div className="space-y-3">
              <EpistemicCallout kind="hypothesis" title={hyp.title || "结构化假设框架"}>
                以下所有条目指明研究方向与反例边界；任何未获一手验证的判断均属待证假设。
              </EpistemicCallout>
              {blocks.map(([heading, arr]) => (
                <div
                  key={heading}
                  className="rounded-lg border border-slate-200 bg-slate-50/60 p-3 dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="text-xs font-semibold text-slate-800 dark:text-slate-100">
                    {heading}
                  </div>
                  {arr.length === 0 ? (
                    <div className="mt-1 text-xs text-slate-400">暂无记录</div>
                  ) : (
                    <ul className="mt-1.5 list-disc space-y-1 pl-4 text-xs text-slate-600 dark:text-slate-300">
                      {arr.map((item, i) => (
                        <li key={i}>{cleanSummary(item)}</li>
                      ))}
                    </ul>
                  )}
                </div>
              ))}
            </div>
          );
        })()}
      </SlideDrawer>
    </div>
  );
}
