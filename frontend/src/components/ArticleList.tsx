import { ArticleCard } from "../types";
import { Highlight, ScoreBadge, TierBadge, timeAgo } from "./ui";

export default function ArticleList({
  items, selectedId, onSelect, query, dense = false,
}: {
  items: ArticleCard[];
  selectedId?: number | null;
  onSelect: (id: number) => void;
  query?: string;
  dense?: boolean;
}) {
  if (!items.length) return null;
  return (
    <ul className="divide-y divide-ink-100 dark:divide-ink-800">
      {items.map((a) => {
        const active = selectedId === a.article_id;
        const title = a.title_zh || a.title || "（无标题）";
        const isDup = a.duplicate_of !== null;
        return (
          <li key={a.article_id}>
            <button
              onClick={() => onSelect(a.article_id)}
              className={`w-full text-left px-3 ${dense ? "py-2" : "py-2.5"} transition-colors
                ${active ? "bg-accent-mute/70 dark:bg-accent/10" : "hover:bg-ink-50 dark:hover:bg-ink-900"}
                ${a.read ? "opacity-70" : ""}`}
            >
              <div className="flex items-start gap-2">
                <span className={`mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full
                  ${a.read ? "bg-transparent" : "bg-accent"}`} />
                <div className="min-w-0 flex-1">
                  <div className={`text-[13.5px] leading-snug font-medium text-ink-800
                    dark:text-ink-100 ${a.read ? "font-normal" : ""}`}>
                    <Highlight text={title} query={query} />
                  </div>
                  {a.title_zh && a.title && !dense && (
                    <div className="mt-0.5 truncate text-2xs text-ink-400">{a.title}</div>
                  )}
                  {!dense && a.summary && (
                    <div className="mt-1 line-clamp-2 text-2xs leading-relaxed text-ink-500 dark:text-ink-400">
                      {a.summary}
                    </div>
                  )}
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-3xs text-ink-400">
                    <span className="font-medium text-ink-500 dark:text-ink-300">
                      {a.publisher ?? "未知机构"}
                    </span>
                    <span>·</span>
                    <span title={a.published_at ?? ""}>{timeAgo(a.published_at)}</span>
                    {a.domain && (<><span>·</span><span>{a.domain}</span></>)}
                    <TierBadge tier={a.tier} />
                    <ScoreBadge score={a.score} reason={a.score_reason} />
                    {a.needs_verification && <span className="chip text-amber-600 border-amber-400/50">待核实</span>}
                    {a.starred && <span className="chip text-amber-600 border-amber-400/50">★</span>}
                    {isDup && <span className="chip text-ink-400">重复</span>}
                    {a.relation_group && <span className="chip text-ink-400">相关组</span>}
                    {a.extraction_status === "failed" && (
                      <span className="chip text-ink-400" title="正文提取失败，仅保留标题与来源">正文缺失</span>
                    )}
                    {a.processing_status === "NEW" && (
                      <span className="chip text-ink-400">待分析</span>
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
