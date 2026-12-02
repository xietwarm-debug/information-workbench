/** 价值层级 / 时间状态 / 内容类型（与后端 quality/*.py 的枚举一致） */
export type ValueTier = "S" | "A" | "B" | "C" | "D" | "U";
export type TimeState =
  | "NEW" | "UPDATED" | "BACKFILL" | "UNKNOWN_DATE" | "FUTURE_DATE" | "DATE_CONFLICT";

export type Tier = "L1" | "L2" | "L3" | "L4" | "L5";

/** 规则/模型给出的价值判定明细（articles.source_metadata.value_detail 原样返回） */
export interface ValueDetail {
  content_kind?: string | null;
  value_tier?: string | null;
  impact_scope?: number | null;
  novelty?: number | null;
  evidence_value?: number | null;
  long_term_impact?: number | null;
  uniqueness?: number | null;
  completeness?: number | null;
  global_importance?: number | null;
  domain_importance?: number | null;
  confidence?: number | null;
  reasons?: string[];
  method?: string | null;
  content_domain?: string | null;
  content_domains?: string[];
  domain_method?: string | null;
  domain_confidence?: number | null;
  topic_tags?: string[];
}

export interface ArticleCard {
  content_grade?: string | null;
  content_source?: string | null;
  article_id: number;
  title: string | null;
  title_zh: string | null;
  summary: string;
  publisher: string | null;
  pub_id: string | null;
  ch_id: string | null;
  domain: string | null;
  secondary_domains: string[];
  tier: string | null;
  content_type: string | null;
  language: string | null;
  score: number | null;
  score_reason: string | null;
  confidence: number | null;
  needs_verification: boolean;
  published_at: string | null;
  collected_at: string | null;
  extraction_status: string;
  processing_status: string;
  url: string;
  duplicate_of: number | null;
  relation_group: string | null;
  read: boolean;
  starred: boolean;
  read_later: boolean;
  not_interested: boolean;
  tags: string[];
  match_reason?: string;
  is_backfill?: boolean;
  analyzed?: boolean;
  topic?: string | null;
  // ---- v0.2.1 质量维度（/home 与 /articles 卡片都带）
  value_tier?: ValueTier | string | null;
  content_kind?: string | null;
  content_kind_zh?: string | null;
  time_state?: TimeState | string | null;
  time_state_zh?: string | null;
  time_state_reason?: string | null;
  global_importance?: number | null;
  domain_importance?: number | null;
  completeness?: number | null;
  rule_confidence?: number | null;
  publisher_domain?: string | null;
  channel_domain?: string | null;
  domain_method?: string | null;
  domain_confidence?: number | null;
  topic_tags?: string[];
  lang_method?: string | null;
  lang_confidence?: number | null;
  value_detail?: ValueDetail | null;
  // ---- v0.6.2 可读材料 / 正文完整度（后端逐步落地；缺失时前端按 extraction_status + 字数兼容判定）
  content_completeness?: string | null;
  content_len?: number | null;
  publisher_role?: string | null;
  is_primary_material?: boolean | null;
  material_role_label?: string;
  material_role?: string | null;
  material_role_basis?: string | null;
}

export interface ArticleValue {
  value_tier: string | null;
  value_tier_zh: string | null;
  content_kind: string | null;
  content_kind_zh: string | null;
  global_importance: number | null;
  domain_importance: number | null;
  completeness: number | null;
  rule_confidence: number | null;
  assess_method: string | null;
  assessed_at: string | null;
  detail: ValueDetail | null;
}

export interface ArticleTime {
  published_at: string | null;
  updated_at: string | null;
  first_seen_at: string | null;
  collected_at: string | null;
  ingested_at: string | null;
  scheduled_publish_at: string | null;
  analyzed_at: string | null;
  time_state: string | null;
  time_state_zh: string | null;
  time_state_reason: string | null;
}

export interface DomainFields {
  content_domain: string | null;
  content_domains: string[];
  publisher_domain: string | null;
  channel_domain: string | null;
  domain_method: string | null;
  domain_confidence: number | null;
  topic_tags: string[];
}

export interface ArticleLanguage {
  original: string | null;
  method: string | null;
  confidence: number | null;
  title_zh_present: boolean;
}

/** 详情接口返回的 language 是对象，列表卡片里是字符串代码 */
export interface ArticleDetail extends Omit<ArticleCard, "publisher" | "language"> {
  clean_content: string | null;
  canonical_url: string | null;
  source_metadata: Record<string, unknown>;
  /** v0.6.2：登记来源 ID（后端 /articles/{id} 若已透出则直接跳注册中心详情） */
  registry_source_id?: string | null;
  channel: {
    ch_id: string; name: string; content_type: string | null; tier: string;
    tier_reason: string | null; update_freq: string | null; access: string | null;
  } | null;
  analysis: {
    summary_one_line: string | null;
    key_facts: string[];
    key_numbers: string[];
    entities: string[];
    why_matters: string | null;
    potential_impact: string | null;
    uncertainties: string | null;
    evidence_quotes: string[];
    importance_score: number | null;
    score_reason: string | null;
    dimensions: Record<string, number | null>;
    confidence: number | null;
    needs_verification: boolean;
    category: string | null;
    topics: string[];
    classification_reason: string | null;
    model: string | null;
    prompt_version: string | null;
    analyzed_at: string | null;
    tokens_in: number | null;
    tokens_out: number | null;
    cost_usd: number | null;
  } | null;
  publisher: {
    pub_id: string; name: string; type: string | null; country: string | null;
    region: string | null; homepage: string | null; domain: string | null;
    score: number | null; tier_top: string | null; interest_note: string | null;
    background: string | null;
  } | null;
  related: ArticleCard[];
  // ---- v0.2.1
  value?: ArticleValue | null;
  time?: ArticleTime | null;
  domain_fields?: DomainFields | null;
  language?: ArticleLanguage | null;
  raw_content?: string | null;
}

export interface Page<T> { material_summary?: {total: number; visible: number; hidden: number; counts: {future: number; no_body: number; index: number; nonprimary: number}}; items: T[]; total: number; page: number; size: number; pages: number }

export interface Facet { value: string; count: number }

/** GET /home —— 今日情报（首页准入结果） */
export interface HomeDomainStat {
  domain: string; total: number;
  S: number; A: number; B: number; C: number; D: number; U: number;
}

export interface HomeThresholds {
  tier?: string;
  global_importance: number;
  confidence: number;
  completeness: number;
  per_publisher: number;
  per_domain: number;
  max_items: number;
}

export interface HomeStats {
  candidates: number;
  selected: number;
  rejected: number;
  pending: number;
  empty_reason: string | null;
  thresholds: HomeThresholds;
  candidates_in_window?: number;
  new_or_updated?: number;
  backfill?: number;
  /** 后端真实字段：今天采集到、但发布于更早的历史内容（不进今日情报） */
  backfill_collected_today?: number;
  unknown_date?: number;
  future_date?: number;
}

export interface HomeBrief {
  review_status?: string | null;
  exists: boolean;
  ai_status: string | null;
  generated_at: string | null;
  narrative_zh: string | null;
}

export interface HomeData {
  day: string;
  timezone: string;
  window: { start: string; end: string };
  top_changes: ArticleCard[];
  pending: ArticleCard[];
  watchlist: ArticleCard[];
  personal: ArticleCard[];
  domains: HomeDomainStat[];
  stats: HomeStats;
  brief: HomeBrief;
  thresholds_explained: HomeThresholds;
}

export interface Dashboard {
  generated_at: string;
  counts: {
    articles: number; last_24h_collected: number; last_24h_published: number;
    analyzed: number; active_subscriptions: number; unread: number; starred: number;
    full_text_ok: number;
  };
  domains_24h: { domain: string; count: number }[];
  top_importance: ArticleCard[];
  recent: ArticleCard[];
}

export interface PublisherCard {
  pub_id: string; name: string; name_local: string | null; type: string | null;
  country: string | null; region: string | null; lang: string | null;
  homepage: string | null; domain: string | null; subdomain: string | null;
  tier_top: string | null; score: number | null; n_channels: number;
  n_endpoints: number; subscribed: number; interest_note: string | null;
  background: string | null;
}

export interface Subscription {
  id: number; ep_id: string; ch_id: string | null; pub_id: string | null;
  enabled: boolean; frequency_minutes: number; priority: number;
  collector: string | null; adapter: string | null; note: string | null;
  url: string; kind: string; publisher: string | null; channel: string | null;
  domain: string | null; collection_state: string; last_run_at: string | null;
  last_success_at: string | null; consecutive_failures: number; last_error: string | null;
}

export interface Topic {
  id: number; name: string; include_keywords: string[]; exclude_keywords: string[];
  domains: string[]; regions: string[]; pub_ids: string[]; enabled: boolean;
  note: string | null; matches: number; created_at: string | null;
}

export interface BriefStats {
  window_hours?: number;
  timezone?: string;
  published_in_window?: number;
  backfill_in_window?: number;
  tier_counts?: Record<string, number>;
  domains_with_updates?: number;
  analyzed?: number;
  rebuild_from_backfill?: boolean;
  data_gap_note?: string | null;
  [k: string]: unknown;
}

export interface BriefLevels {
  quick: { label: string; items: ArticleCard[] };
  deep: { label: string; top_changes: ArticleCard[]; domain_updates: Record<string, ArticleCard[]> };
  topic: { label: string; items: ArticleCard[] };
}

export interface Brief {
  review_status?: string | null;
  brief_date: string; generated_at: string; timezone?: string | null;
  window: { start: string | null; end: string | null };
  levels?: BriefLevels;
  top_changes: ArticleCard[];
  domain_updates: Record<string, ArticleCard[]>;
  watchlist: ArticleCard[];
  personal: ArticleCard[];
  narrative_zh: string | null;
  stats: BriefStats;
  ai_status: string; model: string | null;
}

export interface BriefListItem {
  review_status?: string | null;
  brief_date: string; generated_at: string; ai_status: string;
  count: number; backfill_rebuild: boolean;
}

/** GET /quality/distribution */
export interface QualityDistribution {
  window_days: number;
  total: number;
  by_tier: Record<string, number>;
  by_content_kind: Record<string, number>;
  by_time_state: Record<string, number>;
  by_domain_method: Record<string, number>;
  by_language: Record<string, number>;
  by_primary_domain: Record<string, number>;
  high_value_ratio: number;
  content_kinds_legend: Record<string, string>;
  tiers_legend: Record<string, string>;
  time_states_legend: Record<string, string>;
}

/** GET /analysis/usage */
export interface AnalysisUsage {
  tokens_today: number;
  cost_usd_today: number;
  token_limit: number;
  cost_limit_usd: number;
  remaining_tokens: number;
  remaining_usd: number;
  configured: boolean;
  enabled: boolean;
  // v0.2.3
  credits_today?: number;
  credit_limit?: number | null;
  remaining_credits?: number | null;
  calls_today?: number;
  ok_calls_today?: number;
  failed_calls_today?: number;
  failed_credits_today?: number;
  success_rate_pct?: number | null;
  avg_credits_per_call?: number;
  affordable_calls_left?: number | null;
  base_url?: string;
}

/** GET /analysis/status（v0.2.3 运行状态总览） */
export interface AnalysisStatus {
  queue: {
    l2_queue: number; l3_queue: number; queue_total: number;
    stale_cache_l2: number; stale_cache_l3: number;
    stage2: Record<string, number>; stage3: Record<string, number>;
    ai_verified: number; ai_level2: number; ai_level3: number;
    articles_total: number; coverage_pct: number; throughput_per_hour: number;
    backfill_days_guard: number; prompt_version: string;
    models: Record<string, string | null>;
  };
  rate_series_10min: { t: string; calls: number; ok: number; credits: number }[];
  history: {
    calls_24h?: number; ok_24h?: number; failed_24h?: number; credits_24h?: number;
    avg_latency_ms_24h?: number; success_rate_24h_pct?: number | null;
    failure_reasons?: [string, number][];
  };
  usage: AnalysisUsage;
}

/** GET /analysis/queue */
export interface AnalysisQueue {
  pending: number;
  analyzed: number;
  failed: number;
  items: {
    article_id: number; title: string | null; tier: string | null;
    domain: string | null; collected_at: string | null;
  }[];
}

export interface CollectionStatus {
  subscriptions: { total: number; enabled: number };
  endpoint_states: Record<string, number>;
  job_states: Record<string, number>;
  last_success_at: string | null;
  extraction: { ok: number; partial: number; failed: number; total: number; success_rate: number };
  articles_by_domain: { domain: string; count: number }[];
  failing_endpoints: {
    ep_id: string; publisher: string | null; url: string; state: string;
    failures: number; error: string;
  }[];
  ai: {
    calls_by_task: Record<string, number>;
    failures: number;
    usage: Partial<AnalysisUsage>;
    pending?: number;
    analyzed?: number;
    analysis_rate?: number;
  };
  quality?: {
    by_tier: Record<string, number>;
    by_time_state: Record<string, number>;
    high_value_count: number;
    high_value_ratio: number;
  };
  brief?: { review_status?: string | null; last_date: string | null; last_generated_at: string | null; ai_status: string | null };
}

export interface Health {
  status: string;
  version: string;
  time: string;
  db: { path: string; size_bytes: number; integrity: string; fts_rows: number };
  counts: {
    publishers: number; channels: number; endpoints: number;
    subscriptions: number; articles: number;
  };
  ai: { configured: boolean; enabled: boolean };
  scheduler: {
    running: boolean; paused: boolean; last_run: string | null;
    last_result: unknown; owner: string | null; jobs: unknown[];
  };
}

export interface Job {
  id: number; ep_id: string | null; collector: string | null; trigger: string | null;
  status: string; started_at: string | null; finished_at: string | null;
  http_status: number | null; fetched: number; new_articles: number;
  duplicates: number; extracted: number; error_type: string | null;
  error_message: string | null; duration_ms: number | null;
}


// ============================================================ v0.3 事件
export interface EventListItem {
  event_id: string;
  title_zh: string | null;
  summary: string | null;
  event_type: string;
  event_status: string;
  primary_domain: string | null;
  significance_level: string | null;
  global_importance: number | null;
  personal_relevance: number | null;
  occurred_at: string | null;
  occurred_precision: string;
  first_reported_at: string | null;
  last_updated_at: string | null;
  last_material_update_at: string | null;
  article_count: number;
  primary_material_count?: number; independent_organization_count?: number; deduped_material_count?: number; analysis_material_count?: number; unknown_role_material_count?: number;
  independent_source_count: number;
  verified_evidence_count?: number;
  update_count: number;
  material_update_count: number;
  claim_count: number;
  review_status: string;
  following: boolean;
  starred: boolean;
}

export interface EventClaimView {
  claim_id: number; text: string; kind: string; claimant: string | null; status: string;
  status_label: string; support_article_ids: number[]; contradict_article_ids: number[];
  independent_support_count: number; confidence: number | null;
  is_corrected: boolean; is_retracted: boolean; correction_note: string | null;
  quote_match_kind?: string | null;
  quote_verified?: boolean | null;
  raw_quote?: string | null;
  snippet?: string | null;
  char_start?: number | null;
  char_end?: number | null;
}

export interface EventTimelineNode {
  at: string; kind: string; label: string; precision?: string; title: string | null;
  source?: string | null; article_id?: number | null; is_backfill?: boolean;
  is_material?: boolean; evidence?: number[];
}

export interface EventArticleView {
  material_role_label?: string;
  material_role?: string; material_role_basis?: string; content_len?: number;
  article_id: number; title: string | null; title_zh: string | null; summary: string | null;
  url: string | null; publisher: string | null; source_tier: string | null;
  published_at: string | null; collected_at: string | null; time_state: string | null;
  value_tier: string | null; content_kind: string | null; relation_type: string;
  relation_label: string; contribution_type: string | null;
  match_confidence: number | null; match_reason: string | null; is_manual: boolean;
  body_chars: number;
}

export interface EventDetail {
  event_id: string; title_zh: string | null; title_original: string | null;
  summary: string | null; event_type: string; event_status: string;
  primary_domain: string | null; secondary_domains: string[];
  significance_level: string | null; global_importance: number | null;
  personal_relevance: number | null; confidence: number | null;
  occurred_at: string | null; occurred_end_at: string | null; occurred_precision: string;
  first_reported_at: string | null; first_discovered_at?: string | null; last_updated_at: string | null;
  last_material_update_at: string | null;
  article_count: number; primary_material_count?: number; independent_organization_count?: number; deduped_material_count?: number; analysis_material_count?: number; unknown_role_material_count?: number; independent_source_count: number;
  verified_evidence_count?: number;
  update_count: number;
  material_update_count: number; claim_count: number;
  review_status: string; locked_by_user: boolean; clustering_version: string | null;
  overview: {
    title: string | null; one_liner: string | null; domain: string | null;
    event_type_label: string; status: string; importance: number | null;
    personal_relevance: number | null; occurred_at: string | null;
    occurred_precision: string; last_material_update_at: string | null;
    article_count?: number; primary_material_count?: number; independent_organization_count?: number; deduped_material_count?: number; analysis_material_count?: number; unknown_role_material_count?: number;
    independent_source_count?: number; verified_evidence_count?: number;
    entities: { name: string; type: string; role: string | null; is_primary: boolean }[];
  };
  facts: EventClaimView[];
  latest_changes: {
    id: number; title: string; content: string | null; type: string; at: string | null;
    is_material: boolean; is_backfill: boolean; article_id: number | null;
    confidence: number | null;
  }[];
  timeline: EventTimelineNode[];
  sources: {
    publisher: string; roles: string[]; unique_value: string | null;
    articles: { article_id: number; title: string | null; published_at: string | null }[];
  }[];
  disputes: {
    claim_id: number; text: string; status: string; status_label: string;
    support: number[]; contradict: number[]; note: string | null;
  }[];
  impact: {
    actual: { text: string; article_id: number | null }[];
    potential: { text: string; kind: string }[];
    no_evidence_yet: string[];
  };
  watch_next: { text: string; kind: string; claimed_at: string | null }[];
  articles: EventArticleView[];
  relations: { event_id: string; type: string; confidence: number | null; reason: string | null }[];
  user: { starred: boolean; following: boolean; read_at: string | null; tags: string[]; note: string | null };
}

export interface EventStats {
  events: number; events_multi_source: number; events_with_updates: number;
  events_pending_review: number; articles_clustered: number; article_links: number;
  duplicate_links: number; claims: number; claims_disputed: number; claims_corroborated: number;
  updates: number; updates_material: number; following: number;
  /** v0.4.1：今日入库但发布于更早（BACKFILL）的进展条数，不计入实质进展 */
  updates_backfill?: number; updates_total?: number;
  by_status: Record<string, number>; by_type: Record<string, number>;
  by_domain: Record<string, number>; clustering_credits: number; clustering_jobs: number;
}

export interface EventDashboard {
  day: string;
  stats: EventStats;
  new_events: {
    event_id: string; title_zh: string; summary: string | null; event_type: string;
    primary_domain: string | null; global_importance: number | null;
    significance_level: string | null; independent_source_count: number;
    article_count: number; first_reported_at: string | null; occurred_at: string | null;
    event_status: string;
  }[];
  updates: {
    update_id: number; event_id: string; update_title: string; content: string | null;
    update_type: string; is_material: boolean; discovered_at: string | null;
    occurred_at: string | null; event_title: string; event_status: string;
    global_importance: number | null; primary_domain: string | null;
    independent_source_count: number;
  }[];
  domains: { domain: string; n: number; high: number }[];
  personal: { event_id: string; title_zh: string; event_status: string;
    global_importance: number | null; last_material_update_at: string | null;
    last_update: string | null }[];
  unconfirmed: { claim_id: number; event_id: string; claim_text: string;
    claimant: string | null; status: string; event_title: string;
    global_importance: number | null }[];
  watch_next: { claim_id: number; event_id: string; claim_text: string;
    claim_kind: string; claimed_at: string | null; event_title: string }[];
}

export interface EventMeta {
  event_types: { value: string; label: string }[];
  statuses: { value: string; label: string }[];
  claim_statuses: Record<string, string>;
  sorts: string[];
  notify_levels: { value: string; label: string }[];
  clustering_version: string;
  time_windows: Record<string, number>;
}


// ============================================================ v0.4 主动研究
export type ResearchTaskType =
  | "PRIMARY_SOURCE" | "GAP_FILL" | "INDEPENDENT" | "FOLLOWUP"
  | "TOPIC" | "SOURCE_DISCOVERY" | "MANUAL";

export type ResearchMode = "QUICK" | "STANDARD" | "DEEP" | "TRACKING";

export type ResearchTaskStatus =
  | "QUEUED" | "RUNNING" | "PAUSED" | "COMPLETED" | "FAILED"
  | "CANCELLED" | "BUDGET_EXHAUSTED";

export interface TaskBudgetSummary {
  task_id?: string;
  budget_limit: number;
  spent: number;
  confirmed_spent?: number;
  reserved_now?: number;
  remaining?: number;
  unconfirmed_calls?: number;
  failed_calls?: number;
  unsettled_calls?: number;
  has_unconfirmed_cost?: boolean;
  cost_status?: "CONFIRMED" | "PARTIAL_UNCONFIRMED" | string;
  by_kind?: Record<string, {
    calls: number;
    estimated: number;
    actual: number;
    released: number;
    failed: number;
    unconfirmed: number;
  }>;
}

/** search_tasks 一行（原样返回；时间字段是 sqlite 的字符串） */
export interface ResearchTask {
  review_status?: string | null;
  task_id: string;
  task_type: string;
  mode: string;
  target_event_id: string | null;
  event_title?: string | null;
  target_topic_id: number | null;
  target_gap_id: string | null;
  question: string | null;
  priority: number;
  status: string;
  budget_limit: number;
  actual_cost: number;
  budget?: TaskBudgetSummary | null;
  partial_failure?: boolean;
  failed_steps?: string[];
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
  event_title?: string | null;
  topic_id?: number | null;
  gap_type: string;
  description: string;
  why_matters?: string | null;
  priority: number;
  status: string;
  status_reason?: string | null;
  resolution_detail?: unknown;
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
  primary_candidate: boolean;
  decision: string;
  reject_reason: string | null;
  article_id: number | null;
  accessible: string | null;
  published_at?: string | null;
  date_confidence?: string | null;
  extraction_status?: string | null;
  failure_reason?: string | null;
  steps?: unknown;
}

export interface EvidenceDiscovery {
  id?: number;
  article_id: number;
  discovery_type: string;
  evidence_class?: string | null;
  final_evidence_class?: string | null;
  effective_class?: string | null;
  is_independent: boolean;
  note: string | null;
  raw_quote?: string | null;
  snippet?: string | null;
  quote_verified?: boolean | null;
  quote_match_kind?: string | null;
  char_start?: number | null;
  char_end?: number | null;
  original_title: string | null;
  original_url: string | null;
}

export interface ResearchTaskDetail {
  reports?: { report_id: string; title: string; markdown?: string; taxonomy_version?: string; review_status?: string; review_note?: string }[];
  task: ResearchTask;
  event_title?: string | null;
  partial_failure?: boolean;
  failed_steps?: string[];
  budget?: TaskBudgetSummary | null;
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
  /** v0.4.1：验证证据（HTTP 状态 + 解析结果），后端返回后展示 */
  name?: string | null;
  note?: string | null;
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

// ============================================================ v0.5 弱信号与机会实验室
export interface SignalDimensionScore {
  key: string;
  label: string;
  score: number;
  max_score?: number;
  explanation?: string | null;
}

export interface SignalCounterEvidenceItem {
  id?: string | number;
  title?: string | null;
  summary: string;
  source?: string | null;
  article_id?: number | null;
  url?: string | null;
  published_at?: string | null;
  verified?: boolean;
}

export interface OpportunityHypothesis {
  hypothesis_id?: string;
  title?: string | null;
  pain_points: string[];
  target_users: string[];
  existing_solutions: string[];
  evidence_gaps: string[];
  risks: string[];
  falsification_conditions: string[];
  followup_questions: string[];
  updated_at?: string | null;
}

export interface WeakSignalItem {
  review_status?: string | null;
  opportunity_enabled?: boolean;
  hypothesis_review_status?: string | null;
  hypothesis_status?: string | null;
  signal_id: string;
  title: string;
  summary?: string | null;
  domain?: string | null;
  signal_kind?: string | null;
  state: string;
  confidence?: number | null;
  score_total?: number | null;
  dimensions?: SignalDimensionScore[] | Record<string, number> | null;
  supporting_evidence_count?: number;
  counter_evidence_count?: number;
  independent_source_count?: number;
  primary_material_count?: number; independent_organization_count?: number; deduped_material_count?: number; analysis_material_count?: number; unknown_role_material_count?: number;
  first_detected_at?: string | null;
  last_updated_at?: string | null;
  linked_event_ids?: string[];
  linked_article_ids?: number[];
  falsification_notes?: string | null;
  counter_evidences?: SignalCounterEvidenceItem[];
  hypothesis?: OpportunityHypothesis | null;
}

export interface WeakSignalDetail extends WeakSignalItem {
  linked_events?: {
    event_id: string;
    title_zh: string | null;
    event_status: string;
    independent_source_count?: number;
    occurred_at?: string | null;
  }[];
  linked_articles?: {
    article_id: number;
    title: string | null;
    title_zh?: string | null;
    publisher?: string | null;
    source_tier?: string | null;
    published_at?: string | null;
    url?: string | null;
    quote?: string | null;
    quote_verified?: boolean;
    content_digest?: string | null;
    verification_status?: string | null;
  }[];
  linked_claims?: {
    claim_id: number;
    text: string;
    status: string;
    independent_support_count?: number;
  }[];
  debiasing_check?: {
    passed: boolean;
    reasons?: string[];
    min_independent_sources?: number;
    actual_independent_sources?: number;
  } | null;
}

// ============================================================ v0.6 信息源注册中心（Source Registry）
// 字段名严格对齐 research/v0.6/source_engineering/_notes/api_contract_v06.md，不得改名。

/** 列表接口下发的分面计数（键为枚举原值，值为该枚举下命中条数） */
export interface RegistryFacets {
  status?: Record<string, number>;
  domain_category?: Record<string, number>;
  access_mode?: Record<string, number>;
  tier?: Record<string, number>;
}

/** 质量分六维（0..1）+ 总分（0..100）+ 等级（A..E） */
export interface RegistryQuality {
  score?: number | null;
  tier?: string | null;
  access?: number | null;
  metadata?: number | null;
  freshness?: number | null;
  authority?: number | null;
  stability?: number | null;
  legal?: number | null;
}

/** 最近一次程序化探测结论（五级判定分开记录，lts_stable 单次探测必为 null） */
export interface RegistryProbeSummary {
  tested_at?: string | null;
  http_status?: number | null;
  official_entry_reachable?: boolean | null;
  endpoint_reachable?: boolean | null;
  sample_obtained?: boolean | null;
  sample_parsed?: boolean | null;
  sample_count?: number | null;
  text_chars?: number | null;
  date_available?: boolean | null;
  elapsed_ms?: number | null;
  bytes?: number | null;
  failure_stage?: string | null;
  failure_reason?: string | null;
  lts_stable?: boolean | null;
}

/** 运行健康摘要（state 取值：healthy / backoff / failing / breaker_open / suspended / dead / retired） */
export interface RegistryHealthSummary {
  state?: string | null;
  consecutive_failures?: number | null;
  breaker_state?: string | null;
  next_run_at?: string | null;
  backoff_until?: string | null;
  drift_score?: number | null;
  drift_flags?: string[] | null;
  last_error?: string | null;
}

export interface RegistrySourceItem {
  source_id: string;
  display_name: string;
  organization_id?: string | null;
  organization_name?: string | null;
  publisher_id?: string | null;
  publisher_name?: string | null;
  publisher_role?: string | null;
  source_group_id?: string | null;
  group_reason?: string | null;
  independence_key?: string | null;
  country?: string | null;
  languages?: string[] | null;
  domain_category?: string | null;
  endpoint?: string | null;
  endpoint_kind?: string | null;
  observed_format?: string | null;
  access_mode?: string | null;
  status?: string | null;
  quality?: RegistryQuality | null;
  probe?: RegistryProbeSummary | null;
  health?: RegistryHealthSummary | null;
  needs_manual_review?: boolean | null;
  updated_at?: string | null;
}

export interface RegistrySourcePage {
  items: RegistrySourceItem[];
  total: number;
  page: number;
  page_size: number;
  /** 后端一并下发总页数；缺失时前端按 total / page_size 计算 */
  pages?: number;
  facets?: RegistryFacets | null;
}

export interface RegistryRatePolicy {
  min_interval_s?: number | null;
  recommended_poll?: string | null;
  honors_robots?: boolean | null;
  etag_supported?: boolean | null;
  last_modified_supported?: boolean | null;
}

export interface RegistryLegal {
  robots_status?: string | null;
  terms_url?: string | null;
  license?: string | null;
  notes?: string | null;
}

export interface RegistryAdapter {
  name?: string | null;
  config?: Record<string, unknown> | null;
  degradation_path?: string | null;
}

/** 详情接口的 source 对象：列表项 + 详情专属字段 */
export interface RegistrySourceDetailItem extends RegistrySourceItem {
  alt_endpoints?: string[] | null;
  auth_notes?: string | null;
  rate_policy?: RegistryRatePolicy | null;
  legal?: RegistryLegal | null;
  adapter?: RegistryAdapter | null;
  evidence?: string[] | null;
  notes?: string | null;
  legacy_ep_id?: number | null;
  created_at?: string | null;
  status_changed_at?: string | null;
}

/** 六层身份：机构 / 发布主体 / 分组（信源层与渠道层取自 source 本身） */
export interface RegistryIdentityOrganization {
  organization_id?: string | null;
  display_name?: string | null;
  homepage?: string | null;
  independence_key?: string | null;
  source_count?: number | null;
  publisher_count?: number | null;
}

export interface RegistryIdentityPublisher {
  publisher_id?: string | null;
  display_name?: string | null;
  role?: string | null;
}

export interface RegistryGroupMember {
  source_id: string;
  display_name?: string | null;
}

export interface RegistryIdentityGroup {
  source_group_id?: string | null;
  reason?: string | null;
  members?: RegistryGroupMember[] | null;
}

export interface RegistryIdentity {
  organization?: RegistryIdentityOrganization | null;
  publisher?: RegistryIdentityPublisher | null;
  group?: RegistryIdentityGroup | null;
}

export interface RegistryProbeRun extends RegistryProbeSummary {
  probe_run_id?: number | null;
}

export interface RegistryStatusTransition {
  from?: string | null;
  to?: string | null;
  at?: string | null;
  by?: string | null;
  reason?: string | null;
}

export interface RegistryReviewItem {
  item_id: number;
  source_id?: string | null;
  display_name?: string | null;
  severity?: string | null;
  code?: string | null;
  message?: string | null;
  field?: string | null;
  state?: string | null;
  created_at?: string | null;
  reviewer?: string | null;
  review_result?: string | null;
}

export interface RegistryDriftEvent {
  drift_id?: number | null;
  source_id?: string | null;
  display_name?: string | null;
  kind?: string | null;
  /** 详情接口（契约 §2）使用 `at`；健康漂移列表（契约 §5）使用 `detected_at` */
  at?: string | null;
  detected_at?: string | null;
  detail?: Record<string, unknown> | null;
  before?: Record<string, unknown> | null;
  after?: Record<string, unknown> | null;
  severity?: string | null;
}

export interface RegistrySourceDetail {
  source: RegistrySourceDetailItem;
  identity?: RegistryIdentity | null;
  probes?: RegistryProbeRun[] | null;
  status_history?: RegistryStatusTransition[] | null;
  review_items?: RegistryReviewItem[] | null;
  drift_events?: RegistryDriftEvent[] | null;
}

/** POST /registry/sources/{id}/probe 的同步返回 */
export interface RegistryProbeResult {
  tested_at?: string | null;
  http_status?: number | null;
  dns_ok?: boolean | null;
  robots_status?: string | null;
  observed_format?: string | null;
  levels?: {
    official_entry_reachable?: boolean | null;
    endpoint_reachable?: boolean | null;
    sample_obtained?: boolean | null;
    sample_parsed?: boolean | null;
  } | null;
  sample_count?: number | null;
  text_chars?: number | null;
  date_available?: boolean | null;
  elapsed_ms?: number | null;
  bytes?: number | null;
  capability_score?: number | null;
  capability_class?: string | null;
  recommended_strategy?: string | null;
  failure?: { stage?: string | null; reason?: string | null } | string | null;
  issues?: string[] | null;
}

export interface RegistryProbeResponse {
  probe_run_id?: number | null;
  cached?: boolean;
  result?: RegistryProbeResult | null;
}

export interface RegistryProbePage {
  items: RegistryProbeRun[];
}

export interface RegistryHealthTotals {
  sources?: number;
  healthy?: number;
  degraded?: number;
  suspended?: number;
  dead?: number;
  probing?: number;
}

export interface RegistryHealthDomainRow {
  domain_category: string;
  sources: number;
  healthy?: number;
  degraded?: number;
}

export interface RegistryHealthOrgRow {
  organization_id: string;
  organization_name?: string | null;
  sources: number;
  failing: number;
  avg_quality?: number | null;
}

export interface RegistryHealthFailure {
  source_id: string;
  display_name?: string | null;
  consecutive_failures?: number | null;
  last_error?: string | null;
  backoff_until?: string | null;
}

export interface RegistryHealthOverview {
  generated_at?: string | null;
  totals?: RegistryHealthTotals | null;
  by_domain_category?: RegistryHealthDomainRow[] | null;
  by_organization?: RegistryHealthOrgRow[] | null;
  top_failures?: RegistryHealthFailure[] | null;
  drift_open?: number | null;
}

export interface RegistryDriftPage {
  items: RegistryDriftEvent[];
}

export interface RegistryOrganizationItem {
  organization_id: string;
  display_name?: string | null;
  country?: string | null;
  source_count?: number | null;
  publisher_count?: number | null;
  avg_quality?: number | null;
  domains?: string[] | null;
}

export interface RegistryImportSummary {
  total?: number;
  valid?: number;
  errors?: number;
  warnings?: number;
  duplicates?: number;
  identity_conflicts?: number;
  new?: number;
  updated?: number;
  skipped?: number;
}

export interface RegistryImportIssue {
  severity?: string | null;
  code?: string | null;
  candidate_id?: string | null;
  row_no?: number | null;
  field?: string | null;
  message?: string | null;
}

export interface RegistryImportPreviewRow {
  source_id?: string | null;
  display_name?: string | null;
  action?: string | null;
  diff?: Record<string, unknown> | null;
}

/** batch_id 由后端 `make_id("import", ...)` 生成，是字符串；此处两者皆容错 */
export type RegistryBatchId = string | number;

export interface RegistryImportDryRun {
  batch_id: RegistryBatchId;
  id?: number;
  status?: string | null;
  summary?: RegistryImportSummary | null;
  issues?: RegistryImportIssue[] | null;
  preview?: RegistryImportPreviewRow[] | null;
  probe_tasks?: number | null;
}

export interface RegistryImportCommitResult {
  batch_id: RegistryBatchId;
  status?: string | null;
  created?: number;
  updated?: number;
  skipped?: number;
  probe_queued?: number;
  review_queued?: number;
}

/**
 * 批次历史里 `summary` 直接落的是 diff_summary 原文：
 * `{summary: {...汇总...}, counts: {...}, merge_mode, create[], update[], skip[]}`。
 * 兼容后端可能直接扁平下发的形态，读取时用 batchSummary() 归一。
 */
export interface RegistryImportBatchSummary {
  summary?: RegistryImportSummary;
  counts?: Record<string, number>;
  merge_mode?: string;
  create?: string[];
  update?: string[];
  skip?: string[];
}

export interface RegistryImportBatch {
  batch_id: RegistryBatchId;
  id?: number;
  filename?: string | null;
  status?: string | null;
  summary?: RegistryImportSummary | RegistryImportBatchSummary | null;
  total_records?: number | null;
  accepted?: number | null;
  rejected?: number | null;
  warnings?: number | null;
  created_at?: string | null;
  committed_at?: string | null;
}

export interface RegistryImportBatchPage {
  items: RegistryImportBatch[];
}

export interface RegistryReviewSummaryData {
  open?: number;
  resolved_today?: number;
  by_code?: Record<string, number> | null;
}

export interface RegistryReviewQueuePage {
  items: RegistryReviewItem[];
  total: number;
}
