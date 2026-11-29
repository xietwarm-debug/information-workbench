/**
 * frontend/src/lib/format.ts
 *
 * Information Workbench v0.5 — 时间、文本净化与数值/预算格式化标准库
 *
 * 彻底根治的 v0.4.1 历史缺陷：
 * 1. 时区错乱（`首次发现 12:12` vs `04:09`）：后端 SQLite / Python 常返回无时区后缀的
 *    UTC 字符串（如 `"2026-11-28T04:09:12"` 或 `"2026-11-28 04:09:12"`）。本模块统一识别并补齐
 *    `'Z'` 后再按 `Asia/Shanghai` (`UTC+8`) 渲染，同时保证纯日期 `"2026-11-28"` 不因时区偏移跨日。
 * 2. 五重时间语义严格区分（发生 / 原文发布 / 实质更新 / 首次发现 / 系统入库），
 *    当精度为 `UNKNOWN` 或字段为空时显式展示 `日期未载明`，绝不拿入库时间冒充发布时间。
 * 3. 文本脏字符净化：解码 HTML 实体（`&#038;` -> `&`）、剥离标题内联 Markdown（`**有界**` -> `有界`）、
 *    清理学术标题中的行内 LaTeX（`$\alpha$` -> `α`、`\textbf{X}` -> `X`）。
 * 4. 数字与预算诚实披露：强制 `tabular-nums whitespace-nowrap` 防止数字折行断裂；
 *    当 `confirmed === false` 时显式标注 `费用待外部确认`，绝不把无单价搜索通道伪装成零成本。
 */

import {
  SemanticTone,
  TIME_PRECISION_LABEL,
  timeStateMeta,
} from "./labels";

export const SHANGHAI_TZ = "Asia/Shanghai";

/** 表格与指标卡片数字统一排版类：等宽数字 + 禁止中途断行 */
export const TABULAR_NUM_CLASS = "tabular-nums whitespace-nowrap";

const DATE_ONLY_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const YEAR_MONTH_RE = /^(\d{4})-(\d{2})$/;
const YEAR_ONLY_RE = /^(\d{4})$/;
const HAS_TZ_OFFSET_RE = /(?:[zZ]|[+-]\d{2}:?\d{2})$/;

const dtfShanghaiFull = new Intl.DateTimeFormat("zh-CN", {
  timeZone: SHANGHAI_TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

const dtfShanghaiWithSec = new Intl.DateTimeFormat("zh-CN", {
  timeZone: SHANGHAI_TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const dtfShanghaiParts = new Intl.DateTimeFormat("en-CA", {
  timeZone: SHANGHAI_TZ,
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

interface ShanghaiParts {
  year: string;
  month: string;
  day: string;
  hour: string;
  minute: string;
  second: string;
}

function getShanghaiParts(date: Date): ShanghaiParts {
  const parts = dtfShanghaiParts.formatToParts(date);
  const map: Record<string, string> = {};
  for (const p of parts) {
    if (p.type !== "literal") {
      map[p.type] = p.value;
    }
  }
  // 某些引擎午夜会返回 "24"，规整为 "00"
  const rawHour = map.hour === "24" ? "00" : (map.hour ?? "00");
  return {
    year: map.year ?? "1970",
    month: map.month ?? "01",
    day: map.day ?? "01",
    hour: rawHour,
    minute: map.minute ?? "00",
    second: map.second ?? "00",
  };
}

/**
 * 安全解析后端返回的 ISO / SQLite 时间字符串：
 * - 纯日期 `YYYY-MM-DD` 锚定为北京时间当日 `00:00:00+08:00`，防止跨时区退回前一天；
 * - 无时区偏移的完整时间（如 `2026-11-28T04:09:12` 或 `2026-11-28 04:09:12.345`）统一视为后端标准 UTC，补齐 `'Z'`；
 * - 已带 `'Z'` 或 `+08:00` 等显式偏移的字符串按原偏移解析。
 */
export function parseBackendUtc(raw?: string | null): Date | null {
  if (!raw) return null;
  const s = raw.trim();
  if (!s) return null;

  if (DATE_ONLY_RE.test(s)) {
    const d = new Date(`${s}T00:00:00+08:00`);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  if (YEAR_MONTH_RE.test(s)) {
    const d = new Date(`${s}-01T00:00:00+08:00`);
    return Number.isNaN(d.getTime()) ? null : d;
  }
  if (YEAR_ONLY_RE.test(s)) {
    const d = new Date(`${s}-01-01T00:00:00+08:00`);
    return Number.isNaN(d.getTime()) ? null : d;
  }

  // 将 SQLite 常见的空格分隔符规范化为 ISO 'T'
  const normalized = s.replace(/^(\d{4}-\d{2}-\d{2})\s+(\d{2}:\d{2})/, "$1T$2");
  const withZone = HAS_TZ_OFFSET_RE.test(normalized) ? normalized : `${normalized}Z`;
  const parsed = new Date(withZone);
  return Number.isNaN(parsed.getTime()) ? null : parsed;
}

/**
 * 格式化为标准北京时间（`Asia/Shanghai`, `UTC+8`）：`YYYY-MM-DD HH:mm`（或含秒 / 省略当年）
 */
export function formatShanghaiDateTime(
  iso?: string | null,
  opts: {
    includeSeconds?: boolean;
    omitCurrentYear?: boolean;
    fallback?: string;
  } = {},
): string {
  const { includeSeconds = false, omitCurrentYear = false, fallback = "日期未载明" } = opts;
  if (!iso || !iso.trim()) return fallback;

  // 若原始输入仅为纯日期（不含时分），绝不伪造 `00:00` 或 `08:00`
  if (DATE_ONLY_RE.test(iso.trim())) {
    return iso.trim();
  }

  const d = parseBackendUtc(iso);
  if (!d) return fallback;

  const p = getShanghaiParts(d);
  const nowParts = getShanghaiParts(new Date());
  const datePart =
    omitCurrentYear && p.year === nowParts.year
      ? `${p.month}-${p.day}`
      : `${p.year}-${p.month}-${p.day}`;
  const timePart = includeSeconds
    ? `${p.hour}:${p.minute}:${p.second}`
    : `${p.hour}:${p.minute}`;

  // 触发一次内置格式器校验可读性，输出统一采用连字符工业级对齐格式
  void dtfShanghaiFull;
  void dtfShanghaiWithSec;
  return `${datePart} ${timePart}`;
}

/**
 * 精度感知的北京时间日期格式化：
 * - 当 `precision === "UNKNOWN"` 或 `iso` 为空时，严格返回 `日期未载明`，不编造时间戳；
 * - 支持 `YEAR` / `MONTH` / `DAY` (`DATE`) / `EXACT` / `RANGE`。
 */
export function formatPrecisionDate(
  iso?: string | null,
  precision?: string | null,
  opts: {
    endIso?: string | null;
    fallback?: string;
  } = {},
): string {
  const { endIso, fallback = "日期未载明" } = opts;
  const prec = (precision || "").toUpperCase();

  if (prec === "UNKNOWN" || (!iso && !endIso)) {
    return fallback;
  }

  const trimmed = (iso || "").trim();
  if (YEAR_ONLY_RE.test(trimmed) || prec === "YEAR") {
    const d = parseBackendUtc(trimmed);
    return d ? `${getShanghaiParts(d).year} 年` : fallback;
  }

  if (YEAR_MONTH_RE.test(trimmed) || prec === "MONTH") {
    const d = parseBackendUtc(trimmed);
    if (!d) return fallback;
    const p = getShanghaiParts(d);
    return `${p.year}-${p.month}`;
  }

  if (prec === "RANGE") {
    const startD = parseBackendUtc(iso);
    const endD = parseBackendUtc(endIso);
    if (startD && endD) {
      const sp = getShanghaiParts(startD);
      const ep = getShanghaiParts(endD);
      const sStr = `${sp.year}-${sp.month}-${sp.day}`;
      const eStr = `${ep.year}-${ep.month}-${ep.day}`;
      return sStr === eStr ? sStr : `${sStr} 至 ${eStr}`;
    }
    if (startD) {
      const sp = getShanghaiParts(startD);
      return `${sp.year}-${sp.month}-${sp.day} 起`;
    }
    return fallback;
  }

  if (prec === "EXACT" && !DATE_ONLY_RE.test(trimmed)) {
    return formatShanghaiDateTime(trimmed, { fallback });
  }

  // DAY / DATE 或默认有具体日期但无需假装精确到分
  const d = parseBackendUtc(trimmed);
  if (!d) return fallback;
  const p = getShanghaiParts(d);
  if (!prec && !DATE_ONLY_RE.test(trimmed) && /[T\s]\d{2}:\d{2}/.test(trimmed)) {
    return `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}`;
  }
  return `${p.year}-${p.month}-${p.day}`;
}

/**
 * 锚定北京时间自然日边界的相对时间展示（如 `刚刚`、`3 分钟前`、`今天 14:30`、`昨天 09:15`、`11-20 18:05`）
 */
export function formatRelativeShanghai(
  iso?: string | null,
  opts: {
    nowMs?: number;
    fallback?: string;
  } = {},
): string {
  const { nowMs = Date.now(), fallback = "日期未载明" } = opts;
  if (!iso || !iso.trim()) return fallback;

  const trimmed = iso.trim();
  if (DATE_ONLY_RE.test(trimmed)) {
    return trimmed;
  }

  const d = parseBackendUtc(trimmed);
  if (!d) return fallback;

  const diffMs = nowMs - d.getTime();
  const tp = getShanghaiParts(d);
  const np = getShanghaiParts(new Date(nowMs));

  // 未来时间（如预定发布 / 政策生效日）
  if (diffMs < -60_000) {
    const futureMin = Math.round(Math.abs(diffMs) / 60_000);
    if (futureMin < 60) return `${futureMin} 分钟后`;
    const futureHours = Math.round(futureMin / 60);
    if (futureHours < 24) return `${futureHours} 小时后`;
    return `预定 ${tp.year}-${tp.month}-${tp.day}`;
  }

  const mins = Math.floor(Math.max(0, diffMs) / 60_000);
  if (mins < 1) return "刚刚";
  if (mins < 60) return `${mins} 分钟前`;

  const hours = Math.floor(mins / 60);
  const sameYear = tp.year === np.year;
  const sameDay = sameYear && tp.month === np.month && tp.day === np.day;

  if (hours < 6) {
    return `${hours} 小时前`;
  }
  if (sameDay) {
    return `今天 ${tp.hour}:${tp.minute}`;
  }

  // 判断是否为北京时间“昨天”
  const yesterdayParts = getShanghaiParts(new Date(nowMs - 86_400_000));
  const isYesterday =
    tp.year === yesterdayParts.year &&
    tp.month === yesterdayParts.month &&
    tp.day === yesterdayParts.day;
  if (isYesterday) {
    return `昨天 ${tp.hour}:${tp.minute}`;
  }

  if (sameYear) {
    return `${tp.month}-${tp.day} ${tp.hour}:${tp.minute}`;
  }
  return `${tp.year}-${tp.month}-${tp.day}`;
}

// ============================================================================
// 五重时间语义模型（5-Time-Semantic Display Helper）
// ============================================================================
export type TimeSemanticKey =
  | "occurred_at"
  | "published_at"
  | "updated_at"
  | "discovered_at"
  | "collected_at";

export interface TimeSemanticInput {
  occurred_at?: string | null;
  occurred_end_at?: string | null;
  occurred_precision?: string | null;
  published_at?: string | null;
  published_precision?: string | null;
  published_at_source?: string | null;
  updated_at?: string | null;
  last_material_update_at?: string | null;
  discovered_at?: string | null;
  first_discovered_at?: string | null;
  first_reported_at?: string | null;
  collected_at?: string | null;
  ingested_at?: string | null;
  time_state?: string | null;
  time_state_reason?: string | null;
}

export interface TimeSemanticEntry {
  key: TimeSemanticKey;
  label: string;
  shortLabel: string;
  /** 主展示文案（已处理精度与北京时间换算，未知时为 `日期未载明`） */
  display: string;
  /** 相对时间文案（未知时为 `—`） */
  relative: string;
  /** 完整北京时间（用于悬浮 title 对照） */
  fullShanghai: string;
  precision: string | null;
  precisionLabel: string | null;
  isUnknown: boolean;
  tone: SemanticTone;
}

export interface TimeSemanticsBundle {
  entries: TimeSemanticEntry[];
  byKey: Record<TimeSemanticKey, TimeSemanticEntry>;
  timeState: string | null;
  timeStateLabel: string | null;
  timeStateTone: SemanticTone;
  timeStateReason: string | null;
  isBackfill: boolean;
  isDateUnknown: boolean;
  isDateConflict: boolean;
}

/**
 * 构建统一的 5 维时间语义视图对象：
 * 1. `occurred_at`   — 现实发生时间（支持区间与月/日精度，未知决不拿发布/入库顶替）
 * 2. `published_at`  — 原文公开发布时间（未知显式标 `日期未载明`）
 * 3. `updated_at`    — 最近实质更新时间（优先取 `last_material_update_at`）
 * 4. `discovered_at` — 系统首次发现/公开报道时间
 * 5. `collected_at`  — 本地采集入库时间（仅作运维溯源，不作新闻新旧依据）
 */
export function buildTimeSemantics(input: TimeSemanticInput): TimeSemanticsBundle {
  const occPrec = input.occurred_precision?.toUpperCase() || null;
  const pubPrec = input.published_precision?.toUpperCase() || null;

  const occUnknown = !input.occurred_at || occPrec === "UNKNOWN";
  const pubUnknown =
    !input.published_at || pubPrec === "UNKNOWN" || input.time_state === "UNKNOWN_DATE";

  const updatedRaw = input.last_material_update_at ?? input.updated_at ?? null;
  const discoveredRaw =
    input.discovered_at ?? input.first_discovered_at ?? input.first_reported_at ?? null;
  const collectedRaw = input.collected_at ?? input.ingested_at ?? null;

  const makeEntry = (
    key: TimeSemanticKey,
    label: string,
    shortLabel: string,
    raw: string | null | undefined,
    precision: string | null,
    endRaw?: string | null,
    unknownFallback = "日期未载明",
  ): TimeSemanticEntry => {
    const isUnknown = !raw || precision === "UNKNOWN";
    if (isUnknown) {
      return {
        key,
        label,
        shortLabel,
        display: unknownFallback,
        relative: "—",
        fullShanghai: `${label}：${unknownFallback}`,
        precision: precision ?? "UNKNOWN",
        precisionLabel: TIME_PRECISION_LABEL[precision ?? "UNKNOWN"] ?? "日期未载明",
        isUnknown: true,
        tone: "slate",
      };
    }

    const display = precision
      ? formatPrecisionDate(raw, precision, { endIso: endRaw, fallback: unknownFallback })
      : formatShanghaiDateTime(raw, { omitCurrentYear: false, fallback: unknownFallback });

    const fullShanghai = formatShanghaiDateTime(raw, {
      includeSeconds: true,
      fallback: display,
    });
    const relative = formatRelativeShanghai(raw, { fallback: display });

    const precLabel = precision ? (TIME_PRECISION_LABEL[precision] ?? null) : null;
    const tone: SemanticTone =
      key === "occurred_at" || key === "published_at"
        ? "emerald"
        : key === "updated_at"
          ? "blue"
          : "slate";

    return {
      key,
      label,
      shortLabel,
      display,
      relative,
      fullShanghai: `${label}（北京时间 UTC+8）：${fullShanghai}${precLabel ? ` · ${precLabel}` : ""}`,
      precision,
      precisionLabel: precLabel,
      isUnknown: false,
      tone,
    };
  };

  const occurredEntry = makeEntry(
    "occurred_at",
    "现实发生",
    "发生",
    occUnknown ? null : input.occurred_at,
    occPrec,
    input.occurred_end_at,
    "发生日未载明",
  );

  const publishedEntry = makeEntry(
    "published_at",
    "原文发布",
    "发布",
    pubUnknown ? null : input.published_at,
    pubPrec,
    null,
    "日期未载明",
  );

  const updatedEntry = makeEntry(
    "updated_at",
    "实质更新",
    "更新",
    updatedRaw,
    updatedRaw ? "EXACT" : "UNKNOWN",
    null,
    "尚无更新",
  );

  const discoveredEntry = makeEntry(
    "discovered_at",
    "首次发现",
    "发现",
    discoveredRaw,
    discoveredRaw ? "EXACT" : "UNKNOWN",
    null,
    "未记录",
  );

  const collectedEntry = makeEntry(
    "collected_at",
    "系统入库",
    "入库",
    collectedRaw,
    collectedRaw ? "EXACT" : "UNKNOWN",
    null,
    "未入库",
  );

  const tsMeta = input.time_state ? timeStateMeta(input.time_state) : null;

  const entries: TimeSemanticEntry[] = [
    occurredEntry,
    publishedEntry,
    updatedEntry,
    discoveredEntry,
    collectedEntry,
  ];

  return {
    entries,
    byKey: {
      occurred_at: occurredEntry,
      published_at: publishedEntry,
      updated_at: updatedEntry,
      discovered_at: discoveredEntry,
      collected_at: collectedEntry,
    },
    timeState: input.time_state ?? null,
    timeStateLabel: tsMeta?.label ?? null,
    timeStateTone: tsMeta?.tone ?? "slate",
    timeStateReason: input.time_state_reason ?? tsMeta?.desc ?? null,
    isBackfill: input.time_state === "BACKFILL" || input.time_state === "HISTORICAL",
    isDateUnknown: pubUnknown && occUnknown,
    isDateConflict: input.time_state === "DATE_CONFLICT",
  };
}

// ============================================================================
// 文本净化管道（HTML 实体解码 / 行内 Markdown 剥离 / 行内 LaTeX 净化）
// ============================================================================
const NAMED_HTML_ENTITIES: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  ndash: "–",
  mdash: "—",
  hellip: "…",
  lsquo: "‘",
  rsquo: "’",
  ldquo: "“",
  rdquo: "”",
  bull: "•",
  middot: "·",
  copy: "©",
  reg: "®",
  trade: "™",
  euro: "€",
  pound: "£",
  yen: "¥",
  cent: "¢",
  deg: "°",
  plusmn: "±",
  times: "×",
  divide: "÷",
  le: "≤",
  ge: "≥",
  ne: "≠",
  asymp: "≈",
  rarr: "→",
  larr: "←",
  harr: "↔",
};

function decodeSinglePassHtml(input: string): string {
  return input.replace(/&(#x[0-9a-fA-F]+|#\d+|[a-zA-Z][a-zA-Z0-9]+);/g, (full, entity: string) => {
    if (entity.startsWith("#x") || entity.startsWith("#X")) {
      const code = Number.parseInt(entity.slice(2), 16);
      if (!Number.isNaN(code) && code > 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return full;
        }
      }
      return full;
    }
    if (entity.startsWith("#")) {
      const code = Number.parseInt(entity.slice(1), 10);
      if (!Number.isNaN(code) && code > 0 && code <= 0x10ffff) {
        try {
          return String.fromCodePoint(code);
        } catch {
          return full;
        }
      }
      return full;
    }
    return NAMED_HTML_ENTITIES[entity] ?? NAMED_HTML_ENTITIES[entity.toLowerCase()] ?? full;
  });
}

/**
 * 解码 HTML 实体（支持二次嵌套编码如 `&amp;#038;` -> `&#038;` -> `&`）
 */
export function decodeHtmlEntities(text?: string | null): string {
  if (!text) return "";
  const once = decodeSinglePassHtml(text);
  return once.includes("&") ? decodeSinglePassHtml(once) : once;
}

const LATEX_SYMBOLS: Record<string, string> = {
  "\\alpha": "α",
  "\\beta": "β",
  "\\gamma": "γ",
  "\\delta": "δ",
  "\\epsilon": "ε",
  "\\varepsilon": "ε",
  "\\zeta": "ζ",
  "\\eta": "η",
  "\\theta": "θ",
  "\\iota": "ι",
  "\\kappa": "κ",
  "\\lambda": "λ",
  "\\mu": "μ",
  "\\nu": "ν",
  "\\xi": "ξ",
  "\\pi": "π",
  "\\rho": "ρ",
  "\\sigma": "σ",
  "\\tau": "τ",
  "\\phi": "φ",
  "\\varphi": "φ",
  "\\chi": "χ",
  "\\psi": "ψ",
  "\\omega": "ω",
  "\\Gamma": "Γ",
  "\\Delta": "Δ",
  "\\Theta": "Θ",
  "\\Lambda": "Λ",
  "\\Sigma": "Σ",
  "\\Phi": "Φ",
  "\\Psi": "Ψ",
  "\\Omega": "Ω",
  "\\pm": "±",
  "\\mp": "∓",
  "\\times": "×",
  "\\cdot": "·",
  "\\leq": "≤",
  "\\le": "≤",
  "\\geq": "≥",
  "\\ge": "≥",
  "\\neq": "≠",
  "\\ne": "≠",
  "\\approx": "≈",
  "\\sim": "~",
  "\\infty": "∞",
  "\\rightarrow": "→",
  "\\to": "→",
  "\\leftarrow": "←",
  "\\leftrightarrow": "↔",
  "\\Rightarrow": "⇒",
  "\\ell": "ℓ",
  "\\%": "%",
  "\\&": "&",
};

const SUPERSCRIPT_DIGITS: Record<string, string> = {
  "0": "⁰",
  "1": "¹",
  "2": "²",
  "3": "³",
  "4": "⁴",
  "5": "⁵",
  "6": "⁶",
  "7": "⁷",
  "8": "⁸",
  "9": "⁹",
  "+": "⁺",
  "-": "⁻",
};

const SUBSCRIPT_DIGITS: Record<string, string> = {
  "0": "₀",
  "1": "₁",
  "2": "₂",
  "3": "₃",
  "4": "₄",
  "5": "₅",
  "6": "₆",
  "7": "₇",
  "8": "₈",
  "9": "₉",
};

function formatLatexInner(expr: string): string {
  let out = expr;
  // 剥离排版修饰命令 \textbf{...} \mathrm{...} \mathcal{...} \text{...} \emph{...}
  for (let i = 0; i < 3; i++) {
    out = out.replace(
      /\\(?:textbf|textit|textrm|textsf|texttt|text|mathrm|mathbf|mathcal|mathbb|mathit|emph|operatorname)\{([^{}]*)\}/g,
      "$1",
    );
  }
  // 常见上下标转 Unicode（如 10^{6} -> 10⁶, CO_2 -> CO₂）
  out = out.replace(/\^\{([0-9+-]+)\}/g, (_, digits: string) =>
    digits
      .split("")
      .map((c) => SUPERSCRIPT_DIGITS[c] ?? c)
      .join(""),
  );
  out = out.replace(/\^([0-9])/g, (_, d: string) => SUPERSCRIPT_DIGITS[d] ?? `^${d}`);
  out = out.replace(/_\{([0-9]+)\}/g, (_, digits: string) =>
    digits
      .split("")
      .map((c) => SUBSCRIPT_DIGITS[c] ?? c)
      .join(""),
  );
  out = out.replace(/_([0-9])/g, (_, d: string) => SUBSCRIPT_DIGITS[d] ?? `_${d}`);

  // 替换希腊字母与数学符号（按长度降序避免前缀误吃，如 \leq vs \le）
  const keys = Object.keys(LATEX_SYMBOLS).sort((a, b) => b.length - a.length);
  for (const k of keys) {
    if (out.includes(k)) {
      out = out.split(k).join(LATEX_SYMBOLS[k]);
    }
  }
  // 清理残余花括号
  out = out.replace(/\{([^{}]*)\}/g, "$1");
  return out.trim();
}

/**
 * 清理学术论文（arXiv / Crossref）标题与摘要中的行内 LaTeX 标记，转为易读 Unicode 文本
 * 注意：仅匹配真实的 `$...$` 数学片段（避免误伤 `$100 ... $200` 货币金额！）
 */
export function cleanInlineLatex(text?: string | null): string {
  if (!text) return "";
  let out = text;

  // 先处理显式 \( ... \) 行内公式
  out = out.replace(/\\\((.+?)\\\)/g, (_, inner: string) => formatLatexInner(inner));

  // 处理 $...$：排除货币金额（如 `$100` 后紧跟空格或数字加单位而无反斜杠/上下标）
  out = out.replace(/\$([^$\n]{1,120})\$/g, (full, inner: string) => {
    const looksLikeCurrency = /^\d[\d,.]*(?:\s*(?:million|billion|trillion|bn|mn|k|m|b))?\s+/i.test(
      inner,
    );
    if (looksLikeCurrency && !/[\\^_{}]/.test(inner)) {
      return full;
    }
    return formatLatexInner(inner);
  });

  // 处理裸露在外面的 \textbf{...} / \emph{...}
  if (out.includes("\\")) {
    out = out.replace(
      /\\(?:textbf|textit|textrm|text|mathrm|emph)\{([^{}]*)\}/g,
      "$1",
    );
  }
  return out;
}

/**
 * 剥离标题与摘要列表中的行内 Markdown 语法噪音（如 `**有界**` -> `有界`，`[链接](url)` -> `链接`）
 */
export function stripInlineMarkdown(text?: string | null): string {
  if (!text) return "";
  let out = decodeHtmlEntities(text);

  // 移除行首标题井号或列表引用前缀
  out = out.replace(/^\s*#{1,6}\s+/gm, "");
  out = out.replace(/^\s*>\s+/gm, "");

  // Markdown 链接与图片
  out = out.replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1");
  out = out.replace(/\[([^\]]+)\]\([^)]*\)/g, "$1");

  // 粗体、删除线、行内代码
  out = out.replace(/\*\*([^*]+)\*\*/g, "$1");
  out = out.replace(/__([^_]+)__/g, "$1");
  out = out.replace(/~~([^~]+)~~/g, "$1");
  out = out.replace(/`([^`]+)`/g, "$1");

  // 谨慎剥离单星号斜体（不破坏 3 * 4 算式）
  out = out.replace(/(^|[\s（(【「"'])(\*([^\s*][^*]*?[^\s*]|\S)\*)(?=[\s）)】」"',.，。；：！？!?]|$)/g, "$1$3");

  // 清除残留孤立 HTML 行内标签（如 <em>, <b>, <sup>, <sub>）
  out = out.replace(/<\/?(?:b|strong|i|em|u|span|font|small|mark)\b[^>]*>/gi, "");

  return out.replace(/\s+/g, " ").trim();
}

/**
 * 标题级一体化净化（HTML 实体解码 + LaTeX 数学符号转译 + 行内 Markdown 剥离）
 */
export function cleanTitle(raw?: string | null, fallback = "（无标题）"): string {
  if (!raw) return fallback;
  const cleaned = stripInlineMarkdown(cleanInlineLatex(decodeHtmlEntities(raw)));
  return cleaned || fallback;
}

/**
 * 摘要/正文预览净化（保留合理断句，可选截断字数）
 */
export function cleanSummary(raw?: string | null, maxChars?: number): string {
  if (!raw) return "";
  const cleaned = stripInlineMarkdown(cleanInlineLatex(decodeHtmlEntities(raw)));
  if (!maxChars || cleaned.length <= maxChars) return cleaned;
  return `${cleaned.slice(0, maxChars).trimEnd()}…`;
}

// ============================================================================
// 数字、百分比与成本/预算（Credits / USD）诚实披露格式化
// ============================================================================

export function formatNumber(
  value?: number | string | null,
  digits = 0,
  fallback = "—",
): string {
  if (value === null || value === undefined || value === "") return fallback;
  const n = typeof value === "number" ? value : Number(value);
  if (Number.isNaN(n) || !Number.isFinite(n)) return fallback;
  return n.toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}

export function formatCompactCount(value?: number | null, fallback = "0"): string {
  if (value === null || value === undefined || Number.isNaN(value)) return fallback;
  if (Math.abs(value) >= 100_000) {
    return `${(value / 10_000).toFixed(1)}万`;
  }
  return value.toLocaleString("en-US");
}

export function formatPercent(
  value?: number | null,
  opts: {
    /** 若输入为 0..1 比例则设为 true；若已是 0..100 百分数则设为 false */
    isRatio?: boolean;
    digits?: number;
    fallback?: string;
  } = {},
): string {
  const { isRatio = false, digits = 0, fallback = "—" } = opts;
  if (value === null || value === undefined || Number.isNaN(value)) return fallback;
  const pct = isRatio ? value * 100 : value;
  return `${pct.toFixed(digits)}%`;
}

export interface FormattedCost {
  /** 主数字文本（如 `12.45 credits` 或 `0.00 credits`） */
  text: string;
  /** 当 `confirmed === false` 时返回 `费用待外部确认`，否则为 `null` */
  unconfirmedLabel: string | null;
  /** 是否存在未确认外部单价的调用 */
  isUnconfirmed: boolean;
  /** 完整审计解释文案 */
  tooltip: string;
}

/**
 * 格式化 Credits 预算与消耗，严格遵守 v0.4.1/v0.5 成本审计准则：
 * 当 `confirmed === false`（例如无公示单价的搜索通道或尚未对账的外部调用）时，
 * 显式输出 `unconfirmedLabel = "费用待外部确认"`，绝不伪装成已核实的零成本。
 */
export function formatCredits(
  credits?: number | null,
  opts: {
    confirmed?: boolean | number | null;
    digits?: number;
    showUnit?: boolean;
    fallback?: string;
  } = {},
): FormattedCost {
  const { confirmed, digits = 2, showUnit = true, fallback = "—" } = opts;
  const isUnconfirmed = confirmed === false || confirmed === 0;

  if (credits === null || credits === undefined || Number.isNaN(Number(credits))) {
    return {
      text: isUnconfirmed ? "费用待外部确认" : fallback,
      unconfirmedLabel: isUnconfirmed ? "费用待外部确认" : null,
      isUnconfirmed,
      tooltip: isUnconfirmed
        ? "包含无公开单价或尚未完成外部账单确认的调用，系统拒绝伪造估算成本"
        : "暂无计量记录",
    };
  }

  const numStr = formatNumber(credits, digits);
  const text = showUnit ? `${numStr} credits` : numStr;

  return {
    text,
    unconfirmedLabel: isUnconfirmed ? "费用待外部确认" : null,
    isUnconfirmed,
    tooltip: isUnconfirmed
      ? `已入账模型消耗 ${text}；另含无公示单价的外部通道调用（confirmed=false），外部费用待确认`
      : `实测入账消耗：${text}`,
  };
}

export function formatUsd(
  usd?: number | null,
  opts: {
    confirmed?: boolean | number | null;
    digits?: number;
    fallback?: string;
  } = {},
): FormattedCost {
  const { confirmed, digits = 4, fallback = "—" } = opts;
  const isUnconfirmed = confirmed === false || confirmed === 0;

  if (usd === null || usd === undefined || Number.isNaN(Number(usd))) {
    return {
      text: isUnconfirmed ? "费用待外部确认" : fallback,
      unconfirmedLabel: isUnconfirmed ? "费用待外部确认" : null,
      isUnconfirmed,
      tooltip: isUnconfirmed
        ? "外部搜索通道无公示单价，费用待外部账单确认"
        : "暂无美元计费记录",
    };
  }

  const text = `$${formatNumber(usd, digits)}`;
  return {
    text,
    unconfirmedLabel: isUnconfirmed ? "费用待外部确认" : null,
    isUnconfirmed,
    tooltip: isUnconfirmed
      ? `已计量部分 ${text}；另含未确认外部通道调用（费用待外部确认）`
      : `实测计费金额：${text}`,
  };
}
