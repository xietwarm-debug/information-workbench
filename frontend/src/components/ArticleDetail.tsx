import { useEffect, useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import { ArticleDetail } from "../types";
import { Empty, ErrorBox, Loading, ScoreBadge, SectionTitle, TierBadge, fmtDate, timeAgo } from "./ui";

export default function ArticleDetailPane({ articleId, onClose }: {
  articleId: number; onClose?: () => void;
}) {
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery<ArticleDetail>({
    queryKey: ["article", articleId],
    queryFn: () => api.article(articleId),
  });
  const [note, setNote] = useState("");
  const [noteLoaded, setNoteLoaded] = useState(false);
  const [findText, setFindText] = useState("");
  const [exportMsg, setExportMsg] = useState<string | null>(null);

  const noteQ = useQuery({ queryKey: ["note", articleId], queryFn: () => api.note(articleId) });
  useEffect(() => {
    if (noteQ.data && !noteLoaded) {
      setNote(noteQ.data.content ?? "");
      setNoteLoaded(true);
    }
  }, [noteQ.data, noteLoaded]);

  const stateMut = useMutation({
    mutationFn: (patch: Record<string, unknown>) => api.setState(articleId, patch),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["article", articleId] });
      qc.invalidateQueries({ queryKey: ["articles"] });
      qc.invalidateQueries({ queryKey: ["collections"] });
      qc.invalidateQueries({ queryKey: ["dashboard"] });
    },
  });
  const noteMut = useMutation({
    mutationFn: () => api.saveNote(articleId, note),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["note", articleId] }),
  });
  const exportMut = useMutation({
    mutationFn: () => api.exportArticle({ article_id: articleId, include_content: false }),
    onSuccess: (r: any) => {
      setExportMsg(r.written ? `已导出：${r.files?.[0] ?? ""}` :
        (r.conflicts?.length ? "文件已存在，未覆盖（可在设置中选择覆盖）" : "未导出"));
    },
  });

  // 自动标记已读
  useEffect(() => {
    if (data && !data.read) stateMut.mutate({ read: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.article_id]);

  const body = useMemo(() => {
    const raw = data?.clean_content ?? "";
    if (!raw) return null;
    if (!findText || findText.length < 2) return <>{raw}</>;
    const parts = raw.split(new RegExp(`(${findText.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")})`, "gi"));
    return (
      <>
        {parts.map((p, i) =>
          p.toLowerCase() === findText.toLowerCase() ? <mark key={i}>{p}</mark> : <span key={i}>{p}</span>,
        )}
      </>
    );
  }, [data?.clean_content, findText]);

  if (isLoading) return <Loading label="加载信息…" />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Empty title="未选择信息" hint="从左侧列表选择一条信息查看详情" />;

  const an = data.analysis;
  return (
    <div className="h-full overflow-y-auto">
      <div className="sticky top-0 z-10 border-b border-ink-200 dark:border-ink-800 bg-ink-50/95 dark:bg-ink-950/95 px-5 py-2 backdrop-blur">
        <div className="flex items-center gap-1.5 flex-wrap">
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ starred: !data.starred })}>
            {data.starred ? "★ 已收藏" : "☆ 收藏"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ read_later: !data.read_later })}>
            {data.read_later ? "移除稍后读" : "稍后阅读"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ read: !data.read })}>
            {data.read ? "标为未读" : "标为已读"}
          </button>
          <button className="btn btn-ghost" onClick={() => stateMut.mutate({ not_interested: true })}>
            不感兴趣
          </button>
          <button className="btn btn-ghost" onClick={() => exportMut.mutate()}
            disabled={exportMut.isPending}>
            导出 Markdown
          </button>
          <a className="btn btn-ghost" href={data.url} target="_blank" rel="noreferrer noopener">
            原始链接 ↗
          </a>
          <div className="ml-auto flex items-center gap-1">
            <input className="input !w-40 !py-1 text-xs" placeholder="正文内查找…"
              value={findText} onChange={(e) => setFindText(e.target.value)} />
            {onClose && <button className="btn btn-ghost" onClick={onClose}>关闭</button>}
          </div>
        </div>
        {exportMsg && <div className="mt-1 text-3xs text-accent">{exportMsg}</div>}
      </div>

      <article className="px-6 py-5 max-w-[46rem]">
        <div className="flex flex-wrap items-center gap-1.5 text-3xs text-ink-400">
          <TierBadge tier={data.tier} />
          <span>{data.publisher?.type ?? "机构类型未知"}</span>
          <span>·</span>
          <span>{data.publisher?.country ?? "—"} / {data.publisher?.region ?? "—"}</span>
          <span>·</span>
          <span>{data.content_type ?? "—"}</span>
          <span>·</span>
          <span>原文语言 {data.language ?? "未标注"}</span>
          <ScoreBadge score={data.score} reason={data.score_reason} confidence={data.confidence} />
          {data.needs_verification && (
            <span className="chip text-amber-600 border-amber-400/50">待核实</span>
          )}
        </div>

        <h1 className="mt-2 text-xl font-semibold leading-snug text-ink-900 dark:text-ink-50">
          {data.title_zh || data.title}
        </h1>
        {data.title_zh && data.title && (
          <div className="mt-1 font-serif text-sm text-ink-500 dark:text-ink-400">{data.title}</div>
        )}

        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-2xs text-ink-500 dark:text-ink-400">
          <span>发布机构：<b className="font-medium text-ink-700 dark:text-ink-200">{data.publisher?.name ?? "未知"}</b></span>
          {data.channel && <span>渠道：{data.channel.name}</span>}
          <span>发布时间：{data.published_at ? fmtDate(data.published_at) : "未知（未冒充采集时间）"}</span>
          <span>采集时间：{fmtDate(data.collected_at)}</span>
        </div>

        {data.publisher?.interest_note && (
          <div className="mt-2 rounded border border-amber-300/50 bg-amber-50/70 dark:bg-amber-950/20 px-2.5 py-1.5 text-2xs text-amber-800 dark:text-amber-300">
            利益相关信息：{data.publisher.interest_note}
          </div>
        )}

        {data.channel?.tier_reason && (
          <div className="mt-1 text-3xs text-ink-400">等级依据：{data.channel.tier_reason}</div>
        )}

        {an ? (
          <section className="mt-5 space-y-4">
            <div className="card p-3.5">
              <SectionTitle>一句话摘要</SectionTitle>
              <p className="text-[14px] leading-relaxed">{an.summary_one_line}</p>
            </div>

            {an.key_facts?.length > 0 && (
              <div className="card p-3.5">
                <SectionTitle>核心事实（原文有依据）</SectionTitle>
                <ul className="list-disc pl-5 space-y-1 text-[13.5px] leading-relaxed">
                  {an.key_facts.map((f, i) => <li key={i}>{f}</li>)}
                </ul>
              </div>
            )}

            {an.key_numbers?.length > 0 && (
              <div className="card p-3.5">
                <SectionTitle>关键数字与时间</SectionTitle>
                <div className="flex flex-wrap gap-1.5">
                  {an.key_numbers.map((n, i) => <span key={i} className="chip font-mono">{n}</span>)}
                </div>
              </div>
            )}

            <div className="grid gap-3 md:grid-cols-2">
              {an.why_matters && (
                <div className="card p-3.5">
                  <SectionTitle>为什么值得关注</SectionTitle>
                  <p className="text-[13px] leading-relaxed text-ink-600 dark:text-ink-300">{an.why_matters}</p>
                </div>
              )}
              {an.potential_impact && (
                <div className="card p-3.5">
                  <SectionTitle>潜在影响（AI 推断）</SectionTitle>
                  <p className="text-[13px] leading-relaxed text-ink-600 dark:text-ink-300">{an.potential_impact}</p>
                </div>
              )}
            </div>

            {an.uncertainties && (
              <div className="rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-2">
                <SectionTitle>尚不确定的问题</SectionTitle>
                <p className="text-2xs leading-relaxed text-ink-500">{an.uncertainties}</p>
              </div>
            )}

            <div className="card p-3.5">
              <SectionTitle>重要性评分依据</SectionTitle>
              <div className="text-2xs text-ink-500 mb-2">{an.score_reason}</div>
              <div className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-4">
                {Object.entries(an.dimensions).map(([k, v]) => (
                  <div key={k} className="flex items-center justify-between text-3xs">
                    <span className="text-ink-400">{dimLabel(k)}</span>
                    <span className="font-mono">{v === null ? "—" : Math.round(v)}</span>
                  </div>
                ))}
              </div>
              <div className="mt-2 flex flex-wrap gap-2 text-3xs text-ink-400">
                <span>模型：{an.model}</span>
                <span>提示词版本：{an.prompt_version}</span>
                <span>分析时间：{timeAgo(an.analyzed_at)}</span>
                <span>tokens：{an.tokens_in}/{an.tokens_out}</span>
                <span>成本：${(an.cost_usd ?? 0).toFixed(4)}</span>
              </div>
            </div>

            {an.evidence_quotes?.length > 0 && (
              <div className="card p-3.5">
                <SectionTitle>原文依据</SectionTitle>
                <ul className="space-y-1.5">
                  {an.evidence_quotes.map((q, i) => (
                    <li key={i} className="border-l-2 border-accent/40 pl-2 text-2xs text-ink-500 italic">
                      {q}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </section>
        ) : (
          <div className="mt-5 rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-2.5 text-2xs text-ink-500">
            这条信息还没有 AI 分析（状态：{data.processing_status}）。
            {data.processing_status === "NEW" && " 可在「采集管理 → AI 分析」手动触发。"}
          </div>
        )}

        <section className="mt-6">
          <SectionTitle>原文正文</SectionTitle>
          {body ? (
            <div className="prose-article whitespace-pre-wrap">{body}</div>
          ) : (
            <div className="rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-3 py-3 text-2xs text-ink-500">
              正文缺失（提取状态：{data.extraction_status}）。仅保留标题与来源，未用采集内容冒充正文。
              <a className="ml-1 underline" href={data.url} target="_blank" rel="noreferrer noopener">
                打开原文
              </a>
            </div>
          )}
        </section>

        {data.related.length > 0 && (
          <section className="mt-6">
            <SectionTitle extra={<span className="text-3xs text-ink-400">同一事件的其他来源（不删除任何一方）</span>}>
              相关内容
            </SectionTitle>
            <ul className="space-y-1.5">
              {data.related.map((r) => (
                <li key={r.article_id} className="text-2xs">
                  <span className="text-ink-500">{r.publisher}</span> ·{" "}
                  <a className="underline decoration-ink-300 hover:decoration-current"
                    href={r.url} target="_blank" rel="noreferrer noopener">
                    {r.title_zh || r.title}
                  </a>
                </li>
              ))}
            </ul>
          </section>
        )}

        <section className="mt-6 mb-10">
          <SectionTitle>我的笔记</SectionTitle>
          <textarea className="input min-h-[90px] font-sans text-[13px]" value={note}
            placeholder="记录你的判断、疑问、后续跟进…"
            onChange={(e) => setNote(e.target.value)} onBlur={() => noteMut.mutate()} />
          <div className="mt-1 flex items-center gap-2 text-3xs text-ink-400">
            {noteMut.isPending ? "保存中…" : noteMut.isSuccess ? "已保存" : "失焦自动保存"}
          </div>
        </section>
      </article>
    </div>
  );
}

function dimLabel(k: string): string {
  const m: Record<string, string> = {
    impact_scope: "影响范围", novelty: "新颖性", evidence_value: "证据价值",
    long_term_impact: "长期影响", uniqueness: "独特性", timeliness: "时效性",
    user_relevance: "相关度",
  };
  return m[k] ?? k;
}
