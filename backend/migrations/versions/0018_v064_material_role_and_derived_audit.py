"""v0.6.4: separate 6 material/evidence metrics and add legacy review status + migration audit table."""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0018_v064_derived_audit"
down_revision = "0017_v063_evidence_version"
branch_labels = None
depends_on = None

COLUMN_SPECS: dict[str, list[tuple[str, sa.types.TypeEngine, dict]]] = {
    "events": [
        ("independent_organization_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("deduped_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("analysis_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("unknown_role_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("derived_taxonomy_version", sa.String(24), {"nullable": True}),
    ],
    "weak_signals": [
        ("independent_organization_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("deduped_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("analysis_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("unknown_role_material_count", sa.Integer(), {"nullable": True, "server_default": "0"}),
        ("taxonomy_version", sa.String(24), {"nullable": True}),
        ("review_status", sa.String(24), {"nullable": True}),
        ("review_note", sa.Text(), {"nullable": True}),
    ],
    "daily_briefs": [
        ("taxonomy_version", sa.String(24), {"nullable": True}),
        ("review_status", sa.String(24), {"nullable": True}),
        ("review_note", sa.Text(), {"nullable": True}),
    ],
    "research_reports": [
        ("taxonomy_version", sa.String(24), {"nullable": True}),
        ("review_status", sa.String(24), {"nullable": True}),
        ("review_note", sa.Text(), {"nullable": True}),
    ],
    "opportunity_hypotheses": [
        ("taxonomy_version", sa.String(24), {"nullable": True}),
        ("review_status", sa.String(24), {"nullable": True}),
        ("review_note", sa.Text(), {"nullable": True}),
    ],
}

for table in ("signal_snapshots", "search_tasks"):
    COLUMN_SPECS[table] = COLUMN_SPECS["daily_briefs"]

AUDIT_TABLE = "v064_migration_audit"


def upgrade() -> None:
    con = op.get_bind()
    inspector = sa.inspect(con)
    existing_tables = set(inspector.get_table_names())

    for table, cols in COLUMN_SPECS.items():
        if table not in existing_tables:
            continue
        have = {c["name"] for c in inspector.get_columns(table)}
        for name, col_type, kwargs in cols:
            if name not in have:
                op.add_column(table, sa.Column(name, col_type, **kwargs))

    if AUDIT_TABLE not in existing_tables:
        op.create_table(
            AUDIT_TABLE,
            sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
            sa.Column("run_id", sa.String(48), nullable=False),
            sa.Column("phase", sa.String(32), nullable=False),
            sa.Column("entity_type", sa.String(32), nullable=False),
            sa.Column("entity_id", sa.String(64), nullable=False),
            sa.Column("before_json", sa.Text(), nullable=True),
            sa.Column("after_json", sa.Text(), nullable=True),
            sa.Column("after_sha256", sa.String(64), nullable=False),
            sa.Column("applied_at", sa.String(32), nullable=False),
        )
        op.create_index("ix_v064_audit_entity", AUDIT_TABLE, ["entity_type", "entity_id"])
        op.create_index("ix_v064_audit_run", AUDIT_TABLE, ["run_id", "phase"])


    from app.material_migration import apply
    apply(con)


def downgrade() -> None:
    con = op.get_bind()
    inspector = sa.inspect(con)
    existing_tables = set(inspector.get_table_names())

    from app.material_migration import rollback
    rollback(con)
    # Retain the journal (including archived versions) across downgrades.
    for table, cols in COLUMN_SPECS.items():
        if table in existing_tables:
            have = {c["name"] for c in inspector.get_columns(table)}
            for name, _, _ in cols:
                if name in have:
                    con.exec_driver_sql(f'ALTER TABLE "{table}" DROP COLUMN "{name}"')
