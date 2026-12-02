"""
schema.py —— 建表 / FTS5 初始化 / 默认设置

为什么在 Alembic 之外还需要这个：
- SQLAlchemy 的 create_all 负责"首次建表"（全新环境、测试环境都走这里）；
- Alembic 负责"后续演进"（migrations/ 下有一条 baseline 与版本表）；
- FTS5 虚拟表是原生 SQL，SQLAlchemy 不建，因此在这里统一初始化。

中文检索方案（已实测，见 docs/02_DATABASE_DESIGN.md）：
- 使用 FTS5 的 `trigram` 分词器：支持中文子串（"半导体" 能命中 "中国半导体出口管制"）与英文前缀；
- 对 <3 字符的查询退化为 LIKE；
- FTS 内容由应用层在写入 / 更新文章时同步维护（显式、可测试，避免触发器黑洞）。
"""
from __future__ import annotations

import json
import sqlite3

from ..db import Base, engine, raw_connect
from .. import models  # noqa: F401  确保所有模型被注册

FTS_SQL = """
CREATE VIRTUAL TABLE IF NOT EXISTS articles_fts USING fts5(
    article_id UNINDEXED,
    title,
    title_zh,
    summary,
    content,
    tokenize='trigram'
);
"""

DEFAULT_SETTINGS = {
    "scoring_weights": {"impact_scope": 20, "novelty": 20, "evidence_value": 15,
                        "long_term_impact": 15, "uniqueness": 10, "timeliness": 10,
                        "user_relevance": 10},
    "collection": {"max_concurrency": 4, "per_domain_interval_sec": 1.5,
                   "default_frequency_minutes": 360, "retry_backoff_seconds": 60,
                   "max_consecutive_failures": 5},
    "ui": {"default_sort": "importance", "theme": "system", "reading_width": 760},
    "export": {"obsidian_dir": "", "mode": "summary_only"},
    "ai": {"enabled": False, "daily_token_limit": 800000, "daily_cost_limit_usd": 2.0},
}


def ensure_v042_columns() -> None:
    """幂等补齐 v0.4.2 新增列（兼容未显式执行 alembic 的旧库与测试库）"""
    specs: dict[str, list[tuple[str, str]]] = {
        "articles": [
            ("published_precision", " VARCHAR(16) DEFAULT 'UNKNOWN'"),
        ],
        "events": [
            ("primary_material_count", "INTEGER DEFAULT 0"),
            ("verified_evidence_count", "INTEGER DEFAULT 0"),
            ("parent_event_id", "VARCHAR(24)"),
            ("series_key", "VARCHAR(160)"),
        ],
        "search_tasks": [
            ("partial_failure", "BOOLEAN DEFAULT 0"),
            ("failed_steps", "TEXT"),
        ],
        "evidence_discoveries": [
            ("final_evidence_class", "VARCHAR(28)"),
            ("raw_quote", "TEXT"),
            ("quote_match_kind", "VARCHAR(24)"),
            ("quote_verified", "BOOLEAN DEFAULT 0"),
            ("char_start", "INTEGER"),
            ("char_end", "INTEGER"),
        ],
        "budget_ledger": [
            ("reservation_id", "VARCHAR(48)"),
            ("settled", "BOOLEAN DEFAULT 1"),
        ],
    }
    con = raw_connect()
    try:
        existing_tables = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for table, cols in specs.items():
            if table not in existing_tables:
                continue
            have = {c[1] for c in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
            for col_name, col_ddl in cols:
                if col_name not in have:
                    con.execute(f'ALTER TABLE "{table}" ADD COLUMN {col_name} {col_ddl}')
        if "evidence_discoveries" in existing_tables:
            con.execute(
                "UPDATE evidence_discoveries "
                "SET evidence_class = COALESCE(evidence_class, 'RELATED_MATERIAL'), "
                "    final_evidence_class = COALESCE(final_evidence_class, evidence_class, 'RELATED_MATERIAL') "
                "WHERE evidence_class IS NULL OR final_evidence_class IS NULL"
            )
        con.commit()
    finally:
        con.close()


def ensure_v06_columns() -> None:
    """
    幂等补齐 v0.6 在既有表上新增的列与索引（兼容“只用 create_all 建库”的旧库与测试库）。

    只做两件事，且都只增不改：
      1. `publisher.runtime_*`：v0.6 的机构归并口径。`pub_id = sha1(domain)` 的生成式
         绝不重算（改了会让新旧文章落在不同键上），机构层信息一律走 runtime_ 前缀新列；
      2. `registry_sources.publisher_role` / `quality_overrides`（0012）：`publisher_role`
         是独立性计数的第一类字段——只有 primary 才算独立一手来源，缺列会让
         独立性汇总把 bibliographic index（Crossref/OpenAlex/PubMed…）当成一手来源而虚高；
      3. `ix_publisher_independence` / `ix_publisher_org` 与 `ix_regsrc_role` 索引。
    不做任何 UPDATE/回填：回填是显式脚本（0012 迁移）的事，启动期隐式改数据等于让
    老库行为不可预期。
    `events.independence_shadow / independence_mode`（影子计数）由事件链路的 owner 负责，
    不在本函数内，避免与并行开发撞车。
    """
    specs: dict[str, list[tuple[str, str]]] = {
        "publisher": [
            ("runtime_org_id", "VARCHAR(24)"),
            ("runtime_publisher_key", "VARCHAR(24)"),
            ("runtime_role", "VARCHAR(12)"),
            ("runtime_independence_key", "VARCHAR(32)"),
            ("runtime_status_v06", "VARCHAR(16)"),
            ("runtime_quality_score", "FLOAT"),
            ("runtime_quality_tier", "VARCHAR(1)"),
            ("runtime_updated_at", "DATETIME"),
        ],
        "registry_sources": [
            ("publisher_role", "VARCHAR(12) DEFAULT 'primary'"),
            ("quality_overrides", "JSON"),
        ],
    }
    con = raw_connect()
    try:
        existing_tables = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for table, cols in specs.items():
            if table not in existing_tables:
                continue
            have = {c[1] for c in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
            for col_name, col_ddl in cols:
                if col_name not in have:
                    con.execute(f'ALTER TABLE "{table}" ADD COLUMN {col_name} {col_ddl}')
        if "publisher" in existing_tables:
            con.execute("CREATE INDEX IF NOT EXISTS ix_publisher_independence "
                        "ON publisher (runtime_independence_key)")
            con.execute("CREATE INDEX IF NOT EXISTS ix_publisher_org "
                        "ON publisher (runtime_org_id)")
        if "registry_sources" in existing_tables:
            con.execute("CREATE INDEX IF NOT EXISTS ix_regsrc_role "
                        "ON registry_sources (publisher_role)")
        con.commit()
    finally:
        con.close()


def ensure_v064_columns() -> None:
    """幂等补齐 v0.6.4 新增的六维统计、旧分类复核状态与迁移审计表。"""
    specs: dict[str, list[tuple[str, str]]] = {
        "events": [
            ("independent_organization_count", "INTEGER DEFAULT 0"),
            ("deduped_material_count", "INTEGER DEFAULT 0"),
            ("analysis_material_count", "INTEGER DEFAULT 0"),
            ("unknown_role_material_count", "INTEGER DEFAULT 0"),
            ("derived_taxonomy_version", "VARCHAR(24)"),
        ],
        "weak_signals": [
            ("independent_organization_count", "INTEGER DEFAULT 0"),
            ("deduped_material_count", "INTEGER DEFAULT 0"),
            ("analysis_material_count", "INTEGER DEFAULT 0"),
            ("unknown_role_material_count", "INTEGER DEFAULT 0"),
            ("taxonomy_version", "VARCHAR(24)"),
            ("review_status", "VARCHAR(24)"),
            ("review_note", "TEXT"),
        ],
        "daily_briefs": [
            ("taxonomy_version", "VARCHAR(24)"),
            ("review_status", "VARCHAR(24)"),
            ("review_note", "TEXT"),
        ],
        "research_reports": [
            ("taxonomy_version", "VARCHAR(24)"),
            ("review_status", "VARCHAR(24)"),
            ("review_note", "TEXT"),
        ],
        "opportunity_hypotheses": [
            ("taxonomy_version", "VARCHAR(24)"),
            ("review_status", "VARCHAR(24)"),
            ("review_note", "TEXT"),
        ],
    }
    for table in ("signal_snapshots", "search_tasks"):
        specs[table] = specs["daily_briefs"]
    con = raw_connect()
    try:
        existing_tables = {
            r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for table, cols in specs.items():
            if table not in existing_tables:
                continue
            have = {c[1] for c in con.execute(f'PRAGMA table_info("{table}")').fetchall()}
            for col_name, col_ddl in cols:
                if col_name not in have:
                    con.execute(f'ALTER TABLE "{table}" ADD COLUMN {col_name} {col_ddl}')
        con.execute("""
            CREATE TABLE IF NOT EXISTS v064_migration_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id VARCHAR(48) NOT NULL,
                phase VARCHAR(32) NOT NULL,
                entity_type VARCHAR(32) NOT NULL,
                entity_id VARCHAR(64) NOT NULL,
                before_json TEXT,
                after_json TEXT,
                after_sha256 VARCHAR(64) NOT NULL,
                applied_at VARCHAR(32) NOT NULL
            )
        """)
        con.execute("CREATE INDEX IF NOT EXISTS ix_v064_audit_entity ON v064_migration_audit (entity_type, entity_id)")
        con.execute("CREATE INDEX IF NOT EXISTS ix_v064_audit_run ON v064_migration_audit (run_id, phase)")
        con.commit()
    finally:
        con.close()


def create_all() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.exec_driver_sql(FTS_SQL)
    ensure_v042_columns()
    ensure_v06_columns()
    ensure_v064_columns()
    from ..material_migration import apply
    from ..review_migration import apply as apply_review_corrections
    with engine.begin() as con:
        apply(con)
        apply_review_corrections(con)


def ensure_defaults() -> None:
    con = raw_connect()
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY, value TEXT, updated_at TEXT)""")
        for k, v in DEFAULT_SETTINGS.items():
            row = con.execute("SELECT key FROM app_settings WHERE key=?", (k,)).fetchone()
            if not row:
                con.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,datetime('now'))",
                            (k, json.dumps(v, ensure_ascii=False)))
        con.execute("""CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY, applied_at TEXT)""")
        cur = con.execute("SELECT MAX(version) FROM schema_version").fetchone()
        if not cur or cur[0] is None:
            con.execute("INSERT INTO schema_version(version,applied_at) VALUES(1,datetime('now'))")
        con.commit()
    finally:
        con.close()


def fts_sync(article_id: int, title: str, title_zh: str, summary: str, content: str) -> None:
    con = raw_connect()
    try:
        con.execute("DELETE FROM articles_fts WHERE article_id=?", (article_id,))
        con.execute("INSERT INTO articles_fts(article_id,title,title_zh,summary,content) "
                    "VALUES(?,?,?,?,?)",
                    (article_id, title or "", title_zh or "", summary or "", (content or "")[:20000]))
        con.commit()
    finally:
        con.close()


def fts_delete(article_id: int) -> None:
    con = raw_connect()
    try:
        con.execute("DELETE FROM articles_fts WHERE article_id=?", (article_id,))
        con.commit()
    finally:
        con.close()


def fts_search(q: str, limit: int = 50) -> list[tuple[int, float]]:
    """返回 [(article_id, bm25_score)]；<3 字符的查询用 LIKE 退化（trigram 限制）"""
    con = raw_connect()
    try:
        q = (q or "").strip()
        if not q:
            return []
        if len(q) < 3:
            rows = con.execute(
                "SELECT article_id FROM articles_fts WHERE title LIKE ? OR title_zh LIKE ? "
                "OR summary LIKE ? LIMIT ?", ("%%%s%%" % q,) * 3 + (limit,)).fetchall()
            return [(r[0], 0.0) for r in rows]
        try:
            rows = con.execute(
                "SELECT article_id, bm25(articles_fts) AS s FROM articles_fts "
                "WHERE articles_fts MATCH ? ORDER BY s LIMIT ?", (q, limit)).fetchall()
            if rows:
                return [(r[0], float(r[1] or 0)) for r in rows]
        except sqlite3.OperationalError:
            pass
        rows = con.execute(
            "SELECT article_id FROM articles_fts WHERE title LIKE ? OR title_zh LIKE ? "
            "OR summary LIKE ? OR content LIKE ? LIMIT ?",
            ("%%%s%%" % q,) * 4 + (limit,)).fetchall()
        return [(r[0], 0.0) for r in rows]
    finally:
        con.close()
