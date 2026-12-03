import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import ArticleDetailPane from "../components/ArticleDetail";
import {
  ContentKindChip,
  CountChip,
  Empty,
  ErrorBox,
  Loading,
  SectionTitle,
  TimeStateChip,
  ValueTierBadge,
} from "../components/ui";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";
import { BRIEF_AI_STATUS_META, getEnumMeta } from "../lib/labels";
import { ArticleCard, HomeData } from "../types";
import { MaterialViewBar } from "../components/MaterialViewBar";
import { splitMaterials } from "../lib/materialView";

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
  // v0.6.2：默认可读一手材料视图（隐藏 未来/无正文/纯索引，可一键恢复）
  const [showAllMaterials, setShowAllMaterials] = useState(false);

  const changeDay = (next: string) => {
    setDay(next);
    setSelected(null);
    const p = new URLSearchParams(sp);
    if (next === todayLocal()) p.delete("day");
    else p.set("day", next);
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
  const topAll = d?.top_changes ?? [];
  const pendingAll = d?.pending ?? [];
  const topMaterials = useMemo(() => splitMaterials(topAll, showAllMaterials), [topAll, showAllMaterials]);
  const pendingMaterials = useMemo(
    () => splitMaterials(pendingAll, showAllMaterials),
    [pendingAll, showAllMaterials],
  );
  const top = topMaterials.visible;
  const pending = pendingMaterials.visible;
  const materialCounts = useMemo(
    () => ({
      future: topMaterials.counts.future + pendingMaterials.counts.future,
      no_body: topMaterials.counts.no_body + pendingMaterials.counts.no_body,
      index: topMaterials.counts.index + pendingMaterials.counts.index,
      nonprimary: topMaterials.counts.nonprimary + pendingMaterials.counts.nonprimary,
    }),
    [topMaterials, pendingMaterials],
  );
  const materialHidden = topMaterials.hiddenCount + pendingMaterials.hiddenCount;
  const pendingShown = showAllPending ? pending : pending.slice(0, 8);
  const personal = d?.personal ?? [];
  const domains = d?.domains ?? [];
  const watch = d?.watchlist ?? [];

  // 自动定位首条有效文章，避免右侧空白
  useEffect(() => {
    if (selected !== null) return;
    const first = top[0] ?? personal[0] ?? watch[0] ?? pending[0];
    if (first) setSelected(first.article_id);
  }, [selected, top, personal, watch, pending]);

  const windowText = useMemo(() => {
    if (!d) return "";
    return `${formatPrecisionDate(d.window.start, "EXACT")} → ${formatPrecisionDate(d.window.end, "EXACT")}（UTC+8）`;
  }, [d]);

  const briefMeta = d?.brief.ai_status
    ? getEnumMeta(BRIEF_AI_STATUS_META, d.brief.ai_status, "已生成")
    : null;

  return (
    <div className="flex h-full min-h-0">
      {/* 左：今日文章准入与简报 */}
      <div className="w-[410px] shrink-0 overflow-y-auto border-r border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900">
        <div className="border-b border-slate-200/80 px-3.5 py-2.5 dark:border-slate-800">
          <div className="flex items-center justify-between gap-2">
            <h1 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
              文章版今日准入与简报
            </h1>
            <input
              type="date"
              className="input !w-36 !py-0.5 text-xs font-mono"
              value={day}
              onChange={(e) => changeDay(e.target.value)}
            />
          </div>

          {stats && (
            <div className="mt-2 flex flex-wrap gap-1">
              <CountChip label="候选" value={stats.candidates} />
              <CountChip label="入选" value={stats.selected} tone="accent" />
              <CountChip label="待判断" value={stats.pending} tone="warn" />
              <CountChip label="新/更新" value={stats.new_or_updated ?? 0} />
              <CountChip
                label="历史补采"
                value={stats.backfill ?? stats.backfill_collected_today ?? 0}
                title="历史补采不进今日情报"
              />
              <CountChip label="日期未载明" value={stats.unknown_date ?? 0} />
            </div>
          )}

          {windowText && (
            <div className={clsx("mt-1.5 text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
              窗口：{windowText}
            </div>
          )}
          {d && (
            <div className="mt-1 flex flex-wrap items-center gap-1 text-[10px] text-slate-400">
              <span className="chip">{briefMeta ? briefMeta.label : "简报尚未生成"}</span>
              <span className="chip">
                {d.brief.generated_at ? formatRelativeShanghai(d.brief.generated_at) : "未生成"}
              </span>
            </div>
          )}

          {d && (
            <div className="mt-1.5">
              <MaterialViewBar
                total={topAll.length + pendingAll.length}
                hiddenCount={materialHidden}
                counts={materialCounts}
                showAll={showAllMaterials}
                onChange={setShowAllMaterials}
                compact
              />
            </div>
          )}
        </div>

        {home.isLoading && <Loading label="读取今日文章准入…" />}
        {home.error && <ErrorBox error={home.error} />}

        {d && (
          <>
            <div className="border-b border-slate-200/80 px-3.5 py-2.5 dark:border-slate-800">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    同机构 ≤ {th?.per_publisher} · 同领域 ≤ {th?.per_domain}
                  </span>
                }
              >
                今日最重要的变化
              </SectionTitle>

              {top.length === 0 ? (
                <div className="space-y-1.5 rounded-md border border-dashed border-slate-300 px-3 py-2.5 dark:border-slate-700">
                  <div className="text-xs font-medium text-slate-700 dark:text-slate-200">
                    {topAll.length > 0 && !showAllMaterials
                      ? "入选条目均被默认可读视图隐藏"
                      : "今日暂无达到 S/A 准入门槛的重要文章"}
                  </div>
                  <div className="text-[11px] leading-relaxed text-slate-500 dark:text-slate-400">
                    原因：
                    {topAll.length > 0 && !showAllMaterials
                      ? "入选条目为预定未来、无正文或纯索引材料，可开启「显示全部材料」查看。"
                      : (stats?.empty_reason ?? "窗口内暂无符合全部阈值的高价值变化")}
                  </div>
                  <div className="text-[11px] text-slate-400">
                    可前往{" "}
                    <Link className="text-emerald-700 underline dark:text-emerald-400" to="/stream">
                      全球信息流
                    </Link>{" "}
                    浏览全部文章。
                  </div>
                </div>
              ) : (
                <ul className="space-y-1.5">
                  {top.map((a, i) => {
                    const t = cleanTitle(a.title_zh || a.title);
                    const s = cleanSummary(a.summary, 160);
                    const showS = Boolean(s) && s !== t;
                    return (
                      <li key={a.article_id}>
                        <button
                          type="button"
                          className={clsx(
                            "w-full rounded-md px-2 py-2 text-left transition-colors",
                            selected === a.article_id
                              ? "bg-emerald-500/10 dark:bg-emerald-500/15"
                              : "hover:bg-slate-50 dark:hover:bg-slate-800/60",
                          )}
                          onClick={() => setSelected(a.article_id)}
                        >
                          <div className="flex items-start gap-2">
                            <span className={clsx("mt-0.5 w-4 shrink-0 font-mono text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                              {i + 1}.
                            </span>
                            <div className="min-w-0 flex-1">
                              <div className="text-[13px] font-medium leading-snug text-slate-900 dark:text-slate-50">
                                {t}
                              </div>
                              <div className="mt-1 flex flex-wrap items-center gap-1">
                                <ValueTierBadge tier={a.value_tier} small />
                                <ContentKindChip kind={a.content_kind} label={a.content_kind_zh} />
                                <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                              </div>
                              {showS && (
                                <div className="mt-1 text-[11.5px] leading-relaxed text-slate-500 dark:text-slate-400">
                                  {s}
                                </div>
                              )}
                              <ReasonLine card={a} />
                              <div className={clsx("mt-1 flex flex-wrap items-center gap-1.5 text-[10.5px] text-slate-400", TABULAR_NUM_CLASS)}>
                                <span className="font-medium text-slate-600 dark:text-slate-300">
                                  {a.publisher ?? "未知机构"}
                                </span>
                                <span>·</span>
                                <span>
                                  {a.published_at ? formatRelativeShanghai(a.published_at) : "发布日期未载明"}
                                </span>
                                {a.domain && <span>· {a.domain}</span>}
                              </div>
                            </div>
                          </div>
                        </button>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>

            <div className="border-b border-slate-200/80 px-3.5 py-2.5 dark:border-slate-800">
              <SectionTitle
                extra={
                  <button
                    type="button"
                    className="btn !py-0.5 !px-2 text-[11px]"
                    onClick={() => genMut.mutate()}
                    disabled={genMut.isPending}
                  >
                    {genMut.isPending ? "生成中…" : d.brief.exists ? "重新生成" : "生成简报"}
                  </button>
                }
              >
                每日综述 · {d.day}
              </SectionTitle>
              {d.brief.review_status === "NEEDS_REVIEW" && <p className="text-amber-700">历史简报待复核 · 由旧材料分类生成</p>}
              {d.brief.narrative_zh ? (
                <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                  {cleanSummary(d.brief.narrative_zh)}
                </p>
              ) : (
                <div className="text-xs text-slate-400">
                  {d.brief.exists ? "当日简报已保存，本次没有 AI 综述。" : "尚未生成当日简报。"}
                </div>
              )}
              {genMut.error && <ErrorBox error={genMut.error} />}
            </div>

            {domains.length > 0 && (
              <div className="border-b border-slate-200/80 px-3.5 py-2.5 dark:border-slate-800">
                <SectionTitle>十二领域窗口动态</SectionTitle>
                <div className="space-y-1">
                  {domains.map((row) => (
                    <div
                      key={row.domain}
                      className="flex items-center justify-between text-[11px] text-slate-600 dark:text-slate-300"
                    >
                      <Link
                        className="truncate hover:underline"
                        to={`/stream?domain=${encodeURIComponent(row.domain)}`}
                      >
                        {row.domain}
                      </Link>
                      <span className={clsx("font-mono text-slate-400", TABULAR_NUM_CLASS)}>
                        总 {row.total} {row.S > 0 ? `· S${row.S}` : ""} {row.A > 0 ? `· A${row.A}` : ""}
                      </span>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {pending.length > 0 && (
              <div className="bg-amber-50/40 px-3.5 py-2.5 dark:bg-amber-950/15">
                <SectionTitle
                  extra={
                    pending.length > 8 ? (
                      <button
                        type="button"
                        className="btn btn-ghost !py-0.5 !px-1.5 text-[10px]"
                        onClick={() => setShowAllPending((v) => !v)}
                      >
                        {showAllPending ? "收起" : `展开全部 ${pending.length}`}
                      </button>
                    ) : undefined
                  }
                >
                  尚待判断候选（{pending.length}）
                </SectionTitle>
                <ul className="space-y-1">
                  {pendingShown.map((a) => (
                    <li key={a.article_id}>
                      <button
                        type="button"
                        className="w-full rounded px-1.5 py-1 text-left hover:bg-white/70 dark:hover:bg-slate-800/60"
                        onClick={() => setSelected(a.article_id)}
                      >
                        <div className="line-clamp-2 text-xs text-slate-700 dark:text-slate-200">
                          {cleanTitle(a.title_zh || a.title)}
                        </div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1">
                          <ValueTierBadge tier={a.value_tier} small />
                          <TimeStateChip state={a.time_state} reason={a.time_state_reason} />
                          <span className="truncate text-[10px] text-slate-400">
                            {a.publisher ?? "未知机构"}
                          </span>
                        </div>
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </>
        )}
      </div>

      {/* 右：详情阅读窗格 */}
      <div className="min-w-0 flex-1 bg-slate-50 dark:bg-[#0B0F17]">
        {selected ? (
          <ArticleDetailPane articleId={selected} onClose={() => setSelected(null)} />
        ) : (
          <Empty
            title="选择一条信息开始阅读"
            hint="今日重要变化按 S/A 价值层级与门限选出；点击左侧任意条目即可展开证据与正文。"
          />
        )}
      </div>
    </div>
  );
}

function ReasonLine({ card }: { card: ArticleCard }) {
  const reasons = card.value_detail?.reasons ?? [];
  if (!reasons.length) return null;
  return (
    <div className="mt-1 text-[10.5px] leading-relaxed text-slate-400">
      <span>准入依据：</span>
      {reasons.slice(0, 3).join("；")}
    </div>
  );
}
