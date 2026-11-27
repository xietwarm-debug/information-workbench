import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ArticleDetail } from "../types";
import {
  AiBlock, AiTag, ContentKindChip, DomainMethodChip, Empty, ErrorBox, Loading, ScoreBadge,
  SectionTitle, TierBadge, TimeStateChip, ValueTierBadge, fmtDate, timeAgo,
} from "./ui";
import { VALUE_TIER_DESC, domainMethodLabel, langLabel } from "./labels";

type FontScale = "s" | "m" | "l";
type ReadWidth = "narrow" | "wide";

const readLS = (k: string, d: string) => {
  try {
    return localStorage.getItem(k) ?? d;
  } catch {
    return d;
  }
};
const writeLS = (k: string, v: string) => {
  try {
    localStorage.setItem(k, v);
  } catch {
    /* 隐私模式下忽略 */
  }
};

export default function ArticleDetailPane({ articleId, onClose }: {
  articleId: number; onClose?: () => void;
}) {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery<ArticleDetail>({
    queryKey: ["article", articleId],
    queryFn: () => api.article(articleId),
  });
  const [note, setNote] = useState("");
  const [noteLoaded, setNoteLoaded] = useState(false);
  const [findText, setFindText] = useState("");
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [copyMsg, setCopyMsg] = useState<string | null>(null);
  const [font, setFont] = useState<FontScale>(() => (readLS("iw-read-font", "m") as FontScale));
  const [width, setWidth] = useState<ReadWidth>(() => (readLS("iw-read-width", "narrow") as ReadWidth));
  const [immersive, setImmersive] = useState(false);
  const [showSourced, setShowSourced] = useState(true);

  const noteQ = useQuery({ queryKey: ["note", articleId], queryFn: () => api.note(articleId) });
  useEffect(() => {
    if (noteQ.data && !noteLoaded) {
      setNote(noteQ.data.content ?? "");
      setNoteLoaded(true);
    }
  }, [noteQ.data, noteLoaded]);

  const stateMut = useMutation({
    mutationFn: (patch: Record<string, unknown>) => api.setState(articleId, patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["article", articleId] });
      qc.invalidateQueries({ queryKey: ["articles"] });
      qc.invalidateQueries({ queryKey: ["collections"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });
  const noteMut = useMutation({
    mutationFn: () => api.saveNote(articleId, note),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["note", articleId] }),
  });
  const exportMut = useMutation({
    mutationFn: () => api.exportArticle({ article_id: articleId, include_content: false }),
    onSuccess: (r: any) => {
      setExportMsg(r.written ? `已导出：${r.files?.[0] ?? ""}` :
        (r.conflicts?.length ? "文件已存在，未覆盖（可在设置中选择覆盖）" : "未导出"));
    },
  });

  // 自动标记已读
  useEffect(() => {
    if (data && !data.read) stateMut.mutate({ read: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.article_id]);

  // 切换文章 / 退出沉浸时回到顶部
  useEffect(() => {
    setFindText("");
    setCopyMsg(null);
    setExportMsg(null);
  }, [articleId]);

  useEffect(() => {
    const onEsc = (e: KeyboardEvent) => {
      if (e.key === "Escape" && immersive) setImmersive(false);
    };
    window.addEventListener("keydown", onEsc);
    return () => window.removeEventListener("keydown", onEsc);
  }, [immersive]);

  const raw = data?.clean_content ?? "";
  const { body, matchCount } = useMemo(() => {
    if (!raw) return { body: null, matchCount: 0 };
    if (!findText || findText.length < 2) return { body: <>{raw}</>, matchCount: 0 };
    const re = new RegExp(`(${findText.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
    const parts = raw.split(re);
    const hit = parts.filter((p) => p.toLowerCase() === findText.toLowerCase()).length;
    return {
      body: (
        <>
          {parts.map((p, i) =>
            p.toLowerCase() === findText.toLowerCase()
              ? <mark key={i}>{p}</mark>
              : <span key={i}>{p}</span>,
          )}
        </>
      ),
      matchCount: hit,
    };
  }, [raw, findText]);

  const copySelection = async () => {
    const sel = window.getSelection()?.toString() ?? "";
    if (!sel.trim()) {
      setCopyMsg("先在正文里选中要复制的文字");
      return;
    }
    try {
      await navigator.clipboard.writeText(sel);
      setCopyMsg(`已复制 ${sel.length} 字`);
    } catch {
      setCopyMsg("浏览器未授权剪贴板，请用 Ctrl+C");
    }
  };

  if (isLoading) return <Loading label="加载信息…" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Empty title="未选择信息" hint="从左侧列表选择一条信息查看详情" />;

  const an = data.analysis;
  const val = data.value;
  const tm = data.time;
  const dom = data.domain_fields;
  const lang = data.language;
  const tier = val?.value_tier ?? data.value_tier ?? null;
  const oneLine = an?.summary_one_line || data.summary || "";
  const widthCls = width === "wide" ? "max-w-[76rem]" : "max-w-[46rem]";
  const fontCls = font === "s" ? "read-body-s" : font === "l" ? "read-body-l" : "read-body-m";

  return (
    <div className={immersive
      ? "fixed inset-0 z-50 overflow-y-auto bg-ink-50 dark:bg-ink-950"
      : "h-full overflow-y-auto"}>
      {/* ---------------- 工具条：全部按钮都有真实行为 ---------------- */}
      <div className="sticky top-0 z-10 border-b border-ink-200 dark:border-ink-800 bg-ink-50/95 dark:bg-ink-950/95 px-4 py-1.5 backdrop-blur">
        <div className="flex flex-wrap items-center gap-1">
          <button className={`btn btn-ghost ${data.starred ? "text-amber-600" : ""}`}
            title="快速收藏（列表里也可按 s）"
            onClick={() => stateMut.mutate({ starred: !data.starred })}>
            {data.starred ? "★ 已收藏" : "☆ 收藏"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ read_later: !data.read_later })}>
            {data.read_later ? "移除稍后读" : "稍后阅读"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ read: !data.read })}>
            {data.read ? "标为未读" : "标为已读"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ not_interested: true })}>
            不感兴趣
          </button>

          <span className="mx-1 h-4 w-px bg-ink-200 dark:bg-ink-700" />

          {/* 字号 3 档 */}
          <span className="text-3xs text-ink-400">字号</span>
          <div className="flex items-center rounded-md border border-ink-200 dark:border-ink-700 overflow-hidden">
            {(["s", "m", "l"] as FontScale[]).map((f, i) => (
              <button key={f}
                className={`px-1.5 py-0.5 text-3xs ${font === f
                  ? "bg-accent text-white" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"}`}
                onClick={() => { setFont(f); writeLS("iw-read-font", f); }}
                title={`正文字号 ${["小", "中", "大"][i]}`}>
                {["小", "中", "大"][i]}
              </button>
            ))}
          </div>

          {/* 阅读宽度 2 档 */}
          <span className="ml-1 text-3xs text-ink-400">宽度</span>
          <div className="flex items-center rounded-md border border-ink-200 dark:border-ink-700 overflow-hidden">
            {(["narrow", "wide"] as ReadWidth[]).map((w) => (
              <button key={w}
                className={`px-1.5 py-0.5 text-3xs ${width === w
                  ? "bg-accent text-white" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"}`}
                onClick={() => { setWidth(w); writeLS("iw-read-width", w); }}
                title={w === "narrow" ? "窄栏（46rem）" : "宽栏（76rem）"}>
                {w === "narrow" ? "窄" : "宽"}
              </button>
            ))}
          </div>

          <button className={`btn btn-ghost ${immersive ? "btn-on" : ""}`}
            onClick={() => setImmersive((v) => !v)}
            title="沉浸式全屏阅读（Esc 退出）">
            {immersive ? "退出沉浸" : "沉浸阅读"}
          </button>

          <div className="ml-auto flex items-center gap-1">
            <input className="input !w-36 !py-0.5 text-2xs" placeholder="正文内查找…"
              value={findText} onChange={(e) => setFindText(e.target.value)} />
            {findText.length >= 2 && (
              <span className="text-3xs text-ink-400">{matchCount} 处</span>
            )}
            <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs" onClick={copySelection}
              title="把当前选中的文字复制到剪贴板">
              复制选中
            </button>
            <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs"
              onClick={() => exportMut.mutate()} disabled={exportMut.isPending}>
              {exportMut.isPending ? "导出中…" : "导出 Markdown"}
            </button>
            <a className="btn btn-ghost !py-0.5 !px-1.5 text-3xs" href={data.url}
              target="_blank" rel="noreferrer noopener">原文 ↗</a>
            {onClose && <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs" onClick={onClose}>关闭</button>}
          </div>
        </div>
        {(exportMsg || copyMsg) && (
          <div className="mt-0.5 flex gap-3 text-3xs text-accent">
            {exportMsg && <span>{exportMsg}</span>}
            {copyMsg && <span>{copyMsg}</span>}
          </div>
        )}
      </div>

      <article className={`px-5 py-4 ${widthCls}`}>
        {/* ---------------- ① 标题：中文标题 + 原文标题 ---------------- */}
        <h1 className="text-xl font-semibold leading-snug text-ink-900 dark:text-ink-50">
          {data.title_zh || data.title || "（无标题）"}
        </h1>
        {data.title_zh && data.title && (
          <div className="mt-1 font-serif text-sm leading-snug text-ink-500 dark:text-ink-400">
            {data.title}
          </div>
        )}

        {/* ---------------- ② 机构 / 时间 / 内容类型 / 价值层级 ---------------- */}
        <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-2xs text-ink-500 dark:text-ink-400">
          <span>
            机构：<b className="font-medium text-ink-700 dark:text-ink-200">
              {data.publisher?.name ?? "未知"}
            </b>
            {data.publisher?.type && <span className="text-ink-400">（{data.publisher.type}）</span>}
          </span>
          <span>发布：{tm?.published_at ? fmtDate(tm.published_at) : "未知（未用采集时间冒充）"}</span>
          <span>采集：{fmtDate(tm?.collected_at ?? data.collected_at)}</span>
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <ValueTierBadge tier={tier} desc={val?.value_tier_zh} />
          <ContentKindChip kind={val?.content_kind ?? data.content_kind} label={val?.content_kind_zh} />
          <TimeStateChip state={tm?.time_state ?? data.time_state}
            reason={tm?.time_state_reason ?? data.time_state_reason} />
          <TierBadge tier={data.tier} />
          {data.channel && <span className="chip">{data.channel.name}</span>}
          {data.needs_verification && (
            <span className="chip text-amber-600 border-amber-400/50">待核实</span>
          )}
          <ScoreBadge score={an?.importance_score ?? data.score} reason={an?.score_reason ?? data.score_reason}
            confidence={an?.confidence ?? data.confidence} />
        </div>

        {data.publisher?.interest_note && (
          <div className="mt-2 rounded border border-amber-300/50 bg-amber-50/70 dark:bg-amber-950/20 px-2.5 py-1.5 text-2xs text-amber-800 dark:text-amber-300">
            <span className="font-medium">利益相关：</span>{data.publisher.interest_note}
          </div>
        )}

        {/* ---------------- 时间 / 领域 / 语言（判定与来源） ---------------- */}
        <div className="mt-3 rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900">
          <button className="w-full flex items-center justify-between px-2.5 py-1.5 text-left"
            onClick={() => setShowSourced((v) => !v)}>
            <span className="text-3xs font-semibold uppercase tracking-wider text-ink-500">
              判定与来源（时间 / 领域 / 语言）
            </span>
            <span className="text-3xs text-ink-400">{showSourced ? "收起" : "展开"}</span>
          </button>
          {showSourced && (
            <div className="border-t border-ink-100 dark:border-ink-800 px-2.5 py-2 grid gap-2 md:grid-cols-3 text-3xs">
              {/* 时间 */}
              <div>
                <div className="label mb-1">时间</div>
                <div className="flex flex-wrap items-center gap-1 mb-1">
                  <TimeStateChip state={tm?.time_state ?? data.time_state}
                    label={tm?.time_state_zh ? undefined : data.time_state_zh} />
                </div>
                <div className="text-ink-600 dark:text-ink-300 leading-relaxed">
                  {tm?.time_state_zh ?? ""}
                </div>
                <div className="text-ink-500 leading-relaxed">
                  {tm?.time_state_reason ?? data.time_state_reason ?? "无判定原因"}
                  {(tm?.time_state ?? data.time_state) === "BACKFILL" && "（历史补采，不进今日情报）"}
                </div>
                <dl className="mt-1 space-y-0.5 text-ink-400">
                  <Row k="首次发现" v={fmtDate(tm?.first_seen_at ?? null)} />
                  <Row k="最近更新" v={tm?.updated_at ? fmtDate(tm.updated_at) : "—"} />
                  <Row k="预定发布" v={tm?.scheduled_publish_at ? fmtDate(tm.scheduled_publish_at) : "—"} />
                  <Row k="AI 分析" v={tm?.analyzed_at ? timeAgo(tm.analyzed_at) : "未分析"} />
                </dl>
              </div>
              {/* 领域 */}
              <div>
                <div className="label mb-1">领域</div>
                <dl className="space-y-0.5">
                  <Row k="内容判定领域" v={dom?.content_domain ?? data.domain ?? "—"} />
                  <Row k="机构领域" v={dom?.publisher_domain ?? data.publisher_domain ?? "—"} />
                  <Row k="渠道领域" v={dom?.channel_domain ?? data.channel_domain ?? "—"} />
                </dl>
                <div className="mt-1 flex flex-wrap items-center gap-1">
                  <DomainMethodChip method={dom?.domain_method ?? data.domain_method} />
                  {typeof (dom?.domain_confidence ?? data.domain_confidence) === "number" && (
                    <span className="chip" title="领域判定置信度">
                      置信 {Math.round(((dom?.domain_confidence ?? data.domain_confidence) as number) * 100)}%
                    </span>
                  )}
                </div>
                {(dom?.content_domains?.length ?? 0) > 0 && (
                  <div className="mt-1 text-ink-400">次要领域：{dom?.content_domains.join("、")}</div>
                )}
                {(dom?.topic_tags?.length ?? 0) > 0 && (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {dom?.topic_tags.map((t) => <span key={t} className="chip !text-3xs">{t}</span>)}
                  </div>
                )}
              </div>
              {/* 语言 */}
              <div>
                <div className="label mb-1">语言</div>
                <dl className="space-y-0.5">
                  <Row k="原文语言" v={langLabel(lang?.original) ?? "未标注"} />
                  <Row k="判定方式" v={lang?.method ?? data.lang_method ?? "—"} />
                  <Row k="置信度"
                    v={typeof (lang?.confidence ?? data.lang_confidence) === "number"
                      ? `${Math.round(((lang?.confidence ?? data.lang_confidence) as number) * 100)}%` : "—"} />
                  <Row k="中文标题" v={lang ? (lang.title_zh_present ? "已有" : "缺失") : "—"} />
                </dl>
              </div>
            </div>
          )}
        </div>

        {/* ---------------- ③ 一句话概述 ---------------- */}
        {oneLine && (
          <section className="mt-4">
            <SectionTitle extra={<span className="text-3xs text-ink-400">{an ? "AI 摘要" : "自动摘要"}</span>}>
              一句话概述
            </SectionTitle>
            <p className="text-[14.5px] leading-relaxed text-ink-800 dark:text-ink-100">{oneLine}</p>
          </section>
        )}

        {/* ---------------- ④–⑧ AI 分析与判断（视觉上明显区别于正文） ---------------- */}
        {an ? (
          <section className="mt-4">
            <div className="flex items-center gap-1.5 mb-1">
              <AiTag />
              <span className="text-3xs text-ink-400">
                以下为 AI 分析结论，左侧墨绿色条标记，与下方原文正文区分
              </span>
            </div>

            {an.key_facts?.length > 0 && (
              <AiBlock title={<>核心事实（原文有依据）</>}>
                <ul className="list-disc pl-5 space-y-1">
                  {an.key_facts.map((f, i) => <li key={i}>{f}</li>)}
                </ul>
              </AiBlock>
            )}

            {an.key_numbers?.length > 0 && (
              <AiBlock title="关键数字与时间">
                <div className="flex flex-wrap gap-1.5">
                  {an.key_numbers.map((n, i) => <span key={i} className="chip font-mono">{n}</span>)}
                </div>
              </AiBlock>
            )}

            {an.why_matters && (
              <AiBlock title="为什么重要">
                <p>{an.why_matters}</p>
              </AiBlock>
            )}

            {an.potential_impact && (
              <AiBlock title={<>潜在影响 <span className="text-signal-high">（AI 推断）</span></>}>
                <p>{an.potential_impact}</p>
              </AiBlock>
            )}

            {an.uncertainties && (
              <section className="my-2 rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-2">
                <div className="text-3xs font-semibold uppercase tracking-wider text-ink-500 mb-1">
                  不确定性
                </div>
                <p className="text-2xs leading-relaxed text-ink-500 dark:text-ink-400">{an.uncertainties}</p>
              </section>
            )}

            {an.evidence_quotes?.length > 0 && (
              <AiBlock title="原文证据（引用原文原句）" tone="quote">
                <ul className="space-y-1.5">
                  {an.evidence_quotes.map((q, i) => (
                    <li key={i} className="border-l-2 border-ink-300 dark:border-ink-600 pl-2 text-2xs
                      text-ink-600 dark:text-ink-300 italic">{q}</li>
                  ))}
                </ul>
              </AiBlock>
            )}

            <details className="mt-2 text-2xs text-ink-500">
              <summary className="cursor-pointer text-3xs text-ink-400 hover:text-ink-600">
                评分与模型细节（{an.model ?? "—"} / {an.prompt_version ?? "—"}）
              </summary>
              <div className="mt-1 space-y-1">
                {an.score_reason && <div>{an.score_reason}</div>}
                <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
                  {Object.entries(an.dimensions).map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between text-3xs">
                      <span className="text-ink-400">{dimLabel(k)}</span>
                      <span className="font-mono">{v === null ? "—" : Math.round(v)}</span>
                    </div>
                  ))}
                </div>
                <div className="flex flex-wrap gap-2 text-3xs text-ink-400">
                  <span>分析时间：{timeAgo(an.analyzed_at)}</span>
                  <span>tokens：{an.tokens_in}/{an.tokens_out}</span>
                  <span>成本：${(an.cost_usd ?? 0).toFixed(4)}</span>
                </div>
              </div>
            </details>
          </section>
        ) : (
          <div className="mt-4 rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-2.5 text-2xs text-ink-500 leading-relaxed">
            这条信息还没有 AI 分析（处理状态：{data.processing_status}）。
            下方只有原文正文与规则判定的价值层级，没有用模型推断填补内容。
            {data.processing_status === "NEW" && " 可在「采集管理」运行 AI 分析；未配置模型时不会调用。"}
          </div>
        )}

        {/* ---------------- 价值判定依据（规则，可解释） ---------------- */}
        {val?.detail?.reasons?.length || val?.detail?.global_importance != null ? (
          <details className="mt-3 rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900 px-2.5 py-2">
            <summary className="cursor-pointer text-3xs font-semibold uppercase tracking-wider text-ink-500">
              为什么是 {tier ?? "—"} 级（规则判定依据）
            </summary>
            <div className="mt-1.5 text-2xs text-ink-500 leading-relaxed">
              {tier && <div className="mb-1">{VALUE_TIER_DESC[tier] ?? ""}</div>}
              <ul className="list-disc pl-4 space-y-0.5">
                {(val?.detail?.reasons ?? []).map((r, i) => <li key={i}>{r}</li>)}
              </ul>
              <div className="mt-1.5 flex flex-wrap gap-2 text-3xs text-ink-400">
                <span>全球重要性 {fmtN(val?.global_importance)}</span>
                <span>专业重要性 {fmtN(val?.domain_importance)}</span>
                <span>完整性 {fmtN(val?.completeness)}</span>
                <span>规则置信 {val?.rule_confidence != null ? `${Math.round(val.rule_confidence * 100)}%` : "—"}</span>
                <span>判定方式 {val?.assess_method ?? "—"}</span>
                <span>判定时间 {val?.assessed_at ? timeAgo(val.assessed_at) : "—"}</span>
              </div>
              {val?.detail && (
                <div className="mt-1 grid grid-cols-2 gap-x-4 gap-y-0.5 sm:grid-cols-3 text-3xs">
                  {(["impact_scope", "novelty", "evidence_value", "long_term_impact", "uniqueness", "completeness"] as const)
                    .map((k) => (
                      <div key={k} className="flex items-center justify-between">
                        <span className="text-ink-400">{dimLabel(k)}</span>
                        <span className="font-mono">{fmtN(val.detail?.[k] ?? null)}</span>
                      </div>
                    ))}
                </div>
              )}
            </div>
          </details>
        ) : null}

        {/* ---------------- ⑨ 完整正文（纯阅读样式） ---------------- */}
        <section className="mt-6">
          <SectionTitle extra={
            <span className="text-3xs text-ink-400">
              原文正文 · {data.extraction_status === "ok" ? "提取完整" :
                data.extraction_status === "partial" ? "部分提取" : "提取失败"}
            </span>
          }>
            完整正文
          </SectionTitle>
          {body ? (
            <div className={`read-body ${fontCls}`}>{body}</div>
          ) : (
            <div className="rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-3 text-2xs text-ink-500">
              正文缺失（提取状态：{data.extraction_status}）。仅保留标题与来源，未用采集内容冒充正文。
              <a className="ml-1 underline" href={data.url} target="_blank" rel="noreferrer noopener">
                打开原文
              </a>
            </div>
          )}
        </section>

        {/* ---------------- ⑩ 相关与笔记 ---------------- */}
        {data.related.length > 0 && (
          <section className="mt-6">
            <SectionTitle extra={<span className="text-3xs text-ink-400">同一事件的其他来源（不删除任何一方）</span>}>
              相关内容
            </SectionTitle>
            <ul className="space-y-1.5">
              {data.related.map((r) => (
                <li key={r.article_id} className="text-2xs flex flex-wrap items-center gap-1">
                  <ValueTierBadge tier={r.value_tier} small />
                  <span className="text-ink-500">{r.publisher}</span>
                  <span className="text-ink-300">·</span>
                  <a className="underline decoration-ink-300 hover:decoration-current"
                    href={r.url} target="_blank" rel="noreferrer noopener">
                    {r.title_zh || r.title}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-6 mb-10">
          <SectionTitle>我的笔记</SectionTitle>
          <textarea className="input min-h-[90px] font-sans text-[13px]" value={note}
            placeholder="记录你的判断、疑问、后续跟进…"
            onChange={(e) => setNote(e.target.value)} onBlur={() => noteMut.mutate()} />
          <div className="mt-1 flex items-center gap-2 text-3xs text-ink-400">
            {noteMut.isPending ? "保存中…" : noteMut.isSuccess ? "已保存" : "失焦自动保存"}
            {data.channel?.tier_reason && <span>· 等级依据：{data.channel.tier_reason}</span>}
          </div>
        </section>
      </article>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <dt className="text-ink-400">{k}</dt>
      <dd className="text-ink-600 dark:text-ink-300 truncate">{v}</dd>
    </div>
  );
}

function fmtN(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return n.toFixed(0);
}

function dimLabel(k: string): string {
  const m: Record<string, string> = {
    impact_scope: "影响范围", novelty: "新颖性", evidence_value: "证据价值",
    long_term_impact: "长期影响", uniqueness: "独特性", timeliness: "时效性",
    user_relevance: "相关度", completeness: "完整性", confidence: "置信度",
  };
  return m[k] ?? k;
}
