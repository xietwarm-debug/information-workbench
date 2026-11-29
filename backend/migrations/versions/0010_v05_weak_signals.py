"""v0.5 迁移：弱信号检测、正反证据链、演进快照与定性机会假设表"""

from alembic import op
import sqlalchemy as sa

revision = "0010_v05_weak_signals"
down_revision = "0009_v042_core_fixes"
branch_labels = None
depends_on = None


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    existing = _tables()

    if "weak_signals" not in existing:
        op.create_table(
            "weak_signals",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("signal_id", sa.String(28), nullable=False, unique=True),
            sa.Column("concept_key", sa.String(180), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("summary", sa.Text),
            sa.Column("signal_kind", sa.String(40), nullable=False, server_default="EARLY_TECH_SHIFT"),
            sa.Column("domain", sa.String(60)),
            sa.Column("secondary_domains", sa.JSON),
            sa.Column("state", sa.String(32), nullable=False, server_default="PENDING_VERIFICATION"),
            sa.Column("discovery_mode", sa.String(16), nullable=False, server_default="LIVE"),
            sa.Column("window_start", sa.DateTime),
            sa.Column("window_end", sa.DateTime),
            sa.Column("what_changed", sa.Text),
            sa.Column("why_early", sa.Text),
            sa.Column("why_important", sa.Text),
            sa.Column("uncertainty_note", sa.Text),
            sa.Column("falsification_notes", sa.Text),
            sa.Column("abstained", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("abstain_reason", sa.String(300)),
            sa.Column("score_primary_density", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_independence", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_low_noise", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_novelty", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_cross_domain", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_actionability", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_momentum", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_counter_resilience", sa.Float, nullable=False, server_default="0"),
            sa.Column("confidence", sa.Float, nullable=False, server_default="0"),
            sa.Column("score_total", sa.Float, nullable=False, server_default="0"),
            sa.Column("dimensions_json", sa.JSON),
            sa.Column("raw_mention_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("supporting_evidence_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("counter_evidence_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("primary_material_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("independent_source_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("distinct_institution_types", sa.Integer, nullable=False, server_default="0"),
            sa.Column("reprint_filtered_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("backfill_filtered_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("active_search_filtered_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("publisher_entropy", sa.Float, nullable=False, server_default="0"),
            sa.Column("baseline_rate", sa.Float, nullable=False, server_default="0"),
            sa.Column("recent_rate", sa.Float, nullable=False, server_default="0"),
            sa.Column("growth_ratio", sa.Float, nullable=False, server_default="0"),
            sa.Column("debiasing_json", sa.JSON),
            sa.Column("linked_event_ids", sa.JSON),
            sa.Column("linked_article_ids", sa.JSON),
            sa.Column("linked_topic_ids", sa.JSON),
            sa.Column("linked_entity_ids", sa.JSON),
            sa.Column("linked_claim_ids", sa.JSON),
            sa.Column("following", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("starred", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("ignored", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("user_note", sa.Text),
            sa.Column("first_detected_at", sa.DateTime),
            sa.Column("last_updated_at", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("concept_key", "discovery_mode", name="uq_weak_signal_concept_mode"),
        )
        op.create_index("ix_weak_signals_signal_id", "weak_signals", ["signal_id"], if_not_exists=True)
        op.create_index("ix_weak_signals_concept_key", "weak_signals", ["concept_key"], if_not_exists=True)
        op.create_index("ix_weak_signals_domain", "weak_signals", ["domain"], if_not_exists=True)
        op.create_index("ix_weak_signals_state", "weak_signals", ["state"], if_not_exists=True)
        op.create_index("ix_weak_signals_mode_score", "weak_signals", ["discovery_mode", "score_total"], if_not_exists=True)

    if "signal_evidence_links" not in existing:
        op.create_table(
            "signal_evidence_links",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("signal_id", sa.String(28), nullable=False),
            sa.Column("article_id", sa.Integer, sa.ForeignKey("articles.article_id", ondelete="CASCADE"), nullable=False),
            sa.Column("event_id", sa.String(24)),
            sa.Column("claim_id", sa.Integer),
            sa.Column("pub_id", sa.String(16)),
            sa.Column("publisher_name", sa.String(300)),
            sa.Column("source_tier", sa.String(8)),
            sa.Column("source_identity", sa.String(64)),
            sa.Column("role", sa.String(24), nullable=False, server_default="SUPPORTING"),
            sa.Column("quote_snippet", sa.Text),
            sa.Column("quote_verified", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("char_start", sa.Integer),
            sa.Column("char_end", sa.Integer),
            sa.Column("published_at", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
            sa.UniqueConstraint("signal_id", "article_id", "role", name="uq_signal_article_role"),
        )
        op.create_index("ix_signal_ev_signal_id", "signal_evidence_links", ["signal_id"], if_not_exists=True)
        op.create_index("ix_signal_ev_article_id", "signal_evidence_links", ["article_id"], if_not_exists=True)

    if "signal_counter_evidence" not in existing:
        op.create_table(
            "signal_counter_evidence",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("signal_id", sa.String(28), nullable=False),
            sa.Column("search_task_id", sa.String(32)),
            sa.Column("check_type", sa.String(32), nullable=False, server_default="LIMITATION"),
            sa.Column("title", sa.String(400)),
            sa.Column("summary", sa.Text, nullable=False),
            sa.Column("source", sa.String(240)),
            sa.Column("article_id", sa.Integer),
            sa.Column("url", sa.String(1200)),
            sa.Column("source_identity", sa.String(64)),
            sa.Column("quote_snippet", sa.Text),
            sa.Column("quote_verified", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("char_start", sa.Integer),
            sa.Column("char_end", sa.Integer),
            sa.Column("impact", sa.String(16), nullable=False, server_default="WEAKENS"),
            sa.Column("published_at", sa.DateTime),
            sa.Column("created_at", sa.DateTime),
        )
        op.create_index("ix_signal_ce_signal_id", "signal_counter_evidence", ["signal_id"], if_not_exists=True)

    if "signal_snapshots" not in existing:
        op.create_table(
            "signal_snapshots",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("signal_id", sa.String(28), nullable=False),
            sa.Column("window_end", sa.DateTime),
            sa.Column("state", sa.String(32), nullable=False),
            sa.Column("score_total", sa.Float, nullable=False, server_default="0"),
            sa.Column("independent_source_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("counter_evidence_count", sa.Integer, nullable=False, server_default="0"),
            sa.Column("note", sa.String(400)),
            sa.Column("snapshot_at", sa.DateTime),
        )
        op.create_index("ix_signal_snap_signal_id", "signal_snapshots", ["signal_id"], if_not_exists=True)

    if "opportunity_hypotheses" not in existing:
        op.create_table(
            "opportunity_hypotheses",
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("hypothesis_id", sa.String(28), nullable=False, unique=True),
            sa.Column("signal_id", sa.String(28), nullable=False),
            sa.Column("title", sa.String(300), nullable=False),
            sa.Column("target_industry", sa.String(160)),
            sa.Column("why_now_trigger", sa.Text),
            sa.Column("pain_points", sa.JSON),
            sa.Column("target_users", sa.JSON),
            sa.Column("existing_solutions", sa.JSON),
            sa.Column("evidence_gaps", sa.JSON),
            sa.Column("risks", sa.JSON),
            sa.Column("falsification_conditions", sa.JSON),
            sa.Column("followup_questions", sa.JSON),
            sa.Column("linked_task_id", sa.String(32)),
            sa.Column("status", sa.String(24), nullable=False, server_default="HYPOTHESIS"),
            sa.Column("generation_mode", sa.String(24), nullable=False, server_default="RULE_GROUNDED"),
            sa.Column("credits", sa.Float, nullable=False, server_default="0"),
            sa.Column("user_note", sa.Text),
            sa.Column("created_at", sa.DateTime),
            sa.Column("updated_at", sa.DateTime),
        )
        op.create_index("ix_opp_hyp_signal_id", "opportunity_hypotheses", ["signal_id"], if_not_exists=True)


def downgrade() -> None:
    op.drop_table("opportunity_hypotheses")
    op.drop_table("signal_snapshots")
    op.drop_table("signal_counter_evidence")
    op.drop_table("signal_evidence_links")
    op.drop_table("weak_signals")
