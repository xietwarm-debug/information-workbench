import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  PageHeader,
  SegmentedTabs,
} from "../components/UIPrimitives";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  formatPercent,
  formatRelativeShanghai,
} from "../lib/format";
import {
  EVENT_CONTRIBUTION_META,
  EVENT_REVIEW_STATUS_META,
  TONE_STYLES,
  eventStatusMeta,
  getEnumMeta,
} from "../lib/labels";

/**
 * 关注与专题追踪中心（/watch）
 * 解决旧版「关注与更\n新」折行及必须盲输 EV... ID 的问题。
 */
export default function Watch() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [hours, setHours] = useState("168");
  const [pickerSearch, setPickerSearch] = useState("");
  const [selectedEventToFollow, setSelectedEventToFollow] = useState("");
  const [paused, setPaused] = useState<{ event_id: string; title: string }[]>([]);

  const unread = useQuery({
    queryKey: ["event-unread", hours],
    queryFn: () => api.eventUnread(Number(hours)),
    refetchInterval: 60_000,
  });
  const review = useQuery({ queryKey: ["event-review"], queryFn: api.eventReviewQueue });
  const following = useQuery({
    queryKey: ["events-following"],
    queryFn: () => api.events({ following_only: "true", limit: 50, sort: "recent_change" }),
  });
  const eventCandidates = useQuery({
    queryKey: ["events", "watch-picker", pickerSearch],
    queryFn: () =>
      api.events({
        q: pickerSearch.trim() || undefined,
        limit: 30,
        sort: "recent_change",
      }),
    placeholderData: (prev) => prev,
    staleTime: 30_000,
  });

  const refreshWatch = () => {
    qc.invalidateQueries({ queryKey: ["event-unread"] });
    qc.invalidateQueries({ queryKey: ["events-following"] });
    qc.invalidateQueries({ queryKey: ["events-stats"] });
  };

  const markRead = useMutation({
    mutationFn: (id: string) => api.event(id, true),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["event-unread"] }),
  });

  const follow = useMutation({
    mutationFn: (id: string) => api.eventWatch(id, "MATERIAL", true),
    onSuccess: (_r, id) => {
      setPaused((p) => p.filter((x) => x.event_id !== id));
      setSelectedEventToFollow("");
      refreshWatch();
    },
  });

  const unfollow = useMutation({
    mutationFn: (p: { event_id: string; title: string }) =>
      api.eventWatch(p.event_id, "MATERIAL", false),
    onSuccess: (_r, p) => {
      setPaused((prev) => (prev.some((x) => x.event_id === p.event_id) ? prev : [...prev, p]));
      refreshWatch();
    },
  });

  const candidateEvents = useMemo(
    () => (eventCandidates.data?.items || []).filter((e: any) => !e.following),
    [eventCandidates.data],
  );

  const err = follow.error || unfollow.error;

  return (
    <div className="mx-auto max-w-[1440px] space-y-4 p-4 lg:p-5">
      <PageHeader
        eyebrow="持续追踪与复核队列 · WATCHLIST & TOPICS"
        title="关注事件与专题追踪"
        subtitle="追踪已关注事件的实质性新进展（自动过滤同源转载），并支持可检索式快速加关注与专题规则管理。"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <SegmentedTabs
              size="xs"
              value={hours}
              onChange={setHours}
              items={[
                { key: "24", label: "24 小时" },
                { key: "72", label: "3 天" },
                { key: "168", label: "7 天" },
                { key: "720", label: "30 天" },
              ]}
            />
            <button type="button" className="btn" onClick={() => nav("/topics")}>
              管理专题监测规则 →
            </button>
          </div>
        }
      />

      {/* ① 未读实质变化 */}
      <section className="card p-4">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
            关注事件未读变化
          </h2>
          <span className={clsx("chip font-mono", (unread.data?.count ?? 0) > 0 ? TONE_STYLES.emerald.badge : TONE_STYLES.slate.badge)}>
            {unread.data?.count ?? 0} 个事件有新进展
          </span>
        </div>

        {unread.isLoading && <LoadingSkeleton variant="list" rows={3} />}
        {unread.error && <ErrorBanner error={unread.error} onRetry={() => unread.refetch()} />}

        {!unread.isLoading && (unread.data?.items || []).length === 0 ? (
          <div className="text-xs text-slate-400">
            所选时间窗口内，已关注的事件暂无新的实质性进展（同源转载不触发提醒）。
          </div>
        ) : (
          <div className="divide-y divide-slate-100 dark:divide-slate-800">
            {(unread.data?.items || []).map((it: any) => {
              const stMeta = eventStatusMeta(it.event_status);
              const upMeta = it.update_type
                ? getEnumMeta(EVENT_CONTRIBUTION_META, it.update_type, "实质进展")
                : null;
              return (
                <div
                  key={it.event_id}
                  onClick={() => {
                    markRead.mutate(it.event_id);
                    nav(`/events/${it.event_id}`);
                  }}
                  className="cursor-pointer py-2.5 first:pt-0 last:pb-0 hover:bg-slate-50/70 dark:hover:bg-slate-800/40 rounded px-2 -mx-2"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>
                        {stMeta.label}
                      </span>
                      <span className={clsx("chip", TONE_STYLES.emerald.badge, TABULAR_NUM_CLASS)}>
                        +{it.new_updates} 条新进展
                      </span>
                      {upMeta && (
                        <span className={clsx("chip", TONE_STYLES[upMeta.tone].badge)}>
                          {upMeta.label}
                        </span>
                      )}
                    </div>
                    <div className={clsx("flex items-center gap-2 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                      {it.global_importance != null && (
                        <span>重要度 {Math.round(it.global_importance)}</span>
                      )}
                      <span>
                        {it.discovered_at ? formatRelativeShanghai(it.discovered_at) : "—"}
                      </span>
                    </div>
                  </div>
                  <div className="mt-1 text-[13.5px] font-medium text-slate-900 dark:text-slate-50">
                    {cleanTitle(it.title_zh)}
                  </div>
                  {it.last_update_title && (
                    <div className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                      最新动态：{cleanTitle(it.last_update_title)}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* ② 可检索事件选择器 + 快速加关注 */}
      <section className="card p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
            添加或恢复事件关注
          </h2>
          <span className="text-[11px] text-slate-400">
            按中文关键词检索事件，或直接填入事件 ID
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <input
            className="input !w-56 !py-1.5 text-xs"
            placeholder="检索事件标题关键词…"
            value={pickerSearch}
            onChange={(e) => setPickerSearch(e.target.value)}
          />
          <select
            className="input flex-1 min-w-[240px] !py-1.5 text-xs"
            value={selectedEventToFollow}
            onChange={(e) => setSelectedEventToFollow(e.target.value)}
          >
            <option value="">
              {eventCandidates.isLoading
                ? "正在载入可关注事件…"
                : `从 ${candidateEvents.length} 个未关注事件中选择…`}
            </option>
            {candidateEvents.map((e: any) => (
              <option key={e.event_id} value={e.event_id}>
                {cleanTitle(e.title_zh, "(无标题)").slice(0, 52)} · {e.event_id}
              </option>
            ))}
          </select>
          <button
            type="button"
            className="btn btn-primary !py-1.5 text-xs"
            disabled={!selectedEventToFollow || follow.isPending}
            onClick={() => selectedEventToFollow && follow.mutate(selectedEventToFollow)}
          >
            {follow.isPending ? "关注中…" : "确认关注"}
          </button>
        </div>

        {err && <ErrorBanner compact error={err} />}

        {paused.length > 0 && (
          <div className="border-t border-slate-100 pt-2 dark:border-slate-800">
            <div className="mb-1 text-[11px] text-slate-400">本次会话暂缓关注（{paused.length}）</div>
            <div className="space-y-1">
              {paused.map((p) => (
                <div key={p.event_id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="truncate text-slate-500">{cleanTitle(p.title || p.event_id)}</span>
                  <button
                    type="button"
                    className="btn !py-0.5 !px-2 text-[11px]"
                    onClick={() => follow.mutate(p.event_id)}
                  >
                    恢复关注
                  </button>
                </div>
              ))}
            </div>
          </div>
        )}
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* ③ 我关注的事件列表 */}
        <section className="card p-4">
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
              我关注的事件
            </h2>
            <span className={clsx("font-mono text-xs text-slate-400", TABULAR_NUM_CLASS)}>
              {following.data?.total ?? 0} 个
            </span>
          </div>
          {(following.data?.items || []).length === 0 ? (
            <EmptyState
              compact
              title="暂无正在关注的事件"
              description="使用上方检索选择器添加关注事件，或在任意事件档案页面点击「关注事件」。"
            />
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {(following.data?.items || []).map((e: any) => {
                const sm = eventStatusMeta(e.event_status);
                return (
                  <div
                    key={e.event_id}
                    className="flex items-center justify-between gap-3 py-2 first:pt-0 last:pb-0 text-xs"
                  >
                    <div className="min-w-0 flex-1">
                      <button
                        type="button"
                        onClick={() => nav(`/events/${e.event_id}`)}
                        className="truncate block w-full text-left font-medium text-slate-800 hover:text-emerald-700 dark:text-slate-100 dark:hover:text-emerald-300"
                      >
                        {cleanTitle(e.title_zh)}
                      </button>
                      <div className={clsx("mt-0.5 flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                        <span className={clsx("chip", TONE_STYLES[sm.tone].badge)}>{sm.label}</span>
                        <span>{e.independent_source_count} 独立源</span>
                        <span>· 进展 {e.material_update_count}</span>
                        {e.last_material_update_at && (
                          <span>· {formatRelativeShanghai(e.last_material_update_at)}</span>
                        )}
                      </div>
                    </div>
                    <button
                      type="button"
                      className="btn btn-ghost !py-1 !px-2 text-[11px] shrink-0"
                      onClick={() => unfollow.mutate({ event_id: e.event_id, title: e.title_zh })}
                    >
                      取消关注
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* ④ 待人工复核队列 */}
        <section className="card p-4">
          <div className="mb-2.5 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-slate-50">
              待人工复核聚类队列
            </h2>
            <span className={clsx("font-mono text-xs text-slate-400", TABULAR_NUM_CLASS)}>
              {review.data?.count ?? 0} 个
            </span>
          </div>
          {(review.data?.items || []).length === 0 ? (
            <div className="text-xs text-slate-400">当前没有需要人工复核边界的事件。</div>
          ) : (
            <div className="divide-y divide-slate-100 dark:divide-slate-800">
              {(review.data?.items || []).map((r: any) => {
                const rm = getEnumMeta(EVENT_REVIEW_STATUS_META, r.review_status, "待人工复核");
                return (
                  <div
                    key={r.event_id}
                    onClick={() => nav(`/events/${r.event_id}`)}
                    className="flex cursor-pointer items-center justify-between gap-3 py-2 first:pt-0 last:pb-0 text-xs hover:bg-slate-50/70 dark:hover:bg-slate-800/40 rounded px-1 -mx-1"
                  >
                    <div className="min-w-0 flex-1 flex items-center gap-2">
                      <span className={clsx("chip shrink-0", TONE_STYLES[rm.tone].badge)}>
                        {rm.label}
                      </span>
                      <span className="truncate font-medium text-slate-800 dark:text-slate-100">
                        {cleanTitle(r.title_zh)}
                      </span>
                    </div>
                    <span className={clsx("shrink-0 font-mono text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                      置信 {r.confidence != null ? formatPercent(r.confidence, { isRatio: true }) : "—"} ·{" "}
                      {r.article_count} 篇
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
