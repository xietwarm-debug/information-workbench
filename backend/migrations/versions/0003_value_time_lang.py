"""0003_value_time_lang —— v0.2.1 核心字段：价值分层 / 时间状态 / 语言识别 / 领域分离

新增内容（只加列，不改不删，保证向后兼容）：
  articles: content_kind, value_tier, global_importance, domain_importance, completeness,
            rule_confidence, assess_method, assessed_at, time_state, time_state_reason,
            scheduled_publish_at, lang_method, lang_confidence, publisher_domain,
            channel_domain
  article_analysis: global_importance, domain_importance, completeness, value_tier, analysis_level
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0003_value_time_lang"
down_revision = "0002_analysis_hash"
branch_labels = None
depends_on = None

ARTICLE_COLS = [
    ("content_kind", sa.String(24)),
    ("value_tier", sa.String(2)),
    ("global_importance", sa.Float()),
    ("domain_importance", sa.Float()),
    ("completeness", sa.Float()),
    ("rule_confidence", sa.Float()),
    ("assess_method", sa.String(20)),
    ("assessed_at", sa.DateTime()),
    ("time_state", sa.String(16)),
    ("time_state_reason", sa.String(300)),
    ("scheduled_publish_at", sa.DateTime()),
    ("lang_method", sa.String(20)),
    ("lang_confidence", sa.Float()),
    ("publisher_domain", sa.String(60)),
    ("channel_domain", sa.String(60)),
]
ANALYSIS_COLS = [
    ("global_importance", sa.Float()),
    ("domain_importance", sa.Float()),
    ("completeness", sa.Float()),
    ("value_tier", sa.String(2)),
    ("analysis_level", sa.Integer()),
]
ARTICLE_INDEXES = [("ix_articles_content_kind", ["content_kind"]),
                   ("ix_articles_value_tier", ["value_tier"]),
                   ("ix_articles_time_state", ["time_state"]),
                   ("ix_articles_global_importance", ["global_importance"])]


def upgrade() -> None:
    with op.batch_alter_table("articles") as batch:
        for name, typ in ARTICLE_COLS:
            batch.add_column(sa.Column(name, typ, nullable=True))
    for idx, cols in ARTICLE_INDEXES:
        op.create_index(idx, "articles", cols)
    with op.batch_alter_table("article_analysis") as batch:
        for name, typ in ANALYSIS_COLS:
            batch.add_column(sa.Column(name, typ, nullable=True))
    op.create_index("ix_analysis_global_importance", "article_analysis", ["global_importance"])
    op.create_index("ix_analysis_value_tier", "article_analysis", ["value_tier"])


def downgrade() -> None:
    op.drop_index("ix_analysis_value_tier", table_name="article_analysis")
    op.drop_index("ix_analysis_global_importance", table_name="article_analysis")
    with op.batch_alter_table("article_analysis") as batch:
        for name, _ in ANALYSIS_COLS:
            batch.drop_column(name)
    for idx, _ in ARTICLE_INDEXES:
        op.drop_index(idx, table_name="articles")
    with op.batch_alter_table("articles") as batch:
        for name, _ in ARTICLE_COLS:
            batch.drop_column(name)
