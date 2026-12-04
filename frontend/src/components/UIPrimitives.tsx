/**
 * frontend/src/components/UIPrimitives.tsx
 *
 * Information Workbench v0.5 — 高密度情报工作台基础原语组件库
 *
 * 设计基因：Linear 的键盘驱动与紧凑秩序 + Readwise Reader 的阅读呼吸感 + Bloomberg/Palantir 的数据纪律。
 *
 * 重点消除的 UI 缺陷：
 * 1. `MetricCard` 全程启用 `tabular-nums whitespace-nowrap`，彻底杜绝 `L3 70\n7` 数字中途断行。
 * 2. `MasterDetailShell` 自动默认选中列表首项（`autoSelectFirst = true`），或在无选中/空列表时展示
 *    结构化全局概览摘要面板，彻底消灭“右侧 65% 大白板”现象。
 * 3. `SlideDrawer`、`SegmentedTabs`、`FilterChipBar`、`EmptyState`、`LoadingSkeleton`、`ErrorBanner`
 *    统一双模式（`#0B0F17` 黑曜石暗色 / `#F8FAFC` 暖白纸张亮色）视觉语言。
 */

import { useEffect, useState } from "react";
import type { ReactNode } from "react";
import clsx from "clsx";
import { ApiError } from "../api";
import { SemanticTone, TONE_STYLES } from "../lib/labels";
import { cleanTitle, TABULAR_NUM_CLASS } from "../lib/format";

// ============================================================================
// 1. PageHeader —— 工作台页面顶栏与行动区
// ============================================================================
export interface PageHeaderProps {
  eyebrow?: ReactNode;
  title: string;
  subtitle?: ReactNode;
  badges?: ReactNode;
  actions?: ReactNode;
  /** 底部分割线紧凑模式 */
  compact?: boolean;
  className?: string;
}

export function PageHeader({
  eyebrow,
  title,
  subtitle,
  badges,
  actions,
  compact = false,
  className,
}: PageHeaderProps) {
  return (
    <header
      className={clsx(
        "atlas-page-title flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between border-b border-slate-200/80 dark:border-slate-800/90",
        compact ? "pb-2.5" : "pb-3.5",
        className,
      )}
    >
      <div className="min-w-0 flex-1">
        {eyebrow && (
          <div className="mb-0.5 flex items-center gap-1.5 text-[11px] font-medium tracking-wide text-slate-400 dark:text-slate-500">
            {eyebrow}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <h1 className="text-[17px] font-semibold tracking-tight text-slate-900 dark:text-slate-50">
            {cleanTitle(title)}
          </h1>
          {badges}
        </div>
        {subtitle && (
          <div className="mt-0.5 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
            {subtitle}
          </div>
        )}
      </div>
      {actions && (
        <div className="flex shrink-0 flex-wrap items-center gap-1.5">{actions}</div>
      )}
    </header>
  );
}

// ============================================================================
// 2. MetricCard —— 防断行等宽指标卡片（杜绝 `L3 70\n7`）
// ============================================================================
export interface MetricCardProps {
  label: string;
  value: ReactNode;
  unit?: string;
  sublabel?: ReactNode;
  tone?: SemanticTone;
  /** 费用待外部确认等诚实审计标记 */
  unconfirmedNote?: string | null;
  active?: boolean;
  compact?: boolean;
  onClick?: () => void;
  title?: string;
  className?: string;
}

export function MetricCard({
  label,
  value,
  unit,
  sublabel,
  tone = "slate",
  unconfirmedNote,
  active = false,
  compact = false,
  onClick,
  title,
  className,
}: MetricCardProps) {
  const toneTokens = TONE_STYLES[tone];
  const InteractiveTag = onClick ? "button" : "div";

  return (
    <InteractiveTag
      type={onClick ? "button" : undefined}
      onClick={onClick}
      title={title}
      className={clsx(
        "group relative flex min-w-0 flex-col justify-between rounded-lg border text-left transition-colors",
        compact ? "px-2.5 py-2" : "px-3.5 py-2.5",
        active
          ? clsx(toneTokens.border, toneTokens.surface)
          : "border-slate-200/90 bg-white dark:border-slate-800 dark:bg-slate-900/85",
        onClick &&
          "cursor-pointer hover:border-slate-300 hover:bg-slate-50/80 dark:hover:border-slate-700 dark:hover:bg-slate-800/70",
        className,
      )}
    >
      <div className="flex items-center justify-between gap-1.5">
        <span className="truncate text-[11px] font-medium text-slate-500 dark:text-slate-400 whitespace-nowrap">
          {label}
        </span>
        {tone !== "slate" && (
          <span className={clsx("h-1.5 w-1.5 shrink-0 rounded-full", toneTokens.dot)} />
        )}
      </div>

      <div className="mt-1 flex items-baseline gap-1 overflow-hidden">
        <span
          className={clsx(
            "font-mono font-semibold tracking-tight leading-none",
            TABULAR_NUM_CLASS,
            compact ? "text-base" : "text-[20px]",
            tone === "slate" ? "text-slate-900 dark:text-slate-50" : toneTokens.text,
          )}
        >
          {value}
        </span>
        {unit && (
          <span className={clsx("text-[11px] text-slate-400 dark:text-slate-500", TABULAR_NUM_CLASS)}>
            {unit}
          </span>
        )}
      </div>

      {(sublabel || unconfirmedNote) && (
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] leading-tight">
          {sublabel && (
            <span className={clsx("text-slate-400 dark:text-slate-500 truncate", TABULAR_NUM_CLASS)}>
              {sublabel}
            </span>
          )}
          {unconfirmedNote && (
            <span className="inline-flex items-center rounded border border-amber-500/35 bg-amber-500/10 px-1 py-0.5 text-[10px] font-medium text-amber-700 dark:text-amber-300 whitespace-nowrap">
              {unconfirmedNote}
            </span>
          )}
        </div>
      )}
    </InteractiveTag>
  );
}

// ============================================================================
// 3. SegmentedTabs —— Linear 风格高密度分段切换器
// ============================================================================
export interface SegmentedTabItem<K extends string = string> {
  key: K;
  label: string;
  count?: number | string | null;
  tone?: SemanticTone;
  disabled?: boolean;
  tooltip?: string;
}

export interface SegmentedTabsProps<K extends string = string> {
  items: readonly SegmentedTabItem<K>[];
  value: K;
  onChange: (next: K) => void;
  size?: "xs" | "sm" | "md";
  className?: string;
}

export function SegmentedTabs<K extends string = string>({
  items,
  value,
  onChange,
  size = "sm",
  className,
}: SegmentedTabsProps<K>) {
  const padCls =
    size === "xs"
      ? "px-2 py-0.5 text-[11px]"
      : size === "sm"
        ? "px-2.5 py-1 text-xs"
        : "px-3.5 py-1.5 text-[13px]";

  return (
    <div
      role="tablist"
      className={clsx(
        "inline-flex flex-wrap items-center gap-0.5 rounded-lg border border-slate-200/90 bg-slate-100/90 p-0.5 dark:border-slate-800 dark:bg-slate-900",
        className,
      )}
    >
      {items.map((item) => {
        const active = item.key === value;
        const hasCount = item.count !== undefined && item.count !== null;
        return (
          <button
            key={item.key}
            role="tab"
            type="button"
            aria-selected={active}
            disabled={item.disabled}
            title={item.tooltip}
            onClick={() => onChange(item.key)}
            className={clsx(
              "inline-flex items-center gap-1.5 rounded-md font-medium transition-all whitespace-nowrap",
              padCls,
              active
                ? "bg-white text-slate-900 shadow-sm dark:bg-slate-800 dark:text-slate-50"
                : "text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200",
              item.disabled && "opacity-40 cursor-not-allowed",
            )}
          >
            <span>{item.label}</span>
            {hasCount && (
              <span
                className={clsx(
                  "rounded px-1 py-0.2 font-mono text-[10px] leading-tight",
                  TABULAR_NUM_CLASS,
                  active
                    ? item.tone && item.tone !== "slate"
                      ? TONE_STYLES[item.tone].badge
                      : "bg-slate-100 text-slate-700 dark:bg-slate-700 dark:text-slate-200"
                    : "text-slate-400 dark:text-slate-500",
                )}
              >
                {item.count}
              </span>
            )}
          </button>
        );
      })}
    </div>
  );
}

// ============================================================================
// 4. FilterChipBar —— 多维筛选胶囊栏（含一键重置与数字防折行）
// ============================================================================
export interface FilterChipOption<V extends string = string> {
  value: V;
  label: string;
  count?: number | null;
  tone?: SemanticTone;
  tooltip?: string;
}

export interface FilterChipBarProps<V extends string = string> {
  label?: string;
  options: readonly FilterChipOption<V>[];
  value: V;
  onChange: (next: V) => void;
  /** 当存在任何非默认过滤条件时展示“重置筛选” */
  hasActiveFilters?: boolean;
  onReset?: () => void;
  rightSlot?: ReactNode;
  className?: string;
}

export function FilterChipBar<V extends string = string>({
  label,
  options,
  value,
  onChange,
  hasActiveFilters = false,
  onReset,
  rightSlot,
  className,
}: FilterChipBarProps<V>) {
  return (
    <div className={clsx("flex flex-wrap items-center justify-between gap-2", className)}>
      <div className="flex flex-wrap items-center gap-1.5">
        {label && (
          <span className="mr-0.5 text-[11px] font-medium text-slate-400 dark:text-slate-500 whitespace-nowrap">
            {label}
          </span>
        )}
        {options.map((opt) => {
          const active = opt.value === value;
          const tone = opt.tone ?? "emerald";
          return (
            <button
              key={opt.value}
              type="button"
              title={opt.tooltip}
              onClick={() => onChange(opt.value)}
              className={clsx(
                "inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-medium transition-colors whitespace-nowrap",
                active
                  ? TONE_STYLES[tone].badge
                  : "border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800/80",
              )}
            >
              <span>{opt.label}</span>
              {opt.count !== undefined && opt.count !== null && (
                <span className={clsx("font-mono text-[10px] opacity-75", TABULAR_NUM_CLASS)}>
                  {opt.count}
                </span>
              )}
            </button>
          );
        })}
        {hasActiveFilters && onReset && (
          <button
            type="button"
            onClick={onReset}
            className="ml-1 inline-flex items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200 whitespace-nowrap"
          >
            <span>× 重置筛选</span>
          </button>
        )}
      </div>
      {rightSlot && <div className="flex items-center gap-1.5">{rightSlot}</div>}
    </div>
  );
}

// ============================================================================
// 5. EmptyState —— 诚实诊断型空状态（绝不编造假结果）
// ============================================================================
export interface EmptyStateProps {
  kind?: "empty" | "filtered" | "zero_evidence" | "unconfigured";
  title: string;
  description?: ReactNode;
  action?: ReactNode;
  secondaryAction?: ReactNode;
  compact?: boolean;
  className?: string;
}

export function EmptyState({
  kind = "empty",
  title,
  description,
  action,
  secondaryAction,
  compact = false,
  className,
}: EmptyStateProps) {
  return (
    <div
      className={clsx(
        "flex flex-col items-center justify-center rounded-lg border border-dashed border-slate-200/90 bg-slate-50/40 text-center dark:border-slate-800 dark:bg-slate-900/35",
        compact ? "px-4 py-8" : "px-6 py-14",
        className,
      )}
    >
      <div
        className={clsx(
          "mb-2.5 flex h-9 w-9 items-center justify-center rounded-full border",
          kind === "zero_evidence"
            ? "border-amber-500/30 bg-amber-500/10 text-amber-600 dark:text-amber-300"
            : "border-slate-200 bg-white text-slate-400 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-500",
        )}
      >
        {kind === "filtered" ? (
          <svg className="h-4 w-4" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <path d="M2 3.5H14L9.5 8.8V12.8L6.5 13.8V8.8L2 3.5Z" stroke="currentColor" strokeWidth="1.35" strokeLinejoin="round" />
          </svg>
        ) : kind === "zero_evidence" ? (
          <svg className="h-4 w-4" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <circle cx="8" cy="8" r="5.8" stroke="currentColor" strokeWidth="1.35" />
            <path d="M8 5V8.5M8 10.8H8.01" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
          </svg>
        ) : (
          <svg className="h-4 w-4" viewBox="0 0 16 16" fill="none" aria-hidden="true">
            <rect x="2.5" y="3" width="11" height="10" rx="1.8" stroke="currentColor" strokeWidth="1.35" />
            <path d="M5.2 6.5H10.8M5.2 9.5H8.5" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
          </svg>
        )}
      </div>
      <h3 className="text-[13px] font-semibold text-slate-700 dark:text-slate-200">{title}</h3>
      {description && (
        <div className="mt-1 max-w-md text-xs leading-relaxed text-slate-500 dark:text-slate-400">
          {description}
        </div>
      )}
      {(action || secondaryAction) && (
        <div className="mt-3.5 flex flex-wrap items-center justify-center gap-2">
          {action}
          {secondaryAction}
        </div>
      )}
    </div>
  );
}

// ============================================================================
// 6. LoadingSkeleton —— 结构对齐骨架屏（消除加载跳动）
// ============================================================================
export interface LoadingSkeletonProps {
  variant?: "list" | "metrics" | "detail" | "cards" | "split";
  rows?: number;
  label?: string;
  className?: string;
}

export function LoadingSkeleton({
  variant = "list",
  rows = 5,
  label,
  className,
}: LoadingSkeletonProps) {
  if (variant === "metrics") {
    return (
      <div className={clsx("grid grid-cols-2 sm:grid-cols-4 gap-2.5 animate-pulse", className)}>
        {Array.from({ length: rows }).map((_, i) => (
          <div
            key={i}
            className="rounded-lg border border-slate-200/80 bg-white px-3.5 py-2.5 dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="h-2.5 w-16 rounded bg-slate-200 dark:bg-slate-800" />
            <div className="mt-2 h-5 w-12 rounded bg-slate-200 dark:bg-slate-800" />
          </div>
        ))}
      </div>
    );
  }

  if (variant === "detail") {
    return (
      <div className={clsx("space-y-3 p-4 animate-pulse", className)}>
        {label && <div className="text-xs text-slate-400 dark:text-slate-500">{label}</div>}
        <div className="h-3 w-28 rounded bg-slate-200 dark:bg-slate-800" />
        <div className="h-6 w-4/5 rounded bg-slate-200 dark:bg-slate-800" />
        <div className="flex gap-2 pt-1">
          <div className="h-4 w-20 rounded bg-slate-200 dark:bg-slate-800" />
          <div className="h-4 w-24 rounded bg-slate-200 dark:bg-slate-800" />
          <div className="h-4 w-16 rounded bg-slate-200 dark:bg-slate-800" />
        </div>
        <div className="space-y-2 pt-3">
          <div className="h-3.5 w-full rounded bg-slate-200/80 dark:bg-slate-800/80" />
          <div className="h-3.5 w-11/12 rounded bg-slate-200/80 dark:bg-slate-800/80" />
          <div className="h-3.5 w-3/4 rounded bg-slate-200/80 dark:bg-slate-800/80" />
        </div>
      </div>
    );
  }

  if (variant === "split") {
    return (
      <div className={clsx("grid h-full grid-cols-12 gap-3 p-3 animate-pulse", className)}>
        <div className="col-span-5 space-y-2">
          {Array.from({ length: 6 }).map((_, i) => (
            <div key={i} className="h-16 rounded-lg border border-slate-200/70 bg-white dark:border-slate-800 dark:bg-slate-900" />
          ))}
        </div>
        <div className="col-span-7 rounded-lg border border-slate-200/70 bg-white p-4 dark:border-slate-800 dark:bg-slate-900">
          <div className="h-5 w-2/3 rounded bg-slate-200 dark:bg-slate-800" />
          <div className="mt-4 space-y-2">
            <div className="h-3.5 w-full rounded bg-slate-200/80 dark:bg-slate-800/80" />
            <div className="h-3.5 w-5/6 rounded bg-slate-200/80 dark:bg-slate-800/80" />
          </div>
        </div>
      </div>
    );
  }

  if (variant === "cards") {
    return (
      <div className={clsx("grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3 animate-pulse", className)}>
        {Array.from({ length: rows }).map((_, i) => (
          <div
            key={i}
            className="rounded-lg border border-slate-200/80 bg-white p-3.5 dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="h-3 w-20 rounded bg-slate-200 dark:bg-slate-800" />
            <div className="mt-2 h-4 w-5/6 rounded bg-slate-200 dark:bg-slate-800" />
            <div className="mt-2 h-3 w-2/3 rounded bg-slate-200/70 dark:bg-slate-800/70" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <div className={clsx("space-y-2 animate-pulse", className)}>
      {label && <div className="px-1 text-xs text-slate-400 dark:text-slate-500">{label}</div>}
      {Array.from({ length: rows }).map((_, i) => (
        <div
          key={i}
          className="rounded-lg border border-slate-200/80 bg-white px-3 py-2.5 dark:border-slate-800 dark:bg-slate-900"
        >
          <div className="flex items-center justify-between gap-3">
            <div className="h-3.5 w-3/4 rounded bg-slate-200 dark:bg-slate-800" />
            <div className="h-3 w-14 rounded bg-slate-200/80 dark:bg-slate-800/80" />
          </div>
          <div className="mt-2 h-2.5 w-1/2 rounded bg-slate-200/70 dark:bg-slate-800/70" />
        </div>
      ))}
    </div>
  );
}

// ============================================================================
// 7. ErrorBanner —— 可诊断、可一键重试的错误横幅
// ============================================================================
export interface ErrorBannerProps {
  error: unknown;
  title?: string;
  onRetry?: () => void;
  compact?: boolean;
  className?: string;
}

export function ErrorBanner({
  error,
  title = "数据请求未能完成",
  onRetry,
  compact = false,
  className,
}: ErrorBannerProps) {
  const isApiErr = error instanceof ApiError;
  const statusText = isApiErr && error.status ? `HTTP ${error.status}` : null;
  const message =
    error instanceof Error
      ? error.message
      : typeof error === "string"
        ? error
        : "未知通信异常，请检查本地后端服务（127.0.0.1:8077）是否正在运行";

  return (
    <div
      role="alert"
      className={clsx(
        "rounded-lg border border-rose-500/35 bg-rose-50/90 text-rose-900 dark:border-rose-500/35 dark:bg-rose-950/35 dark:text-rose-200",
        compact ? "px-3 py-2 text-xs" : "p-3.5 text-xs",
        className,
      )}
    >
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 font-semibold">
            <span>{title}</span>
            {statusText && (
              <span className={clsx("rounded bg-rose-500/15 px-1.5 py-0.5 font-mono text-[10px]", TABULAR_NUM_CLASS)}>
                {statusText}
              </span>
            )}
          </div>
          <div className="mt-1 break-words text-rose-800/90 dark:text-rose-200/85">{message}</div>
          {!compact && (
            <div className="mt-1 text-[11px] text-rose-700/75 dark:text-rose-300/70">
              排查建议：确认后端服务（默认端口 8077）处于运行态，或点击右侧重试刷新最新状态。
            </div>
          )}
        </div>
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="shrink-0 rounded-md border border-rose-500/40 bg-white px-2.5 py-1 text-[11px] font-medium text-rose-800 hover:bg-rose-50 dark:bg-rose-950/60 dark:text-rose-200 dark:hover:bg-rose-900/50"
          >
            重新加载
          </button>
        )}
      </div>
    </div>
  );
}

// ============================================================================
// 8. SlideDrawer —— Esc 可关闭的侧滑抽屉（用于原文核对、证据穿透、快速预览）
// ============================================================================
export interface SlideDrawerProps {
  open: boolean;
  onClose: () => void;
  title?: ReactNode;
  subtitle?: ReactNode;
  headerActions?: ReactNode;
  footer?: ReactNode;
  width?: "md" | "lg" | "xl";
  children: ReactNode;
}

export function SlideDrawer({
  open,
  onClose,
  title,
  subtitle,
  headerActions,
  footer,
  width = "lg",
  children,
}: SlideDrawerProps) {
  useEffect(() => {
    if (!open) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        onClose();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const widthCls =
    width === "md"
      ? "max-w-lg"
      : width === "xl"
        ? "max-w-4xl"
        : "max-w-2xl";

  return (
    <div className="fixed inset-0 z-40 flex justify-end" role="dialog" aria-modal="true">
      <div
        className="fixed inset-0 bg-slate-950/45 backdrop-blur-[1px] transition-opacity"
        onClick={onClose}
      />
      <aside
        className={clsx(
          "relative z-10 flex h-full w-full flex-col border-l border-slate-200 bg-white shadow-2xl dark:border-slate-800 dark:bg-slate-950",
          widthCls,
        )}
      >
        <div className="flex shrink-0 items-start justify-between gap-3 border-b border-slate-200/80 px-4 py-3 dark:border-slate-800">
          <div className="min-w-0 flex-1">
            {title && (
              <div className="text-sm font-semibold text-slate-900 dark:text-slate-50">
                {title}
              </div>
            )}
            {subtitle && (
              <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                {subtitle}
              </div>
            )}
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {headerActions}
            <button
              type="button"
              onClick={onClose}
              title="关闭抽屉 (Esc)"
              className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2 py-1 text-[11px] font-medium text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:border-slate-800 dark:text-slate-400 dark:hover:bg-slate-800 dark:hover:text-slate-200"
            >
              <span>关闭</span>
              <kbd className="kbd">Esc</kbd>
            </button>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-4">{children}</div>

        {footer && (
          <div className="shrink-0 border-t border-slate-200/80 bg-slate-50/70 px-4 py-2.5 dark:border-slate-800 dark:bg-slate-900/70">
            {footer}
          </div>
        )}
      </aside>
    </div>
  );
}

// ============================================================================
// 9. MasterDetailShell —— 左列表 + 右详情工作台骨架（彻底消灭右侧 65% 空白页）
// ============================================================================
export interface MasterDetailOverviewSummary {
  eyebrow?: string;
  title: string;
  description?: ReactNode;
  metrics?: {
    label: string;
    value: ReactNode;
    tone?: SemanticTone;
    sublabel?: string;
  }[];
  guidance?: string[];
  actions?: ReactNode;
}

export interface MasterDetailShellProps<T> {
  items: readonly T[];
  getKey: (item: T) => string | number;
  selectedKey: string | number | null | undefined;
  onSelect: (key: string | number, item: T) => void;
  /**
   * 默认开启：当 `items` 非空且当前无有效选中项时，自动选中第一条，
   * 保证右侧阅读/核验窗格永远承载有效内容，绝不留出 65% 大面积空白。
   */
  autoSelectFirst?: boolean;
  /** 左侧列表宽度类（桌面端） */
  masterWidthClass?: string;
  /** 左侧顶部工具条或搜索筛选区 */
  masterHeader?: ReactNode;
  /** 左侧底部翻页或计数栏 */
  masterFooter?: ReactNode;
  /** 渲染左侧列表主体 */
  renderMasterList: (ctx: { selectedKey: string | number | null; openDetail: (item: T) => void }) => ReactNode;
  /** 渲染右侧选中项详情 */
  renderDetail: (selectedItem: T) => ReactNode;
  /** 自定义右侧无选中/空列表时的工作区总览面板 */
  renderOverviewFallback?: () => ReactNode;
  /** 结构化概览数据（当未提供 renderOverviewFallback 时自动生成高品质概览面板） */
  overviewSummary?: MasterDetailOverviewSummary;
  className?: string;
}

export function MasterDetailShell<T>({
  items,
  getKey,
  selectedKey,
  onSelect,
  autoSelectFirst = true,
  masterWidthClass = "lg:w-[380px] xl:w-[430px]",
  masterHeader,
  masterFooter,
  renderMasterList,
  renderDetail,
  renderOverviewFallback,
  overviewSummary,
  className,
}: MasterDetailShellProps<T>) {
  const [mobilePane, setMobilePane] = useState<"list" | "detail">("list");

  const resolvedItem =
    selectedKey !== null && selectedKey !== undefined
      ? items.find((it) => getKey(it) === selectedKey) ?? null
      : null;

  useEffect(() => {
    if (!autoSelectFirst || items.length === 0) return;
    if (!resolvedItem) {
      const first = items[0];
      onSelect(getKey(first), first);
    }
  }, [autoSelectFirst, items, resolvedItem, getKey, onSelect]);

  const effectiveItem = resolvedItem ?? (autoSelectFirst && items.length > 0 ? items[0] : null);
  const effectiveKey = effectiveItem ? getKey(effectiveItem) : null;

  const handleMobileAwareSelect = (k: string | number, it: T) => {
    onSelect(k, it);
    setMobilePane("detail");
  };



  return (
    <div className={clsx("flex h-full min-h-0 flex-col lg:flex-row overflow-hidden", className)}>
      {/* 窄屏切换条 */}
      <div className="flex items-center justify-between border-b border-slate-200 bg-white px-3 py-1.5 lg:hidden dark:border-slate-800 dark:bg-slate-900">
        <span className={clsx("text-[11px] text-slate-500 dark:text-slate-400", TABULAR_NUM_CLASS)}>
          共 {items.length} 条记录
        </span>
        <div className="inline-flex rounded-md border border-slate-200 p-0.5 dark:border-slate-800">
          <button
            type="button"
            onClick={() => setMobilePane("list")}
            className={clsx(
              "rounded px-2 py-0.5 text-[11px] font-medium",
              mobilePane === "list"
                ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                : "text-slate-500",
            )}
          >
            列表
          </button>
          <button
            type="button"
            onClick={() => setMobilePane("detail")}
            className={clsx(
              "rounded px-2 py-0.5 text-[11px] font-medium",
              mobilePane === "detail"
                ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900"
                : "text-slate-500",
            )}
          >
            详情核验
          </button>
        </div>
      </div>

      {/* 左栏：高密度主列表 */}
      <section
        className={clsx(
          "flex min-h-0 shrink-0 flex-col border-r border-slate-200/90 bg-white dark:border-slate-800 dark:bg-slate-900/90",
          masterWidthClass,
          mobilePane === "detail" ? "hidden lg:flex" : "flex flex-1 lg:flex-initial",
        )}
      >
        {masterHeader && (
          <div className="shrink-0 border-b border-slate-200/80 p-3 dark:border-slate-800">
            {masterHeader}
          </div>
        )}
        <div className="min-h-0 flex-1 overflow-y-auto">
          {renderMasterList({ selectedKey: effectiveKey, openDetail: (item) => handleMobileAwareSelect(getKey(item), item) })}
        </div>
        {masterFooter && (
          <div className="shrink-0 border-t border-slate-200/80 px-3 py-2 dark:border-slate-800">
            {masterFooter}
          </div>
        )}
      </section>

      {/* 右栏：深度阅读与核验工作区（无选中时展示丰富工作区总览，绝不留空） */}
      <section
        className={clsx(
          "min-h-0 min-w-0 flex-1 overflow-y-auto bg-slate-50/60 dark:bg-slate-950",
          mobilePane === "list" ? "hidden lg:block" : "block",
        )}
      >
        {effectiveItem ? (
          renderDetail(effectiveItem)
        ) : renderOverviewFallback ? (
          renderOverviewFallback()
        ) : (
          <div className="mx-auto max-w-2xl p-6 lg:p-10">
            <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                {overviewSummary?.eyebrow || "情报工作台 · 视图总览"}
              </div>
              <h2 className="mt-1 text-base font-semibold text-slate-900 dark:text-slate-50">
                {overviewSummary?.title || "当前筛选条件下暂无可预览条目"}
              </h2>
              <div className="mt-1.5 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                {overviewSummary?.description ||
                  "右侧阅读与证据核验面板会在列表加载后自动定位首条记录。你可以放宽左侧筛选条件、切换时间窗口，或按 Ctrl+K 发起主动研究提问。"}
              </div>

              {overviewSummary?.metrics && overviewSummary.metrics.length > 0 && (
                <div className="mt-4 grid grid-cols-2 sm:grid-cols-3 gap-2.5">
                  {overviewSummary.metrics.map((m) => (
                    <MetricCard
                      key={m.label}
                      compact
                      label={m.label}
                      value={m.value}
                      tone={m.tone}
                      sublabel={m.sublabel}
                    />
                  ))}
                </div>
              )}

              {overviewSummary?.guidance && overviewSummary.guidance.length > 0 && (
                <ul className="mt-4 space-y-1.5 border-t border-slate-100 pt-3 text-xs text-slate-600 dark:border-slate-800 dark:text-slate-300">
                  {overviewSummary.guidance.map((tip, i) => (
                    <li key={i} className="flex items-start gap-2">
                      <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-emerald-500" />
                      <span>{tip}</span>
                    </li>
                  ))}
                </ul>
              )}

              {overviewSummary?.actions && (
                <div className="mt-4 flex flex-wrap items-center gap-2">
                  {overviewSummary.actions}
                </div>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}
