/** v0.6.3：正文标签只使用服务端分级；材料筛选在服务端分页前执行。 */
import { ArticleCard } from "../types";
import { parseBackendUtc } from "./format";
import { SemanticTone } from "./labels";

/** 列表条目里参与材料判定所需的最小结构（/articles 卡片、/home 卡片、事件材料视图共用） */
export interface MaterialLike {
  published_at?: string | null;
  time_state?: string | null;
  extraction_status?: string | null;
  content_grade?: string | null;
  content_completeness?: string | null;
  content_len?: number | null;
  publisher_role?: string | null;
  is_primary_material?: boolean | null;
}

export type ContentState = "FULL" | "SUMMARY_ONLY" | "PARTIAL" | "STRUCTURED" | "METADATA" | "UNKNOWN" | "MISSING";

export const CONTENT_STATE_META: Record<ContentState, { label: string; tone: SemanticTone; desc: string }> = {
  PARTIAL: {label: "部分正文", tone: "amber", desc: "正文不完整，需核对原文"},
  STRUCTURED: {label: "原始结构化数据", tone: "emerald", desc: "已获取结构化数据"},
  METADATA: {label: "仅元数据", tone: "slate", desc: "仅有书目或元数据"},
  UNKNOWN: {label: "完整性未核验", tone: "slate", desc: "未获得可靠正文分级"},
  FULL: {
    label: "完整原文",
    tone: "emerald",
    desc: "已获取完整原文，分级来自服务端",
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
  if (["PARTIAL", "STRUCTURED", "METADATA"].includes(s)) return s as ContentState;
  if (["FULL", "COMPLETE", "FULL_TEXT", "OK", "FULLTEXT"].includes(s)) return "FULL";
  if (["SUMMARY_ONLY", "SUMMARY", "PARTIAL", "THIN", "EXCERPT", "SNIPPET"].includes(s)) return "SUMMARY_ONLY";
  if (["MISSING", "NONE", "EMPTY", "FAILED", "ABSENT"].includes(s)) return "MISSING";
  return null;
}


export interface ContentStateInput {
  content_grade?: string | null;
  content_completeness?: string | null;
  extraction_status?: string | null;
  clean_content?: string | null;
  content_len?: number | null;
}

/** 使用服务端正文分级；未知状态不推断为全文。 */
export function contentStateOf(input: ContentStateInput): ContentState {
  return normalizeCompleteness(input.content_grade ?? input.content_completeness) ?? "UNKNOWN";
}

/** 列表卡片（无正文字数字段）的正文三态 */
export function contentStateOfCard(card: MaterialLike): ContentState {
  return contentStateOf({
    content_grade: card.content_grade,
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
  return d.getTime() > now;
}

export const MATERIAL_VIEWS = {
  readable: "可读一手材料",
  analysis: "专业分析及报道",
  original_research: "原创研究",
  unknown: "角色待核验",
  all: "全部材料",
} as const;
export type MaterialView = keyof typeof MATERIAL_VIEWS;

export type HideReason = "future" | "no_body" | "index" | "nonprimary";

export const HIDE_REASON_LABEL: Record<HideReason, string> = {
  future: "预定未来",
  no_body: "无正文",
  index: "索引或转载",
  nonprimary: "非一手或待核验材料",
};

/** 一条材料在“默认可读一手材料视图”里应当被隐藏的原因 */
export function cardHideReasons(card: MaterialLike, now: number = Date.now()): HideReason[] {
  const reasons: HideReason[] = [];
  if (isFuturePublish(card, now)) reasons.push("future");
  // 只隐藏“确实没有正文”的条目；仅有摘要的条目保留，但由三态标记明确标注「仅摘要」
  if (!card.content_len || ["METADATA", "MISSING"].includes(contentStateOfCard(card))) reasons.push("no_body");
  if (card.is_primary_material !== true) reasons.push("nonprimary");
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
  const counts: Record<HideReason, number> = { future: 0, no_body: 0, index: 0, nonprimary: 0 };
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
  const parts = (["future", "no_body", "nonprimary"] as HideReason[])
    .filter((r) => counts[r] > 0)
    .map((r) => `${HIDE_REASON_LABEL[r].replace("预定", "")} ${counts[r]}`);
  return parts.join(" · ");
}

/** Keep the action tied to the recorded classification and original URL. */
export function originalMaterialLabel(kind: string | null | undefined, role: string | null | undefined, url: string) {
  if (/\.pdf(?:$|[?#])/i.test(url)) return "打开原始 PDF";
  switch (kind) {
    case "DATASET": return "查看数据集与使用说明";
    case "PAPER": return "查看论文原文";
    case "POLICY": return "核对政策原文与版本";
    case "ROUTINE": return "查看发布机构公告";
    case "ECON_DATA": return "查看原始数据与口径";
    default: return role === "INDEPENDENT_ANALYSIS" ? "查看完整分析" : "查看原始出处";
  }
}
