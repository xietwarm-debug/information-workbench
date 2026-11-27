"""0001 baseline —— 建立 v0.1/v0.2 的完整表结构

设计说明：
- 这是**基线迁移**：从零建立 Phase 1 镜像表（publisher/channel/endpoint/adapter/evidence）
  与运行时表（subscriptions/articles/... ）以及 FTS5 索引；
- 之后的 schema 变更请用 `alembic revision --autogenerate` 生成增量迁移；
- 严禁在迁移里写 DROP TABLE 之类会删除既有业务数据的语句（本迁移的 downgrade 仅在
  显式执行 `alembic downgrade base` 时删除，正常升级路径不会触发）。
"""
from __future__ import annotations

from alembic import op

from app import models  # noqa: F401
from app.db import Base

revision = "0001_baseline"
down_revision = None
branch_labels = None
depends_on = None

FTS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    article_id UNINDEXED, title, title_zh, summary, content, tokenize='trigram'
);
"""


def upgrade() -> None:
    bind = op.get_bind()
    Base.metadata.create_all(bind=bind)
    bind.exec_driver_sql(FTS_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    bind.exec_driver_sql("DROP TABLE IF EXISTS articles_fts")
    Base.metadata.drop_all(bind=bind)
