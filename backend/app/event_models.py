"""
event_models.py —— v0.3 事件驱动数据模型（与现有 Article/Topic 等模型并存）

设计原则（任务书 §05/§06）：
  · Article 是证据载体；Event 是现实世界中的一次具体变化；两者多对多。
  · Claim（事实主张）与 Evidence（证据）分开：主张可以被支持/反驳/撤回。
  · 同一篇文章可以关联多个事件；同一事件可以有多条主张与进展。
  · 事件时间允许"未知/区间"，不强制精确日期。
  · 所有自动判断都带 clustering_version + confidence + reason，便于回溯与重跑。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (JSON, Boolean, DateTime, Float, ForeignKey, Index, Integer, String,
                        Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from .models import Base, utcnow


# ---------------------------------------------------------------- 事件
class Event(Base):
    __tablename__ = "events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    # 展示
    title_zh: Mapped[str | None] = mapped_column(String(300), index=True)
    title_original: Mapped[str | None] = mapped_column(String(400))
    summary: Mapped[str | None] = mapped_column(Text)
    # 分类
    event_type: Mapped[str] = mapped_column(String(32), default="OTHER", index=True)
    event_status: Mapped[str] = mapped_column(String(24), default="EMERGING", index=True)
    primary_domain: Mapped[str | None] = mapped_column(String(60), index=True)
    secondary_domains: Mapped[str | None] = mapped_column(String(200))
    significance_level: Mapped[str | None] = mapped_column(String(2), index=True)   # S/A/B/C/D
    # 重要性（两个独立口径）
    global_importance: Mapped[float | None] = mapped_column(Float, index=True)
    personal_relevance: Mapped[float | None] = mapped_column(Float, index=True)
    confidence: Mapped[float | None] = mapped_column(Float)
    # 时间（允许未知/区间）
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    occurred_end_at: Mapped[datetime | None] = mapped_column(DateTime)
    occurred_precision: Mapped[str] = mapped_column(String(12), default="UNKNOWN")
    # EXACT / DATE / MONTH / RANGE / UNKNOWN
    first_reported_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    first_discovered_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_updated_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_material_update_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    # 维护
    article_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    independent_organization_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    deduped_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    primary_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    analysis_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    unknown_role_material_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    independent_source_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    verified_evidence_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    derived_taxonomy_version: Mapped[str | None] = mapped_column(String(24))
    update_count: Mapped[int] = mapped_column(Integer, default=0)
    material_update_count: Mapped[int] = mapped_column(Integer, default=0)
    claim_count: Mapped[int] = mapped_column(Integer, default=0)
    disputed_claim_count: Mapped[int] = mapped_column(Integer, default=0)
    review_status: Mapped[str] = mapped_column(String(20), default="AUTO")   # AUTO/NEEDS_REVIEW/REVIEWED
    clustering_version: Mapped[str | None] = mapped_column(String(24))
    entity_key: Mapped[str | None] = mapped_column(String(200), index=True)   # 去重用的规范键
    parent_event_id: Mapped[str | None] = mapped_column(String(24), index=True)  # 父事件/母系列
    series_key: Mapped[str | None] = mapped_column(String(160), index=True)      # 发布系列/战役键
    locked_by_user: Mapped[bool] = mapped_column(Boolean, default=False)      # 人工确认后锁定
    merged_into: Mapped[str | None] = mapped_column(String(24), index=True)   # 被合并到哪个事件
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_event_status_update", "event_status", "last_updated_at"),)


class EventArticle(Base):
    """事件 ↔ 文章（证据）关联"""
    __tablename__ = "event_articles"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id", ondelete="CASCADE"),
                                            nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(20), default="SUPPORTING")
    # PRIMARY（原始发布）/ SUPPORTING / BACKGROUND / ECHO（转载回声）/ EVIDENCE
    match_confidence: Mapped[float | None] = mapped_column(Float)
    match_reason: Mapped[str | None] = mapped_column(String(400))
    contribution_type: Mapped[str | None] = mapped_column(String(24))
    # NEW_FACT / CORROBORATION / CORRECTION / CONTRADICTION / STATUS_CHANGE / NEW_ACTOR /
    # NEW_IMPACT / NEW_MILESTONE / ANALYSIS / DUPLICATE / HISTORICAL_BACKFILL
    is_manual: Mapped[bool] = mapped_column(Boolean, default=False)
    clustering_version: Mapped[str | None] = mapped_column(String(24))
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("event_id", "article_id", name="uq_event_article"),)


class EventUpdate(Base):
    """事件进展"""
    __tablename__ = "event_updates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content: Mapped[str | None] = mapped_column(Text)
    update_type: Mapped[str] = mapped_column(String(24), default="NEW_FACT")
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime, index=True)
    occurred_precision: Mapped[str] = mapped_column(String(12), default="UNKNOWN")
    reported_at: Mapped[datetime | None] = mapped_column(DateTime)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    source_article_id: Mapped[int | None] = mapped_column(Integer, index=True)
    evidence_article_ids: Mapped[list | None] = mapped_column(JSON)
    importance: Mapped[float | None] = mapped_column(Float)
    confidence: Mapped[float | None] = mapped_column(Float)
    is_material: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    is_backfill: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EventClaim(Base):
    """事件中的事实主张（不是"事实"）"""
    __tablename__ = "event_claims"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    claim_text: Mapped[str] = mapped_column(Text, nullable=False)
    claim_kind: Mapped[str] = mapped_column(String(20), default="FACT")   # FACT/NUMBER/DATE/PLAN/OPINION
    claimant: Mapped[str | None] = mapped_column(String(200))            # 谁说的
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(24), default="SOURCE_CLAIM", index=True)
    # DIRECTLY_SUPPORTED / CORROBORATED / SOURCE_CLAIM / DISPUTED / INSUFFICIENT_EVIDENCE
    # / CORRECTED / RETRACTED
    support_article_ids: Mapped[list | None] = mapped_column(JSON)
    contradict_article_ids: Mapped[list | None] = mapped_column(JSON)
    independent_support_count: Mapped[int] = mapped_column(Integer, default=0)
    propagation_group: Mapped[str | None] = mapped_column(String(80), index=True)  # 同一新闻稿组
    confidence: Mapped[float | None] = mapped_column(Float)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime)
    correction_note: Mapped[str | None] = mapped_column(Text)
    is_retracted: Mapped[bool] = mapped_column(Boolean, default=False)
    is_corrected: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Entity(Base):
    """轻量实体（不做完整知识图谱）"""
    __tablename__ = "entities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    entity_id: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False, index=True)
    name_en: Mapped[str | None] = mapped_column(String(200))
    entity_type: Mapped[str] = mapped_column(String(24), default="ORGANIZATION")
    # ORGANIZATION / COMPANY / PERSON / PRODUCT / TECHNOLOGY / COUNTRY / REGION / REGULATION
    # / RESEARCH_PROJECT / OTHER
    aliases: Mapped[list | None] = mapped_column(JSON)
    country: Mapped[str | None] = mapped_column(String(60))
    url: Mapped[str | None] = mapped_column(String(400))
    publisher_id: Mapped[str | None] = mapped_column(String(20))     # 若对应已入库机构
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_entity_type_name", "entity_type", "name"),)


class EventEntity(Base):
    __tablename__ = "event_entities"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    role: Mapped[str | None] = mapped_column(String(40))    # 发布者/对象/参与者/受影响方
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    evidence_article_id: Mapped[int | None] = mapped_column(Integer)

    __table_args__ = (UniqueConstraint("event_id", "entity_id", name="uq_event_entity"),)


class EventRelation(Base):
    __tablename__ = "event_relations"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    related_event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(24), default="FOLLOW_UP")
    # FOLLOW_UP / RESPONSE / POLICY_ADJUSTMENT / RELATED_IMPACT / CONTRADICTS / POSSIBLY_RELATED
    confidence: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(String(400))
    evidence_article_ids: Mapped[list | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("event_id", "related_event_id", "relation_type",
                                       name="uq_event_relation"),)


class EventWatch(Base):
    __tablename__ = "event_watchlist"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, unique=True, index=True)
    notify_level: Mapped[str] = mapped_column(String(20), default="MATERIAL")
    # ALL / MATERIAL / OFFICIAL / NEW_EVIDENCE / DISPUTE
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_notified_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_seen_material_update_at: Mapped[datetime | None] = mapped_column(DateTime)


class EventHistory(Base):
    __tablename__ = "event_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str] = mapped_column(String(24), nullable=False, index=True)
    field: Mapped[str] = mapped_column(String(40), nullable=False)
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    reason: Mapped[str | None] = mapped_column(String(300))
    actor: Mapped[str] = mapped_column(String(20), default="system")   # system / user
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ClusteringJob(Base):
    """事件识别 / 匹配 / 聚类任务的执行记录（模型版本、成本、错误）"""
    __tablename__ = "clustering_jobs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(24), default="cluster", index=True)
    # detect / recall / judge / cluster / update / brief
    status: Mapped[str] = mapped_column(String(16), default="PENDING", index=True)
    article_id: Mapped[int | None] = mapped_column(Integer, index=True)
    event_id: Mapped[str | None] = mapped_column(String(24), index=True)
    model: Mapped[str | None] = mapped_column(String(80))
    prompt_version: Mapped[str | None] = mapped_column(String(32))
    clustering_version: Mapped[str | None] = mapped_column(String(24))
    candidates: Mapped[list | None] = mapped_column(JSON)
    decision: Mapped[str | None] = mapped_column(String(24))
    confidence: Mapped[float | None] = mapped_column(Float)
    reason: Mapped[str | None] = mapped_column(Text)
    tokens_in: Mapped[int | None] = mapped_column(Integer)
    tokens_out: Mapped[int | None] = mapped_column(Integer)
    credits: Mapped[float | None] = mapped_column(Float)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    ok: Mapped[bool | None] = mapped_column(Boolean)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)


class UserEventState(Base):
    __tablename__ = "user_event_state"
    event_id: Mapped[str] = mapped_column(String(24), primary_key=True)
    read_at: Mapped[datetime | None] = mapped_column(DateTime)
    starred: Mapped[bool] = mapped_column(Boolean, default=False)
    following: Mapped[bool] = mapped_column(Boolean, default=False)
    tags: Mapped[list | None] = mapped_column(JSON)
    note: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class EventEmbedding(Base):
    """事件/文章向量（可从数据库重建；索引版本可管理）"""
    __tablename__ = "event_embeddings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    target_type: Mapped[str] = mapped_column(String(12), default="article")  # article / event
    target_id: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    model_name: Mapped[str] = mapped_column(String(80), nullable=False)
    model_version: Mapped[str] = mapped_column(String(40), default="v1")
    dim: Mapped[int] = mapped_column(Integer, default=0)
    vector: Mapped[bytes | None] = mapped_column(Text)     # base64/JSON 数组，SQLite 友好
    text_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("target_type", "target_id", "model_name",
                                       name="uq_embedding_target"),)


class AiServiceState(Base):
    """模型服务熔断/健康状态（单行表，id=1）"""
    __tablename__ = "ai_service_state"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, default=0)
    breaker_level: Mapped[int] = mapped_column(Integer, default=0)
    paused_until: Mapped[datetime | None] = mapped_column(DateTime)
    pause_reason: Mapped[str | None] = mapped_column(String(300))
    probe_started_at: Mapped[datetime | None] = mapped_column(DateTime)
    total_calls: Mapped[int] = mapped_column(Integer, default=0)
    total_failures: Mapped[int] = mapped_column(Integer, default=0)
    last_error_kind: Mapped[str | None] = mapped_column(String(24))
    last_error: Mapped[str | None] = mapped_column(String(400))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime)
    err_network_timeout: Mapped[int] = mapped_column(Integer, default=0)
    err_auth: Mapped[int] = mapped_column(Integer, default=0)
    err_rate_limit: Mapped[int] = mapped_column(Integer, default=0)
    err_model_unavailable: Mapped[int] = mapped_column(Integer, default=0)
    err_parse_error: Mapped[int] = mapped_column(Integer, default=0)
    err_budget: Mapped[int] = mapped_column(Integer, default=0)
    err_other: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
