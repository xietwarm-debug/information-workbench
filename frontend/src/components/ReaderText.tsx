import { useEffect, useMemo, useRef, useState } from "react";

type Passage = { start: number; end: number };
export function ReaderText({ articleId, raw, search, className, onNote, noteReady }: {
  articleId: number; raw: string; search: string; className: string;
  onNote: (quote: string) => void; noteReady: boolean;
}) {
  const text = useRef<HTMLDivElement>(null);
  const [selection, setSelection] = useState<Passage|null>(null);
  const [marks, setMarks] = useState<Passage[]>([]);
  const [key, setKey] = useState("");
  const [message, setMessage] = useState("");

  useEffect(() => {
    let current = true;
    setKey(""); setMarks([]); setSelection(null);
    async function load() {
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(raw));
      const hash = Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2,"0")).join("");
      const storageKey = `iw-highlights:${articleId}:${hash}`;
      const entries = JSON.parse(localStorage.getItem(storageKey) || "[]");
      if (current) {
        setMarks(Array.isArray(entries) ? entries.filter(x => Number.isInteger(x?.start) && Number.isInteger(x?.end) && x.start >= 0 && x.start < x.end && x.end <= raw.length) : []);
        setKey(storageKey);
      }
    }
    load().catch(() => { if(current) setMessage("此浏览器无法保存划线，仍可将选段加入笔记。"); });
    return () => { current = false; };
  }, [articleId, raw]);

  useEffect(() => {
    function readSelection() {
      const sel = window.getSelection();
      const root = text.current;
      if (!root || !sel?.rangeCount || sel.isCollapsed) { setSelection(null); return; }
      const range = sel.getRangeAt(0);
      if (!root.contains(range.commonAncestorContainer)) { setSelection(null); return; }
      const before = range.cloneRange();
      before.selectNodeContents(root);
      before.setEnd(range.startContainer, range.startOffset);
      const start = before.toString().length;
      setSelection({ start, end:start + range.toString().length });
    }
    document.addEventListener("selectionchange",readSelection);
    return () => document.removeEventListener("selectionchange",readSelection);
  }, []);

  const runs = useMemo(() => {
    const hits: Passage[] = [];
    const needle = search.trim();
    if (needle) {
      const escaped = needle.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      for (const hit of raw.matchAll(new RegExp(escaped,"giu"))) hits.push({start:hit.index!,end:hit.index! + hit[0].length});
    }
    const boundaries = new Map<number, { hit: number; marked: number }>();
    function edge(at:number, name:"hit"|"marked", increment:number) {
      const counts = boundaries.get(at) ?? {hit:0,marked:0};
      counts[name] += increment;
      boundaries.set(at,counts);
    }
    for (const [ranges,name] of [[hits,"hit"],[marks,"marked"]] as const) {
      for (const r of ranges) { edge(r.start,name,1); edge(r.end,name,-1); }
    }
    edge(0,"hit",0); edge(raw.length,"hit",0);
    const offsets = [...boundaries.keys()].sort((a,b)=>a-b);
    let activeHits = 0, activeMarks = 0;
    return {count:hits.length, content:offsets.slice(0,-1).map((at,i) => {
      const counts = boundaries.get(at)!;
      activeHits += counts.hit; activeMarks += counts.marked;
      const fragment = raw.slice(at,offsets[i+1]);
      if (activeHits) return <mark key={at} className={activeMarks ? "reader-underline" : ""}>{fragment}</mark>;
      return activeMarks ? <u key={at} className="reader-underline">{fragment}</u> : fragment;
    })};
  }, [marks,raw,search]);

  function highlight() {
    if (!selection || !key) return;
    const overlapping = (r:Passage) => r.start < selection.end && selection.start < r.end;
    const remove = marks.some(r => r.start <= selection.start && r.end >= selection.end);
    const updated = marks.flatMap(r => {
      if(!overlapping(r)) return [r];
      const remaining = [];
      if(r.start < selection.start) remaining.push({start:r.start,end:selection.start});
      if(r.end > selection.end) remaining.push({start:selection.end,end:r.end});
      return remaining;
    });
    if (!remove) updated.push(selection);
    try {
      localStorage.setItem(key, JSON.stringify(updated));
      setMarks(updated); setMessage(remove ? "已移除选段划线" : "划线已保存在此浏览器");
      window.getSelection()?.removeAllRanges();
    } catch { setMessage("未能保存划线，请检查浏览器存储空间。"); }
  }

  return <>
    {search.trim() && <p role="status" className="folio-meta">匹配 {runs.count} 处</p>}
    <div ref={text} className={className}>{runs.content}</div>
    {selection && <div className="reader-selection" aria-label="选中文字操作" onPointerDown={e => e.preventDefault()}>
      <button disabled={!key} onClick={highlight}>{marks.some(r=>r.start<=selection.start && r.end>=selection.end) ? "移除划线" : "划线"}</button>
      <button disabled={!noteReady} onClick={() => onNote(raw.slice(selection.start,selection.end))}>引用到笔记</button>
    </div>}
    {message && <p className="folio-meta" role="status">{message}</p>}
  </>;
}
