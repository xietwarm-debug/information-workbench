"""v0.6.2 迁移：数据迁移台账 `data_migration_log`（DEP-01）

## 为什么需要一张台账表

DEP-01 的验收不是"跑完命令看着像对了"，而是三条硬约束：

1. **可复现**：空库安装与升级库按 `source_id` 逐行一致的机构/分组/发布者关系；
2. **幂等**：同一条数据迁移重复执行必须 0 改动；
3. **可回滚**：任何一步都能说清"回滚到哪儿、怎么校验"。

命令行的"我跑过了"不构成证据。因此每一步数据迁移（身份关系重算、领域修复、
正文回填…）在写库后都往本表落一行：谁跑的、跑在哪个库、改了多少行、
输入指纹（sha256）、以及回滚提示（记录文件路径 + 反向操作代码）。

`scripts/migrate_v062.py` 用 `(step, input_sha256)` 判重：
同一输入第二次执行直接判定 `noop`，这是幂等性的**结构化**保证，而不是靠运气。

## 本迁移做什么

只建表 + 两个索引，全部幂等（已存在即跳过），不写任何业务数据。

    step            迁移步骤名（identity_rekey / domain_migration / …）
    step_version    步骤实现版本（改了算法必须升版本，旧记录不覆盖）
    input_sha256    输入数据指纹（同一 step+指纹 = 已经跑过）
    mode            dry-run / apply / rollback
    db_path         目标库绝对路径（多副本并行实验时能分清跑在哪个副本）
    rows_changed    实际改动行数（第二遍必须是 0）
    detail          JSON：计数、映射摘要、记录文件路径、回滚方法
    rollback_of     回滚的是哪一条台账（自引用，便于审计回滚链）
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0015_v062_data_migration_log"
down_revision = "0014_v062_fulltext"
branch_labels = None
depends_on = None

TABLE = "data_migration_log"


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def upgrade() -> None:
    if TABLE in _tables():
        return
    op.create_table(
        TABLE,
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("step", sa.String(64), nullable=False),
        sa.Column("step_version", sa.String(24), nullable=False, server_default="1"),
        sa.Column("input_sha256", sa.String(64)),
        sa.Column("mode", sa.String(16), nullable=False, server_default="apply"),
        sa.Column("db_path", sa.Text),
        sa.Column("rows_changed", sa.Integer, nullable=False, server_default="0"),
        sa.Column("applied_at", sa.String(32), nullable=False),
        sa.Column("applied_by", sa.String(60)),
        sa.Column("detail", sa.JSON),
        sa.Column("rollback_of", sa.Integer),
    )
    op.create_index("ix_dml_step", TABLE, ["step", "applied_at"])
    op.create_index("ix_dml_fingerprint", TABLE, ["step", "input_sha256"])


def downgrade() -> None:
    if TABLE not in _tables():
        return
    for name in ("ix_dml_fingerprint", "ix_dml_step"):
        try:
            op.drop_index(name, table_name=TABLE)
        except Exception:  # noqa: BLE001 - 索引可能不存在
            pass
    op.drop_table(TABLE)
