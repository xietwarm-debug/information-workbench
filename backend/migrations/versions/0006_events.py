"""0006_events —— v0.3 事件系统 + 模型服务熔断状态

新增表（全部为新增，不改动已有表结构，保证升级不破坏用户数据）：
  events, event_articles, event_updates, event_claims, entities, event_entities,
  event_relations, event_watchlist, event_history, clustering_jobs, user_event_state,
  event_embeddings, ai_service_state
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0006_events"
down_revision = "0005_ai_stages"
branch_labels = None
depends_on = None

TABLES = [
    ("events", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, unique=True, index=True)),
        ("title_zh", sa.String(300), dict(index=True)),
        ("title_original", sa.String(400), {}),
        ("summary", sa.Text, {}),
        ("event_type", sa.String(32), dict(server_default="OTHER", index=True)),
        ("event_status", sa.String(24), dict(server_default="EMERGING", index=True)),
        ("primary_domain", sa.String(60), dict(index=True)),
        ("secondary_domains", sa.String(200), {}),
        ("significance_level", sa.String(2), dict(index=True)),
        ("global_importance", sa.Float, dict(index=True)),
        ("personal_relevance", sa.Float, dict(index=True)),
        ("confidence", sa.Float, {}),
        ("occurred_at", sa.DateTime, dict(index=True)),
        ("occurred_end_at", sa.DateTime, {}),
        ("occurred_precision", sa.String(12), dict(server_default="UNKNOWN")),
        ("first_reported_at", sa.DateTime, dict(index=True)),
        ("first_discovered_at", sa.DateTime, {}),
        ("last_updated_at", sa.DateTime, {}),
        ("last_material_update_at", sa.DateTime, dict(index=True)),
        ("article_count", sa.Integer, dict(server_default="0")),
        ("independent_source_count", sa.Integer, dict(server_default="0")),
        ("update_count", sa.Integer, dict(server_default="0")),
        ("material_update_count", sa.Integer, dict(server_default="0")),
        ("claim_count", sa.Integer, dict(server_default="0")),
        ("disputed_claim_count", sa.Integer, dict(server_default="0")),
        ("review_status", sa.String(20), dict(server_default="AUTO")),
        ("clustering_version", sa.String(24), {}),
        ("entity_key", sa.String(200), dict(index=True)),
        ("locked_by_user", sa.Boolean, dict(server_default=sa.text("0"))),
        ("merged_into", sa.String(24), dict(index=True)),
        ("created_at", sa.DateTime, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("event_articles", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("article_id", sa.Integer, dict(nullable=False, index=True)),
        ("relation_type", sa.String(20), dict(server_default="SUPPORTING")),
        ("match_confidence", sa.Float, {}),
        ("match_reason", sa.String(400), {}),
        ("contribution_type", sa.String(24), {}),
        ("is_manual", sa.Boolean, dict(server_default=sa.text("0"))),
        ("clustering_version", sa.String(24), {}),
        ("added_at", sa.DateTime, {}),
    ]),
    ("event_updates", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("title", sa.String(300), dict(nullable=False)),
        ("content", sa.Text, {}),
        ("update_type", sa.String(24), dict(server_default="NEW_FACT")),
        ("occurred_at", sa.DateTime, dict(index=True)),
        ("occurred_precision", sa.String(12), dict(server_default="UNKNOWN")),
        ("reported_at", sa.DateTime, {}),
        ("discovered_at", sa.DateTime, {}),
        ("source_article_id", sa.Integer, dict(index=True)),
        ("evidence_article_ids", sa.JSON, {}),
        ("importance", sa.Float, {}),
        ("confidence", sa.Float, {}),
        ("is_material", sa.Boolean, dict(server_default=sa.text("1"), index=True)),
        ("is_backfill", sa.Boolean, dict(server_default=sa.text("0"))),
        ("created_at", sa.DateTime, {}),
    ]),
    ("event_claims", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("claim_text", sa.Text, dict(nullable=False)),
        ("claim_kind", sa.String(20), dict(server_default="FACT")),
        ("claimant", sa.String(200), {}),
        ("claimed_at", sa.DateTime, {}),
        ("status", sa.String(24), dict(server_default="SOURCE_CLAIM", index=True)),
        ("support_article_ids", sa.JSON, {}),
        ("contradict_article_ids", sa.JSON, {}),
        ("independent_support_count", sa.Integer, dict(server_default="0")),
        ("propagation_group", sa.String(80), dict(index=True)),
        ("confidence", sa.Float, {}),
        ("valid_from", sa.DateTime, {}),
        ("valid_to", sa.DateTime, {}),
        ("correction_note", sa.Text, {}),
        ("is_retracted", sa.Boolean, dict(server_default=sa.text("0"))),
        ("is_corrected", sa.Boolean, dict(server_default=sa.text("0"))),
        ("created_at", sa.DateTime, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("entities", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("entity_id", sa.String(24), dict(nullable=False, unique=True, index=True)),
        ("name", sa.String(200), dict(nullable=False, index=True)),
        ("name_en", sa.String(200), {}),
        ("entity_type", sa.String(24), dict(server_default="ORGANIZATION")),
        ("aliases", sa.JSON, {}),
        ("country", sa.String(60), {}),
        ("url", sa.String(400), {}),
        ("publisher_id", sa.String(20), {}),
        ("created_at", sa.DateTime, {}),
    ]),
    ("event_entities", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("entity_id", sa.String(24), dict(nullable=False, index=True)),
        ("role", sa.String(40), {}),
        ("is_primary", sa.Boolean, dict(server_default=sa.text("0"))),
        ("evidence_article_id", sa.Integer, {}),
    ]),
    ("event_relations", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("related_event_id", sa.String(24), dict(nullable=False, index=True)),
        ("relation_type", sa.String(24), dict(server_default="FOLLOW_UP")),
        ("confidence", sa.Float, {}),
        ("reason", sa.String(400), {}),
        ("evidence_article_ids", sa.JSON, {}),
        ("created_at", sa.DateTime, {}),
    ]),
    ("event_watchlist", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, unique=True, index=True)),
        ("notify_level", sa.String(20), dict(server_default="MATERIAL")),
        ("created_at", sa.DateTime, {}),
        ("last_notified_at", sa.DateTime, {}),
        ("last_seen_material_update_at", sa.DateTime, {}),
    ]),
    ("event_history", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("event_id", sa.String(24), dict(nullable=False, index=True)),
        ("field", sa.String(40), dict(nullable=False)),
        ("old_value", sa.Text, {}),
        ("new_value", sa.Text, {}),
        ("reason", sa.String(300), {}),
        ("actor", sa.String(20), dict(server_default="system")),
        ("created_at", sa.DateTime, {}),
    ]),
    ("clustering_jobs", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("job_type", sa.String(24), dict(server_default="cluster", index=True)),
        ("status", sa.String(16), dict(server_default="PENDING", index=True)),
        ("article_id", sa.Integer, dict(index=True)),
        ("event_id", sa.String(24), dict(index=True)),
        ("model", sa.String(80), {}),
        ("prompt_version", sa.String(32), {}),
        ("clustering_version", sa.String(24), {}),
        ("candidates", sa.JSON, {}),
        ("decision", sa.String(24), {}),
        ("confidence", sa.Float, {}),
        ("reason", sa.Text, {}),
        ("tokens_in", sa.Integer, {}),
        ("tokens_out", sa.Integer, {}),
        ("credits", sa.Float, {}),
        ("latency_ms", sa.Integer, {}),
        ("ok", sa.Boolean, {}),
        ("error", sa.Text, {}),
        ("started_at", sa.DateTime, {}),
        ("finished_at", sa.DateTime, {}),
    ]),
    ("user_event_state", [
        ("event_id", sa.String(24), dict(primary_key=True)),
        ("read_at", sa.DateTime, {}),
        ("starred", sa.Boolean, dict(server_default=sa.text("0"))),
        ("following", sa.Boolean, dict(server_default=sa.text("0"))),
        ("tags", sa.JSON, {}),
        ("note", sa.Text, {}),
        ("updated_at", sa.DateTime, {}),
    ]),
    ("event_embeddings", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("target_type", sa.String(12), dict(server_default="article")),
        ("target_id", sa.String(32), dict(nullable=False, index=True)),
        ("model_name", sa.String(80), dict(nullable=False)),
        ("model_version", sa.String(40), dict(server_default="v1")),
        ("dim", sa.Integer, dict(server_default="0")),
        ("vector", sa.Text, {}),
        ("text_hash", sa.String(64), {}),
        ("created_at", sa.DateTime, {}),
    ]),
    ("ai_service_state", [
        ("id", sa.Integer, dict(primary_key=True)),
        ("consecutive_failures", sa.Integer, dict(server_default="0")),
        ("breaker_level", sa.Integer, dict(server_default="0")),
        ("paused_until", sa.DateTime, {}),
        ("pause_reason", sa.String(300), {}),
        ("probe_started_at", sa.DateTime, {}),
        ("total_calls", sa.Integer, dict(server_default="0")),
        ("total_failures", sa.Integer, dict(server_default="0")),
        ("last_error_kind", sa.String(24), {}),
        ("last_error", sa.String(400), {}),
        ("last_success_at", sa.DateTime, {}),
        ("last_failure_at", sa.DateTime, {}),
        ("err_network_timeout", sa.Integer, dict(server_default="0")),
        ("err_auth", sa.Integer, dict(server_default="0")),
        ("err_rate_limit", sa.Integer, dict(server_default="0")),
        ("err_model_unavailable", sa.Integer, dict(server_default="0")),
        ("err_parse_error", sa.Integer, dict(server_default="0")),
        ("err_budget", sa.Integer, dict(server_default="0")),
        ("err_other", sa.Integer, dict(server_default="0")),
        ("updated_at", sa.DateTime, {}),
    ]),
]

# (表名, 唯一列组合, 约束名) —— 建表时内联，SQLite 不支持事后 ALTER
UNIQUES = [
    ("event_articles", ["event_id", "article_id"], "uq_event_article"),
    ("event_entities", ["event_id", "entity_id"], "uq_event_entity"),
    ("event_relations", ["event_id", "related_event_id", "relation_type"], "uq_event_relation"),
    ("event_embeddings", ["target_type", "target_id", "model_name"], "uq_embedding_target"),
]

INDEXES = [
    ("ix_event_status_update", "events", ["event_status", "last_updated_at"]),
    ("ix_entity_type_name", "entities", ["entity_type", "name"]),
]


def upgrade() -> None:
    uniq_by_table = {t: (cols, name) for t, cols, name in UNIQUES}
    for name, cols in TABLES:
        constraints = []
        if name in uniq_by_table:
            ucols, uname = uniq_by_table[name]
            constraints.append(sa.UniqueConstraint(*ucols, name=uname))
        if name == "event_articles":
            constraints.append(sa.ForeignKeyConstraint(
                ["article_id"], ["articles.article_id"],
                name="fk_event_articles_article", ondelete="CASCADE"))
        op.create_table(name, *[sa.Column(c, t, **kw) for c, t, kw in cols], *constraints)
    for idx, table, cols in INDEXES:
        op.create_index(idx, table, cols)


def downgrade() -> None:
    for idx, table, _cols in INDEXES:
        op.drop_index(idx, table_name=table)
    for name, _cols in reversed(TABLES):
        op.drop_table(name)
