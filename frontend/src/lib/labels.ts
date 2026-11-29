/**
 * frontend/src/lib/labels.ts
 *
 * Information Workbench v0.5 — 全局枚举语义映射与中文标签字典
 *
 * 核心原则：
 * 1. 界面零裸露英文枚举（Zero Raw Developer Enums in Chinese UI）。
 * 2. 每一项枚举均绑定明确的语义色调（SemanticTone），确保全站在深色黑曜石（#0B0F17）
 *    与暖白纸张（#F8FAFC）双模式下拥有统一的认知层级（Epistemic Clarity）。
 * 3. 若后端未来新增未知枚举值，兜底函数会将其安全格式化并回退为中性石板色（slate），
 *    同时在 title 悬浮提示中保留原始代码以便排查，绝不破坏界面排版。
 */

export type SemanticTone =
  | "emerald" // 一手核实 / 正常运行 / 已解决 / 强确定性
  | "blue"    // 活跃进展 / 标准处理中 / 跨语种核实 / 窗口更新
  | "indigo"  // 独立多源印证 / 深度溯源 / 结构化佐证
  | "amber"   // 弱信号假设 / 单源待核 / 预算预警 / 待外部确认
  | "rose"    // 存在冲突 / 已被证伪 / 执行失败 / 网络或鉴权异常
  | "violet"  // AI 归纳分析 / 模型合成 / 专题与自由研究
  | "slate";  // 历史背景 / 日期未载明 / 归档静默 / 常规中性

export interface EnumMeta {
  /** 面向中文用户的精炼标签（2~8 字） */
  label: string;
  /** 语义色调 */
  tone: SemanticTone;
  /** 悬浮解释或副标题说明 */
  desc?: string;
}

export interface ToneStyleTokens {
  /** 描边浅底徽章（默认态） */
  badge: string;
  /** 高强调实心或高对比徽章（用于一手核实/严重冲突） */
  solid: string;
  /** 状态圆点颜色 */
  dot: string;
  /** 纯文本强调色 */
  text: string;
  /** 容器左边框或描边色 */
  border: string;
  /** 柔和背景色（用于 Callout / 卡片高亮） */
  surface: string;
}

/**
 * 7 大语义色调的双模式（Light Paper / Dark Obsidian）Tailwind v3 样式令牌
 */
export const TONE_STYLES: Record<SemanticTone, ToneStyleTokens> = {
  emerald: {
    badge:
      "border-emerald-500/35 bg-emerald-500/10 text-emerald-800 dark:border-emerald-400/35 dark:bg-emerald-500/15 dark:text-emerald-300",
    solid:
      "border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-500 dark:text-slate-950",
    dot: "bg-emerald-500 dark:bg-emerald-400",
    text: "text-emerald-700 dark:text-emerald-300",
    border: "border-emerald-500/40 dark:border-emerald-400/40",
    surface: "bg-emerald-50/80 dark:bg-emerald-950/25",
  },
  blue: {
    badge:
      "border-sky-500/35 bg-sky-500/10 text-sky-800 dark:border-sky-400/35 dark:bg-sky-500/15 dark:text-sky-300",
    solid:
      "border-sky-600 bg-sky-600 text-white dark:border-sky-500 dark:bg-sky-500 dark:text-slate-950",
    dot: "bg-sky-500 dark:bg-sky-400",
    text: "text-sky-700 dark:text-sky-300",
    border: "border-sky-500/40 dark:border-sky-400/40",
    surface: "bg-sky-50/80 dark:bg-sky-950/25",
  },
  indigo: {
    badge:
      "border-indigo-500/35 bg-indigo-500/10 text-indigo-800 dark:border-indigo-400/35 dark:bg-indigo-500/15 dark:text-indigo-300",
    solid:
      "border-indigo-600 bg-indigo-600 text-white dark:border-indigo-500 dark:bg-indigo-500 dark:text-white",
    dot: "bg-indigo-500 dark:bg-indigo-400",
    text: "text-indigo-700 dark:text-indigo-300",
    border: "border-indigo-500/40 dark:border-indigo-400/40",
    surface: "bg-indigo-50/80 dark:bg-indigo-950/25",
  },
  amber: {
    badge:
      "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:border-amber-400/35 dark:bg-amber-500/15 dark:text-amber-300",
    solid:
      "border-amber-500 bg-amber-500 text-slate-950 dark:border-amber-400 dark:bg-amber-400 dark:text-slate-950",
    dot: "bg-amber-500 dark:bg-amber-400",
    text: "text-amber-700 dark:text-amber-300",
    border: "border-amber-500/45 dark:border-amber-400/40",
    surface: "bg-amber-50/80 dark:bg-amber-950/25",
  },
  rose: {
    badge:
      "border-rose-500/40 bg-rose-500/10 text-rose-800 dark:border-rose-400/40 dark:bg-rose-500/15 dark:text-rose-300",
    solid:
      "border-rose-600 bg-rose-600 text-white dark:border-rose-500 dark:bg-rose-500 dark:text-white",
    dot: "bg-rose-500 dark:bg-rose-400",
    text: "text-rose-700 dark:text-rose-300",
    border: "border-rose-500/45 dark:border-rose-400/45",
    surface: "bg-rose-50/80 dark:bg-rose-950/25",
  },
  violet: {
    badge:
      "border-violet-500/35 bg-violet-500/10 text-violet-800 dark:border-violet-400/35 dark:bg-violet-500/15 dark:text-violet-300",
    solid:
      "border-violet-600 bg-violet-600 text-white dark:border-violet-500 dark:bg-violet-500 dark:text-white",
    dot: "bg-violet-500 dark:bg-violet-400",
    text: "text-violet-700 dark:text-violet-300",
    border: "border-violet-500/40 dark:border-violet-400/40",
    surface: "bg-violet-50/80 dark:bg-violet-950/25",
  },
  slate: {
    badge:
      "border-slate-300/80 bg-slate-100/80 text-slate-700 dark:border-slate-700 dark:bg-slate-800/70 dark:text-slate-300",
    solid:
      "border-slate-700 bg-slate-700 text-white dark:border-slate-600 dark:bg-slate-600 dark:text-slate-100",
    dot: "bg-slate-400 dark:bg-slate-500",
    text: "text-slate-600 dark:text-slate-400",
    border: "border-slate-300 dark:border-slate-700",
    surface: "bg-slate-100/70 dark:bg-slate-900/60",
  },
};

// ============================================================================
// 0. 认知层级（7-Tier Epistemic Hierarchy）
// ============================================================================
export type EpistemicTierCode =
  | "VERIFIED_PRIMARY"
  | "CORROBORATED"
  | "SOURCE_CLAIM"
  | "AI_SYNTHESIS"
  | "HISTORICAL"
  | "UNKNOWN_DATE"
  | "HYPOTHESIS"
  | "WEAK_SIGNAL"
  | "DISPUTED"
  | "FALSIFIED";

export const EPISTEMIC_TIER_META: Record<EpistemicTierCode, EnumMeta> = {
  VERIFIED_PRIMARY: {
    label: "已核实一手证据",
    tone: "emerald",
    desc: "直接源自官方/原始材料，且已完成原文逐字或段落级引语核对",
  },
  CORROBORATED: {
    label: "独立多源印证",
    tone: "indigo",
    desc: "至少 2 个独立原始信源（按 source_identity 去重）交叉佐证，排除同源转载",
  },
  SOURCE_CLAIM: {
    label: "单源主张",
    tone: "slate",
    desc: "目前仅有单一来源单方面陈述，尚未获得独立第三方证据印证",
  },
  AI_SYNTHESIS: {
    label: "AI 归纳分析",
    tone: "violet",
    desc: "由大语言模型基于现有材料提炼的结构化摘要或推断，不等同于原文事实",
  },
  HISTORICAL: {
    label: "历史背景材料",
    tone: "slate",
    desc: "早于当前情报窗口的历史档案或补采资料，不计入当日突发进展",
  },
  UNKNOWN_DATE: {
    label: "日期未载明",
    tone: "slate",
    desc: "原始网页未提供可核实的发布日期，系统严格拒绝以采集时间冒充发布时间",
  },
  HYPOTHESIS: {
    label: "机会与趋势假设",
    tone: "amber",
    desc: "基于早期线索构建的研究假设，需持续追踪正反双向证据",
  },
  WEAK_SIGNAL: {
    label: "弱信号线索",
    tone: "amber",
    desc: "低关注度但高潜在影响力的早期异动，尚处探索验证期",
  },
  DISPUTED: {
    label: "多源存在冲突",
    tone: "rose",
    desc: "不同信源在核心事实、口径或时间上存在实质矛盾，已同时保留双方证据",
  },
  FALSIFIED: {
    label: "已被反例证伪",
    tone: "rose",
    desc: "经权威一手材料或后续事实明确推翻、撤回或证伪",
  },
};

// ============================================================================
// 1. 事件生命周期状态与事件类型（Events）
// ============================================================================
export const EVENT_STATUS_META: Record<string, EnumMeta> = {
  EMERGING: {
    label: "初现苗头",
    tone: "blue",
    desc: "刚被识别出的新发事件，等待更多独立来源补充细节",
  },
  DEVELOPING: {
    label: "持续演进",
    tone: "indigo",
    desc: "近期持续产生实质性进展、回应或新增证据",
  },
  ACTIVE: {
    label: "活跃推进",
    tone: "indigo",
    desc: "事件处于密集进展窗口期",
  },
  MILESTONE_REACHED: {
    label: "达成关键节点",
    tone: "emerald",
    desc: "事件已到达重要里程碑、阶段性裁定或关键节点",
  },
  MONITORING: {
    label: "常态观察中",
    tone: "blue",
    desc: "纳入周期监测观察后续落地反馈",
  },
  STABILIZED: {
    label: "趋于明朗",
    tone: "emerald",
    desc: "核心事实已获充分印证，短期内无剧烈变动",
  },
  RESOLVED: {
    label: "已完结定论",
    tone: "emerald",
    desc: "事件已有明确结果、终审裁定或正式落地",
  },
  CLOSED: {
    label: "已结束闭环",
    tone: "slate",
    desc: "事件现实进程已明确结束",
  },
  DORMANT: {
    label: "静默观察",
    tone: "slate",
    desc: "较长时间无新实质进展，转入低频背景监测",
  },
  ARCHIVED: {
    label: "已归档封存",
    tone: "slate",
    desc: "事件周期结束并归入历史知识库",
  },
  MERGED: {
    label: "已并入主事件",
    tone: "slate",
    desc: "已与同一现实变化的主事件档案合并",
  },
};

export const EVENT_TYPE_META: Record<string, EnumMeta> = {
  POLICY: { label: "政策变化", tone: "indigo", desc: "宏观政策、行政命令、产业扶持或贸易措施" },
  REGULATION: { label: "监管新规", tone: "indigo", desc: "法律法规、合规审查、准入细则与征求意见" },
  TECH_RELEASE: { label: "技术发布", tone: "blue", desc: "核心算法、开源框架、模型权重或架构发布" },
  PRODUCT_RELEASE: { label: "产品与技术发布", tone: "blue", desc: "新产品、新版本上线、重大功能迭代或开源发布" },
  PAPER: { label: "学术论文", tone: "violet", desc: "预印本、同行评审期刊论文或方法学突破" },
  RESEARCH: { label: "科研突破", tone: "violet", desc: "基础科学发现、临床试验结果或重要研究报告" },
  INCIDENT: { label: "安全与事故", tone: "rose", desc: "服务宕机、数据泄露、生产事故、漏洞或产品召回" },
  MARKET: { label: "市场异动", tone: "amber", desc: "价格剧烈波动、供需失衡、大宗商品或汇率异动" },
  ECON_DATA: { label: "宏观与经济数据", tone: "blue", desc: "通胀、利率决议、就业、GDP、PMI 等权威统计发布" },
  DIPLOMACY: { label: "外交与国际关系", tone: "indigo", desc: "双边/多边会晤、联合声明、条约签署或外交表态" },
  GEOPOLITICS: { label: "地缘政治", tone: "amber", desc: "制裁管制、出口限制、地缘冲突与战略格局变化" },
  FUNDING: { label: "投融资动态", tone: "emerald", desc: "股权融资、战略投资、产业基金设立与估值变化" },
  BUSINESS_DEAL: { label: "投融资与并购合作", tone: "emerald", desc: "并购重组、战略合作、合资建厂或重大商业签约" },
  BUSINESS: { label: "企业与产业动态", tone: "blue", desc: "企业战略转型、业务线调整与核心经营动向" },
  FINANCE_RESULTS: { label: "财报与业绩指引", tone: "blue", desc: "季度/年度财报、营收利润披露及官方财务业绩指引" },
  INFRASTRUCTURE: { label: "产能与基建工程", tone: "emerald", desc: "晶圆厂、算力中心、能源电网或重大产线开工投产" },
  LEGAL: { label: "诉讼与行政执法", tone: "rose", desc: "反垄断调查、起诉立案、法院判决、行政处罚或和解" },
  PERSONNEL: { label: "核心人事变动", tone: "amber", desc: "关键高管、核心科学家或监管负责人的任免与离职" },
  STANDARD: { label: "技术标准与规范", tone: "indigo", desc: "ISO/IEC/IEEE/ITU/RFC/国标行标等正式规范立项与发布" },
  TECHNOLOGY: { label: "前沿技术演进", tone: "blue", desc: "关键工程路径验证与底层技术突破" },
  SOCIAL: { label: "社会与公共治理", tone: "slate", desc: "人口结构、公共卫生、教育就业与社会治理动态" },
  OTHER: { label: "综合动态", tone: "slate", desc: "暂未归入特定专类的跨领域事件" },
};

export const EVENT_REVIEW_STATUS_META: Record<string, EnumMeta> = {
  AUTO: { label: "自动聚类", tone: "slate", desc: "由多阶段聚类管线自动生成，尚未人工干预" },
  NEEDS_REVIEW: { label: "待人工复核", tone: "amber", desc: "边界置信度居中或存在系列争议，建议人工确认" },
  REVIEWED: { label: "人工已核定", tone: "emerald", desc: "已经过用户确认或手工校准" },
  LOCKED: { label: "已人工锁定", tone: "indigo", desc: "标题与归属已锁定，后续自动重聚类不会覆盖" },
};

export const EVENT_RELATION_TYPE_META: Record<string, EnumMeta> = {
  PRIMARY: { label: "一手原始发布", tone: "emerald", desc: "事件当事方、监管机构或原论文的直接首发材料" },
  EVIDENCE: { label: "关键补充证据", tone: "indigo", desc: "为主张提供实质性数据或文档支撑的材料" },
  SUPPORTING: { label: "独立跟进报道", tone: "blue", desc: "提供补充视角、采访或交叉核实的报道" },
  BACKGROUND: { label: "历史背景资料", tone: "slate", desc: "提供前因后果与上下文脉络的参考材料" },
  ECHO: { label: "同源转载回声", tone: "slate", desc: "对同一通稿或信源的二次编译转载，不计入独立来源" },
  FOLLOW_UP: { label: "后续演进事件", tone: "blue", desc: "该事件的直接后续阶段或政策落地" },
  RESPONSE: { label: "相关方回应", tone: "indigo", desc: "当事方或监管机构针对该事件的正式回应" },
  POLICY_ADJUSTMENT: { label: "配套政策调整", tone: "indigo", desc: "引发的上下游法规或政策修订" },
  RELATED_IMPACT: { label: "外溢关联影响", tone: "amber", desc: "传导至相邻产业或市场的连锁反应" },
  CONTRADICTS: { label: "结论相互冲突", tone: "rose", desc: "与另一事件的核心结论存在对立" },
  POSSIBLY_RELATED: { label: "潜在弱关联", tone: "slate", desc: "共享部分主体或背景，待进一步证实因果" },
};

export const EVENT_CONTRIBUTION_META: Record<string, EnumMeta> = {
  NEW_FACT: { label: "提供新事实", tone: "emerald" },
  CORROBORATION: { label: "独立交叉印证", tone: "indigo" },
  CORRECTION: { label: "纠正既往说法", tone: "amber" },
  CONTRADICTION: { label: "提出反驳证据", tone: "rose" },
  STATUS_CHANGE: { label: "推进事件状态", tone: "blue" },
  NEW_ACTOR: { label: "引入关键参与方", tone: "blue" },
  NEW_IMPACT: { label: "揭示实际影响", tone: "amber" },
  NEW_MILESTONE: { label: "达成关键节点", tone: "emerald" },
  ANALYSIS: { label: "深度解读分析", tone: "violet" },
  DUPLICATE: { label: "重复通稿转载", tone: "slate" },
  HISTORICAL_BACKFILL: { label: "历史档案补全", tone: "slate" },
  NEW_EVIDENCE: { label: "新增核实证据", tone: "emerald" },
};

export const NOTIFY_LEVEL_META: Record<string, EnumMeta> = {
  ALL: { label: "全部动态提醒", tone: "blue", desc: "任何新关联报道均提醒" },
  MATERIAL: { label: "仅实质进展", tone: "emerald", desc: "过滤同源转载，仅在新事实或状态变更时提醒" },
  OFFICIAL: { label: "仅官方一手发布", tone: "indigo", desc: "仅当出现 L1 官方/一手材料时提醒" },
  NEW_EVIDENCE: { label: "新增核实证据", tone: "emerald", desc: "仅当主动研究补入有效新证据时提醒" },
  DISPUTE: { label: "出现争议冲突", tone: "rose", desc: "仅当出现反驳证据或多源口径冲突时提醒" },
};

// ============================================================================
// 2. 时间状态与时间精度（Time States & Precisions）
// ============================================================================
export const TIME_STATE_META: Record<string, EnumMeta> = {
  NEW: {
    label: "窗口内新发",
    tone: "emerald",
    desc: "在当前情报观察窗口内首次公开发布的原生内容",
  },
  UPDATED: {
    label: "实质内容更新",
    tone: "blue",
    desc: "既有页面或事件发生了可验证的正文修订或实质进展",
  },
  BACKFILL: {
    label: "历史补采",
    tone: "slate",
    desc: "今日才采集入库、但实际发布时间早于观察窗口的历史资料（不混入今日突发）",
  },
  HISTORICAL: {
    label: "历史背景档案",
    tone: "slate",
    desc: "用于溯源对照的历史文献或旧闻，不计入近期变化",
  },
  UNKNOWN_DATE: {
    label: "日期未载明",
    tone: "slate",
    desc: "原网页未标注可靠发布日期，系统拒绝用入库时间伪造发布时间",
  },
  FUTURE_DATE: {
    label: "预定未来日期",
    tone: "amber",
    desc: "原文标注的生效日、会议日或排期发布时间位于未来",
  },
  DATE_CONFLICT: {
    label: "多源时间冲突",
    tone: "rose",
    desc: "元数据、正文与外部信源记载的发生/发布时间不一致，需核对",
  },
};

export const TIME_PRECISION_META: Record<string, EnumMeta> = {
  EXACT: { label: "精确时刻", tone: "emerald", desc: "精确到小时与分钟（已统一换算为北京时间 UTC+8）" },
  DAY: { label: "精确到日", tone: "emerald", desc: "原文明确记载至具体公历日期（YYYY-MM-DD）" },
  DATE: { label: "精确到日", tone: "emerald", desc: "原文明确记载至具体公历日期（YYYY-MM-DD）" },
  MONTH: { label: "精确到月", tone: "blue", desc: "仅能确认发生于某年某月，不伪造具体日号" },
  YEAR: { label: "精确到年", tone: "slate", desc: "仅能确认发生年份" },
  RANGE: { label: "时间区间", tone: "indigo", desc: "持续一段时间或仅能界定起止范围" },
  APPROXIMATE: { label: "大致时期", tone: "amber", desc: "如某季度、上半年等非精确时间表述" },
  UNKNOWN: { label: "日期未载明", tone: "slate", desc: "原始材料未给出可核实日期" },
};

export const PUBLISHED_AT_SOURCE_META: Record<string, EnumMeta> = {
  FEED: { label: "订阅流时间标签", tone: "emerald" },
  JSONLD: { label: "页面结构化元数据", tone: "emerald" },
  PAGE_META: { label: "网页 Meta 标签", tone: "blue" },
  HTTP_HEADER: { label: "服务器响应头", tone: "slate" },
  URL: { label: "URL 路径日期", tone: "slate" },
  TEXT: { label: "正文日期提取", tone: "amber" },
  UNKNOWN: { label: "原网页未载明", tone: "slate" },
};

// ============================================================================
// 3. 事实主张与证据分级（Claims, Evidence Classes & Quote Provenance）
// ============================================================================
export const CLAIM_STATUS_META: Record<string, EnumMeta> = {
  DIRECTLY_SUPPORTED: {
    label: "一手原文直接支持",
    tone: "emerald",
    desc: "由当事机构官方公告、法规原文、财报或论文原件直接证实",
  },
  VERIFIED_PRIMARY: {
    label: "一手原文逐字核实",
    tone: "emerald",
    desc: "已定位一手原件段落并完成逐字引语校验",
  },
  CORROBORATED: {
    label: "独立多源交叉印证",
    tone: "indigo",
    desc: "至少 2 个无同源转载关系的独立发布机构共同印证",
  },
  SOURCE_CLAIM: {
    label: "单一来源陈述",
    tone: "slate",
    desc: "仅代表单一信源或单方当事人的说法，待独立核实",
  },
  DISPUTED: {
    label: "多源说法存在冲突",
    tone: "rose",
    desc: "存在明确的反向证据或不同信源数据口径对立",
  },
  INSUFFICIENT_EVIDENCE: {
    label: "现有证据尚不充分",
    tone: "amber",
    desc: "相关材料缺失关键细节或无法追溯至可靠出处",
  },
  CORRECTED: {
    label: "已被官方更正",
    tone: "amber",
    desc: "原发布方或权威信源已发布勘误或修订数据",
  },
  RETRACTED: {
    label: "原文已正式撤回",
    tone: "rose",
    desc: "原论文、公告或报道已被发布机构撤稿",
  },
  FALSIFIED: {
    label: "已被后续证据证伪",
    tone: "rose",
    desc: "经权威核查证实与客观事实不符",
  },
};

export const CLAIM_KIND_META: Record<string, EnumMeta> = {
  FACT: { label: "客观事实", tone: "emerald" },
  NUMBER: { label: "关键量化数据", tone: "indigo" },
  DATE: { label: "关键时间节点", tone: "blue" },
  PLAN: { label: "排期与未来计划", tone: "amber" },
  OPINION: { label: "相关方表态观点", tone: "slate" },
  IMPACT: { label: "影响评估", tone: "violet" },
};

export const EVIDENCE_CLASS_META: Record<string, EnumMeta> = {
  NEW_FACT_EVIDENCE: {
    label: "新增事实证据",
    tone: "emerald",
    desc: "为事件带来此前未掌握的可验证具体事实或核心数据",
  },
  INDEPENDENT_CORROBORATION: {
    label: "独立多源佐证",
    tone: "indigo",
    desc: "来自独立证据链，交叉证实既有待核主张",
  },
  CONTRADICTING_EVIDENCE: {
    label: "反驳与冲突证据",
    tone: "rose",
    desc: "直接挑战、反驳或修正既有主张的关键反例材料",
  },
  CORRECTION: {
    label: "事实更正证据",
    tone: "amber",
    desc: "官方勘误或权威修订说明，证明此前信息需予更正",
  },
  CORRECTION_EVIDENCE: {
    label: "事实更正证据",
    tone: "amber",
    desc: "官方勘误或权威修订说明，证明此前信息需予更正",
  },
  HISTORICAL_EVIDENCE: {
    label: "历史背景补证",
    tone: "slate",
    desc: "新检索到的历史档案，补充前序脉络但不计作当日进展",
  },
  DUPLICATE_EVIDENCE: {
    label: "同源重复材料",
    tone: "slate",
    desc: "既有原始材料的镜像、编译或传播副本，不重复计入独立证据",
  },
  RELATED_MATERIAL: {
    label: "外围参考资料",
    tone: "slate",
    desc: "与主题相关但未提供新增可核实事实，不计入有效新增证据",
  },
  INSUFFICIENT_EVIDENCE: {
    label: "证据效力不足",
    tone: "amber",
    desc: "正文残缺、来源不明或缺乏实质论据，无法支撑事实判定",
  },
};

export const QUOTE_MATCH_KIND_META: Record<string, EnumMeta> = {
  VERBATIM: {
    label: "原文逐字核实",
    tone: "emerald",
    desc: "引语已在原始正文精确匹配到起止字符区间（quote_verified = true）",
  },
  EXACT: {
    label: "原文逐字核实",
    tone: "emerald",
    desc: "引语与原始正文完全逐字一致",
  },
  NORMALIZED: {
    label: "原文逐字核实",
    tone: "emerald",
    desc: "忽略空白与标点差异后与原始正文逐字一致",
  },
  TRANSLATION: {
    label: "跨语种核实",
    tone: "blue",
    desc: "中文引述对应外文一手原文的具体段落，已完成跨语种对齐校验",
  },
  CROSS_LANG: {
    label: "跨语种核实",
    tone: "blue",
    desc: "跨语种原文段落对齐核实",
  },
  FUZZY: {
    label: "近似段落匹配",
    tone: "indigo",
    desc: "已定位原文相近段落，存在少量排版折行差异",
  },
  PARAPHRASE: {
    label: "概述未逐字核实",
    tone: "amber",
    desc: "系对原文段落的归纳转述，并非原文逐字引语，请以原文为准",
  },
  UNVERIFIED: {
    label: "概述未核实",
    tone: "slate",
    desc: "尚未在抓取到的正文中完成逐字定位核对",
  },
  NONE: {
    label: "无原文引语",
    tone: "slate",
    desc: "该条目未附带直接引语",
  },
};

export const DISCOVERY_TYPE_META: Record<string, EnumMeta> = {
  PRIMARY_SOURCE: { label: "锁定一手原件", tone: "emerald", desc: "成功溯源至官方公报、法规文本或原始论文" },
  NEW_EVIDENCE: { label: "补充实质证据", tone: "blue", desc: "补充此前缺失的事实细节或数据" },
  INDEPENDENT_EVIDENCE: { label: "独立信源印证", tone: "indigo", desc: "新增无利益或转载关联的独立第三方印证" },
  CORRECTION: { label: "官方勘误修正", tone: "amber", desc: "发现针对早期报道的更正声明" },
  CONFLICT: { label: "发现冲突反例", tone: "rose", desc: "发现与既有结论相悖的重要证据" },
  COUNTER_EVIDENCE: { label: "反向证伪材料", tone: "rose", desc: "主动证伪检索找到的反向证据" },
  FOLLOWUP: { label: "后续演进证据", tone: "blue", desc: "事件下一阶段的最新落地进展" },
};

// ============================================================================
// 4. 主动研究状态机、任务类型、模式、决策与信息缺口（Active Research）
// ============================================================================
export const RESEARCH_TASK_STATUS_META: Record<string, EnumMeta> = {
  PENDING: {
    label: "待调度执行",
    tone: "slate",
    desc: "已进入主动研究队列，等待后台调度器或人工触发执行",
  },
  QUEUED: {
    label: "队列等待中",
    tone: "slate",
    desc: "已排队等待研究工作线程认领",
  },
  RUNNING: {
    label: "正在检索核实",
    tone: "blue",
    desc: "正在执行有界搜索计划、网页抓取与 17 步证据核验流水线",
  },
  PAUSED: {
    label: "人工已暂停",
    tone: "amber",
    desc: "已在检查点安全暂停，暂停期间绝不发起任何新的外部请求",
  },
  RETRY_WAIT: {
    label: "退避等待重试",
    tone: "amber",
    desc: "因外部通道超时、限流或进程重启进入冷却等待，稍后自动恢复",
  },
  COMPLETED: {
    label: "研究已完成",
    tone: "emerald",
    desc: "已完成既定检索轮次并完成证据入账（是否产出实质新证据以核验结果为准）",
  },
  FAILED: {
    label: "执行异常中止",
    tone: "rose",
    desc: "外部搜索通道不可用、零可执行查询或达到最大重试上限",
  },
  CANCELLED: {
    label: "已手动取消",
    tone: "slate",
    desc: "已由用户主动终止，不再消耗预算额度",
  },
  BUDGET_EXHAUSTED: {
    label: "预算额度触顶",
    tone: "amber",
    desc: "任务累计消耗已达调用级预算上限，系统已自动熔断保护",
  },
};

export const RESEARCH_TASK_TYPE_META: Record<string, EnumMeta> = {
  PRIMARY_SOURCE: {
    label: "追溯一手原件",
    tone: "emerald",
    desc: "越过二手媒体编译，定向搜寻官网公报、原始法案、财报或论文 DOI",
  },
  GAP_FILL: {
    label: "补全证据缺口",
    tone: "indigo",
    desc: "针对事件档案中缺失的时间、主体回应或关键数据进行定向补证",
  },
  INDEPENDENT: {
    label: "寻找独立印证",
    tone: "blue",
    desc: "排除同源通稿转载，寻找独立第二信源交叉核实单源主张",
  },
  FOLLOWUP: {
    label: "追踪最新进展",
    tone: "blue",
    desc: "检索事件后续执行情况、落地反馈或最新阶段状态",
  },
  COUNTER_EVIDENCE: {
    label: "反向证伪检索",
    tone: "rose",
    desc: "专门检索反例、质疑声音、失败案例或相反统计口径，防止确认偏误",
  },
  TOPIC: {
    label: "专题持续深挖",
    tone: "violet",
    desc: "围绕长期关注的产业、技术或政策主题开展周期性主动扫描",
  },
  SOURCE_DISCOVERY: {
    label: "发掘权威信源",
    tone: "emerald",
    desc: "顺藤摸瓜发现尚未纳入信源库的高价值机构频道与订阅入口",
  },
  MANUAL: {
    label: "自由提问研究",
    tone: "violet",
    desc: "由用户直接提出研究问题，生成有界检索计划并输出可溯源证据报告",
  },
  WEAK_SIGNAL_VERIFY: {
    label: "弱信号求证",
    tone: "amber",
    desc: "针对早期弱信号假设同时搜集正向支撑与反向证伪证据",
  },
};

export const RESEARCH_MODE_META: Record<string, EnumMeta> = {
  QUICK: { label: "快速核查", tone: "slate", desc: "单轮轻量检索，低预算快速探明是否有公开一手材料" },
  STANDARD: { label: "标准深挖", tone: "blue", desc: "最多 3 轮递进检索与正文核验，兼顾深度与成本" },
  DEEP: { label: "深度溯源", tone: "indigo", desc: "多语种、多通道深度追踪一手原件与反向证据" },
  TRACKING: { label: "周期盯防", tone: "violet", desc: "由调度器按周期自动巡检新增进展" },
};

export const SEARCH_DECISION_META: Record<string, EnumMeta> = {
  ACCEPT: { label: "采纳抓取", tone: "emerald", desc: "相关性与信源质量达标，进入正文提取与证据核验链" },
  SKIP: { label: "暂存跳过", tone: "slate", desc: "已存在同源材料、超出本轮抓取配额或优先级较低" },
  REJECT: { label: "低相关剔除", tone: "rose", desc: "与研究目标无关、营销噪音或泛化站内热门页" },
  PENDING: { label: "待评估", tone: "slate", desc: "已记录搜索结果，尚未完成相关性筛选" },
};

export const RESEARCH_GAP_TYPE_META: Record<string, EnumMeta> = {
  MISSING_PRIMARY_SOURCE: { label: "缺少一手原件", tone: "amber", desc: "仅有媒体转述，尚未找到官方原始文件或公告" },
  MISSING_DATE: { label: "缺少准确发生时间", tone: "amber", desc: "原始事件的具体发生日期未载明或模糊" },
  MISSING_DETAIL: { label: "缺少关键事实细节", tone: "blue", desc: "核心条款、规模数字或技术参数尚未披露" },
  MISSING_DOCUMENT: { label: "缺少完整原始文件", tone: "indigo", desc: "提及了法案、报告或论文但缺少全文链接" },
  MISSING_INDEPENDENT_EVIDENCE: { label: "缺少独立第三方印证", tone: "indigo", desc: "目前仅有一方陈述，亟需独立信源交叉验证" },
  CONFLICTING_CLAIMS: { label: "多源口径存在冲突", tone: "rose", desc: "不同来源的数据或事实描述相互矛盾，需权威裁定" },
  UNCERTAIN_STATUS: { label: "当前阶段状态不明", tone: "amber", desc: "提案是否通过、协议是否生效等最新状态不明确" },
  MISSING_FOLLOWUP: { label: "缺少后续落地进展", tone: "blue", desc: "距上次进展已间隔较久，需排查后续执行结果" },
  MISSING_ACTOR_RESPONSE: { label: "缺少关键方正式回应", tone: "blue", desc: "受影响机构、监管方或交易对手尚未公开发声" },
  MISSING_IMPACT_EVIDENCE: { label: "缺少实际影响证据", tone: "slate", desc: "仅有潜在影响推测，尚无实测业务或市场影响数据" },
  COVERAGE_GAP: { label: "领域一手信源盲区", tone: "violet", desc: "该细分领域长期缺乏直接订阅的一手权威渠道" },
};

export const RESEARCH_GAP_STATUS_META: Record<string, EnumMeta> = {
  OPEN: { label: "待补证", tone: "amber", desc: "已识别出的证据缺口，等待启动主动检索" },
  SEARCHING: { label: "检索核实中", tone: "blue", desc: "关联研究任务正在搜寻对应证据" },
  PARTIALLY_RESOLVED: { label: "已部分补全", tone: "indigo", desc: "已补充部分旁证，但距离完全闭环仍差关键原件" },
  RESOLVED: { label: "已获证据闭环", tone: "emerald", desc: "已通过核实证据补齐该缺口并关联原文" },
  CONFLICT_REMAINS: { label: "核查后仍存争议", tone: "rose", desc: "已搜集多方材料但各方口径依然冲突，保留争议档案" },
  NOT_PUBLICLY_AVAILABLE: { label: "公开渠道暂未披露", tone: "slate", desc: "经多轮检索确认该信息目前尚未向公众公开" },
  ACCESS_RESTRICTED: { label: "原文受付费或权限限制", tone: "amber", desc: "已定位目标出处，但受限于付费墙、登录或反爬策略" },
  UNRESOLVABLE_WITHIN_BUDGET: { label: "预算上限内未果", tone: "slate", desc: "在当前任务设定的检索配额内未找到可靠证据" },
};

export const PIPELINE_STEP_META: Record<string, EnumMeta> = {
  DISCOVERED: { label: "记录检索命中", tone: "slate" },
  QUERY_LINKED: { label: "绑定查询溯源", tone: "slate" },
  PAGE_FETCHED: { label: "抓取原始网页", tone: "blue" },
  TEXT_EXTRACTED: { label: "提取洁净正文", tone: "blue" },
  PUBLISHED_AT: { label: "核验发布日期", tone: "indigo" },
  PUBLISHER: { label: "识别发布机构", tone: "indigo" },
  DEDUP_EXACT: { label: "精确指纹去重", tone: "slate" },
  IDENTITY: { label: "原始材料归并", tone: "indigo" },
  ANALYZED: { label: "基础语义分析", tone: "violet" },
  RELEVANCE: { label: "目标相关性核验", tone: "blue" },
  NEW_INFO: { label: "增量新信息判定", tone: "emerald" },
  CLAIMS: { label: "抽取事实主张", tone: "indigo" },
  EVIDENCE_LINKED: { label: "挂载原文引语证据", tone: "emerald" },
  GAP_UPDATED: { label: "更新缺口状态", tone: "emerald" },
  TIMELINE: { label: "写入事件时间线", tone: "emerald" },
  SUMMARY: { label: "刷新档案摘要", tone: "violet" },
  ALERT: { label: "评估重要提醒", tone: "amber" },
  IMPORTED: { label: "仅入库备查", tone: "slate", desc: "已导入文章库，但未构成有效新增证据" },
  OK: { label: "通过", tone: "emerald" },
  SKIP: { label: "跳过", tone: "slate" },
  SKIPPED: { label: "已跳过", tone: "slate" },
  FAILED: { label: "步骤失败", tone: "rose" },
};

// ============================================================================
// 5. 信源采集、端点健康、候选信源与搜索通道状态（Sources & Providers）
// ============================================================================
export const ENDPOINT_STATUS_META: Record<string, EnumMeta> = {
  OK: { label: "采集正常", tone: "emerald", desc: "最近一次抓取与条目解析均健康通过" },
  HEALTHY: { label: "健康稳定", tone: "emerald", desc: "端点连续稳定产出有效条目" },
  VERIFIED: { label: "已验证可用", tone: "emerald", desc: "连通性、响应格式与条目提取均已验证通过" },
  NOT_VERIFIED: { label: "尚未探测", tone: "slate", desc: "已登记入口，尚未执行首次连通性验证" },
  ADAPTER_NEEDED: { label: "需定制解析器", tone: "amber", desc: "非标准页面或接口结构，需配置专用采集适配器" },
  NEEDS_ADAPTER: { label: "需定制解析器", tone: "amber", desc: "需配置专用列表或接口适配器后方可稳定采集" },
  NETWORK_ERROR: { label: "网络连接异常", tone: "rose", desc: "DNS、TLS 握手、连接超时或目标站点不可达" },
  PARSE_ERROR: { label: "结构解析失败", tone: "rose", desc: "响应体格式变更或非合法 RSS/JSON/HTML 列表" },
  AUTH_ERROR: { label: "鉴权或订阅受限", tone: "rose", desc: "HTTP 401/403，需要 API 密钥、Cookie 或机构订阅权限" },
  RESTRICTED: { label: "站点访问受限", tone: "amber", desc: "触发反爬拦截、WAF 验证或区域访问限制" },
  ACCESS_RESTRICTED: { label: "站点访问受限", tone: "amber", desc: "目标站点存在反爬、付费墙或访问频率限制" },
  EMPTY: { label: "暂无近期条目", tone: "slate", desc: "接口连通正常，但当前列表未返回新条目" },
  DEGRADED: { label: "连续失败降级", tone: "amber", desc: "近期出现连续抓取失败，已自动拉长轮询间隔" },
  DISABLED: { label: "已手动停用", tone: "slate", desc: "用户已关闭该端点的定时采集" },
};

export const CANDIDATE_STATUS_META: Record<string, EnumMeta> = {
  DISCOVERED: { label: "新发现待探测", tone: "blue", desc: "从高价值文章引用或主动研究中捕获，待自动探测" },
  NEW: { label: "新登记待核", tone: "blue", desc: "新加入候选池，等待渠道与可采集性验证" },
  VERIFYING: { label: "渠道探测中", tone: "indigo", desc: "正在探测 RSS/Atom/API 及列表页连通性" },
  VERIFIED: { label: "探测通过待审", tone: "emerald", desc: "已确认具备可用采集入口并提取到真实样本条目" },
  APPROVED: { label: "已批准接入", tone: "emerald", desc: "人工审核通过，正在或已完成正式信源库写入" },
  ONBOARDED: { label: "已正式入库", tone: "emerald", desc: "已创建正式机构、频道与订阅端点，纳入常规采集" },
  REJECTED: { label: "已驳回剔除", tone: "slate", desc: "经人工审阅判定质量不符或无采集价值" },
  VERIFY_FAILED: { label: "连通探测未过", tone: "rose", desc: "主页或候选订阅地址不可达，未能识别有效内容流" },
  NEEDS_ADAPTER: { label: "需定制解析器", tone: "amber", desc: "信源有价值但无标准 Feed，需编写 HTML/API 适配器" },
  ADAPTER_NEEDED: { label: "需定制解析器", tone: "amber", desc: "信源有价值但无标准 Feed，需编写 HTML/API 适配器" },
  ACCESS_RESTRICTED: { label: "反爬或权限受限", tone: "amber", desc: "站点启用严格反爬或登录限制，无法直接自动抓取" },
  RESTRICTED: { label: "访问受限", tone: "amber", desc: "受站点访问策略限制" },
  DUPLICATE: { label: "与现有库重复", tone: "slate", desc: "域名或主体已在正式信源库中存在" },
};

export const PROVIDER_STATUS_META: Record<string, EnumMeta> = {
  OK: { label: "就绪可用", tone: "emerald", desc: "搜索通道健康，正常响应检索请求" },
  READY: { label: "就绪可用", tone: "emerald", desc: "搜索通道配置完备且可立即调用" },
  UNAVAILABLE: { label: "通道不可用", tone: "rose", desc: "缺少必要环境、服务未启动或网络阻断" },
  ERROR: { label: "调用异常", tone: "rose", desc: "最近一次检索请求返回错误或超时" },
  NO_CREDENTIALS: { label: "未配置密钥", tone: "slate", desc: "未配置 API Key，系统严格遵循零伪造原则不发请求" },
  COOLDOWN: { label: "限流冷却中", tone: "amber", desc: "触发频控或连续超时，正在自动退避冷却恢复" },
  DISABLED: { label: "已默认关闭", tone: "slate", desc: "因相关性不达标或用户设置已停用该搜索源" },
  UNKNOWN: { label: "尚未自检", tone: "slate", desc: "启动后尚未触发该通道的实际调用" },
};

export const COLLECTION_JOB_STATUS_META: Record<string, EnumMeta> = {
  RUNNING: { label: "采集中", tone: "blue" },
  SUCCESS: { label: "采集成功", tone: "emerald" },
  EMPTY: { label: "无新增条目", tone: "slate" },
  FAILED: { label: "采集失败", tone: "rose" },
  SKIPPED: { label: "条件跳过", tone: "slate" },
};

export const EXTRACTION_STATUS_META: Record<string, EnumMeta> = {
  PENDING: { label: "待提取正文", tone: "slate" },
  ok: { label: "全文已提取", tone: "emerald" },
  OK: { label: "全文已提取", tone: "emerald" },
  partial: { label: "仅摘要或残缺", tone: "amber" },
  PARTIAL: { label: "仅摘要或残缺", tone: "amber" },
  failed: { label: "正文提取失败", tone: "rose" },
  FAILED: { label: "正文提取失败", tone: "rose" },
  skipped: { label: "无需提取", tone: "slate" },
  SKIPPED: { label: "无需提取", tone: "slate" },
};

export const PROCESSING_STATUS_META: Record<string, EnumMeta> = {
  NEW: { label: "新入库待筛", tone: "slate" },
  PENDING: { label: "待 AI 分析", tone: "slate" },
  RUNNING: { label: "分析执行中", tone: "blue" },
  FILTERED: { label: "规则已过滤", tone: "slate" },
  ANALYZED: { label: "已完成分析", tone: "emerald" },
  DONE: { label: "已完成", tone: "emerald" },
  SKIPPED: { label: "低价值跳过", tone: "slate" },
  FAILED: { label: "分析失败", tone: "rose" },
};

export const BRIEF_AI_STATUS_META: Record<string, EnumMeta> = {
  AI_ENHANCED: { label: "AI 综述已生成", tone: "violet", desc: "基于入选一手事实生成的中文结构化综述" },
  AI: { label: "AI 撰写综述", tone: "violet", desc: "模型已生成结构化研究简报" },
  RULE_ONLY: { label: "纯规则结构化编排", tone: "slate", desc: "未使用生成式综述，仅展示客观结构化条目" },
  FAILED: { label: "综述生成失败", tone: "rose", desc: "AI 调用异常，已安全回退为结构化事实列表" },
};

// ============================================================================
// 6. v0.5 弱信号与机会发现生命周期（Weak Signal Lifecycle）
// ============================================================================
export const WEAK_SIGNAL_STATE_META: Record<string, EnumMeta> = {
  CANDIDATE: {
    label: "初现线索",
    tone: "slate",
    desc: "由跨源一手材料或新出现主体触发的早期微弱异常",
  },
  CLUE: {
    label: "初现线索",
    tone: "slate",
    desc: "由单一高价值一手材料或新出现主体触发的早期微弱异常",
  },
  NEEDS_VERIFICATION: {
    label: "待交叉求证",
    tone: "amber",
    desc: "已立项为弱信号假设，等待主动检索补充独立正反证据",
  },
  PENDING_VERIFICATION: {
    label: "待交叉求证",
    tone: "amber",
    desc: "已立项为弱信号假设，等待主动检索补充独立正反证据",
  },
  OBSERVING: {
    label: "持续观察中",
    tone: "blue",
    desc: "已有初步一手证据支撑，纳入周期监测观察变化斜率",
  },
  STRENGTHENING: {
    label: "信号持续增强",
    tone: "indigo",
    desc: "独立信源密度、关键主体投入或配套政策正在加速汇聚",
  },
  TREND_CANDIDATE: {
    label: "成型趋势候选",
    tone: "emerald",
    desc: "经多源核实且跨越单点偶发，具备演变为结构性趋势的强证据链",
  },
  WEAKENING: {
    label: "动能趋于衰减",
    tone: "slate",
    desc: "后续长期缺乏新增独立证据或跟进主体，信号强度回落",
  },
  FALSIFIED: {
    label: "已被反例证伪",
    tone: "rose",
    desc: "关键前提被反驳证据、技术失败或政策转向明确推翻（保留复盘价值）",
  },
  ARCHIVED: {
    label: "已归档封存",
    tone: "slate",
    desc: "观察窗口结束或已转化为常规成熟赛道，移入历史信号库",
  },
  INSUFFICIENT_DATA: {
    label: "样本尚不足",
    tone: "amber",
    desc: "公开可验证证据过少，暂不具备趋势强弱判定条件",
  },
};

export const WEAK_SIGNAL_KIND_META: Record<string, EnumMeta> = {
  EARLY_TECH_SHIFT: { label: "技术路线拐点", tone: "blue" },
  NEW_ENTITY_TERM: { label: "新实体/术语浮现", tone: "blue" },
  REGULATORY_PRECURSOR: { label: "监管风向先兆", tone: "indigo" },
  POLICY_STD_CLUSTER: { label: "政策与标准聚集", tone: "indigo" },
  CROSS_INST_ADOPTION: { label: "跨机构协同采纳", tone: "emerald" },
  SUPPLY_CHAIN_ANOMALY: { label: "供应链与产能异动", tone: "amber" },
  METRIC_COST_SHIFT: { label: "成本/性能拐点", tone: "emerald" },
  CAPITAL_CONCENTRATION: { label: "早期资本与人才聚集", tone: "emerald" },
  UNMET_DEMAND_GAP: { label: "结构性需求空白", tone: "violet" },
  CROSS_DOMAIN_CONVERGENCE: { label: "跨学科融合苗头", tone: "indigo" },
  COVERAGE_BLINDSPOT: { label: "高价值低关注盲区", tone: "amber" },
};

// ============================================================================
// 7. 信息价值层级、来源等级、内容类型与领域判定（Quality & Taxonomy）
// ============================================================================
export const VALUE_TIER_META: Record<string, EnumMeta> = {
  S: {
    label: "S · 全局重大变化",
    tone: "rose",
    desc: "可能重塑宏观政策、核心技术路线、产业格局或国际秩序的重大变化",
  },
  A: {
    label: "A · 高价值情报",
    tone: "emerald",
    desc: "具备明确新增事实、一手证据或跨领域研究价值，值得优先精读",
  },
  B: {
    label: "B · 专业领域价值",
    tone: "blue",
    desc: "对特定垂直行业或专题研究有扎实参考价值，不必进入全局头条",
  },
  C: {
    label: "C · 常规例行更新",
    tone: "slate",
    desc: "例行统计公报、常规版本维护、一般论文或常规业务通告",
  },
  D: {
    label: "D · 低信息密度",
    tone: "slate",
    desc: "重复转载、公关软文、活动预告或缺乏实质事实的噪音",
  },
  U: {
    label: "U · 尚待核定",
    tone: "amber",
    desc: "尚未完成深度分析或缺少判定所需正文证据",
  },
};

export const SOURCE_TIER_META: Record<string, EnumMeta> = {
  L1: {
    label: "L1 · 官方一手原件",
    tone: "emerald",
    desc: "政府监管机构、央行、国际组织、当事企业官网公告或原始论文库（距事实最近）",
  },
  L2: {
    label: "L2 · 权威专业机构",
    tone: "indigo",
    desc: "顶级学术期刊、国家级科研院所、核心行业标准组织与头部智库",
  },
  L3: {
    label: "L3 · 严肃深度媒体",
    tone: "blue",
    desc: "具备独立调查采编能力的国际财经科技媒体与行业权威出版物",
  },
  L4: {
    label: "L4 · 行业聚合资讯",
    tone: "slate",
    desc: "行业门户、技术社区精选与二次编译整理渠道",
  },
  L5: {
    label: "L5 · 外部宽泛线索",
    tone: "slate",
    desc: "社交媒体、个人专栏或未经验证的开放网页线索",
  },
};

export const CONTENT_KIND_META: Record<string, EnumMeta> = {
  MAJOR_EVENT: { label: "重大事件与转折", tone: "rose" },
  POLICY: { label: "政策与监管法规", tone: "indigo" },
  ECON_DATA: { label: "宏观与统计数据", tone: "blue" },
  SCIENCE: { label: "科学发现与突破", tone: "violet" },
  TECH_RELEASE: { label: "技术与产品发布", tone: "emerald" },
  BUSINESS: { label: "企业与产业动态", tone: "blue" },
  PAPER: { label: "学术研究论文", tone: "violet" },
  DATASET: { label: "开源数据集与基准", tone: "indigo" },
  ROUTINE: { label: "例行公报通知", tone: "slate" },
  EVENT_PROMO: { label: "会议与活动预告", tone: "slate" },
  MARKETING: { label: "营销与品牌公关", tone: "slate" },
  OTHER: { label: "其他综合内容", tone: "slate" },
};

export const DOMAIN_METHOD_META: Record<string, EnumMeta> = {
  content: { label: "正文语义判定", tone: "emerald", desc: "依据标题与正文核心概念直接判定所属领域" },
  "rule+ai": { label: "规则与模型联合核定", tone: "indigo", desc: "规则初筛后经模型复核确认" },
  rule: { label: "规则特征判定", tone: "blue", desc: "依据确定性领域词典与分类规则判定" },
  publisher: { label: "按发布机构归属", tone: "slate", desc: "继承自垂直领域发布机构的主营学科属性" },
  channel: { label: "按频道栏目归属", tone: "slate", desc: "继承自特定专业频道的栏目分类" },
  inherited: { label: "渠道继承（低置信）", tone: "amber", desc: "正文缺少明确领域信号，暂从渠道继承，置信度较低" },
  unknown: { label: "领域待识别", tone: "slate", desc: "暂未识别出明确垂直领域" },
};

export const LANGUAGE_LABEL: Record<string, string> = {
  zh: "中文",
  "zh-cn": "简体中文",
  "zh-tw": "繁体中文",
  en: "英文",
  ja: "日文",
  de: "德文",
  fr: "法文",
  es: "西班牙文",
  ko: "韩文",
  ru: "俄文",
  pt: "葡萄牙文",
  it: "意大利文",
  ar: "阿拉伯文",
  nl: "荷兰文",
  el: "希腊文",
  UNKNOWN: "语种未识别",
};

export const CHANNEL_KIND_LABEL: Record<string, string> = {
  rss: "RSS 订阅流",
  RSS: "RSS 订阅流",
  atom: "Atom 订阅流",
  ATOM: "Atom 订阅流",
  api: "结构化 API",
  API: "结构化 API",
  listing: "网页列表页",
  html: "网页列表页",
  WEB: "网页频道",
  homepage: "机构主页",
  PAPER: "论文检索源",
  DATA: "数据接口源",
};

export const DISCOVERY_METHOD_META: Record<string, EnumMeta> = {
  SUBSCRIPTION: { label: "常驻订阅采集", tone: "slate" },
  EVENT_SEARCH: { label: "事件主动检索", tone: "indigo" },
  GAP_SEARCH: { label: "缺口定向补证", tone: "blue" },
  TOPIC_SEARCH: { label: "专题巡检发现", tone: "violet" },
  MANUAL_SEARCH: { label: "自由研究导入", tone: "violet" },
  MANUAL: { label: "手动录入", tone: "slate" },
};

export const USAGE_KIND_LABEL: Record<string, string> = {
  SEARCH: "外部搜索请求",
  FETCH: "原始页面抓取",
  AI: "模型推理分析",
  PLAN: "检索计划生成",
  JUDGE: "证据核验判定",
  CLUSTER: "事件聚类匹配",
  EMBEDDING: "语义向量编码",
  REPORT: "研究报告编撰",
  BRIEF: "每日情报综述",
};

// ============================================================================
// 7.1 v0.6 信息源注册中心（Source Registry · 六层身份 / 治理状态 / 导入 / 复核）
// 键名与 06_SOURCE_REGISTRY_SCHEMA.json 及 api_contract_v06.md 的枚举原值完全一致。
// ============================================================================
export const SOURCE_REGISTRY_STATUS_META: Record<string, EnumMeta> = {
  candidate: { label: "候选待探测", tone: "slate", desc: "已登记但尚未执行程序化探测" },
  probed: { label: "已探测待核", tone: "blue", desc: "完成一次探测，等待人工或规则确认" },
  verified: { label: "已核验可用", tone: "emerald", desc: "探测通过且样本可解析，可纳入采集" },
  active: { label: "正式启用", tone: "emerald", desc: "已纳入常规采集调度" },
  degraded: { label: "降级运行", tone: "amber", desc: "近期连续失败，已自动拉长轮询间隔" },
  suspended: { label: "人工暂停", tone: "amber", desc: "因治理原因暂停采集，保留历史记录" },
  dead: { label: "失效不可达", tone: "rose", desc: "连续失败超过阈值或站点已下线" },
  likely_dead: { label: "疑似失效", tone: "rose", desc: "探测显示疑似下线，待确认后转失效" },
  retired: { label: "已归档退役", tone: "slate", desc: "保留历史证据，不再参与采集" },
};

/** 运行健康状态（后端 health_payload 的 state：熔断 / 退避 / 连续失败 / 四态） */
export const HEALTH_STATE_META: Record<string, EnumMeta> = {
  healthy: { label: "健康", tone: "emerald", desc: "近期探测均成功且无漂移" },
  backoff: { label: "退避中", tone: "amber", desc: "失败后处于指数退避窗口" },
  failing: { label: "连续失败", tone: "amber", desc: "存在连续失败计数但尚未熔断" },
  breaker_open: { label: "熔断打开", tone: "rose", desc: "连续失败触发熔断，暂停自动采集" },
  degraded: { label: "降级", tone: "amber", desc: "近期出现连续失败，退避中" },
  suspended: { label: "暂停", tone: "amber", desc: "已人工暂停采集" },
  dead: { label: "失效", tone: "rose", desc: "长期不可达或解析失败" },
  retired: { label: "已退役", tone: "slate", desc: "不再参与采集" },
  probing: { label: "探测中", tone: "blue", desc: "正在执行探测任务" },
};

export const ENDPOINT_KIND_META: Record<string, EnumMeta> = {
  rss: { label: "RSS 订阅", tone: "emerald" },
  atom: { label: "Atom 订阅", tone: "emerald" },
  json_api: { label: "JSON 接口", tone: "blue" },
  xml_api: { label: "XML 接口", tone: "blue" },
  open_data: { label: "开放数据", tone: "indigo" },
  html_list: { label: "网页列表", tone: "amber", desc: "需 HTML 列表适配器方可稳定采集" },
  html_detail: { label: "网页详情", tone: "amber", desc: "单篇详情页，需正文提取适配器" },
  pdf_doc: { label: "PDF 文档", tone: "amber" },
  sitemap: { label: "站点地图", tone: "blue" },
  js_render: { label: "需浏览器渲染", tone: "amber", desc: "必须在 JS 渲染后取数" },
  calendar: { label: "发布日历", tone: "slate" },
  email: { label: "邮件订阅", tone: "slate" },
  manual_only: { label: "仅人工查阅", tone: "slate", desc: "法务或技术限制下只能人工浏览" },
};

export const ACCESS_MODE_META: Record<string, EnumMeta> = {
  open: { label: "公开免费", tone: "emerald" },
  free_key: { label: "免费密钥", tone: "blue", desc: "需注册免费 API Key" },
  institutional: { label: "机构订阅", tone: "amber", desc: "需机构授权或付费订阅凭证" },
  manual: { label: "仅人工访问", tone: "amber" },
  blocked: { label: "访问受阻", tone: "rose", desc: "robots 禁止、付费墙或登录限制" },
  unknown: { label: "权限未确认", tone: "slate" },
};

export const DOMAIN_CATEGORY_META: Record<string, EnumMeta> = {
  ai_compute: { label: "AI 与算力", tone: "violet" },
  research: { label: "学术研究", tone: "indigo" },
  macro_econ: { label: "宏观经济", tone: "blue" },
  gov_policy: { label: "政府政策", tone: "emerald" },
  listed_filings: { label: "上市公司披露", tone: "blue" },
  jobs_demand: { label: "招聘与需求", tone: "amber" },
  engineering: { label: "工程技术", tone: "indigo" },
  energy_env: { label: "能源与环境", tone: "emerald" },
  social_pop: { label: "社会舆情", tone: "amber" },
  health: { label: "医疗健康", tone: "rose" },
  other: { label: "其他领域", tone: "slate" },
};

export const OBSERVED_FORMAT_META: Record<string, EnumMeta> = {
  rss: { label: "RSS", tone: "emerald" },
  atom: { label: "Atom", tone: "emerald" },
  rdf: { label: "RDF", tone: "blue" },
  xml_other: { label: "其他 XML", tone: "blue" },
  json: { label: "JSON", tone: "blue" },
  html: { label: "HTML 网页", tone: "amber" },
  pdf: { label: "PDF", tone: "amber" },
  csv: { label: "CSV", tone: "indigo" },
  text: { label: "纯文本", tone: "slate" },
  binary: { label: "二进制流", tone: "rose" },
  empty: { label: "响应为空", tone: "rose", desc: "连通但响应体无内容" },
  unknown: { label: "格式未识别", tone: "slate" },
  not_probed: { label: "尚未探测", tone: "slate" },
};

export const QUALITY_TIER_META: Record<string, EnumMeta> = {
  A: { label: "A 级首选", tone: "emerald", desc: "首批必采、证据链最完整" },
  B: { label: "B 级良好", tone: "blue", desc: "稳定可用，质量良好" },
  C: { label: "C 级可用", tone: "amber", desc: "可用但需适配器或存在字段缺失" },
  D: { label: "D 级勉强", tone: "rose", desc: "仅作补充，失败率高" },
  E: { label: "E 级不推荐", tone: "rose", desc: "不建议纳入自动采集" },
};

export const PUBLISHER_ROLE_META: Record<string, EnumMeta> = {
  primary: { label: "一手发布", tone: "emerald", desc: "原始信息发布主体" },
  index: { label: "索引收录", tone: "indigo", desc: "仅索引他人一手内容" },
  aggregator: { label: "聚合转载", tone: "amber", desc: "聚合多方内容，非一手发布" },
  mirror: { label: "镜像站点", tone: "slate" },
  syndication: { label: "联合供稿", tone: "amber", desc: "同一稿件多站分发，独立性需归并" },
  republisher: { label: "二次发布", tone: "amber" },
  manual: { label: "人工维护", tone: "slate" },
};

export const GROUP_REASON_META: Record<string, EnumMeta> = {
  single: { label: "独立信源", tone: "slate" },
  same_org_multi_channel: { label: "同机构多渠道", tone: "blue" },
  same_research_multiple_indexes: { label: "同研究多索引", tone: "indigo" },
  mirror_site: { label: "镜像站点", tone: "slate" },
  syndication: { label: "联合供稿", tone: "amber" },
  translation: { label: "译文版本", tone: "amber" },
  parent_subsidiary: { label: "母子公司", tone: "amber" },
  html_and_pdf_same_notice: { label: "同公告两格式", tone: "slate" },
  code_repo_and_project_site: { label: "代码仓库与官网", tone: "slate" },
};

export const ROBOTS_STATUS_META: Record<string, EnumMeta> = {
  allowed: { label: "robots 允许", tone: "emerald" },
  disallowed: { label: "robots 禁止", tone: "rose" },
  unavailable: { label: "robots 不可读", tone: "amber" },
  unknown: { label: "robots 未确认", tone: "slate" },
  "not-applicable": { label: "不适用", tone: "slate" },
};

export const LICENSE_META: Record<string, EnumMeta> = {
  open_license: { label: "开放许可", tone: "emerald" },
  public_domain: { label: "公有领域", tone: "emerald" },
  gov_open_data: { label: "政府开放数据", tone: "emerald" },
  all_rights_reserved_metadata_only: { label: "仅元数据可用", tone: "amber" },
  requires_agreement: { label: "需授权协议", tone: "amber" },
  unknown: { label: "许可未确认", tone: "slate" },
};

export const ADAPTER_NAME_META: Record<string, EnumMeta> = {
  feed_default: { label: "标准订阅适配器", tone: "emerald" },
  json_generic: { label: "通用 JSON 适配器", tone: "blue" },
  sitemap_default: { label: "站点地图适配器", tone: "blue" },
  html_trafilatura: { label: "网页正文提取（Trafilatura）", tone: "amber" },
  html_readability: { label: "网页正文提取（Readability）", tone: "amber" },
  html_selector: { label: "HTML 选择器适配器", tone: "amber" },
  pdf_pymupdf: { label: "PDF 文本提取", tone: "amber" },
  playwright_render: { label: "浏览器渲染适配器", tone: "amber" },
  manual: { label: "人工处理", tone: "slate" },
};

export const DEGRADATION_PATH_META: Record<string, EnumMeta> = {
  feed_to_sitemap: { label: "订阅降级为站点地图", tone: "blue" },
  html_to_selector: { label: "正文提取降级为选择器", tone: "amber" },
  api_to_html: { label: "接口降级为网页", tone: "amber" },
  js_to_api: { label: "渲染降级为接口", tone: "blue" },
  none: { label: "无降级路径", tone: "slate" },
};

export const POLL_INTERVAL_META: Record<string, EnumMeta> = {
  "5m": { label: "每 5 分钟", tone: "amber" },
  "15m": { label: "每 15 分钟", tone: "blue" },
  "1h": { label: "每小时", tone: "blue" },
  "6h": { label: "每 6 小时", tone: "slate" },
  "12h": { label: "每 12 小时", tone: "slate" },
  "24h": { label: "每日", tone: "slate" },
  "48h": { label: "每两日", tone: "slate" },
  weekly: { label: "每周", tone: "slate" },
  on_release_calendar: { label: "按发布日历", tone: "indigo" },
};

/** 导入校验 / 复核队列共用的问题码字典（键与后端 registry/import_service 的 `_issue` 码一致） */
export const SOURCE_ISSUE_CODE_META: Record<string, EnumMeta> = {
  MISSING_REQUIRED_FIELD: { label: "必填字段缺失", tone: "rose" },
  MISSING_FIELD: { label: "必填字段缺失", tone: "rose" },
  INVALID_URL: { label: "地址不可用", tone: "rose" },
  INVALID_ENUM_VALUE: { label: "枚举取值非法", tone: "rose" },
  DUPLICATE_ENDPOINT: { label: "入口地址重复", tone: "amber" },
  DUPLICATE_NAME: { label: "名称疑似重复", tone: "amber" },
  IDENTITY_CONFLICT: { label: "身份字段冲突", tone: "amber" },
  GROUP_REASON_MISSING: { label: "分组理由缺失", tone: "amber" },
  NO_EVIDENCE: { label: "缺少可点击证据", tone: "rose" },
  EVIDENCE_FORMAT: { label: "证据链接格式可疑", tone: "amber" },
  QUALITY_TOO_LOW: { label: "质量分低于门槛", tone: "amber" },
  ROBOTS_DISALLOWED: { label: "robots 不允许抓取", tone: "rose" },
  UNPARSABLE_FORMAT: { label: "响应格式无法解析", tone: "rose" },
  SCHEMA_VERSION_MISMATCH: { label: "模式版本不匹配", tone: "rose" },
  SCHEMA: { label: "记录结构不合规", tone: "rose" },
  SCHEMA_UNAVAILABLE: { label: "模式文件不可用", tone: "amber" },
  PUBLISHER_MISSING: { label: "发布主体缺失", tone: "rose" },
  ORG_MANY_PUBLISHERS: { label: "机构下发布主体过多", tone: "amber" },
  KIND_UNVERIFIED: { label: "入口类型未验证", tone: "amber" },
  LTS_OVERCLAIM: { label: "长期稳定性越权声明", tone: "amber" },
  MANUAL_ACCESS_MODE: { label: "仅人工访问方式", tone: "slate" },
  STATUS_NO_METHOD: { label: "状态缺少验证方法", tone: "amber" },
  STATUS_UNSUPPORTED: { label: "治理状态不受支持", tone: "rose" },
  MANUAL_STATUS_OVERRIDE: { label: "人工越权状态迁移", tone: "amber" },
  INDEPENDENCE_CUSTOM: { label: "独立性键人工归并", tone: "slate" },
  URL_SCHEME: { label: "链接协议不合规", tone: "rose" },
  URL_SPACE: { label: "链接含空格", tone: "rose" },
  URL_HOST: { label: "链接主机可疑", tone: "amber" },
  URL_IP_LITERAL: { label: "链接使用 IP 地址", tone: "amber" },
  MISSING_INDEPENDENCE_KEY: { label: "独立性键缺失", tone: "amber" },
  REVIEW_OVERDUE: { label: "复核超期", tone: "amber" },
};

export const ISSUE_SEVERITY_META: Record<string, EnumMeta> = {
  error: { label: "错误", tone: "rose", desc: "必须修正后才允许提交" },
  warning: { label: "警告", tone: "amber", desc: "可提交，但需人工确认" },
  info: { label: "提示", tone: "slate", desc: "仅供了解，不阻断提交" },
};

export const DRIFT_KIND_META: Record<string, EnumMeta> = {
  item_count_collapse: { label: "条目数骤降", tone: "rose" },
  item_count_drop: { label: "条目数下降", tone: "amber" },
  format_change: { label: "响应格式变化", tone: "amber" },
  selector_changed: { label: "页面结构疑似改变", tone: "amber" },
  schema_change: { label: "字段结构变化", tone: "amber" },
  date_field_lost: { label: "日期字段丢失", tone: "amber" },
  body_length_shift: { label: "正文字数突变", tone: "amber" },
  http_streak: { label: "连续 HTTP 异常", tone: "rose" },
};

export const REVIEW_DECISION_META: Record<string, EnumMeta> = {
  valid: { label: "有效", tone: "emerald", desc: "确认该信源与证据成立" },
  invalid: { label: "无效", tone: "rose", desc: "判定该问题成立，需整改或剔除" },
  needs_more: { label: "需补充证据", tone: "amber", desc: "暂不裁决，要求补齐材料后再复核" },
};

/** 复核项流转状态（刻意不并入全局兜底表：`open` 与 access_mode 的同名键语义不同） */
export const REVIEW_ITEM_STATE_META: Record<string, EnumMeta> = {
  open: { label: "待处理", tone: "amber" },
  pending: { label: "待处理", tone: "amber" },
  in_progress: { label: "复核中", tone: "blue" },
  resolved: { label: "已裁决", tone: "emerald" },
  rejected: { label: "已驳回", tone: "rose" },
  dismissed: { label: "已忽略", tone: "slate" },
  closed: { label: "已关闭", tone: "slate" },
};

export const TRANSITION_ACTOR_META: Record<string, EnumMeta> = {
  probe: { label: "探测程序", tone: "blue" },
  user: { label: "人工操作", tone: "indigo" },
  scheduler: { label: "调度器", tone: "slate" },
  system: { label: "系统规则", tone: "slate" },
};

export const IMPORT_BATCH_STATUS_META: Record<string, EnumMeta> = {
  dry_run: { label: "已校验待提交", tone: "blue" },
  validated: { label: "校验完成", tone: "blue" },
  committed: { label: "已提交入库", tone: "emerald" },
  failed: { label: "批次失败", tone: "rose" },
  discarded: { label: "已放弃", tone: "slate" },
};

export const IMPORT_ROW_ACTION_META: Record<string, EnumMeta> = {
  create: { label: "新增", tone: "emerald" },
  update: { label: "更新", tone: "blue" },
  skip: { label: "跳过", tone: "slate" },
};

/** 既有 /publishers 接口的机构类型（v0.6 顺手补齐英文泄漏用） */
export const PUBLISHER_TYPE_META: Record<string, EnumMeta> = {
  official: { label: "官方机构", tone: "emerald" },
  media: { label: "媒体", tone: "blue" },
  research: { label: "研究机构", tone: "indigo" },
  academic: { label: "学术机构", tone: "indigo" },
  company: { label: "企业", tone: "slate" },
  government: { label: "政府部门", tone: "emerald" },
  ngo: { label: "非营利组织", tone: "slate" },
  individual: { label: "个人", tone: "slate" },
  unknown: { label: "类型未标注", tone: "slate" },
};

/** 既有 /channels 接口的内容类型（v0.6 顺手补齐英文泄漏用） */
export const CHANNEL_CONTENT_TYPE_META: Record<string, EnumMeta> = {
  blog: { label: "博客 / 专栏", tone: "slate" },
  research: { label: "研究报告", tone: "indigo" },
  news: { label: "新闻资讯", tone: "blue" },
  press_release: { label: "新闻稿", tone: "blue" },
  filing: { label: "监管披露", tone: "emerald" },
  dataset: { label: "数据集", tone: "indigo" },
  paper: { label: "学术论文", tone: "indigo" },
  podcast: { label: "播客", tone: "slate" },
  video: { label: "视频", tone: "slate" },
  newsletter: { label: "邮件通讯", tone: "slate" },
  other: { label: "其他内容", tone: "slate" },
};

/** ISO 3166-1 两字国家/地区代码 → 中文（覆盖常见来源国，未知回退原码 + 中文说明） */
export const COUNTRY_LABEL: Record<string, string> = {
  CN: "中国",
  US: "美国",
  GB: "英国",
  JP: "日本",
  KR: "韩国",
  DE: "德国",
  FR: "法国",
  IT: "意大利",
  ES: "西班牙",
  NL: "荷兰",
  CH: "瑞士",
  SE: "瑞典",
  NO: "挪威",
  DK: "丹麦",
  FI: "芬兰",
  CA: "加拿大",
  AU: "澳大利亚",
  NZ: "新西兰",
  IN: "印度",
  SG: "新加坡",
  HK: "中国香港",
  TW: "中国台湾",
  BR: "巴西",
  MX: "墨西哥",
  RU: "俄罗斯",
  ZA: "南非",
  AE: "阿联酋",
  SA: "沙特阿拉伯",
  IL: "以色列",
  TR: "土耳其",
  EU: "欧盟",
  GLOBAL: "全球",
};

// ============================================================================
// 8. 扁平字典导出（便于快速键值读取及向后兼容）
// ============================================================================
function toLabelRecord(dict: Record<string, EnumMeta>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(dict)) {
    out[k] = v.label;
  }
  return out;
}

function toDescRecord(dict: Record<string, EnumMeta>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(dict)) {
    if (v.desc) out[k] = v.desc;
  }
  return out;
}

export const EVENT_STATUS_LABEL = toLabelRecord(EVENT_STATUS_META);
export const EVENT_TYPE_LABEL = toLabelRecord(EVENT_TYPE_META);
export const TIME_STATE_LABEL = toLabelRecord(TIME_STATE_META);
export const TIME_STATE_DESC = toDescRecord(TIME_STATE_META);
export const TIME_PRECISION_LABEL = toLabelRecord(TIME_PRECISION_META);
export const CLAIM_STATUS_LABEL = toLabelRecord(CLAIM_STATUS_META);
export const EVIDENCE_CLASS_LABEL = toLabelRecord(EVIDENCE_CLASS_META);
export const QUOTE_MATCH_KIND_LABEL = toLabelRecord(QUOTE_MATCH_KIND_META);
export const RESEARCH_TASK_STATUS_LABEL = toLabelRecord(RESEARCH_TASK_STATUS_META);
export const RESEARCH_TASK_TYPE_LABEL = toLabelRecord(RESEARCH_TASK_TYPE_META);
export const RESEARCH_MODE_LABEL = toLabelRecord(RESEARCH_MODE_META);
export const SEARCH_DECISION_LABEL = toLabelRecord(SEARCH_DECISION_META);
export const RESEARCH_GAP_TYPE_LABEL = toLabelRecord(RESEARCH_GAP_TYPE_META);
export const RESEARCH_GAP_STATUS_LABEL = toLabelRecord(RESEARCH_GAP_STATUS_META);
export const ENDPOINT_STATUS_LABEL = toLabelRecord(ENDPOINT_STATUS_META);
export const CANDIDATE_STATUS_LABEL = toLabelRecord(CANDIDATE_STATUS_META);
export const PROVIDER_STATUS_LABEL = toLabelRecord(PROVIDER_STATUS_META);
export const WEAK_SIGNAL_STATE_LABEL = toLabelRecord(WEAK_SIGNAL_STATE_META);
export const VALUE_TIER_LABEL = toLabelRecord(VALUE_TIER_META);
export const VALUE_TIER_DESC = toDescRecord(VALUE_TIER_META);
export const CONTENT_KIND_LABEL = toLabelRecord(CONTENT_KIND_META);
export const DOMAIN_METHOD_LABEL = toLabelRecord(DOMAIN_METHOD_META);

// ============================================================================
// 9. 零裸露枚举查询器（Safe Lookup Helpers — Never Leak Raw SNAKE_CASE）
// ============================================================================

/**
 * 全局汇总兜底表：当某个字段跨越多个子表（如通用 status）时也能精准命中中文语义
 */
const GLOBAL_FALLBACK_META: Record<string, EnumMeta> = {
  ...EXTRACTION_STATUS_META,
  ...PROCESSING_STATUS_META,
  ...COLLECTION_JOB_STATUS_META,
  ...PROVIDER_STATUS_META,
  ...CANDIDATE_STATUS_META,
  ...ENDPOINT_STATUS_META,
  ...PIPELINE_STEP_META,
  ...RESEARCH_GAP_STATUS_META,
  ...RESEARCH_GAP_TYPE_META,
  ...SEARCH_DECISION_META,
  ...RESEARCH_MODE_META,
  ...RESEARCH_TASK_TYPE_META,
  ...RESEARCH_TASK_STATUS_META,
  ...DISCOVERY_TYPE_META,
  ...QUOTE_MATCH_KIND_META,
  ...EVIDENCE_CLASS_META,
  ...CLAIM_KIND_META,
  ...CLAIM_STATUS_META,
  ...TIME_PRECISION_META,
  ...TIME_STATE_META,
  ...EVENT_CONTRIBUTION_META,
  ...EVENT_RELATION_TYPE_META,
  ...EVENT_REVIEW_STATUS_META,
  ...EVENT_TYPE_META,
  ...EVENT_STATUS_META,
  ...WEAK_SIGNAL_KIND_META,
  ...WEAK_SIGNAL_STATE_META,
  ...EPISTEMIC_TIER_META,
  ...SOURCE_REGISTRY_STATUS_META,
  ...HEALTH_STATE_META,
  ...ENDPOINT_KIND_META,
  ...ACCESS_MODE_META,
  ...DOMAIN_CATEGORY_META,
  ...OBSERVED_FORMAT_META,
  ...PUBLISHER_ROLE_META,
  ...GROUP_REASON_META,
  ...SOURCE_ISSUE_CODE_META,
  ...ISSUE_SEVERITY_META,
  ...DRIFT_KIND_META,
  ...REVIEW_DECISION_META,
  ...TRANSITION_ACTOR_META,
  ...IMPORT_BATCH_STATUS_META,
  ...IMPORT_ROW_ACTION_META,
  ...PUBLISHER_TYPE_META,
};

/**
 * 判断一段字符串是否像后端未翻译的裸大写枚举（如 `MISSING_PRIMARY_SOURCE`）
 */
export function isRawEnumString(value: string): boolean {
  return /^[A-Z][A-Z0-9_]{1,48}$/.test(value.trim());
}

/**
 * 从指定字典获取完整的中文标签与语义色调，大小写容错，绝不原样吐出裸露英文大写枚举。
 */
export function getEnumMeta(
  dict: Record<string, EnumMeta>,
  raw?: string | null,
  fallbackLabel = "其他状态",
): EnumMeta {
  if (!raw || !raw.trim()) {
    return { label: fallbackLabel, tone: "slate" };
  }
  const trimmed = raw.trim();
  const hit =
    dict[trimmed] ??
    dict[trimmed.toUpperCase()] ??
    dict[trimmed.toLowerCase()] ??
    GLOBAL_FALLBACK_META[trimmed] ??
    GLOBAL_FALLBACK_META[trimmed.toUpperCase()];

  if (hit) return hit;

  // 若已是中文或包含中文字符（如后端直接下发的 status_label），直接安全采用
  if (/[\u4e00-\u9fff]/.test(trimmed)) {
    return { label: trimmed, tone: "slate" };
  }

  // 若仍是未知英文大写枚举，绝不直接展示 SCREAMING_SNAKE_CASE，回退为中文兜底并在 desc 中保留原码供诊断
  if (isRawEnumString(trimmed)) {
    return {
      label: fallbackLabel,
      tone: "slate",
      desc: `系统状态码：${trimmed}`,
    };
  }

  return { label: trimmed, tone: "slate" };
}

export function getEnumLabel(
  dict: Record<string, EnumMeta>,
  raw?: string | null,
  preferredZh?: string | null,
  fallbackLabel = "未标注",
): string {
  if (preferredZh && preferredZh.trim() && !isRawEnumString(preferredZh)) {
    return preferredZh.trim();
  }
  return getEnumMeta(dict, raw, fallbackLabel).label;
}

export function getEnumTone(
  dict: Record<string, EnumMeta>,
  raw?: string | null,
): SemanticTone {
  return getEnumMeta(dict, raw).tone;
}

// ---- 常用领域的语义快捷函数
export const eventStatusMeta = (v?: string | null) =>
  getEnumMeta(EVENT_STATUS_META, v, "演进中");

export const eventTypeMeta = (v?: string | null) =>
  getEnumMeta(EVENT_TYPE_META, v, "综合动态");

export const timeStateMeta = (v?: string | null) =>
  getEnumMeta(TIME_STATE_META, v, "时间待核");

export const timePrecisionMeta = (v?: string | null) =>
  getEnumMeta(TIME_PRECISION_META, v, "日期未载明");

export const claimStatusMeta = (v?: string | null) =>
  getEnumMeta(CLAIM_STATUS_META, v, "单源陈述");

export const evidenceClassMeta = (v?: string | null) =>
  getEnumMeta(EVIDENCE_CLASS_META, v, "参考材料");

export const quoteMatchMeta = (v?: string | null) =>
  getEnumMeta(QUOTE_MATCH_KIND_META, v, "概述未核实");

export const researchTaskStatusMeta = (v?: string | null) =>
  getEnumMeta(RESEARCH_TASK_STATUS_META, v, "待处理");

export const researchTaskTypeMeta = (v?: string | null) =>
  getEnumMeta(RESEARCH_TASK_TYPE_META, v, "专项研究");

export const researchModeMeta = (v?: string | null) =>
  getEnumMeta(RESEARCH_MODE_META, v, "标准深挖");

export const searchDecisionMeta = (v?: string | null) =>
  getEnumMeta(SEARCH_DECISION_META, v, "待评估");

export const researchGapTypeMeta = (v?: string | null) =>
  getEnumMeta(RESEARCH_GAP_TYPE_META, v, "待补证据缺口");

export const researchGapStatusMeta = (v?: string | null) =>
  getEnumMeta(RESEARCH_GAP_STATUS_META, v, "待处理");

export const endpointStatusMeta = (v?: string | null) =>
  getEnumMeta(ENDPOINT_STATUS_META, v, "状态待检");

export const candidateStatusMeta = (v?: string | null) =>
  getEnumMeta(CANDIDATE_STATUS_META, v, "待审阅");

export const providerStatusMeta = (v?: string | null) =>
  getEnumMeta(PROVIDER_STATUS_META, v, "状态未知");

export const weakSignalStateMeta = (v?: string | null) =>
  getEnumMeta(WEAK_SIGNAL_STATE_META, v, "观察线索");

export const valueTierMeta = (v?: string | null) =>
  getEnumMeta(VALUE_TIER_META, v, "尚待核定");

export const sourceTierMeta = (v?: string | null) =>
  getEnumMeta(SOURCE_TIER_META, v, "常规来源");

export const contentKindMeta = (v?: string | null) =>
  getEnumMeta(CONTENT_KIND_META, v, "综合内容");

export const domainMethodMeta = (v?: string | null) =>
  getEnumMeta(DOMAIN_METHOD_META, v, "语义判定");

export function languageLabel(code?: string | null): string {
  if (!code || !code.trim()) return "语种未知";
  const norm = code.trim();
  return (
    LANGUAGE_LABEL[norm] ??
    LANGUAGE_LABEL[norm.toLowerCase()] ??
    LANGUAGE_LABEL[norm.split("-")[0].toLowerCase()] ??
    "其他语种"
  );
}

export function channelKindLabel(kind?: string | null): string {
  if (!kind || !kind.trim()) return "内容频道";
  return CHANNEL_KIND_LABEL[kind.trim()] ?? CHANNEL_KIND_LABEL[kind.trim().toUpperCase()] ?? "网页入口";
}

export function usageKindLabel(kind?: string | null): string {
  if (!kind || !kind.trim()) return "其他调用";
  return USAGE_KIND_LABEL[kind.trim().toUpperCase()] ?? "系统调用";
}

export const SEARCH_PROVIDER_NAME_LABEL: Record<string, string> = {
  local_corpus: "本地已核实语料库",
  official_site: "官方站点直连接口",
  openalex: "OpenAlex 学术文献",
  crossref: "Crossref DOI 索引",
  hn_algolia: "技术社区外部原链",
  ddgs: "DuckDuckGo 网页检索",
  gdelt: "GDELT 多语全球新闻",
  so360: "中文网页补充检索",
  jina_reader: "网页正文提取通道",
  searxng: "SearXNG 自托管元搜索",
  brave: "Brave 搜索接口",
  tavily: "Tavily 研究搜索",
  exa: "Exa 语义搜索",
  serper: "Serper 搜索接口",
  bing_html: "Bing 网页备用检索",
};

export const SEARCH_PROVIDER_KIND_LABEL: Record<string, string> = {
  local_corpus: "本地权威语料",
  official_site: "官方/机构公开 API",
  openalex: "开放学术索引",
  crossref: "学术 DOI 注册库",
  hn_algolia: "技术社区原链检索",
  ddgs: "通用免密网页搜索",
  gdelt: "全球多语种新闻库",
  so360: "中文网页检索",
  jina_reader: "正文清洁提取",
  searxng: "自托管元搜索引擎",
  brave: "商业网页搜索 API",
  tavily: "商业研究搜索 API",
  exa: "商业语义搜索 API",
  serper: "商业网页搜索 API",
  bing_html: "通用网页搜索",
  official: "官方公开接口",
  academic: "学术文献索引",
  web: "通用网页搜索",
  meta: "聚合元搜索",
  commercial: "商业搜索 API",
  local: "本地已验证库",
};

export function providerNameLabel(name?: string | null): string {
  if (!name || !name.trim()) return "多路聚合路由";
  const key = name.trim().toLowerCase();
  return SEARCH_PROVIDER_NAME_LABEL[key] ?? name.trim();
}

export function providerKindLabel(name?: string | null, kind?: string | null): string {
  const nKey = (name || "").trim().toLowerCase();
  if (nKey && SEARCH_PROVIDER_KIND_LABEL[nKey]) {
    return SEARCH_PROVIDER_KIND_LABEL[nKey];
  }
  const kKey = (kind || "").trim().toLowerCase();
  if (kKey && kKey !== "unknown" && SEARCH_PROVIDER_KIND_LABEL[kKey]) {
    return SEARCH_PROVIDER_KIND_LABEL[kKey];
  }
  return "外部检索通道";
}

const CHANNEL_FREQ_MAP: Record<string, string> = {
  realtime: "实时推送",
  "real-time": "实时推送",
  hourly: "每小时更新",
  daily: "每日更新",
  weekly: "每周更新",
  biweekly: "双周更新",
  monthly: "月度公报",
  quarterly: "季度发布",
  annual: "年度报告",
  irregular: "按事件发布",
  "event-driven": "按事件发布",
  unknown: "频率未标注",
};

const CHANNEL_ACCESS_MAP: Record<string, string> = {
  open: "公开免费",
  free: "公开免费",
  public: "公开访问",
  rss: "公开订阅",
  registration: "需免费注册",
  login: "需登录访问",
  paywall: "付费订阅",
  partial_paywall: "部分付费墙",
  "metered-paywall": "计量付费墙",
  metered: "计量阅读",
  restricted: "访问受限",
  api_key: "需 API 密钥",
  unknown: "权限未标注",
};

export function channelFreqLabel(raw?: string | null): string {
  if (!raw || !raw.trim()) return "频率未标注";
  const t = raw.trim();
  if (/[\u4e00-\u9fff]/.test(t)) return t;
  return CHANNEL_FREQ_MAP[t.toLowerCase()] ?? "定期更新";
}

export function channelAccessLabel(raw?: string | null): string {
  if (!raw || !raw.trim()) return "公开访问";
  const t = raw.trim();
  if (/[\u4e00-\u9fff]/.test(t)) return t;
  return CHANNEL_ACCESS_MAP[t.toLowerCase()] ?? "公开访问";
}

/**
 * 将自由文本（如缺口说明、核实明细、剔除说明）中夹杂的 SCREAMING_SNAKE_CASE 枚举令牌替换为中文标签
 */
export function localizeTextTokens(text?: string | null): string {
  if (!text) return "";
  return text.replace(
    /(?<![A-Za-z0-9])([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|DISPUTED|RETRACTED|CORRECTED|BACKFILL|UNTESTED)(?![A-Za-z0-9])/g,
    (token) => {
      const hit = GLOBAL_FALLBACK_META[token];
      return hit ? hit.label : token;
    },
  );
}

// ============================================================================
// 10. v0.6 信息源注册中心语义快捷函数
//     页面层禁止 if/else 翻译枚举，一律经此读取（含未知枚举的中文兜底）。
// ============================================================================
export const sourceStatusMeta = (v?: string | null) =>
  getEnumMeta(SOURCE_REGISTRY_STATUS_META, v, "状态待核");

export const healthStateMeta = (v?: string | null) =>
  getEnumMeta(HEALTH_STATE_META, v, "健康未测");

export const endpointKindMeta = (v?: string | null) =>
  getEnumMeta(ENDPOINT_KIND_META, v, "接入方式待登记");

export const accessModeMeta = (v?: string | null) =>
  getEnumMeta(ACCESS_MODE_META, v, "权限未确认");

export const domainCategoryMeta = (v?: string | null) =>
  getEnumMeta(DOMAIN_CATEGORY_META, v, "其他领域");

export const observedFormatMeta = (v?: string | null) =>
  getEnumMeta(OBSERVED_FORMAT_META, v, "格式未识别");

export const qualityTierMeta = (v?: string | null) =>
  getEnumMeta(QUALITY_TIER_META, v, "未定级");

export const publisherRoleMeta = (v?: string | null) =>
  getEnumMeta(PUBLISHER_ROLE_META, v, "角色未标注");

export const groupReasonMeta = (v?: string | null) =>
  getEnumMeta(GROUP_REASON_META, v, "分组理由未登记");

export const issueCodeMeta = (v?: string | null) =>
  getEnumMeta(SOURCE_ISSUE_CODE_META, v, "校验问题");

export const issueSeverityMeta = (v?: string | null) =>
  getEnumMeta(ISSUE_SEVERITY_META, v, "提示");

export const driftKindMeta = (v?: string | null) =>
  getEnumMeta(DRIFT_KIND_META, v, "疑似漂移");

export const reviewDecisionMeta = (v?: string | null) =>
  getEnumMeta(REVIEW_DECISION_META, v, "待裁决");

export const reviewStateMeta = (v?: string | null) =>
  getEnumMeta(REVIEW_ITEM_STATE_META, v, "状态未标注");

export const importBatchStatusMeta = (v?: string | null) =>
  getEnumMeta(IMPORT_BATCH_STATUS_META, v, "批次状态未知");

export const importRowActionMeta = (v?: string | null) =>
  getEnumMeta(IMPORT_ROW_ACTION_META, v, "待定");

function labelOr(dict: Record<string, EnumMeta>, raw: string | null | undefined, fallback: string) {
  if (!raw || !raw.trim()) return fallback;
  const meta = getEnumMeta(dict, raw, fallback);
  return /[\u4e00-\u9fff]/.test(meta.label) ? meta.label : fallback;
}

export function transitionActorLabel(v?: string | null): string {
  return labelOr(TRANSITION_ACTOR_META, v, "未记录操作方");
}

export function robotsStatusLabel(v?: string | null): string {
  return labelOr(ROBOTS_STATUS_META, v, "robots 未确认");
}

export function licenseLabel(v?: string | null): string {
  return labelOr(LICENSE_META, v, "许可未确认");
}

export function adapterNameLabel(v?: string | null): string {
  return labelOr(ADAPTER_NAME_META, v, "未配置适配器");
}

export function degradationPathLabel(v?: string | null): string {
  return labelOr(DEGRADATION_PATH_META, v, "无降级路径");
}

export function pollIntervalLabel(v?: string | null): string {
  return labelOr(POLL_INTERVAL_META, v, "轮询频率未登记");
}

/** 机构类型（修复 /sources 页 `{p.type}` 直出 official/media 的英文泄漏） */
export function publisherTypeLabel(v?: string | null): string {
  return labelOr(PUBLISHER_TYPE_META, v, "类型未标注");
}

/** 渠道内容类型（修复 /sources 页 `{c.content_type}` 直出 blog/research 的英文泄漏） */
export function channelContentTypeLabel(v?: string | null): string {
  return labelOr(CHANNEL_CONTENT_TYPE_META, v, "其他内容");
}

/** 国家/地区两字代码 → 中文（修复 `{p.country}` 直出 US/GB 的英文泄漏） */
export function countryLabel(v?: string | null): string {
  if (!v || !v.trim()) return "国家未标注";
  const key = v.trim().toUpperCase();
  return COUNTRY_LABEL[key] ?? `其他国家或地区（${key}）`;
}
