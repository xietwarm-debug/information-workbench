"""0004_domain_method —— 领域判定方式/置信度/主题标签（v0.2.1 §07）

新增：
  articles.domain_method      content / inherited / unknown
  articles.domain_confidence  0~1
  articles.topic_tags         逗号分隔的具体主题词
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004_domain_method"
down_revision = "0003_value_time_lang"
branch_labels = None
depends_on = None

COLS = [("domain_method", sa.String(16)), ("domain_confidence", sa.Float()),
        ("topic_tags", sa.String(300))]


def upgrade() -> None:
    with op.batch_alter_table("articles") as batch:
        for name, typ in COLS:
            batch.add_column(sa.Column(name, typ, nullable=True))
    op.create_index("ix_articles_domain_method", "articles", ["domain_method"])


def downgrade() -> None:
    op.drop_index("ix_articles_domain_method", table_name="articles")
    with op.batch_alter_table("articles") as batch:
        for name, _ in COLS:
            batch.drop_column(name)
