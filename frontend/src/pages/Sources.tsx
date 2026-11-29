import { useEffect, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import {
  ContentKindChip,
  Empty,
  ErrorBox,
  Loading,
  ScoreBadge,
  SectionTitle,
  TierBadge,
  ValueTierBadge,
} from "../components/ui";
import { SegmentedTabs } from "../components/UIPrimitives";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatNumber,
  formatRelativeShanghai,
} from "../lib/format";
import {
  ENDPOINT_STATUS_META,
  TONE_STYLES,
  channelAccessLabel,
  channelFreqLabel,
  channelKindLabel,
  endpointStatusMeta,
  getEnumMeta,
} from "../lib/labels";
import { ArticleCard, Facet, Page, PublisherCard } from "../types";

function RecentHighValue({ pubId }: { pubId: string }) {
  const q = useQuery<Page<ArticleCard>>({
    queryKey: ["pub-highvalue", pubId],
    queryFn: () =>
      api.articles({ pub_id: pubId, quality: "high_value", size: 5, sort: "global", page: 1 }),
  });

  return (
    <div className="card p-3.5">
      <SectionTitle extra={<span className="text-[10px] text-slate-400">S/A 级 · 按重要度</span>}>
        近期高价值产出
      </SectionTitle>
      {q.isLoading && <Loading label="读取高价值产出…" />}
      {q.error && <ErrorBox error={q.error} />}
      {q.data && q.data.total === 0 && (
        <div className="text-xs text-slate-400">该机构暂未产出 S/A 级精选条目。</div>
      )}
      {q.data && q.data.total > 0 && (
        <>
          <ul className="space-y-2">
            {q.data.items.map((a) => (
              <li key={a.article_id} className="flex items-start gap-2">
                <ValueTierBadge tier={a.value_tier} small />
                <div className="min-w-0 flex-1">
                  <Link
                    className="text-xs font-medium leading-snug text-slate-800 hover:text-emerald-700 hover:underline dark:text-slate-100 dark:hover:text-emerald-300"
                    to={`/article/${a.article_id}`}
                  >
                    {cleanTitle(a.title_zh || a.title)}
                  </Link>
                  <div className={clsx("mt-0.5 flex flex-wrap items-center gap-1.5 text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                    <span>
                      {a.published_at ? formatRelativeShanghai(a.published_at) : "日期未载明"}
                    </span>
                    {a.domain && <span>· {a.domain}</span>}
                  </div>
                </div>
              </li>
            ))}
          </ul>
          <div className={clsx("mt-2 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
            共 {q.data.total} 条 S/A 级记录（展示前 5 条）
          </div>
        </>
      )}
    </div>
  );
}

function RecentCollection({ endpoints }: { endpoints: any[] }) {
  if (!endpoints.length) {
    return (
      <div className="card p-3.5">
        <SectionTitle>采集入口运行健康度</SectionTitle>
        <div className="text-xs text-slate-400">该机构暂未登记采集入口。</div>
      </div>
    );
  }
  const states: Record<string, number> = {};
  let lastOk: string | null = null;
  let lastRun: string | null = null;
  let failing = 0;
  endpoints.forEach((e) => {
    const st = e.collection_state || "NOT_VERIFIED";
    states[st] = (states[st] ?? 0) + 1;
    if (e.last_success_at && (!lastOk || e.last_success_at > lastOk)) lastOk = e.last_success_at;
    if (e.last_run_at && (!lastRun || e.last_run_at > lastRun)) lastRun = e.last_run_at;
    if (e.consecutive_failures > 0) failing += 1;
  });

  return (
    <div className="card p-3.5">
      <SectionTitle extra={<span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>{endpoints.length} 个入口</span>}>
        采集入口运行健康度
      </SectionTitle>
      <div className={clsx("grid grid-cols-2 gap-x-4 gap-y-1.5 text-xs text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
        <div>最近成功：{lastOk ? formatRelativeShanghai(lastOk) : "尚未采集"}</div>
        <div>最近运行：{lastRun ? formatRelativeShanghai(lastRun) : "尚未运行"}</div>
        <div>失败入口：{failing}</div>
        <div>已订阅：{endpoints.filter((e) => e.subscribed).length}</div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {Object.entries(states).map(([k, v]) => {
          const sm = getEnumMeta(ENDPOINT_STATUS_META, k, k);
          return (
            <span key={k} className={clsx("chip", TONE_STYLES[sm.tone].badge, TABULAR_NUM_CLASS)}>
              {sm.label} {v}
            </span>
          );
        })}
      </div>
    </div>
  );
}

export default function Sources() {
  const nav = useNavigate();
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
    if (pubId) next.set("pub", pubId);
    else next.delete("pub");
    setSp(next, { replace: true });
  };

  const facets = useQuery({ queryKey: ["facets"], queryFn: api.facets, staleTime: 300_000 });
  const list = useQuery<Page<PublisherCard>>({
    queryKey: ["publishers", { q, domain, region, tier, sort, page }],
    queryFn: () =>
      api.publishers({
        q: q || undefined,
        domain: domain || undefined,
        region: region || undefined,
        tier: tier || undefined,
        sort,
        page,
        size: 40,
      }),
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

  // 自动选中首个发布机构，消除右侧空白
  useEffect(() => {
    const items = list.data?.items ?? [];
    if (!items.length) return;
    const exists = active && items.some((p) => p.pub_id === active);
    if (!exists && !sp.get("pub")) {
      selectPublisher(items[0].pub_id);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [list.data?.items]);

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 顶部信源库 / 候选信源切换条 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2 dark:border-slate-800 dark:bg-slate-900">
        <SegmentedTabs
          size="sm"
          value="library"
          onChange={(k) => {
            if (k === "candidates") nav("/sources/candidates");
          }}
          items={[
            {
              key: "library",
              label: "正式权威信源库",
              count: list.data?.total != null ? formatNumber(list.data.total) : undefined,
              tone: "emerald",
            },
            {
              key: "candidates",
              label: "发现候选信源",
              tone: "indigo",
            },
          ]}
        />
        <span className="text-[11px] text-slate-400">
          Phase 1 机构 → 渠道 → 入口三级目录 · 默认仅订阅精选可用入口
        </span>
      </div>

      <div className="flex min-h-0 flex-1 overflow-hidden">
        {/* 左栏：机构列表 */}
        <div className="flex w-[400px] shrink-0 flex-col border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
          <div className="space-y-1.5 border-b border-slate-100 p-3 dark:border-slate-800">
            <div className="grid grid-cols-2 gap-1.5">
              <input
                className="input col-span-2 !py-1 text-xs"
                placeholder="搜索机构名 / pub_id / 域名…"
                value={q}
                onChange={(e) => {
                  setQ(e.target.value);
                  setPage(1);
                }}
              />
              <select
                className="input !py-1 text-[11px]"
                value={domain}
                onChange={(e) => {
                  setDomain(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部领域</option>
                {((facets.data?.domains ?? []) as Facet[]).map((f) => (
                  <option key={f.value} value={f.value}>
                    {f.value}（{f.count}）
                  </option>
                ))}
              </select>
              <select
                className="input !py-1 text-[11px]"
                value={region}
                onChange={(e) => {
                  setRegion(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部地区</option>
                {((facets.data?.regions ?? []) as Facet[]).map((f) => (
                  <option key={f.value} value={f.value}>
                    {f.value}（{f.count}）
                  </option>
                ))}
              </select>
              <select
                className="input !py-1 text-[11px]"
                value={tier}
                onChange={(e) => {
                  setTier(e.target.value);
                  setPage(1);
                }}
              >
                <option value="">全部等级</option>
                {["L1", "L2", "L3"].map((t) => (
                  <option key={t} value={t}>
                    {t} 级信源
                  </option>
                ))}
              </select>
              <select
                className="input !py-1 text-[11px]"
                value={sort}
                onChange={(e) => setSort(e.target.value)}
              >
                <option value="score">按机构评分</option>
                <option value="channels">按渠道数</option>
                <option value="name">按名称</option>
              </select>
            </div>
            <div className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
              匹配 {list.data?.total != null ? formatNumber(list.data.total) : "—"} 个权威机构
            </div>
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800">
            {list.isLoading && <Loading label="载入信源目录…" />}
            {list.error && <ErrorBox error={list.error} />}
            {list.data?.items.map((p) => (
              <button
                key={p.pub_id}
                type="button"
                onClick={() => selectPublisher(p.pub_id)}
                className={clsx(
                  "w-full px-3 py-2.5 text-left transition-colors",
                  active === p.pub_id
                    ? "bg-emerald-500/10 border-l-2 border-l-emerald-500 dark:bg-emerald-500/15"
                    : "hover:bg-slate-50 dark:hover:bg-slate-800/50",
                )}
              >
                <div className="flex items-start justify-between gap-2">
                  <span className="text-[13px] font-medium leading-snug text-slate-900 dark:text-slate-50">
                    {cleanTitle(p.name)}
                  </span>
                  <ScoreBadge score={p.score} />
                </div>
                <div className={clsx("mt-1 flex flex-wrap items-center gap-1.5 text-[10.5px] text-slate-400", TABULAR_NUM_CLASS)}>
                  <TierBadge tier={p.tier_top} />
                  <span>{p.type}</span>
                  <span>·</span>
                  <span>{p.country ?? "—"}</span>
                  <span>·</span>
                  <span>{p.domain}</span>
                  <span className="chip">{p.n_channels} 渠道</span>
                  {p.subscribed > 0 && (
                    <span className={clsx("chip", TONE_STYLES.emerald.badge)}>
                      {p.subscribed} 已订阅
                    </span>
                  )}
                </div>
              </button>
            ))}
          </div>

          {list.data && list.data.pages > 1 && (
            <div className="flex items-center justify-between border-t border-slate-200 px-3 py-1.5 text-xs dark:border-slate-800">
              <button
                type="button"
                className="btn !py-0.5 !px-2 text-[11px]"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                上一页
              </button>
              <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
                {page} / {list.data.pages}
              </span>
              <button
                type="button"
                className="btn !py-0.5 !px-2 text-[11px]"
                disabled={page >= list.data.pages}
                onClick={() => setPage(page + 1)}
              >
                下一页
              </button>
            </div>
          )}
        </div>

        {/* 右栏：机构与渠道详情 */}
        <div className="min-w-0 flex-1 overflow-y-auto bg-slate-50/70 dark:bg-[#0B0F17]">
          {!active && (
            <Empty
              title="选择一个发布机构"
              hint="查看机构背景、利益相关说明、全部渠道、采集入口及近期高价值产出。"
            />
          )}
          {detail.isLoading && <Loading label="读取机构详情…" />}
          {detail.error && <ErrorBox error={detail.error} />}
          {detail.data && (
            <div className="mx-auto max-w-4xl space-y-4 p-5">
              <div>
                <h1 className="text-lg font-semibold text-slate-900 dark:text-slate-50">
                  {cleanTitle(detail.data.publisher.name)}
                </h1>
                <div className={clsx("mt-1.5 flex flex-wrap items-center gap-2 text-xs text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                  <TierBadge tier={detail.data.publisher.tier_top} />
                  <span>{detail.data.publisher.type}</span>
                  <span>
                    {detail.data.publisher.country} / {detail.data.publisher.region}
                  </span>
                  <span>{detail.data.publisher.domain}</span>
                  <ScoreBadge score={detail.data.publisher.score} />
                  <span>文章 {formatNumber(detail.data.article_count)}</span>
                  {detail.data.publisher.homepage && (
                    <a
                      className="text-emerald-700 underline dark:text-emerald-400"
                      href={detail.data.publisher.homepage}
                      target="_blank"
                      rel="noreferrer noopener"
                    >
                      机构官网 ↗
                    </a>
                  )}
                </div>
              </div>

              {detail.data.publisher.background && (
                <p className="text-[13px] leading-relaxed text-slate-600 dark:text-slate-300">
                  {cleanSummary(detail.data.publisher.background)}
                </p>
              )}

              {detail.data.publisher.interest_note && (
                <div className="rounded-lg border border-amber-500/35 bg-amber-50/70 px-3 py-2 text-xs text-amber-800 dark:bg-amber-950/25 dark:text-amber-300">
                  <span className="font-semibold">利益相关注记：</span>
                  {detail.data.publisher.interest_note}
                </div>
              )}

              <div className="grid gap-3 lg:grid-cols-2">
                <RecentHighValue pubId={detail.data.publisher.pub_id} />
                <RecentCollection endpoints={detail.data.endpoints} />
              </div>

              <section className="space-y-2">
                <SectionTitle>信息渠道与采集入口（{detail.data.channels.length}）</SectionTitle>
                <div className="space-y-2">
                  {detail.data.channels.map((c: any) => {
                    const eps = detail.data.endpoints.filter((e: any) => e.ch_id === c.ch_id);
                    const chSt = endpointStatusMeta(c.status);
                    return (
                      <div key={c.ch_id} className="card p-3">
                        <div className="flex items-start justify-between gap-2">
                          <div>
                            <div className="text-[13px] font-medium text-slate-900 dark:text-slate-50">
                              {cleanTitle(c.name)}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400">
                              <TierBadge tier={c.tier} />
                              <span>{c.content_type}</span>
                              <span>·</span>
                              <span>{channelFreqLabel(c.update_freq)}</span>
                              <span>·</span>
                              <span>{channelAccessLabel(c.access)}</span>
                              <ScoreBadge score={c.score} />
                              <span className={clsx("chip", TONE_STYLES[chSt.tone].badge)}>
                                {chSt.label}
                              </span>
                            </div>
                          </div>
                          {c.url && (
                            <a
                              className="btn !py-0.5 !px-2 text-[11px]"
                              href={c.url}
                              target="_blank"
                              rel="noreferrer noopener"
                            >
                              打开 ↗
                            </a>
                          )}
                        </div>
                        {c.tier_reason && (
                          <div className="mt-1.5 text-[11px] text-slate-400">
                            定级依据：{c.tier_reason}
                          </div>
                        )}
                        <div className="mt-2 space-y-1.5 border-t border-slate-100 pt-2 dark:border-slate-800">
                          {eps.map((e: any) => {
                            const p1Meta = endpointStatusMeta(e.phase1_status);
                            const colMeta = endpointStatusMeta(e.collection_state);
                            return (
                              <div key={e.ep_id} className="flex flex-wrap items-center gap-1.5 text-[11px]">
                                <span className="chip">{channelKindLabel(e.kind)}</span>
                                <span className={clsx("chip", TONE_STYLES[p1Meta.tone].badge)}>
                                  {p1Meta.label}
                                </span>
                                <span className={clsx("chip", TONE_STYLES[colMeta.tone].badge)}>
                                  运行：{colMeta.label}
                                </span>
                                <span
                                  className="max-w-[340px] truncate font-mono text-[10px] text-slate-400"
                                  title={e.url}
                                >
                                  {e.url}
                                </span>
                                {e.subscribed ? (
                                  <span className={clsx("chip", TONE_STYLES.emerald.badge)}>
                                    已订阅
                                  </span>
                                ) : e.kind === "listing" ? (
                                  <span
                                    className={clsx("chip", TONE_STYLES.amber.badge)}
                                    title="网页列表需配置 HTML 适配器后才可自动采集"
                                  >
                                    需定制解析器
                                  </span>
                                ) : (
                                  <button
                                    type="button"
                                    className="btn !py-0.5 !px-2 text-[10px]"
                                    onClick={() => subMut.mutate(e.ep_id)}
                                    disabled={subMut.isPending}
                                  >
                                    启用订阅
                                  </button>
                                )}
                                {e.consecutive_failures > 0 && (
                                  <span className={clsx("chip", TONE_STYLES.rose.badge, TABULAR_NUM_CLASS)}>
                                    连续失败 {e.consecutive_failures}
                                  </span>
                                )}
                              </div>
                            );
                          })}
                          {eps.length === 0 && (
                            <div className="text-[11px] text-slate-400">该渠道暂未登记可执行入口</div>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              </section>

              {detail.data.evidence?.length > 0 && (
                <section className="card p-3.5">
                  <SectionTitle>Phase 1 机构入库核验证据</SectionTitle>
                  <ul className="space-y-1 text-xs text-slate-500">
                    {detail.data.evidence.map((e: any, i: number) => (
                      <li key={i} className="truncate">
                        <a
                          className="text-emerald-700 underline dark:text-emerald-400"
                          href={e.source_url}
                          target="_blank"
                          rel="noreferrer noopener"
                        >
                          {e.source_url}
                        </a>
                        {e.claim ? ` — ${cleanSummary(e.claim)}` : ""}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {subMut.error && <ErrorBox error={subMut.error} />}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
