import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useParams } from "react-router-dom";
import { api } from "../api";
import {
  EventDetail as EvDetail, EventMeta, EventOtherClaim, ResearchGap,
  RESEARCH_GAP_STATUS_LABEL, RESEARCH_GAP_TYPE_LABEL, RESEARCH_MODE_LABEL,
} from "../types";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

const RESEARCH_ACTIONS: [string, string, string][] = [
  ["查找原始来源", "PRIMARY_SOURCE", "STANDARD"],
  ["补全缺失证据", "GAP_FILL", "STANDARD"],
  ["搜索独立验证", "INDEPENDENT", "STANDARD"],
  ["搜索最新进展", "FOLLOWUP", "QUICK"],
  ["深入研究", "GAP_FILL", "DEEP"],
];

const SECTIONS = [
  ["overview", "事件概览"], ["facts", "已确认事实"], ["changes", "最新变化"],
  ["timeline", "事件时间线"], ["sources", "不同来源"], ["disputes", "争议与不确定性"],
  ["impact", "影响分析"], ["watch", "后续观察"], ["evidence", "证据清单"],
] as const;

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex justify-between gap-3 text-2xs py-0.5">
      <span className="text-ink-400 shrink-0">{k}</span>
      <span className="text-ink-700 dark:text-ink-200 text-right">{v}</span>
    </div>
  );
}

export default function EventDetail() {
  const { id = "" } = useParams();
  const nav = useNavigate();
  const qc = useQueryClient();
  const [showRaw, setShowRaw] = useState<number | null>(null);
  const [editTitle, setEditTitle] = useState("");
  const [mergeWith, setMergeWith] = useState("");
  const [note, setNote] = useState("");
  const [selArticles, setSelArticles] = useState<number[]>([]);
  // v0.4 主动研究
  const [researchTask, setResearchTask] = useState<any>(null);
  const [analyzed, setAnalyzed] = useState<any>(null);

  const ev = useQuery<EvDetail>({
    queryKey: ["event", id], queryFn: () => api.event(id, true), enabled: !!id,
  });
  const meta = useQuery<EventMeta>({ queryKey: ["events-meta"], queryFn: api.eventsMeta, staleTime: 600_000 });
  const gaps = useQuery({ queryKey: ["event-gaps", id], queryFn: () => api.eventGaps(id), enabled: !!id });
  // v0.4：事件的证据缺口（research_gaps 表）
  const rgaps = useQuery({
    queryKey: ["research-gaps", id],
    queryFn: () => api.researchGaps({ event_id: id }),
    enabled: !!id,
  });
  const d = ev.data;
  const otherClaims: EventOtherClaim[] =
    ((d as unknown as { other_claims?: EventOtherClaim[] } | undefined)?.other_claims) || [];
  const researchGapItems = (rgaps.data?.items || []) as ResearchGap[];
  const openResearchGaps = researchGapItems.filter(
    (g) => ["OPEN", "SEARCHING", "PARTIALLY_RESOLVED"].includes(g.status));

  useEffect(() => { if (d) { setEditTitle(d.title_zh || ""); setNote(d.user?.note || ""); } }, [d?.event_id]);

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["event", id] });
    qc.invalidateQueries({ queryKey: ["events"] });
    qc.invalidateQueries({ queryKey: ["events-stats"] });
  };
  const mClaims = useMutation({ mutationFn: () => api.eventClaims(id), onSuccess: refresh });
  const mDigest = useMutation({ mutationFn: () => api.eventDigest(id), onSuccess: refresh });
  const mWatch = useMutation({ mutationFn: (v: boolean) => api.eventWatch(id, "MATERIAL", v), onSuccess: refresh });
  const mStar = useMutation({ mutationFn: (v: boolean) => api.eventStar(id, v), onSuccess: refresh });
  const mSaveTitle = useMutation({ mutationFn: () => api.eventPatch(id, { title_zh: editTitle, lock: true }), onSuccess: refresh });
  const mNote = useMutation({ mutationFn: () => api.eventNote(id, note), onSuccess: refresh });
  const mMerge = useMutation({ mutationFn: () => api.eventMerge(id, mergeWith.split(/[\s,]+/).filter(Boolean)), onSuccess: refresh });
  const mSplit = useMutation({ mutationFn: () => api.eventSplit(id, selArticles), onSuccess: () => { setSelArticles([]); refresh(); } });
  const mRemove = useMutation({ mutationFn: (aid: number) => api.eventRemoveArticle(id, aid), onSuccess: refresh });
  const mUndo = useMutation({ mutationFn: () => api.eventUndo(id), onSuccess: refresh });
  const mExport = useMutation({ mutationFn: () => api.eventExportOne(id) });
  // v0.4：建研究任务（run:false，不自动执行）与缺口分析
  const mResearch = useMutation({
    mutationFn: (p: { task_type: string; mode: string }) =>
      api.createResearchTask({ task_type: p.task_type, mode: p.mode, event_id: id, run: false }),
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

  const ev_meta = useMemo(() => meta.data, [meta.data]);
  const statusLabel = (v?: string) => ev_meta?.statuses.find((s) => s.value === v)?.label || v || "";
  const typeLabel = (v?: string) => ev_meta?.event_types.find((s) => s.value === v)?.label || v || "";

  if (ev.isLoading) return <div className="p-4"><Loading label="读取事件档案…" /></div>;
  if (ev.error) return <div className="p-4"><ErrorBox error={ev.error} /></div>;
  if (!d) return <div className="p-4 text-2xs text-ink-400">事件不存在。</div>;

  return (
    <div className="p-3 grid grid-cols-12 gap-3 items-start">
      {/* 左：导航 + 人工干预 */}
      <div className="col-span-2 space-y-2 sticky top-2">
        <div className="card p-2">
          <div className="text-3xs text-ink-400 mb-1">档案目录</div>
          {SECTIONS.map(([anchor, label]) => (
            <a key={anchor} href={`#${anchor}`}
              className="block px-1.5 py-1 text-2xs rounded hover:bg-ink-50 dark:hover:bg-ink-800 text-ink-600 dark:text-ink-300">
              {label}
            </a>
          ))}
        </div>
        <div className="card p-2 space-y-1.5">
          <div className="text-3xs text-ink-400">人工干预</div>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mWatch.mutate(!d.user.following)}>
            {d.user.following ? "取消关注" : "关注事件"}
          </button>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mStar.mutate(!d.user.starred)}>
            {d.user.starred ? "取消收藏" : "收藏事件"}
          </button>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mClaims.mutate()} disabled={mClaims.isPending}>
            {mClaims.isPending ? "提取中…" : "提取/更新事实主张"}
          </button>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mDigest.mutate()} disabled={mDigest.isPending}>
            {mDigest.isPending ? "生成中…" : "AI 生成档案摘要"}
          </button>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mExport.mutate()} disabled={mExport.isPending}>
            {mExport.isPending ? "导出中…" : "导出 Markdown"}
          </button>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs" onClick={() => mUndo.mutate()}>
            撤销上一次人工操作
          </button>
          {d.locked_by_user && (
            <div className="text-3xs text-amber-700 dark:text-amber-400 leading-relaxed">
              已人工确认并锁定：自动重聚类不会覆盖。
            </div>
          )}
        </div>
      </div>

      {/* 中：档案主体 */}
      <div className="col-span-7 space-y-2">
        <div className="card p-3" id="overview">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="text-3xs text-ink-400 font-mono">{d.event_id} · 聚类版本 {d.clustering_version}</div>
              <h1 className="text-[17px] font-semibold leading-snug mt-0.5">{d.title_zh}</h1>
              {d.title_original && d.title_original !== d.title_zh && (
                <div className="text-3xs text-ink-400 mt-0.5">{d.title_original}</div>
              )}
            </div>
            <div className="text-right shrink-0">
              <div className="font-mono text-[18px] leading-none">{d.global_importance != null ? Math.round(d.global_importance) : "—"}</div>
              <div className="text-3xs text-ink-400">重要性 {d.significance_level}</div>
            </div>
          </div>
          <p className="text-2xs text-ink-600 dark:text-ink-300 mt-1.5 leading-relaxed">{d.summary}</p>
          <div className="mt-2 grid grid-cols-2 gap-x-4">
            <Row k="领域" v={d.primary_domain || "未分类"} />
            <Row k="类型" v={typeLabel(d.event_type)} />
            <Row k="状态" v={statusLabel(d.event_status)} />
            <Row k="个人相关性" v={d.personal_relevance != null ? String(Math.round(d.personal_relevance)) : "—"} />
            <Row k="发生时间" v={d.occurred_at ? `${d.occurred_at.slice(0, 10)}（${d.occurred_precision}）`
              : "未知（原始材料未给出可核实日期）"} />
            <Row k="首次公开" v={d.first_reported_at ? d.first_reported_at.slice(0, 10) : "—"} />
            <Row k="最近实质进展" v={d.last_material_update_at ? timeAgo(d.last_material_update_at) : "—"} />
            <Row k="证据规模" v={`${d.independent_source_count} 个独立来源 / ${d.article_count} 篇`} />
          </div>
          {d.overview.entities.length > 0 && (
            <div className="mt-2 flex flex-wrap gap-1">
              {d.overview.entities.map((e) => (
                <span key={e.name} className="chip text-3xs">{e.name}{e.role ? `·${e.role}` : ""}</span>
              ))}
            </div>
          )}
          <div className="mt-2 flex items-center gap-1.5">
            <input className="input !py-1 text-2xs flex-1" value={editTitle}
              onChange={(e) => setEditTitle(e.target.value)} placeholder="修改事件标题（会锁定，不再被自动覆盖）" />
            <button className="btn btn-ghost !py-0.5 text-3xs"
              onClick={() => mSaveTitle.mutate()} disabled={mSaveTitle.isPending}>保存并锁定</button>
          </div>
        </div>

        <div className="card p-3" id="facts">
          <SectionTitle extra={<span className="text-3xs text-ink-400">{d.facts.length} 条</span>}>
            已确认事实（每条都能回到原文）
          </SectionTitle>
          {d.facts.length === 0 && (
            <div className="text-2xs text-ink-400">
              还没有提取事实主张。点左侧「提取/更新事实主张」——只有带证据的才会计入。
            </div>
          )}
          <div className="space-y-1.5">
            {d.facts.map((f) => (
              <div key={f.claim_id} className="border-l-2 pl-2 border-ink-200 dark:border-ink-700">
                <div className="text-2xs text-ink-800 dark:text-ink-100 leading-snug">{f.text}</div>
                <div className="text-3xs text-ink-400 flex items-center gap-2 flex-wrap mt-0.5">
                  <span className={`chip text-3xs ${f.status === "DISPUTED" ? "text-red-600 border-red-300"
                    : f.status === "CORROBORATED" || f.status === "DIRECTLY_SUPPORTED"
                      ? "text-emerald-700 border-emerald-300" : ""}`}>{f.status_label}</span>
                  <span>提出者：{f.claimant || "—"}</span>
                  <span>类型：{f.kind}</span>
                  {f.support_article_ids.length > 0 && (
                    <span>证据：
                      {f.support_article_ids.map((aid) => (
                        <button key={aid} className="underline decoration-dotted ml-1"
                          onClick={() => setShowRaw(showRaw === aid ? null : aid)}>#{aid}</button>
                      ))}
                    </span>
                  )}
                  {f.contradict_article_ids.length > 0 && (
                    <span className="text-red-600">反驳：{f.contradict_article_ids.map((a) => `#${a}`).join(" ")}</span>
                  )}
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="card p-3" id="changes">
          <SectionTitle extra={<span className="text-3xs text-ink-400">仅实质变化</span>}>最新变化</SectionTitle>
          {d.latest_changes.length === 0 && (
            <div className="text-2xs text-ink-400">暂无实质进展（重复转载不计入）。</div>
          )}
          <div className="space-y-1">
            {d.latest_changes.map((c) => (
              <div key={c.id} className="text-2xs">
                <span className="font-mono text-3xs text-ink-400 mr-1.5">{(c.at || "").slice(0, 10)}</span>
                <span className="chip text-3xs mr-1">{c.type}</span>
                <span className="text-ink-800 dark:text-ink-100">{c.title}</span>
                {c.is_backfill && <span className="text-3xs text-amber-700 ml-1">（历史补采，非新发生）</span>}
                {c.article_id && (
                  <button className="text-3xs text-accent ml-1 underline decoration-dotted"
                    onClick={() => setShowRaw(c.article_id)}>原文</button>
                )}
              </div>
            ))}
          </div>
        </div>

        <div className="card p-3" id="timeline">
          <SectionTitle extra={<span className="text-3xs text-ink-400">发生 / 报道 / 进展分列</span>}>
            事件时间线
          </SectionTitle>
          <div className="space-y-1">
            {d.timeline.map((t, i) => (
              <div key={i} className="flex items-start gap-2 text-2xs">
                <span className="font-mono text-3xs text-ink-400 w-[92px] shrink-0">{(t.at || "").slice(0, 16)}</span>
                <span className={`chip text-3xs shrink-0 ${t.kind === "OCCURRED" ? "text-accent border-accent/40"
                  : t.kind === "UPDATE" ? "text-emerald-700 border-emerald-300" : ""}`}>
                  {t.kind === "OCCURRED" ? "发生" : t.kind === "UPDATE" ? (t.label || "进展") : "报道"}
                </span>
                <span className="text-ink-700 dark:text-ink-200 leading-snug">
                  {t.title}
                  {t.is_backfill && <span className="text-3xs text-amber-700 ml-1">（补采）</span>}
                  {t.article_id && (
                    <button className="text-3xs text-accent ml-1 underline decoration-dotted"
                      onClick={() => setShowRaw(t.article_id!)}>原文</button>
                  )}
                </span>
              </div>
            ))}
            {d.timeline.length === 0 && <div className="text-2xs text-ink-400">无可用时间节点。</div>}
          </div>
        </div>

        <div className="card p-3" id="sources">
          <SectionTitle>不同来源各自提供了什么</SectionTitle>
          <div className="space-y-1">
            {d.sources.map((s) => (
              <div key={s.publisher} className="text-2xs">
                <span className="font-medium">{s.publisher}</span>
                <span className="text-3xs text-ink-400 ml-1.5">{Array.from(new Set(s.roles)).join("、")}</span>
                <span className="text-3xs text-ink-400 ml-1.5">{s.articles.length} 篇</span>
              </div>
            ))}
          </div>
        </div>

        <div className="card p-3" id="disputes">
          <SectionTitle>争议与不确定性</SectionTitle>
          {d.disputes.length === 0 && <div className="text-2xs text-ink-400">暂未发现明确冲突或未证实说法。</div>}
          <div className="space-y-1">
            {d.disputes.map((x) => (
              <div key={x.claim_id} className="text-2xs">
                <span className="chip text-3xs mr-1 text-red-600 border-red-300">{x.status_label}</span>
                <span className="text-ink-800 dark:text-ink-100">{x.text}</span>
                {x.support.length > 0 && <span className="text-3xs text-ink-400 ml-1">支持 #{x.support.join(" #")}</span>}
                {x.contradict.length > 0 && <span className="text-3xs text-red-600 ml-1">反驳 #{x.contradict.join(" #")}</span>}
              </div>
            ))}
          </div>
        </div>

        <div className="card p-3" id="impact">
          <SectionTitle>影响分析</SectionTitle>
          <div className="text-3xs text-ink-400">已经发生的影响</div>
          {d.impact.actual.length === 0 && <div className="text-2xs text-ink-400">暂无已确认的实际影响。</div>}
          {d.impact.actual.map((x, i) => (
            <div key={i} className="text-2xs text-ink-800 dark:text-ink-100">· {x.text}</div>
          ))}
          <div className="text-3xs text-ink-400 mt-1.5">推断的潜在影响（非事实）</div>
          {d.impact.potential.length === 0 && <div className="text-2xs text-ink-400">暂无足够证据做影响推断。</div>}
          {d.impact.potential.map((x, i) => (
            <div key={i} className="text-2xs text-ink-600 dark:text-ink-300">· {x.text}<span className="text-3xs text-ink-400">（{x.kind}）</span></div>
          ))}
        </div>

        <div className="card p-3" id="watch">
          <SectionTitle>后续观察</SectionTitle>
          {d.watch_next.length === 0 && <div className="text-2xs text-ink-400">暂无已公布的时间节点。</div>}
          {d.watch_next.map((x, i) => (
            <div key={i} className="text-2xs text-ink-800 dark:text-ink-100">· {x.text}
              <span className="text-3xs text-ink-400">（{x.kind}）</span></div>
          ))}
        </div>
      </div>

      {/* 右：证据 + 关联 + 笔记 */}
      <div className="col-span-3 space-y-2">
        <div className="card p-2">
          <div className="text-3xs text-ink-400 mb-1">关注与通知</div>
          <button className="btn btn-ghost w-full !py-0.5 text-3xs"
            onClick={() => mWatch.mutate(!d.user.following)}>
            {d.user.following ? "已关注（点此取消）" : "关注此事件"}
          </button>
          <div className="text-3xs text-ink-400 mt-1 leading-relaxed">
            重复转载不会触发提醒；只有实质进展才计入。
          </div>
        </div>

        <div className="card p-2" id="evidence">
          <div className="flex items-center justify-between">
            <div className="text-3xs text-ink-400">原始证据（{d.articles.length} 篇）</div>
          </div>
          <div className="space-y-1 mt-1 max-h-[420px] overflow-auto">
            {d.articles.map((a) => (
              <div key={a.article_id} className="text-3xs border-b border-ink-100 dark:border-ink-800 pb-1">
                <div className="flex items-center gap-1 flex-wrap">
                  <span className="font-mono text-ink-400">#{a.article_id}</span>
                  <span className="chip text-3xs">{a.relation_label}</span>
                  {a.contribution_type && <span className="chip text-3xs">{a.contribution_type}</span>}
                  {a.time_state === "BACKFILL" && <span className="chip text-3xs text-amber-700">历史补采</span>}
                  {a.is_manual && <span className="chip text-3xs text-accent">人工</span>}
                </div>
                <div className="text-ink-700 dark:text-ink-200 leading-snug mt-0.5">
                  {a.title_zh || a.title}
                </div>
                <div className="text-ink-400 mt-0.5">
                  {(a.published_at || "").slice(0, 10)} · {a.publisher || "—"}
                  <a href={a.url || "#"} target="_blank" rel="noreferrer"
                    className="text-accent ml-1 underline decoration-dotted">原文</a>
                  <button className="text-red-600 ml-1 underline decoration-dotted"
                    onClick={() => mRemove.mutate(a.article_id)}>移除</button>
                  <input type="checkbox" className="ml-1" checked={selArticles.includes(a.article_id)}
                    onChange={(e) => setSelArticles((p) => e.target.checked
                      ? [...p, a.article_id] : p.filter((x) => x !== a.article_id))} />
                  <span className="ml-0.5">选中拆分</span>
                </div>
              </div>
            ))}
          </div>
          {selArticles.length > 0 && (
            <button className="btn btn-ghost w-full !py-0.5 text-3xs mt-1"
              onClick={() => mSplit.mutate()} disabled={mSplit.isPending}>
              把选中的 {selArticles.length} 篇拆成新事件
            </button>
          )}
          <div className="mt-1.5 flex items-center gap-1">
            <input className="input !py-1 text-3xs" placeholder="合并：输入其他事件ID"
              value={mergeWith} onChange={(e) => setMergeWith(e.target.value)} />
            <button className="btn btn-ghost !py-0.5 text-3xs"
              onClick={() => mMerge.mutate()} disabled={mMerge.isPending}>合并</button>
          </div>
        </div>

        <div className="card p-2">
          <div className="text-3xs text-ink-400 mb-1">关联事件</div>
          {d.relations.length === 0 && <div className="text-3xs text-ink-400">无</div>}
          {d.relations.map((r) => (
            <div key={r.event_id + r.type} className="text-3xs">
              <button className="text-accent underline decoration-dotted"
                onClick={() => nav(`/events/${r.event_id}`)}>{r.event_id}</button>
              <span className="text-ink-400 ml-1">{r.type}</span>
              {r.reason && <div className="text-ink-400">{r.reason}</div>}
            </div>
          ))}
        </div>

        <div className="card p-2">
          <div className="text-3xs text-ink-400 mb-1">我的笔记（导出时不会被覆盖）</div>
          <textarea className="input text-3xs w-full h-24" value={note}
            onChange={(e) => setNote(e.target.value)} placeholder="写下你的判断、待查问题…" />
          <button className="btn btn-ghost w-full !py-0.5 text-3xs mt-1"
            onClick={() => mNote.mutate()} disabled={mNote.isPending}>保存笔记</button>
        </div>

        <div className="card p-2" id="integrity">
          <div className="text-3xs text-ink-400 mb-1">证据完整性</div>
          <div className="grid grid-cols-2 gap-x-3">
            <Row k="现有材料" v={`${d.article_count} 篇`} />
            <Row k="独立原始材料" v={`${d.independent_source_count} 个`} />
            <Row k="已确认事实" v={`${d.facts.length} 条`} />
            <Row k="未核实主张" v={`${otherClaims.length} 条`} />
            <Row k="争议" v={`${d.disputes.length} 条`} />
            <Row k="未解决缺口" v={rgaps.isLoading ? "读取中…" : `${openResearchGaps.length} 个`} />
          </div>
          <div className="mt-1 text-3xs text-ink-400 leading-relaxed">
            独立原始材料按 source_identity 分组计数，不等于媒体数量；转载不计入。
          </div>
          {otherClaims.length > 0 && (
            <div className="mt-1 space-y-0.5">
              {otherClaims.slice(0, 3).map((c) => (
                <div key={c.claim_id} className="text-3xs text-ink-500 leading-snug">
                  · {c.text}
                  <span className="text-ink-400">
                    （{c.status_label || c.status}{c.claimant ? "｜" + c.claimant : ""}）
                  </span>
                </div>
              ))}
            </div>
          )}
          {openResearchGaps.length > 0 && (
            <div className="mt-1 space-y-0.5">
              {openResearchGaps.slice(0, 3).map((g) => (
                <div key={g.gap_id} className="text-3xs text-ink-500 leading-snug">
                  · {RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}
                  <span className="text-ink-400">
                    （{RESEARCH_GAP_STATUS_LABEL[g.status] || g.status}）
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="card p-2" id="active-research">
          <div className="text-3xs text-ink-400 mb-1">主动研究（只建任务，不自动执行）</div>
          <div className="grid grid-cols-1 gap-1">
            {RESEARCH_ACTIONS.map(([label, taskType, m]) => (
              <button key={label} className="btn btn-ghost w-full !py-0.5 text-3xs"
                onClick={() => mResearch.mutate({ task_type: taskType, mode: m })}
                disabled={mResearch.isPending}>
                {label}（{RESEARCH_MODE_LABEL[m] || m}）
              </button>
            ))}
            <button className="btn btn-ghost w-full !py-0.5 text-3xs"
              onClick={() => mAnalyzeGaps.mutate()} disabled={mAnalyzeGaps.isPending}>
              {mAnalyzeGaps.isPending ? "分析中…" : "分析证据缺口"}
            </button>
          </div>
          {mResearch.error && (
            <div className="text-3xs text-red-600 dark:text-red-400 mt-1">
              创建任务失败：{(mResearch.error as Error).message}
            </div>
          )}
          {mAnalyzeGaps.error && (
            <div className="text-3xs text-red-600 dark:text-red-400 mt-1">
              分析失败：{(mAnalyzeGaps.error as Error).message}
            </div>
          )}
          {researchTask && (
            <div className="mt-1.5 rounded-md border border-accent/40 bg-accent-mute/50 dark:bg-accent/10 px-2 py-1">
              <div className="text-3xs text-ink-700 dark:text-ink-200">
                已创建任务 <span className="font-mono">{researchTask.task_id}</span>
                {researchTask.gaps_detected != null && <> · 识别缺口 {researchTask.gaps_detected} 个</>}
              </div>
              <button className="text-3xs text-accent underline decoration-dotted"
                onClick={() => nav(`/research/task/${researchTask.task_id}`)}>去任务页执行 →</button>
            </div>
          )}
          {analyzed && (
            <div className="mt-1.5">
              <div className="text-3xs text-ink-400">
                缺口分析：识别 {analyzed.detected ?? 0} · 新建 {analyzed.created ?? 0}
                · 更新 {analyzed.updated ?? 0}
              </div>
              {(analyzed.items || []).slice(0, 8).map((g: ResearchGap) => (
                <div key={g.gap_id} className="text-3xs py-0.5">
                  <span className={`chip text-3xs ${g.priority <= 1 ? "text-red-600 border-red-300"
                    : g.priority === 2 ? "text-amber-700 border-amber-400/50" : ""}`}>P{g.priority}</span>
                  <span className="ml-1 text-ink-600 dark:text-ink-300">
                    {RESEARCH_GAP_TYPE_LABEL[g.gap_type] || g.gap_type}
                  </span>
                  <div className="text-ink-400 leading-snug">{g.description}</div>
                </div>
              ))}
            </div>
          )}
        </div>

        {gaps.data && (
          <div className="card p-2">
            <div className="text-3xs text-ink-400 mb-1">证据缺口（v0.4 主动搜索入口）</div>
            {(gaps.data.evidence_gaps || []).map((g: string, i: number) => (
              <div key={i} className="text-3xs text-ink-600 dark:text-ink-300">· {g}</div>
            ))}
            {(gaps.data.claims_to_verify || []).slice(0, 3).map((c: string, i: number) => (
              <div key={i} className="text-3xs text-ink-500">待核实：{c}</div>
            ))}
          </div>
        )}

        {showRaw !== null && (
          <div className="card p-2">
            <div className="text-3xs text-ink-400 mb-1">证据 #{showRaw}</div>
            <div className="text-3xs max-h-64 overflow-auto whitespace-pre-wrap text-ink-600 dark:text-ink-300">
              {d.articles.find((a) => a.article_id === showRaw)?.summary || "（该文章摘要为空，请点原文链接查看）"}
            </div>
            <button className="text-3xs text-accent mt-1" onClick={() => setShowRaw(null)}>收起</button>
          </div>
        )}
      </div>
    </div>
  );
}
