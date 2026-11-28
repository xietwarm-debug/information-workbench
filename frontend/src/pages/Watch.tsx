import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

/**
 * 关注与更新中心：从上次打开到现在，我关注的事情发生了什么变化（v0.3）
 * 同时给出待人工复核队列（低置信 / 判断不确定），供纠正聚类。
 */
export default function Watch() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [hours, setHours] = useState(168);
  const [followId, setFollowId] = useState("");
  // v0.4.1：本页直接支持「关注 / 暂停 / 恢复」，不必再回事件详情页。
  // 已暂停的只是本会话里被暂停的（暂停 = following:false，事件从"我关注的事件"里消失）
  const [paused, setPaused] = useState<{ event_id: string; title: string }[]>([]);
  const unread = useQuery({
    queryKey: ["event-unread", hours], queryFn: () => api.eventUnread(hours),
    refetchInterval: 60_000,
  });
  const review = useQuery({ queryKey: ["event-review"], queryFn: api.eventReviewQueue });
  const following = useQuery({
    queryKey: ["events-following"],
    queryFn: () => api.events({ following_only: "true", limit: 50, sort: "recent_change" }),
  });
  const refreshWatch = () => {
    qc.invalidateQueries({ queryKey: ["event-unread"] });
    qc.invalidateQueries({ queryKey: ["events-following"] });
    qc.invalidateQueries({ queryKey: ["events-stats"] });
  };
  const markRead = useMutation({
    mutationFn: (id: string) => api.event(id, true),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["event-unread"] });
    },
  });
  const follow = useMutation({
    mutationFn: (id: string) => api.eventWatch(id, "MATERIAL", true),
    onSuccess: (_r, id) => {
      setPaused((p) => p.filter((x) => x.event_id !== id));
      setFollowId("");
      refreshWatch();
    },
  });
  const unfollow = useMutation({
    mutationFn: (p: { event_id: string; title: string }) =>
      api.eventWatch(p.event_id, "MATERIAL", false),
    onSuccess: (_r, p) => {
      setPaused((prev) => (prev.some((x) => x.event_id === p.event_id)
        ? prev : [...prev, p]));
      refreshWatch();
    },
  });
  const err = follow.error || unfollow.error;

  return (
    <div className="p-4 space-y-3">
      <SectionTitle extra={
        <select className="input !py-0.5 text-3xs" value={hours}
          onChange={(e) => setHours(parseInt(e.target.value, 10))}>
          <option value={24}>最近 24 小时</option>
          <option value={72}>最近 3 天</option>
          <option value={168}>最近 7 天</option>
          <option value={720}>最近 30 天</option>
        </select>
      }>
        关注与更新
      </SectionTitle>

      <div className="card p-3">
        <div className="text-2xs font-medium mb-1">
          未读变化（{unread.data?.count ?? 0} 个关注事件有新进展）
        </div>
        {unread.isLoading && <Loading label="读取关注变化…" />}
        {unread.error && <ErrorBox error={unread.error} />}
        {(unread.data?.items || []).map((it: {
          event_id: string; title_zh: string; event_status: string;
          global_importance: number | null; new_updates: number;
          last_update_title: string | null; update_type: string | null;
          discovered_at: string | null; last_material_update_at: string | null;
        }) => (
          <div key={it.event_id} className="border-b border-ink-100 dark:border-ink-800 py-1.5 last:border-0">
            <div className="flex items-center gap-1.5 text-3xs text-ink-400 flex-wrap">
              <span className="chip text-3xs text-accent border-accent/40">{it.event_status}</span>
              <span>{it.new_updates} 条新进展</span>
              <span>{it.discovered_at ? timeAgo(it.discovered_at) : ""}</span>
              <span className="font-mono">重要性 {it.global_importance != null ? Math.round(it.global_importance) : "—"}</span>
            </div>
            <div className="text-2xs text-ink-800 dark:text-ink-100 mt-0.5 cursor-pointer"
              onClick={() => { markRead.mutate(it.event_id); nav(`/events/${it.event_id}`); }}>
              {it.title_zh}
            </div>
            {it.last_update_title && (
              <div className="text-3xs text-ink-500 mt-0.5">
                最新：{it.last_update_title}
                {it.update_type && <span className="chip text-3xs ml-1">{it.update_type}</span>}
              </div>
            )}
          </div>
        ))}
        {(unread.data?.items || []).length === 0 && !unread.isLoading && (
          <div className="text-2xs text-ink-400">
            关注的事件在所选时间内没有实质变化（重复转载不触发提醒）。
          </div>
        )}
      </div>

      <div className="card p-3">
        <div className="text-2xs font-medium mb-1">关注新事件 / 恢复关注</div>
        <div className="flex items-center gap-1.5">
          <input className="input !py-1 text-3xs !w-72" placeholder="输入事件 ID（EV…）后回车"
            value={followId} onChange={(e) => setFollowId(e.target.value.trim())}
            onKeyDown={(e) => {
              if (e.key === "Enter" && followId) follow.mutate(followId);
            }} />
          <button className="btn btn-ghost !py-0.5 text-3xs" disabled={!followId || follow.isPending}
            onClick={() => followId && follow.mutate(followId)}>
            {follow.isPending ? "关注中…" : "关注"}
          </button>
          <span className="text-3xs text-ink-400">
            也可以在任何事件详情页点「关注此事件」
          </span>
        </div>
        {err && <ErrorBox error={err} />}
        {paused.length > 0 && (
          <div className="mt-1.5">
            <div className="text-3xs text-ink-400">已暂停关注（{paused.length}）</div>
            {paused.map((p) => (
              <div key={p.event_id} className="flex items-center justify-between gap-2 py-0.5 text-2xs">
                <span className="truncate text-ink-500">{p.title || p.event_id}</span>
                <button className="btn btn-ghost !py-0.5 text-3xs shrink-0"
                  onClick={() => follow.mutate(p.event_id)}>恢复</button>
              </div>
            ))}
          </div>
        )}
      </div>

      <div className="card p-3">
        <div className="text-2xs font-medium mb-1">我关注的事件（{following.data?.total ?? 0}）</div>
        {(following.data?.items || []).map((e: { event_id: string; title_zh: string;
          event_status: string; independent_source_count: number; material_update_count: number;
          last_material_update_at: string | null }) => (
          <div key={e.event_id} className="flex items-center justify-between gap-2 py-1 text-2xs
            border-b border-ink-100 dark:border-ink-800 last:border-0">
            <span className="truncate cursor-pointer" onClick={() => nav(`/events/${e.event_id}`)}>
              {e.title_zh}
            </span>
            <span className="flex items-center gap-1.5 shrink-0">
              <span className="text-3xs text-ink-400">
                {e.independent_source_count} 来源 · 进展 {e.material_update_count}
                {e.last_material_update_at ? ` · ${timeAgo(e.last_material_update_at)}` : ""}
              </span>
              <button className="btn btn-ghost !py-0 !px-1.5 text-3xs"
                onClick={() => unfollow.mutate({ event_id: e.event_id, title: e.title_zh })}>
                暂停
              </button>
            </span>
          </div>
        ))}
        {(following.data?.items || []).length === 0 && (
          <div className="text-2xs text-ink-400">还没有关注的事件。</div>
        )}
      </div>

      <div className="card p-3">
        <div className="text-2xs font-medium mb-1">
          待人工复核（{review.data?.count ?? 0}）—— 低置信或判断不确定的事件
        </div>
        {(review.data?.items || []).map((r: { event_id: string; title_zh: string;
          confidence: number | null; review_status: string; article_count: number }) => (
          <div key={r.event_id} className="flex items-center justify-between gap-2 py-1 text-2xs
            border-b border-ink-100 dark:border-ink-800 last:border-0">
            <span className="truncate cursor-pointer" onClick={() => nav(`/events/${r.event_id}`)}>
              <span className="chip text-3xs mr-1 text-red-600 border-red-300">{r.review_status}</span>
              {r.title_zh}
            </span>
            <span className="text-3xs text-ink-400 shrink-0">
              置信度 {r.confidence != null ? r.confidence.toFixed(2) : "—"} · {r.article_count} 篇
            </span>
          </div>
        ))}
        {(review.data?.items || []).length === 0 && (
          <div className="text-2xs text-ink-400">没有需要复核的事件。</div>
        )}
      </div>
    </div>
  );
}
