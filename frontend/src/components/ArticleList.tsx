import { originalMaterialLabel } from "../lib/materialView";
import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "../api";
import type { ArticleCard, ArticleDetail } from "../types";
import { CONTENT_STATE_META, contentStateOfCard, contentStateOf } from "../lib/materialView";
import { cleanSummary, cleanTitle, formatPrecisionDate } from "../lib/format";
import { playReadingSound, soundEnabled } from "../lib/readingSound";
import { Highlight } from "./ui";
import "../discovery.css";

export type Density = "compact" | "summary";

function date(card: ArticleCard) {
  if (!card.published_at || card.time_state === "UNKNOWN_DATE") return "发布日期未载明";
  return (card.time_state === "FUTURE_DATE" ? "预定 " : "") + formatPrecisionDate(card.published_at);
}

function Preview({ card, close, turn, previous, next }: {
  card: ArticleCard; close: () => void; turn: (offset: number) => void; previous: boolean; next: boolean;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const id = card.article_id;
  const cache = useQueryClient();
  const detail = useQuery<ArticleDetail>({queryKey: ["article",id], queryFn: () => api.article(id)});
  const data = detail.data;
  const state = data ? contentStateOf(data) : contentStateOfCard(card);
  const summary = cleanSummary(data?.summary || card.summary);
  const excerpt = ["FULL", "PARTIAL", "SUMMARY_ONLY", "STRUCTURED"].includes(state) ? cleanSummary(data?.clean_content, 670) : "";
  const save = useMutation({
    mutationFn: (patch: Record<string,boolean>) => api.setState(id, patch),
    onSuccess: async (_, patch) => {
      cache.setQueryData<ArticleDetail>(["article",id], old => old && {...old, ...patch});
      if (patch.starred || patch.read_later) playReadingSound(soundEnabled(), true);
      await Promise.all(["articles","collections","home"].map(key => cache.invalidateQueries({queryKey:[key]})));
    },
  });
  useEffect(() => {
    const node = dialog.current!;
    node.showModal();
    return () => node.close();
  }, []);
  useEffect(() => { if(scroller.current) scroller.current.scrollTop = 0; }, [id]);
  return <dialog ref={dialog} className="folio-preview" aria-labelledby="preview-title" onCancel={close}
    onClick={event => { if(event.target === dialog.current) close(); }}
    onKeyDown={event => {
      if(event.ctrlKey || event.metaKey || event.altKey) return;
      if(event.key === "j" && next) turn(1);
      if(event.key === "k" && previous) turn(-1);
      if(event.key === "s" && data && !save.isPending) save.mutate({starred:!data.starred});
    }}>
    <div className="folio-sheet">
      <header><strong>文章预览</strong><button className="btn" autoFocus onClick={close}>关闭</button></header>
      <div className="folio-preview-body" ref={scroller}>
        <div className="folio-source">{card.publisher || "来源未载明"} · {date(card)}</div>
        <h2 id="preview-title">{cleanTitle(card.title_zh || card.title)}</h2>
        <p className="folio-meta">{card.material_role_label || "材料角色待核验"} · {CONTENT_STATE_META[state].label}</p>
        {summary && <section><h3>摘要</h3><p>{summary}</p></section>}
        {detail.isLoading ? <p role="status">正在读取节选…</p> : detail.isError ?
          <button className="btn" onClick={() => detail.refetch()}>未能读取节选，重试</button> :
          <section><h3>{state === "STRUCTURED" ? "数据节选" : state === "SUMMARY_ONLY" ? "来源摘要" : "正文节选"}</h3>
          <p>{excerpt && excerpt !== summary ? excerpt : "暂无更多可用文字，可前往原始出处查看。"}</p></section>}
        {/^(https?):\/\//i.test(card.url) && <a className="folio-link" href={card.url} target="_blank" rel="noopener noreferrer">{originalMaterialLabel(card.content_kind, card.material_role, card.url)} ↗</a>}
      </div>
      <footer><div className="folio-tools">
        <Link className="btn btn-primary" to={`/article/${id}`}>打开阅读器</Link>
        <button className="btn" disabled={!data || save.isPending} aria-pressed={!!data?.starred} onClick={() => save.mutate({starred:!data?.starred})}>{data?.starred ? "取消收藏" : "收藏"}</button>
        <button className="btn" disabled={!data || save.isPending} aria-pressed={!!data?.read_later} onClick={() => save.mutate({read_later:!data?.read_later})}>{data?.read_later ? "移出稍后阅读" : "稍后阅读"}</button>
      </div>{save.isError && <p role="alert">更改未保存，请重试。</p>}
      <nav aria-label="切换预览"><button disabled={!previous} onClick={() => turn(-1)}>← 上一篇</button><button disabled={!next} onClick={() => turn(1)}>下一篇 →</button></nav></footer>
    </div>
  </dialog>;
}

export default function ArticleList({ items, selectedId, onSelect, query, density="summary", onPreview }: {
  items: ArticleCard[]; selectedId?: number|null; onSelect: (id:number)=>void; query?: string; density?: Density; onPreview?: ()=>void;
}) {
  const [preview, setPreview] = useState<ArticleCard|null>(null);
  const idx = items.findIndex(a => a.article_id === preview?.article_id);
  function open(card:ArticleCard) { setPreview(card); onPreview?.(); }
  return <><ul className={`folio-list folio-${density}`}>
    {items.map(a => <li key={a.article_id} id={`art-${a.article_id}`} data-testid="article-row" data-article-id={a.article_id} data-domain={a.domain || ""} data-content-state={contentStateOfCard(a)} data-extraction-status={a.extraction_status} data-time-state={a.time_state}>
      <button className="folio-card" aria-current={selectedId === a.article_id || undefined} onClick={() => onPreview ? open(a) : onSelect(a.article_id)}>
        <span className="folio-source">{a.publisher || "来源未载明"} <span>· {date(a)}</span></span>
        <strong><Highlight text={cleanTitle(a.title_zh || a.title, "无标题")} query={query}/></strong>
        {density !== "compact" && a.summary && cleanSummary(a.summary) !== cleanTitle(a.title_zh || a.title) && <span className="folio-summary">{cleanSummary(a.summary, 220)}</span>}
        <span className="folio-meta">{a.material_role_label || "材料角色待核验"} · {CONTENT_STATE_META[contentStateOfCard(a)].label} · {a.read ? "已读" : "未读"}{a.starred && " · 已收藏"}</span>
      </button>
    </li>)}
  </ul>{preview && <Preview card={preview} close={() => setPreview(null)} previous={idx > 0} next={idx >= 0 && idx < items.length-1} turn={offset => { const target=items[idx+offset]; if(target) open(target); }}/>}</>;
}
