/**
 * frontend/src/components/EvidenceBadge.tsx
 *
 * Information Workbench v0.5 — 认知清晰度（Epistemic Clarity）核心视觉组件族
 *
 * 包含四大核心组件与辅助容器：
 * 1. `EpistemicBadge`（别名 `EvidenceBadge`）：严格映射 7 层认知阶梯（一手核实 / 独立多源印证 /
 *    单源主张 / AI 归纳分析 / 历史背景或未知时间 / 弱信号假设 / 冲突或证伪）。
 * 2. `QuoteMatchBadge`：引语溯源核验徽章（`原文逐字核实` / `跨语种核实` / `概述未核实`）。
 * 3. `SourceIndependenceStrip`：四维证据独立性漏斗条（`文章数 · 原始材料 · 独立来源 · 核实证据`）。
 * 4. `TimeSemanticsBar`：五重时间语义栏（发生 / 发布 / 更新 / 发现 / 入库，统一北京时间 UTC+8）。
 */

import type { ReactNode } from "react";
import clsx from "clsx";
import {
  EPISTEMIC_TIER_META,
  EpistemicTierCode,
  QUOTE_MATCH_KIND_META,
  SemanticTone,
  TONE_STYLES,
} from "../lib/labels";
import {
  buildTimeSemantics,
  formatPercent,
  TABULAR_NUM_CLASS,
  TimeSemanticInput,
  TimeSemanticKey,
} from "../lib/format";

// ============================================================================
// 1. EpistemicBadge —— 7 层认知阶梯徽章
// ============================================================================

export interface EpistemicDerivationInput {
  /** 显式指定的认知层级（优先级最高） */
  level?: EpistemicTierCode | null;
  /** 后端主张或弱信号状态，如 DIRECTLY_SUPPORTED / CORROBORATED / SOURCE_CLAIM / DISPUTED / FALSIFIED */
  status?: string | null;
  /** 是否已完成引语逐字校验 */
  quoteVerified?: boolean | null;
  /** 是否为 AI 合成/摘要结论 */
  isAiSynthesis?: boolean | null;
  /** 是否为弱信号或商业机会假设 */
  isHypothesis?: boolean | null;
  /** 时间状态：BACKFILL / HISTORICAL / UNKNOWN_DATE / DATE_CONFLICT */
  timeState?: string | null;
  /** 独立来源数（用于校验假独立印证） */
  independentOrganizationCount?: number | null;
  independentSourceCount?: number | null;
  /** 反例或反驳证据条数 */
  contradictCount?: number | null;
}

/**
 * 从后端实体字段推导准确的认知阶梯（包含防伪降级：若标为 CORROBORATED 但独立来源 < 2，降级为 SOURCE_CLAIM）
 */
export function deriveEpistemicLevel(input: EpistemicDerivationInput): EpistemicTierCode {
  if (input.level && EPISTEMIC_TIER_META[input.level]) {
    return input.level;
  }

  const st = (input.status || "").toUpperCase();
  if (st === "FALSIFIED" || st === "RETRACTED") return "FALSIFIED";
  if (st === "DISPUTED" || st === "CONFLICTING_CLAIMS" || (input.contradictCount ?? 0) > 0) {
    return "DISPUTED";
  }

  if (input.isAiSynthesis) return "AI_SYNTHESIS";
  if (input.isHypothesis || st === "WEAK_SIGNAL" || st === "HYPOTHESIS") {
    return "WEAK_SIGNAL";
  }

  if (input.quoteVerified || st === "VERIFIED_PRIMARY" || st === "DIRECTLY_SUPPORTED") {
    return "VERIFIED_PRIMARY";
  }

  if (st === "CORROBORATED" || st === "INDEPENDENT_CORROBORATION") {
    if (
      input.independentSourceCount !== undefined &&
      input.independentSourceCount !== null &&
      input.independentSourceCount < 2
    ) {
      return "SOURCE_CLAIM";
    }
    return "CORROBORATED";
  }

  const ts = (input.timeState || "").toUpperCase();
  if (ts === "UNKNOWN_DATE") return "UNKNOWN_DATE";
  if (ts === "BACKFILL" || ts === "HISTORICAL" || st === "HISTORICAL_EVIDENCE") {
    return "HISTORICAL";
  }

  return "SOURCE_CLAIM";
}

function EpistemicIcon({ level }: { level: EpistemicTierCode }) {
  switch (level) {
    case "VERIFIED_PRIMARY":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M8 1.5L13.5 3.8V7.6C13.5 11.1 11.1 13.7 8 14.7C4.9 13.7 2.5 11.1 2.5 7.6V3.8L8 1.5Z"
            stroke="currentColor"
            strokeWidth="1.4"
          />
          <path
            d="M5.5 8.1L7.2 9.8L10.7 6.2"
            stroke="currentColor"
            strokeWidth="1.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "CORROBORATED":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <circle cx="6" cy="8" r="3.6" stroke="currentColor" strokeWidth="1.4" />
          <circle cx="10" cy="8" r="3.6" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      );
    case "AI_SYNTHESIS":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M8 2L9.4 6.6L14 8L9.4 9.4L8 14L6.6 9.4L2 8L6.6 6.6L8 2Z"
            stroke="currentColor"
            strokeWidth="1.35"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "HYPOTHESIS":
    case "WEAK_SIGNAL":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M2.5 10.5L6 7L8.8 9.5L13.5 4.5M13.5 4.5H10.2M13.5 4.5V7.8"
            stroke="currentColor"
            strokeWidth="1.4"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        </svg>
      );
    case "DISPUTED":
    case "FALSIFIED":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path
            d="M8 2.2L14.2 13.2H1.8L8 2.2Z"
            stroke="currentColor"
            strokeWidth="1.4"
            strokeLinejoin="round"
          />
          <path d="M8 6.4V9.4M8 11.4H8.01" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" />
        </svg>
      );
    case "HISTORICAL":
    case "UNKNOWN_DATE":
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <circle cx="8" cy="8" r="5.6" stroke="currentColor" strokeWidth="1.4" />
          <path d="M8 5V8.3L10.3 9.7" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        </svg>
      );
    case "SOURCE_CLAIM":
    default:
      return (
        <svg className="h-3 w-3 shrink-0" viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <rect x="3" y="2.5" width="10" height="11" rx="1.6" stroke="currentColor" strokeWidth="1.35" />
          <path d="M5.5 6H10.5M5.5 8.8H9" stroke="currentColor" strokeWidth="1.35" strokeLinecap="round" />
        </svg>
      );
  }
}

export interface EpistemicBadgeProps extends EpistemicDerivationInput {
  /** 覆盖默认显示文案 */
  customLabel?: string;
  /** 置信度（0..1 比例或 0..100 百分数），主要用于弱信号假设展示 */
  confidence?: number | null;
  /** 是否采用实心高对比强调（默认对 VERIFIED_PRIMARY 与 FALSIFIED 可选启用） */
  prominent?: boolean;
  /** 尺寸 */
  size?: "xs" | "sm";
  className?: string;
}

export function EpistemicBadge({
  customLabel,
  confidence,
  prominent = false,
  size = "xs",
  className,
  ...derivation
}: EpistemicBadgeProps) {
  const resolved = deriveEpistemicLevel(derivation);
  const meta = EPISTEMIC_TIER_META[resolved];
  const styles = TONE_STYLES[meta.tone];

  const useSolid = prominent && (resolved === "VERIFIED_PRIMARY" || resolved === "FALSIFIED");
  const isOutlineClaim = resolved === "SOURCE_CLAIM";

  const confText =
    confidence !== null && confidence !== undefined && !Number.isNaN(confidence)
      ? formatPercent(confidence, { isRatio: confidence <= 1, digits: 0 })
      : null;

  const indepCount =
    resolved === "CORROBORATED" &&
    derivation.independentSourceCount != null &&
    derivation.independentSourceCount >= 2
      ? derivation.independentSourceCount
      : null;

  const counterCount =
    (resolved === "WEAK_SIGNAL" || resolved === "HYPOTHESIS" || resolved === "DISPUTED") &&
    derivation.contradictCount != null &&
    derivation.contradictCount > 0
      ? derivation.contradictCount
      : null;

  return (
    <span
      title={meta.desc}
      className={clsx(
        "inline-flex items-center gap-1 rounded border font-medium leading-none select-none",
        TABULAR_NUM_CLASS,
        size === "xs" ? "px-1.5 py-0.5 text-[11px]" : "px-2 py-1 text-xs",
        useSolid
          ? styles.solid
          : isOutlineClaim
            ? "border-slate-300 bg-transparent text-slate-600 dark:border-slate-600 dark:text-slate-300"
            : styles.badge,
        className,
      )}
    >
      <EpistemicIcon level={resolved} />
      <span>{customLabel || meta.label}</span>
      {indepCount !== null && (
        <span className="opacity-80 font-mono text-[10px]">· {indepCount} 独立源</span>
      )}
      {confText && (resolved === "WEAK_SIGNAL" || resolved === "HYPOTHESIS") && (
        <span className="opacity-85 font-mono text-[10px]">· 置信 {confText}</span>
      )}
      {counterCount !== null && (
        <span className="rounded bg-rose-500/20 px-1 py-0.5 font-mono text-[10px] text-rose-700 dark:text-rose-200">
          反例 {counterCount}
        </span>
      )}
    </span>
  );
}

/** 默认导出别名，方便按文件名语义直接引用 */
export const EvidenceBadge = EpistemicBadge;

// ============================================================================
// 2. QuoteMatchBadge —— 引语逐字溯源徽章
// ============================================================================
export interface QuoteMatchBadgeProps {
  /** 后端 quote_match_kind：VERBATIM / EXACT / TRANSLATION / PARAPHRASE / UNVERIFIED */
  matchKind?: string | null;
  /** 后端 quote_verified 布尔标记 */
  quoteVerified?: boolean | null;
  /** 字符起止偏移（用于悬浮可审计定位提示） */
  charStart?: number | null;
  charEnd?: number | null;
  className?: string;
}

export function QuoteMatchBadge({
  matchKind,
  quoteVerified,
  charStart,
  charEnd,
  className,
}: QuoteMatchBadgeProps) {
  const rawKind = (matchKind || "").toUpperCase();

  let effectiveKey = "UNVERIFIED";
  if (rawKind === "TRANSLATION" || rawKind === "CROSS_LANG") {
    effectiveKey = "TRANSLATION";
  } else if (
    quoteVerified === true ||
    rawKind === "VERBATIM" ||
    rawKind === "EXACT" ||
    rawKind === "NORMALIZED"
  ) {
    effectiveKey = "VERBATIM";
  } else if (rawKind === "PARAPHRASE") {
    effectiveKey = "PARAPHRASE";
  }

  // 严格把关：如果 quoteVerified 显式为 false 且并非跨语种核实，不得展示为“原文逐字核实”
  if (quoteVerified === false && effectiveKey === "VERBATIM") {
    effectiveKey = "UNVERIFIED";
  }

  const meta =
    effectiveKey === "VERBATIM"
      ? { label: "原文逐字核实", tone: "emerald" as SemanticTone, desc: QUOTE_MATCH_KIND_META.VERBATIM.desc }
      : effectiveKey === "TRANSLATION"
        ? { label: "跨语种核实", tone: "blue" as SemanticTone, desc: QUOTE_MATCH_KIND_META.TRANSLATION.desc }
        : { label: "概述未核实", tone: "slate" as SemanticTone, desc: QUOTE_MATCH_KIND_META.UNVERIFIED.desc };

  const styles = TONE_STYLES[meta.tone];
  const offsetNote =
    charStart != null && charEnd != null && charEnd > charStart
      ? `（原文字符区间 ${charStart}–${charEnd}）`
      : "";

  return (
    <span
      title={`${meta.desc || ""}${offsetNote}`}
      className={clsx(
        "inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium leading-none border",
        TABULAR_NUM_CLASS,
        effectiveKey === "UNVERIFIED" ? "border-dashed" : "",
        styles.badge,
        className,
      )}
    >
      <span className={clsx("h-1.5 w-1.5 rounded-full", styles.dot)} />
      <span>{meta.label}</span>
    </span>
  );
}

// ============================================================================
// 3. SourceIndependenceStrip —— 四维证据独立性漏斗条
// ============================================================================
export interface SourceIndependenceStripProps {
  independentOrganizationCount?: number | null;
  /** 关联报道总篇数（含同源编译转载） */
  articleCount?: number | null;
  /** 去重后的原始材料数（DOI / 官方原文 / 原始通稿数） */
  dedupedMaterialCount?: number | null;
  analysisMaterialCount?: number | null;
  unknownRoleMaterialCount?: number | null;
  primaryMaterialCount?: number | null;
  /** 按 source_identity 归并后的独立来源机构/证据链数 */
  independentSourceCount?: number | null;
  /** 已通过引语或主张校验的核实证据数 */
  verifiedEvidenceCount?: number | null;
  /** 紧凑单行模式（用于列表卡片）或展开四宫格模式（用于事件/研究详情页） */
  variant?: "compact" | "detailed";
  className?: string;
}

export function SourceIndependenceStrip({
  articleCount = 0,
  primaryMaterialCount,
  independentOrganizationCount,
  dedupedMaterialCount,
  analysisMaterialCount,
  unknownRoleMaterialCount,
  independentSourceCount = 0,
  verifiedEvidenceCount,
  variant = "compact",
  className,
}: SourceIndependenceStripProps) {
  const articles = Math.max(0, articleCount ?? 0);
  const independent = Math.max(0, independentSourceCount ?? 0);
  // 若旧接口暂未下发 primary_material_count / verified_evidence_count，展示为 `—` 而非伪造 0（除非确定有值）
  const hasPrimary = primaryMaterialCount !== undefined && primaryMaterialCount !== null;
  const hasVerified = verifiedEvidenceCount !== undefined && verifiedEvidenceCount !== null;

  const highRepostWarning = dedupedMaterialCount != null && articles > dedupedMaterialCount;

  const cells: {
    key: string;
    label: string;
    value: string;
    tone: SemanticTone;
    hint: string;
  }[] = [
    {
      key: "articles",
      label: "文章数",
      value: String(articles),
      tone: "slate",
      hint: "关联报道与页面总数（包含媒体二次编译与同源转载）",
    },
    {
      key: "primary",
      label: "一手材料",
      value: hasPrimary ? String(Math.max(0, primaryMaterialCount)) : "—",
      tone: "blue",
      hint: "去重后的一手官方公告、法规原件、财报或原始论文数",
    },
    {
      key: "independent",
      label: "独立信源",
      value: String(independent),
      tone: independent >= 2 ? "indigo" : "slate",
      hint: "同时满足材料与发布机构独立的信源数",
    },
    {
      key: "verified",
      label: "核实证据",
      value: hasVerified ? String(Math.max(0, verifiedEvidenceCount)) : "—",
      tone: hasVerified && (verifiedEvidenceCount ?? 0) > 0 ? "emerald" : "slate",
      hint: "已完成原文引语定位或结构化事实核对的有效证据条数",
    },
  ];

  if (independentOrganizationCount != null) cells.push({ key: "organizations", label: "独立机构", value: String(independentOrganizationCount), tone: "indigo", hint: "按已确认的发布机构身份去重" });
  if (dedupedMaterialCount != null) cells.push({ key: "unique", label: "去重材料", value: String(dedupedMaterialCount), tone: "slate", hint: "按原始材料身份去重" });
  if (analysisMaterialCount != null) cells.push({ key: "analysis", label: "分析及报道", value: String(analysisMaterialCount), tone: "blue", hint: "专业分析与新闻报道材料" });
  if (unknownRoleMaterialCount != null) cells.push({ key: "unknown", label: "角色待核验", value: String(unknownRoleMaterialCount), tone: "amber", hint: "缺少确定分类依据" });

  if (variant === "compact") {
    return (
      <div
        className={clsx(
          "inline-flex flex-wrap items-center gap-x-2 gap-y-1 rounded-md border border-slate-200/80 bg-slate-50/70 px-2 py-1 text-[11px] dark:border-slate-800 dark:bg-slate-900/60",
          TABULAR_NUM_CLASS,
          className,
        )}
      >
        {cells.map((c, idx) => (
          <span key={c.key} title={c.hint} className="inline-flex items-center gap-1">
            {idx > 0 && <span className="text-slate-300 dark:text-slate-700 mr-1">·</span>}
            <span className="text-slate-500 dark:text-slate-400">{c.label}</span>
            <span className={clsx("font-mono font-semibold", TONE_STYLES[c.tone].text)}>
              {c.value}
            </span>
          </span>
        ))}
        {highRepostWarning && (
          <span
            title={`共抓取 ${articles} 篇报道，但去重后为 ${dedupedMaterialCount} 条材料`}
            className="ml-1 rounded bg-amber-500/15 px-1 py-0.5 text-[10px] text-amber-700 dark:text-amber-300"
          >
            含重复材料
          </span>
        )}
      </div>
    );
  }

  return (
    <div className={clsx("space-y-1.5", className)}>
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
        {cells.map((c) => (
          <div
            key={c.key}
            title={c.hint}
            className={clsx(
              "rounded-md border px-2.5 py-2 transition-colors",
              c.tone === "emerald" && hasVerified && (verifiedEvidenceCount ?? 0) > 0
                ? "border-emerald-500/30 bg-emerald-500/[0.06] dark:border-emerald-400/25 dark:bg-emerald-500/10"
                : c.tone === "indigo" && independent >= 2
                  ? "border-indigo-500/30 bg-indigo-500/[0.06] dark:border-indigo-400/25 dark:bg-indigo-500/10"
                  : "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900/80",
            )}
          >
            <div className="text-[11px] text-slate-500 dark:text-slate-400 whitespace-nowrap">
              {c.label}
            </div>
            <div
              className={clsx(
                "mt-0.5 font-mono text-base font-semibold leading-tight",
                TABULAR_NUM_CLASS,
                TONE_STYLES[c.tone].text,
              )}
            >
              {c.value}
            </div>
          </div>
        ))}
      </div>
      {highRepostWarning && (
        <div className="flex items-center gap-1.5 text-[11px] text-amber-700 dark:text-amber-300">
          <span className="h-1.5 w-1.5 rounded-full bg-amber-500 shrink-0" />
          <span>
            {articles} 篇文章按材料身份去重后共 {dedupedMaterialCount} 条。
          </span>
        </div>
      )}
    </div>
  );
}

// ============================================================================
// 4. TimeSemanticsBar —— 五维时间语义展示栏
// ============================================================================
export interface TimeSemanticsBarProps extends TimeSemanticInput {
  /**
   * 展示模式：
   * - `compact`：适合列表与信息流卡片（自动挑出最重要的 2~3 个时间语义 + 时间状态徽章）
   * - `full`：适合文章抽屉、事件详情头部的 5 维完整对照栏
   */
  variant?: "compact" | "full";
  /** 在 compact 模式下需要展示的时间键顺序 */
  keys?: TimeSemanticKey[];
  className?: string;
}

export function TimeSemanticsBar({
  variant = "compact",
  keys,
  className,
  ...timeInput
}: TimeSemanticsBarProps) {
  const bundle = buildTimeSemantics(timeInput);

  if (variant === "compact") {
    const selectedKeys: TimeSemanticKey[] =
      keys ??
      (timeInput.occurred_at
        ? ["occurred_at", "published_at", "updated_at"]
        : ["published_at", "discovered_at"]);

    const visibleEntries = selectedKeys
      .map((k) => bundle.byKey[k])
      .filter((e, idx) => idx === 0 || !e.isUnknown);

    return (
      <div
        className={clsx(
          "inline-flex flex-wrap items-center gap-x-2.5 gap-y-1 text-[11px] text-slate-500 dark:text-slate-400",
          TABULAR_NUM_CLASS,
          className,
        )}
      >
        {bundle.timeStateLabel && (
          <span
            title={bundle.timeStateReason ?? undefined}
            className={clsx(
              "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium leading-none",
              TONE_STYLES[bundle.timeStateTone].badge,
            )}
          >
            {bundle.timeStateLabel}
          </span>
        )}
        {visibleEntries.map((entry) => (
          <span key={entry.key} title={entry.fullShanghai} className="inline-flex items-center gap-1">
            <span className="text-slate-400 dark:text-slate-500">{entry.shortLabel}</span>
            <span
              className={clsx(
                "font-mono",
                entry.isUnknown
                  ? "text-slate-400 dark:text-slate-500 italic font-sans"
                  : "text-slate-700 dark:text-slate-200",
              )}
            >
              {entry.display}
            </span>
          </span>
        ))}
      </div>
    );
  }

  return (
    <div
      className={clsx(
        "rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-900/60",
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
        <div className="flex items-center gap-1.5 text-[11px] font-medium text-slate-500 dark:text-slate-400">
          <span>五维时间语义（统一北京时间 UTC+8）</span>
          {bundle.timeStateLabel && (
            <span
              title={bundle.timeStateReason ?? undefined}
              className={clsx(
                "inline-flex items-center rounded border px-1.5 py-0.5 text-[10px] font-medium leading-none",
                TONE_STYLES[bundle.timeStateTone].badge,
              )}
            >
              {bundle.timeStateLabel}
            </span>
          )}
        </div>
        {bundle.isBackfill && (
          <span className="text-[11px] text-amber-700 dark:text-amber-300">
            历史补采材料：仅供溯源参考，不计入当日突发进展
          </span>
        )}
        {bundle.isDateConflict && (
          <span className="text-[11px] text-rose-700 dark:text-rose-300">
            多源时间记录不一致，请核对一手原文
          </span>
        )}
      </div>

      <div
        className="grid gap-2"
        style={{ gridTemplateColumns: "repeat(auto-fit, minmax(148px, 1fr))" }}
      >
        {bundle.entries.map((entry) => (
          <div
            key={entry.key}
            title={entry.fullShanghai}
            className="min-w-0 rounded border border-slate-200/80 bg-white px-2.5 py-1.5 dark:border-slate-800 dark:bg-slate-900"
          >
            <div className="flex items-center justify-between gap-1.5 text-[10px] text-slate-400 dark:text-slate-500">
              <span className="whitespace-nowrap font-medium">{entry.label}</span>
              {entry.precisionLabel && !entry.isUnknown && (
                <span className="truncate text-[9.5px]">{entry.precisionLabel}</span>
              )}
            </div>
            <div
              className={clsx(
                "mt-0.5 text-[11.5px] font-medium whitespace-nowrap truncate",
                TABULAR_NUM_CLASS,
                entry.isUnknown
                  ? "text-slate-400 dark:text-slate-500"
                  : "font-mono text-slate-800 dark:text-slate-100",
              )}
            >
              {entry.display}
            </div>
            {!entry.isUnknown && entry.relative !== entry.display && (
              <div className={clsx("text-[10px] text-slate-400 dark:text-slate-500 mt-0.5 truncate", TABULAR_NUM_CLASS)}>
                {entry.relative}
              </div>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}

// ============================================================================
// 5. EpistemicCallout —— 严格区分原文引语、AI 合成、弱信号假设与冲突警报的区块容器
// ============================================================================
export interface EpistemicCalloutProps {
  kind: "verified_quote" | "ai_synthesis" | "hypothesis" | "conflict";
  title?: ReactNode;
  badgeExtra?: ReactNode;
  children: ReactNode;
  className?: string;
}

export function EpistemicCallout({
  kind,
  title,
  badgeExtra,
  children,
  className,
}: EpistemicCalloutProps) {
  const cfg: Record<
    EpistemicCalloutProps["kind"],
    { level: EpistemicTierCode; defaultTitle: string; borderCls: string; bgCls: string }
  > = {
    verified_quote: {
      level: "VERIFIED_PRIMARY",
      defaultTitle: "一手原文核实引语",
      borderCls: "border-l-[3px] border-l-emerald-500 border-emerald-500/20 dark:border-emerald-400/20",
      bgCls: "bg-emerald-50/50 dark:bg-emerald-950/20",
    },
    ai_synthesis: {
      level: "AI_SYNTHESIS",
      defaultTitle: "AI 归纳与结构化提炼（非原文直接陈述）",
      borderCls: "border-l-[3px] border-l-violet-500 border-violet-500/20 dark:border-violet-400/20",
      bgCls: "bg-violet-50/50 dark:bg-violet-950/20",
    },
    hypothesis: {
      level: "WEAK_SIGNAL",
      defaultTitle: "弱信号与研究假设（需持续检验反例）",
      borderCls: "border-l-[3px] border-l-amber-500 border-amber-500/25 dark:border-amber-400/25",
      bgCls: "bg-amber-50/50 dark:bg-amber-950/20",
    },
    conflict: {
      level: "DISPUTED",
      defaultTitle: "多源证据冲突警示",
      borderCls: "border-l-[3px] border-l-rose-500 border-rose-500/25 dark:border-rose-400/25",
      bgCls: "bg-rose-50/50 dark:bg-rose-950/20",
    },
  };

  const current = cfg[kind];

  return (
    <section
      className={clsx(
        "rounded-r-lg rounded-l-sm border px-3 py-2.5",
        current.borderCls,
        current.bgCls,
        className,
      )}
    >
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1.5">
        <div className="flex items-center gap-2">
          <EpistemicBadge level={current.level} />
          {title !== undefined ? (
            <span className="text-xs font-medium text-slate-700 dark:text-slate-200">{title}</span>
          ) : (
            <span className="text-xs font-medium text-slate-600 dark:text-slate-300">
              {current.defaultTitle}
            </span>
          )}
        </div>
        {badgeExtra}
      </div>
      <div className="text-[13px] leading-relaxed text-slate-700 dark:text-slate-200">
        {children}
      </div>
    </section>
  );
}
