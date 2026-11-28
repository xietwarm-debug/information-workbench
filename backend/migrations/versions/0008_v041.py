"""v0.4.1 迁移：任务状态机审计、调用级预算台账、证据分级、溯源字段"""

from alembic import op
import sqlalchemy as sa

revision = "0008_v041"
down_revision = "0007_research"
branch_labels = None
depends_on = None


def _cols(table: str) -> set[str]:
    import sqlalchemy as _sa
    insp = _sa.inspect(op.get_bind())
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    # ---------------- 1) 任务状态机审计 + 调用级预算台账
    op.create_table(
        "research_task_events",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("task_id", sa.String(32), nullable=False, index=True),
        sa.Column("from_status", sa.String(24)),
        sa.Column("to_status", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(400)),
        sa.Column("actor", sa.String(24), default="system"),
        sa.Column("at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "budget_ledger",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("task_id", sa.String(32), index=True),
        sa.Column("kind", sa.String(24), nullable=False),  # SEARCH/FETCH/AI/EMBED
        sa.Column("provider", sa.String(40)),
        sa.Column("estimated", sa.Float, default=0.0),
        sa.Column("reserved", sa.Float, default=0.0),
        sa.Column("actual", sa.Float, default=0.0),
        sa.Column("released", sa.Float, default=0.0),
        sa.Column("confirmed", sa.Boolean, default=False),
        sa.Column("ok", sa.Boolean, default=True),
        sa.Column("detail", sa.String(400)),
        sa.Column("at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "search_query_cache",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("query", sa.String(400)),
        sa.Column("provider", sa.String(40)),
        sa.Column("hits", sa.Integer, default=0),
        sa.Column("payload", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )

    # ---------------- 2) 文章溯源（§11 数据契约）
    ac = _cols("articles")
    new_cols = [
        ("search_result_id", sa.String(32)),
        ("published_at_source", sa.String(24)),   # FEED / PAGE_META / JSONLD / UNKNOWN
        ("published_at_note", sa.String(200)),
        ("search_discovered_at", sa.DateTime),
        ("acquisition_pipeline_state", sa.String(24)),  # NEW..DONE 逐段状态
        ("pipeline_state_note", sa.String(300)),
    ]
    for name, typ in new_cols:
        if name not in ac:
            op.add_column("articles", sa.Column(name, typ))
    op.create_index("ix_articles_search_result", "articles", ["search_result_id"],
                    if_not_exists=True)

    # ---------------- 3) 证据分级（§08）
    ec = _cols("evidence_discoveries")
    for name, typ in [("evidence_class", sa.String(28)),
                      ("claim_id", sa.String(32)),
                      ("snippet", sa.Text),
                      ("independent_group", sa.String(64)),
                      ("contribution_note", sa.String(600)),
                      ("judged_by", sa.String(24))]:
        if name not in ec:
            op.add_column("evidence_discoveries", sa.Column(name, typ))

    # ---------------- 4) 缺口状态变更依据（§10）
    gc = _cols("research_gaps")
    for name, typ in [("resolution_detail", sa.Text),
                      ("status_reason", sa.String(400)),
                      ("evidence_article_ids", sa.Text)]:
        if name not in gc:
            op.add_column("research_gaps", sa.Column(name, typ))

    # ---------------- 5) 搜索结果 → 文章回填钩子
    sc = _cols("search_results")
    for name, typ in [("article_id", sa.Integer),
                      ("extraction_status", sa.String(24)),
                      ("failure_reason", sa.String(300))]:
        if name not in sc:
            op.add_column("search_results", sa.Column(name, typ))


def downgrade() -> None:
    # 只回滚新增表与新增列（保留数据）
    for t in ("budget_ledger", "research_task_events", "search_query_cache"):
        op.drop_table(t)
