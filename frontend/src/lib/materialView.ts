/**
 * materialView.ts —— 「可读一手材料」默认视图 + 正文三态判定的共享规则（v0.6.2）
 *
 * 默认视图只隐藏三类**不可读/非一手**的条目（不改后端数据，一键可恢复）：
 *   1. 预定未来：published_at 晚于当前时刻（或 time_state=FUTURE_DATE）
 *   2. 无正文：正文完全缺失（extraction_status=failed/PENDING 或 clean_content 为空）；
 *      仅有摘要的条目默认保留，但由三态标记明确标注「仅摘要」，不冒充完整正文
 *   3. 纯索引条目：publisher_role=index/aggregator 或 is_primary_material=false
 *
 * 正文三态：完整原文 / 仅摘要 / 正文缺失
 *   优先用后端 `content_completeness`；字段未落地时用 `extraction_status` + 正文字数兼容判定
 *   （见 UI_BACKEND_REQUESTS：请后端在 ArticleCard/ArticleDetail 中提供 content_completeness）。
 */
import { ArticleCard } from "../types";
import { parseBackendUtc } from "./format";
import { SemanticTone } from "./labels";

/** 列表条目里参与材料判定所需的最小结构（/articles 卡片、/home 卡片、事件材料视图共用） */
export interface MaterialLike {
  published_at?: string | null;
  time_state?: string | null;
  extraction_status?: string | null;
  content_completeness?: string | null;
  content_len?: number | null;
  publisher_role?: string | null;
  is_primary_material?: boolean | null;
}

export type ContentState = "FULL" | "SUMMARY_ONLY" | "MISSING";

export const CONTENT_STATE_META: Record<ContentState, { label: string; tone: SemanticTone; desc: string }> = {
  FULL: {
    label: "完整原文",
    tone: "emerald",
    desc: "已获取可通读的正文（content_completeness=FULL；兼容判定为 extraction_status=ok）",
  },
  SUMMARY_ONLY: {
    label: "仅摘要",
    tone: "amber",
    desc: "只有摘要/节选，未获取到可通读正文，不得当作完整正文阅读",
  },
  MISSING: {
    label: "正文缺失",
    tone: "rose",
    desc: "正文提取失败或尚未提取，仅有标题与出处",
  },
};

/** 兼容多种后端枚举写法 */
export function normalizeCompleteness(v?: string | null): ContentState | null {
  const s = (v ?? "").trim().toUpperCase().replace(/[\s-]+/g, "_");
  if (!s) return null;
  if (["FULL", "COMPLETE", "FULL_TEXT", "OK", "FULLTEXT"].includes(s)) return "FULL";
  if (["SUMMARY_ONLY", "SUMMARY", "PARTIAL", "THIN", "EXCERPT", "SNIPPET"].includes(s)) return "SUMMARY_ONLY";
  if (["MISSING", "NONE", "EMPTY", "FAILED", "ABSENT"].includes(s)) return "MISSING";
  return null;
}

/** 正文字数达到该阈值才算“可通读完整原文”（低于此多为摘要/导语） */
export const FULL_TEXT_MIN_CHARS = 600;

export interface ContentStateInput {
  content_completeness?: string | null;
  extraction_status?: string | null;
  clean_content?: string | null;
  content_len?: number | null;
}

/** 正文三态判定：优先 content_completeness，其次 extraction_status + 字数 */
export function contentStateOf(input: ContentStateInput): ContentState {
  const explicit = normalizeCompleteness(input.content_completeness);
  if (explicit) return explicit;
  const status = (input.extraction_status ?? "").trim().toLowerCase();
  const len =
    typeof input.clean_content === "string"
      ? input.clean_content.trim().length
      : typeof input.content_len === "number"
        ? input.content_len
        : null;
  if (len !== null) {
    if (len === 0) return "MISSING";
    if (len < FULL_TEXT_MIN_CHARS) return "SUMMARY_ONLY";
    return status === "failed" ? "SUMMARY_ONLY" : "FULL";
  }
  if (status === "ok") return "FULL";
  if (status === "partial" || status === "summary") return "SUMMARY_ONLY";
  return "MISSING";
}

/** 列表卡片（无正文字数字段）的正文三态 */
export function contentStateOfCard(card: MaterialLike): ContentState {
  return contentStateOf({
    content_completeness: (card as any).content_completeness ?? null,
    extraction_status: card.extraction_status ?? null,
    content_len: (card as any).content_len ?? null,
  });
}

/** 是否“预定未来”（发布时间晚于当前时刻） */
export function isFuturePublish(card: MaterialLike, now: number = Date.now()): boolean {
  if ((card.time_state ?? "") === "FUTURE_DATE") return true;
  const d = parseBackendUtc(card.published_at ?? null);
  if (!d) return false;
  return d.getTime() > now + 60_000;
}

/** 是否纯索引/聚合条目（非一手材料） */
export function isIndexEntry(card: MaterialLike): boolean {
  const role = ((card as any).publisher_role ?? "").toString().trim().toLowerCase();
  if (role === "index" || role === "aggregator" || role === "index_page" || role === "listing") return true;
  const primary = (card as any).is_primary_material;
  if (primary === false) return true;
  return false;
}

export type HideReason = "future" | "no_body" | "index";

export const HIDE_REASON_LABEL: Record<HideReason, string> = {
  future: "预定未来",
  no_body: "无正文",
  index: "索引条目",
};

/** 一条材料在“默认可读一手材料视图”里应当被隐藏的原因 */
export function cardHideReasons(card: MaterialLike, now: number = Date.now()): HideReason[] {
  const reasons: HideReason[] = [];
  if (isFuturePublish(card, now)) reasons.push("future");
  // 只隐藏“确实没有正文”的条目；仅有摘要的条目保留，但由三态标记明确标注「仅摘要」
  if (contentStateOfCard(card) === "MISSING") reasons.push("no_body");
  if (isIndexEntry(card)) reasons.push("index");
  return reasons;
}

export interface MaterialSplit<T> {
  visible: T[];
  hidden: T[];
  counts: Record<HideReason, number>;
  /** 被隐藏条目总数 */
  hiddenCount: number;
}

/** 按默认视图规则切分列表；showAll=true 时原样返回（数量与后端一致） */
export function splitMaterials<T extends MaterialLike>(
  items: T[],
  showAll: boolean,
  now: number = Date.now(),
): MaterialSplit<T> {
  const counts: Record<HideReason, number> = { future: 0, no_body: 0, index: 0 };
  if (showAll) return { visible: items, hidden: [], counts, hiddenCount: 0 };
  const visible: T[] = [];
  const hidden: T[] = [];
  for (const it of items) {
    const reasons = cardHideReasons(it, now);
    if (reasons.length === 0) {
      visible.push(it);
    } else {
      hidden.push(it);
      for (const r of reasons) counts[r] += 1;
    }
  }
  return { visible, hidden, counts, hiddenCount: hidden.length };
}

/** 隐藏原因的可读摘要，例如 “未来 3 · 无正文 12 · 索引 2” */
export function describeHidden(counts: Record<HideReason, number>): string {
  const parts = (["future", "no_body", "index"] as HideReason[])
    .filter((r) => counts[r] > 0)
    .map((r) => `${HIDE_REASON_LABEL[r].replace("预定", "")} ${counts[r]}`);
  return parts.join(" · ");
}
