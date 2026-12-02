"""
signal_models.py —— v0.5 弱信号与机会发现数据模型（Stage D §12）

核心原则：
  1. 弱信号（WeakSignal）与已证实事件事实（EventClaim）严格分层，绝不把早期线索伪装为定论；
  2. 同时记录正向支撑证据（SignalEvidenceLink）与反向证伪证据（SignalCounterEvidence）；
  3. 机会假设（OpportunityHypothesisRow）严格定性表达痛点、触发因素、证据缺口与证伪条件，
     严禁编造 TAM / ROI / 营收预测 / 成功概率；
  4. 所有非空列均声明 server_default，兼容原生 SQL 与 Alembic 在线迁移。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, utcnow


class WeakSignal(Base):
    """早期弱信号实体（支持生命周期演进、8维可解释评分与去偏置遥测）"""

    __tablename__ = "weak_signals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[str] = mapped_column(String(28), unique=True, nullable=False, index=True)
    concept_key: Mapped[str] = mapped_column(String(180), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    summary: Mapped[str | None] = mapped_column(Text)

    signal_kind: Mapped[str] = mapped_column(
        String(40), default="EARLY_TECH_SHIFT", server_default="EARLY_TECH_SHIFT", index=True
    )
    domain: Mapped[str | None] = mapped_column(String(60), index=True)
    secondary_domains: Mapped[list | None] = mapped_column(JSON)

    state: Mapped[str] = mapped_column(
        String(32),
        default="PENDING_VERIFICATION",
        server_default="PENDING_VERIFICATION",
        index=True,
    )
    discovery_mode: Mapped[str] = mapped_column(
        String(16), default="LIVE", server_default="LIVE", index=True
    )

    window_start: Mapped[datetime | None] = mapped_column(DateTime)
    window_end: Mapped[datetime | None] = mapped_column(DateTime, index=True)

    # 可解释四问 + 证伪注记
    what_changed: Mapped[str | None] = mapped_column(Text)
    why_early: Mapped[str | None] = mapped_column(Text)
    why_important: Mapped[str | None] = mapped_column(Text)
    uncertainty_note: Mapped[str | None] = mapped_column(Text)
    falsification_notes: Mapped[str | None] = mapped_column(Text)

    abstained: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    abstain_reason: Mapped[str | None] = mapped_column(String(300))

    # 8 维可解释评分（0..1）+ 综合分（0..100）+ 置信度（0..1）
    score_primary_density: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_independence: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_low_noise: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_novelty: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_cross_domain: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_actionability: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_momentum: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_counter_resilience: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    confidence: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    score_total: Mapped[float] = mapped_column(Float, default=0.0, server_default="0", index=True)
    dimensions_json: Mapped[list | None] = mapped_column(JSON)

    # 去偏置与独立性计数
    raw_mention_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    independent_organization_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deduped_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    supporting_evidence_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    counter_evidence_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    primary_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    analysis_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unknown_role_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    independent_source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    review_status: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)
    distinct_institution_types: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    reprint_filtered_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    backfill_filtered_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    active_search_filtered_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    publisher_entropy: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    baseline_rate: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    recent_rate: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    growth_ratio: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    debiasing_json: Mapped[dict | None] = mapped_column(JSON)

    # 与现有系统实体双向关联
    linked_event_ids: Mapped[list | None] = mapped_column(JSON)
    linked_article_ids: Mapped[list | None] = mapped_column(JSON)
    linked_topic_ids: Mapped[list | None] = mapped_column(JSON)
    linked_entity_ids: Mapped[list | None] = mapped_column(JSON)
    linked_claim_ids: Mapped[list | None] = mapped_column(JSON)

    # 用户交互状态
    following: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    starred: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    ignored: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    user_note: Mapped[str | None] = mapped_column(Text)

    first_detected_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("concept_key", "discovery_mode", name="uq_weak_signal_concept_mode"),
        Index("ix_weak_signals_mode_score", "discovery_mode", "score_total"),
    )


class SignalEvidenceLink(Base):
    """弱信号与原始文章/事件/主张的可验证引语关联表"""

    __tablename__ = "signal_evidence_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[str] = mapped_column(String(28), nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.article_id", ondelete="CASCADE"), nullable=False, index=True
    )
    event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    claim_id: Mapped[int | None] = mapped_column(Integer)
    pub_id: Mapped[str | None] = mapped_column(String(16), index=True)
    publisher_name: Mapped[str | None] = mapped_column(String(300))
    source_tier: Mapped[str | None] = mapped_column(String(8))
    source_identity: Mapped[str | None] = mapped_column(String(64), index=True)
    role: Mapped[str] = mapped_column(
        String(24), default="SUPPORTING", server_default="SUPPORTING"
    )
    quote_snippet: Mapped[str | None] = mapped_column(Text)
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    content_digest: Mapped[str | None] = mapped_column(String(64))
    verification_status: Mapped[str | None] = mapped_column(String(32))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    published_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (
        UniqueConstraint("signal_id", "article_id", "role", name="uq_signal_article_role"),
    )


class SignalCounterEvidence(Base):
    """主动反向验证与证伪证据表（§12.7）"""

    __tablename__ = "signal_counter_evidence"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[str] = mapped_column(String(28), nullable=False, index=True)
    search_task_id: Mapped[str | None] = mapped_column(String(32), index=True)
    check_type: Mapped[str] = mapped_column(
        String(32), default="LIMITATION", server_default="LIMITATION"
    )
    # PRIOR_ART / MATURE_SOLUTION / NEGATIVE_RESULT / LIMITATION / DISPUTED_CLAIM
    title: Mapped[str | None] = mapped_column(String(400))
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str | None] = mapped_column(String(240))
    article_id: Mapped[int | None] = mapped_column(Integer, index=True)
    url: Mapped[str | None] = mapped_column(String(1200))
    source_identity: Mapped[str | None] = mapped_column(String(64))
    quote_snippet: Mapped[str | None] = mapped_column(Text)
    quote_verified: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    content_digest: Mapped[str | None] = mapped_column(String(64))
    verification_status: Mapped[str | None] = mapped_column(String(32))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)
    char_start: Mapped[int | None] = mapped_column(Integer)
    char_end: Mapped[int | None] = mapped_column(Integer)
    impact: Mapped[str] = mapped_column(
        String(16), default="WEAKENS", server_default="WEAKENS"
    )
    # NONE / WEAKENS / FALSIFIES
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class SignalSnapshot(Base):
    """弱信号随时间窗口演进的历史快照"""

    __tablename__ = "signal_snapshots"

    taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    review_status: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    signal_id: Mapped[str] = mapped_column(String(28), nullable=False, index=True)
    window_end: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False)
    score_total: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    independent_source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    counter_evidence_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    note: Mapped[str | None] = mapped_column(String(400))
    snapshot_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class OpportunityHypothesisRow(Base):
    """定性机会假设框架表（§12.6 —— 严禁虚构 TAM/ROI/营收数字）"""

    __tablename__ = "opportunity_hypotheses"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    hypothesis_id: Mapped[str] = mapped_column(String(28), unique=True, nullable=False, index=True)
    signal_id: Mapped[str] = mapped_column(String(28), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    target_industry: Mapped[str | None] = mapped_column(String(160))
    why_now_trigger: Mapped[str | None] = mapped_column(Text)
    pain_points: Mapped[list | None] = mapped_column(JSON)
    target_users: Mapped[list | None] = mapped_column(JSON)
    existing_solutions: Mapped[list | None] = mapped_column(JSON)
    evidence_gaps: Mapped[list | None] = mapped_column(JSON)
    risks: Mapped[list | None] = mapped_column(JSON)
    falsification_conditions: Mapped[list | None] = mapped_column(JSON)
    followup_questions: Mapped[list | None] = mapped_column(JSON)
    linked_task_id: Mapped[str | None] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(
        String(24), default="HYPOTHESIS", server_default="HYPOTHESIS", index=True
    )
    taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    review_status: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)
    generation_mode: Mapped[str] = mapped_column(
        String(24), default="RULE_GROUNDED", server_default="RULE_GROUNDED"
    )
    credits: Mapped[float] = mapped_column(Float, default=0.0, server_default="0")
    user_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
