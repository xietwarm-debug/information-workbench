export type Tier = "L1" | "L2" | "L3" | "L4" | "L5";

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
}

export interface ArticleDetail extends Omit<ArticleCard, "publisher"> {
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
}

export interface Page<T> { items: T[]; total: number; page: number; size: number; pages: number }

export interface Facet { value: string; count: number }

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

export interface Brief {
  brief_date: string; generated_at: string;
  window: { start: string | null; end: string | null };
  top_changes: ArticleCard[];
  domain_updates: Record<string, ArticleCard[]>;
  watchlist: ArticleCard[];
  personal: ArticleCard[];
  narrative_zh: string | null;
  stats: Record<string, number>;
  ai_status: string; model: string | null;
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
  ai: { calls_by_task: Record<string, number>; failures: number; usage: Record<string, unknown> };
}

export interface Job {
  id: number; ep_id: string | null; collector: string | null; trigger: string | null;
  status: string; started_at: string | null; finished_at: string | null;
  http_status: number | null; fetched: number; new_articles: number;
  duplicates: number; extracted: number; error_type: string | null;
  error_message: string | null; duration_ms: number | null;
}
