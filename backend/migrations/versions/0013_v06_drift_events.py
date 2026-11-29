"""v0.6 迁移：把漂移事件表 `source_drift_events` 纳入正式迁移

为什么单独一条：
`health_service.py` 为了不与其他工程师并行改 `registry/models.py`，自己声明了
`SourceDriftEvent` 模型并在首次使用时 `CREATE TABLE IF NOT EXISTS` 兜底。
新库走 `create_all()` 没问题，但"跑过 alembic 的老库"只有在第一次检测漂移时才会补表，
这与本项目"schema 由迁移统一管理"的约定不一致，且审计时无法从迁移历史看出这张表。

本迁移做三件事（全部幂等、只增不改）：
  1. `CREATE TABLE IF NOT EXISTS source_drift_events`（列与 health_service.SourceDriftEvent 完全一致）；
  2. 建两个索引（按源+时间、按类型+确认状态）；
  3. 不做任何回填、不改任何既有表。

downgrade 只删本表与索引（不触碰其它表）。
"""

from alembic import op
import sqlalchemy as sa

revision = "0013_v06_drift_events"
down_revision = "0012_v06_publisher_role"
branch_labels = None
depends_on = None

TABLE = "source_drift_events"


def _has_table() -> bool:
    return TABLE in set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    bind = op.get_bind()
    if not _has_table():
        op.create_table(
            TABLE,
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("source_id", sa.String(28), nullable=False),
            sa.Column("kind", sa.String(32), nullable=False),
            sa.Column("flag", sa.String(32), nullable=False),
            sa.Column("severity", sa.String(8), nullable=False, server_default="warning"),
            sa.Column("before", sa.JSON),
            sa.Column("after", sa.JSON),
            sa.Column("streak", sa.Integer, nullable=False, server_default="1"),
            sa.Column("confirmed", sa.Boolean, nullable=False, server_default="0"),
            sa.Column("detail", sa.JSON),
            sa.Column("detected_at", sa.DateTime),
        )
    existing = {ix["name"] for ix in sa.inspect(bind).get_indexes(TABLE)}
    if "ix_drift_source_time" not in existing:
        op.create_index("ix_drift_source_time", TABLE, ["source_id", "detected_at"])
    if "ix_drift_kind" not in existing:
        op.create_index("ix_drift_kind", TABLE, ["kind", "confirmed"])


def downgrade() -> None:
    if not _has_table():
        return
    try:
        op.drop_index("ix_drift_kind", table_name=TABLE)
    except Exception:  # noqa: BLE001 - 索引可能不存在
        pass
    try:
        op.drop_index("ix_drift_source_time", table_name=TABLE)
    except Exception:  # noqa: BLE001
        pass
    op.drop_table(TABLE)
