"""
registry/models.py —— v0.6 信源治理层（12 张新表）

为什么是“新增表”而不是改既有表（architecture_v06 §2.1）：
- `publisher / channel / endpoint` 是 Phase-1 只读镜像，被 `articles.pub_id`、
  `event_articles`、`evidence_discoveries` 以裸字符串引用，改建或改名会分裂既有外键；
- v0.6 需要 8 态状态机、五级探测、质量分、`next_run_at`、退避熔断，
  而 `endpoint.status` 是不可改写的 Phase-1 事实、`endpoint` 的唯一键 `(url, kind)`
  也无法表达“同一 URL 多种接入方式”。
- 因此：新表承载治理语义，`legacy_ep_id / legacy_pub_id / legacy_ch_id` 是它与 v0.5 数据的
  唯一连接点；采集落地仍然通过 `ep_id` 落进既有 `articles / collection_jobs`。
- `publisher` 只加 `runtime_*` 列（见 `internal/schema.py::ensure_v06_columns` 与
  `migrations/versions/0011_v06_registry.py`），`pub_id = sha1(domain)` 的生成式绝不重算；
  机构归并口径放在 `organizations.independence_key`。

枚举一律 `String(n)` + 应用层白名单：SQLite 改枚举要重建表，违背“只增不改”的兼容模式。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON, String,
                        Text, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column

from ..db import Base
from ..models import utcnow


# ============================================================ 1. 机构层
class Organization(Base):
    """机构（独立性计数的信号级口径 = 本表 `independence_key`）。"""
    __tablename__ = "organizations"
    organization_id: Mapped[str] = mapped_column(String(24), primary_key=True)  # org_<b32[16]>
    display_name: Mapped[str] = mapped_column(String(300), nullable=False)
    display_name_local: Mapped[str | None] = mapped_column(String(300))
    legal_form: Mapped[str | None] = mapped_column(String(40))
    country: Mapped[str | None] = mapped_column(String(8))
    lang: Mapped[str | None] = mapped_column(String(40))
    homepage: Mapped[str | None] = mapped_column(String(500))
    canonical_domain: Mapped[str] = mapped_column(String(120), nullable=False)
    extra_domains: Mapped[list | None] = mapped_column(JSON)   # 同机构其他域名（含 legacy domain）
    parent_organization_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="SET NULL"))
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)
    role_summary: Mapped[dict | None] = mapped_column(JSON)
    authority_base: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)
    soft_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                               server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("independence_key", name="uq_org_independence_key"),
        # 设计稿此处为 UNIQUE(canonical_domain)，但真实样本里 greenhouse.io 同时承载
        # OpenAI / Anthropic 两个机构的招聘入口（多租户主机不是机构标识）。加唯一约束
        # 会让 07 交付物的导入必然失败，因此降为普通索引，冲突改为上报 IDENTITY_CONFLICT。
        Index("ix_org_domain", "canonical_domain"),
        Index("ix_org_parent", "parent_organization_id"),
    )


# ============================================================ 2. 分组（材料流独立性口径）
class SourceGroup(Base):
    """独立性分组：镜像/转载/多语种/多库收录必须归入同一组，只算一次。"""
    __tablename__ = "source_groups"
    group_id: Mapped[str] = mapped_column(String(28), primary_key=True)   # grp_/src_ + 16
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    group_reason: Mapped[str] = mapped_column(String(48), nullable=False)
    organization_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="SET NULL"))
    material_stream_kind: Mapped[str | None] = mapped_column(String(24))
    evidence_refs: Mapped[list | None] = mapped_column(JSON)
    review_id: Mapped[str | None] = mapped_column(String(32))
    soft_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False,
                                               server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (UniqueConstraint("independence_key", name="uq_grp_independence_key"),
                      Index("ix_grp_org", "organization_id"))


# ============================================================ 3. 采集入口（唯一可调度对象）
class RegistrySource(Base):
    """采集入口。`src_<b32[16]>` 是 v0.6 主键；legacy_* 列是通往 v0.5 的唯一接口。"""
    __tablename__ = "registry_sources"
    source_id: Mapped[str] = mapped_column(String(28), primary_key=True)
    # ---- legacy 锚点
    legacy_ep_id: Mapped[str | None] = mapped_column(
        ForeignKey("endpoint.ep_id", ondelete="SET NULL"))
    legacy_ch_id: Mapped[str | None] = mapped_column(String(16))
    legacy_pub_id: Mapped[str | None] = mapped_column(
        ForeignKey("publisher.pub_id", ondelete="SET NULL"))
    # ---- 身份六层
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="RESTRICT"), nullable=False)
    publisher_key: Mapped[str] = mapped_column(String(24), nullable=False)     # pub_<b32[16]>
    publisher_name: Mapped[str | None] = mapped_column(String(300))
    source_group_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_groups.group_id", ondelete="SET NULL"))
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)  # 反范式供计数
    # `publisher_role` 是契约字段（06 schema 必填）：只有 primary 才是“独立一手来源”，
    # index/aggregator/mirror/syndication/republisher/manual 都不能计入独立性。
    # `role` 是 v0.6 早期草稿列，保留以兼容已导入的库；写入时两者同步，读取以 publisher_role 为准。
    publisher_role: Mapped[str] = mapped_column(String(12), nullable=False,
                                                server_default="primary")
    role: Mapped[str] = mapped_column(String(12), nullable=False, server_default="primary")
    # ---- 接入描述
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1000), nullable=False)
    endpoint_url_key: Mapped[str] = mapped_column(String(1000), nullable=False)
    endpoint_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    adapter: Mapped[str] = mapped_column(String(40), nullable=False, server_default="feed_default")
    adapter_config: Mapped[dict | None] = mapped_column(JSON)
    alt_endpoints: Mapped[list | None] = mapped_column(JSON)
    observed_format: Mapped[str | None] = mapped_column(String(16))
    access_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unknown")
    auth_ref: Mapped[str | None] = mapped_column(String(120))     # 只存环境变量名，不存明文
    auth_notes: Mapped[str | None] = mapped_column(Text)
    languages: Mapped[list | None] = mapped_column(JSON)
    country: Mapped[str | None] = mapped_column(String(8))
    domain_category: Mapped[str | None] = mapped_column(String(24))
    # ---- 状态机 / 质量
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="candidate")
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    quality_score: Mapped[float | None] = mapped_column(Float)
    quality_tier: Mapped[str | None] = mapped_column(String(2))
    quality_dims: Mapped[dict | None] = mapped_column(JSON)
    # 人工质量覆盖（PATCH quality_overrides 落库，供质量重算与审计回放）
    quality_overrides: Mapped[dict | None] = mapped_column(JSON)
    legal: Mapped[dict | None] = mapped_column(JSON)     # robots_status/terms_url/license/notes
    rate_policy: Mapped[dict | None] = mapped_column(JSON)
    notes: Mapped[str | None] = mapped_column(Text)
    evidence: Mapped[list | None] = mapped_column(JSON)
    # ---- 调度
    priority_class: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="360")
    schedule_rule: Mapped[dict | None] = mapped_column(JSON)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime)   # 原子认领标记
    claimed_by: Mapped[str | None] = mapped_column(String(40))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ---- 增量头镜像（写回时双写 endpoint 同名列，保证混跑期不丢增量能力）
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(120))
    cursor: Mapped[str | None] = mapped_column(String(300))
    # ---- 运行参数
    request_budget_per_run: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    max_items: Mapped[int] = mapped_column(Integer, nullable=False, server_default="60")
    # v0.6.1 审计 P1-5：默认值必须是 0（关闭）。v0.6 的 "1" 让任何"忘了显式赋值"的插入路径
    # 都变成"导入即启用"，实测导致 390/390 全开。启用只能通过 enable_batch.py 显式完成。
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    soft_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("legacy_ep_id", name="uq_regsrc_legacy_ep"),   # SQLite 允许多个 NULL
        UniqueConstraint("endpoint_url_key", "endpoint_kind", name="uq_regsrc_url_kind"),
        Index("ix_regsrc_due", "enabled", "soft_deleted", "next_run_at", "priority_class"),
        Index("ix_regsrc_independence", "independence_key"),
        Index("ix_regsrc_org", "organization_id"),
        Index("ix_regsrc_pub", "legacy_pub_id"),
        Index("ix_regsrc_status", "status"),
        Index("ix_regsrc_role", "publisher_role"),
        Index("ix_regsrc_group", "source_group_id"),
    )


# ============================================================ 4. 通道
class RegistryChannel(Base):
    """入口下的栏目/语种通道。探测期可派生、允许无 tier（所以不能复用 `channel` 表）。"""
    __tablename__ = "registry_channels"
    channel_id: Mapped[str] = mapped_column(String(24), primary_key=True)     # chn_<b32[16]>
    source_id: Mapped[str] = mapped_column(
        ForeignKey("registry_sources.source_id", ondelete="CASCADE"), nullable=False)
    legacy_ch_id: Mapped[str | None] = mapped_column(String(16))
    slug: Mapped[str] = mapped_column(String(120), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(300))
    language: Mapped[str | None] = mapped_column(String(20))
    content_type: Mapped[str | None] = mapped_column(String(40))
    endpoint: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str] = mapped_column(String(16), server_default="derived")
    enabled: Mapped[bool] = mapped_column(Boolean, server_default="1")
    item_count_30d: Mapped[int] = mapped_column(Integer, server_default="0")
    last_item_at: Mapped[datetime | None] = mapped_column(DateTime)
    soft_deleted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)

    __table_args__ = (UniqueConstraint("source_id", "slug", name="uq_chn_source_slug"),
                      Index("ix_chn_source", "source_id"))


class SourceGroupMember(Base):
    """分组与入口的多对多边（物理删：成员关系可重建，留痕在 review/status_history）。"""
    __tablename__ = "source_group_members"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str] = mapped_column(
        ForeignKey("source_groups.group_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(
        ForeignKey("registry_sources.source_id", ondelete="CASCADE"), nullable=False)
    member_role: Mapped[str] = mapped_column(String(16), server_default="member")
    confidence: Mapped[float] = mapped_column(Float, server_default="1.0")
    added_by: Mapped[str] = mapped_column(String(40), nullable=False)   # rule_R1/review/import
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("group_id", "source_id", name="uq_grp_member"),
                      Index("ix_grpmem_source", "source_id"))


# ============================================================ 5. 探测证据（只追加、不可变）
class ProbeRun(Base):
    """单次探测事实。`lts_stable` 单次必须 NULL（长期稳定只能来自 ≥2 次跨日探测）。"""
    __tablename__ = "probe_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[str] = mapped_column(String(32), nullable=False)      # prb_<b32[16]>
    source_id: Mapped[str] = mapped_column(
        ForeignKey("registry_sources.source_id", ondelete="CASCADE"), nullable=False)
    run_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="manual")
    triggered_by: Mapped[str | None] = mapped_column(String(40))
    tested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # ---- 五级判定
    official_entry_reachable: Mapped[bool] = mapped_column(Boolean, server_default="0")
    endpoint_reachable: Mapped[bool] = mapped_column(Boolean, server_default="0")
    sample_obtained: Mapped[bool] = mapped_column(Boolean, server_default="0")
    sample_parsed: Mapped[bool] = mapped_column(Boolean, server_default="0")
    lts_stable: Mapped[bool | None] = mapped_column(Boolean, nullable=True, default=None)
    capability_score: Mapped[int | None] = mapped_column(Integer)
    capability_class: Mapped[str | None] = mapped_column(String(16))
    # ---- HTTP 事实
    http_status: Mapped[int | None] = mapped_column(Integer)
    final_url: Mapped[str | None] = mapped_column(String(1000))
    redirect_count: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(120))
    observed_format: Mapped[str | None] = mapped_column(String(16))
    encoding: Mapped[str | None] = mapped_column(String(32))
    robots_status: Mapped[str | None] = mapped_column(String(16))
    attempts: Mapped[int] = mapped_column(Integer, server_default="1")
    # ---- 耗时 / 字节
    elapsed_ms: Mapped[int | None] = mapped_column(Integer)
    bytes_received: Mapped[int | None] = mapped_column(Integer)
    truncated: Mapped[bool] = mapped_column(Boolean, server_default="0")
    # ---- 样本质量
    sample_count: Mapped[int | None] = mapped_column(Integer)
    text_chars: Mapped[int | None] = mapped_column(Integer)
    date_available: Mapped[bool] = mapped_column(Boolean, server_default="0")
    date_source: Mapped[str | None] = mapped_column(String(24))
    # ---- 失败
    failure_stage: Mapped[str | None] = mapped_column(String(20))
    failure_reason: Mapped[str | None] = mapped_column(String(40))
    failure_detail: Mapped[str | None] = mapped_column(Text)
    record: Mapped[dict | None] = mapped_column(JSON)
    schema_version: Mapped[str] = mapped_column(String(16), server_default="se_v06.probe/1")

    __table_args__ = (UniqueConstraint("probe_id", name="uq_prb_id"),
                      Index("ix_prb_source_time", "source_id", "tested_at"),
                      Index("ix_prb_failure", "failure_stage", "failure_reason"))


class ProbeIssue(Base):
    """探测问题行（问题类型见 probe_service；本表只负责留痕）。"""
    __tablename__ = "probe_issues"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[str] = mapped_column(
        ForeignKey("probe_runs.probe_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(28), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False, server_default="warning")
    code: Mapped[str] = mapped_column(String(48), nullable=False)
    field: Mapped[str | None] = mapped_column(String(60))
    message: Mapped[str | None] = mapped_column(String(600))
    evidence_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("probe_id", "code", "field", name="uq_prbissue"),
                      Index("ix_prbissue_source", "source_id"))


class SourceHealth(Base):
    """1:1 于 registry_sources：断点 / 退避 / 熔断 / 漂移分。"""
    __tablename__ = "source_health"
    source_id: Mapped[str] = mapped_column(
        ForeignKey("registry_sources.source_id", ondelete="CASCADE"), primary_key=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    consecutive_successes: Mapped[int] = mapped_column(Integer, server_default="0")
    total_runs: Mapped[int] = mapped_column(Integer, server_default="0")
    total_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    last_error_type: Mapped[str | None] = mapped_column(String(40))
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime)
    backoff_level: Mapped[int] = mapped_column(Integer, server_default="0")
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime)
    breaker_state: Mapped[str] = mapped_column(String(12), server_default="closed")
    breaker_level: Mapped[int] = mapped_column(Integer, server_default="0")
    breaker_opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_half_open_at: Mapped[datetime | None] = mapped_column(DateTime)
    drift_score: Mapped[float] = mapped_column(Float, server_default="0")
    drift_flags: Mapped[list | None] = mapped_column(JSON)
    last_drift_at: Mapped[datetime | None] = mapped_column(DateTime)
    item_count_median: Mapped[float | None] = mapped_column(Float)
    text_chars_median: Mapped[float | None] = mapped_column(Float)
    date_coverage_median: Mapped[float | None] = mapped_column(Float)
    baseline_samples: Mapped[int] = mapped_column(Integer, server_default="0")
    observed_format_prev: Mapped[str | None] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (Index("ix_health_breaker", "breaker_state", "next_half_open_at"),
                      Index("ix_health_drift", "drift_score"),
                      Index("ix_health_backoff", "backoff_until"))


# ============================================================ 6. 材料边 / 审计 / 复核
class MaterialLink(Base):
    """跨源材料去重边。材料本体仍是 `articles`（不建 materials_v2，避免切断引文偏移引用）。"""
    __tablename__ = "material_links"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_key: Mapped[str] = mapped_column(String(80), nullable=False)
    article_id: Mapped[int] = mapped_column(
        ForeignKey("articles.article_id", ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(28))
    link_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, server_default="1.0")
    simhash: Mapped[int | None] = mapped_column(Integer)   # 存有符号 64 位，比较时同域转换
    jaccard: Mapped[float | None] = mapped_column(Float)
    is_primary_material: Mapped[bool] = mapped_column(Boolean, server_default="0")
    created_by: Mapped[str] = mapped_column(String(24), server_default="collector")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (UniqueConstraint("material_key", "article_id", name="uq_mat_article"),
                      Index("ix_mat_key", "material_key"),
                      Index("ix_mat_article", "article_id"))


class ImportBatch(Base):
    """导入批次审计（只追加）。`rollback_of` 形成回滚链。"""
    __tablename__ = "import_batches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str] = mapped_column(String(32), nullable=False)      # imp_<b32[16]>
    mode: Mapped[str] = mapped_column(String(12), nullable=False)          # dry_run/commit/rollback
    source_kind: Mapped[str] = mapped_column(String(24), nullable=False)   # json/csv/legacy_backfill
    input_ref: Mapped[str] = mapped_column(String(400), nullable=False)
    input_filename: Mapped[str | None] = mapped_column(String(400))
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[str | None] = mapped_column(String(16))
    total_records: Mapped[int] = mapped_column(Integer, server_default="0")
    accepted: Mapped[int] = mapped_column(Integer, server_default="0")
    rejected: Mapped[int] = mapped_column(Integer, server_default="0")
    warnings: Mapped[int] = mapped_column(Integer, server_default="0")
    diff_summary: Mapped[dict | None] = mapped_column(JSON)
    validator_report: Mapped[dict | None] = mapped_column(JSON)
    payload: Mapped[list | None] = mapped_column(JSON)     # 校验后的规范化记录（commit 复用）
    status: Mapped[str] = mapped_column(String(16), server_default="pending")
    rollback_of: Mapped[str | None] = mapped_column(String(32))
    error: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    committed_at: Mapped[datetime | None] = mapped_column(DateTime)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)

    __table_args__ = (UniqueConstraint("batch_id", name="uq_imp_batch"),
                      Index("ix_imp_status", "status", "started_at"),
                      Index("ix_imp_sha", "input_sha256"))


class ReviewQueueItem(Base):
    """人工复核队列（状态机 open/in_progress/resolved/rejected/expired，删除会毁掉留痕）。"""
    __tablename__ = "review_queue"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(32), nullable=False)     # rvw_<b32[16]>
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)  # source/group/org/batch
    subject_id: Mapped[str] = mapped_column(String(40), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(200))
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), server_default="warning")
    priority: Mapped[int] = mapped_column(Integer, server_default="100")
    due_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str] = mapped_column(String(16), server_default="open")
    assignee: Mapped[str | None] = mapped_column(String(40))
    reviewer: Mapped[str | None] = mapped_column(String(40))
    review_result: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)
    evidence_refs: Mapped[list | None] = mapped_column(JSON)
    probe_id: Mapped[str | None] = mapped_column(String(32))
    batch_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)

    __table_args__ = (UniqueConstraint("review_id", name="uq_rvw_id"),
                      Index("uq_rvw_open", "subject_type", "subject_id", "reason_code",
                            unique=True, sqlite_where=text("status='open'")),
                      Index("ix_rvw_status", "status", "due_at"),
                      Index("ix_rvw_subject", "subject_type", "subject_id"))


class SourceStatusHistory(Base):
    """状态迁移留痕（只追加）。`endpoint_status_history` 继续写，两表并存（不变量 C11）。"""
    __tablename__ = "source_status_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(28), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str] = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(48))
    reason: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str] = mapped_column(String(40), nullable=False)  # scheduler/probe/import/user
    probe_id: Mapped[str | None] = mapped_column(String(32))
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    __table_args__ = (Index("ix_ssh_source_time", "source_id", "changed_at"),
                      Index("ix_ssh_to", "to_status"))
