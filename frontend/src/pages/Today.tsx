import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleList from "../components/ArticleList";
import ArticleDetailPane from "../components/ArticleDetail";
import { Empty, ErrorBox, Loading, ScoreBadge, SectionTitle, Stat, TierBadge, timeAgo } from "../components/ui";
import { ArticleCard, Brief, Dashboard } from "../types";

export default function Today() {
  const qc = useQueryClient();
  const [selected, setSelected] = useState<number | null>(null);
  const [day, setDay] = useState<string>(new Date().toISOString().slice(0, 10));

  const dash = useQuery<Dashboard>({ queryKey: ["dashboard"], queryFn: api.dashboard });
  const briefQ = useQuery<Brief | null>({
    queryKey: ["brief", day],
    queryFn: async () => {
      try {
        return await api.brief(day);
      } catch (e: any) {
        if (String(e?.status) === "404") return null;
        throw e;
      }
    },
  });
  const genMut = useMutation({
    mutationFn: () => api.generateBrief(day),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["brief", day] });
      qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });

  const brief = briefQ.data;
  const top = brief?.top_changes?.length ? brief.top_changes : dash.data?.top_importance ?? [];

  return (
    <div className="flex h-full min-h-0">
      <div className="w-[380px] shrink-0 border-r border-ink-200 dark:border-ink-800 overflow-y-auto">
        <div className="px-3 py-3 border-b border-ink-100 dark:border-ink-800">
          <div className="flex items-baseline justify-between">
            <h1 className="text-sm font-semibold text-ink-900 dark:text-ink-50">今日情报</h1>
            <input type="date" className="input !w-32 !py-0.5 text-2xs" value={day}
              onChange={(e) => setDay(e.target.value)} />
          </div>
          <div className="mt-2 grid grid-cols-2 gap-1.5">
            <Stat label="信息总量" value={dash.data?.counts.articles ?? "—"} />
            <Stat label="24h 新增" value={dash.data?.counts.last_24h_collected ?? "—"}
              hint={`24h 发布 ${dash.data?.counts.last_24h_published ?? 0}`} />
          </div>
        </div>

        {dash.isLoading && <Loading />}
        {dash.error && <ErrorBox error={dash.error} />}

        {dash.data && (
          <>
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle>12 领域动态（24h）</SectionTitle>
              <div className="flex flex-wrap gap-1">
                {dash.data.domains_24h.length === 0 && (
                  <span className="text-2xs text-ink-400">24 小时内没有新信息</span>
                )}
                {dash.data.domains_24h.map((d) => (
                  <span key={d.domain} className="chip">
                    {d.domain}<span className="font-mono opacity-60">{d.count}</span>
                  </span>
                ))}
              </div>
            </div>

            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle extra={
                <button className="btn !py-0.5 !px-2 text-3xs" onClick={() => genMut.mutate()}
                  disabled={genMut.isPending}>
                  {genMut.isPending ? "生成中…" : brief ? "重新生成" : "生成简报"}
                </button>
              }>每日简报 · {day}</SectionTitle>
              {briefQ.isLoading && <Loading label="读取简报…" />}
              {!brief && !briefQ.isLoading && (
                <div className="text-2xs text-ink-400 leading-relaxed">
                  该日期还没有简报。点击右上角「生成简报」将基于当天真实采集到的信息生成；
                  没有配置模型时生成规则版简报（ai_status=RULE_ONLY），不会编造内容。
                </div>
              )}
              {brief && (
                <div className="space-y-2">
                  <div className="flex flex-wrap gap-1 text-3xs text-ink-400">
                    <span className="chip">AI: {brief.ai_status}</span>
                    <span className="chip">窗口 {brief.stats?.window_hours ?? 24}h</span>
                    <span className="chip">条目 {brief.stats?.total_in_window ?? 0}</span>
                    <span className="chip">已分析 {brief.stats?.analyzed ?? 0}</span>
                    <span className="chip">补采 {brief.stats?.backfill ?? 0}</span>
                  </div>
                  {brief.narrative_zh && (
                    <p className="text-2xs leading-relaxed text-ink-600 dark:text-ink-300">
                      {brief.narrative_zh}
                    </p>
                  )}
                  {genMut.error && <ErrorBox error={genMut.error} />}
                </div>
              )}
            </div>

            <div className="px-3 py-2.5">
              <SectionTitle extra={<span className="text-3xs text-ink-400">按重要性</span>}>
                今日最重要的变化
              </SectionTitle>
              {top.length === 0 ? (
                <Empty title="还没有可排序的信息" hint="先在「采集管理」运行一次采集；若未配置 AI，则按时间展示。" />
              ) : (
                <ul className="space-y-2">
                  {top.slice(0, 10).map((a, i) => (
                    <li key={a.article_id}>
                      <button className="w-full text-left hover:bg-ink-50 dark:hover:bg-ink-900 rounded px-1.5 py-1"
                        onClick={() => setSelected(a.article_id)}>
                        <div className="flex items-start gap-1.5">
                          <span className="text-3xs font-mono text-ink-400 mt-0.5">{i + 1}</span>
                          <div className="min-w-0">
                            <div className="text-[13px] font-medium leading-snug">
                              {a.title_zh || a.title}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                              <span>{a.publisher}</span><span>·</span>
                              <span>{timeAgo(a.published_at)}</span>
                              <TierBadge tier={a.tier} />
                              <ScoreBadge score={a.score} reason={a.score_reason} />
                            </div>
                          </div>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {brief?.watchlist && brief.watchlist.length > 0 && (
              <div className="px-3 py-2.5 border-t border-ink-100 dark:border-ink-800">
                <SectionTitle extra={<span className="text-3xs text-ink-400">影响未明，值得跟踪</span>}>
                  值得继续观察
                </SectionTitle>
                <ArticleList items={brief.watchlist} onSelect={setSelected} dense />
              </div>
            )}

            {brief?.personal && brief.personal.length > 0 && (
              <div className="px-3 py-2.5 border-t border-ink-100 dark:border-ink-800">
                <SectionTitle>个人关注动态</SectionTitle>
                <ArticleList items={brief.personal} onSelect={setSelected} dense />
              </div>
            )}

            <div className="px-3 py-2.5 border-t border-ink-100 dark:border-ink-800">
              <SectionTitle>最近采集</SectionTitle>
              <ArticleList items={dash.data.recent.slice(0, 8)} onSelect={setSelected} dense
                selectedId={selected} />
            </div>
          </>
        )}
      </div>

      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? (
          <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
        ) : (
          <Empty title="选择一条信息开始阅读" hint="左侧列表按重要性排序；点击后右侧显示原文、中文摘要、核心事实与来源依据。" />
        )}
      </div>
    </div>
  );
}
