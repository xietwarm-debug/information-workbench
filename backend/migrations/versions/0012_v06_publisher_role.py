"""v0.6 迁移：`registry_sources.publisher_role` 成为第一类字段（独立性计数依赖它）

为什么必须单独一条迁移：
`06_SOURCE_REGISTRY_SCHEMA.json` 已把 `publisher_role` 列为必填，因为独立性计数的口径是
“只有 primary 才算独立一手来源”。缺这一列时，Crossref/OpenAlex/PubMed 这类**书目索引**
会被当成一手来源，`primary_only_organization_count` 从 89 虚高到 109（+20，实测）。
因此本迁移做三件事，全部幂等、只增不改：
  1. 补列 `publisher_role`（默认 'primary'）与 `quality_overrides`（人工质量覆盖留档）；
  2. 回填历史行的空值（老库导入时还没有这一列，只能保守地当 primary）；
  3. 建 `ix_regsrc_role` 索引（独立性汇总按 role 过滤）。

严禁重建 `publisher` 或任何既有表：`channel.pub_id` / `endpoint.ch_id` 是
`ON DELETE CASCADE`，SQLite 的表重建（batch_alter_table）会把这些行级联删光
（0011 的 downgrade 已实测踩过，见该文件注释）。
"""

from alembic import op
import sqlalchemy as sa

revision = "0012_v06_publisher_role"
down_revision = "0011_v06_registry"
branch_labels = None
depends_on = None

NEW_COLUMNS = (
    ("publisher_role", sa.String(12)),
    ("quality_overrides", sa.JSON),
)


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _cols(table: str) -> set[str]:
    insp = sa.inspect(op.get_bind())
    if table not in insp.get_table_names():
        return set()
    return {c["name"] for c in insp.get_columns(table)}


def upgrade() -> None:
    if "registry_sources" not in _tables():
        # 0011 尚未执行的库（例如只跑过 create_all 的测试库）：列的兜底由
        # internal/schema.py::ensure_v06_columns 负责，这里直接跳过即可。
        return

    have = _cols("registry_sources")
    if "publisher_role" not in have:
        op.add_column("registry_sources",
                      sa.Column("publisher_role", sa.String(12), nullable=True,
                                server_default="primary"))
    if "quality_overrides" not in have:
        op.add_column("registry_sources", sa.Column("quality_overrides", sa.JSON))

    bind = op.get_bind()
    # 回填：老行没有这一列 → 只能保守记为 primary（与 0011 导入时的默认行为一致），
    # 真正的角色修正走导入/PATCH（会留痕），迁移不做业务判断。
    bind.execute(sa.text(
        "UPDATE registry_sources SET publisher_role = 'primary' "
        "WHERE publisher_role IS NULL OR publisher_role = ''"))
    bind.execute(sa.text(
        "UPDATE registry_sources SET role = publisher_role "
        "WHERE (role IS NULL OR role = '') "))
    op.create_index("ix_regsrc_role", "registry_sources", ["publisher_role"],
                    if_not_exists=True)


def downgrade() -> None:
    op.drop_index("ix_regsrc_role", table_name="registry_sources", if_exists=True)
    if "registry_sources" not in _tables():
        return
    have = _cols("registry_sources")
    bind = op.get_bind()
    for name, _ in NEW_COLUMNS:
        if name not in have:
            continue
        try:
            # 不重建表：SQLite 3.35+ 的 DROP COLUMN 足够（列上没有唯一/外键约束）
            bind.exec_driver_sql('ALTER TABLE registry_sources DROP COLUMN "%s"' % name)
        except sa.exc.OperationalError:
            pass
