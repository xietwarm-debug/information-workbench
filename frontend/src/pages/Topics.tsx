import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import { useNavigate } from "react-router-dom";
import { useControlledDomains } from "../lib/domains";
import { Empty, ErrorBox, Loading, SectionTitle } from "../components/ui";
import { PageHeader } from "../components/UIPrimitives";
import { cleanTitle } from "../lib/format";
import { ArticleCard, Topic } from "../types";

export default function Topics() {
  const qc = useQueryClient();
  const [active, setActive] = useState<number | null>(null);
  const navigate = useNavigate();
  const [form, setForm] = useState({ name: "", include: "", exclude: "", domains: [] as string[] });
  const topics = useQuery({ queryKey: ["topics"], queryFn: api.topics });
  const domains = useControlledDomains();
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
    <div className="topic-page">
      <div className="border-b border-slate-200 bg-white px-4 py-2.5 dark:border-slate-800 dark:bg-slate-900">
        <PageHeader
          compact
          title="追踪专题"
          subtitle="按关键词和领域整理材料，选中专题即可查看相关文章。"
        />
      </div>

      <div className="topic-columns">
        <div className="topic-index">
          <details className="atlas-disclosure"><summary>新建专题</summary>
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
                {domains.items.map((d) => (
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
          </details>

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
            {topics.error && <ErrorBox error={topics.error} />}
            {delMut.error && <ErrorBox error={delMut.error} />}
            {runMut.error && <ErrorBox error={runMut.error} />}
            {topics.isLoading && <Loading />}
            {!topics.isLoading && !topics.error && items.length === 0 && (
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

                  }}
                  className={`cursor-pointer rounded-md border px-2.5 py-2 transition-colors ${
                    active === t.id
                      ? "border-emerald-500/50 bg-emerald-500/10"
                      : "border-slate-200 hover:bg-slate-50 dark:border-slate-800 dark:hover:bg-slate-800/50"
                  }`}
                >
                  <div className="flex items-center justify-between">
                    <button onClick={() => setActive(t.id)} className="font-semibold">{cleanTitle(t.name)}</button>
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

        <div className="topic-matches">
          <div className="border-b border-slate-100 px-3 py-2.5 dark:border-slate-800">
            <SectionTitle>匹配结果列表</SectionTitle>
            {active === null ? (
              <div className="text-xs text-slate-400">选择一个专题即可查看相关文章。</div>
            ) : feed.isLoading ? (
              <Loading />
            ) : feed.error ? <ErrorBox error={feed.error} /> : cardItems.length === 0 ? (
              <div className="text-xs leading-relaxed text-slate-400">
                该专题近 30 天暂无命中结果，可尝试调整关键词后点击重跑。
              </div>
            ) : (
              <div className="text-[11px] text-slate-400">{feed.data.total} 条命中</div>
            )}
          </div>
          {cardItems.length > 0 && (
            <ArticleList items={cardItems} onSelect={id => navigate(`/article/${id}`)} />
          )}
        </div>

      </div>
    </div>
  );
}
