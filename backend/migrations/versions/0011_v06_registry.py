"""v0.6 迁移：信源治理层（organizations / registry_sources / 探测 / 健康 / 导入审计 / 复核 / 状态历史）

只做四类操作，且全部带存在性判断，保证在既有 v0.5 库上是**纯增量**：
  1. `create_table` × 12（新表；不改任何既有表结构）
  2. `create_index`（if_not_exists，索引名见各表 __table_args__）
  3. `add_column("publisher", runtime_*)` × 8（全部 nullable；`pub_id = sha1(domain)` 不动）
  4. 两个 publisher 上的索引（`ix_publisher_independence` / `ix_publisher_org`）

严禁 `drop_column` / `rename` / 改既有列类型 / 改既有唯一约束：SQLite 这些操作都要重建表，
而 `articles.pub_id`、`channel.pub_id`、`subscription.pub_id` 都指向 `publisher`，
重建会撞上“只增不改”的兼容模式（architecture_v06 §1.3）与不变量 C1–C12。

注意表名是单数 `publisher`（既有 Phase-1 镜像表），不是 `publishers`。
"""

from alembic import op
import sqlalchemy as sa

revision = "0011_v06_registry"
down_revision = "0010_v05_weak_signals"
branch_labels = None
depends_on = None

EXPECTED_TABLES = (
    "organizations", "source_groups", "registry_sources", "registry_channels",
    "source_group_members", "probe_runs", "probe_issues", "source_health", "material_links",
    "import_batches", "review_queue", "source_status_history",
)

PUBLISHER_RUNTIME_COLUMNS = (
    ("runtime_org_id", sa.String(24)),
    ("runtime_publisher_key", sa.String(24)),
    ("runtime_role", sa.String(12)),
    ("runtime_independence_key", sa.String(32)),
    ("runtime_status_v06", sa.String(16)),
    ("runtime_quality_score", sa.Float),
    ("runtime_quality_tier", sa.String(1)),
    ("runtime_updated_at", sa.DateTime),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    existing = _tables()

    if "organizations" not in existing:
        op.create_table(
            "organizations",
            sa.Column("organization_id", sa.String(24), primary_key=True),
            sa.Column("display_name", sa.String(300), nullable=False),
            sa.Column("display_name_local", sa.String(300)),
            sa.Column("legal_form", sa.String(40)),
            sa.Column("country", sa.String(8)),
            sa.Column("lang", sa.String(40)),
            sa.Column("homepage", sa.String(500)),
            sa.Column("canonical_domain", sa.String(120), nullable=False),
            sa.Column("extra_domains", sa.JSON),
            sa.Column("parent_organization_id",
                      sa.String(24), sa.ForeignKey("organizations.organization_id",
                                                   ondelete="SET NULL")),
            sa.Column("independence_key", sa.String(32), nullable=False),
            sa.Column("role_summary", sa.JSON),
            sa.Column("authority_base", sa.Float),
            sa.Column("notes", sa.Text),
            sa.Column("soft_deleted", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("deleted_at", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
            sa.UniqueConstraint("independence_key", name="uq_org_independence_key"),
        )
        # 与 models.py 一致：canonical_domain 只做普通索引。真实样本里 greenhouse.io
        # 同时承载 OpenAI / Anthropic 两个机构的招聘入口，唯一约束会让导入必然失败。
        op.create_index("ix_org_domain", "organizations", ["canonical_domain"],
                        if_not_exists=True)
        op.create_index("ix_org_parent", "organizations", ["parent_organization_id"],
                        if_not_exists=True)

    if "source_groups" not in existing:
        op.create_table(
            "source_groups",
            sa.Column("group_id", sa.String(28), primary_key=True),
            sa.Column("independence_key", sa.String(32), nullable=False),
            sa.Column("display_name", sa.String(200), nullable=False),
            sa.Column("group_reason", sa.String(48), nullable=False),
            sa.Column("organization_id", sa.String(24),
                      sa.ForeignKey("organizations.organization_id", ondelete="SET NULL")),
            sa.Column("material_stream_kind", sa.String(24)),
            sa.Column("evidence_refs", sa.JSON),
            sa.Column("review_id", sa.String(32)),
            sa.Column("soft_deleted", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("deleted_at", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
            sa.UniqueConstraint("independence_key", name="uq_grp_independence_key"),
        )
        op.create_index("ix_grp_org", "source_groups", ["organization_id"], if_not_exists=True)

    if "registry_sources" not in existing:
        op.create_table(
            "registry_sources",
            sa.Column("source_id", sa.String(28), primary_key=True),
            sa.Column("legacy_ep_id", sa.String(16),
                      sa.ForeignKey("endpoint.ep_id", ondelete="SET NULL")),
            sa.Column("legacy_ch_id", sa.String(16)),
            sa.Column("legacy_pub_id", sa.String(16),
                      sa.ForeignKey("publisher.pub_id", ondelete="SET NULL")),
            sa.Column("organization_id", sa.String(24),
                      sa.ForeignKey("organizations.organization_id", ondelete="RESTRICT"),
                      nullable=False),
            sa.Column("publisher_key", sa.String(24), nullable=False),
            sa.Column("publisher_name", sa.String(300)),
            sa.Column("source_group_id", sa.String(28),
                      sa.ForeignKey("source_groups.group_id", ondelete="SET NULL")),
            sa.Column("independence_key", sa.String(32), nullable=False),
            sa.Column("role", sa.String(12), nullable=False, server_default="primary"),
            sa.Column("display_name", sa.String(200), nullable=False),
            sa.Column("endpoint", sa.String(1000), nullable=False),
            sa.Column("endpoint_url_key", sa.String(1000), nullable=False),
            sa.Column("endpoint_kind", sa.String(20), nullable=False),
            sa.Column("adapter", sa.String(40), nullable=False, server_default="feed_default"),
            sa.Column("adapter_config", sa.JSON),
            sa.Column("alt_endpoints", sa.JSON),
            sa.Column("observed_format", sa.String(16)),
            sa.Column("access_mode", sa.String(16), nullable=False, server_default="unknown"),
            sa.Column("auth_ref", sa.String(120)),
            sa.Column("auth_notes", sa.Text),
            sa.Column("languages", sa.JSON),
            sa.Column("country", sa.String(8)),
            sa.Column("domain_category", sa.String(24)),
            sa.Column("status", sa.String(16), nullable=False, server_default="candidate"),
            sa.Column("status_changed_at", sa.DateTime),
            sa.Column("quality_score", sa.Float),
            sa.Column("quality_tier", sa.String(2)),
            sa.Column("quality_dims", sa.JSON),
            sa.Column("legal", sa.JSON),
            sa.Column("rate_policy", sa.JSON),
            sa.Column("notes", sa.Text),
            sa.Column("evidence", sa.JSON),
            sa.Column("priority_class", sa.Integer, nullable=False, server_default="100"),
            sa.Column("poll_interval_minutes", sa.Integer, nullable=False, server_default="360"),
            sa.Column("schedule_rule", sa.JSON),
            sa.Column("next_run_at", sa.DateTime),
            sa.Column("claimed_at", sa.DateTime),
            sa.Column("claimed_by", sa.String(40)),
            sa.Column("last_run_at", sa.DateTime),
            sa.Column("last_success_at", sa.DateTime),
            sa.Column("etag", sa.String(300)),
            sa.Column("last_modified", sa.String(120)),
            sa.Column("cursor", sa.String(300)),
            sa.Column("request_budget_per_run", sa.Integer, nullable=False, server_default="6"),
            sa.Column("max_items", sa.Integer, nullable=False, server_default="60"),
            sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
            sa.Column("soft_deleted", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("deleted_at", sa.DateTime),
            sa.Column("created_by", sa.String(40)),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
            sa.UniqueConstraint("legacy_ep_id", name="uq_regsrc_legacy_ep"),
            sa.UniqueConstraint("endpoint_url_key", "endpoint_kind", name="uq_regsrc_url_kind"),
        )
        for name, cols in (
            ("ix_regsrc_due", ["enabled", "soft_deleted", "next_run_at", "priority_class"]),
            ("ix_regsrc_independence", ["independence_key"]),
            ("ix_regsrc_org", ["organization_id"]),
            ("ix_regsrc_pub", ["legacy_pub_id"]),
            ("ix_regsrc_status", ["status"]),
            ("ix_regsrc_group", ["source_group_id"]),
        ):
            op.create_index(name, "registry_sources", cols, if_not_exists=True)

    if "registry_channels" not in existing:
        op.create_table(
            "registry_channels",
            sa.Column("channel_id", sa.String(24), primary_key=True),
            sa.Column("source_id", sa.String(28),
                      sa.ForeignKey("registry_sources.source_id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("legacy_ch_id", sa.String(16)),
            sa.Column("slug", sa.String(120), nullable=False),
            sa.Column("display_name", sa.String(300)),
            sa.Column("language", sa.String(20)),
            sa.Column("content_type", sa.String(40)),
            sa.Column("endpoint", sa.String(1000)),
            sa.Column("status", sa.String(16), server_default="derived"),
            sa.Column("enabled", sa.Boolean, server_default="1"),
            sa.Column("item_count_30d", sa.Integer, server_default="0"),
            sa.Column("last_item_at", sa.DateTime),
            sa.Column("soft_deleted", sa.Boolean, server_default="0"),
            sa.Column("deleted_at", sa.DateTime),
            sa.UniqueConstraint("source_id", "slug", name="uq_chn_source_slug"),
        )
        op.create_index("ix_chn_source", "registry_channels", ["source_id"], if_not_exists=True)

    if "source_group_members" not in existing:
        op.create_table(
            "source_group_members",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("group_id", sa.String(28),
                      sa.ForeignKey("source_groups.group_id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("source_id", sa.String(28),
                      sa.ForeignKey("registry_sources.source_id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("member_role", sa.String(16), server_default="member"),
            sa.Column("confidence", sa.Float, server_default="1.0"),
            sa.Column("added_by", sa.String(40), nullable=False),
            sa.Column("added_at", sa.DateTime),
            sa.UniqueConstraint("group_id", "source_id", name="uq_grp_member"),
        )
        op.create_index("ix_grpmem_source", "source_group_members", ["source_id"],
                        if_not_exists=True)

    if "probe_runs" not in existing:
        op.create_table(
            "probe_runs",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("probe_id", sa.String(32), nullable=False),
            sa.Column("source_id", sa.String(28),
                      sa.ForeignKey("registry_sources.source_id", ondelete="CASCADE"),
                      nullable=False),
            sa.Column("run_kind", sa.String(16), nullable=False, server_default="manual"),
            sa.Column("triggered_by", sa.String(40)),
            sa.Column("tested_at", sa.DateTime),
            sa.Column("official_entry_reachable", sa.Boolean, server_default="0"),
            sa.Column("endpoint_reachable", sa.Boolean, server_default="0"),
            sa.Column("sample_obtained", sa.Boolean, server_default="0"),
            sa.Column("sample_parsed", sa.Boolean, server_default="0"),
            sa.Column("lts_stable", sa.Boolean, nullable=True),
            sa.Column("capability_score", sa.Integer),
            sa.Column("capability_class", sa.String(16)),
            sa.Column("http_status", sa.Integer),
            sa.Column("final_url", sa.String(1000)),
            sa.Column("redirect_count", sa.Integer),
            sa.Column("content_type", sa.String(120)),
            sa.Column("observed_format", sa.String(16)),
            sa.Column("encoding", sa.String(32)),
            sa.Column("robots_status", sa.String(16)),
            sa.Column("attempts", sa.Integer, server_default="1"),
            sa.Column("elapsed_ms", sa.Integer),
            sa.Column("bytes_received", sa.Integer),
            sa.Column("truncated", sa.Boolean, server_default="0"),
            sa.Column("sample_count", sa.Integer),
            sa.Column("text_chars", sa.Integer),
            sa.Column("date_available", sa.Boolean, server_default="0"),
            sa.Column("date_source", sa.String(24)),
            sa.Column("failure_stage", sa.String(20)),
            sa.Column("failure_reason", sa.String(40)),
            sa.Column("failure_detail", sa.Text),
            sa.Column("record", sa.JSON),
            sa.Column("schema_version", sa.String(16), server_default="se_v06.probe/1"),
            sa.UniqueConstraint("probe_id", name="uq_prb_id"),
        )
        op.create_index("ix_prb_source_time", "probe_runs", ["source_id", "tested_at"],
                        if_not_exists=True)
        op.create_index("ix_prb_failure", "probe_runs", ["failure_stage", "failure_reason"],
                        if_not_exists=True)

    if "probe_issues" not in existing:
        op.create_table(
            "probe_issues",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("probe_id", sa.String(32),
                      sa.ForeignKey("probe_runs.probe_id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_id", sa.String(28), nullable=False),
            sa.Column("severity", sa.String(8), nullable=False, server_default="warning"),
            sa.Column("code", sa.String(48), nullable=False),
            sa.Column("field", sa.String(60)),
            sa.Column("message", sa.String(600)),
            sa.Column("evidence_ref", sa.String(200)),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("probe_id", "code", "field", name="uq_prbissue"),
        )
        op.create_index("ix_prbissue_source", "probe_issues", ["source_id"], if_not_exists=True)

    if "source_health" not in existing:
        op.create_table(
            "source_health",
            sa.Column("source_id", sa.String(28),
                      sa.ForeignKey("registry_sources.source_id", ondelete="CASCADE"),
                      primary_key=True),
            sa.Column("consecutive_failures", sa.Integer, server_default="0"),
            sa.Column("consecutive_successes", sa.Integer, server_default="0"),
            sa.Column("total_runs", sa.Integer, server_default="0"),
            sa.Column("total_failures", sa.Integer, server_default="0"),
            sa.Column("last_error_type", sa.String(40)),
            sa.Column("last_error_at", sa.DateTime),
            sa.Column("backoff_level", sa.Integer, server_default="0"),
            sa.Column("backoff_until", sa.DateTime),
            sa.Column("breaker_state", sa.String(12), server_default="closed"),
            sa.Column("breaker_level", sa.Integer, server_default="0"),
            sa.Column("breaker_opened_at", sa.DateTime),
            sa.Column("next_half_open_at", sa.DateTime),
            sa.Column("drift_score", sa.Float, server_default="0"),
            sa.Column("drift_flags", sa.JSON),
            sa.Column("last_drift_at", sa.DateTime),
            sa.Column("item_count_median", sa.Float),
            sa.Column("text_chars_median", sa.Float),
            sa.Column("date_coverage_median", sa.Float),
            sa.Column("baseline_samples", sa.Integer, server_default="0"),
            sa.Column("observed_format_prev", sa.String(16)),
            sa.Column("updated_at", sa.DateTime),
        )
        op.create_index("ix_health_breaker", "source_health",
                        ["breaker_state", "next_half_open_at"], if_not_exists=True)
        op.create_index("ix_health_drift", "source_health", ["drift_score"], if_not_exists=True)
        op.create_index("ix_health_backoff", "source_health", ["backoff_until"],
                        if_not_exists=True)

    if "material_links" not in existing:
        op.create_table(
            "material_links",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("material_key", sa.String(80), nullable=False),
            sa.Column("article_id", sa.Integer,
                      sa.ForeignKey("articles.article_id", ondelete="CASCADE"), nullable=False),
            sa.Column("source_id", sa.String(28)),
            sa.Column("link_kind", sa.String(16), nullable=False),
            sa.Column("confidence", sa.Float, server_default="1.0"),
            sa.Column("simhash", sa.Integer),
            sa.Column("jaccard", sa.Float),
            sa.Column("is_primary_material", sa.Boolean, server_default="0"),
            sa.Column("created_by", sa.String(24), server_default="collector"),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("material_key", "article_id", name="uq_mat_article"),
        )
        op.create_index("ix_mat_key", "material_links", ["material_key"], if_not_exists=True)
        op.create_index("ix_mat_article", "material_links", ["article_id"], if_not_exists=True)

    if "import_batches" not in existing:
        op.create_table(
            "import_batches",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("batch_id", sa.String(32), nullable=False),
            sa.Column("mode", sa.String(12), nullable=False),
            sa.Column("source_kind", sa.String(24), nullable=False),
            sa.Column("input_ref", sa.String(400), nullable=False),
            sa.Column("input_filename", sa.String(400)),
            sa.Column("input_sha256", sa.String(64)),
            sa.Column("schema_version", sa.String(16)),
            sa.Column("total_records", sa.Integer, server_default="0"),
            sa.Column("accepted", sa.Integer, server_default="0"),
            sa.Column("rejected", sa.Integer, server_default="0"),
            sa.Column("warnings", sa.Integer, server_default="0"),
            sa.Column("diff_summary", sa.JSON),
            sa.Column("validator_report", sa.JSON),
            sa.Column("payload", sa.JSON),
            sa.Column("status", sa.String(16), server_default="pending"),
            sa.Column("rollback_of", sa.String(32)),
            sa.Column("error", sa.Text),
            sa.Column("started_by", sa.String(40)),
            sa.Column("started_at", sa.DateTime),
            sa.Column("committed_at", sa.DateTime),
            sa.Column("finished_at", sa.DateTime),
            sa.UniqueConstraint("batch_id", name="uq_imp_batch"),
        )
        op.create_index("ix_imp_status", "import_batches", ["status", "started_at"],
                        if_not_exists=True)
        op.create_index("ix_imp_sha", "import_batches", ["input_sha256"], if_not_exists=True)

    if "review_queue" not in existing:
        op.create_table(
            "review_queue",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("review_id", sa.String(32), nullable=False),
            sa.Column("subject_type", sa.String(20), nullable=False),
            sa.Column("subject_id", sa.String(40), nullable=False),
            sa.Column("display_name", sa.String(200)),
            sa.Column("reason_code", sa.String(48), nullable=False),
            sa.Column("severity", sa.String(8), server_default="warning"),
            sa.Column("priority", sa.Integer, server_default="100"),
            sa.Column("due_at", sa.DateTime),
            sa.Column("status", sa.String(16), server_default="open"),
            sa.Column("assignee", sa.String(40)),
            sa.Column("reviewer", sa.String(40)),
            sa.Column("review_result", sa.String(24)),
            sa.Column("review_note", sa.Text),
            sa.Column("evidence_refs", sa.JSON),
            sa.Column("probe_id", sa.String(32)),
            sa.Column("batch_id", sa.String(32)),
            sa.Column("created_at", sa.DateTime),
            sa.Column("resolved_at", sa.DateTime),
            sa.UniqueConstraint("review_id", name="uq_rvw_id"),
        )
        op.create_index("uq_rvw_open", "review_queue",
                        ["subject_type", "subject_id", "reason_code"], unique=True,
                        sqlite_where=sa.text("status='open'"), if_not_exists=True)
        op.create_index("ix_rvw_status", "review_queue", ["status", "due_at"],
                        if_not_exists=True)
        op.create_index("ix_rvw_subject", "review_queue", ["subject_type", "subject_id"],
                        if_not_exists=True)

    if "source_status_history" not in existing:
        op.create_table(
            "source_status_history",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("source_id", sa.String(28), nullable=False),
            sa.Column("from_status", sa.String(16)),
            sa.Column("to_status", sa.String(16), nullable=False),
            sa.Column("reason_code", sa.String(48)),
            sa.Column("reason", sa.Text),
            sa.Column("actor", sa.String(40), nullable=False),
            sa.Column("probe_id", sa.String(32)),
            sa.Column("changed_at", sa.DateTime),
        )
        op.create_index("ix_ssh_source_time", "source_status_history",
                        ["source_id", "changed_at"], if_not_exists=True)
        op.create_index("ix_ssh_to", "source_status_history", ["to_status"], if_not_exists=True)

    # ---- publisher 上的纯加法：v0.6 运行时口径（不改任何 Phase-1 原始列）
    pcols = _cols("publisher")
    if pcols:
        for name, coltype in PUBLISHER_RUNTIME_COLUMNS:
            if name not in pcols:
                op.add_column("publisher", sa.Column(name, coltype, nullable=True))
        op.create_index("ix_publisher_independence", "publisher",
                        ["runtime_independence_key"], if_not_exists=True)
        op.create_index("ix_publisher_org", "publisher", ["runtime_org_id"],
                        if_not_exists=True)


def downgrade() -> None:
    """
    回滚只删 0011 自己建的索引/列/表（必须已停调度器并完成备份，见架构 §8.4）。

    为什么 publisher 的去列**不用** `op.batch_alter_table`：
    batch 模式在 SQLite 上是“建临时表→拷贝→删旧表→改名”，而 `channel.pub_id` 对
    `publisher.pub_id` 带 `ON DELETE CASCADE`、`endpoint.ch_id` 又对 `channel.ch_id` 带
    `ON DELETE CASCADE`。实测（真实 v0.5 库副本 2985 条 endpoint）batch 重建 publisher
    会把 channel → endpoint 全部级联删光。因此这里改用 SQLite 3.35+ 的
    `ALTER TABLE ... DROP COLUMN`（先删列上的索引，列本身不带约束，不需要重建表）；
    老版本 SQLite 不支持时保留该列——留一个 NULL 列远好于毁掉 3000 条端点。
    """
    bind = op.get_bind()
    op.drop_index("ix_publisher_org", table_name="publisher", if_exists=True)
    op.drop_index("ix_publisher_independence", table_name="publisher", if_exists=True)
    pcols = _cols("publisher")
    for name, _ in PUBLISHER_RUNTIME_COLUMNS:
        if name not in pcols:
            continue
        try:
            bind.exec_driver_sql('ALTER TABLE publisher DROP COLUMN "%s"' % name)
        except sa.exc.OperationalError:      # SQLite < 3.35 或列被约束引用
            pass
    existing = _tables()
    for table in reversed(EXPECTED_TABLES):
        if table in existing:
            op.drop_table(table)
