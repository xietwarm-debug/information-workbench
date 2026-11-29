/**
 * frontend/src/pages/RegistryImport.tsx
 *
 * /sources/import —— 批量登记导入（dry-run 优先，零错误才允许提交）
 *
 * 设计依据（architecture_frontend_v06.md §6.3 + api_contract_v06.md §7）：
 * - 三步流：1 提供文件 → 2 dry-run 校验 → 3 提交入库；
 * - 前端只做 JSON.parse / 极简 CSV 行数预览，**权威校验一律以服务端 dry-run 为准**，
 *   绝不在前端伪造「通过」；
 * - 差异表行级状态 chip：新增（emerald）/ 更新（blue）/ 跳过（slate），问题按 code 归组；
 * - `summary.errors > 0` 时提交按钮硬禁用（契约要求 commit 前必须 0 error）；
 * - 提交成功后展示探测入队确认条，并刷新批次历史与注册中心台账。
 */

import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { api } from "../api";
import { FOCUS_RING, SourceTabBar, registryErrorState } from "../components/source/sourceTabs";
import { SectionTitle } from "../components/ui";
import {
  EmptyState,
  ErrorBanner,
  LoadingSkeleton,
  MetricCard,
  PageHeader,
  SegmentedTabs,
} from "../components/UIPrimitives";
import { TABULAR_NUM_CLASS, cleanTitle, formatNumber, formatRelativeShanghai } from "../lib/format";
import {
  TONE_STYLES,
  importBatchStatusMeta,
  importRowActionMeta,
  issueCodeMeta,
  issueSeverityMeta,
} from "../lib/labels";
import type {
  RegistryImportBatch,
  RegistryImportBatchPage,
  RegistryImportBatchSummary,
  RegistryImportCommitResult,
  RegistryImportDryRun,
  RegistryImportIssue,
  RegistryImportSummary,
} from "../types";

type Msg = { tone: "ok" | "err"; text: string } | null;

/** 极简 CSV 预览：仅统计「非空行数 − 表头」，用于给用户一个量级预期 */
function csvLineCount(raw: string): number {
  const lines = raw.split(/\r?\n/).filter((l) => l.trim().length > 0);
  return Math.max(0, lines.length - 1);
}

/** 极简 JSON 预览：数组长度；解析失败返回 null（不吞错误、不假装成功） */
function jsonRowCount(raw: string): number | null {
  try {
    const parsed = JSON.parse(raw);
    if (Array.isArray(parsed)) return parsed.length;
    if (parsed && typeof parsed === "object" && Array.isArray((parsed as any).sources)) {
      return (parsed as any).sources.length;
    }
    return null;
  } catch {
    return null;
  }
}

/**
 * 批次历史里的 `summary` 后端直接落的是 diff_summary 原文（可能嵌套 summary/counts）。
 * 这里做一次归一，缺字段时回退到批次行上的 total_records / accepted / rejected，绝不补造数字。
 */
function batchSummaryOf(b: RegistryImportBatch): RegistryImportSummary {
  const raw = b.summary as RegistryImportSummary | RegistryImportBatchSummary | null | undefined;
  const inner = raw ? (raw as RegistryImportBatchSummary).summary : undefined;
  const flat = (inner ?? raw ?? {}) as RegistryImportSummary;
  return {
    total: flat.total ?? b.total_records ?? 0,
    valid: flat.valid ?? b.accepted ?? 0,
    errors: flat.errors ?? b.rejected ?? 0,
    warnings: flat.warnings ?? b.warnings ?? 0,
    new: flat.new ?? 0,
    updated: flat.updated ?? 0,
    skipped: flat.skipped ?? 0,
  };
}

export default function RegistryImport() {
  const nav = useNavigate();
  const qc = useQueryClient();

  const [file, setFile] = useState<File | null>(null);
  const [content, setContent] = useState("");
  const [format, setFormat] = useState<"json" | "csv">("json");
  const [mode, setMode] = useState<"merge" | "replace">("merge");
  const [batch, setBatch] = useState<RegistryImportDryRun | null>(null);
  const [committed, setCommitted] = useState<RegistryImportCommitResult | null>(null);
  const [msg, setMsg] = useState<Msg>(null);

  const batches = useQuery<RegistryImportBatchPage>({
    queryKey: ["registry-import-batches"],
    queryFn: () => api.registryImportBatches(20),
    retry: false,
  });

  const dryMut = useMutation({
    mutationFn: () =>
      file
        ? api.registryImportDryRunFile(file, mode)
        : api.registryImportDryRun({ format, content, mode }),
    onSuccess: (r: any) => {
      const summary = r?.summary ?? {};
      setBatch(r as RegistryImportDryRun);
      setCommitted(null);
      setMsg({
        tone: (summary.errors ?? 0) > 0 ? "err" : "ok",
        text:
          (summary.errors ?? 0) > 0
            ? `校验完成但存在 ${formatNumber(summary.errors)} 个错误：修正后重新校验，方可提交。`
            : `校验通过：可新增 ${formatNumber(summary.new ?? 0)} 条、更新 ${formatNumber(summary.updated ?? 0)} 条，待入队探测 ${formatNumber(r?.probe_tasks ?? 0)} 个。`,
      });
    },
    onError: (e: any) =>
      setMsg({ tone: "err", text: `校验未能完成：${e?.message ?? "未知错误"}` }),
  });

  const commitMut = useMutation({
    mutationFn: () => api.registryImportCommit(batch!.batch_id),
    onSuccess: (r: any) => {
      setCommitted(r as RegistryImportCommitResult);
      setMsg({
        tone: "ok",
        text: `批次 #${r?.batch_id} 已提交：新增 ${formatNumber(r?.created ?? 0)}，更新 ${formatNumber(
          r?.updated ?? 0,
        )}，跳过 ${formatNumber(r?.skipped ?? 0)}；已入队 ${formatNumber(r?.probe_queued ?? 0)} 个探测任务。`,
      });
      qc.invalidateQueries({ queryKey: ["registry-import-batches"] });
      qc.invalidateQueries({ queryKey: ["source-registry"] });
      qc.invalidateQueries({ queryKey: ["source-health"] });
    },
    onError: (e: any) =>
      setMsg({ tone: "err", text: `提交失败：${e?.message ?? "未知错误"}` }),
  });

  const errors = batch?.summary?.errors ?? 0;
  const canDryRun = Boolean(file) || content.trim().length > 0;
  const canCommit = Boolean(batch) && errors === 0 && !committed;

  /** Ctrl/Cmd + Enter 提交（仅在允许提交时生效） */
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.key === "Enter" && canCommit && !commitMut.isPending) {
        e.preventDefault();
        commitMut.mutate();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [canCommit, commitMut]);

  const onPickFile = async (picked: File | null) => {
    setBatch(null);
    setCommitted(null);
    setMsg(null);
    setFile(picked);
    if (!picked) {
      setContent("");
      return;
    }
    const lower = picked.name.toLowerCase();
    const fmt: "json" | "csv" = lower.endsWith(".csv") ? "csv" : "json";
    setFormat(fmt);
    try {
      const text = await picked.text();
      setContent(text);
    } catch {
      setContent("");
      setMsg({ tone: "err", text: "本地文件读取失败，请改用下方粘贴通道提供原始内容。" });
    }
  };

  const localPreview = useMemo(() => {
    if (!content.trim()) return null;
    if (format === "csv") return { rows: csvLineCount(content), parsed: true };
    const rows = jsonRowCount(content);
    return { rows, parsed: rows !== null };
  }, [content, format]);

  const issueGroups = useMemo(() => {
    const map = new Map<string, RegistryImportIssue[]>();
    (batch?.issues ?? []).forEach((issue) => {
      const key = (issue.code ?? "UNKNOWN").trim() || "UNKNOWN";
      const list = map.get(key) ?? [];
      list.push(issue);
      map.set(key, list);
    });
    return Array.from(map.entries()).sort((a, b) => b[1].length - a[1].length);
  }, [batch]);

  /** 把问题清单折叠成「行 → 最严重级别」，用于差异表逐行着色（取最严重者，不伪造严重度） */
  const severityByCandidate = useMemo(() => {
    const rank: Record<string, number> = { error: 3, warning: 2, info: 1 };
    const map = new Map<string, string>();
    (batch?.issues ?? []).forEach((issue) => {
      if (!issue.candidate_id) return;
      const sev = (issue.severity ?? "info").toLowerCase();
      const current = map.get(issue.candidate_id);
      if (!current || (rank[sev] ?? 0) > (rank[current] ?? 0)) {
        map.set(issue.candidate_id, sev);
      }
    });
    return map;
  }, [batch]);

  const stepKey = committed ? "3" : batch ? "2" : "1";
  const errState = dryMut.error ? registryErrorState(dryMut.error, "批量导入") : null;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <SourceTabBar value="import" counts={{ import: batches.data?.items?.length || null }} />

      <div className="mx-auto w-full max-w-[1440px] flex-1 space-y-3 overflow-y-auto p-4 lg:p-5">
        <PageHeader
          compact
          eyebrow="批量登记 · SOURCE IMPORT"
          title="批量导入信息源"
          subtitle="上传 JSON / CSV 登记文件后先执行 dry-run 全量校验；存在任何错误时提交按钮保持禁用，绝不半量入库。"
          actions={
            <SegmentedTabs
              size="xs"
              value={stepKey}
              onChange={() => {
                /* 步骤仅作进度提示，切换由下方表单驱动 */
              }}
              items={[
                { key: "1", label: "1 提供文件", count: file ? "已选" : undefined, tone: "emerald" },
                { key: "2", label: "2 校验差异", count: batch ? batch.preview?.length ?? 0 : undefined, tone: "indigo" },
                { key: "3", label: "3 提交入库", count: committed ? committed.created ?? 0 : undefined, tone: "violet" },
              ]}
            />
          }
        />

        {msg && (
          <div
            role="status"
            className={clsx(
              "rounded-lg border px-3 py-2 text-xs",
              msg.tone === "ok"
                ? "border-emerald-500/30 bg-emerald-50/70 text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200"
                : "border-rose-500/35 bg-rose-50/90 text-rose-800 dark:bg-rose-950/35 dark:text-rose-200",
            )}
          >
            {msg.text}
          </div>
        )}

        {errState && dryMut.error && (
          <>
            <ErrorBanner error={dryMut.error} title={errState.title} onRetry={() => dryMut.mutate()} />
            <p className="text-[11px] text-slate-500 dark:text-slate-400">{errState.hint}</p>
          </>
        )}

        {/* ---- 1. 提供文件 ---- */}
        <section className="card space-y-2.5 p-3.5">
          <SectionTitle
            extra={
              <span className="text-[10px] text-slate-400">
                支持 .json / .csv · 单批建议 ≤ 500 行
              </span>
            }
          >
            ① 提供登记文件
          </SectionTitle>

          <div className="grid gap-2.5 md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
            <label
              className={clsx(
                "relative flex min-h-[64px] cursor-pointer flex-col items-center justify-center rounded-lg border border-dashed border-slate-300 bg-slate-50/60 px-3 py-3 text-center text-xs text-slate-600 transition-colors hover:border-emerald-500/60 hover:bg-emerald-50/40 focus-within:ring-2 focus-within:ring-emerald-500/60 focus-within:ring-offset-1 dark:border-slate-700 dark:bg-slate-950/40 dark:text-slate-300 dark:focus-within:ring-offset-slate-900",
              )}
            >
              <span className="font-medium">选择文件（.json / .csv）</span>
              <span className={clsx("mt-0.5 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                {file ? `${file.name} · ${formatNumber(Math.round(file.size / 1024))} KB` : "点击或按回车打开文件选择器"}
              </span>
              <input
                type="file"
                accept=".json,.csv,application/json,text/csv"
                aria-label="选择登记文件（JSON 或 CSV）"
                className="absolute inset-0 h-full w-full cursor-pointer opacity-0"
                onChange={(e) => void onPickFile(e.target.files?.[0] ?? null)}
              />
            </label>

            <div className="space-y-1.5">
              <div className="grid grid-cols-2 gap-1.5">
                <label>
                  <span className="label">格式</span>
                  <select
                    className={clsx("input mt-0.5 !py-1 text-[11px]", FOCUS_RING)}
                    value={format}
                    onChange={(e) => setFormat(e.target.value === "csv" ? "csv" : "json")}
                  >
                    <option value="json">JSON 数组</option>
                    <option value="csv">CSV 表格</option>
                  </select>
                </label>
                <label>
                  <span className="label">写入模式</span>
                  <select
                    className={clsx("input mt-0.5 !py-1 text-[11px]", FOCUS_RING)}
                    value={mode}
                    onChange={(e) => setMode(e.target.value === "replace" ? "replace" : "merge")}
                  >
                    <option value="merge">合并（默认，保留现存字段）</option>
                    <option value="replace">整行覆盖</option>
                  </select>
                </label>
              </div>
              <div className={clsx("text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>
                {localPreview
                  ? localPreview.parsed
                    ? `本地预览：约 ${formatNumber(localPreview.rows ?? 0)} 行（仅量级参考，权威校验以服务端 dry-run 为准）`
                    : "本地预览：无法解析为登记结构，仍可提交服务端校验以获取逐行错误"
                  : "尚未提供内容"}
              </div>
            </div>
          </div>

          <details className="rounded-md border border-slate-200/80 bg-slate-50/50 px-2.5 py-1.5 text-[11px] dark:border-slate-800 dark:bg-slate-950/40">
            <summary className={clsx("cursor-pointer text-slate-600 dark:text-slate-300", FOCUS_RING)}>
              或直接粘贴原始内容（第二入口）
            </summary>
            <textarea
              className={clsx("input mt-1.5 min-h-[110px] font-mono text-[11px]", FOCUS_RING)}
              placeholder='[{"display_name":"国家统计局·最新发布","organization_id":"org_...","endpoint":"https://..."}]'
              value={content}
              onChange={(e) => {
                setContent(e.target.value);
                setFile(null);
                setBatch(null);
                setCommitted(null);
              }}
              aria-label="粘贴登记内容"
            />
            <div className="mt-1 text-[10.5px] text-slate-400">
              粘贴模式下按上方「格式」解析；服务端 dry-run 会校验必填字段（source_id / endpoint / status 等）与枚举取值。
            </div>
          </details>

          <div className="flex flex-wrap items-center gap-1.5">
            <button
              type="button"
              className={clsx("btn btn-primary", FOCUS_RING)}
              onClick={() => dryMut.mutate()}
              disabled={!canDryRun || dryMut.isPending}
            >
              {dryMut.isPending ? "校验中…" : "执行 dry-run 校验"}
            </button>
            <button
              type="button"
              className={clsx("btn", FOCUS_RING)}
              onClick={() => {
                setFile(null);
                setContent("");
                setBatch(null);
                setCommitted(null);
                setMsg(null);
              }}
              disabled={dryMut.isPending}
            >
              清空重来
            </button>
            <span className="text-[11px] text-slate-400">
              不产生任何写入：dry-run 只计算差异与问题清单。
            </span>
          </div>
        </section>

        {/* ---- 2. 校验结果 ---- */}
        {dryMut.isPending && !batch ? (
          <LoadingSkeleton variant="list" rows={5} label="校验中，正在比对现存台账…" />
        ) : !batch ? (
          <EmptyState
            kind="unconfigured"
            title="尚未提供登记文件"
            description="选择 JSON / CSV 文件或粘贴原始内容后点击「执行 dry-run 校验」。未校验前不会展示任何差异统计，避免虚构结果。"
          />
        ) : (
          <>
            <section className="card space-y-2.5 p-3.5">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    批次 #{batch.batch_id} · {importBatchStatusMeta(batch.status).label}
                  </span>
                }
              >
                ② 校验结果与差异
              </SectionTitle>

              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-7">
                <MetricCard compact label="总行数" value={formatNumber(batch.summary?.total ?? 0)} />
                <MetricCard compact label="有效行" value={formatNumber(batch.summary?.valid ?? 0)} tone="emerald" />
                <MetricCard
                  compact
                  label="错误"
                  value={formatNumber(errors)}
                  tone={errors > 0 ? "rose" : "slate"}
                  sublabel="必须为 0 才可提交"
                />
                <MetricCard
                  compact
                  label="警告"
                  value={formatNumber(batch.summary?.warnings ?? 0)}
                  tone={(batch.summary?.warnings ?? 0) > 0 ? "amber" : "slate"}
                />
                <MetricCard
                  compact
                  label="重复"
                  value={formatNumber(batch.summary?.duplicates ?? 0)}
                  tone="slate"
                />
                <MetricCard
                  compact
                  label="身份冲突"
                  value={formatNumber(batch.summary?.identity_conflicts ?? 0)}
                  tone={(batch.summary?.identity_conflicts ?? 0) > 0 ? "amber" : "slate"}
                />
                <MetricCard
                  compact
                  label="新增 / 更新"
                  value={`${formatNumber(batch.summary?.new ?? 0)} / ${formatNumber(batch.summary?.updated ?? 0)}`}
                  tone="indigo"
                  sublabel={`跳过 ${formatNumber(batch.summary?.skipped ?? 0)}`}
                />
              </div>

              <div>
                <SectionTitle extra={<span className="text-[10px] text-slate-400">最多展示 200 行</span>}>
                  逐行差异预览
                </SectionTitle>
                {(batch.preview?.length ?? 0) === 0 ? (
                  <EmptyState
                    compact
                    kind="empty"
                    title="没有可展示的差异行"
                    description="文件为空、全部行被判为不可写入，或后端未返回 preview 字段。请查看下方问题清单。"
                  />
                ) : (
                  <div className="max-h-[340px] overflow-auto rounded-md border border-slate-200/80 dark:border-slate-800">
                    <table className="w-full text-xs">
                      <thead className="sticky top-0 z-10 bg-slate-50/95 text-slate-500 backdrop-blur dark:bg-slate-950/95 dark:text-slate-400">
                        <tr>
                          <th className="px-3 py-1.5 text-left font-medium">行</th>
                          <th className="px-3 py-1.5 text-left font-medium">信源</th>
                          <th className="px-3 py-1.5 text-left font-medium">动作</th>
                          <th className="px-3 py-1.5 text-left font-medium">校验</th>
                          <th className="px-3 py-1.5 text-left font-medium">字段差异</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                        {batch.preview?.slice(0, 200).map((row, i) => {
                          const actionMeta = importRowActionMeta(row.action);
                          const rowSeverity = row.source_id ? severityByCandidate.get(row.source_id) : undefined;
                          const sevMeta = rowSeverity ? issueSeverityMeta(rowSeverity) : null;
                          return (
                            <tr key={`${row.source_id ?? "row"}-${i}`} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                              <td className={clsx("px-3 py-1 font-mono text-slate-400", TABULAR_NUM_CLASS)}>{i + 1}</td>
                              <td className="px-3 py-1">
                                <div className="max-w-[280px] truncate text-slate-800 dark:text-slate-100">
                                  {cleanTitle(row.display_name ?? row.source_id ?? "（未命名行）")}
                                </div>
                                <div className="max-w-[280px] truncate font-mono text-[10px] text-slate-400">
                                  {row.source_id ?? "无 source_id"}
                                </div>
                              </td>
                              <td className="px-3 py-1">
                                <span className={clsx("chip", TONE_STYLES[actionMeta.tone].badge)}>
                                  {actionMeta.label}
                                </span>
                              </td>
                              <td className="px-3 py-1">
                                {sevMeta ? (
                                  <span className={clsx("chip", TONE_STYLES[sevMeta.tone].badge)} title={sevMeta.desc}>
                                    {sevMeta.label}
                                  </span>
                                ) : (
                                  <span className="chip" title="该行未出现在问题清单中">通过</span>
                                )}
                              </td>
                              <td className="px-3 py-1">
                                {row.diff && Object.keys(row.diff).length > 0 ? (
                                  <div className="flex flex-wrap gap-1">
                                    {Object.entries(row.diff).map(([field, value]) => (
                                      <span key={field} className="chip max-w-[260px] truncate" title={`${field}: ${JSON.stringify(value)}`}>
                                        {field}
                                      </span>
                                    ))}
                                  </div>
                                ) : (
                                  <span className="text-[11px] text-slate-400">无字段变更</span>
                                )}
                              </td>
                            </tr>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </section>

            {/* ---- 问题清单按 code 归组 ---- */}
            <section className="card space-y-2 p-3.5">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    共 {formatNumber(batch.issues?.length ?? 0)} 条 · {issueGroups.length} 类问题码
                  </span>
                }
              >
                校验问题清单（按问题码归组）
              </SectionTitle>
              {issueGroups.length === 0 ? (
                <div className="text-[11px] text-emerald-700 dark:text-emerald-300">
                  本次 dry-run 未发现任何问题行。
                </div>
              ) : (
                <div className="space-y-2">
                  {issueGroups.map(([code, list]) => {
                    const codeMeta = issueCodeMeta(code);
                    const worst = list.some((x) => (x.severity ?? "").toLowerCase() === "error")
                      ? issueSeverityMeta("error")
                      : issueSeverityMeta(list[0]?.severity);
                    return (
                      <div
                        key={code}
                        className="rounded-md border border-slate-200/80 px-2.5 py-1.5 dark:border-slate-800"
                      >
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className={clsx("chip", TONE_STYLES[worst.tone].badge)}>{worst.label}</span>
                          <span
                            className="text-[11px] font-semibold text-slate-700 dark:text-slate-200"
                            title={code}
                          >
                            {codeMeta.label}
                          </span>
                          {/* 未知问题码才把原始码显示出来（已知码一律只显示中文），避免界面英文泄漏 */}
                          {codeMeta.label === "校验问题" && (
                            <span className="font-mono text-[10px] text-slate-400">{code}</span>
                          )}
                          <span className={clsx("chip", TABULAR_NUM_CLASS)}>{formatNumber(list.length)} 条</span>
                        </div>
                        <ul className="mt-0.5 space-y-0.5">
                          {list.slice(0, 6).map((issue, i) => (
                            <li key={i} className="text-[11px] text-slate-600 dark:text-slate-300">
                              <span className="font-mono text-[10px] text-slate-400">
                                {issue.row_no != null ? `行 ${issue.row_no}` : issue.candidate_id ?? "—"}
                                {issue.field ? ` · ${issue.field}` : ""}
                              </span>
                              <span className="mx-1 text-slate-300">|</span>
                              {issue.message ?? "无详细说明"}
                            </li>
                          ))}
                          {list.length > 6 && (
                            <li className="text-[10.5px] text-slate-400">
                              其余 {formatNumber(list.length - 6)} 条同类问题已省略显示（不影响是否可提交的判定）。
                            </li>
                          )}
                        </ul>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>

            {/* ---- 3. 提交 ---- */}
            <section className="card space-y-2 p-3.5">
              <SectionTitle
                extra={
                  <span className={clsx("text-[10px] text-slate-400", TABULAR_NUM_CLASS)}>
                    待入队探测 {formatNumber(batch.probe_tasks ?? 0)} 个
                  </span>
                }
              >
                ③ 提交入库
              </SectionTitle>

              {committed ? (
                <div className="rounded-lg border border-emerald-500/30 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-800 dark:bg-emerald-950/25 dark:text-emerald-200">
                  <div className="font-semibold">
                    批次 #{committed.batch_id} 已提交（{formatNumber(committed.created ?? 0)} 新增 /{" "}
                    {formatNumber(committed.updated ?? 0)} 更新 / {formatNumber(committed.skipped ?? 0)} 跳过）
                  </div>
                  <div className="mt-1 flex flex-wrap items-center gap-2">
                    <span className={clsx("chip", TONE_STYLES.emerald.badge, TABULAR_NUM_CLASS)}>
                      探测任务已入队 {formatNumber(committed.probe_queued ?? 0)} 个
                    </span>
                    <span className="text-[11px]">
                      后台作业 v06_probe_batch 会按限速规则逐个探测；结果写入各信源的探测历史与健康总览。
                    </span>
                    <button
                      type="button"
                      className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                      onClick={() => nav("/sources/health")}
                    >
                      查看健康总览 →
                    </button>
                    <button
                      type="button"
                      className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                      onClick={() => nav("/sources/registry")}
                    >
                      前往注册中心 →
                    </button>
                  </div>
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    className={clsx("btn btn-primary", FOCUS_RING)}
                    onClick={() => commitMut.mutate()}
                    disabled={!canCommit || commitMut.isPending}
                    title={
                      errors > 0
                        ? `存在 ${errors} 个错误，必须先修正（契约要求 commit 前必须 0 error）`
                        : "提交该批次并触发探测入队"
                    }
                  >
                    {commitMut.isPending
                      ? "提交中…"
                      : `提交批次 #${batch.batch_id}（新增 ${formatNumber(
                          batch.summary?.new ?? 0,
                        )} / 更新 ${formatNumber(batch.summary?.updated ?? 0)}）`}
                  </button>
                  {errors > 0 && (
                    <span className={clsx("text-[11px] text-rose-700 dark:text-rose-300", TABULAR_NUM_CLASS)}>
                      存在 {formatNumber(errors)} 个错误行：修正后重新 dry-run，提交按钮才会解锁。
                    </span>
                  )}
                  <span className="text-[11px] text-slate-400">
                    <kbd className="kbd">Ctrl</kbd>+<kbd className="kbd">Enter</kbd> 可提交
                  </span>
                </div>
              )}
            </section>
          </>
        )}

        {/* ---- 批次历史 ---- */}
        <section className="card overflow-hidden">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-3 py-2 dark:border-slate-800">
            <SectionTitle
              extra={
                <button
                  type="button"
                  className={clsx("btn !py-0.5 !px-2 text-[11px]", FOCUS_RING)}
                  onClick={() => batches.refetch()}
                  disabled={batches.isFetching}
                >
                  {batches.isFetching ? "刷新中…" : "刷新批次"}
                </button>
              }
            >
              导入批次历史
            </SectionTitle>
          </div>

          {batches.error && !batches.data ? (
            <div className="p-3">
              <ErrorBanner error={batches.error} onRetry={() => batches.refetch()} compact />
            </div>
          ) : batches.isLoading && !batches.data ? (
            <div className="p-3">
              <LoadingSkeleton variant="list" rows={3} />
            </div>
          ) : (batches.data?.items?.length ?? 0) === 0 ? (
            <div className="p-3">
              <EmptyState
                compact
                kind="empty"
                title="尚无历史批次"
                description="完成首次 dry-run 后，批次记录会出现在这里（含校验摘要与提交时间）。"
              />
            </div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs">
                <thead className="bg-slate-50 text-slate-500 dark:bg-slate-950/60 dark:text-slate-400">
                  <tr>
                    <th className="px-3 py-1.5 text-left font-medium">批次</th>
                    <th className="px-3 py-1.5 text-left font-medium">文件</th>
                    <th className="px-3 py-1.5 text-left font-medium">状态</th>
                    <th className="px-3 py-1.5 text-right font-medium">总行 / 有效 / 错误</th>
                    <th className="px-3 py-1.5 text-right font-medium">新增 / 更新</th>
                    <th className="px-3 py-1.5 text-left font-medium">创建</th>
                    <th className="px-3 py-1.5 text-left font-medium">提交</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 dark:divide-slate-800">
                  {(batches.data?.items ?? []).map((b: RegistryImportBatch) => {
                    const st = importBatchStatusMeta(b.status);
                    const sm = batchSummaryOf(b);
                    return (
                      <tr key={String(b.batch_id)} className="hover:bg-slate-50/70 dark:hover:bg-slate-800/40">
                        <td className={clsx("max-w-[150px] truncate px-3 py-1 font-mono text-slate-500", TABULAR_NUM_CLASS)} title={String(b.batch_id)}>
                          {String(b.batch_id)}
                        </td>
                        <td className="max-w-[220px] truncate px-3 py-1 text-slate-700 dark:text-slate-200" title={b.filename ?? undefined}>
                          {b.filename ?? "—"}
                        </td>
                        <td className="px-3 py-1">
                          <span className={clsx("chip", TONE_STYLES[st.tone].badge)}>{st.label}</span>
                        </td>
                        <td className={clsx("px-3 py-1 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                          {formatNumber(sm.total ?? 0)} / {formatNumber(sm.valid ?? 0)} /{" "}
                          <span className={(sm.errors ?? 0) > 0 ? "text-rose-600 dark:text-rose-400" : ""}>
                            {formatNumber(sm.errors ?? 0)}
                          </span>
                        </td>
                        <td className={clsx("px-3 py-1 text-right font-mono text-slate-600 dark:text-slate-300", TABULAR_NUM_CLASS)}>
                          {formatNumber(sm.new ?? 0)} / {formatNumber(sm.updated ?? 0)}
                        </td>
                        <td className={clsx("px-3 py-1 text-slate-400", TABULAR_NUM_CLASS)}>
                          {b.created_at ? formatRelativeShanghai(b.created_at) : "—"}
                        </td>
                        <td className={clsx("px-3 py-1 text-slate-400", TABULAR_NUM_CLASS)}>
                          {b.committed_at ? formatRelativeShanghai(b.committed_at) : "未提交"}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
