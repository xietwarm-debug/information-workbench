"""Bind verified quotations to content digests; old unbound claims require review."""
import sqlalchemy as sa
from alembic import op
revision='0017_v063_evidence_version'
down_revision='0016_v063_admission_contract'
branch_labels=None
depends_on=None
TABLES=('evidence_discoveries','signal_evidence_links','signal_counter_evidence')
def upgrade():
    con=op.get_bind()
    for table in TABLES:
        columns={c['name'] for c in sa.inspect(con).get_columns(table)}
        for name,kind in [('content_digest',sa.String(64)),('verification_status',sa.String(32)),('verified_at',sa.DateTime())]:
            if name not in columns: op.add_column(table,sa.Column(name,kind,nullable=True))
        con.execute(sa.text(f"UPDATE {table} SET quote_verified=0, verification_status='UNVERIFIED' WHERE content_digest IS NULL"))
def downgrade():
    for table in TABLES:
        with op.batch_alter_table(table) as batch:
            for name in ('content_digest','verification_status','verified_at'):batch.drop_column(name)
