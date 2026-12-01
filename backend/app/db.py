"""
db.py —— SQLite 连接管理（WAL + 外键 + 合理的超时/同步策略）

为什么用同步 SQLAlchemy：单机个人系统，行数万级，
同步驱动（sqlite3）比 async 更简单、更可控，也便于调度器与 CLI 共用同一套代码。
FastAPI 侧通过线程池执行，不会阻塞事件循环（见 api/deps.py 的 run_in_threadpool 用法）。
"""
from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    settings.ensure_dirs()
    url = "sqlite+pysqlite:///%s" % settings.db_path.as_posix()
    eng = create_engine(url, future=True, connect_args={
        "timeout": 30,
        "check_same_thread": False,
    })

    @event.listens_for(eng, "connect")
    def _on_connect(dbapi_conn, _rec):  # noqa: ANN001
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA journal_mode=WAL")
        cur.execute("PRAGMA foreign_keys=ON")
        cur.execute("PRAGMA synchronous=NORMAL")
        cur.execute("PRAGMA busy_timeout=30000")
        cur.execute("PRAGMA temp_store=MEMORY")
        cur.close()

    return eng


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, class_=Session)
from . import evidence_version as _evidence_version  # register centralized evidence guard


@contextmanager
def session_scope() -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        s.commit()
    except Exception:
        s.rollback()
        raise
    finally:
        s.close()


def raw_connect() -> sqlite3.Connection:
    """给 FTS5 / PRAGMA / 迁移等需要原生连接的地方使用"""
    con = sqlite3.connect(str(settings.db_path), timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    con.execute("PRAGMA journal_mode=WAL")
    return con


def db_stats() -> dict:
    con = raw_connect()
    try:
        tables = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        counts = {}
        for t in tables:
            if t.startswith("sqlite_"):
                continue
            try:
                counts[t] = con.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]
            except sqlite3.Error:
                counts[t] = None
        size = settings.db_path.stat().st_size if settings.db_path.exists() else 0
        return {"db_path": str(settings.db_path), "size_bytes": size, "tables": counts}
    finally:
        con.close()
