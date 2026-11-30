"""v0.6.2 迁移：正文补全队列 + 正文版本表 + articles 两个新列

对应 Phase D（采集/全文质量）与 UI-01（领域菜单污染）：

  1. `article_content_queue` —— **持久化**的正文补全队列（AUD-COL-02）。
     为什么必须是表而不是内存集合：预算要跨 tick / 跨进程消费，公平轮转的依据
     （`attempts` / `last_attempt_at`）必须活过进程重启；崩溃留下的 INFLIGHT 行靠
     `lease_until` 过期收回（`fulltext_backfill.recover_stale()`）。
  2. `article_content_versions` —— 每次正文回填写一条版本记录（旧正文 + 旧指纹 +
     前后分级/字符数 + 引用重定位统计），保证"正文版本号 + 旧版本可审计"。
  3. `articles.source_host` —— 站点主机独立成列（UI-01：`primary_domain` 只写受控研究领域）。
  4. `articles.content_grade` —— 内容分级（FULLTEXT/PARTIAL/SUMMARY/STRUCTURED/METADATA/MISSING），
     让"摘要"不再冒充"完整原文"（AUD-COL-03）。

全部幂等、只增不改；`upgrade()` 不写任何业务数据（存量修复由
`research/v0.6.2/scripts/fulltext_repair.py` 与 Phase F 的 domain_migration 负责）。

注意：`fulltext_backfill.ensure_schema()` 在运行时也会用等价 DDL 兜底建表/补列，
因此**没跑过 alembic 的副本**同样可用（这一点对本仓库"多副本并行实验"的纪律很重要）。
"""

from alembic import op
import sqlalchemy as sa

revision = "0014_v062_fulltext"
down_revision = "0013_v06_drift_events"
branch_labels = None
depends_on = None

QUEUE = "article_content_queue"
VERSIONS = "article_content_versions"


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _columns(table: str) -> set[str]:
    bind = op.get_bind()
    if table not in _tables():
        return set()
    return {c["name"] for c in sa.inspect(bind).get_columns(table)}


def upgrade() -> None:
    bind = op.get_bind()
    tables = _tables()

    if QUEUE not in tables:
        op.create_table(
            QUEUE,
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("article_id", sa.Integer, nullable=False),
            sa.Column("original_url", sa.Text),
            sa.Column("source_id", sa.String(32)),
            sa.Column("grade_now", sa.String(16), nullable=False, server_default="METADATA"),
            sa.Column("target_grade", sa.String(16), nullable=False, server_default="FULLTEXT"),
            sa.Column("state", sa.String(16), nullable=False, server_default="PENDING"),
            sa.Column("priority", sa.Integer, nullable=False, server_default="100"),
            sa.Column("attempts", sa.Integer, nullable=False, server_default="0"),
            sa.Column("consecutive_failures", sa.Integer, nullable=False, server_default="0"),
            sa.Column("last_error_code", sa.String(32)),
            sa.Column("last_error", sa.String(300)),
            sa.Column("next_attempt_at", sa.String(32)),
            sa.Column("last_attempt_at", sa.String(32)),
            sa.Column("lease_until", sa.String(32)),
            sa.Column("created_at", sa.String(32)),
            sa.Column("updated_at", sa.String(32)),
            sa.UniqueConstraint("article_id", name="uq_acq_article"),
        )
    existing_ix = {ix["name"] for ix in sa.inspect(bind).get_indexes(QUEUE)}
    if "ix_acq_state" not in existing_ix:
        op.create_index("ix_acq_state", QUEUE, ["state", "next_attempt_at"])
    if "ix_acq_fair" not in existing_ix:
        op.create_index("ix_acq_fair", QUEUE, ["attempts", "last_attempt_at"])

    if VERSIONS not in tables:
        op.create_table(
            VERSIONS,
            sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
            sa.Column("article_id", sa.Integer, nullable=False),
            sa.Column("version_no", sa.Integer, nullable=False),
            sa.Column("grade_before", sa.String(16)),
            sa.Column("grade_after", sa.String(16)),
            sa.Column("chars_before", sa.Integer, server_default="0"),
            sa.Column("chars_after", sa.Integer, server_default="0"),
            sa.Column("content_hash_before", sa.String(64)),
            sa.Column("content_hash_after", sa.String(64)),
            sa.Column("method", sa.String(40)),
            sa.Column("source", sa.String(32)),
            sa.Column("old_content", sa.Text),
            sa.Column("published_at_snapshot", sa.String(32)),
            sa.Column("time_state_snapshot", sa.String(24)),
            sa.Column("provenance_snapshot", sa.Text),
            sa.Column("refs_checked", sa.Integer, server_default="0"),
            sa.Column("refs_reanchored", sa.Integer, server_default="0"),
            sa.Column("refs_invalidated", sa.Integer, server_default="0"),
            sa.Column("offset_shift", sa.Integer),
            sa.Column("fts_synced", sa.Boolean, server_default="0"),
            sa.Column("note", sa.String(300)),
            sa.Column("created_at", sa.String(32)),
            sa.UniqueConstraint("article_id", "version_no", name="uq_acv_article_version"),
        )
    existing_ix = {ix["name"] for ix in sa.inspect(bind).get_indexes(VERSIONS)}
    if "ix_acv_article" not in existing_ix:
        op.create_index("ix_acv_article", VERSIONS, ["article_id", "version_no"])

    cols = _columns("articles")
    if cols and "source_host" not in cols:
        op.add_column("articles", sa.Column("source_host", sa.String(160)))
        op.create_index("ix_articles_source_host", "articles", ["source_host"])
    if cols and "content_grade" not in cols:
        op.add_column("articles", sa.Column("content_grade", sa.String(16)))
        op.create_index("ix_articles_content_grade", "articles", ["content_grade"])


def downgrade() -> None:
    cols = _columns("articles")
    if "content_grade" in cols:
        try:
            op.drop_index("ix_articles_content_grade", table_name="articles")
        except Exception:  # noqa: BLE001 - 索引可能不存在
            pass
        op.drop_column("articles", "content_grade")
    if "source_host" in cols:
        try:
            op.drop_index("ix_articles_source_host", table_name="articles")
        except Exception:  # noqa: BLE001
            pass
        op.drop_column("articles", "source_host")
    tables = _tables()
    if VERSIONS in tables:
        op.drop_table(VERSIONS)
    if QUEUE in tables:
        op.drop_table(QUEUE)
