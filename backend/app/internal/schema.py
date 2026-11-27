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


def create_all() -> None:
    Base.metadata.create_all(engine)
    with engine.begin() as con:
        con.exec_driver_sql(FTS_SQL)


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
