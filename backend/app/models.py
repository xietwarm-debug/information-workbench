"""
models.py —— 数据模型

两层结构（任务书 §7 强制）：
A. Phase 1 镜像层（publisher / channel / endpoint / adapter / evidence）
   —— 保留 Phase 1 的稳定 ID 与语义，导入模块可幂等更新；运行时**不修改**其原始字段，
      只维护独立的运行时计数（runtime_* 前缀字段）。
B. 运行时层（subscriptions / articles / …）
   —— 本系统自己产生的数据（订阅、采集、AI 分析、用户状态、简报、笔记）。

关键约束：
- 发布时间(published_at) 与采集时间(collected_at/discovered_at) 严格分离；未知就是 NULL。
- 原始 Phase 1 状态(endpoint.status) 与运行时采集健康状态(collection_state) 分离。
- 一切关联使用 Phase 1 的稳定 ID（pub_id / ch_id / ep_id）。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ============================================================ A. Phase 1 镜像层
class Publisher(Base):
    __tablename__ = "publisher"
    pub_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    name_local: Mapped[str | None] = mapped_column(String(300))
    type: Mapped[str | None] = mapped_column(String(60))
    country: Mapped[str | None] = mapped_column(String(80))
    region: Mapped[str | None] = mapped_column(String(40))
    lang: Mapped[str | None] = mapped_column(String(40))
    homepage: Mapped[str | None] = mapped_column(String(500))
    domain: Mapped[str | None] = mapped_column(String(60))
    second_domains: Mapped[str | None] = mapped_column(String(300))
    subdomain: Mapped[str | None] = mapped_column(String(120))
    background: Mapped[str | None] = mapped_column(Text)
    interest_note: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(40))
    n_channels: Mapped[int] = mapped_column(Integer, default=0)
    n_endpoints: Mapped[int] = mapped_column(Integer, default=0)
    n_verified_channels: Mapped[int] = mapped_column(Integer, default=0)
    n_manual_channels: Mapped[int] = mapped_column(Integer, default=0)
    tier_top: Mapped[str | None] = mapped_column(String(4))
    score: Mapped[float | None] = mapped_column(Float)
    best_channel: Mapped[str | None] = mapped_column(String(300))
    best_channel_score: Mapped[float | None] = mapped_column(Float)
    publisher_status: Mapped[str | None] = mapped_column(String(40))
    homepage_status: Mapped[str | None] = mapped_column(String(40))
    homepage_checked_at: Mapped[str | None] = mapped_column(String(40))
    evidence: Mapped[str | None] = mapped_column(Text)
    # 运行时（导入器写入，Phase 1 没有）
    imported_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)

    channels: Mapped[list["Channel"]] = relationship(back_populates="publisher")

    __table_args__ = (Index("ix_publisher_domain", "domain"), Index("ix_publisher_region", "region"),
                      Index("ix_publisher_score", "score"), Index("ix_publisher_type", "type"))


class Channel(Base):
    __tablename__ = "channel"
    ch_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    pub_id: Mapped[str] = mapped_column(ForeignKey("publisher.pub_id", ondelete="CASCADE"),
                                        nullable=False, index=True)
    pub_name: Mapped[str | None] = mapped_column(String(300))
    channel_name: Mapped[str] = mapped_column(String(400), nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(40))
    url: Mapped[str | None] = mapped_column(String(800))
    lang: Mapped[str | None] = mapped_column(String(40))
    tier: Mapped[str] = mapped_column(String(4), nullable=False)
    tier_reason: Mapped[str | None] = mapped_column(Text)
    update_freq: Mapped[str | None] = mapped_column(String(20))
    access: Mapped[str | None] = mapped_column(String(20))
    domain: Mapped[str | None] = mapped_column(String(60), index=True)
    subdomain: Mapped[str | None] = mapped_column(String(120))
    n_endpoints: Mapped[int] = mapped_column(Integer, default=0)
    n_ok_endpoints: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str | None] = mapped_column(String(40))
    s_original: Mapped[float | None] = mapped_column(Float)
    s_authority: Mapped[float | None] = mapped_column(Float)
    s_update: Mapped[float | None] = mapped_column(Float)
    s_verifiable: Mapped[float | None] = mapped_column(Float)
    s_unique: Mapped[float | None] = mapped_column(Float)
    s_collect: Mapped[float | None] = mapped_column(Float)
    s_stability: Mapped[float | None] = mapped_column(Float)
    s_access: Mapped[float | None] = mapped_column(Float)
    score: Mapped[float | None] = mapped_column(Float, index=True)
    latest_item: Mapped[str | None] = mapped_column(String(40))

    publisher: Mapped[Publisher] = relationship(back_populates="channels")
    endpoints: Mapped[list["Endpoint"]] = relationship(back_populates="channel")


class Endpoint(Base):
    __tablename__ = "endpoint"
    ep_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    ch_id: Mapped[str] = mapped_column(ForeignKey("channel.ch_id", ondelete="CASCADE"),
                                       nullable=False, index=True)
    pub_id: Mapped[str | None] = mapped_column(String(16), index=True)
    pub_name: Mapped[str | None] = mapped_column(String(300))
    channel_name: Mapped[str | None] = mapped_column(String(400))
    kind: Mapped[str] = mapped_column(String(10), nullable=False)   # rss / api / listing / homepage
    url: Mapped[str] = mapped_column(String(1000), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(60))
    tier: Mapped[str | None] = mapped_column(String(4))
    access: Mapped[str | None] = mapped_column(String(20))
    update_freq: Mapped[str | None] = mapped_column(String(20))
    adapter_hint: Mapped[str | None] = mapped_column(String(300))
    # Phase 1 原始验证结果（不可被运行时改写）
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    status_reason: Mapped[str | None] = mapped_column(Text)
    http_status: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(120))
    item_count: Mapped[int | None] = mapped_column(Integer)
    latest_item: Mapped[str | None] = mapped_column(String(40))
    checked_at: Mapped[str | None] = mapped_column(String(40))
    # 运行时采集健康状态（与上面严格分离）
    collection_state: Mapped[str] = mapped_column(String(30), default="NOT_VERIFIED")
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_error: Mapped[str | None] = mapped_column(Text)
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(120))
    cursor: Mapped[str | None] = mapped_column(String(300))     # API 增量游标

    channel: Mapped[Channel] = relationship(back_populates="endpoints")

    __table_args__ = (UniqueConstraint("url", "kind", name="uq_endpoint_url_kind"),
                      Index("ix_endpoint_state", "collection_state"))


class Adapter(Base):
    __tablename__ = "adapter"
    adapter_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ep_id: Mapped[str] = mapped_column(ForeignKey("endpoint.ep_id", ondelete="CASCADE"),
                                       nullable=False, index=True)
    pub_id: Mapped[str | None] = mapped_column(String(16))
    type: Mapped[str | None] = mapped_column(String(40))
    spec: Mapped[str | None] = mapped_column(String(400))
    status: Mapped[str | None] = mapped_column(String(20))
    effort: Mapped[str | None] = mapped_column(String(20))


class Evidence(Base):
    __tablename__ = "evidence"
    ev_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    entity_type: Mapped[str | None] = mapped_column(String(20), index=True)
    entity_id: Mapped[str | None] = mapped_column(String(24), index=True)
    source_url: Mapped[str | None] = mapped_column(String(1000))
    claim: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[str | None] = mapped_column(String(40))
    note: Mapped[str | None] = mapped_column(Text)


# ============================================================ B. 运行时层
class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ep_id: Mapped[str] = mapped_column(ForeignKey("endpoint.ep_id", ondelete="CASCADE"),
                                      nullable=False, unique=True)
    ch_id: Mapped[str | None] = mapped_column(String(16), index=True)
    pub_id: Mapped[str | None] = mapped_column(String(16), index=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    frequency_minutes: Mapped[int] = mapped_column(Integer, default=360)
    priority: Mapped[int] = mapped_column(Integer, default=100)   # 数字越小越优先
    collector: Mapped[str | None] = mapped_column(String(20))     # rss / api / html
    adapter: Mapped[str | None] = mapped_column(String(60))       # api/html 适配器名
    config: Mapped[dict | None] = mapped_column(JSON)             # 适配器参数（选择器等）
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    note: Mapped[str | None] = mapped_column(Text)


class Article(Base):
    __tablename__ = "articles"
    article_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pub_id: Mapped[str | None] = mapped_column(String(16), index=True)
    ch_id: Mapped[str | None] = mapped_column(String(16), index=True)
    ep_id: Mapped[str | None] = mapped_column(String(16), index=True)
    original_url: Mapped[str] = mapped_column(String(1200), nullable=False)
    canonical_url: Mapped[str | None] = mapped_column(String(1200), index=True)
    original_title: Mapped[str | None] = mapped_column(String(800))
    title_zh: Mapped[str | None] = mapped_column(String(800))
    original_language: Mapped[str | None] = mapped_column(String(20))
    published_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)  # 未知则 NULL
    updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    collected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    raw_content: Mapped[str | None] = mapped_column(Text)
    clean_content: Mapped[str | None] = mapped_column(Text)
    summary_zh: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    content_type: Mapped[str | None] = mapped_column(String(40))
    source_tier: Mapped[str | None] = mapped_column(String(4), index=True)
    primary_domain: Mapped[str | None] = mapped_column(String(60), index=True)
    secondary_domains: Mapped[str | None] = mapped_column(String(300))
    # v0.6.2（UI-01）：站点主机与研究领域**分列**。primary_domain 只放受控研究领域
    # （`app.registry.domain_taxonomy.LEGAL_DOMAINS`），主机（registrable domain）放这里。
    # 列由 alembic `0014_v062_fulltext` / `fulltext_backfill.ensure_schema()` 建；
    # 这里补映射只是为了 ORM 能读写它（不再用裸 SQL 绕）。
    source_host: Mapped[str | None] = mapped_column(String(160), index=True)
    # v0.6.2（Phase D）：正文完整性六态（FULLTEXT/PARTIAL/SUMMARY/STRUCTURED/
    # METADATA/MISSING）。列由 alembic 0014 建；这里必须有 ORM 映射，
    # 否则 `art.content_grade = X` 会被 SQLAlchemy 静默丢弃（审计新问题 2 的根因）。
    content_grade: Mapped[str | None] = mapped_column(String(16), index=True)
    source_metadata: Mapped[dict | None] = mapped_column(JSON)
    # ---- v0.4：发现溯源（主动搜索导入的文章必须能追溯来源与原因）
    discovery_method: Mapped[str | None] = mapped_column(String(24), default="SUBSCRIPTION")
    search_task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    search_query_id: Mapped[str | None] = mapped_column(String(32))
    search_provider: Mapped[str | None] = mapped_column(String(40))
    original_source_id: Mapped[str | None] = mapped_column(String(64))
    acquisition_reason: Mapped[str | None] = mapped_column(String(300))
    target_event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    evidence_gap_id: Mapped[str | None] = mapped_column(String(32))
    search_discovered_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ---- v0.4.1：搜索→文章→证据链路状态
    search_result_id: Mapped[str | None] = mapped_column(String(32), index=True)
    published_at_source: Mapped[str | None] = mapped_column(String(24))
    published_precision: Mapped[str | None] = mapped_column(String(16), default="UNKNOWN")
    published_at_note: Mapped[str | None] = mapped_column(String(200))
    acquisition_pipeline_state: Mapped[str | None] = mapped_column(String(24))
    pipeline_state_note: Mapped[str | None] = mapped_column(String(300))
    # ---- v0.4：证据独立性（同一原始材料只算一个独立来源）
    source_identity: Mapped[str | None] = mapped_column(String(64), index=True)
    source_identity_kind: Mapped[str | None] = mapped_column(String(24))
    extraction_status: Mapped[str] = mapped_column(String(20), default="PENDING")
    # ok / partial / failed / skipped
    processing_status: Mapped[str] = mapped_column(String(20), default="NEW")
    # NEW / FILTERED / ANALYZED / FAILED
    duplicate_of: Mapped[int | None] = mapped_column(Integer, index=True)
    relation_group: Mapped[str | None] = mapped_column(String(40), index=True)

    # ---------------- v0.2.1：价值体系（内容类型 × 领域 是两个独立维度）
    content_kind: Mapped[str | None] = mapped_column(String(24), index=True)
    # MAJOR_EVENT / POLICY / ECON_DATA / SCIENCE / TECH_RELEASE / BUSINESS /
    # PAPER / DATASET / ROUTINE / EVENT_PROMO / MARKETING / OTHER
    value_tier: Mapped[str | None] = mapped_column(String(2), index=True)
    # S / A / B / C / D / U
    global_importance: Mapped[float | None] = mapped_column(Float, index=True)
    domain_importance: Mapped[float | None] = mapped_column(Float)
    completeness: Mapped[float | None] = mapped_column(Float)
    rule_confidence: Mapped[float | None] = mapped_column(Float)
    assess_method: Mapped[str | None] = mapped_column(String(20))     # rule / rule+ai
    assessed_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ---------------- v0.2.1：时间模型
    time_state: Mapped[str | None] = mapped_column(String(16), index=True)
    # NEW / UPDATED / BACKFILL / UNKNOWN_DATE / FUTURE_DATE / DATE_CONFLICT
    time_state_reason: Mapped[str | None] = mapped_column(String(300))
    scheduled_publish_at: Mapped[datetime | None] = mapped_column(DateTime)

    # ---------------- v0.2.1：语言识别（记录方法与置信度）
    lang_method: Mapped[str | None] = mapped_column(String(20))
    lang_confidence: Mapped[float | None] = mapped_column(Float)

    # ---------------- v0.2.1：机构领域 / 渠道领域 与内容领域分离保存
    publisher_domain: Mapped[str | None] = mapped_column(String(60))
    channel_domain: Mapped[str | None] = mapped_column(String(60))
    domain_method: Mapped[str | None] = mapped_column(String(16))       # content / inherited / unknown
    domain_confidence: Mapped[float | None] = mapped_column(Float)
    topic_tags: Mapped[str | None] = mapped_column(String(300))

    # ---------------- v0.2.2：AI 分析层级与"已核实"标记
    ai_level: Mapped[int | None] = mapped_column(Integer, default=0)     # 0 / 2 / 3
    ai_verified: Mapped[bool | None] = mapped_column(Boolean, index=True)
    ai_verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    ai_fields_locked: Mapped[str | None] = mapped_column(String(200))

    __table_args__ = (UniqueConstraint("ep_id", "original_url", name="uq_article_ep_url"),
                      Index("ix_article_time", "published_at", "collected_at"))


class ArticleAnalysis(Base):
    __tablename__ = "article_analysis"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id", ondelete="CASCADE"),
                                           nullable=False, index=True)
    summary_one_line: Mapped[str | None] = mapped_column(Text)
    key_facts: Mapped[list | None] = mapped_column(JSON)
    key_numbers: Mapped[list | None] = mapped_column(JSON)
    entities: Mapped[list | None] = mapped_column(JSON)
    why_matters: Mapped[str | None] = mapped_column(Text)
    potential_impact: Mapped[str | None] = mapped_column(Text)
    uncertainties: Mapped[str | None] = mapped_column(Text)
    evidence_quotes: Mapped[list | None] = mapped_column(JSON)
    # 评分（可解释）
    impact_scope: Mapped[float | None] = mapped_column(Float)
    novelty: Mapped[float | None] = mapped_column(Float)
    evidence_value: Mapped[float | None] = mapped_column(Float)
    long_term_impact: Mapped[float | None] = mapped_column(Float)
    uniqueness: Mapped[float | None] = mapped_column(Float)
    timeliness: Mapped[float | None] = mapped_column(Float)
    user_relevance: Mapped[float | None] = mapped_column(Float)
    importance_score: Mapped[float | None] = mapped_column(Float, index=True)
    # v0.2.1：全球重要性与专业重要性分开（不允许只用一个总分）
    global_importance: Mapped[float | None] = mapped_column(Float, index=True)
    domain_importance: Mapped[float | None] = mapped_column(Float)
    completeness: Mapped[float | None] = mapped_column(Float)
    value_tier: Mapped[str | None] = mapped_column(String(2), index=True)
    analysis_level: Mapped[int | None] = mapped_column(Integer)   # 2=基础 3=深度 4=简报
    score_reason: Mapped[str | None] = mapped_column(Text)
    confidence: Mapped[float | None] = mapped_column(Float)
    needs_verification: Mapped[bool] = mapped_column(Boolean, default=False)
    # 分类
    category: Mapped[str | None] = mapped_column(String(60), index=True)
    subcategory: Mapped[str | None] = mapped_column(String(120))
    topics: Mapped[list | None] = mapped_column(JSON)
    content_kind: Mapped[str | None] = mapped_column(String(40))
    classification_reason: Mapped[str | None] = mapped_column(Text)
    # 溯源
    model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(20))
    # 分析时所依据的正文指纹：用于判断"正文是否发生实质变化、是否需要重新分析"
    content_hash: Mapped[str | None] = mapped_column(String(64), index=True)
    analyzed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)


class CollectionJob(Base):
    __tablename__ = "collection_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ep_id: Mapped[str | None] = mapped_column(String(16), index=True)
    ch_id: Mapped[str | None] = mapped_column(String(16))
    collector: Mapped[str | None] = mapped_column(String(20))
    trigger: Mapped[str | None] = mapped_column(String(20))       # manual / scheduler / retry
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(20), default="RUNNING")
    # RUNNING / SUCCESS / EMPTY / FAILED / SKIPPED
    http_status: Mapped[int | None] = mapped_column(Integer)
    fetched: Mapped[int] = mapped_column(Integer, default=0)
    new_articles: Mapped[int] = mapped_column(Integer, default=0)
    duplicates: Mapped[int] = mapped_column(Integer, default=0)
    extracted: Mapped[int] = mapped_column(Integer, default=0)
    error_type: Mapped[str | None] = mapped_column(String(40))
    error_message: Mapped[str | None] = mapped_column(Text)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    detail: Mapped[dict | None] = mapped_column(JSON)


class EndpointStatusHistory(Base):
    __tablename__ = "endpoint_status_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    ep_id: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    state: Mapped[str] = mapped_column(String(30), nullable=False)
    http_status: Mapped[int | None] = mapped_column(Integer)
    reason: Mapped[str | None] = mapped_column(Text)
    checked_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)


class DailyBrief(Base):
    __tablename__ = "daily_briefs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    brief_date: Mapped[str] = mapped_column(String(10), unique=True, index=True)   # YYYY-MM-DD
    generated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    window_start: Mapped[datetime | None] = mapped_column(DateTime)
    window_end: Mapped[datetime | None] = mapped_column(DateTime)
    top_changes: Mapped[list | None] = mapped_column(JSON)
    domain_updates: Mapped[dict | None] = mapped_column(JSON)
    watchlist: Mapped[list | None] = mapped_column(JSON)
    personal: Mapped[list | None] = mapped_column(JSON)
    narrative_zh: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[dict | None] = mapped_column(JSON)
    model: Mapped[str | None] = mapped_column(String(80))
    ai_status: Mapped[str] = mapped_column(String(20), default="RULE_ONLY")
    # RULE_ONLY / AI_ENHANCED / FAILED
    taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    review_status: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)


class Topic(Base):
    __tablename__ = "topics"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    include_keywords: Mapped[list | None] = mapped_column(JSON)
    exclude_keywords: Mapped[list | None] = mapped_column(JSON)
    domains: Mapped[list | None] = mapped_column(JSON)
    regions: Mapped[list | None] = mapped_column(JSON)
    pub_ids: Mapped[list | None] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    note: Mapped[str | None] = mapped_column(Text)


class TopicMatch(Base):
    __tablename__ = "topic_matches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    topic_id: Mapped[int] = mapped_column(ForeignKey("topics.id", ondelete="CASCADE"), index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id", ondelete="CASCADE"),
                                           index=True)
    matched_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reason: Mapped[str | None] = mapped_column(String(300))
    __table_args__ = (UniqueConstraint("topic_id", "article_id", name="uq_topic_article"),)


class UserArticleState(Base):
    __tablename__ = "user_article_state"
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id", ondelete="CASCADE"),
                                           primary_key=True)
    read: Mapped[bool] = mapped_column(Boolean, default=False)
    read_later: Mapped[bool] = mapped_column(Boolean, default=False)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    not_interested: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class Note(Base):
    __tablename__ = "notes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_id: Mapped[int | None] = mapped_column(ForeignKey("articles.article_id",
                                                            ondelete="CASCADE"), index=True)
    title: Mapped[str | None] = mapped_column(String(400))
    content: Mapped[str | None] = mapped_column(Text)
    archived_to: Mapped[str | None] = mapped_column(String(1000))
    exported_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PublisherAlias(Base):
    __tablename__ = "publisher_alias"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    alias: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    pub_id: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    source: Mapped[str | None] = mapped_column(String(60))
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    note: Mapped[str | None] = mapped_column(Text)


class AiUsageLog(Base):
    __tablename__ = "ai_usage_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    called_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    task: Mapped[str] = mapped_column(String(30))       # classify / translate / summarize / score / brief
    model: Mapped[str | None] = mapped_column(String(80))
    article_id: Mapped[int | None] = mapped_column(Integer)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    credits: Mapped[float | None] = mapped_column(Float)      # 反代真实 credit（非估算）
    stage: Mapped[int | None] = mapped_column(Integer)        # 2=L2 基础 / 3=L3 深度 / 4=简报
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(Text)


class ArticleAnalysisStage(Base):
    """L2 / L3 分阶段的分析状态与缓存元数据（两者互不影响）"""
    __tablename__ = "article_analysis_stage"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    stage: Mapped[int] = mapped_column(Integer, nullable=False)     # 2 / 3
    status: Mapped[str] = mapped_column(String(16), default="PENDING", nullable=False)
    # PENDING / RUNNING / DONE / FAILED / SKIPPED（SKIPPED = 不值得跑，例如 D 级不跑 L3）
    model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[float] = mapped_column(Float, default=0.0)
    credits: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(String(400))
    updated_at: Mapped[datetime | None] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("article_id", "stage", name="uq_analysis_stage"),
                      Index("ix_analysis_stage_status", "stage", "status"))


class CandidatePublisher(Base):
    __tablename__ = "candidate_publishers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    homepage: Mapped[str | None] = mapped_column(String(500))
    discovered_via: Mapped[str | None] = mapped_column(String(60))   # citation / gap / feed-discovery
    evidence: Mapped[str | None] = mapped_column(Text)
    domain: Mapped[str | None] = mapped_column(String(60))
    status: Mapped[str] = mapped_column(String(20), default="NEW")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class AppSetting(Base):
    __tablename__ = "app_settings"
    key: Mapped[str] = mapped_column(String(80), primary_key=True)
    value: Mapped[dict | None] = mapped_column(JSON)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class ImportMeta(Base):
    __tablename__ = "import_meta"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    table_name: Mapped[str] = mapped_column(String(40), unique=True)
    rows_in_source: Mapped[int] = mapped_column(Integer, default=0)
    rows_imported: Mapped[int] = mapped_column(Integer, default=0)
    source_checksum: Mapped[str | None] = mapped_column(String(64))
    imported_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

# v0.3 事件模型（导入以注册到 Base.metadata）
from . import event_models  # noqa: E402,F401

# v0.4 主动研究模型（导入以注册到 Base.metadata）
from . import research_models  # noqa: E402,F401

# v0.5 弱信号与机会发现模型（导入以注册到 Base.metadata）
from . import signal_models  # noqa: E402,F401

# v0.6 信源治理模型（导入以注册到 Base.metadata）
from .registry import models as _registry_models  # noqa: E402,F401
