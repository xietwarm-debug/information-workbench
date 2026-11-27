import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading, SectionTitle } from "../components/ui";
import { ArticleCard, Facet, Topic } from "../types";

export default function Topics() {
  const qc = useQueryClient();
  const [active, setActive] = useState<number | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [form, setForm] = useState({ name: "", include: "", exclude: "", domains: [] as string[] });
  const topics = useQuery({ queryKey: ["topics"], queryFn: api.topics });
  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets });
  const feed = useQuery({
    queryKey: ["topic-articles", active],
    queryFn: () => api.topicArticles(active as number, { limit: 50 }),
    enabled: active !== null,
  });
  const createMut = useMutation({
    mutationFn: () => api.createTopic({
      name: form.name.trim(),
      include_keywords: form.include.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean),
      exclude_keywords: form.exclude.split(/[,，\n]/).map((s) => s.trim()).filter(Boolean),
      domains: form.domains,
      run_now: true,
      days: 30,
    }),
    onSuccess: (r: any) => {
      setForm({ name: "", include: "", exclude: "", domains: [] });
      setActive(r.id);
      qc.invalidateQueries({ queryKey: ["topics"] });
    },
  });
  const runMut = useMutation({
    mutationFn: (id?: number) => api.runTopics(id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["topics"] });
      qc.invalidateQueries({ queryKey: ["topic-articles"] });
    },
  });
  const delMut = useMutation({
    mutationFn: (id: number) => api.deleteTopic(id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["topics"] }),
  });

  const items = (topics.data?.items ?? []) as Topic[];
  const cardItems = (feed.data?.items ?? []) as ArticleCard[];

  return (
    <div className="flex h-full min-h-0">
      <div className="w-[340px] shrink-0 border-r border-ink-200 dark:border-ink-800 overflow-y-auto">
        <div className="px-3 py-3 border-b border-ink-100 dark:border-ink-800">
          <SectionTitle>新建关注主题</SectionTitle>
          <div className="space-y-1.5">
            <input className="input !py-1 text-xs" placeholder="主题名称（如：人形机器人）"
              value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
            <input className="input !py-1 text-xs" placeholder="包含关键词（逗号分隔，中英文均可）"
              value={form.include} onChange={(e) => setForm({ ...form, include: e.target.value })} />
            <input className="input !py-1 text-xs" placeholder="排除关键词（可选）"
              value={form.exclude} onChange={(e) => setForm({ ...form, exclude: e.target.value })} />
            <select multiple className="input text-2xs h-24" value={form.domains}
              onChange={(e) => setForm({
                ...form,
                domains: Array.from(e.target.selectedOptions).map((o) => o.value),
              })}>
              {((facets.data?.domains ?? []) as Facet[]).map((d) => (
                <option key={d.value} value={d.value}>{d.value}</option>
              ))}
            </select>
            <div className="text-3xs text-ink-400">
              领域可选（Ctrl 多选）。首版使用可解释的规则匹配：命中关键词会在结果里显示原因。
            </div>
            <button className="btn btn-primary w-full justify-center" disabled={!form.name.trim() || createMut.isPending}
              onClick={() => createMut.mutate()}>
              {createMut.isPending ? "创建并匹配…" : "创建主题"}
            </button>
            {createMut.error && <ErrorBox error={createMut.error} />}
          </div>
        </div>

        <div className="px-3 py-2.5">
          <SectionTitle extra={
            <button className="btn !py-0.5 !px-2 text-3xs" onClick={() => runMut.mutate(undefined)}
              disabled={runMut.isPending}>{runMut.isPending ? "匹配中…" : "全部重跑"}</button>
          }>我的主题（{items.length}）</SectionTitle>
          {topics.isLoading && <Loading />}
          {items.length === 0 && (
            <Empty title="还没有主题" hint="例如「AI Agent」「中国半导体」「全球能源政策」。主题只做规则匹配，不做黑箱推荐。" />
          )}
          <ul className="space-y-1">
            {items.map((t) => (
              <li key={t.id}
                className={`rounded-md border px-2 py-1.5 cursor-pointer
                  ${active === t.id ? "border-accent/50 bg-accent-mute/50 dark:bg-accent/10"
                    : "border-ink-200 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-900"}`}
                onClick={() => setActive(t.id)}>
                <div className="flex items-center justify-between">
                  <span className="text-[13px] font-medium">{t.name}</span>
                  <span className="text-3xs text-ink-400 font-mono">{t.matches}</span>
                </div>
                <div className="mt-1 flex flex-wrap gap-1">
                  {t.include_keywords.slice(0, 4).map((k) => <span key={k} className="chip">{k}</span>)}
                  {t.domains.map((d) => <span key={d} className="chip text-ink-400">{d}</span>)}
                </div>
                <div className="mt-1 flex gap-1.5">
                  <button className="btn !py-0 !px-1.5 text-3xs"
                    onClick={(e) => { e.stopPropagation(); runMut.mutate(t.id); }}>重跑匹配</button>
                  <button className="btn !py-0 !px-1.5 text-3xs"
                    onClick={(e) => { e.stopPropagation(); delMut.mutate(t.id); }}>删除</button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </div>

      <div className="w-[420px] shrink-0 border-r border-ink-200 dark:border-ink-800 overflow-y-auto">
        <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
          <SectionTitle>匹配结果</SectionTitle>
          {active === null ? (
            <div className="text-2xs text-ink-400">选择左侧主题查看匹配到的信息。</div>
          ) : feed.isLoading ? <Loading /> : cardItems.length === 0 ? (
            <div className="text-2xs text-ink-400 leading-relaxed">
              该主题暂无匹配。可以：放宽关键词、去掉领域限制、或点「重跑匹配」在最近 30 天的信息里再跑一次。
            </div>
          ) : (
            <div className="text-3xs text-ink-400">{feed.data.total} 条匹配</div>
          )}
        </div>
        {cardItems.length > 0 && (
          <ArticleList items={cardItems} selectedId={selected} onSelect={setSelected} />
        )}
      </div>

      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
          : <Empty title="选择一条信息" hint="主题是规则匹配，命中原因会显示在列表里。" />}
      </div>
    </div>
  );
}
