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

export interface Page<T> { items: T[]; total: number; page: number; size: number; pages: number }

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
  unknown_date?: number;
  future_date?: number;
}

export interface HomeBrief {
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
  brief?: { last_date: string | null; last_generated_at: string | null; ai_status: string | null };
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
  independent_source_count: number;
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
}

export interface EventTimelineNode {
  at: string; kind: string; label: string; precision?: string; title: string | null;
  source?: string | null; article_id?: number | null; is_backfill?: boolean;
  is_material?: boolean; evidence?: number[];
}

export interface EventArticleView {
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
  first_reported_at: string | null; last_updated_at: string | null;
  last_material_update_at: string | null;
  article_count: number; independent_source_count: number; update_count: number;
  material_update_count: number; claim_count: number;
  review_status: string; locked_by_user: boolean; clustering_version: string | null;
  overview: {
    title: string | null; one_liner: string | null; domain: string | null;
    event_type_label: string; status: string; importance: number | null;
    personal_relevance: number | null; occurred_at: string | null;
    occurred_precision: string; last_material_update_at: string | null;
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
