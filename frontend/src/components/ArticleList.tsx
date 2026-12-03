import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { ArticleDetail } from "../types";
import { CONTENT_STATE_META, contentStateOf } from "../lib/materialView";
import clsx from "clsx";
import { ArticleCard } from "../types";
import { ContentKindChip, ContentStateChip, Highlight, TimeStateChip, ValueTierBadge } from "./ui";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import { sourceTierMeta } from "../lib/labels";
import { contentStateOfCard } from "../lib/materialView";

export type Density = "compact" | "summary";

function InlinePreview({ id, openArticle }: { id: number; openArticle: () => void }) {
  const detail = useQuery<ArticleDetail>({ queryKey: ["article", id], queryFn: () => api.article(id) });
  if (detail.isError) return <button className="btn m-2" onClick={() => detail.refetch()}>预览加载失败，重试</button>;
  if (!detail.data) return <p className="p-3 text-xs" role="status">正在读取预览…</p>;
  const article = detail.data;
  const state = contentStateOf(article);
  const canQuote = ["FULL", "PARTIAL", "STRUCTURED", "SUMMARY_ONLY"].includes(state);
  const excerpt = cleanSummary((canQuote && article.clean_content) || article.summary || "", 440);
  return (
    <section className="inline-excerpt" aria-label="文章预览">
      <span className="excerpt-label">{CONTENT_STATE_META[state].label}</span>
      <p>{excerpt || "暂时没有可预览的文字，可打开原文查看。"}</p>
      <div className="flex gap-4">
        <button type="button" onClick={openArticle}>打开阅读与笔记 →</button>
        {article.url && <a href={article.url} target="_blank" rel="noreferrer">查看原文 ↗</a>}
      </div>
    </section>
  );
}

export default function ArticleList({
  items,
  selectedId,
  onSelect,
  query,
  density = "summary",
  onPreview,
}: {
  items: ArticleCard[];
  selectedId?: number | null;
  onSelect: (id: number) => void;
  query?: string;
  density?: Density;
  onPreview?: () => void;
}) {
  const [previewId, setPreviewId] = useState<number | null>(null);
  if (!items.length) return null;
  const compact = density === "compact";

  return (
    <ul className="divide-y divide-slate-200/70 dark:divide-slate-800">
      {items.map((a) => {
        const active = selectedId === a.article_id;
        const primaryTitle = cleanTitle(a.title_zh || a.title, "（无标题）");
        const origTitle = a.title_zh && a.title ? cleanTitle(a.title) : "";
        const rawSummary = cleanSummary(a.summary, 220);
        const showSummary =
          !compact &&
          Boolean(rawSummary) &&
          rawSummary !== primaryTitle &&
          rawSummary !== origTitle;
        const isDup = a.duplicate_of !== null;
        const pubUnknown = !a.published_at || a.time_state === "UNKNOWN_DATE";
        const pubTimeText = pubUnknown
          ? "发布日期未载明"
          : formatRelativeShanghai(a.published_at, { fallback: "发布日期未载明" });
        const pubTitleTooltip = pubUnknown
          ? "原网页未标注可靠发布日期（绝不用采集时间冒充发布时间）"
          : `原文发布（北京时间 UTC+8）：${formatPrecisionDate(a.published_at, "EXACT")}`;
        const tierInfo = a.tier ? sourceTierMeta(a.tier) : null;

        return (
          <li
            key={a.article_id}
            className={onPreview ? "reading-entry" : undefined}
            id={`art-${a.article_id}`}
            data-testid="article-row"
            data-article-id={a.article_id}
            data-domain={a.domain ?? ""}
            data-extraction-status={a.extraction_status ?? ""}
            data-content-state={contentStateOfCard(a)}
            data-time-state={a.time_state ?? ""}
          >
            <button
              type="button"
              onClick={() => onSelect(a.article_id)}
              className={clsx(
                "w-full text-left px-3 transition-colors",
                compact ? "py-1.5" : "py-2.5",
                active
                  ? "bg-emerald-500/10 dark:bg-emerald-500/15 border-l-2 border-l-emerald-500"
                  : "hover:bg-slate-50 dark:hover:bg-slate-800/60",
                a.read && !active && "opacity-75",
              )}
            >
              <div className="flex items-start gap-2">
                <span
                  className={clsx(
                    "mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full",
                    a.read ? "bg-transparent" : "bg-emerald-500",
                  )}
                />
                <div className="min-w-0 flex-1">
                  <div
                    className={clsx(
                      "leading-snug text-slate-900 dark:text-slate-100",
                      compact ? "text-[13px] truncate" : "text-[13.5px]",
                      a.read ? "font-normal" : "font-medium",
                    )}
                  >
                    <Highlight text={primaryTitle} query={query} />
                  </div>
                  {!compact && origTitle && origTitle !== primaryTitle && (
                    <div className="mt-0.5 truncate font-serif text-[11px] text-slate-400 dark:text-slate-500">
                      {origTitle}
                    </div>
                  )}
                  {showSummary && (
                    <div className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-slate-500 dark:text-slate-400">
                      {rawSummary}
                    </div>
                  )}
                  <div className={clsx("mt-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                    <ValueTierBadge tier={a.value_tier} small />
                    <span className="chip" title={a.material_role_basis || "尚未核验材料角色"}>{a.material_role_label || "角色待核验"}</span>
                    {a.tier && (
                      <span className="chip" title={tierInfo?.desc}>
                        {a.tier}
                      </span>
                    )}
                    <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                    <ContentStateChip state={contentStateOfCard(a)} />
                    <span className="max-w-[150px] truncate font-medium text-slate-600 dark:text-slate-300">
                      {a.publisher ? cleanTitle(a.publisher) : "未知机构"}
                    </span>
                    <span className="text-slate-300 dark:text-slate-700">·</span>
                    <span
                      title={pubTitleTooltip}
                      className={clsx(
                        pubUnknown ? "text-slate-400 dark:text-slate-500 italic" : "font-mono",
                      )}
                    >
                      {pubTimeText}
                    </span>
                    <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                    {!compact && a.domain && (
                      <span className="text-slate-400 dark:text-slate-500">{a.domain}</span>
                    )}
                    {a.starred && (
                      <span className="chip border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300">
                        ★
                      </span>
                    )}
                    {isDup && <span className="chip text-slate-400">同源重复</span>}
                  </div>
                </div>
              </div>
            </button>
            {onPreview && (
              <button type="button" className="excerpt-toggle" aria-expanded={previewId === a.article_id}
                onClick={() => { onPreview(); setPreviewId(previewId === a.article_id ? null : a.article_id); }}>
                {previewId === a.article_id ? "收起预览 ↑" : "预览文章 ↓"}
              </button>
            )}
            {onPreview && previewId === a.article_id && <InlinePreview id={a.article_id} openArticle={() => onSelect(a.article_id)} />}
          </li>
        );
      })}
    </ul>
  );
}
