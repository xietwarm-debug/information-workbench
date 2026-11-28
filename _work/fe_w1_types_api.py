import io

SRC = r"E:\Work\search\information-workbench\frontend\src"

TYPES_ADD = """

// ============================================================ v0.4 主动研究
export type ResearchTaskType =
  | "PRIMARY_SOURCE" | "GAP_FILL" | "INDEPENDENT" | "FOLLOWUP"
  | "TOPIC" | "SOURCE_DISCOVERY" | "MANUAL";

export type ResearchMode = "QUICK" | "STANDARD" | "DEEP" | "TRACKING";

export type ResearchTaskStatus =
  | "QUEUED" | "RUNNING" | "PAUSED" | "COMPLETED" | "FAILED"
  | "CANCELLED" | "BUDGET_EXHAUSTED";

/** search_tasks 一行（原样返回；时间字段是 sqlite 的字符串） */
export interface ResearchTask {
  task_id: string;
  task_type: string;
  mode: string;
  target_event_id: string | null;
  target_topic_id: number | null;
  target_gap_id: string | null;
  question: string | null;
  priority: number;
  status: string;
  budget_limit: number;
  actual_cost: number;
  max_iterations: number;
  current_iteration: number;
  queries_used: number;
  pages_fetched: number;
  new_articles: number;
  new_evidence: number;
  gaps_resolved: number;
  summary: string | null;
  error: string | null;
  created_at: string | null;
  started_at: string | null;
  completed_at: string | null;
  next_run_at: string | null;
}

/** research_gaps 一行；JSON 列被 sqlite 原样返回为字符串，页面需自行解析 */
export interface ResearchGap {
  id?: number;
  gap_id: string;
  event_id: string | null;
  topic_id?: number | null;
  gap_type: string;
  description: string;
  why_matters?: string | null;
  priority: number;
  status: string;
  last_searched_at: string | null;
  resolved_by_article_id?: number | null;
  resolution_note?: string | null;
  existing_evidence?: unknown;
  expected_sources?: unknown;
  attempts?: unknown;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface SearchPlan {
  plan_id: string;
  task_id: string;
  version: number;
  goal: string | null;
  claims_to_verify?: unknown;
  target_types?: unknown;
  priority_domains?: unknown;
  priority_orgs?: unknown;
  keywords_zh?: unknown;
  keywords_en?: unknown;
  keywords_local?: unknown;
  date_from?: string | null;
  date_to?: string | null;
  exclude?: unknown;
  max_queries: number;
  max_pages: number;
  budget: number;
  success_criteria: string | null;
  stop_criteria: string | null;
  model?: string | null;
  credits: number;
  created_at?: string | null;
}

export interface SearchQueryRow {
  id: number;
  query_id: string;
  task_id: string;
  plan_id: string | null;
  iteration: number;
  provider: string | null;
  query: string;
  language: string | null;
  max_results: number;
  status: string;
  results_count: number;
  valid_results: number;
  error: string | null;
  created_at: string | null;
  executed_at: string | null;
}

export interface SearchResultRow {
  result_id: string;
  query_id: string;
  title: string | null;
  url: string;
  domain: string | null;
  rank: number;
  quality_score: number | null;
  is_primary: boolean;
  decision: string;
  reject_reason: string | null;
  article_id: number | null;
  accessible: string | null;
}

export interface EvidenceDiscovery {
  article_id: number;
  discovery_type: string;
  is_independent: boolean;
  note: string | null;
  original_title: string | null;
  original_url: string | null;
}

export interface ResearchTaskDetail {
  task: ResearchTask;
  plans: SearchPlan[];
  queries: SearchQueryRow[];
  results: SearchResultRow[];
  gaps: ResearchGap[];
  usage: { kind: string; n: number; credits: number }[];
  discoveries: EvidenceDiscovery[];
  /** 后端判定：本次是否产生实质新信息（没有 discoveries 且没有 new_articles 时为 false） */
  effective_new_info: boolean;
}

export interface ResearchRunResult {
  task_id: string;
  rounds: number;
  status: string | null;
  actual_cost: number | null;
  new_articles: number | null;
  new_evidence: number | null;
  detail: Record<string, unknown>[];
}

export interface ResearchReport {
  ok: boolean;
  report_id: string;
  task_id?: string;
  ai_status?: string;
  credits?: number;
  markdown?: string;
  sections?: Record<string, unknown>;
  error?: string;
}

export interface SourceCandidateChannel {
  url: string;
  kind: string;
  reachable: boolean | null;
  items_found: number | null;
}

export interface SourceCandidate {
  candidate_id: string;
  name: string;
  domain: string | null;
  homepage: string | null;
  country: string | null;
  domain_field: string | null;
  source_tier: string | null;
  discovered_from: string | null;
  discovered_ref: string | null;
  reason: string | null;
  evidence_value: string | null;
  status: string;
  quality_score: number | null;
  duplicate_of: string | null;
  created_at: string | null;
  updated_at: string | null;
  channels?: SourceCandidateChannel[];
}

export interface SearchProvider {
  name: string;
  kind: string;
  requires_credentials: boolean;
  enabled: boolean;
  status: string;
  daily_quota: number;
  used_today: number;
  cost_per_call: number;
  last_error: string | null;
  last_ok_at: string | null;
}

export interface ResearchUsageToday {
  kind: string;
  n: number;
  usd: number;
  credits: number;
}

export interface ResearchGapStats {
  total: number;
  by_type: Record<string, number>;
  by_status: Record<string, number>;
  resolved: number;
  partial: number;
  solvable_denominator: number;
  resolution_rate: number | null;
}

/** GET /research/overview —— 主动研究首页全部计数与列表 */
export interface ResearchOverview {
  tasks: ResearchTask[];
  gaps: ResearchGapStats;
  open_gaps: ResearchGap[];
  candidates: SourceCandidate[];
  providers: SearchProvider[];
  today_usage: Record<string, ResearchUsageToday>;
  ai_usage: {
    credits_today: number | null;
    credit_limit: number | null;
    remaining_credits: number | null;
    calls_today: number | null;
    success_rate_pct: number | null;
  };
}

export interface ResearchGapAnalyzeResult {
  event_id?: string;
  detected: number;
  created: number;
  updated: number;
  items: ResearchGap[];
}

/** v0.4：/events/{id} 返回但 v0.3 前端类型未声明的字段（证据完整性区块用） */
export interface EventOtherClaim {
  claim_id: number;
  text: string;
  kind: string;
  status: string;
  claimant: string | null;
  status_label: string;
}

// ---- 中文标签：与后端枚举一一对应，页面不自行编造
export const RESEARCH_TASK_TYPE_LABEL: Record<string, string> = {
  PRIMARY_SOURCE: "查找原始来源",
  GAP_FILL: "补全缺失证据",
  INDEPENDENT: "搜索独立验证",
  FOLLOWUP: "搜索最新进展",
  TOPIC: "主题追踪",
  SOURCE_DISCOVERY: "发现新信源",
  MANUAL: "手动研究",
};

export const RESEARCH_MODE_LABEL: Record<string, string> = {
  QUICK: "快速", STANDARD: "标准", DEEP: "深度", TRACKING: "持续",
};

export const RESEARCH_TASK_STATUS_LABEL: Record<string, string> = {
  QUEUED: "排队中", RUNNING: "进行中", PAUSED: "已暂停", COMPLETED: "已完成",
  FAILED: "失败", CANCELLED: "已取消", BUDGET_EXHAUSTED: "预算耗尽",
};

export const RESEARCH_GAP_TYPE_LABEL: Record<string, string> = {
  MISSING_PRIMARY_SOURCE: "缺少原始来源",
  MISSING_DATE: "缺少准确时间",
  MISSING_DETAIL: "缺少关键事实",
  MISSING_DOCUMENT: "缺少完整原始文件",
  MISSING_INDEPENDENT_EVIDENCE: "缺少独立证据",
  CONFLICTING_CLAIMS: "不同来源说法冲突",
  UNCERTAIN_STATUS: "事件状态不明确",
  MISSING_FOLLOWUP: "缺少后续进展",
  MISSING_ACTOR_RESPONSE: "缺少重要参与方回应",
  MISSING_IMPACT_EVIDENCE: "缺少实际影响证据",
  COVERAGE_GAP: "信息源覆盖不足",
};

export const RESEARCH_GAP_STATUS_LABEL: Record<string, string> = {
  OPEN: "待处理", SEARCHING: "搜索中", PARTIALLY_RESOLVED: "部分解决",
  RESOLVED: "已解决", CONFLICT_REMAINS: "仍有冲突",
  NOT_PUBLICLY_AVAILABLE: "公开渠道未找到", ACCESS_RESTRICTED: "受限访问",
  UNRESOLVABLE_WITHIN_BUDGET: "预算内无法解决",
};

export const RESEARCH_CANDIDATE_STATUS_LABEL: Record<string, string> = {
  DISCOVERED: "待验证", VERIFYING: "验证中", VERIFIED: "已验证",
  NEEDS_ADAPTER: "需适配器", ACCESS_RESTRICTED: "访问受限",
  VERIFY_FAILED: "验证失败", APPROVED: "已批准", REJECTED: "已拒绝",
};

export const RESEARCH_DISCOVERY_TYPE_LABEL: Record<string, string> = {
  PRIMARY_SOURCE: "原始来源", NEW_EVIDENCE: "新证据",
  INDEPENDENT_EVIDENCE: "独立证据", CORRECTION: "更正",
  CONFLICT: "冲突", FOLLOWUP: "后续进展",
};
"""

API_ADD = """
  // ---- v0.4 主动研究
  researchOverview: () => req<any>("/research/overview"),
  researchTasks: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/tasks${qs(params)}`),
  researchTask: (id: string) => req<any>(`/research/tasks/${id}`),
  createResearchTask: (payload: Record<string, unknown>) =>
    req<any>("/research/tasks", { method: "POST", body: JSON.stringify(payload) }),
  runResearchTask: (id: string, maxRounds: number | null = null, doFetch = true) =>
    req<any>(`/research/tasks/${id}/run`,
      { method: "POST", body: JSON.stringify({ max_rounds: maxRounds, do_fetch: doFetch }) }),
  pauseResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/pause`, { method: "POST" }),
  resumeResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/resume`, { method: "POST" }),
  cancelResearchTask: (id: string) =>
    req<any>(`/research/tasks/${id}/cancel`, { method: "POST" }),
  researchTaskReport: (id: string) =>
    req<any>(`/research/tasks/${id}/report`, { method: "POST" }),
  exportResearchReport: (reportId: string) =>
    req<any>(`/research/reports/${reportId}/export`, { method: "POST" }),
  discoverResearchSources: (id: string) =>
    req<any>(`/research/tasks/${id}/discover-sources`, { method: "POST" }),
  researchGaps: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/gaps${qs(params)}`),
  analyzeEventGaps: (eventId: string) =>
    req<any>(`/research/events/${eventId}/gaps/analyze`, { method: "POST" }),
  setGapStatus: (gapId: string, status: string, note?: string) =>
    req<any>(`/research/gaps/${gapId}/status`,
      { method: "POST", body: JSON.stringify({ status, note }) }),
  sourceCandidates: (params: Record<string, unknown> = {}) =>
    req<any>(`/research/sources/candidates${qs(params)}`),
  verifySourceCandidate: (cid: string) =>
    req<any>(`/research/sources/candidates/${cid}/verify`, { method: "POST" }),
  approveSourceCandidate: (cid: string) =>
    req<any>(`/research/sources/candidates/${cid}/approve`, { method: "POST" }),
  rejectSourceCandidate: (cid: string, reason = "用户拒绝") =>
    req<any>(`/research/sources/candidates/${cid}/reject${qs({ reason })}`,
      { method: "POST" }),
  researchUsage: (days = 7) => req<any>(`/research/usage${qs({ days })}`),
  researchStats: () => req<any>("/research/stats"),
  researchProviders: () => req<any>("/research/providers"),
"""


def append_once(path, marker, text):
    s = io.open(path, encoding="utf-8").read()
    if marker in s:
        print("SKIP (marker exists):", path)
        return
    if not s.endswith("\n"):
        s += "\n"
    io.open(path, "w", encoding="utf-8", newline="\n").write(s + text)
    print("APPENDED:", path)


append_once(SRC + r"\types.ts", "v0.4 主动研究", TYPES_ADD)
append_once(SRC + r"\api.ts", "// ---- v0.4 主动研究", API_ADD)

# 校验：中文未乱码，且原有内容仍在
t = io.open(SRC + r"\types.ts", encoding="utf-8").read()
a = io.open(SRC + r"\api.ts", encoding="utf-8").read()
for probe in ["缺少原始来源", "主动研究", "EventMeta", "eventSystemHealth"]:
    print("types probe", probe, probe in t)
for probe in ["researchOverview", "rejectSourceCandidate", "eventSystemHealth"]:
    print("api probe", probe, probe in a)
print("types lines:", t.count(chr(10)))
print("api lines:", a.count(chr(10)))
