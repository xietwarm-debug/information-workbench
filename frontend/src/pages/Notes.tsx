import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading, SectionTitle } from "../components/ui";
import { ArticleCard, Page } from "../types";

const TABS = [
  { v: "starred", label: "收藏" },
  { v: "read_later", label: "稍后阅读" },
  { v: "unread", label: "未读" },
  { v: "not_interested", label: "不感兴趣" },
];

export default function Notes() {
  const qc = useQueryClient();
  const [tab, setTab] = useState("starred");
  const [selected, setSelected] = useState<number | null>(null);
  const [msg, setMsg] = useState<string | null>(null);

  const list = useQuery<Page<ArticleCard>>({
    queryKey: ["collections", tab],
    queryFn: () => api.collections({ kind: tab, size: 50 }),
  });
  const notes = useQuery({ queryKey: ["notes"], queryFn: api.notes });
  const exportMut = useMutation({
    mutationFn: () => api.exportArticle({ starred_only: true, limit: 200 }),
    onSuccess: (r: any) => {
      setMsg(`导出 ${r.written} 个文件到 ${r.dir}；冲突 ${r.conflicts?.length ?? 0} 个（不覆盖已有笔记）`);
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });

  return (
    <div className="flex h-full min-h-0">
      <div className="w-[420px] shrink-0 border-r border-ink-200 dark:border-ink-800 flex flex-col">
        <div className="flex items-center gap-1 border-b border-ink-100 dark:border-ink-800 px-2 py-1.5">
          {TABS.map((t) => (
            <button key={t.v} onClick={() => setTab(t.v)}
              className={`px-2 py-1 rounded text-2xs ${tab === t.v
                ? "bg-accent text-white" : "text-ink-500 hover:bg-ink-100 dark:hover:bg-ink-800"}`}>
              {t.label}
            </button>
          ))}
          <button className="btn !py-0.5 !px-2 text-3xs ml-auto"
            onClick={() => exportMut.mutate()} disabled={exportMut.isPending}>
            导出收藏到 Obsidian
          </button>
        </div>
        {msg && <div className="px-3 py-1 text-3xs text-accent border-b border-ink-100 dark:border-ink-800">{msg}</div>}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.isLoading && <Loading />}
          {list.error && <ErrorBox error={list.error} />}
          {list.data?.items.length === 0 && (
            <Empty title="这里还是空的" hint="在阅读界面点「收藏」或「稍后阅读」，就会出现在这里。笔记也会随导出一起写入 Markdown。" />
          )}
          {list.data && list.data.items.length > 0 && (
            <ArticleList items={list.data.items} selectedId={selected} onSelect={setSelected} />
          )}
        </div>
        {notes.data?.items?.length > 0 && (
          <div className="border-t border-ink-100 dark:border-ink-800 max-h-48 overflow-y-auto px-3 py-2">
            <SectionTitle>我的笔记（{notes.data.items.length}）</SectionTitle>
            <ul className="space-y-1 text-2xs">
              {notes.data.items.slice(0, 20).map((n: any) => (
                <li key={n.id} className="truncate">
                  <button className="text-left hover:underline"
                    onClick={() => n.article_id && setSelected(n.article_id)}>
                    {n.title ?? `笔记 #${n.id}`}
                  </button>
                  <span className="ml-1 text-ink-400">{n.archived_to ? "已导出" : ""}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
          : <Empty title="选择一条信息" hint="收藏/笔记保存在本地 SQLite，可导出为 Obsidian Markdown。" />}
      </div>
    </div>
  );
}
