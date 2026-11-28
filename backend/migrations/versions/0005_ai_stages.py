"""0005_ai_stages —— v0.2.2：L2/L3 分析阶段分离、AI 结果保护、真实成本记账

新增：
  article_analysis_stage   每个 (article_id, stage) 一行，L2 与 L3 的缓存/版本/状态完全独立
  articles.ai_level        已完成到第几层（0/2/3）
  articles.ai_verified     AI 是否已验证该条（规则重评估不得覆盖其锁定字段）
  articles.ai_verified_at
  articles.ai_fields_locked 逗号分隔的"被 AI 锁定"的字段名
  ai_usage_logs.stage      调用属于哪一层（2/3/4）
  ai_usage_logs.credits    反代返回的真实 credit 消耗（非估算）
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0005_ai_stages"
down_revision = "0004_domain_method"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "article_analysis_stage",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("article_id", sa.Integer, nullable=False, index=True),
        sa.Column("stage", sa.Integer, nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="PENDING"),
        sa.Column("model", sa.String(80)),
        sa.Column("prompt_version", sa.String(32)),
        sa.Column("content_hash", sa.String(64)),
        sa.Column("tokens_in", sa.Integer, server_default="0"),
        sa.Column("tokens_out", sa.Integer, server_default="0"),
        sa.Column("cost_usd", sa.Float, server_default="0"),
        sa.Column("credits", sa.Float, server_default="0"),
        sa.Column("latency_ms", sa.Integer),
        sa.Column("attempts", sa.Integer, server_default="0"),
        sa.Column("error", sa.String(400)),
        sa.Column("updated_at", sa.DateTime),
        sa.UniqueConstraint("article_id", "stage", name="uq_analysis_stage"),
    )
    op.create_index("ix_analysis_stage_status", "article_analysis_stage", ["stage", "status"])

    with op.batch_alter_table("articles") as b:
        b.add_column(sa.Column("ai_level", sa.Integer, server_default="0"))
        b.add_column(sa.Column("ai_verified", sa.Boolean, nullable=True))
        b.add_column(sa.Column("ai_verified_at", sa.DateTime))
        b.add_column(sa.Column("ai_fields_locked", sa.String(200)))
    op.create_index("ix_articles_ai_level", "articles", ["ai_level"])
    op.create_index("ix_articles_ai_verified", "articles", ["ai_verified"])

    with op.batch_alter_table("ai_usage_logs") as b:
        b.add_column(sa.Column("stage", sa.Integer))
        b.add_column(sa.Column("credits", sa.Float))


def downgrade() -> None:
    with op.batch_alter_table("ai_usage_logs") as b:
        b.drop_column("credits")
        b.drop_column("stage")
    op.drop_index("ix_articles_ai_verified", table_name="articles")
    op.drop_index("ix_articles_ai_level", table_name="articles")
    with op.batch_alter_table("articles") as b:
        for c in ("ai_fields_locked", "ai_verified_at", "ai_verified", "ai_level"):
            b.drop_column(c)
    op.drop_index("ix_analysis_stage_status", table_name="article_analysis_stage")
    op.drop_table("article_analysis_stage")
