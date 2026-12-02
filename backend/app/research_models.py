"""
research_models.py —— v0.4 主动研究数据模型

设计要点：
  · 搜索是**有界**的：任务、计划、查询、结果四层都记录预算与终止条件；
  · 所有发现都能溯源：结果 → 查询 → 计划 → 任务 → 缺口 → 事件；
  · 证据独立性：`articles.source_identity` 标记"同一原始材料"（DOI/arXiv/转载组），
    独立来源数按 identity 分组计数，而不是按域名；
  · 信源发现沿用 Phase 1 结构（Publisher → Channel → Endpoint），候选先进 candidate 表，
    审核通过才写入正式信源库。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, utcnow


# ---------------------------------------------------------------- 搜索服务
class SearchProviderState(Base):
    __tablename__ = "search_providers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    kind: Mapped[str] = mapped_column(String(24), default="api")     # api/html/self_hosted/reader
    base_url: Mapped[str | None] = mapped_column(String(300))
    requires_credentials: Mapped[bool] = mapped_column(Boolean, default=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    daily_quota: Mapped[int] = mapped_column(Integer, default=100)
    used_today: Mapped[int] = mapped_column(Integer, default=0)
    cost_per_call: Mapped[float] = mapped_column(Float, default=0.0)   # 美元/次（多数为 0）
    status: Mapped[str] = mapped_column(String(20), default="UNKNOWN")
    # OK / NO_CREDENTIALS / ERROR / COOLDOWN / DISABLED
    last_error: Mapped[str | None] = mapped_column(String(300))
    last_ok_at: Mapped[datetime | None] = mapped_column(DateTime)
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    config: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchUsageLog(Base):
    __tablename__ = "search_usage_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(16), default="SEARCH")   # SEARCH/FETCH/AI
    provider: Mapped[str | None] = mapped_column(String(40))
    units: Mapped[int] = mapped_column(Integer, default=1)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    credits: Mapped[float] = mapped_column(Float, default=0.0)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


# ---------------------------------------------------------------- 任务
class SearchTask(Base):
    __tablename__ = "search_tasks"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    task_type: Mapped[str] = mapped_column(String(32), default="GAP_FILL", index=True)
    # PRIMARY_SOURCE / GAP_FILL / INDEPENDENT / FOLLOWUP / TOPIC / SOURCE_DISCOVERY / MANUAL
    mode: Mapped[str] = mapped_column(String(16), default="STANDARD")  # QUICK/STANDARD/DEEP/TRACKING
    target_event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    target_topic_id: Mapped[int | None] = mapped_column(Integer, index=True)
    target_gap_id: Mapped[str | None] = mapped_column(String(32), index=True)
    question: Mapped[str | None] = mapped_column(Text)
    priority: Mapped[int] = mapped_column(Integer, default=3, index=True)   # 0(P0)-6(P6)
    status: Mapped[str] = mapped_column(String(20), default="QUEUED", index=True)
    # QUEUED/RUNNING/PAUSED/COMPLETED/FAILED/CANCELLED/BUDGET_EXHAUSTED
    budget_limit: Mapped[float] = mapped_column(Float, default=5.0)      # credits
    actual_cost: Mapped[float] = mapped_column(Float, default=0.0)
    max_iterations: Mapped[int] = mapped_column(Integer, default=3)
    current_iteration: Mapped[int] = mapped_column(Integer, default=0)
    queries_used: Mapped[int] = mapped_column(Integer, default=0)
    pages_fetched: Mapped[int] = mapped_column(Integer, default=0)
    new_articles: Mapped[int] = mapped_column(Integer, default=0)
    new_evidence: Mapped[int] = mapped_column(Integer, default=0)
    gaps_resolved: Mapped[int] = mapped_column(Integer, default=0)
    params: Mapped[dict | None] = mapped_column(JSON)
    summary: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # v0.4.1 状态机
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    paused_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime)
    # v0.4.2 事务与部分失败语义
    partial_failure: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    failed_steps: Mapped[list | None] = mapped_column(JSON)

    __table_args__ = (Index("ix_task_status_priority", "status", "priority"),)


class SearchPlan(Base):
    __tablename__ = "search_plans"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    plan_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, default=1)
    goal: Mapped[str | None] = mapped_column(Text)
    claims_to_verify: Mapped[list | None] = mapped_column(JSON)
    target_types: Mapped[list | None] = mapped_column(JSON)
    priority_domains: Mapped[list | None] = mapped_column(JSON)
    priority_orgs: Mapped[list | None] = mapped_column(JSON)
    keywords_zh: Mapped[list | None] = mapped_column(JSON)
    keywords_en: Mapped[list | None] = mapped_column(JSON)
    keywords_local: Mapped[list | None] = mapped_column(JSON)
    date_from: Mapped[str | None] = mapped_column(String(20))
    date_to: Mapped[str | None] = mapped_column(String(20))
    exclude: Mapped[list | None] = mapped_column(JSON)
    max_queries: Mapped[int] = mapped_column(Integer, default=5)
    max_pages: Mapped[int] = mapped_column(Integer, default=6)
    budget: Mapped[float] = mapped_column(Float, default=2.0)
    success_criteria: Mapped[str | None] = mapped_column(Text)
    stop_criteria: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(String(80))
    credits: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchQuery(Base):
    __tablename__ = "search_queries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    query_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    plan_id: Mapped[str | None] = mapped_column(String(32), index=True)
    iteration: Mapped[int] = mapped_column(Integer, default=1)
    provider: Mapped[str | None] = mapped_column(String(40))
    query: Mapped[str] = mapped_column(String(400), nullable=False)
    query_norm: Mapped[str | None] = mapped_column(String(400), index=True)
    language: Mapped[str | None] = mapped_column(String(12))
    include_domains: Mapped[list | None] = mapped_column(JSON)
    exclude_domains: Mapped[list | None] = mapped_column(JSON)
    max_results: Mapped[int] = mapped_column(Integer, default=10)
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    results_count: Mapped[int] = mapped_column(Integer, default=0)
    valid_results: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(400))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime)


class SearchResult(Base):
    __tablename__ = "search_results"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    result_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    query_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    task_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    title: Mapped[str | None] = mapped_column(String(400))
    url: Mapped[str] = mapped_column(String(800), nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(String(800), index=True)
    snippet: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(40))
    rank: Mapped[int] = mapped_column(Integer, default=0)
    published_at: Mapped[str | None] = mapped_column(String(30))
    date_confidence: Mapped[str] = mapped_column(String(12), default="UNKNOWN")
    domain: Mapped[str | None] = mapped_column(String(120), index=True)
    content_type: Mapped[str | None] = mapped_column(String(20))
    accessible: Mapped[str | None] = mapped_column(String(16))
    relevance_score: Mapped[float | None] = mapped_column(Float)
    quality_score: Mapped[float | None] = mapped_column(Float)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    is_duplicate: Mapped[bool] = mapped_column(Boolean, default=False)
    decision: Mapped[str] = mapped_column(String(12), default="PENDING", index=True)
    # ACCEPT / REJECT / SKIP
    reject_reason: Mapped[str | None] = mapped_column(String(200))
    article_id: Mapped[int | None] = mapped_column(Integer, index=True)
    extraction_status: Mapped[str | None] = mapped_column(String(24))
    failure_reason: Mapped[str | None] = mapped_column(String(300))
    extra: Mapped[dict | None] = mapped_column(JSON)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 缺口
class ResearchGap(Base):
    __tablename__ = "research_gaps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gap_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    topic_id: Mapped[int | None] = mapped_column(Integer, index=True)
    gap_type: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    why_matters: Mapped[str | None] = mapped_column(Text)
    existing_evidence: Mapped[list | None] = mapped_column(JSON)
    attempts: Mapped[list | None] = mapped_column(JSON)
    priority: Mapped[int] = mapped_column(Integer, default=3, index=True)
    expected_sources: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(28), default="OPEN", index=True)
    last_searched_at: Mapped[datetime | None] = mapped_column(DateTime)
    resolved_by_article_id: Mapped[int | None] = mapped_column(Integer)
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolution_detail: Mapped[str | None] = mapped_column(Text)
    status_reason: Mapped[str | None] = mapped_column(String(400))
    evidence_article_ids: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_gap_event_status", "event_id", "status"),)


class EvidenceDiscovery(Base):
    __tablename__ = "evidence_discoveries"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    gap_id: Mapped[str | None] = mapped_column(String(32), index=True)
    task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    article_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    evidence_class: Mapped[str | None] = mapped_column(String(28))
    final_evidence_class: Mapped[str | None] = mapped_column(String(28), index=True)
    claim_id: Mapped[str | None] = mapped_column(String(32))
    snippet: Mapped[str | None] = mapped_column(Text)
    raw_quote: Mapped[str | None] = mapped_column(Text)
    quote_match_kind: Mapped[str | None] = mapped_column(String(24))
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    content_digest: Mapped[str | None] = mapped_column(String(64))
    verification_status: Mapped[str | None] = mapped_column(String(32))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    independent_group: Mapped[str | None] = mapped_column(String(64))
    contribution_note: Mapped[str | None] = mapped_column(String(600))
    judged_by: Mapped[str | None] = mapped_column(String(24))
    discovery_type: Mapped[str] = mapped_column(String(28), default="NEW_EVIDENCE")
    # PRIMARY_SOURCE / NEW_EVIDENCE / INDEPENDENT_EVIDENCE / CORRECTION / CONFLICT / FOLLOWUP
    independence_group: Mapped[str | None] = mapped_column(String(64), index=True)
    is_independent: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


# ---------------------------------------------------------------- 信源发现
class SourceCandidate(Base):
    __tablename__ = "source_candidates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(160), index=True)
    homepage: Mapped[str | None] = mapped_column(String(400))
    country: Mapped[str | None] = mapped_column(String(60))
    domain_field: Mapped[str | None] = mapped_column(String(80))     # 领域
    source_tier: Mapped[str | None] = mapped_column(String(4))       # 一手/二手等级
    discovered_from: Mapped[str | None] = mapped_column(String(64))  # TASK/EVENT/ARTICLE/MANUAL
    discovered_ref: Mapped[str | None] = mapped_column(String(64))   # event_id / task_id
    reason: Mapped[str | None] = mapped_column(Text)
    evidence_value: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), default="DISCOVERED", index=True)
    verification_log: Mapped[list | None] = mapped_column(JSON)
    quality_score: Mapped[float | None] = mapped_column(Float)
    duplicate_of: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SourceCandidateChannel(Base):
    __tablename__ = "source_candidate_channels"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    candidate_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    url: Mapped[str] = mapped_column(String(600), nullable=False)
    kind: Mapped[str] = mapped_column(String(24), default="WEB")   # RSS/ATOM/API/WEB/PAPER/DATA
    name: Mapped[str | None] = mapped_column(String(200))
    reachable: Mapped[bool | None] = mapped_column(Boolean)
    items_found: Mapped[int | None] = mapped_column(Integer)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    note: Mapped[str | None] = mapped_column(String(300))


class SourceQualityHistory(Base):
    __tablename__ = "source_quality_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pub_id: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    window_days: Mapped[int] = mapped_column(Integer, default=30)
    articles: Mapped[int] = mapped_column(Integer, default=0)
    valid_rate: Mapped[float | None] = mapped_column(Float)
    extract_rate: Mapped[float | None] = mapped_column(Float)
    high_value_ratio: Mapped[float | None] = mapped_column(Float)
    original_ratio: Mapped[float | None] = mapped_column(Float)
    evidence_contributions: Mapped[int] = mapped_column(Integer, default=0)
    new_events: Mapped[int] = mapped_column(Integer, default=0)
    updates_contributed: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_ratio: Mapped[float | None] = mapped_column(Float)
    stability: Mapped[float | None] = mapped_column(Float)
    ai_cost: Mapped[float] = mapped_column(Float, default=0.0)
    static_score: Mapped[float | None] = mapped_column(Float)
    dynamic_score: Mapped[float | None] = mapped_column(Float)
    topic_relevance: Mapped[float | None] = mapped_column(Float)
    suggestion: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ResearchReport(Base):
    __tablename__ = "research_reports"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    report_id: Mapped[str] = mapped_column(String(32), unique=True, nullable=False, index=True)
    task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    topic_id: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str | None] = mapped_column(String(300))
    question: Mapped[str | None] = mapped_column(Text)
    sections: Mapped[dict | None] = mapped_column(JSON)
    markdown: Mapped[str | None] = mapped_column(Text)
    credits: Mapped[float] = mapped_column(Float, default=0.0)
    taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    review_status: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ResearchTaskEvent(Base):
    __tablename__ = "research_task_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    from_status: Mapped[str | None] = mapped_column(String(24))
    to_status: Mapped[str] = mapped_column(String(24), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(400))
    actor: Mapped[str | None] = mapped_column(String(24), default="system")
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class BudgetLedger(Base):
    __tablename__ = "budget_ledger"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    reservation_id: Mapped[str | None] = mapped_column(String(48), index=True)
    task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    kind: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str | None] = mapped_column(String(40))
    estimated: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    reserved: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    actual: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    released: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    settled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    ok: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    detail: Mapped[str | None] = mapped_column(String(400))
    at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SearchQueryCache(Base):
    __tablename__ = "search_query_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    query: Mapped[str | None] = mapped_column(String(400))
    provider: Mapped[str | None] = mapped_column(String(40))
    hits: Mapped[int] = mapped_column(Integer, default=0)
    payload: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

