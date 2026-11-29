import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MasterDetailShell,
  SegmentedTabs,
} from "../components/UIPrimitives";
import { cleanSummary, cleanTitle } from "../lib/format";
import { ArticleCard, Page } from "../types";

const TABS = [
  { key: "starred", label: "★ 收藏" },
  { key: "read_later", label: "稍后阅读" },
  { key: "unread", label: "未读" },
  { key: "not_interested", label: "已屏蔽" },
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
      setMsg(
        `已导出 ${r.written} 篇至 Obsidian（${r.dir}）；保护性跳过冲突 ${r.conflicts?.length ?? 0} 个`,
      );
      qc.invalidateQueries({ queryKey: ["notes"] });
    },
  });

  const items = list.data?.items ?? [];

  return (
    <MasterDetailShell<ArticleCard>
      items={items}
      getKey={(a) => a.article_id}
      selectedKey={selected}
      onSelect={(k) => setSelected(Number(k))}
      autoSelectFirst={true}
      masterWidthClass="lg:w-[420px] xl:w-[440px]"
      masterHeader={
        <div className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <SegmentedTabs size="xs" value={tab} onChange={(k) => { setTab(k); setSelected(null); }} items={TABS} />
            <button
              type="button"
              className="btn btn-primary !py-1 !px-2 text-[11px]"
              onClick={() => exportMut.mutate()}
              disabled={exportMut.isPending}
            >
              {exportMut.isPending ? "导出中…" : "导出到 Obsidian"}
            </button>
          </div>
          {msg && (
            <div className="rounded bg-emerald-500/10 px-2 py-1 text-[11px] text-emerald-700 dark:text-emerald-300">
              {msg}
            </div>
          )}
        </div>
      }
      renderMasterList={({ selectedKey }) => (
        <div className="flex flex-col">
          {list.isLoading && <LoadingSkeleton variant="list" rows={6} className="p-3" />}
          {list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()} className="m-3" />}
          {!list.isLoading && !list.error && items.length === 0 && (
            <div className="p-4">
              <EmptyState
                compact
                title="此分类下暂无条目"
                description="在阅读正文时点击「收藏」或「稍后阅读」，条目会沉淀在这里，并支持一键导出至 Obsidian Vault。"
              />
            </div>
          )}
          {items.length > 0 && (
            <ArticleList
              items={items}
              selectedId={selectedKey !== null ? Number(selectedKey) : null}
              onSelect={(id) => setSelected(id)}
            />
          )}
        </div>
      )}
      masterFooter={
        notes.data?.items?.length > 0 ? (
          <div className="max-h-44 overflow-y-auto space-y-1">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              个人研究笔记（{notes.data.items.length}）
            </div>
            {notes.data.items.slice(0, 15).map((n: any) => (
              <div
                key={n.id}
                className={clsx(
                  "flex items-center justify-between gap-2 text-xs rounded px-1.5 py-0.5",
                  selected === n.article_id && "bg-emerald-500/10",
                )}
              >
                <button
                  type="button"
                  className="truncate text-left text-slate-700 hover:underline dark:text-slate-200"
                  onClick={() => n.article_id && setSelected(n.article_id)}
                >
                  {cleanTitle(n.title || cleanSummary(n.content, 40) || `笔记 #${n.id}`)}
                </button>
                {n.archived_to && (
                  <span className="shrink-0 text-[10px] text-emerald-600 dark:text-emerald-400">
                    已导出
                  </span>
                )}
              </div>
            ))}
          </div>
        ) : undefined
      }
      renderDetail={(item) => (
        <ArticleDetailPane articleId={item.article_id} onClose={() => setSelected(null)} />
      )}
      overviewSummary={{
        eyebrow: "知识沉淀库 · NOTES VAULT",
        title: "收藏与个人研判笔记",
        description: "所有个人笔记保存在本地 SQLite，并随 Obsidian Markdown 导出永久保留，绝不被后续 AI 摘要覆盖。",
      }}
    />
  );
}
