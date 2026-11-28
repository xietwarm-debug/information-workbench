import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "../api";
import ArticleDetailPane from "../components/ArticleDetail";
import {
  ContentKindChip, CountChip, Empty, ErrorBox, Loading, SectionTitle, TimeStateChip,
  ValueTierBadge, timeAgo,
} from "../components/ui";
import { ArticleCard, HomeData } from "../types";

const todayLocal = () => {
  const d = new Date();
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
};

export default function Today() {
  const qc = useQueryClient();
  const [sp, setSp] = useSearchParams();
  const [selected, setSelected] = useState<number | null>(null);
  const [day, setDay] = useState<string>(sp.get("day") || todayLocal());
  const [showAllPending, setShowAllPending] = useState(false);

  const changeDay = (next: string) => {
    setDay(next);
    setSelected(null);
    const p = new URLSearchParams(sp);
    if (next === todayLocal()) p.delete("day"); else p.set("day", next);
    setSp(p, { replace: true });
  };

  const home = useQuery<HomeData>({
    queryKey: ["home", day],
    queryFn: () => api.home(day),
    refetchInterval: 120_000,
  });

  const genMut = useMutation({
    mutationFn: () => api.generateBrief(day, { window_hours: 24, ai: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["home"] });
      qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });

  const d = home.data;
  const stats = d?.stats;
  const th = d?.thresholds_explained;
  const top = d?.top_changes ?? [];
  const pending = d?.pending ?? [];
  const pendingShown = showAllPending ? pending : pending.slice(0, 8);
  const personal = d?.personal ?? [];
  const domains = d?.domains ?? [];
  const watch = d?.watchlist ?? [];

  const windowText = useMemo(() => {
    if (!d) return "";
    const f = (s: string) => new Date(s).toLocaleString("zh-CN", {
      month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
    });
    return `${f(d.window.start)} → ${f(d.window.end)}（${d.timezone}）`;
  }, [d]);

  return (
    <div className="flex h-full min-h-0">
      {/* ---------------- 左：今日情报（/home 的真实准入结果） ---------------- */}
      <div className="w-[400px] shrink-0 border-r border-ink-200 dark:border-ink-800 overflow-y-auto">
        <div className="px-3 py-2 border-b border-ink-100 dark:border-ink-800">
          <div className="flex items-baseline justify-between gap-2">
            <h1 className="text-sm font-semibold text-ink-900 dark:text-ink-50">今日情报</h1>
            <input type="date" className="input !w-32 !py-0.5 text-2xs" value={day}
              onChange={(e) => changeDay(e.target.value)} />
          </div>
          {/* 精简计数（不放大数字） */}
          {stats && (
            <div className="mt-1.5 flex flex-wrap gap-1">
              <CountChip label="窗口内候选" value={stats.candidates} />
              <CountChip label="入选" value={stats.selected} tone="accent"
                title="通过 S/A + 门槛 + 配额的真实入选条数" />
              <CountChip label="待判断" value={stats.pending} tone="warn"
                title="尚未通过价值判定或时间异常，不计入今日重要变化" />
              <CountChip label="新增/更新" value={stats.new_or_updated ?? 0} />
              <CountChip label="历史补采" value={stats.backfill ?? stats.backfill_collected_today ?? 0}
                title="今天采集到、但发布于更早的历史内容；历史补采不进今日情报" />
              <CountChip label="时间未知" value={stats.unknown_date ?? 0} />
              <CountChip label="未来日期" value={stats.future_date ?? 0} />
            </div>
          )}
          {windowText && <div className="mt-1 text-3xs text-ink-400">窗口 {windowText}</div>}
          {d && (
            <div className="mt-1 flex flex-wrap items-center gap-1 text-3xs text-ink-400">
              <span className="chip">简报 AI: {d.brief.ai_status ?? "未生成"}</span>
              <span className="chip">
                {d.brief.generated_at ? `生成于 ${timeAgo(d.brief.generated_at)}` : "尚未生成"}
              </span>
            </div>
          )}
        </div>

        {home.isLoading && <Loading label="读取今日情报…" />}
        {home.error && <ErrorBox error={home.error} />}

        {d && (
          <>
            {/* ---- ① 今日最重要的变化 ---- */}
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle extra={
                <span className="text-3xs text-ink-400">
                  已过 S/A + 门槛 + 配额（每机构≤{th?.per_publisher}、每领域≤{th?.per_domain}、同事件一条）
                </span>
              }>
                今日最重要的变化
              </SectionTitle>

              {top.length === 0 ? (
                <div className="rounded-md border border-dashed border-ink-300 dark:border-ink-700 px-2.5 py-2.5 space-y-1.5">
                  <div className="text-[13px] font-medium text-ink-600 dark:text-ink-300">
                    今天没有达到首页门槛的重要变化
                  </div>
                  <div className="text-2xs text-ink-500 dark:text-ink-400 leading-relaxed">
                    原因（接口返回）：{stats?.empty_reason ?? "未说明"}
                  </div>
                  {th && (
                    <div className="text-3xs text-ink-400 leading-relaxed">
                      门限说明：{th.tier ?? "只收 S / A 级"}；全球重要性 ≥ {th.global_importance}；
                      置信度 ≥ {Math.round(th.confidence * 100)}%；完整性 ≥ {th.completeness}；
                      同机构 ≤ {th.per_publisher} 条、同领域 ≤ {th.per_domain} 条；最多 {th.max_items} 条。
                    </div>
                  )}
                  <div className="text-3xs text-ink-400">
                    这里不会用最新列表硬凑。想看全部信息请到{" "}
                    <Link className="underline" to="/latest">最新信息</Link>，或看下方「尚待判断候选」。
                  </div>
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {top.map((a, i) => (
                    <li key={a.article_id}>
                      <button
                        className={`w-full text-left rounded px-1.5 py-1.5 transition-colors
                          ${selected === a.article_id
                            ? "bg-accent-mute/70 dark:bg-accent/10"
                            : "hover:bg-ink-50 dark:hover:bg-ink-900"}`}
                        onClick={() => setSelected(a.article_id)}>
                        <div className="flex items-start gap-1.5">
                          <span className="text-3xs font-mono text-ink-400 mt-0.5 w-3 shrink-0">{i + 1}</span>
                          <div className="min-w-0 flex-1">
                            <div className="text-[13px] font-medium leading-snug text-ink-800 dark:text-ink-100">
                              {a.title_zh || a.title}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-1">
                              <ValueTierBadge tier={a.value_tier} small />
                              <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                              <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                            </div>
                            {a.summary && (
                              <div className="mt-1 text-2xs leading-relaxed text-ink-500 dark:text-ink-400">
                                {a.summary}
                              </div>
                            )}
                            <ReasonLine card={a} />
                            <div className="mt-1 flex flex-wrap items-center gap-1.5 text-3xs text-ink-400">
                              <span className="font-medium text-ink-500 dark:text-ink-300">
                                {a.publisher ?? "未知机构"}
                              </span>
                              <span>·</span>
                              <span title={a.published_at ?? ""}>{timeAgo(a.published_at)}</span>
                              {a.domain && (<><span>·</span><span>{a.domain}</span></>)}
                              <a className="underline decoration-ink-300 hover:decoration-current"
                                href={a.url} target="_blank" rel="noreferrer noopener"
                                onClick={(e) => e.stopPropagation()}>
                                原文 ↗
                              </a>
                            </div>
                          </div>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* ---- ② 你的重点关注 ---- */}
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle extra={<span className="text-3xs text-ink-400">关注主题命中</span>}>
                你的重点关注
              </SectionTitle>
              {personal.length === 0 ? (
                <div className="text-2xs text-ink-400 leading-relaxed">
                  当前窗口内没有命中你的关注主题。<Link className="underline" to="/topics">去「关注主题」</Link>
                  新建或运行一次主题匹配后，这里会显示命中的信息。
                </div>
              ) : (
                <ul className="space-y-1">
                  {personal.map((a) => (
                    <li key={`${a.article_id}-${a.topic ?? ""}`}>
                      <button className="w-full text-left rounded px-1.5 py-1 hover:bg-ink-50 dark:hover:bg-ink-900"
                        onClick={() => setSelected(a.article_id)}>
                        <div className="flex items-center gap-1 text-3xs text-ink-400">
                          {a.topic && <span className="chip text-accent border-accent/40">{a.topic}</span>}
                          <ValueTierBadge tier={a.value_tier} small />
                          <span>{timeAgo(a.published_at)}</span>
                        </div>
                        <div className="mt-0.5 text-[13px] leading-snug">{a.title_zh || a.title}</div>
                        {a.match_reason && (
                          <div className="text-3xs text-ink-400 line-clamp-1">命中理由：{a.match_reason}</div>
                        )}
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* ---- ③ 十二领域动态 ---- */}
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle extra={<span className="text-3xs text-ink-400">窗口内 NEW/UPDATED</span>}>
                十二领域动态
              </SectionTitle>
              {domains.length === 0 ? (
                <div className="text-2xs text-ink-400">窗口内没有任何领域的新信息。</div>
              ) : (
                <table className="w-full text-3xs">
                  <thead className="text-ink-400">
                    <tr>
                      <th className="text-left font-medium py-0.5">领域</th>
                      <th className="text-right font-medium">总</th>
                      <th className="text-right font-medium text-signal-high">S</th>
                      <th className="text-right font-medium text-accent">A</th>
                      <th className="text-right font-medium">B</th>
                      <th className="text-right font-medium">C</th>
                    </tr>
                  </thead>
                  <tbody>
                    {domains.map((row) => (
                      <tr key={row.domain}
                        className="border-t border-ink-100 dark:border-ink-800 hover:bg-ink-50 dark:hover:bg-ink-900">
                        <td className="py-0.5 pr-1 truncate max-w-[150px]">
                          <Link className="hover:underline" to={`/latest?domain=${encodeURIComponent(row.domain)}`}
                            title={`查看「${row.domain}」的全部信息`}>
                            {row.domain}
                          </Link>
                        </td>
                        <td className="text-right font-mono">{row.total}</td>
                        <td className="text-right font-mono">{row.S || ""}</td>
                        <td className="text-right font-mono">{row.A || ""}</td>
                        <td className="text-right font-mono">{row.B || ""}</td>
                        <td className="text-right font-mono">{row.C || ""}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
              <div className="mt-1 flex flex-wrap gap-1">
                {domains.filter((x) => x.S + x.A > 0).map((row) => (
                  <span key={row.domain} className="chip">
                    {row.domain}
                    {row.S > 0 && <span className="font-mono text-signal-high">S{row.S}</span>}
                    {row.A > 0 && <span className="font-mono text-accent">A{row.A}</span>}
                  </span>
                ))}
                {domains.every((x) => x.S + x.A === 0) && (
                  <span className="text-3xs text-ink-400">各领域窗口内都没有 S/A 级信息</span>
                )}
              </div>
            </div>

            {/* ---- 今日简报（真实接口字段，生成按钮有真实行为） ---- */}
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800">
              <SectionTitle extra={
                <button className="btn !py-0.5 !px-2 text-3xs" onClick={() => genMut.mutate()}
                  disabled={genMut.isPending}>
                  {genMut.isPending ? "生成中…" : d.brief.exists ? "重新生成" : "生成简报"}
                </button>
              }>
                今日简报 · {d.day}
              </SectionTitle>
              <div className="flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                <span className="chip">AI: {d.brief.ai_status ?? "未生成"}</span>
                <span className="chip">
                  {d.brief.generated_at ? `生成于 ${timeAgo(d.brief.generated_at)}` : "尚未生成"}
                </span>
              </div>
              {d.brief.narrative_zh && (
                <p className="mt-1.5 text-2xs leading-relaxed text-ink-600 dark:text-ink-300">
                  {d.brief.narrative_zh}
                </p>
              )}
              {genMut.error && <ErrorBox error={genMut.error} />}
            </div>

            {/* ---- 尚待判断候选（独立区块，绝不混入今日重要变化） ---- */}
            <div className="px-3 py-2.5 border-b border-ink-100 dark:border-ink-800 bg-amber-50/40 dark:bg-amber-950/10">
              <SectionTitle extra={
                pending.length > 8 ? (
                  <button className="btn btn-ghost !py-0.5 !px-1.5 text-3xs"
                    onClick={() => setShowAllPending((v) => !v)}>
                    {showAllPending ? "收起" : `展开全部 ${pending.length} 条`}
                  </button>
                ) : undefined
              }>
                尚待判断候选（{pending.length}）
              </SectionTitle>
              <div className="mb-1.5 text-3xs text-amber-800 dark:text-amber-300 leading-relaxed">
                这些还没通过价值判定（U 级未分析 / 时间状态异常），<b>不是重大事件</b>，
                所以不计入上面的「今日最重要的变化」。
              </div>
              {pending.length === 0 ? (
                <div className="text-2xs text-ink-400">窗口内没有进入待判断区的候选。</div>
              ) : (
                <ul className="space-y-0.5">
                  {pendingShown.map((a) => (
                    <li key={a.article_id}>
                      <button className="w-full text-left rounded px-1 py-0.5 hover:bg-ink-50 dark:hover:bg-ink-900"
                        onClick={() => setSelected(a.article_id)}>
                        <div className="text-2xs leading-snug text-ink-600 dark:text-ink-300 line-clamp-2">
                          {a.title_zh || a.title}
                        </div>
                        <div className="flex flex-wrap items-center gap-1 text-3xs text-ink-400">
                          <ValueTierBadge tier={a.value_tier} small />
                          <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                          <span className="truncate max-w-[110px]">{a.publisher ?? "未知机构"}</span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>

            {/* ---- 值得继续观察（B 级、影响未明） ---- */}
            {watch.length > 0 && (
              <div className="px-3 py-2.5">
                <SectionTitle extra={<span className="text-3xs text-ink-400">B 级但证据强、影响未明</span>}>
                  值得继续观察
                </SectionTitle>
                <ul className="space-y-0.5">
                  {watch.slice(0, 6).map((a) => (
                    <li key={a.article_id}>
                      <button className="w-full text-left text-2xs leading-snug rounded px-1 py-0.5
                        hover:bg-ink-50 dark:hover:bg-ink-900"
                        onClick={() => setSelected(a.article_id)}>
                        <ValueTierBadge tier={a.value_tier} small />
                        <span className="ml-1">{a.title_zh || a.title}</span>
                        <span className="ml-1 text-ink-400">· {a.publisher}</span>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </div>

      {/* ---------------- 右：详情 ---------------- */}
      <div className="min-w-0 flex-1 bg-ink-50 dark:bg-ink-950">
        {selected ? (
          <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
        ) : (
          <Empty title="选择一条信息开始阅读"
            hint="今日重要变化按价值层级与门限选出；点开后右侧显示判定依据、原文证据与完整正文。" />
        )}
      </div>
    </div>
  );
}

/** 推荐理由：来自规则的 value_detail.reasons（真实字段，不编造） */
function ReasonLine({ card }: { card: ArticleCard }) {
  const reasons = card.value_detail?.reasons ?? [];
  if (!reasons.length) return null;
  return (
    <div className="mt-1 text-3xs leading-relaxed text-ink-400">
      <span className="text-ink-500 dark:text-ink-400">推荐理由：</span>
      {reasons.slice(0, 3).join("；")}
    </div>
  );
}
