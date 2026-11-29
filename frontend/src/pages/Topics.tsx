import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading, SectionTitle } from "../components/ui";
import { PageHeader } from "../components/UIPrimitives";
import { cleanTitle } from "../lib/format";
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
    mutationFn: () =>
      api.createTopic({
        name: form.name.trim(),
        include_keywords: form.include
          .split(/[,，\n]/)
          .map((s) => s.trim())
          .filter(Boolean),
        exclude_keywords: form.exclude
          .split(/[,，\n]/)
          .map((s) => s.trim())
          .filter(Boolean),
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
    <div className="flex h-full min-h-0 flex-col">
      <div className="border-b border-slate-200 bg-white px-4 py-2.5 dark:border-slate-800 dark:bg-slate-900">
        <PageHeader
          compact
          eyebrow="可解释规则专题 · TOPICS"
          title="专题与监测规则"
          subtitle="通过显式包含/排除关键词与领域绑定长期跟踪特定主题，每条命中结果均附带可审计匹配理由。"
        />
      </div>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        <div className="w-[340px] shrink-0 overflow-y-auto border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div className="border-b border-slate-100 px-3 py-3 dark:border-slate-800">
            <SectionTitle>新建监测专题</SectionTitle>
            <div className="space-y-2">
              <input
                className="input !py-1 text-xs"
                placeholder="专题名称（如：人形机器人量产）"
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
              <input
                className="input !py-1 text-xs"
                placeholder="包含关键词（逗号分隔，中英文均可）"
                value={form.include}
                onChange={(e) => setForm({ ...form, include: e.target.value })}
              />
              <input
                className="input !py-1 text-xs"
                placeholder="排除关键词（可选）"
                value={form.exclude}
                onChange={(e) => setForm({ ...form, exclude: e.target.value })}
              />
              <select
                multiple
                className="input h-24 text-xs"
                value={form.domains}
                onChange={(e) =>
                  setForm({
                    ...form,
                    domains: Array.from(e.target.selectedOptions).map((o) => o.value),
                  })
                }
              >
                {((facets.data?.domains ?? []) as Facet[]).map((d) => (
                  <option key={d.value} value={d.value}>
                    {d.value}
                  </option>
                ))}
              </select>
              <button
                type="button"
                className="btn btn-primary w-full"
                disabled={!form.name.trim() || createMut.isPending}
                onClick={() => createMut.mutate()}
              >
                {createMut.isPending ? "创建并匹配…" : "创建并运行匹配"}
              </button>
              {createMut.error && <ErrorBox error={createMut.error} />}
            </div>
          </div>

          <div className="px-3 py-3">
            <SectionTitle
              extra={
                <button
                  type="button"
                  className="btn !py-0.5 !px-2 text-[11px]"
                  onClick={() => runMut.mutate(undefined)}
                  disabled={runMut.isPending}
                >
                  {runMut.isPending ? "匹配中…" : "全部重跑"}
                </button>
              }
            >
              我的专题（{items.length}）
            </SectionTitle>
            {topics.isLoading && <Loading />}
            {items.length === 0 && (
              <Empty
                title="暂无专题"
                hint="创建专题后可持久化匹配过去 30 天与未来新增的高价值文章。"
              />
            )}
            <ul className="space-y-1.5">
              {items.map((t) => (
                <li
                  key={t.id}
                  onClick={() => {
                    setActive(t.id);
                    setSelected(null);
                  }}
                  className={`cursor-pointer rounded-md border px-2.5 py-2 transition-colors ${
                    active === t.id
                      ? "border-emerald-500/50 bg-emerald-500/10"
                      : "border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <span className="text-[13px] font-medium text-slate-900 dark:text-slate-50">
                      {cleanTitle(t.name)}
                    </span>
                    <span className="font-mono text-[11px] text-slate-400">{t.matches}</span>
                  </div>
                  <div className="mt-1 flex flex-wrap gap-1">
                    {t.include_keywords.slice(0, 4).map((k) => (
                      <span key={k} className="chip">
                        {k}
                      </span>
                    ))}
                    {t.domains.map((d) => (
                      <span key={d} className="chip text-slate-400">
                        {d}
                      </span>
                    ))}
                  </div>
                  <div className="mt-1.5 flex gap-1.5">
                    <button
                      type="button"
                      className="btn !py-0 !px-1.5 text-[10px]"
                      onClick={(e) => {
                        e.stopPropagation();
                        runMut.mutate(t.id);
                      }}
                    >
                      重跑匹配
                    </button>
                    <button
                      type="button"
                      className="btn btn-ghost !py-0 !px-1.5 text-[10px] text-rose-600"
                      onClick={(e) => {
                        e.stopPropagation();
                        delMut.mutate(t.id);
                      }}
                    >
                      删除
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </div>

        <div className="w-[400px] shrink-0 overflow-y-auto border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div className="border-b border-slate-100 px-3 py-2.5 dark:border-slate-800">
            <SectionTitle>匹配结果列表</SectionTitle>
            {active === null ? (
              <div className="text-xs text-slate-400">选择左侧专题查看命中文章。</div>
            ) : feed.isLoading ? (
              <Loading />
            ) : cardItems.length === 0 ? (
              <div className="text-xs leading-relaxed text-slate-400">
                该专题近 30 天暂无命中结果，可尝试调整关键词后点击重跑。
              </div>
            ) : (
              <div className="text-[11px] text-slate-400">{feed.data.total} 条命中</div>
            )}
          </div>
          {cardItems.length > 0 && (
            <ArticleList items={cardItems} selectedId={selected} onSelect={setSelected} />
          )}
        </div>

        <div className="min-w-0 flex-1 bg-slate-50 dark:bg-[#0B0F17]">
          {selected ? (
            <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
          ) : (
            <Empty title="选择一条命中信息" hint="点击中间列表任意条目展开原文与核验详情。" />
          )}
        </div>
      </div>
    </div>
  );
}
