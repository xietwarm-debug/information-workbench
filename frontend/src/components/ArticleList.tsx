import { ArticleCard } from "../types";
import { ContentKindChip, Highlight, TimeStateChip, ValueTierBadge, timeAgo } from "./ui";

export type Density = "compact" | "summary";

export default function ArticleList({
  items, selectedId, onSelect, query, density = "summary",
}: {
  items: ArticleCard[];
  selectedId?: number | null;
  onSelect: (id: number) => void;
  query?: string;
  density?: Density;
}) {
  if (!items.length) return null;
  const compact = density === "compact";
  return (
    <ul className="divide-y divide-ink-100 dark:divide-ink-800">
      {items.map((a) => {
        const active = selectedId === a.article_id;
        const title = a.title_zh || a.title || "（无标题）";
        const isDup = a.duplicate_of !== null;
        return (
          <li key={a.article_id} id={`art-${a.article_id}`}>
            <button
              onClick={() => onSelect(a.article_id)}
              className={`w-full text-left px-3 ${compact ? "py-1.5" : "py-2.5"} transition-colors
                ${active ? "bg-accent-mute/70 dark:bg-accent/10" : "hover:bg-ink-50 dark:hover:bg-ink-900"}
                ${a.read ? "opacity-70" : ""}`}
            >
              <div className="flex items-start gap-2">
                <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full
                  ${a.read ? "bg-transparent" : "bg-accent"}`} />
                <div className="min-w-0 flex-1">
                  <div className={`leading-snug font-medium text-ink-800 dark:text-ink-100
                    ${compact ? "text-[13px] truncate" : "text-[13.5px]"} ${a.read ? "font-normal" : ""}`}>
                    <Highlight text={title} query={query} />
                  </div>
                  {!compact && a.title_zh && a.title && (
                    <div className="mt-0.5 truncate text-2xs text-ink-400 font-serif">{a.title}</div>
                  )}
                  {!compact && a.summary && (
                    <div className="mt-1 line-clamp-2 text-2xs leading-relaxed text-ink-500 dark:text-ink-400">
                      {a.summary}
                    </div>
                  )}
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-3xs text-ink-400">
                    <ValueTierBadge tier={a.value_tier} small />
                    <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                    <span className="font-medium text-ink-500 dark:text-ink-300 truncate max-w-[160px]">
                      {a.publisher ?? "未知机构"}
                    </span>
                    <span>·</span>
                    <span title={a.published_at ?? ""}>{timeAgo(a.published_at)}</span>
                    <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                    {!compact && a.domain && <span>{a.domain}</span>}
                    {a.starred && <span className="chip text-amber-600 border-amber-400/50">★</span>}
                    {isDup && <span className="chip text-ink-400">重复</span>}
                    {a.extraction_status === "failed" && (
                      <span className="chip text-ink-400" title="正文提取失败，仅保留标题与来源">正文缺失</span>
                    )}
                  </div>
                </div>
              </div>
            </button>
          </li>
        );
      })}
    </ul>
  );
}
