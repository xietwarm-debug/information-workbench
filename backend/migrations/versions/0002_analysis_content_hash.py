"""0002_analysis_content_hash —— 为 article_analysis 增加 content_hash

用途：判断"正文是否发生实质变化，是否需要重新分析"。
不加这一列时，只能判断"是否分析过"，会导致分析过的文章永远不会再分析
（正文更新后也跳过），与 AI 流水线的缓存策略相矛盾。
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0002_analysis_hash"
down_revision = "0001_baseline"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("article_analysis") as batch:
        batch.add_column(sa.Column("content_hash", sa.String(length=64), nullable=True))
    op.create_index("ix_article_analysis_content_hash", "article_analysis", ["content_hash"])


def downgrade() -> None:
    op.drop_index("ix_article_analysis_content_hash", table_name="article_analysis")
    with op.batch_alter_table("article_analysis") as batch:
        batch.drop_column("content_hash")
