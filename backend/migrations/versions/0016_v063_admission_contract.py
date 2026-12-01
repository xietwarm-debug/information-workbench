"""v0.6.3 configuration-bound admission contract.

Probe and admission fingerprints use existing JSON columns. Historical receipts
are retained for audit but cannot authorize execution under the new rule version.
An upgraded SQLite enabled default of 1 is not authorization: every supported
claim/execution path checks a bound receipt. No FK-bearing table is rebuilt.
"""
revision = "0016_v063_admission_contract"
down_revision = "0015_v062_data_migration_log"
branch_labels = None
depends_on = None

def upgrade():
    pass

def downgrade():
    pass
