import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { EventDashboard, EventStats } from "../types";
import { ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

/**
 * 今日情报（事件优先）：新事件 / 重要进展 / 分领域 / 我的关注 / 尚待确认 / 后续观察
 * 同一事件不重复成卡：每个 event_id 只出现一次（进展按事件去重）。
 */
export default function Today() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const dash = useQuery<EventDashboard>({
    queryKey: ["event-dashboard"], queryFn: api.eventDashboard, refetchInterval: 90_000,
  });
  const stats = useQuery<EventStats>({
    queryKey: ["events-stats"], queryFn: api.eventsStats, refetchInterval: 120_000,
  });
  const brief = useMutation({
    mutationFn: () => api.eventBrief({ window_hours: 24, ai: true }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["event-dashboard"] });
      qc.invalidateQueries({ queryKey: ["briefs"] });
    },
  });
  const d = dash.data;
  // 历史补采（今天入库但发布于更早）单独计数：来自 /events/dashboard 的 stats.updates_backfill
  const backfillUpdates = Number(d?.stats?.updates_backfill ?? stats.data?.updates_backfill ?? 0);
  const seen = new Set<string>();
  const updates = (d?.updates || []).filter((u) => {
    if (seen.has(u.event_id)) return false;
    seen.add(u.event_id);
    return true;
  });

  return (
    <div className="p-4 space-y-3">
      <SectionTitle extra={
        <div className="flex items-center gap-2">
          <span className="text-3xs text-ink-400">{d?.day}</span>
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
            onClick={() => nav("/home")}>文章版今日情报</button>
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs"
            onClick={() => brief.mutate()} disabled={brief.isPending}>
            {brief.isPending ? "生成中…" : "生成事件级简报"}
          </button>
        </div>
      }>
        今日情报（事件优先）
      </SectionTitle>

      {dash.isLoading && <Loading label="读取今日事件…" />}
      {dash.error && <ErrorBox error={dash.error} />}

      {stats.data && (
        <div className="grid grid-cols-3 md:grid-cols-7 gap-2">
          {[
            ["事件总数", stats.data.events], ["多来源事件", stats.data.events_multi_source],
            ["今日新事件", d?.new_events.length ?? 0], ["今日实质进展", updates.length],
            ["历史补采进展", backfillUpdates],
            ["尚待确认", d?.unconfirmed.length ?? 0], ["关注中", stats.data.following],
          ].map(([l, v]) => (
            <div key={String(l)} className="card p-2">
              <div className="text-3xs text-ink-400">{l}</div>
              <div className="font-mono text-[15px]">{String(v)}</div>
            </div>
          ))}
        </div>
      )}
      {backfillUpdates > 0 && (
        <div className="text-3xs text-ink-400 leading-relaxed">
          历史补采（BACKFILL）{backfillUpdates} 条：今天才入库、但发布于更早时间的进展，
          <b>不计入「今日实质进展」</b>，也不进今日情报主列表（发布与采集两个时间分开算）。
        </div>
      )}

      {brief.data && (
        <div className="card p-2 text-2xs">
          简报已生成：{brief.data.ai_status}｜新事件 {brief.data.stats.new_events}｜
          实质进展 {brief.data.stats.material_updates}｜花费 {brief.data.credits} credits
          {brief.data.narrative && <div className="mt-1 text-ink-600 dark:text-ink-300">{brief.data.narrative}</div>}
        </div>
      )}

      {/* 今日新事件 */}
      <div className="space-y-2">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">今日新出现的事件</div>
        {(d?.new_events || []).length === 0 && (
          <div className="card p-3 text-2xs text-ink-400">
            过去 24 小时没有达到重要性门槛的新事件。事件由「事件中心」的聚类任务生成，不会为了凑数而编造。
          </div>
        )}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-2">
          {(d?.new_events || []).map((e) => (
            <div key={e.event_id} className="card p-2.5 cursor-pointer hover:border-accent/40"
              onClick={() => nav(`/events/${e.event_id}`)}>
              <div className="flex items-center gap-1.5 flex-wrap">
                <span className="chip text-3xs">{e.primary_domain || "未分类"}</span>
                <span className="chip text-3xs">{e.event_status}</span>
                <span className="text-3xs text-ink-400">{e.independent_source_count} 来源 / {e.article_count} 篇</span>
              </div>
              <div className="text-[13px] font-medium mt-1 leading-snug">{e.title_zh}</div>
              <div className="text-2xs text-ink-500 mt-0.5 line-clamp-2">{e.summary}</div>
            </div>
          ))}
        </div>
      </div>

      {/* 重要事件新进展 */}
      <div className="space-y-2">
        <div className="text-2xs font-medium text-ink-700 dark:text-ink-200">已有事件的重要进展</div>
        {updates.length === 0 && (
          <div className="card p-3 text-2xs text-ink-400">过去 24 小时没有实质进展（重复转载不算）。</div>
        )}
        {updates.map((u) => (
          <div key={u.update_id} className="card p-2.5 cursor-pointer hover:border-accent/40"
            onClick={() => nav(`/events/${u.event_id}`)}>
            <div className="flex items-center gap-1.5 flex-wrap text-3xs text-ink-400">
              <span className="chip text-3xs text-emerald-700 border-emerald-300">{u.update_type}</span>
              <span>{u.event_title}</span>
              <span>· {u.discovered_at ? timeAgo(u.discovered_at) : ""}</span>
            </div>
            <div className="text-2xs mt-0.5 text-ink-800 dark:text-ink-100">{u.update_title}</div>
          </div>
        ))}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-2">
        <div className="card p-2.5">
          <div className="text-2xs font-medium mb-1">分领域动态（24h）</div>
          {(d?.domains || []).map((x) => (
            <div key={x.domain} className="flex justify-between text-2xs py-0.5">
              <span className="text-ink-600 dark:text-ink-300 truncate">{x.domain}</span>
              <span className="font-mono text-ink-400">{x.n}</span>
            </div>
          ))}
          {(d?.domains || []).length === 0 && <div className="text-3xs text-ink-400">无</div>}
        </div>
        <div className="card p-2.5">
          <div className="text-2xs font-medium mb-1">我的关注</div>
          {(d?.personal || []).map((p) => (
            <div key={p.event_id} className="text-2xs py-0.5 cursor-pointer"
              onClick={() => nav(`/events/${p.event_id}`)}>
              <div className="truncate text-ink-700 dark:text-ink-200">{p.title_zh}</div>
              <div className="text-3xs text-ink-400">{p.last_update || "近期无实质进展"}</div>
            </div>
          ))}
          {(d?.personal || []).length === 0 && (
            <div className="text-3xs text-ink-400">还没有关注的事件。可在事件详情页点「关注」。</div>
          )}
        </div>
        <div className="card p-2.5">
          <div className="text-2xs font-medium mb-1">尚待确认</div>
          {(d?.unconfirmed || []).slice(0, 5).map((u) => (
            <div key={u.claim_id} className="text-3xs py-0.5 cursor-pointer"
              onClick={() => nav(`/events/${u.event_id}`)}>
              <div className="text-ink-700 dark:text-ink-200 line-clamp-2">{u.claim_text}</div>
              <div className="text-ink-400">{u.claimant || "—"} · {u.status}</div>
            </div>
          ))}
          {(d?.unconfirmed || []).length === 0 && <div className="text-3xs text-ink-400">无</div>}
        </div>
      </div>

      <div className="card p-2.5">
        <div className="text-2xs font-medium mb-1">后续观察（来自事件档案，不编造日期）</div>
        {(d?.watch_next || []).map((w) => (
          <div key={w.claim_id} className="text-3xs py-0.5 cursor-pointer"
            onClick={() => nav(`/events/${w.event_id}`)}>
            · {w.claim_text} <span className="text-ink-400">（{w.claim_kind}｜{w.event_title}）</span>
          </div>
        ))}
        {(d?.watch_next || []).length === 0 && <div className="text-3xs text-ink-400">无</div>}
      </div>
    </div>
  );
}
