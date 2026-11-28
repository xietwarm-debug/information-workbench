import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { api } from "../api";
import { RESEARCH_CANDIDATE_STATUS_LABEL, SourceCandidate } from "../types";
import { Empty, ErrorBox, Loading, SectionTitle, timeAgo } from "../components/ui";

const STATUSES = [
  "", "DISCOVERED", "VERIFYING", "VERIFIED", "NEEDS_ADAPTER",
  "ACCESS_RESTRICTED", "VERIFY_FAILED", "APPROVED", "REJECTED",
];

const num = (v: unknown, digits = 2): string =>
  v === null || v === undefined || Number.isNaN(Number(v)) ? "—" : Number(v).toFixed(digits);

const statusCls = (s: string): string =>
  s === "APPROVED" ? "text-emerald-700 border-emerald-300 dark:text-emerald-400"
    : s === "VERIFIED" ? "text-accent border-accent/40"
      : s === "REJECTED" || s === "VERIFY_FAILED"
        ? "text-red-600 border-red-300 dark:text-red-400"
        : s === "ACCESS_RESTRICTED" || s === "NEEDS_ADAPTER"
          ? "text-amber-700 border-amber-400/50 dark:text-amber-400" : "";

/**
 * 候选信源（v0.4）：主动研究发现的机构先进候选表，
 * 必须人工验证 / 批准后才写入正式信源库（批准不会自动订阅）。
 */
export default function SourceCandidates() {
  const nav = useNavigate();
  const qc = useQueryClient();
  const [status, setStatus] = useState("");

  const list = useQuery({
    queryKey: ["source-candidates", status],
    queryFn: () => api.sourceCandidates(status ? { status } : {}),
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["source-candidates"] });
    qc.invalidateQueries({ queryKey: ["research-overview"] });
  };
  const verify = useMutation({
    mutationFn: (cid: string) => api.verifySourceCandidate(cid), onSuccess: refresh,
  });
  const approve = useMutation({
    mutationFn: (cid: string) => api.approveSourceCandidate(cid), onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: (cid: string) => api.rejectSourceCandidate(cid, "用户在候选信源页拒绝"),
    onSuccess: refresh,
  });

  const items: SourceCandidate[] = list.data?.items || [];

  return (
    <div className="p-4 space-y-3">
      <SectionTitle extra={
        <div className="flex items-center gap-1.5">
          <span className="text-3xs text-ink-400">{items.length} 个候选</span>
          <button className="btn btn-ghost !py-0.5 !px-2 text-3xs" onClick={() => list.refetch()}
            disabled={list.isFetching}>
            {list.isFetching ? "刷新中…" : "刷新"}
          </button>
        </div>
      }>
        候选信源
      </SectionTitle>

      <div className="card p-2 flex flex-wrap items-center gap-1.5 text-2xs">
        <span className="text-3xs text-ink-400">状态筛选</span>
        <select className="input !py-1 text-2xs" value={status}
          onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => (
            <option key={s || "all"} value={s}>
              {s ? (RESEARCH_CANDIDATE_STATUS_LABEL[s] || s) + "（" + s + "）" : "全部状态"}
            </option>
          ))}
        </select>
        <span className="text-3xs text-ink-400">
          候选来自研究任务/事件的高质量结果，只有人工批准才进入信源库；系统不会自动订阅。
        </span>
      </div>

      {list.isLoading && <Loading label="读取候选信源…" />}
      {list.error && <ErrorBox error={list.error} />}

      {!list.isLoading && !list.error && items.length === 0 && (
        <div className="card">
          <Empty title="还没有候选信源"
            hint="候选由研究任务的结果产生：先到「主动研究」跑一个任务，再在任务页点「发现候选信源」。" />
        </div>
      )}

      <div className="space-y-2">
        {items.map((c) => (
          <div key={c.candidate_id} className="card p-2.5">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[13px] font-medium leading-snug">
                  {c.name}
                  <span className="font-mono text-3xs text-ink-400 ml-1.5">{c.domain || "—"}</span>
                </div>
                <div className="text-3xs text-ink-400 mt-0.5 flex flex-wrap gap-x-2 gap-y-0.5">
                  <span>一手等级 {c.source_tier || "—"}</span>
                  <span>发现来源 {c.discovered_from || "—"}</span>
                  <span>质量分 {num(c.quality_score)}</span>
                  <span>质量字段 {c.domain_field || "—"}</span>
                  <span>国家 {c.country || "—"}</span>
                  <span>发现于 {timeAgo(c.created_at)}</span>
                </div>
                {c.reason && (
                  <div className="text-3xs text-ink-600 dark:text-ink-300 mt-1 leading-relaxed">
                    发现原因：{c.reason}
                  </div>
                )}
                {c.evidence_value && (
                  <div className="text-3xs text-ink-400 mt-0.5 leading-relaxed">
                    命中材料：{c.evidence_value}
                  </div>
                )}
                {c.discovered_ref && c.discovered_from === "TASK" && (
                  <button className="text-3xs text-accent underline decoration-dotted mt-0.5"
                    onClick={() => nav("/research/task/" + c.discovered_ref)}>
                    来源任务 {c.discovered_ref}
                  </button>
                )}
                {c.homepage && (
                  <a href={c.homepage} target="_blank" rel="noreferrer"
                    className="text-3xs text-accent underline decoration-dotted ml-2 break-all">
                    {c.homepage}
                  </a>
                )}
              </div>
              <span className={"chip text-3xs shrink-0 " + statusCls(c.status)}>
                {RESEARCH_CANDIDATE_STATUS_LABEL[c.status] || c.status}
              </span>
            </div>

            <div className="mt-1.5 flex items-center gap-1.5 flex-wrap">
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => verify.mutate(c.candidate_id)}
                disabled={verify.isPending || c.status === "APPROVED"}>
                验证
              </button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => approve.mutate(c.candidate_id)}
                disabled={approve.isPending || c.status === "APPROVED"}>
                批准进信源库
              </button>
              <button className="btn btn-ghost !py-0.5 text-3xs"
                onClick={() => reject.mutate(c.candidate_id)}
                disabled={reject.isPending || c.status === "REJECTED"}>
                拒绝
              </button>
              <span className="font-mono text-3xs text-ink-400">{c.candidate_id}</span>
            </div>

            <div className="mt-1.5">
              <div className="text-3xs text-ink-400">
                渠道（{(c.channels || []).length} 个）
              </div>
              {(c.channels || []).length === 0 && (
                <div className="text-3xs text-ink-400">还没有渠道记录。点「验证」会探测主页与 RSS/栏目入口。</div>
              )}
              {(c.channels || []).map((ch, i) => (
                <div key={ch.url + i} className="text-3xs py-0.5">
                  <div className="flex items-center gap-1.5 flex-wrap">
                    <span className="chip text-3xs">{ch.kind}</span>
                    <a href={ch.url} target="_blank" rel="noreferrer"
                      className="text-ink-600 dark:text-ink-300 hover:text-accent break-all">
                      {ch.url}
                    </a>
                    {ch.reachable == null
                      ? <span className="text-ink-400">未探测</span>
                      : ch.reachable
                        ? <span className="text-emerald-700 dark:text-emerald-400">可达</span>
                        : <span className="text-red-600 dark:text-red-400">不可达</span>}
                    {ch.items_found != null && (
                      <span className={ch.items_found > 0
                        ? "text-emerald-700 dark:text-emerald-400" : "text-ink-400"}>
                        条目 {ch.items_found}
                      </span>
                    )}
                  </div>
                  {ch.note && (
                    <div className="text-ink-400 ml-4 break-all">验证证据：{ch.note}</div>
                  )}
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
