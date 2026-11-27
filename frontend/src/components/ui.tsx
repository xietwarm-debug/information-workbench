import { ReactNode } from "react";

export function timeAgo(iso: string | null): string {
  if (!iso) return "时间未知";
  const t = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z").getTime();
  const diff = Date.now() - t;
  if (Number.isNaN(diff)) return "时间未知";
  const m = Math.floor(diff / 60000);
  if (m < 1) return "刚刚";
  if (m < 60) return `${m} 分钟前`;
  const h = Math.floor(m / 60);
  if (h < 24) return `${h} 小时前`;
  const d = Math.floor(h / 24);
  if (d < 30) return `${d} 天前`;
  return new Date(t).toISOString().slice(0, 10);
}

export function fmtDate(iso: string | null): string {
  if (!iso) return "时间未知";
  const d = new Date(iso.endsWith("Z") || iso.includes("+") ? iso : iso + "Z");
  return d.toLocaleString("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit" });
}

export function TierBadge({ tier }: { tier?: string | null }) {
  if (!tier) return null;
  const map: Record<string, string> = {
    L1: "border-accent/40 text-accent dark:text-accent-soft bg-accent-mute/60 dark:bg-accent/10",
    L2: "border-ink-300 text-ink-600 dark:text-ink-300",
    L3: "border-ink-300 text-ink-500",
    L4: "border-ink-300 text-ink-400",
    L5: "border-ink-300 text-ink-400",
  };
  return (
    <span className={`chip ${map[tier] ?? map.L3}`} title="信息与原始事实的距离（不等于可信度）">
      {tier}
    </span>
  );
}

export function ScoreBadge({ score, reason, confidence }: {
  score?: number | null; reason?: string | null; confidence?: number | null;
}) {
  if (score === null || score === undefined) {
    return <span className="chip text-ink-400">未评分</span>;
  }
  const level = score >= 70 ? "high" : score >= 45 ? "mid" : "low";
  const color = level === "high" ? "text-signal-high border-signal-high/40"
    : level === "mid" ? "text-signal-mid border-signal-mid/40"
    : "text-signal-low border-signal-low/40";
  return (
    <span className={`chip ${color}`} title={reason ?? undefined}>
      <span className="font-mono font-semibold">{score.toFixed(0)}</span>
      {confidence !== null && confidence !== undefined && (
        <span className="text-3xs opacity-70">置信 {Math.round(confidence * 100)}%</span>
      )}
    </span>
  );
}

export function Empty({ title, hint, action }: { title: string; hint?: string; action?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center py-16 px-6 text-center">
      <div className="text-sm font-medium text-ink-600 dark:text-ink-300">{title}</div>
      {hint && <div className="mt-1 max-w-md text-xs text-ink-400 leading-relaxed">{hint}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function Loading({ label = "加载中…" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 px-4 py-6 text-xs text-ink-400">
      <span className="h-3 w-3 animate-spin rounded-full border-2 border-ink-300 border-t-accent" />
      {label}
    </div>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  const msg = error instanceof Error ? error.message : String(error);
  return (
    <div className="m-4 rounded-md border border-red-300/60 bg-red-50 dark:bg-red-950/30 px-3 py-2 text-xs text-red-700 dark:text-red-300">
      <div className="font-medium">请求失败</div>
      <div className="mt-0.5 break-all opacity-80">{msg}</div>
      <div className="mt-1 opacity-70">后端是否在运行？默认 http://127.0.0.1:8077</div>
    </div>
  );
}

export function SectionTitle({ children, extra }: { children: ReactNode; extra?: ReactNode }) {
  return (
    <div className="flex items-baseline justify-between mb-2">
      <h2 className="text-xs font-semibold uppercase tracking-wider text-ink-500 dark:text-ink-400">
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

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="px-3 py-2 rounded-md border border-ink-200 dark:border-ink-800 bg-white dark:bg-ink-900">
      <div className="label">{label}</div>
      <div className="mt-0.5 font-mono text-lg leading-tight text-ink-800 dark:text-ink-100">
        {value}
      </div>
      {hint && <div className="text-3xs text-ink-400 mt-0.5">{hint}</div>}
    </div>
  );
}
