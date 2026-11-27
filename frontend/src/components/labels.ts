/**
 * labels.ts —— 枚举中文标签
 *
 * 注意：这里的文案与后端真实枚举一一对应（value.VALUE_TIERS / value.CONTENT_KINDS /
 * time_model.TIME_STATES），只是把「枚举值」翻译成人话，不产生任何事实性数据。
 * 只要接口返回了 *_zh 字段（详情页 / 首页卡片），一律优先用接口给的中文说明。
 */

export const VALUE_TIER_LABEL: Record<string, string> = {
  S: "重大变化",
  A: "重要信息",
  B: "专业价值",
  C: "常规更新",
  D: "低价值",
  U: "尚未判断",
};

export const VALUE_TIER_DESC: Record<string, string> = {
  S: "可能改变较大范围的社会/经济/技术/产业/政策环境",
  A: "值得主动阅读，有明确新信息、影响或研究价值",
  B: "对特定行业或研究主题有价值，不必进全局首页",
  C: "例行报告、常规数据、一般论文、活动信息",
  D: "重复、营销、低信息密度",
  U: "未经充分分析或缺少必要证据",
};

export const CONTENT_KIND_LABEL: Record<string, string> = {
  MAJOR_EVENT: "重大事件与变化",
  POLICY: "政策及监管变化",
  ECON_DATA: "经济统计与重要数据",
  SCIENCE: "科学突破与重要研究",
  TECH_RELEASE: "新技术及产品发布",
  BUSINESS: "企业及产业动态",
  PAPER: "专业研究论文",
  DATASET: "科研数据集",
  ROUTINE: "例行公告",
  EVENT_PROMO: "活动预告",
  MARKETING: "营销与公关内容",
  OTHER: "其他内容",
};

export const TIME_STATE_LABEL: Record<string, string> = {
  NEW: "窗口内发布",
  UPDATED: "实质更新",
  BACKFILL: "历史补采",
  UNKNOWN_DATE: "时间未知",
  FUTURE_DATE: "未来日期",
  DATE_CONFLICT: "时间冲突",
};

export const TIME_STATE_DESC: Record<string, string> = {
  NEW: "当前时间窗口内实际发布",
  UPDATED: "历史内容发生实质更新",
  BACKFILL: "历史补采（入库时已过期，不进今日情报）",
  UNKNOWN_DATE: "发布时间未知",
  FUTURE_DATE: "发布时间在未来",
  DATE_CONFLICT: "多来源时间不一致",
};

export const DOMAIN_METHOD_LABEL: Record<string, string> = {
  content: "内容判定",
  inherited: "继承（低置信）",
  publisher: "机构领域",
  channel: "渠道领域",
  unknown: "未判定",
};

export const QUALITY_TABS = [
  { v: "all", label: "全部" },
  { v: "high_value", label: "高价值" },
  { v: "primary", label: "一手" },
  { v: "research", label: "专业研究" },
  { v: "backfill", label: "历史补采" },
  { v: "pending", label: "尚待分析" },
] as const;

export type QualityTab = (typeof QUALITY_TABS)[number]["v"];

export function contentKindLabel(kind?: string | null): string | null {
  if (!kind) return null;
  return CONTENT_KIND_LABEL[kind] ?? kind;
}

export function timeStateLabel(state?: string | null): string | null {
  if (!state) return null;
  return TIME_STATE_LABEL[state] ?? state;
}

export function domainMethodLabel(m?: string | null): string | null {
  if (!m) return null;
  return DOMAIN_METHOD_LABEL[m] ?? m;
}

/** 语言代码 → 可读名（只翻译代码，不推断语言） */
export function langLabel(code?: string | null): string | null {
  if (!code) return null;
  const m: Record<string, string> = {
    zh: "中文", en: "英文", fr: "法文", de: "德文", es: "西班牙文", ja: "日文",
    ru: "俄文", pt: "葡萄牙文", it: "意大利文", ar: "阿拉伯文", ko: "韩文",
    el: "希腊文", UNKNOWN: "未识别",
  };
  return m[code] ?? code;
}
