import { useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import {
  ContentKindChip, Empty, ErrorBox, Loading, ScoreBadge, SectionTitle, TierBadge, ValueTierBadge,
  timeAgo,
} from "../components/ui";
import { ArticleCard, Facet, Page, PublisherCard } from "../types";

/** 近期高价值产出：/articles?pub_id=xx&quality=high_value&size=5（真实接口） */
function RecentHighValue({ pubId }: { pubId: string }) {
  const q = useQuery<Page<ArticleCard>>({
    queryKey: ["pub-highvalue", pubId],
    queryFn: () => api.articles({ pub_id: pubId, quality: "high_value", size: 5, sort: "global", page: 1 }),
  });
  return (
    <div className="card p-3">
      <SectionTitle extra={<span className="text-3xs text-ink-400">S/A 级，按全局重要性</span>}>
        近期高价值产出
      </SectionTitle>
      {q.isLoading && <Loading label="读取高价值产出…" />}
      {q.error && <ErrorBox error={q.error} />}
      {q.data && q.data.total === 0 && (
        <div className="text-2xs text-ink-400">
          该机构目前没有 S/A 级信息（quality=high_value 返回 0 条）。
        </div>
      )}
      {q.data && q.data.total > 0 && (
        <>
          <ul className="space-y-1">
            {q.data.items.map((a) => (
              <li key={a.article_id} className="flex items-start gap-1.5">
                <ValueTierBadge tier={a.value_tier} small />
                <div className="min-w-0">
                  <Link className="text-[13px] leading-snug underline decoration-ink-200 hover:decoration-current"
                    to={`/article/${a.article_id}`}>
                    {a.title_zh || a.title}
                  </Link>
                  <div className="mt-0.5 flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                    <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                    <span>{timeAgo(a.published_at)}</span>
                    {a.domain && <span>· {a.domain}</span>}
                    <a className="underline decoration-ink-200 hover:decoration-current"
                      href={a.url} target="_blank" rel="noreferrer noopener">原文 ↗</a>
                  </div>
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-1 text-3xs text-ink-400">共 {q.data.total} 条 S/A 级信息（显示前 5 条）</div>
        </>
      )}
    </div>
  );
}

/** 近期采集情况：来自 /publishers/{id} 的 endpoints 实时字段 */
function RecentCollection({ endpoints }: { endpoints: any[] }) {
  if (!endpoints.length) {
    return (
      <div className="card p-3">
        <SectionTitle>近期采集情况</SectionTitle>
        <div className="text-2xs text-ink-400">该机构没有登记采集入口。</div>
      </div>
    );
  }
  const states: Record<string, number> = {};
  let lastOk: string | null = null;
  let lastRun: string | null = null;
  let failing = 0;
  endpoints.forEach((e) => {
    states[e.collection_state] = (states[e.collection_state] ?? 0) + 1;
    if (e.last_success_at && (!lastOk || e.last_success_at > lastOk)) lastOk = e.last_success_at;
    if (e.last_run_at && (!lastRun || e.last_run_at > lastRun)) lastRun = e.last_run_at;
    if (e.consecutive_failures > 0) failing += 1;
  });
  return (
    <div className="card p-3">
      <SectionTitle extra={<span className="text-3xs text-ink-400">{endpoints.length} 个入口</span>}>
        近期采集情况
      </SectionTitle>
      <div className="grid grid-cols-2 gap-x-4 gap-y-1 text-2xs text-ink-500">
        <div>最近一次成功：{lastOk ? timeAgo(lastOk) : "尚未成功采集"}</div>
        <div>最近一次运行：{lastRun ? timeAgo(lastRun) : "尚未运行"}</div>
        <div>失败中的入口：{failing}</div>
        <div>已订阅：{endpoints.filter((e) => e.subscribed).length}</div>
      </div>
      <div className="mt-1.5 flex flex-wrap gap-1">
        {Object.entries(states).map(([k, v]) => (
          <span key={k}
            className={`chip ${k === "OK" ? "text-accent border-accent/40" : k === "EMPTY" ? "text-ink-400" : ""}`}>
            {k}<span className="font-mono opacity-60">{v}</span>
          </span>
        ))}
      </div>
    </div>
  );
}

export default function Sources() {
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const [q, setQ] = useState("");
  const [domain, setDomain] = useState("");
  const [region, setRegion] = useState("");
  const [tier, setTier] = useState("");
  const [sort, setSort] = useState("score");
  const [page, setPage] = useState(1);
  const [active, setActive] = useState<string | null>(sp.get("pub"));

  const selectPublisher = (pubId: string | null) => {
    setActive(pubId);
    const next = new URLSearchParams(sp);
    if (pubId) next.set("pub", pubId); else next.delete("pub");
    setSp(next, { replace: true });
  };

  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });
  const list = useQuery<Page<PublisherCard>>({
    queryKey: ["publishers", { q, domain, region, tier, sort, page }],
    queryFn: () => api.publishers({ q: q || undefined, domain: domain || undefined,
      region: region || undefined, tier: tier || undefined, sort, page, size: 40 }),
  });
  const detail = useQuery({
    queryKey: ["publisher", active],
    queryFn: () => api.publisher(active as string),
    enabled: !!active,
  });
  const subMut = useMutation({
    mutationFn: (epId: string) => api.createSubscription({ ep_id: epId }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["publisher", active] });
      qc.invalidateQueries({ queryKey: ["subscriptions"] });
    },
  });

  return (
    <div className="flex h-full min-h-0">
      <div className="w-[400px] shrink-0 border-r border-ink-200 dark:border-ink-800 flex flex-col">
        <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800 space-y-1.5">
          <div className="grid grid-cols-2 gap-1.5">
            <input className="input !py-1 text-xs col-span-2" placeholder="搜索机构名 / pub_id / 域名"
              value={q} onChange={(e) => { setQ(e.target.value); setPage(1); }} />
            <select className="input !py-1 text-2xs" value={domain}
              onChange={(e) => { setDomain(e.target.value); setPage(1); }}>
              <option value="">全部领域</option>
              {((facets.data?.domains ?? []) as Facet[]).map((f) => (
                <option key={f.value} value={f.value}>{f.value}（{f.count}）</option>
              ))}
            </select>
            <select className="input !py-1 text-2xs" value={region}
              onChange={(e) => { setRegion(e.target.value); setPage(1); }}>
              <option value="">全部地区</option>
              {((facets.data?.regions ?? []) as Facet[]).map((f) => (
                <option key={f.value} value={f.value}>{f.value}（{f.count}）</option>
              ))}
            </select>
            <select className="input !py-1 text-2xs" value={tier}
              onChange={(e) => { setTier(e.target.value); setPage(1); }}>
              <option value="">全部等级</option>
              {["L1", "L2", "L3"].map((t) => <option key={t} value={t}>{t}</option>)}
            </select>
            <select className="input !py-1 text-2xs" value={sort}
              onChange={(e) => setSort(e.target.value)}>
              <option value="score">按评分</option>
              <option value="channels">按渠道数</option>
              <option value="name">按名称</option>
            </select>
          </div>
          <div className="text-3xs text-ink-400">
            共 {list.data?.total ?? "—"} 个机构 · Phase 1 全量入库，默认只有部分订阅
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          {list.isLoading && <Loading />}
          {list.error && <ErrorBox error={list.error} />}
          {list.data?.items.map((p) => (
            <button key={p.pub_id} onClick={() => selectPublisher(p.pub_id)}
              className={`w-full text-left px-3 py-2 border-b border-ink-100 dark:border-ink-800
                ${active === p.pub_id ? "bg-accent-mute/60 dark:bg-accent/10" : "hover:bg-ink-50 dark:hover:bg-ink-900"}`}>
              <div className="flex items-start justify-between gap-2">
                <span className="text-[13px] font-medium leading-snug">{p.name}</span>
                <ScoreBadge score={p.score} />
              </div>
              <div className="mt-1 flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                <TierBadge tier={p.tier_top} />
                <span>{p.type}</span><span>·</span>
                <span>{p.country ?? "—"}</span><span>·</span>
                <span>{p.domain}</span>
                <span className="chip">{p.n_channels} 渠道</span>
                {p.subscribed > 0 && <span className="chip text-accent border-accent/40">{p.subscribed} 已订阅</span>}
              </div>
            </button>
          ))}
        </div>
        {list.data && list.data.pages > 1 && (
          <div className="flex items-center justify-between border-t border-ink-100 dark:border-ink-800 px-3 py-1.5 text-2xs">
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page <= 1}
              onClick={() => setPage(page - 1)}>上一页</button>
            <span className="text-ink-500">{page} / {list.data.pages}</span>
            <button className="btn !py-0.5 !px-2 text-3xs" disabled={page >= list.data.pages}
              onClick={() => setPage(page + 1)}>下一页</button>
          </div>
        )}
      </div>

      <div className="min-w-0 flex-1 overflow-y-auto bg-ink-50 dark:bg-ink-950">
        {!active && <Empty title="选择一个机构" hint="查看机构介绍、全部渠道、采集入口、订阅状态与历史错误。" />}
        {detail.isLoading && <Loading />}
        {detail.error && <ErrorBox error={detail.error} />}
        {detail.data && (
          <div className="p-5 max-w-[62rem]">
            <h1 className="text-lg font-semibold">{detail.data.publisher.name}</h1>
            <div className="mt-1 flex flex-wrap items-center gap-2 text-2xs text-ink-500">
              <TierBadge tier={detail.data.publisher.tier_top} />
              <span>{detail.data.publisher.type}</span>
              <span>{detail.data.publisher.country} / {detail.data.publisher.region}</span>
              <span>{detail.data.publisher.domain}</span>
              <ScoreBadge score={detail.data.publisher.score} />
              <span>文章 {detail.data.article_count}</span>
              {detail.data.publisher.homepage && (
                <a className="underline" href={detail.data.publisher.homepage}
                  target="_blank" rel="noreferrer noopener">官网 ↗</a>
              )}
            </div>
            {detail.data.publisher.background && (
              <p className="mt-3 text-[13px] leading-relaxed text-ink-600 dark:text-ink-300">
                {detail.data.publisher.background}
              </p>
            )}
            {detail.data.publisher.interest_note && (
              <div className="mt-2 rounded border border-amber-300/50 bg-amber-50/70 dark:bg-amber-950/20 px-2.5 py-1.5 text-2xs text-amber-800 dark:text-amber-300">
                <span className="font-medium">利益相关（interest_note）：</span>
                {detail.data.publisher.interest_note}
              </div>
            )}

            <div className="mt-3 grid gap-2 lg:grid-cols-2">
              <RecentHighValue pubId={detail.data.publisher.pub_id} />
              <RecentCollection endpoints={detail.data.endpoints} />
            </div>

            <SectionTitle>信息渠道（{detail.data.channels.length}）</SectionTitle>
            <div className="space-y-1.5">
              {detail.data.channels.map((c: any) => {
                const eps = detail.data.endpoints.filter((e: any) => e.ch_id === c.ch_id);
                return (
                  <div key={c.ch_id} className="card p-2.5">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="text-[13px] font-medium">{c.name}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                          <TierBadge tier={c.tier} />
                          <span>{c.content_type}</span><span>·</span>
                          <span>{c.update_freq ?? "—"}</span><span>·</span>
                          <span>{c.access ?? "—"}</span>
                          <ScoreBadge score={c.score} />
                          <span className="chip">{c.status}</span>
                        </div>
                      </div>
                      {c.url && (
                        <a className="btn !py-0.5 !px-2 text-3xs" href={c.url} target="_blank"
                          rel="noreferrer noopener">打开</a>
                      )}
                    </div>
                    {c.tier_reason && (
                      <div className="mt-1 text-3xs text-ink-400">等级依据：{c.tier_reason}</div>
                    )}
                    <div className="mt-1.5 space-y-1">
                      {eps.map((e: any) => (
                        <div key={e.ep_id} className="flex flex-wrap items-center gap-1.5 text-3xs">
                          <span className="chip font-mono">{e.kind}</span>
                          <span className="chip">{e.phase1_status}</span>
                          <span className={`chip ${e.collection_state === "OK" ? "text-accent border-accent/40" : ""}`}>
                            {e.collection_state}
                          </span>
                          <span className="truncate max-w-[380px] text-ink-400">{e.url}</span>
                          {e.subscribed ? (
                            <span className="chip text-accent border-accent/40">已订阅</span>
                          ) : e.kind === "listing" ? (
                            <span className="chip text-ink-400"
                              title="网页列表入口需要先配置 HTML 选择器（config/adapters/*.yaml）才能自动采集；未配置时请直接阅读原文">
                              需适配器
                            </span>
                          ) : (
                            <button className="btn !py-0 !px-1.5 text-3xs"
                              onClick={() => subMut.mutate(e.ep_id)}
                              disabled={subMut.isPending}>订阅</button>
                          )}
                          {e.consecutive_failures > 0 && (
                            <span className="chip text-red-600 border-red-400/40">失败 {e.consecutive_failures}</span>
                          )}
                        </div>
                      ))}
                      {eps.length === 0 && <div className="text-3xs text-ink-400">该渠道没有可用入口</div>}
                    </div>
                  </div>
                );
              })}
            </div>

            {detail.data.evidence?.length > 0 && (
              <>
                <SectionTitle>证据（Phase 1 采集）</SectionTitle>
                <ul className="space-y-1 text-3xs text-ink-500">
                  {detail.data.evidence.map((e: any, i: number) => (
                    <li key={i}>
                      <a className="underline" href={e.source_url} target="_blank" rel="noreferrer noopener">
                        {e.source_url}
                      </a>
                      {e.claim ? ` — ${e.claim}` : ""}
                    </li>
                  ))}
                </ul>
              </>
            )}
            {subMut.error && <ErrorBox error={subMut.error} />}
          </div>
        )}
      </div>
    </div>
  );
}


