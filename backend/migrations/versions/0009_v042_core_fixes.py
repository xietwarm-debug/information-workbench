"""v0.4.2 迁移：引文原文核实、最终证据判定统一、四维独立性计数、任务部分失败与预算预留令牌"""

from alembic import op
import sqlalchemy as sa

revision = "0009_v042_core_fixes"
down_revision = "0008_v041"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    # 1) articles: 日期精度
    ac = _cols("articles")
    if "published_precision" not in ac:
        op.add_column("articles", sa.Column("published_precision", sa.String(16), server_default="UNKNOWN"))

    # 2) events: 四维来源计数 + 父事件/系列键
    ec = _cols("events")
    for name, col in [
        ("primary_material_count", sa.Column("primary_material_count", sa.Integer, server_default="0")),
        ("verified_evidence_count", sa.Column("verified_evidence_count", sa.Integer, server_default="0")),
        ("parent_event_id", sa.Column("parent_event_id", sa.String(24))),
        ("series_key", sa.Column("series_key", sa.String(160))),
    ]:
        if name not in ec:
            op.add_column("events", col)
    op.create_index("ix_events_parent_event_id", "events", ["parent_event_id"], if_not_exists=True)
    op.create_index("ix_events_series_key", "events", ["series_key"], if_not_exists=True)

    # 3) search_tasks: 部分失败可追溯字段
    tc = _cols("search_tasks")
    for name, col in [
        ("partial_failure", sa.Column("partial_failure", sa.Boolean, server_default="0")),
        ("failed_steps", sa.Column("failed_steps", sa.JSON)),
    ]:
        if name not in tc:
            op.add_column("search_tasks", col)

    # 4) evidence_discoveries: 原文引文验证与最终判定字段
    dc = _cols("evidence_discoveries")
    for name, col in [
        ("final_evidence_class", sa.Column("final_evidence_class", sa.String(28))),
        ("raw_quote", sa.Column("raw_quote", sa.Text)),
        ("quote_match_kind", sa.Column("quote_match_kind", sa.String(24))),
        ("quote_verified", sa.Column("quote_verified", sa.Boolean, server_default="0")),
        ("char_start", sa.Column("char_start", sa.Integer)),
        ("char_end", sa.Column("char_end", sa.Integer)),
    ]:
        if name not in dc:
            op.add_column("evidence_discoveries", col)
    op.create_index(
        "ix_evidence_discoveries_final_class",
        "evidence_discoveries",
        ["final_evidence_class"],
        if_not_exists=True,
    )

    # 5) budget_ledger: 预留令牌与结算标记（支持重启恢复与幂等结算）
    bc = _cols("budget_ledger")
    for name, col in [
        ("reservation_id", sa.Column("reservation_id", sa.String(48))),
        ("settled", sa.Column("settled", sa.Boolean, server_default="1")),
    ]:
        if name not in bc:
            op.add_column("budget_ledger", col)
    op.create_index("ix_budget_ledger_reservation_id", "budget_ledger", ["reservation_id"], if_not_exists=True)

    # 6) 回填历史 NULL 证据分类与预算结算位
    bind = op.get_bind()
    bind.execute(sa.text(
        "UPDATE evidence_discoveries "
        "SET evidence_class = COALESCE(evidence_class, 'RELATED_MATERIAL'), "
        "    final_evidence_class = COALESCE(final_evidence_class, evidence_class, 'RELATED_MATERIAL') "
        "WHERE evidence_class IS NULL OR final_evidence_class IS NULL"
    ))
    bind.execute(sa.text(
        "UPDATE budget_ledger SET settled = 1 WHERE settled IS NULL"
    ))


def downgrade() -> None:
    op.drop_index("ix_budget_ledger_reservation_id", table_name="budget_ledger", if_exists=True)
    op.drop_index("ix_evidence_discoveries_final_class", table_name="evidence_discoveries", if_exists=True)
    op.drop_index("ix_events_series_key", table_name="events", if_exists=True)
    op.drop_index("ix_events_parent_event_id", table_name="events", if_exists=True)
