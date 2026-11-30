import { ReactNode } from "react";
import clsx from "clsx";
import {
  CONTENT_KIND_META,
  DOMAIN_METHOD_META,
  SOURCE_TIER_META,
  TIME_STATE_META,
  TONE_STYLES,
  VALUE_TIER_META,
  getEnumMeta,
} from "../lib/labels";
import { CONTENT_STATE_META, ContentState } from "../lib/materialView";
import {
  TABULAR_NUM_CLASS,
  formatPrecisionDate,
  formatRelativeShanghai,
} from "../lib/format";

export function timeAgo(iso: string | null): string {
  return formatRelativeShanghai(iso, { fallback: "日期未载明" });
}

export function fmtDate(iso: string | null): string {
  return formatPrecisionDate(iso, iso && /^\d{4}-\d{2}-\d{2}$/.test(iso.trim()) ? "DAY" : "EXACT", {
    fallback: "日期未载明",
  });
}

/** 来源等级（L1..L5）：信息与原始事实的距离，不等于可信度 */
export function TierBadge({ tier }: { tier?: string | null }) {
  if (!tier) return null;
  const meta = getEnumMeta(SOURCE_TIER_META, tier, tier);
  return (
    <span
      className={clsx("chip", TONE_STYLES[meta.tone].badge, TABULAR_NUM_CLASS)}
      title={meta.desc || "来源等级：信息与原始事实的距离（不等于可信度）"}
    >
      {tier}
    </span>
  );
}

/** 价值层级 S/A/B/C/D/U —— 首页与列表的核心徽标 */
export function ValueTierBadge({
  tier,
  desc,
  small,
}: {
  tier?: string | null;
  desc?: string | null;
  small?: boolean;
}) {
  if (!tier) return null;
  const meta = getEnumMeta(VALUE_TIER_META, tier, tier);
  const styles = TONE_STYLES[meta.tone];
  return (
    <span
      className={clsx(
        "chip font-semibold",
        TABULAR_NUM_CLASS,
        tier === "U" ? "border-dashed" : "",
        styles.badge,
        small && "!px-1 !py-0.5 text-[10px]",
      )}
      title={`价值层级 ${tier}：${desc || meta.desc || ""}`}
    >
      <span className="font-mono">{tier}</span>
      {tier === "U" && <span className="text-[9px] opacity-75">待定</span>}
    </span>
  );
}

export function ContentKindChip({ kind, label }: { kind?: string | null; label?: string | null }) {
  if (!kind && !label) return null;
  const meta = getEnumMeta(CONTENT_KIND_META, kind, label || "其他内容");
  return (
    <span className="chip" title={meta.desc || undefined}>
      {label || meta.label}
    </span>
  );
}

export function TimeStateChip({
  state,
  label,
  reason,
}: {
  state?: string | null;
  label?: string | null;
  reason?: string | null;
}) {
  if (!state && !label) return null;
  const meta = getEnumMeta(TIME_STATE_META, state, label || "时间待核");
  return (
    <span className={clsx("chip", TONE_STYLES[meta.tone].badge)} title={reason || meta.desc}>
      {label || meta.label}
    </span>
  );
}

export function DomainMethodChip({ method }: { method?: string | null }) {
  if (!method) return null;
  const meta = getEnumMeta(DOMAIN_METHOD_META, method, "语义判定");
  return (
    <span className={clsx("chip", TONE_STYLES[meta.tone].badge)} title={meta.desc}>
      {meta.label}
    </span>
  );
}

/**
 * 正文三态标记：完整原文 / 仅摘要 / 正文缺失（v0.6.2）
 * 语义色沿用 TONE_STYLES，不新增视觉体系。
 */
export function ContentStateChip({
  state,
  reason,
}: {
  state: ContentState;
  reason?: string | null;
}) {
  const meta = CONTENT_STATE_META[state];
  return (
    <span
      data-testid="content-state"
      data-content-state={state}
      className={clsx("chip", TONE_STYLES[meta.tone].badge)}
      title={reason || meta.desc}
    >
      {meta.label}
    </span>
  );
}

/** 历史补采角标：沿用时间状态 chip 的语义色，仅强调“非近期新发” */
export function BackfillChip({ label = "历史补采" }: { label?: string }) {
  return (
    <span className={clsx("chip", TONE_STYLES.slate.badge)} title="今日才采集入库、实际发布时间早于观察窗口的历史资料">
      {label}
    </span>
  );
}

export function ScoreBadge({
  score,
  reason,
  confidence,
}: {
  score?: number | null;
  reason?: string | null;
  confidence?: number | null;
}) {
  if (score === null || score === undefined) {
    return <span className="chip text-slate-400">未评分</span>;
  }
  const tone = score >= 70 ? "rose" : score >= 45 ? "amber" : "blue";
  return (
    <span className={clsx("chip", TONE_STYLES[tone].badge, TABULAR_NUM_CLASS)} title={reason ?? undefined}>
      <span className="font-mono font-semibold">{score.toFixed(0)}</span>
      {confidence !== null && confidence !== undefined && (
        <span className="text-[9px] opacity-80">置信 {Math.round(confidence * 100)}%</span>
      )}
    </span>
  );
}

/** 精简小计数：顶栏用 */
export function CountChip({
  label,
  value,
  tone,
  title,
}: {
  label: string;
  value: ReactNode;
  tone?: "accent" | "warn" | "muted";
  title?: string;
}) {
  const cls =
    tone === "accent"
      ? TONE_STYLES.emerald.badge
      : tone === "warn"
        ? TONE_STYLES.amber.badge
        : "";
  return (
    <span className={clsx("chip", cls, TABULAR_NUM_CLASS)} title={title}>
      <span className="opacity-75">{label}</span>
      <span className="font-mono font-semibold">{value}</span>
    </span>
  );
}

export function Empty({
  title,
  hint,
  action,
}: {
  title: string;
  hint?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="flex flex-col items-center justify-center px-6 py-14 text-center">
      <div className="text-sm font-medium text-slate-700 dark:text-slate-200">{title}</div>
      {hint && (
        <div className="mt-1 max-w-md text-xs leading-relaxed text-slate-500 dark:text-slate-400">
          {hint}
        </div>
      )}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Loading({ label = "加载中…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-4 py-6 text-xs text-slate-400 dark:text-slate-500">
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-slate-300 border-t-emerald-600 dark:border-slate-700 dark:border-t-emerald-400" />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div className="m-3 rounded-lg border border-rose-500/35 bg-rose-50/90 px-3 py-2 text-xs text-rose-800 dark:bg-rose-950/35 dark:text-rose-200">
      <div className="font-semibold">请求未能完成</div>
      <div className="mt-0.5 break-all opacity-85">{msg}</div>
      <div className="mt-1 text-[11px] opacity-70">请确认后端服务（默认 http://127.0.0.1:8077）运行正常</div>
    </div>
  );
}

export function SectionTitle({
  children,
  extra,
}: {
  children: ReactNode;
  extra?: ReactNode;
}) {
  return (
    <div className="mb-2 flex items-center justify-between gap-2">
      <h2 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
        {children}
      </h2>
      {extra}
    </div>
  );
}

export function Highlight({ text, query }: { text: string; query?: string }) {
  if (!query || query.trim().length < 2) return <>{text}</>;
  const q = query.trim();
  const idx = text.toLowerCase().indexOf(q.toLowerCase());
  if (idx < 0) return <>{text}</>;
  return (
    <>
      {text.slice(0, idx)}
      <mark>{text.slice(idx, idx + q.length)}</mark>
      {text.slice(idx + q.length)}
    </>
  );
}

export function Stat({
  label,
  value,
  hint,
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
}) {
  return (
    <div className="rounded-lg border border-slate-200/90 bg-white px-3 py-2 dark:border-slate-800 dark:bg-slate-900">
      <div className="label">{label}</div>
      <div className={clsx("mt-0.5 font-mono text-lg leading-tight text-slate-900 dark:text-slate-50", TABULAR_NUM_CLASS)}>
        {value}
      </div>
      {hint && <div className={clsx("mt-0.5 text-[11px] text-slate-400", TABULAR_NUM_CLASS)}>{hint}</div>}
    </div>
  );
}

export function AiBlock({
  title,
  children,
  tone = "ai",
  extra,
}: {
  title: ReactNode;
  children: ReactNode;
  tone?: "ai" | "quote";
  extra?: ReactNode;
}) {
  return (
    <section className={tone === "quote" ? "evi-block" : "ai-block"}>
      <div className="mb-1 flex items-baseline justify-between gap-2">
        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
          {title}
        </h3>
        {extra}
      </div>
      <div className="text-[13px] leading-relaxed text-slate-700 dark:text-slate-200">{children}</div>
    </section>
  );
}

export function AiTag() {
  return (
    <span className={clsx("chip !py-0 !px-1 text-[10px]", TONE_STYLES.violet.badge)}>
      AI 归纳
    </span>
  );
}
