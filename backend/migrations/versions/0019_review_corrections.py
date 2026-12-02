"""Reconcile evidence review provenance and content grades on existing 0018 databases."""
from alembic import op

from app import review_migration
from app.material_migration import rollback

revision = "0019_review_corrections"
down_revision = "0018_v064_derived_audit"
branch_labels = None
depends_on = None


def upgrade():
    review_migration.apply(op.get_bind())


def downgrade():
    rollback(op.get_bind(), review_migration.VERSION)
