import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { playReadingSound } from "../lib/readingSound";
import { api } from "../api";
import { ArticleDetail } from "../types";
import {
  ContentKindChip,
  ContentStateChip,
  DomainMethodChip,
  Empty,
  ErrorBox,
  Loading,
  ScoreBadge,
  SectionTitle,
  TierBadge,
  TimeStateChip,
  ValueTierBadge,
} from "./ui";
import { EpistemicCallout, TimeSemanticsBar } from "./EvidenceBadge";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  decodeHtmlEntities,
  formatCredits,
  formatPercent,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import { CONTENT_STATE_META, contentStateOf } from "../lib/materialView";
import {
  EXTRACTION_STATUS_META,
  PROCESSING_STATUS_META,
  VALUE_TIER_DESC,
  getEnumMeta,
  languageLabel,
} from "../lib/labels";

type FontScale = "s" | "m" | "l";
type ReadWidth = "narrow" | "wide";
type FontStyle = "sans" | "serif";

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

export default function ArticleDetailPane({
  articleId,
  readingSound = false,
  onClose,
}: {
  articleId: number;
  readingSound?: boolean;
  onClose?: () => void;
}) {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery<ArticleDetail>({
    queryKey: ["article", articleId],
    queryFn: () => api.article(articleId),
  });
  const [note, setNote] = useState("");
  const [noteLoadedFor, setNoteLoadedFor] = useState<number | null>(null);
  const [findText, setFindText] = useState("");
  const [exportMsg, setExportMsg] = useState<string | null>(null);
  const [copyMsg, setCopyMsg] = useState<string | null>(null);
  const [font, setFont] = useState<FontScale>(() => readLS("iw-read-font", "m") as FontScale);
  const [fontStyle, setFontStyle] = useState<FontStyle>(
    () => readLS("iw-read-font-style", "sans") as FontStyle,
  );
  const [width, setWidth] = useState<ReadWidth>(() => readLS("iw-read-width", "narrow") as ReadWidth);
  const [immersive, setImmersive] = useState(false);
  const [showSourced, setShowSourced] = useState(false);

  const noteQ = useQuery({ queryKey: ["note", articleId], queryFn: () => api.note(articleId) });
  useEffect(() => {
    if (noteQ.data && noteLoadedFor !== articleId) {
      setNote(noteQ.data.content ?? "");
      setNoteLoadedFor(articleId);
    }
  }, [noteQ.data, articleId, noteLoadedFor]);

  const stateMut = useMutation({
    mutationFn: (patch: Record<string, unknown>) => api.setState(articleId, patch),
    onSuccess: (_, patch) => {
      if (patch.starred) playReadingSound(readingSound, true);
      qc.invalidateQueries({ queryKey: ["article", articleId] });
      qc.invalidateQueries({ queryKey: ["articles"] });
      qc.invalidateQueries({ queryKey: ["collections"] });
      qc.invalidateQueries({ queryKey: ["home"] });
    },
  });
  const noteMut = useMutation({
    mutationFn: () => api.saveNote(articleId, note),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["note", articleId] });
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });
  const exportMut = useMutation({
    mutationFn: () => api.exportArticle({ article_id: articleId, include_content: false }),
    onSuccess: (r: any) => {
      setExportMsg(
        r.written
          ? `已导出：${r.files?.[0] ?? ""}`
          : r.conflicts?.length
            ? "文件已存在，未覆盖（保护已有个人笔记）"
            : "未导出",
      );
    },
  });

  // 自动标记已读
  useEffect(() => {
    if (data && !data.read) stateMut.mutate({ read: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.article_id]);

  // 切换文章时重置局部提示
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

  const raw = decodeHtmlEntities(data?.clean_content ?? "");
  const { body, matchCount } = useMemo(() => {
    if (!raw) return { body: null, matchCount: 0 };
    if (!findText || findText.trim().length < 2) return { body: <>{raw}</>, matchCount: 0 };
    const needle = findText.trim();
    const re = new RegExp(`(${needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi");
    const parts = raw.split(re);
    const hit = parts.filter((p) => p.toLowerCase() === needle.toLowerCase()).length;
    return {
      body: (
        <>
          {parts.map((p, i) =>
            p.toLowerCase() === needle.toLowerCase() ? (
              <mark key={i}>{p}</mark>
            ) : (
              <span key={i}>{p}</span>
            ),
          )}
        </>
      ),
      matchCount: hit,
    };
  }, [raw, findText]);

  const copySelection = async () => {
    const sel = window.getSelection()?.toString() ?? "";
    if (!sel.trim()) {
      setCopyMsg("请先在正文里选中要复制的文字");
      return;
    }
    try {
      await navigator.clipboard.writeText(sel);
      setCopyMsg(`已复制 ${sel.length} 字`);
    } catch {
      setCopyMsg("浏览器未授权剪贴板，请使用 Ctrl+C");
    }
  };

  if (isLoading) return <Loading label="读取全文与分析档案…" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Empty title="未选择信息" hint="从左侧列表选择一条信息查看详情" />;

  const an = data.analysis;
  const val = data.value;
  const tm = data.time;
  const dom = data.domain_fields;
  const lang = data.language;
  const tier = val?.value_tier ?? data.value_tier ?? null;
  const mainTitle = cleanTitle(data.title_zh || data.title, "（无标题）");
  const origTitle = data.title_zh && data.title ? cleanTitle(data.title) : "";
  const rawOneLine = cleanSummary(an?.summary_one_line || data.summary || "");
  const oneLine =
    rawOneLine && rawOneLine !== mainTitle && rawOneLine !== origTitle ? rawOneLine : "";

  const widthCls = width === "wide" ? "max-w-[74rem]" : "max-w-[48rem]";
  const fontCls = font === "s" ? "read-body-s" : font === "l" ? "read-body-l" : "read-body-m";
  const fontFamilyCls = fontStyle === "serif" ? "read-body-serif" : "read-body-sans";

  const extractionMeta = getEnumMeta(EXTRACTION_STATUS_META, data.extraction_status, "提取状态未知");
  const processingMeta = getEnumMeta(PROCESSING_STATUS_META, data.processing_status, "状态未知");
  // ---- v0.6.2 正文三态：完整原文 / 仅摘要 / 正文缺失
  const contentState = contentStateOf({
    content_grade: data.content_grade,
    content_completeness: data.content_completeness ?? null,
    extraction_status: data.extraction_status,
    clean_content: data.clean_content,
  });
  const contentStateMeta = CONTENT_STATE_META[contentState];
  const sourceMeta = (data.source_metadata ?? {}) as Record<string, unknown>;
  const registrySourceId =
    (typeof sourceMeta.registry_source_id === "string" && sourceMeta.registry_source_id) ||
    (typeof data.registry_source_id === "string" && data.registry_source_id) ||
    null;
  const originalHost = (() => {
    try {
      return new URL(data.url).host;
    } catch {
      return data.url;
    }
  })();

  return (
    <div
      data-testid="article-detail"
      data-article-id={data.article_id}
      className={clsx(
        immersive
          ? "fixed inset-0 z-50 overflow-y-auto bg-slate-50 dark:bg-[#0B0F17]"
          : "h-full overflow-y-auto",
      )}
    >
      {/* ---------------- 工具条：字号、Cjk 衬线/无衬线、高亮查找、收藏与导出 ---------------- */}
      <div className="sticky top-0 z-10 border-b border-slate-200/90 bg-white/95 px-4 py-1.5 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
        <div className="flex flex-wrap items-center gap-1">
          <button
            type="button"
            className={clsx("btn btn-ghost !py-1", data.starred && "text-amber-600 dark:text-amber-300")}
            aria-pressed={Boolean(data.starred)}
            title="快速收藏（列表快捷键 s）"
            onClick={() => stateMut.mutate({ starred: !data.starred })}
          >
            {data.starred ? "★ 已收藏" : "☆ 收藏"}
          </button>
          <button
            type="button"
            className={clsx("btn btn-ghost !py-1", data.read_later && "btn-on")}
            onClick={() => stateMut.mutate({ read_later: !data.read_later })}
          >
            {data.read_later ? "移除稍后读" : "稍后阅读"}
          </button>
          <button
            type="button"
            className="btn btn-ghost !py-1"
            onClick={() => stateMut.mutate({ read: !data.read })}
          >
            {data.read ? "标为未读" : "标为已读"}
          </button>
          <button
            type="button"
            className="btn btn-ghost !py-1"
            onClick={() => stateMut.mutate({ not_interested: true })}
          >
            不感兴趣
          </button>

          <span className="mx-1 h-4 w-px bg-slate-200 dark:bg-slate-700" />

          {/* 字号 3 档 */}
          <div className="inline-flex items-center overflow-hidden rounded-md border border-slate-200 dark:border-slate-700">
            {(["s", "m", "l"] as FontScale[]).map((f, i) => (
              <button
                key={f}
                type="button"
                className={clsx(
                  "px-1.5 py-0.5 text-[10px] font-medium transition-colors",
                  font === f
                    ? "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-slate-950"
                    : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800",
                )}
                onClick={() => {
                  setFont(f);
                  writeLS("iw-read-font", f);
                }}
                title={`正文字号 ${["小", "中", "大"][i]}`}
              >
                {["小", "中", "大"][i]}
              </button>
            ))}
          </div>

          {/* CJK 字体切换：无衬线清晰 / 衬线书卷 */}
          <div className="inline-flex items-center overflow-hidden rounded-md border border-slate-200 dark:border-slate-700">
            {(
              [
                ["sans", "无衬线清晰"],
                ["serif", "衬线书卷"],
              ] as [FontStyle, string][]
            ).map(([st, label]) => (
              <button
                key={st}
                type="button"
                className={clsx(
                  "px-1.5 py-0.5 text-[10px] font-medium transition-colors whitespace-nowrap",
                  fontStyle === st
                    ? "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-slate-950"
                    : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800",
                )}
                onClick={() => {
                  setFontStyle(st);
                  writeLS("iw-read-font-style", st);
                }}
              >
                {label}
              </button>
            ))}
          </div>

          {/* 阅读宽度 */}
          <div className="hidden sm:inline-flex items-center overflow-hidden rounded-md border border-slate-200 dark:border-slate-700">
            {(["narrow", "wide"] as ReadWidth[]).map((w) => (
              <button
                key={w}
                type="button"
                className={clsx(
                  "px-1.5 py-0.5 text-[10px] font-medium transition-colors",
                  width === w
                    ? "bg-emerald-600 text-white dark:bg-emerald-500 dark:text-slate-950"
                    : "text-slate-500 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800",
                )}
                onClick={() => {
                  setWidth(w);
                  writeLS("iw-read-width", w);
                }}
                title={w === "narrow" ? "舒适窄栏（48rem）" : "宽栏对照（74rem）"}
              >
                {w === "narrow" ? "窄" : "宽"}
              </button>
            ))}
          </div>

          <button
            type="button"
            className={clsx("btn btn-ghost !py-1", immersive && "btn-on")}
            onClick={() => setImmersive((v) => !v)}
            title="沉浸式全屏阅读（Esc 退出）"
          >
            {immersive ? "退出沉浸" : "沉浸阅读"}
          </button>

          <div className="ml-auto flex items-center gap-1">
            <input
              className="input !w-36 !py-0.5 text-[11px]"
              placeholder="正文关键词/引语高亮…"
              value={findText}
              onChange={(e) => setFindText(e.target.value)}
            />
            {findText.trim().length >= 2 && (
              <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                {matchCount} 处
              </span>
            )}
            <button
              type="button"
              className="btn btn-ghost !py-0.5 !px-1.5 text-[11px]"
              onClick={copySelection}
              title="复制正文选中内容"
            >
              复制选中
            </button>
            <button
              type="button"
              className="btn btn-ghost !py-0.5 !px-1.5 text-[11px]"
              onClick={() => exportMut.mutate()}
              disabled={exportMut.isPending}
            >
              {exportMut.isPending ? "导出中…" : "导出 MD"}
            </button>
            <a
              className="btn btn-ghost !py-0.5 !px-1.5 text-[11px]"
              href={data.url}
              target="_blank"
              rel="noreferrer noopener"
            >
              原文 ↗
            </a>
            {onClose && (
              <button
                type="button"
                className="btn btn-ghost !py-0.5 !px-1.5 text-[11px]"
                onClick={onClose}
              >
                关闭
              </button>
            )}
          </div>
        </div>
        {(exportMsg || copyMsg) && (
          <div className="mt-1 flex flex-wrap gap-3 text-[11px] text-emerald-700 dark:text-emerald-300">
            {exportMsg && <span>{exportMsg}</span>}
            {copyMsg && <span>{copyMsg}</span>}
          </div>
        )}
      </div>

      <article className={clsx("mx-auto px-5 py-5", widthCls)}>
        {/* ---------------- ① 标题区 ---------------- */}
        <h1 className="text-[19px] font-semibold leading-snug text-slate-900 dark:text-slate-50">
          {mainTitle}
        </h1>
        {origTitle && origTitle !== mainTitle && (
          <div className="mt-1 font-serif text-sm leading-snug text-slate-500 dark:text-slate-400">
            {origTitle}
          </div>
        )}

        {/* ---------------- ② 机构 / 价值层级 / 语义标签 ---------------- */}
        <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-slate-500 dark:text-slate-400">
          <span>
            机构：
            <b className="font-medium text-slate-800 dark:text-slate-200">
              {data.publisher?.name ? cleanTitle(data.publisher.name) : "未知"}
            </b>
            {data.publisher?.type && (
              <span className="text-slate-400">（{data.publisher.type}）</span>
            )}
          </span>
          <span className={TABULAR_NUM_CLASS}>文章 #{data.article_id}</span>
        </div>

        <div className="mt-2 flex flex-wrap items-center gap-1.5">
          <ValueTierBadge tier={tier} desc={val?.value_tier_zh} />
          <span className="chip" title={data.material_role_basis || "尚未核验材料角色"}>{data.material_role_label || "角色待核验"}</span>
          <ContentKindChip kind={val?.content_kind ?? data.content_kind} label={val?.content_kind_zh} />
          <TimeStateChip
            state={tm?.time_state ?? data.time_state}
            reason={tm?.time_state_reason ?? data.time_state_reason}
          />
          <TierBadge tier={data.tier} />
          {data.channel && <span className="chip">{cleanTitle(data.channel.name)}</span>}
          {data.needs_verification && (
            <span className="chip border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300">
              待核实
            </span>
          )}
          <ScoreBadge
            score={an?.importance_score ?? data.score}
            reason={an?.score_reason ?? data.score_reason}
            confidence={an?.confidence ?? data.confidence}
          />
          <ContentStateChip state={contentState} reason={contentStateMeta.desc} />
        </div>

        {/* 出处一步可达：原文链接 + 登记来源（注册中心详情） */}
        <div
          data-testid="provenance-bar"
          className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400"
        >
          <span>
            原文：
            <a
              data-testid="source-link"
              href={data.url}
              target="_blank"
              rel="noreferrer noopener"
              title={data.url}
              className="max-w-[38rem] truncate break-all align-bottom font-mono text-emerald-700 underline decoration-emerald-500/40 hover:decoration-current dark:text-emerald-400"
            >
              {data.url}
            </a>
          </span>
          <span className="text-slate-400 dark:text-slate-500">站点：{originalHost}</span>
          {registrySourceId ? (
            <Link
              data-testid="registry-link"
              to={`/sources/registry/${encodeURIComponent(registrySourceId)}`}
              className="font-mono text-emerald-700 underline decoration-emerald-500/40 hover:decoration-current dark:text-emerald-400"
              title="打开该材料在信息源注册中心的治理详情"
            >
              登记来源 {registrySourceId} ↗
            </Link>
          ) : (
            <span data-testid="registry-link-missing" className="text-slate-400 dark:text-slate-500">
              登记来源：此条非注册中心采集链路入库
            </span>
          )}
        </div>

        {/* ---------------- ⑨ 正文：完整原文 / 仅摘要 / 正文缺失（三态，不误导） ---------------- */}
        <section className="mt-6">
          <SectionTitle
            extra={
              <span className="text-[11px] text-slate-400" data-testid="content-state-extra">
                {contentState === "FULL"
                  ? `原文正文 · ${extractionMeta.label}`
                  : `${contentStateMeta.label} · ${extractionMeta.label}`}
              </span>
            }
          >
            {contentState === "FULL"
              ? "完整原文"
              : contentState === "SUMMARY_ONLY"
                ? "可用内容（仅摘要，非全文）"
                : contentStateMeta.label}
          </SectionTitle>

          {contentState === "SUMMARY_ONLY" && (
            <div
              data-testid="summary-only-notice"
              className="mb-2 rounded-lg border border-amber-500/35 bg-amber-50/70 px-3 py-2 text-xs leading-relaxed text-amber-800 dark:border-amber-400/30 dark:bg-amber-950/25 dark:text-amber-300"
            >
              本条只抓到摘要/节选，未获取到可通读正文，因此不以「完整正文」呈现；结论请回到原文核对。
            </div>
          )}

          {body && contentState !== "SUMMARY_ONLY" ? (
            <div data-testid="content-body" className={clsx("read-body", fontCls, fontFamilyCls)}>
              {body}
            </div>
          ) : contentState === "SUMMARY_ONLY" ? (
            <div data-testid="content-summary">
              {oneLine && (
                <p className="text-[14.5px] leading-relaxed text-slate-800 dark:text-slate-100">{oneLine}</p>
              )}
              {body && (
                <div className={clsx("read-body mt-2", fontCls, fontFamilyCls)}>{body}</div>
              )}
            </div>
          ) : (
            <div
              data-testid="content-missing"
              className="rounded-lg border border-dashed border-slate-300 px-3.5 py-3 text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400"
            >
              正文暂未获取（{extractionMeta.label}）。系统仅保留标题与出处，未做任何编造。
              <a
                className="ml-1.5 text-emerald-700 underline dark:text-emerald-400"
                href={data.url}
                target="_blank"
                rel="noreferrer noopener"
              >
                打开原文 ↗
              </a>
            </div>
          )}
        </section>

        {/* 五维时间语义栏（统一 UTC+8，未知绝不伪造） */}
        <div className="mt-3">
          <TimeSemanticsBar
            variant="full"
            published_at={tm?.published_at ?? data.published_at}
            published_precision={tm?.published_at ? "EXACT" : "UNKNOWN"}
            updated_at={tm?.updated_at}
            discovered_at={tm?.first_seen_at}
            collected_at={tm?.collected_at ?? data.collected_at}
            ingested_at={tm?.ingested_at}
            time_state={tm?.time_state ?? data.time_state}
            time_state_reason={tm?.time_state_reason ?? data.time_state_reason}
          />
        </div>

        {data.publisher?.interest_note && (
          <div className="mt-2.5 rounded-md border border-amber-500/35 bg-amber-50/70 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/25 dark:text-amber-300">
            <span className="font-semibold">利益相关提示：</span>
            {data.publisher.interest_note}
          </div>
        )}

        {/* ---------------- 判定与来源元数据折叠 ---------------- */}
        <div className="mt-3 rounded-lg border border-slate-200/90 bg-white dark:border-slate-800 dark:bg-slate-900/70">
          <button
            type="button"
            className="flex w-full items-center justify-between px-3 py-2 text-left"
            onClick={() => setShowSourced((v) => !v)}
          >
            <span className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              判定与来源溯源（时间 · 领域 · 语种）
            </span>
            <span className="text-[11px] text-slate-400">{showSourced ? "收起" : "展开"}</span>
          </button>
          {showSourced && (
            <div className="grid gap-3 border-t border-slate-100 px-3 py-2.5 text-[11px] md:grid-cols-3 dark:border-slate-800">
              <div>
                <div className="label mb-1">时间判定</div>
                <div className="leading-relaxed text-slate-600 dark:text-slate-300">
                  {tm?.time_state_reason ?? data.time_state_reason ?? "标准时间窗口判定"}
                </div>
                <dl className="mt-1.5 space-y-0.5 text-slate-400">
                  <Row
                    k="预定发布"
                    v={tm?.scheduled_publish_at ? formatPrecisionDate(tm.scheduled_publish_at, "EXACT") : "—"}
                  />
                  <Row
                    k="AI 分析时间"
                    v={tm?.analyzed_at ? formatRelativeShanghai(tm.analyzed_at) : "尚未分析"}
                  />
                </dl>
              </div>
              <div>
                <div className="label mb-1">领域归属</div>
                <dl className="space-y-0.5">
                  <Row k="内容判定" v={dom?.content_domain ?? data.domain ?? "—"} />
                  <Row k="机构主域" v={dom?.publisher_domain ?? data.publisher_domain ?? "—"} />
                  <Row k="渠道栏目" v={dom?.channel_domain ?? data.channel_domain ?? "—"} />
                </dl>
                <div className="mt-1.5 flex flex-wrap items-center gap-1">
                  <DomainMethodChip method={dom?.domain_method ?? data.domain_method} />
                  {typeof (dom?.domain_confidence ?? data.domain_confidence) === "number" && (
                    <span className={clsx("chip", TABULAR_NUM_CLASS)}>
                      置信 {formatPercent(dom?.domain_confidence ?? data.domain_confidence, { isRatio: true })}
                    </span>
                  )}
                </div>
              </div>
              <div>
                <div className="label mb-1">语种与提取</div>
                <dl className="space-y-0.5">
                  <Row k="原文语种" v={languageLabel(lang?.original)} />
                  <Row k="中文标题" v={lang ? (lang.title_zh_present ? "已译出" : "缺失") : "—"} />
                  <Row k="正文提取" v={extractionMeta.label} />
                  <Row k="处理状态" v={processingMeta.label} />
                </dl>
              </div>
            </div>
          )}
        </div>

        {/* ---------------- ③ 一句话概述 ---------------- */}
        {oneLine && (
          <section className="mt-4">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">{an ? "AI 提炼概述" : "自动摘要"}</span>}>
              核心概述
            </SectionTitle>
            <p className="text-[14.5px] leading-relaxed text-slate-800 dark:text-slate-100">{oneLine}</p>
          </section>
        )}

        {/* ---------------- ④ AI 结构化 L2/L3 洞察（明确隔离标记） ---------------- */}
        {an ? (
          <section className="mt-4 space-y-2.5">
            <EpistemicCallout
              kind="ai_synthesis"
              title="AI 结构化归纳与 L2/L3 分析（模型提炼，核实时请对照下方一手引语与正文）"
              badgeExtra={
                <span className={clsx("font-mono text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                  {an.model ?? "—"} · {an.prompt_version ?? "—"}
                </span>
              }
            >
              <div className="space-y-2.5">
                {an.key_facts?.length > 0 && (
                  <div>
                    <div className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      核心事实要点
                    </div>
                    <ul className="list-disc space-y-1 pl-5">
                      {an.key_facts.map((f, i) => (
                        <li key={i}>{cleanSummary(f)}</li>
                      ))}
                    </ul>
                  </div>
                )}

                {an.key_numbers?.length > 0 && (
                  <div>
                    <div className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-1">
                      关键量化数字
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {an.key_numbers.map((n, i) => (
                        <span key={i} className={clsx("chip font-mono", TABULAR_NUM_CLASS)}>
                          {n}
                        </span>
                      ))}
                    </div>
                  </div>
                )}

                {an.why_matters && (
                  <div>
                    <div className="text-[11px] font-semibold text-slate-600 dark:text-slate-300 mb-0.5">
                      为什么重要
                    </div>
                    <p>{cleanSummary(an.why_matters)}</p>
                  </div>
                )}

                {an.potential_impact && (
                  <div>
                    <div className="text-[11px] font-semibold text-amber-700 dark:text-amber-300 mb-0.5">
                      潜在影响推断（非已发生事实）
                    </div>
                    <p>{cleanSummary(an.potential_impact)}</p>
                  </div>
                )}

                {an.uncertainties && (
                  <div className="rounded border border-dashed border-slate-300/80 px-2.5 py-2 text-xs text-slate-600 dark:border-slate-700 dark:text-slate-300">
                    <span className="font-semibold">不确定性与局限：</span>
                    {cleanSummary(an.uncertainties)}
                  </div>
                )}
              </div>
            </EpistemicCallout>

            {an.evidence_quotes?.length > 0 && (
              <EpistemicCallout kind="verified_quote" title="原文证据摘录（原句对照）">
                <ul className="space-y-1.5">
                  {an.evidence_quotes.map((q, i) => (
                    <li
                      key={i}
                      className="border-l-2 border-emerald-500/40 pl-2.5 font-serif text-xs italic text-slate-700 dark:text-slate-200"
                    >
                      “{q}”
                    </li>
                  ))}
                </ul>
              </EpistemicCallout>
            )}

            <details className="text-xs text-slate-500 dark:text-slate-400">
              <summary className="cursor-pointer text-[11px] hover:text-slate-700 dark:hover:text-slate-200">
                查看评分维度与模型开销明细
              </summary>
              <div className="mt-2 space-y-1.5 rounded-lg border border-slate-200/80 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
                {an.score_reason && <div className="text-xs">{an.score_reason}</div>}
                <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
                  {Object.entries(an.dimensions || {}).map(([k, v]) => (
                    <div key={k} className="flex items-center justify-between text-[11px]">
                      <span className="text-slate-400">{dimLabel(k)}</span>
                      <span className={clsx("font-mono", TABULAR_NUM_CLASS)}>
                        {v === null ? "—" : Math.round(v)}
                      </span>
                    </div>
                  ))}
                </div>
                <div className={clsx("flex flex-wrap gap-3 pt-1 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                  <span>分析：{an.analyzed_at ? formatRelativeShanghai(an.analyzed_at) : "—"}</span>
                  <span>
                    tokens：{an.tokens_in ?? 0} / {an.tokens_out ?? 0}
                  </span>
                  <span>
                    模型花费：{formatCredits(an.cost_usd, { showUnit: false, digits: 4 }).text}
                  </span>
                </div>
              </div>
            </details>
          </section>
        ) : (
          <div className="mt-4 rounded-lg border border-dashed border-slate-300 px-3 py-2.5 text-xs leading-relaxed text-slate-500 dark:border-slate-700 dark:text-slate-400">
            此文章尚未运行 AI 深度分析（处理状态：{processingMeta.label}）。下方仅呈现客观原文与规则级价值判定，绝不用模型记忆补写摘要。
          </div>
        )}

        {/* ---------------- 规则判定依据 ---------------- */}
        {val?.detail?.reasons?.length || val?.detail?.global_importance != null ? (
          <details className="mt-3 rounded-lg border border-slate-200/90 bg-white px-3 py-2 dark:border-slate-800 dark:bg-slate-900/70">
            <summary className="cursor-pointer text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              价值层级 {tier ?? "—"} 规则判定依据
            </summary>
            <div className="mt-2 space-y-1.5 text-xs text-slate-600 dark:text-slate-300">
              {tier && <div className="text-slate-500 dark:text-slate-400">{VALUE_TIER_DESC[tier] ?? ""}</div>}
              <ul className="list-disc space-y-0.5 pl-4">
                {(val?.detail?.reasons ?? []).map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
              <div className={clsx("flex flex-wrap gap-3 pt-1 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                <span>全球重要性 {fmtN(val?.global_importance)}</span>
                <span>专业重要性 {fmtN(val?.domain_importance)}</span>
                <span>完整性 {fmtN(val?.completeness)}</span>
                <span>
                  置信度{" "}
                  {val?.rule_confidence != null
                    ? formatPercent(val.rule_confidence, { isRatio: true })
                    : "—"}
                </span>
              </div>
            </div>
          </details>
        ) : null}

        {/* ---------------- ⑩ 相关来源与个人笔记 ---------------- */}
        {data.related.length > 0 && (
          <section className="mt-6">
            <SectionTitle extra={<span className="text-[11px] text-slate-400">同事件其他报道</span>}>
              交叉对照来源
            </SectionTitle>
            <ul className="space-y-1.5">
              {data.related.map((r) => (
                <li key={r.article_id} className="flex flex-wrap items-center gap-1.5 text-xs">
                  <ValueTierBadge tier={r.value_tier} small />
                  <span className="text-slate-500 dark:text-slate-400">{r.publisher}</span>
                  <span className="text-slate-300 dark:text-slate-700">·</span>
                  <a
                    className="text-slate-700 underline decoration-slate-300 hover:decoration-current dark:text-slate-200"
                    href={r.url}
                    target="_blank"
                    rel="noreferrer noopener"
                  >
                    {cleanTitle(r.title_zh || r.title)}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-6 mb-10 rounded-lg border border-slate-200/90 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900">
          <SectionTitle extra={<span className="text-[11px] text-slate-400">人工研判区 · 导出时独立保留</span>}>
            我的研究笔记
          </SectionTitle>
          <textarea
            data-testid="note-textarea"
            className="input min-h-[96px] font-sans text-[13px]"
            value={note}
            placeholder="记录你的判断、疑问、后续核实线索…"
            onChange={(e) => setNote(e.target.value)}
            onBlur={() => noteMut.mutate()}
          />
          <div className="mt-1.5 flex items-center justify-between gap-2 text-[11px] text-slate-400">
            <span data-testid="note-status">
              {noteMut.isPending ? "保存中…" : noteMut.isSuccess ? "已保存至本地笔记库" : "失焦自动保存"}
              {data.channel?.tier_reason && ` · 渠道依据：${data.channel.tier_reason}`}
            </span>
            <button
              data-testid="note-save"
              type="button"
              className="btn !py-0.5 !px-2 text-[11px]"
              onClick={() => noteMut.mutate()}
              disabled={noteMut.isPending}
            >
              保存笔记
            </button>
          </div>
        </section>
      </article>
    </div>
  );
}

function Row({ k, v }: { k: string; v: string }) {
  return (
    <div className="flex items-baseline justify-between gap-2">
      <dt className="shrink-0 text-slate-400">{k}</dt>
      <dd className="truncate text-right text-slate-700 dark:text-slate-200">{v}</dd>
    </div>
  );
}

function fmtN(n?: number | null): string {
  if (n === null || n === undefined) return "—";
  return n.toFixed(0);
}

function dimLabel(k: string): string {
  const m: Record<string, string> = {
    impact_scope: "影响范围",
    novelty: "新颖性",
    evidence_value: "证据价值",
    long_term_impact: "长期影响",
    uniqueness: "独特性",
    timeliness: "时效性",
    user_relevance: "相关度",
    completeness: "完整性",
    confidence: "置信度",
  };
  return m[k] ?? k;
}
