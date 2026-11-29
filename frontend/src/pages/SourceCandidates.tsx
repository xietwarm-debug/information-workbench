import { useMemo, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import clsx from "clsx";
import { api } from "../api";
import { SourceCandidate } from "../types";
import {
  EmptyState,
  ErrorBanner,
  FilterChipBar,
  LoadingSkeleton,
  PageHeader,
  SegmentedTabs,
} from "../components/UIPrimitives";
import {
  TABULAR_NUM_CLASS,
  cleanSummary,
  cleanTitle,
  decodeHtmlEntities,
  formatNumber,
  formatRelativeShanghai,
} from "../lib/format";
import {
  DISCOVERY_METHOD_META,
  TONE_STYLES,
  candidateStatusMeta,
  channelKindLabel,
  getEnumMeta,
} from "../lib/labels";

const STATUS_OPTIONS = [
  "",
  "DISCOVERED",
  "VERIFYING",
  "VERIFIED",
  "NEEDS_ADAPTER",
  "ACCESS_RESTRICTED",
  "VERIFY_FAILED",
  "APPROVED",
  "REJECTED",
] as const;

const PAGE_SIZE = 15;

/**
 * 发现候选信源治理页（/sources/candidates）
 * - 分页 + 可折叠渠道证据，消除 34,000px 长页瀑布流
 * - HTML 实体解码（如 &#038; -> &），长 URL 截断 + 复制
 * - 对 HTTP 0 / 不可达低质候选清晰标注并支持过滤隐藏
 */
export default function SourceCandidates() {
  const nav = useNavigate();
  const qc = useQueryClient();

  const [status, setStatus] = useState("");
  const [hideHttpZero, setHideHttpZero] = useState(false);
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const list = useQuery({
    queryKey: ["source-candidates", status],
    queryFn: () => api.sourceCandidates(status ? { status, limit: 200 } : { limit: 200 }),
  });

  const refresh = () => {
    qc.invalidateQueries({ queryKey: ["source-candidates"] });
    qc.invalidateQueries({ queryKey: ["research-overview"] });
  };
  const verify = useMutation({
    mutationFn: (cid: string) => api.verifySourceCandidate(cid),
    onSuccess: refresh,
  });
  const approve = useMutation({
    mutationFn: (cid: string) => api.approveSourceCandidate(cid),
    onSuccess: refresh,
  });
  const reject = useMutation({
    mutationFn: (cid: string) => api.rejectSourceCandidate(cid, "用户在候选信源页拒绝"),
    onSuccess: refresh,
  });

  const rawItems: SourceCandidate[] = list.data?.items || [];

  const isLowQualityHttpZero = (c: SourceCandidate): boolean => {
    const chs = c.channels || [];
    if (!chs.length) return false;
    return chs.every(
      (ch) =>
        ch.reachable === false &&
        (ch.note?.includes("HTTP 0") || ch.note?.includes("timeout") || ch.note?.includes("不可达")),
    );
  };

  const filteredItems = useMemo(() => {
    if (!hideHttpZero) return rawItems;
    return rawItems.filter((c) => !isLowQualityHttpZero(c));
  }, [rawItems, hideHttpZero]);

  const totalPages = Math.max(1, Math.ceil(filteredItems.length / PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const pageItems = filteredItems.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);

  const toggleExpand = (cid: string) =>
    setExpanded((prev) => ({ ...prev, [cid]: !prev[cid] }));

  const copyUrl = async (id: string, url: string) => {
    try {
      await navigator.clipboard.writeText(url);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId(null), 1800);
    } catch {
      /* ignore */
    }
  };

  return (
    <div className="flex h-full min-h-0 flex-col">
      {/* 顶部切换栏 */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-4 py-2 dark:border-slate-800 dark:bg-slate-900">
        <SegmentedTabs
          size="sm"
          value="candidates"
          onChange={(k) => {
            if (k === "library") nav("/sources");
          }}
          items={[
            { key: "library", label: "正式权威信源库" },
            {
              key: "candidates",
              label: "发现候选信源",
              count: filteredItems.length,
              tone: "indigo",
            },
          ]}
        />
        <span className="text-[11px] text-slate-400">
          候选经连通性探测与人工批准后方写入正式库 · 绝不自动订阅
        </span>
      </div>

      <div className="mx-auto w-full max-w-[1440px] flex-1 space-y-4 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="信源发现与准入审计 · CANDIDATE ONBOARDING"
          title="候选信源审阅与接入"
          subtitle="展示主动研究中捕获的潜在高价值机构及探测到的 RSS/Atom/栏目入口，支持验证、一键批准入库与过滤低质量死链。"
          actions={
            <button
              type="button"
              className="btn"
              onClick={() => list.refetch()}
              disabled={list.isFetching}
            >
              {list.isFetching ? "刷新中…" : "刷新列表"}
            </button>
          }
        />

        {/* 状态筛选胶囊栏 */}
        <FilterChipBar
          label="状态："
          value={status}
          onChange={(v) => {
            setStatus(v);
            setPage(1);
          }}
          hasActiveFilters={Boolean(status) || hideHttpZero}
          onReset={() => {
            setStatus("");
            setHideHttpZero(false);
            setPage(1);
          }}
          options={STATUS_OPTIONS.map((s) => {
            if (!s) return { value: "", label: "全部候选", tone: "emerald" as const };
            const meta = candidateStatusMeta(s);
            return { value: s, label: meta.label, tone: meta.tone };
          })}
          rightSlot={
            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 dark:text-slate-300 cursor-pointer whitespace-nowrap">
              <input
                type="checkbox"
                checked={hideHttpZero}
                onChange={(e) => {
                  setHideHttpZero(e.target.checked);
                  setPage(1);
                }}
              />
              <span>隐藏 HTTP 0 / 全不可达低质项</span>
            </label>
          }
        />

        {list.error && <ErrorBanner error={list.error} onRetry={() => list.refetch()} />}

        {list.isLoading && !list.data ? (
          <LoadingSkeleton variant="list" rows={6} />
        ) : pageItems.length === 0 ? (
          <EmptyState
            kind={status || hideHttpZero ? "filtered" : "empty"}
            title="当前筛选下暂无候选信源"
            description="在「主动研究」任务执行完毕后点击「发现候选信源」，命中高质量官方/专业域名会自动沉淀至此。"
          />
        ) : (
          <div className="space-y-2.5">
            {pageItems.map((c) => {
              const stMeta = candidateStatusMeta(c.status);
              const dmMeta = getEnumMeta(DISCOVERY_METHOD_META, c.discovered_from, "主动研究");
              const channels = c.channels || [];
              const reachableCount = channels.filter((ch) => ch.reachable === true).length;
              const probedCount = channels.filter(
                (ch) => ch.reachable !== null && ch.reachable !== undefined,
              ).length;
              const channelReachSummary =
                channels.length === 0
                  ? "暂无渠道"
                  : probedCount === 0
                    ? "待探测"
                    : `可达 ${reachableCount}`;
              const isHttpZeroOnly = isLowQualityHttpZero(c);
              const isOpen = Boolean(expanded[c.candidate_id]);

              return (
                <div key={c.candidate_id} className="card p-3.5">
                  <div className="flex flex-col gap-2.5 sm:flex-row sm:items-start sm:justify-between">
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={clsx("chip", TONE_STYLES[stMeta.tone].badge)}>
                          {stMeta.label}
                        </span>
                        {c.source_tier && <span className="chip">{c.source_tier}</span>}
                        <span className={clsx("chip", TONE_STYLES[dmMeta.tone].badge)}>
                          {dmMeta.label}
                        </span>
                        {isHttpZeroOnly && (
                          <span className={clsx("chip", TONE_STYLES.rose.badge)}>
                            低质不可达 (HTTP 0)
                          </span>
                        )}
                        <span className="font-mono text-[10px] text-slate-400">
                          {c.candidate_id}
                        </span>
                      </div>

                      <div className="mt-1.5 flex flex-wrap items-baseline gap-2">
                        <h3 className="text-[14px] font-semibold text-slate-900 dark:text-slate-50">
                          {cleanTitle(c.name)}
                        </h3>
                        <span className="font-mono text-xs text-slate-400">
                          {c.domain || "—"}
                        </span>
                      </div>

                      <div className={clsx("mt-1 flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
                        <span>质量分 {c.quality_score != null ? formatNumber(c.quality_score, 2) : "—"}</span>
                        {c.domain_field && <span>领域 {c.domain_field}</span>}
                        {c.country && <span>地区 {c.country}</span>}
                        <span>发现于 {c.created_at ? formatRelativeShanghai(c.created_at) : "—"}</span>
                        <span>
                          渠道 {channels.length} 个（{channelReachSummary}）
                        </span>
                      </div>

                      {c.reason && (
                        <div className="mt-1.5 text-xs text-slate-600 dark:text-slate-300">
                          发现依据：{cleanSummary(c.reason)}
                        </div>
                      )}
                      {c.evidence_value && (
                        <div className="mt-0.5 text-[11px] text-slate-400">
                          命中材料：{cleanSummary(decodeHtmlEntities(c.evidence_value), 160)}
                        </div>
                      )}

                      <div className="mt-1.5 flex flex-wrap items-center gap-2 text-[11px]">
                        {c.discovered_ref && c.discovered_from === "TASK" && (
                          <button
                            type="button"
                            className="text-emerald-700 hover:underline dark:text-emerald-400"
                            onClick={() => nav(`/research/task/${c.discovered_ref}`)}
                          >
                            溯源任务 {c.discovered_ref} →
                          </button>
                        )}
                        {c.homepage && (
                          <div className="inline-flex max-w-[340px] items-center gap-1.5">
                            <a
                              href={c.homepage}
                              target="_blank"
                              rel="noreferrer noopener"
                              title={c.homepage}
                              className="truncate font-mono text-slate-500 hover:text-emerald-700 hover:underline dark:text-slate-400 dark:hover:text-emerald-300"
                            >
                              {c.homepage}
                            </a>
                            <button
                              type="button"
                              className="shrink-0 text-[10px] text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                              onClick={() => copyUrl(`hp-${c.candidate_id}`, c.homepage!)}
                            >
                              {copiedId === `hp-${c.candidate_id}` ? "已复制" : "复制"}
                            </button>
                          </div>
                        )}
                      </div>
                    </div>

                    <div className="flex shrink-0 flex-wrap items-center gap-1.5">
                      <button
                        type="button"
                        className="btn !py-1 text-xs"
                        onClick={() => verify.mutate(c.candidate_id)}
                        disabled={verify.isPending || c.status === "APPROVED"}
                      >
                        探测验证
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary !py-1 text-xs"
                        onClick={() => approve.mutate(c.candidate_id)}
                        disabled={approve.isPending || c.status === "APPROVED"}
                      >
                        批准入库
                      </button>
                      <button
                        type="button"
                        className="btn btn-ghost !py-1 text-xs text-rose-600 dark:text-rose-400"
                        onClick={() => reject.mutate(c.candidate_id)}
                        disabled={reject.isPending || c.status === "REJECTED"}
                      >
                        驳回
                      </button>
                    </div>
                  </div>

                  {/* 可折叠渠道探测证据（避免长页展开堆砌） */}
                  <div className="mt-2.5 border-t border-slate-100 pt-2 dark:border-slate-800">
                    <button
                      type="button"
                      onClick={() => toggleExpand(c.candidate_id)}
                      className="flex w-full items-center justify-between text-[11px] text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
                    >
                      <span>
                        渠道探测详情（{channels.length} 个候选入口 · {probedCount === 0 && channels.length > 0 ? "尚未探测连通性" : `可达 ${reachableCount} 个`}）
                      </span>
                      <span>{isOpen ? "收起 ▲" : "展开查看 ▼"}</span>
                    </button>

                    {isOpen && (
                      <div className="mt-2 space-y-1.5">
                        {channels.length === 0 ? (
                          <div className="text-[11px] text-slate-400">
                            尚未探测渠道。点击右上「探测验证」将扫描主页及 RSS/Atom/栏目入口。
                          </div>
                        ) : (
                          channels.map((ch, i) => (
                            <div
                              key={`${ch.url}-${i}`}
                              className="rounded border border-slate-100 bg-slate-50/70 px-2.5 py-1.5 text-[11px] dark:border-slate-800 dark:bg-slate-950/60"
                            >
                              <div className="flex flex-wrap items-center gap-2">
                                <span className="chip">{channelKindLabel(ch.kind)}</span>
                                <a
                                  href={ch.url}
                                  target="_blank"
                                  rel="noreferrer noopener"
                                  title={ch.url}
                                  className="max-w-[420px] truncate font-mono text-slate-700 hover:text-emerald-700 hover:underline dark:text-slate-200"
                                >
                                  {ch.url}
                                </a>
                                <button
                                  type="button"
                                  className="text-[10px] text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                                  onClick={() => copyUrl(`ch-${c.candidate_id}-${i}`, ch.url)}
                                >
                                  {copiedId === `ch-${c.candidate_id}-${i}` ? "已复制" : "复制"}
                                </button>
                                {ch.reachable == null ? (
                                  <span className="text-slate-400">未探测</span>
                                ) : ch.reachable ? (
                                  <span className="text-emerald-700 dark:text-emerald-400">可达</span>
                                ) : (
                                  <span className="text-rose-600 dark:text-rose-400">不可达</span>
                                )}
                                {ch.items_found != null && (
                                  <span
                                    className={clsx(
                                      "font-mono",
                                      TABULAR_NUM_CLASS,
                                      ch.items_found > 0
                                        ? "text-emerald-700 dark:text-emerald-400"
                                        : "text-slate-400",
                                    )}
                                  >
                                    样本条目 {ch.items_found}
                                  </span>
                                )}
                              </div>
                              {ch.note && (
                                <div className="mt-0.5 text-[10.5px] text-slate-400 break-words">
                                  探测证据：{decodeHtmlEntities(ch.note)}
                                </div>
                              )}
                            </div>
                          ))
                        )}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        )}

        {/* 清晰分页条 */}
        {totalPages > 1 && (
          <div className="flex items-center justify-center gap-3 pt-1 text-xs">
            <button
              type="button"
              className="btn !py-1"
              disabled={safePage <= 1}
              onClick={() => setPage((p) => Math.max(1, p - 1))}
            >
              上一页
            </button>
            <span className={clsx("font-mono text-slate-500", TABULAR_NUM_CLASS)}>
              第 {safePage} / {totalPages} 页（共 {filteredItems.length} 条）
            </span>
            <button
              type="button"
              className="btn !py-1"
              disabled={safePage >= totalPages}
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            >
              下一页
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
