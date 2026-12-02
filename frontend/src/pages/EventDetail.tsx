import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import {
  EventDetail as EvDetail,
  EventOtherClaim,
  ResearchGap,
} from "../types";
import {
  ErrorBanner,
  LoadingSkeleton,
  SlideDrawer,
} from "../components/UIPrimitives";
import {
  EpistemicBadge,
  EpistemicCallout,
  QuoteMatchBadge,
  SourceIndependenceStrip,
  TimeSemanticsBar,
} from "../components/EvidenceBadge";
import { ContentStateChip, SectionTitle } from "../components/ui";
import { MaterialViewBar } from "../components/MaterialViewBar";
import { contentStateOfCard, splitMaterials } from "../lib/materialView";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import {
  CLAIM_KIND_META,
  EVENT_CONTRIBUTION_META,
  EVENT_RELATION_TYPE_META,
  EVENT_REVIEW_STATUS_META,
  TONE_STYLES,
  claimStatusMeta,
  eventStatusMeta,
  eventTypeMeta,
  getEnumMeta,
  localizeTextTokens,
  researchGapStatusMeta,
  researchGapTypeMeta,
  researchModeMeta,
  sourceTierMeta,
} from "../lib/labels";

const RESEARCH_ACTIONS: [string, string, string][] = [
  ["追溯一手原件", "PRIMARY_SOURCE", "STANDARD"],
  ["定向补全缺口", "GAP_FILL", "STANDARD"],
  ["寻找独立印证", "INDEPENDENT", "STANDARD"],
  ["追踪最新进展", "FOLLOWUP", "QUICK"],
  ["反向证伪检索", "COUNTER_EVIDENCE", "STANDARD"],
  ["深度全局溯源", "GAP_FILL", "DEEP"],
];

const SECTIONS = [
  ["overview", "事件概览"],
  ["facts", "已确认事实与引语"],
  ["changes", "实质变化"],
  ["timeline", "五维时间线"],
  ["sources", "独立信源矩阵"],
  ["disputes", "争议与待核实"],
  ["impact", "实际与潜在影响"],
  ["watch", "后续节点"],
  ["evidence", "原始材料清单"],
] as const;

function formatMissingTokens(missing: unknown): string | null {
  if (!missing) return null;
  if (Array.isArray(missing)) {
    const items = missing
      .map((x) => localizeTextTokens(String(x || "").trim()))
      .filter(Boolean);
    return items.length > 0 ? items.join("、") : null;
  }
  const s = localizeTextTokens(String(missing).trim());
  return s || null;
}

function parseResolutionDetail(raw: unknown): string | null {
  if (!raw) return null;
  if (typeof raw === "string") {
    const trimmed = raw.trim();
    if (!trimmed) return null;
    try {
      const parsed = JSON.parse(trimmed);
      if (parsed && typeof parsed === "object") {
        const missingText = formatMissingTokens(parsed.still_missing);
        const basisRaw = parsed.basis || parsed.summary || parsed.note || "";
        const basisText = basisRaw ? localizeTextTokens(String(basisRaw)) : null;
        const parts = [
          basisText,
          parsed.quote ? `原文引语：「${parsed.quote}」` : null,
          missingText ? `尚余缺口：${missingText}` : null,
        ].filter(Boolean);
        return parts.length > 0 ? parts.join(" · ") : localizeTextTokens(trimmed);
      }
    } catch {
      return localizeTextTokens(trimmed);
    }
    return localizeTextTokens(trimmed);
  }
  if (typeof raw === "object") {
    const obj = raw as Record<string, unknown>;
    const missingText = formatMissingTokens(obj.still_missing);
    const basisRaw = obj.basis || obj.summary || obj.note || "";
    const basisText = basisRaw ? localizeTextTokens(String(basisRaw)) : null;
    const parts = [
      basisText,
      obj.quote ? `原文引语：「${obj.quote}」` : null,
      missingText ? `尚余缺口：${missingText}` : null,
    ].filter(Boolean);
    return parts.length > 0 ? parts.join(" · ") : null;
  }
  return localizeTextTokens(String(raw));
}

export default function EventDetail() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();

  const [previewArticleId, setPreviewArticleId] = useState<number | null>(null);
  const [showAllMaterials, setShowAllMaterials] = useState(false);
  const [editTitle, setEditTitle] = useState("");
  const [mergeWith, setMergeWith] = useState("");
  const [note, setNote] = useState("");
  const [selArticles, setSelArticles] = useState<number[]>([]);
  const [researchTask, setResearchTask] = useState<any>(null);
  const [analyzed, setAnalyzed] = useState<any>(null);
  const [actionMsg, setActionMsg] = useState<string | null>(null);
  const [activeAnchor, setActiveAnchor] = useState<string>("overview");
  const [showAllFacts, setShowAllFacts] = useState(false);

  const ev = useQuery<EvDetail>({
    queryKey: ["event", id],
    queryFn: () => api.event(id, true),
    enabled: !!id,
  });
  const gaps = useQuery({
    queryKey: ["event-gaps", id],
    queryFn: () => api.eventGaps(id),
    enabled: !!id,
  });
  const rgaps = useQuery({
    queryKey: ["research-gaps", id],
    queryFn: () => api.researchGaps({ event_id: id }),
    enabled: !!id,
  });

  const d = ev.data;
  const otherClaims: EventOtherClaim[] =
    ((d as unknown as { other_claims?: EventOtherClaim[] } | undefined)?.other_claims) || [];
  const researchGapItems = (rgaps.data?.items || []) as ResearchGap[];
  const openResearchGaps = researchGapItems.filter((g) =>
    ["OPEN", "SEARCHING", "PARTIALLY_RESOLVED"].includes(g.status),
  );

  useEffect(() => {
    if (d) {
      setEditTitle(cleanTitle(d.title_zh, ""));
      setNote(d.user?.note || "");
      setActiveAnchor("overview");
      setShowAllFacts(false);
    }
  }, [d?.event_id, d]);

  const dedupedFacts = useMemo(() => {
    const rawFacts = d?.facts ?? [];
    const byKey = new Map<string, (typeof rawFacts)[number]>();
    for (const item of rawFacts) {
      const normKey = cleanSummary(item.text)
        .replace(/[\s,，。；;：:·\-—]+/g, "")
        .toLowerCase();
      if (!normKey) continue;
      const existing = byKey.get(normKey);
      if (!existing) {
        byKey.set(normKey, {
          ...item,
          support_article_ids: Array.from(new Set(item.support_article_ids)),
          contradict_article_ids: Array.from(new Set(item.contradict_article_ids)),
        });
      } else {
        const mergedSupport = Array.from(
          new Set([...existing.support_article_ids, ...item.support_article_ids]),
        );
        const mergedContradict = Array.from(
          new Set([...existing.contradict_article_ids, ...item.contradict_article_ids]),
        );
        const preferNew =
          Boolean(item.quote_verified) && !existing.quote_verified;
        byKey.set(normKey, {
          ...(preferNew ? item : existing),
          support_article_ids: mergedSupport,
          contradict_article_ids: mergedContradict,
          independent_support_count: Math.max(
            existing.independent_support_count ?? 1,
            item.independent_support_count ?? 1,
          ),
        });
      }
    }
    return Array.from(byKey.values());
  }, [d?.facts]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["event", id] });
    qc.invalidateQueries({ queryKey: ["events"] });
    qc.invalidateQueries({ queryKey: ["events-stats"] });
  };

  const mClaims = useMutation({ mutationFn: () => api.eventClaims(id), onSuccess: refresh });
  const mDigest = useMutation({ mutationFn: () => api.eventDigest(id), onSuccess: refresh });
  const mWatch = useMutation({
    mutationFn: (v: boolean) => api.eventWatch(id, "MATERIAL", v),
    onSuccess: refresh,
  });
  const mStar = useMutation({ mutationFn: (v: boolean) => api.eventStar(id, v), onSuccess: refresh });
  const mSaveTitle = useMutation({
    mutationFn: () => api.eventPatch(id, { title_zh: editTitle, lock: true }),
    onSuccess: () => {
      setActionMsg("已保存标题并人工锁定（自动重聚类将不再覆盖）");
      refresh();
    },
  });
  const mNote = useMutation({
    mutationFn: () => api.eventNote(id, note),
    onSuccess: () => {
      setActionMsg("个人研判笔记已保存");
      refresh();
    },
  });
  const mMerge = useMutation({
    mutationFn: () =>
      api.eventMerge(
        id,
        mergeWith
          .split(/[\s,]+/)
          .map((s) => s.trim())
          .filter(Boolean),
      ),
    onSuccess: () => {
      setMergeWith("");
      setActionMsg("已合并指定事件");
      refresh();
    },
  });
  const mSplit = useMutation({
    mutationFn: () => api.eventSplit(id, selArticles),
    onSuccess: (r: any) => {
      setSelArticles([]);
      setActionMsg(`已拆分为新事件 ${r.new_event_id ?? ""}`);
      refresh();
    },
  });
  const mRemove = useMutation({
    mutationFn: (aid: number) => api.eventRemoveArticle(id, aid),
    onSuccess: refresh,
  });
  const mUndo = useMutation({
    mutationFn: () => api.eventUndo(id),
    onSuccess: () => {
      setActionMsg("已撤销上一次人工操作");
      refresh();
    },
  });
  const mExport = useMutation({
    mutationFn: () => api.eventExportOne(id),
    onSuccess: (r: any) => {
      setActionMsg(r?.path ? `已导出至 Obsidian：${r.path}` : "已导出 Obsidian Markdown 档案");
    },
  });

  const mResearch = useMutation({
    mutationFn: (p: { task_type: string; mode: string; gap_id?: string; question?: string }) =>
      api.createResearchTask({
        task_type: p.task_type,
        mode: p.mode,
        event_id: id,
        gap_id: p.gap_id ?? null,
        question: p.question ?? null,
        run: false,
      }),
    onSuccess: (r) => {
      setResearchTask(r);
      qc.invalidateQueries({ queryKey: ["research-overview"] });
      qc.invalidateQueries({ queryKey: ["research-gaps", id] });
    },
  });
  const mAnalyzeGaps = useMutation({
    mutationFn: () => api.analyzeEventGaps(id),
    onSuccess: (r) => {
      setAnalyzed(r);
      qc.invalidateQueries({ queryKey: ["research-gaps", id] });
      qc.invalidateQueries({ queryKey: ["research-overview"] });
    },
  });

  if (ev.isLoading) {
    return (
      <div className="mx-auto max-w-[1440px] p-4">
        <LoadingSkeleton variant="detail" />
      </div>
    );
  }
  if (ev.error) {
    return (
      <div className="mx-auto max-w-[1440px] p-4">
        <ErrorBanner error={ev.error} onRetry={() => ev.refetch()} />
      </div>
    );
  }
  if (!d) return <div className="p-6 text-sm text-slate-500">事件档案不存在。</div>;

  const statusMeta = eventStatusMeta(d.event_status);
  const typeMeta = eventTypeMeta(d.event_type);
  const reviewMeta = getEnumMeta(EVENT_REVIEW_STATUS_META, d.review_status, "自动聚类");
  const previewArticle =
    previewArticleId !== null
      ? d.articles.find((a) => a.article_id === previewArticleId) ?? null
      : null;
  // v0.6.2：原始材料清单默认只显示可读一手材料（未来 / 无正文 / 纯索引隐藏）
  const materialSplit = splitMaterials(d.articles, showAllMaterials);
  const materialRows = materialSplit.visible;

  return (
    <div className="mx-auto max-w-[1480px] p-3 lg:p-4">
      <div className="grid grid-cols-12 items-start gap-3">
        {/* 左栏（2 列）：档案目录 + 干预操作（永不折行挤压） */}
        <aside className="col-span-12 space-y-2.5 lg:col-span-2 lg:sticky lg:top-3">
          <div className="card p-2.5">
            <button
              type="button"
              className="btn btn-ghost w-full justify-start !px-2 !py-1 text-xs mb-1.5"
              onClick={() => nav("/events")}
            >
              ← 返回事件中心
            </button>
            <div className="px-2 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              档案目录
            </div>
            <nav className="space-y-0.5">
              {SECTIONS.map(([anchor, label]) => {
                const isActive = activeAnchor === anchor;
                return (
                  <a
                    key={anchor}
                    href={`#${anchor}`}
                    onClick={(e) => {
                      e.preventDefault();
                      setActiveAnchor(anchor);
                      document.getElementById(anchor)?.scrollIntoView({ behavior: "smooth", block: "start" });
                    }}
                    className={clsx(
                      "block rounded px-2 py-1 text-xs transition-colors",
                      isActive
                        ? "bg-emerald-500/10 font-medium text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-slate-800 dark:hover:text-slate-50",
                    )}
                  >
                    {label}
                  </a>
                );
              })}
            </nav>
          </div>

          <div className="card space-y-1.5 p-2.5">
            <div className="px-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              档案治理与导出
            </div>
            <button
              type="button"
              className={clsx("btn w-full justify-start !py-1 text-xs", d.user.following && "btn-on")}
              onClick={() => mWatch.mutate(!d.user.following)}
            >
              {d.user.following ? "★ 已关注进展" : "☆ 关注事件"}
            </button>
            <button
              type="button"
              className={clsx("btn w-full justify-start !py-1 text-xs", d.user.starred && "btn-on")}
              onClick={() => mStar.mutate(!d.user.starred)}
            >
              {d.user.starred ? "★ 已收藏档案" : "☆ 收藏档案"}
            </button>
            <button
              type="button"
              className="btn w-full justify-start !py-1 text-xs"
              onClick={() => mClaims.mutate()}
              disabled={mClaims.isPending}
            >
              {mClaims.isPending ? "核验提取中…" : "提取/更新事实主张"}
            </button>
            <button
              type="button"
              className="btn w-full justify-start !py-1 text-xs"
              onClick={() => mDigest.mutate()}
              disabled={mDigest.isPending}
            >
              {mDigest.isPending ? "归纳中…" : "AI 刷新档案摘要"}
            </button>
            <button
              type="button"
              className="btn btn-primary w-full justify-start !py-1 text-xs"
              onClick={() => mExport.mutate()}
              disabled={mExport.isPending}
            >
              {mExport.isPending ? "导出中…" : "导出 Obsidian MD"}
            </button>
            <button
              type="button"
              className="btn btn-ghost w-full justify-start !py-1 text-xs"
              onClick={() => mUndo.mutate()}
            >
              撤销上次人工操作
            </button>
            {d.locked_by_user && (
              <div className="rounded border border-indigo-500/30 bg-indigo-500/10 px-2 py-1.5 text-[11px] leading-snug text-indigo-700 dark:text-indigo-300">
                已人工锁定：自动重聚类不会覆盖标题与归属。
              </div>
            )}
            {actionMsg && (
              <div className="rounded border border-emerald-500/30 bg-emerald-500/10 px-2 py-1.5 text-[11px] leading-snug text-emerald-700 dark:text-emerald-300 break-words">
                {actionMsg}
              </div>
            )}
          </div>
        </aside>

        {/* 中栏（6 列）：核心情报档案 */}
        <div className="col-span-12 space-y-3 lg:col-span-6">
          {/* ① 概览头部 + 四维证据独立性 + 五维时间 */}
          <section className="card p-4" id="overview">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className={clsx("chip", TONE_STYLES[statusMeta.tone].badge)}>
                    {statusMeta.label}
                  </span>
                  <span className={clsx("chip", TONE_STYLES[typeMeta.tone].badge)}>
                    {typeMeta.label}
                  </span>
                  {d.primary_domain && <span className="chip">{d.primary_domain}</span>}
                  <span className={clsx("chip", TONE_STYLES[reviewMeta.tone].badge)}>
                    {reviewMeta.label}
                  </span>
                  <span className="font-mono text-[10px] text-slate-400">{d.event_id}</span>
                </div>
                <h1 className="mt-2 text-lg font-semibold leading-snug text-slate-900 dark:text-slate-50">
                  {cleanTitle(d.title_zh)}
                </h1>
                {d.title_original && d.title_original !== d.title_zh && (
                  <div className="mt-0.5 font-serif text-xs text-slate-500 dark:text-slate-400">
                    {cleanTitle(d.title_original)}
                  </div>
                )}
              </div>

              <div className="shrink-0 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-right dark:border-slate-800 dark:bg-slate-950">
                <div className={clsx("font-mono text-xl font-semibold leading-none text-slate-900 dark:text-slate-50", TABULAR_NUM_CLASS)}>
                  {d.global_importance != null ? Math.round(d.global_importance) : "—"}
                </div>
                <div className="mt-1 text-[10px] text-slate-400">
                  全局重要度 {d.significance_level || ""}
                </div>
              </div>
            </div>

            {d.summary && cleanSummary(d.summary) !== cleanTitle(d.title_zh) && (
              <p className="mt-2.5 text-[13px] leading-relaxed text-slate-600 dark:text-slate-300">
                {cleanSummary(d.summary)}
              </p>
            )}

            <div className="mt-3">
              <SourceIndependenceStrip
                variant="detailed"
                articleCount={d.article_count}
                primaryMaterialCount={d.primary_material_count}
                dedupedMaterialCount={d.deduped_material_count}
                analysisMaterialCount={d.analysis_material_count}
                unknownRoleMaterialCount={d.unknown_role_material_count}
                independentSourceCount={d.independent_source_count}
                independentOrganizationCount={d.independent_organization_count}
                verifiedEvidenceCount={d.verified_evidence_count}
              />
            </div>

            <div className="mt-3">
              <TimeSemanticsBar
                variant="full"
                occurred_at={d.occurred_at}
                occurred_end_at={d.occurred_end_at}
                occurred_precision={d.occurred_precision}
                published_at={d.first_reported_at}
                published_precision={d.first_reported_at ? "DAY" : "UNKNOWN"}
                last_material_update_at={d.last_material_update_at}
                updated_at={d.last_updated_at}
                first_discovered_at={d.first_discovered_at ?? d.first_reported_at}
              />
            </div>

            {d.overview.entities.length > 0 && (
              <div className="mt-3 flex flex-wrap gap-1.5">
                {d.overview.entities.map((e) => (
                  <span key={`${e.name}-${e.role ?? ""}`} className="chip">
                    {e.name}
                    {e.role ? ` · ${e.role}` : ""}
                  </span>
                ))}
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-slate-800">
              <input
                className="input !py-1 text-xs flex-1 min-w-[200px]"
                value={editTitle}
                onChange={(e) => setEditTitle(e.target.value)}
                placeholder="手动校准事件标题（保存即锁定）"
              />
              <button
                type="button"
                className="btn !py-1 text-xs"
                onClick={() => mSaveTitle.mutate()}
                disabled={mSaveTitle.isPending}
              >
                {mSaveTitle.isPending ? "保存中…" : "保存并锁定标题"}
              </button>
            </div>
          </section>

          {/* ② 结构化事实主张与原文引语核验器 */}
          <section className="card p-4" id="facts">
            <SectionTitle
              extra={
                <span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                  {dedupedFacts.length} 条独立主张
                  {d.facts.length > dedupedFacts.length
                    ? `（已折叠 ${d.facts.length - dedupedFacts.length} 条重复表述）`
                    : ""}
                </span>
              }
            >
              已确认事实与原文引语核验
            </SectionTitle>

            {dedupedFacts.length === 0 ? (
              <div className="rounded-lg border border-dashed border-slate-200 px-3 py-4 text-xs text-slate-500 dark:border-slate-800 dark:text-slate-400">
                暂未提取带核实引语的事实主张。点击左侧「提取/更新事实主张」或发起「追溯一手原件」研究任务。
              </div>
            ) : (
              <div className="space-y-2.5">
                {(showAllFacts ? dedupedFacts : dedupedFacts.slice(0, 10)).map((f) => {
                  const kindMeta = getEnumMeta(CLAIM_KIND_META, f.kind, "客观事实");
                  const quoteText = f.snippet || f.raw_quote;
                  return (
                    <div
                      key={f.claim_id}
                      className="rounded-lg border border-slate-200/80 bg-slate-50/50 p-3 dark:border-slate-800 dark:bg-slate-950/50"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <EpistemicBadge
                            status={f.status}
                            quoteVerified={f.quote_verified}
                            independentSourceCount={f.independent_support_count}
                            contradictCount={f.contradict_article_ids.length}
                          />
                          {(f.quote_match_kind || f.quote_verified !== undefined) && (
                            <QuoteMatchBadge
                              matchKind={f.quote_match_kind}
                              quoteVerified={f.quote_verified}
                              charStart={f.char_start}
                              charEnd={f.char_end}
                            />
                          )}
                          <span className={clsx("chip", TONE_STYLES[kindMeta.tone].badge)}>
                            {kindMeta.label}
                          </span>
                        </div>
                        <span className={clsx("font-mono text-[11px] text-slate-500", TABULAR_NUM_CLASS)}>
                          独立支持源 {f.independent_support_count}
                        </span>
                      </div>

                      <div className="mt-1.5 text-[13px] font-medium leading-relaxed text-slate-900 dark:text-slate-100">
                        {cleanSummary(f.text)}
                      </div>

                      {quoteText && (
                        <blockquote className="mt-2 rounded-r border-l-[3px] border-l-emerald-500 bg-emerald-50/45 px-2.5 py-1.5 font-serif text-xs italic text-slate-700 dark:bg-emerald-950/20 dark:text-slate-200">
                          “{quoteText}”
                        </blockquote>
                      )}

                      <div className="mt-2 flex flex-wrap items-center gap-2 text-[11px] text-slate-500 dark:text-slate-400">
                        <span>陈述方：{f.claimant || "未指定主体"}</span>
                        {f.support_article_ids.length > 0 && (
                          <span className="flex flex-wrap items-center gap-1">
                            <span>证据原文：</span>
                            {f.support_article_ids.map((aid) => (
                              <button
                                key={aid}
                                type="button"
                                className="rounded border border-emerald-500/30 bg-emerald-500/10 px-1.5 py-[1px] font-mono text-[10px] text-emerald-700 hover:bg-emerald-500/20 dark:text-emerald-300"
                                onClick={() => setPreviewArticleId(aid)}
                              >
                                #{aid} 预览
                              </button>
                            ))}
                          </span>
                        )}
                        {f.contradict_article_ids.length > 0 && (
                          <span className="text-rose-600 dark:text-rose-400">
                            反驳来源：
                            {f.contradict_article_ids.map((aid) => (
                              <button
                                key={aid}
                                type="button"
                                className="ml-1 underline decoration-dotted font-mono"
                                onClick={() => setPreviewArticleId(aid)}
                              >
                                #{aid}
                              </button>
                            ))}
                          </span>
                        )}
                      </div>
                    </div>
                  );
                })}
                {dedupedFacts.length > 10 && (
                  <button
                    type="button"
                    onClick={() => setShowAllFacts((v) => !v)}
                    className="btn w-full justify-center !py-1.5 text-xs text-slate-600 dark:text-slate-300"
                  >
                    {showAllFacts
                      ? "收起部分事实主张 ▲"
                      : `展开其余 ${dedupedFacts.length - 10} 条已确认事实 ▼`}
                  </button>
                )}
              </div>
            )}
          </section>

          {/* ③ 最新实质变化 */}
          <section className="card p-4" id="changes">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">已剔除同源转载</span>}>
              最新实质变化
            </SectionTitle>
            {d.latest_changes.length === 0 ? (
              <div className="text-xs text-slate-400">暂无实质进展记录。</div>
            ) : (
              <div className="space-y-2">
                {d.latest_changes.map((c) => {
                  const cm = getEnumMeta(EVENT_CONTRIBUTION_META, c.type, "实质进展");
                  return (
                    <div key={c.id} className="flex items-start justify-between gap-2 text-xs">
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={clsx("font-mono text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                            {c.at ? formatPrecisionDate(c.at, "DAY") : "日期未载明"}
                          </span>
                          <span className={clsx("chip", TONE_STYLES[cm.tone].badge)}>{cm.label}</span>
                          {c.is_backfill && (
                            <span className={clsx("chip", TONE_STYLES.slate.badge)}>历史补采</span>
                          )}
                        </div>
                        <div className="mt-0.5 text-slate-800 dark:text-slate-100">
                          {cleanTitle(c.title)}
                        </div>
                      </div>
                      {c.article_id && (
                        <button
                          type="button"
                          className="shrink-0 text-[11px] text-emerald-700 hover:underline dark:text-emerald-400"
                          onClick={() => setPreviewArticleId(c.article_id!)}
                        >
                          原文 #{c.article_id}
                        </button>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* ④ 五维时间线 */}
          <section className="card p-4" id="timeline">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">发生 / 报道 / 进展严格分离</span>}>
              事件时间线（UTC+8）
            </SectionTitle>
            {d.timeline.length === 0 ? (
              <div className="text-xs text-slate-400">暂无明确时间节点。</div>
            ) : (
              <div className="space-y-2 border-l border-slate-200 pl-3 dark:border-slate-800">
                {d.timeline.map((t, i) => {
                  const isOcc = t.kind === "OCCURRED";
                  const isUpd = t.kind === "UPDATE";
                  const labelMeta = isUpd
                    ? getEnumMeta(EVENT_CONTRIBUTION_META, t.label, t.label || "进展")
                    : null;
                  return (
                    <div key={i} className="relative text-xs">
                      <span
                        className={clsx(
                          "absolute -left-[16.5px] top-1.5 h-2 w-2 rounded-full border border-white dark:border-slate-900",
                          isOcc
                            ? "bg-emerald-500"
                            : isUpd
                              ? "bg-sky-500"
                              : "bg-slate-400",
                        )}
                      />
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={clsx("font-mono text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                          {formatPrecisionDate(t.at, t.precision || "EXACT")}
                        </span>
                        <span
                          className={clsx(
                            "chip",
                            isOcc
                              ? TONE_STYLES.emerald.badge
                              : isUpd && labelMeta
                                ? TONE_STYLES[labelMeta.tone].badge
                                : TONE_STYLES.slate.badge,
                          )}
                        >
                          {isOcc ? "现实发生" : isUpd ? labelMeta?.label : t.label || "报道"}
                        </span>
                        {t.is_backfill && <span className="chip">历史补采</span>}
                        {t.source && <span className="text-[11px] text-slate-400">{t.source}</span>}
                      </div>
                      <div className="mt-0.5 leading-snug text-slate-800 dark:text-slate-100">
                        {cleanTitle(t.title)}
                        {t.article_id && (
                          <button
                            type="button"
                            className="ml-2 text-[11px] text-emerald-700 underline decoration-dotted dark:text-emerald-400"
                            onClick={() => setPreviewArticleId(t.article_id!)}
                          >
                            查看引文
                          </button>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </section>

          {/* ⑤ 来源矩阵 + ⑥ 争议 + ⑦ 影响 + ⑧ 后续 */}
          <section className="card p-4" id="sources">
            <SectionTitle>独立发布机构与贡献</SectionTitle>
            <div className="space-y-1.5">
              {d.sources.map((s) => (
                <div
                  key={s.publisher}
                  className="flex items-center justify-between gap-2 text-xs border-b border-slate-100 pb-1.5 last:border-0 dark:border-slate-800"
                >
                  <div className="min-w-0">
                    <span className="font-medium text-slate-800 dark:text-slate-100">
                      {cleanTitle(s.publisher)}
                    </span>
                    <span className="ml-2 text-[11px] text-slate-400">
                      {Array.from(new Set(s.roles)).join("、")}
                    </span>
                  </div>
                  <span className={clsx("font-mono text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                    {s.articles.length} 篇
                  </span>
                </div>
              ))}
            </div>
          </section>

          <section className="card p-4" id="disputes">
            <SectionTitle>争议、冲突与证据不足项</SectionTitle>
            {d.disputes.length === 0 ? (
              <div className="text-xs text-slate-400">暂未检出多源矛盾或冲突主张。</div>
            ) : (
              <div className="space-y-2">
                {d.disputes.map((x) => {
                  const cm = claimStatusMeta(x.status);
                  return (
                    <EpistemicCallout
                      key={x.claim_id}
                      kind="conflict"
                      title={cm.label}
                      badgeExtra={
                        <span className="text-[11px] text-slate-400 font-mono">
                          支持 {x.support.length} · 反驳 {x.contradict.length}
                        </span>
                      }
                    >
                      <div>{cleanSummary(x.text)}</div>
                      {x.note && <div className="mt-1 text-xs opacity-80">说明：{x.note}</div>}
                    </EpistemicCallout>
                  );
                })}
              </div>
            )}
          </section>

          <section className="card p-4 space-y-3" id="impact">
            <SectionTitle>影响分析（实证 vs 推断严格分层）</SectionTitle>
            <div>
              <div className="mb-1 text-[11px] font-semibold text-emerald-700 dark:text-emerald-300">
                已证实实际影响
              </div>
              {d.impact.actual.length === 0 ? (
                <div className="text-xs text-slate-400">暂无已获一手证实的实际影响。</div>
              ) : (
                <ul className="list-disc space-y-1 pl-4 text-xs text-slate-700 dark:text-slate-200">
                  {d.impact.actual.map((x, i) => (
                    <li key={i}>{cleanSummary(x.text)}</li>
                  ))}
                </ul>
              )}
            </div>
            <div>
              <EpistemicCallout kind="ai_synthesis" title="潜在影响与计划推断（非已发生事实）">
                {d.impact.potential.length === 0 ? (
                  <span className="text-xs text-slate-400">暂无待推断条目。</span>
                ) : (
                  <ul className="list-disc space-y-1 pl-4 text-xs">
                    {d.impact.potential.map((x, i) => (
                      <li key={i}>
                        {cleanSummary(x.text)}{" "}
                        <span className="text-[10px] text-slate-400">
                          （{getEnumMeta(CLAIM_KIND_META, x.kind, x.kind).label}）
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
              </EpistemicCallout>
            </div>
          </section>

          <section className="card p-4" id="watch">
            <SectionTitle>后续观察节点</SectionTitle>
            {d.watch_next.length === 0 ? (
              <div className="text-xs text-slate-400">暂无已披露的后续时间节点。</div>
            ) : (
              <ul className="space-y-1.5 text-xs text-slate-700 dark:text-slate-200">
                {d.watch_next.map((x, i) => (
                  <li key={i} className="flex items-start gap-2">
                    <span className="chip shrink-0">
                      {getEnumMeta(CLAIM_KIND_META, x.kind, "计划节点").label}
                    </span>
                    <span>{cleanSummary(x.text)}</span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        {/* 右栏（4 列）：信息缺口定向补证 + 主动研究 + 原始材料 + 笔记 */}
        <aside className="col-span-12 space-y-3 lg:col-span-4">
          {/* 信息缺口与 1-Click 定向补证 */}
          <section className="card p-3.5" id="integrity">
            <SectionTitle
              extra={
                <button
                  type="button"
                  className="btn !py-0.5 !px-2 text-[11px]"
                  onClick={() => mAnalyzeGaps.mutate()}
                  disabled={mAnalyzeGaps.isPending}
                >
                  {mAnalyzeGaps.isPending ? "扫描中…" : "扫描证据缺口"}
                </button>
              }
            >
              信息缺口与补证面板（{researchGapItems.length}）
            </SectionTitle>

            {researchGapItems.length === 0 ? (
              <div className="text-xs text-slate-400">
                暂未登记信息缺口。点击右上「扫描证据缺口」基于档案完整性自动识别缺失一手原件或独立验证。
              </div>
            ) : (
              <div className="space-y-2">
                {researchGapItems.map((g) => {
                  const gt = researchGapTypeMeta(g.gap_type);
                  const gs = researchGapStatusMeta(g.status);
                  const resDetail = parseResolutionDetail(g.resolution_detail);
                  const isClosed = g.status === "RESOLVED";
                  return (
                    <div
                      key={g.gap_id}
                      className="rounded-lg border border-slate-200/80 bg-slate-50/50 p-2.5 dark:border-slate-800 dark:bg-slate-950/50"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <div className="flex flex-wrap items-center gap-1">
                          <span className={clsx("chip", TONE_STYLES[gs.tone].badge)}>
                            {gs.label}
                          </span>
                          <span className={clsx("chip", TONE_STYLES[gt.tone].badge)}>
                            {gt.label}
                          </span>
                          <span className="font-mono text-[10px] text-slate-400">{g.gap_id}</span>
                        </div>
                        {!isClosed && (
                          <button
                            type="button"
                            className="btn btn-primary !py-0.5 !px-2 text-[10px]"
                            disabled={mResearch.isPending}
                            onClick={() =>
                              mResearch.mutate({
                                task_type: "GAP_FILL",
                                mode: "STANDARD",
                                gap_id: g.gap_id,
                                question: g.description,
                              })
                            }
                          >
                            定向补证研究
                          </button>
                        )}
                      </div>
                      <div className="mt-1.5 text-xs leading-snug text-slate-800 dark:text-slate-100">
                        {localizeTextTokens(cleanSummary(g.description))}
                      </div>
                      {resDetail && (
                        <div className="mt-1.5 rounded border border-emerald-500/25 bg-emerald-500/[0.06] px-2 py-1 text-[11px] leading-snug text-emerald-800 dark:text-emerald-200">
                          核实明细：{resDetail}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}

            {otherClaims.length > 0 && (
              <div className="mt-3 border-t border-slate-100 pt-2.5 dark:border-slate-800">
                <div className="mb-1 text-[11px] font-medium text-slate-500">
                  单源或未完全核实主张（{otherClaims.length}）
                </div>
                <div className="space-y-1">
                  {otherClaims.slice(0, 4).map((c) => (
                    <div key={c.claim_id} className="text-[11px] leading-snug text-slate-500 dark:text-slate-400">
                      · {cleanSummary(c.text, 120)}（{claimStatusMeta(c.status).label}）
                    </div>
                  ))}
                </div>
              </div>
            )}

            {analyzed && (
              <div className="mt-2 text-[11px] text-emerald-700 dark:text-emerald-300">
                扫描完成：检出 {analyzed.detected ?? 0} · 新增 {analyzed.created ?? 0} · 更新{" "}
                {analyzed.updated ?? 0}
              </div>
            )}
          </section>

          {/* 一键发起各类主动研究 */}
          <section className="card p-3.5" id="active-research">
            <SectionTitle>主动研究入口（有界检索立项）</SectionTitle>
            <div className="grid grid-cols-2 gap-1.5">
              {RESEARCH_ACTIONS.map(([label, taskType, m]) => (
                <button
                  key={label}
                  type="button"
                  className="btn !justify-start !py-1.5 text-[11px]"
                  onClick={() => mResearch.mutate({ task_type: taskType, mode: m })}
                  disabled={mResearch.isPending}
                >
                  <span className="truncate">{label}</span>
                  <span className="ml-auto text-[10px] text-slate-400">
                    {researchModeMeta(m).label}
                  </span>
                </button>
              ))}
            </div>
            {mResearch.error && <ErrorBanner compact error={mResearch.error} className="mt-2" />}
            {researchTask && (
              <div className="mt-2 rounded-lg border border-emerald-500/40 bg-emerald-500/10 p-2.5 text-xs">
                <div className="font-medium text-emerald-800 dark:text-emerald-200">
                  已立项任务 <span className="font-mono">{researchTask.task_id}</span>
                  {researchTask.gaps_detected != null && ` · 关联缺口 ${researchTask.gaps_detected} 个`}
                </div>
                <button
                  type="button"
                  className="mt-1 text-xs font-medium text-emerald-700 underline dark:text-emerald-300"
                  onClick={() => nav(`/research/task/${researchTask.task_id}`)}
                >
                  打开研究任务执行与审计 →
                </button>
              </div>
            )}
            {gaps.data && (gaps.data.evidence_gaps || []).length > 0 && (
              <div className="mt-2.5 border-t border-slate-100 pt-2 text-[11px] text-slate-500 dark:border-slate-800">
                <div className="font-medium mb-1">档案缺口线索：</div>
                {(gaps.data.evidence_gaps || []).slice(0, 3).map((g: string, i: number) => (
                  <div key={i}>· {g}</div>
                ))}
              </div>
            )}
          </section>

          {/* 原始材料清单与拆分/合并 */}
          <section className="card p-3.5" id="evidence">
            <SectionTitle extra={<span className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>{materialRows.length} / {d.articles.length} 篇</span>}>
              原始材料清单
            </SectionTitle>
            <div className="mb-2">
              <MaterialViewBar
                total={d.articles.length}
                hiddenCount={materialSplit.hiddenCount}
                counts={materialSplit.counts}
                showAll={showAllMaterials}
                onChange={setShowAllMaterials}
                compact
              />
            </div>
            <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
              {materialRows.map((a) => {
                const relMeta = getEnumMeta(EVENT_RELATION_TYPE_META, a.relation_type, a.relation_label);
                const contribMeta = a.contribution_type
                  ? getEnumMeta(EVENT_CONTRIBUTION_META, a.contribution_type, a.contribution_type)
                  : null;
                const tierMeta = a.source_tier ? sourceTierMeta(a.source_tier) : null;
                return (
                  <div
                    key={a.article_id}
                    className="rounded-md border border-slate-100 p-2 text-xs dark:border-slate-800"
                  >
                    <div className="flex flex-wrap items-center gap-1">
                      <span className="font-mono text-[10px] text-slate-400">#{a.article_id}</span>
                      {a.source_tier && (
                        <span className={clsx("chip", tierMeta && TONE_STYLES[tierMeta.tone].badge)}>
                          {a.source_tier}
                        </span>
                      )}
                      <span className={clsx("chip", TONE_STYLES[relMeta.tone].badge)}>
                        {relMeta.label}
                      </span>
                      {contribMeta && (
                        <span className={clsx("chip", TONE_STYLES[contribMeta.tone].badge)}>
                          {contribMeta.label}
                        </span>
                      )}
                      {a.time_state === "BACKFILL" && (
                        <span className="chip">历史补采</span>
                      )}
                      <span className="chip" title={a.material_role_basis}>{a.material_role_label || "角色待核验"}</span>
                      <ContentStateChip state={contentStateOfCard(a)} />
                    </div>
                    <div className="mt-1 font-medium leading-snug text-slate-800 dark:text-slate-100">
                      {cleanTitle(a.title_zh || a.title)}
                    </div>
                    <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400">
                      <span className={TABULAR_NUM_CLASS}>
                        {a.published_at ? formatPrecisionDate(a.published_at, "DAY") : "日期未载明"} ·{" "}
                        {a.publisher || "未知机构"}
                      </span>
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          className="text-emerald-700 hover:underline dark:text-emerald-400"
                          onClick={() => setPreviewArticleId(a.article_id)}
                        >
                          抽屉预览
                        </button>
                        <button
                          type="button"
                          className="text-rose-600 hover:underline dark:text-rose-400"
                          onClick={() => mRemove.mutate(a.article_id)}
                        >
                          移除
                        </button>
                        <label className="inline-flex items-center gap-1 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={selArticles.includes(a.article_id)}
                            onChange={(e) =>
                              setSelArticles((p) =>
                                e.target.checked
                                  ? [...p, a.article_id]
                                  : p.filter((x) => x !== a.article_id),
                              )
                            }
                          />
                          <span>拆分</span>
                        </label>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>

            {selArticles.length > 0 && (
              <button
                type="button"
                className="btn btn-primary mt-2 w-full text-xs"
                onClick={() => mSplit.mutate()}
                disabled={mSplit.isPending}
              >
                把选中的 {selArticles.length} 篇拆为新事件
              </button>
            )}

            <div className="mt-2.5 flex items-center gap-1.5 border-t border-slate-100 pt-2.5 dark:border-slate-800">
              <input
                className="input !py-1 text-xs flex-1"
                placeholder="并入源事件 ID（EV…）"
                value={mergeWith}
                onChange={(e) => setMergeWith(e.target.value)}
              />
              <button
                type="button"
                className="btn !py-1 text-xs"
                onClick={() => mMerge.mutate()}
                disabled={!mergeWith.trim() || mMerge.isPending}
              >
                合并
              </button>
            </div>
          </section>

          {/* 关联事件 */}
          {d.relations.length > 0 && (
            <section className="card p-3.5">
              <SectionTitle>关联事件脉络</SectionTitle>
              <div className="space-y-1.5 text-xs">
                {d.relations.map((r) => {
                  const rm = getEnumMeta(EVENT_RELATION_TYPE_META, r.type, r.type);
                  return (
                    <div key={r.event_id + r.type} className="flex flex-col gap-0.5">
                      <div className="flex items-center gap-1.5">
                        <span className={clsx("chip", TONE_STYLES[rm.tone].badge)}>{rm.label}</span>
                        <button
                          type="button"
                          className="font-mono text-emerald-700 underline decoration-dotted dark:text-emerald-400"
                          onClick={() => nav(`/events/${r.event_id}`)}
                        >
                          {r.event_id}
                        </button>
                      </div>
                      {r.reason && <div className="text-[11px] text-slate-400">{r.reason}</div>}
                    </div>
                  );
                })}
              </div>
            </section>
          )}

          {/* 我的研究笔记 */}
          <section className="card p-3.5">
            <SectionTitle extra={<span className="text-[10px] text-slate-400">导出不覆盖</span>}>
              我的研判笔记
            </SectionTitle>
            <textarea
              className="input min-h-[96px] text-xs"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="记录你对该事件的研判结论、潜在偏差或待查问题…"
            />
            <button
              type="button"
              className="btn mt-2 w-full text-xs"
              onClick={() => mNote.mutate()}
              disabled={mNote.isPending}
            >
              {mNote.isPending ? "保存中…" : "保存个人研判笔记"}
            </button>
          </section>
        </aside>
      </div>

      {/* 页内原文/引语核对抽屉 */}
      <SlideDrawer
        open={previewArticleId !== null}
        onClose={() => setPreviewArticleId(null)}
        title={previewArticle ? cleanTitle(previewArticle.title_zh || previewArticle.title) : `原文 #${previewArticleId}`}
        subtitle={
          previewArticle
            ? `${previewArticle.publisher || "未知机构"} · ${
                previewArticle.published_at
                  ? formatRelativeShanghai(previewArticle.published_at)
                  : "日期未载明"
              }`
            : undefined
        }
        headerActions={
          previewArticleId !== null && (
            <button
              type="button"
              className="btn btn-primary !py-1 text-xs"
              onClick={() => nav(`/article/${previewArticleId}`)}
            >
              进入全文精读 →
            </button>
          )
        }
      >
        {previewArticle ? (
          <div className="space-y-3 text-xs">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="chip font-mono">#{previewArticle.article_id}</span>
              {previewArticle.source_tier && (
                <span className="chip">{previewArticle.source_tier}</span>
              )}
              <span className="chip">
                {getEnumMeta(EVENT_RELATION_TYPE_META, previewArticle.relation_type, previewArticle.relation_label).label}
              </span>
              {previewArticle.url && (
                <a
                  href={previewArticle.url}
                  target="_blank"
                  rel="noreferrer noopener"
                  className="text-emerald-700 underline dark:text-emerald-400"
                >
                  打开原始网页 ↗
                </a>
              )}
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3 leading-relaxed text-slate-700 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 whitespace-pre-wrap">
              {cleanSummary(previewArticle.summary) || "该条目摘要为空，请点击右上「进入全文精读」查看完整正文。"}
            </div>
          </div>
        ) : (
          <div className="text-xs text-slate-500">未在当前事件关联列表中找到该文章，可直接点击右上按钮打开原文。</div>
        )}
      </SlideDrawer>
    </div>
  );
}
