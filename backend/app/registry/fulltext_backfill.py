"""
fulltext_backfill.py —— 正文补全队列（持久化 / 可重试 / 公平轮转 / 可恢复）+ 正文版本化回填
（v0.6.2 Phase D：AUD-COL-02 / AUD-COL-03）

为什么需要独立模块，而不是塞进 `ingest_bridge`：
  `ingest_items()` 是"一次采集 tick 内"的短事务，它没有跨轮次的记忆。审计 AUD-COL-02 的
  反例正是这样来的：固定顺序的列表每轮都从第 1 条开始，`_prepare_body` 在 URL 去重**之前**
  被调用，于是每轮预算都花在同几条旧条目上；抓回来的 342 字正文落在 duplicate 分支被丢弃，
  3 轮之后 3 条材料仍然全空（证据 `evidence/collection_probe.json#repeat_cycles`）。
  结论：**预算不能和"列表顺序"绑定**，必须和"库里还缺正文的材料"绑定，而且要跨轮次持久化。

三条硬约束（都在本模块落地）：
  1. **持久化**：队列在 SQLite 表 `article_content_queue` 里，进程重启/调度器换 worker 都还在；
  2. **公平轮转**：领取顺序 `attempts ASC, last_attempt_at ASC, id ASC` —— 被尝试过最少的先上，
     同一轮内每条只领一次，因此"预算=1 × N 条"表现为严格的轮流，而不是饿死后面的条目；
  3. **可恢复**：领取即写租约 `lease_until`；进程崩溃留下的 INFLIGHT 行由 `recover_stale()`
     在租约过期后收回，重新排队（失败次数不清零，避免"崩溃即免费重试"的无限循环）。

正文版本化回填（`apply_fulltext`）的边界：
  * **只改** `clean_content / raw_content / content_hash / extraction_status / source_metadata.content_*`；
  * **绝不改** `published_at / updated_at / time_state / source_identity / pub-ch-ep 溯源`；
  * 每次都写一条 `article_content_versions`（旧正文、旧指纹、前后分级、字符数、方法、引用重定位统计）；
  * FTS 在事务提交后同步；`evidence_discoveries.char_start/char_end` 按"在新正文里重新定位
    raw_quote"重算，定位不到就显式置 `quote_verified=0 + quote_match_kind='reanchor_failed'`
    —— 破坏要**留痕可查**，不能静默。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import text
from sqlalchemy.orm import Session

from ..db import session_scope
from ..models import Article
from ..processing import dedup, extract
from ..processing.readability import is_template_only
from ..processing.text import canonical_url

log = logging.getLogger("iw.registry.fulltext")

# ============================================================ 1. 内容分级（AUD-COL-03）
#: 材料正文质量分级。**摘要永远不等于完整原文**——这是 AUD-COL-03 的核心口径。
GRADE_FULLTEXT = "FULLTEXT"      # 达到全文质量线的正式正文
GRADE_PARTIAL = "PARTIAL"        # 有正文片段，但未达质量线 / 被截断
GRADE_SUMMARY = "SUMMARY"        # 只有官方摘要 / description
GRADE_STRUCTURED = "STRUCTURED"  # 只有原始结构化记录（JSON/SDMX/API 字段），无 prose
GRADE_METADATA = "METADATA"      # 只有标题/链接/时间等元数据，正文为空
GRADE_MISSING = "MISSING"        # 连元数据都不完整（无标题且无发布时间）

#: 从好到差（越大越好），用于"是否值得回填""是否算改进"的比较
GRADE_RANK = {GRADE_FULLTEXT: 5, GRADE_PARTIAL: 4, GRADE_SUMMARY: 3,
              GRADE_STRUCTURED: 2, GRADE_METADATA: 1, GRADE_MISSING: 0}
GRADES = tuple(GRADE_RANK)

#: 正文质量线（与 `processing/extract.py::MIN_BODY_CHARS` 同源口径：<200 字不算全文）
FULLTEXT_MIN_CHARS = extract.MIN_BODY_CHARS
#: 摘要"够用"的下限（低于此为"几乎没拿到东西"）
SUMMARY_MIN_CHARS = extract.MIN_FALLBACK_CHARS

#: extraction_status 是 v0.4 就有的列语义（ok/partial/failed/skipped），分级是 v0.6.2 的新列，
#: 两者一一映射，旧读法（面板、事件聚类）不会因为新列而失真。
STATUS_OF_GRADE = {GRADE_FULLTEXT: "ok", GRADE_PARTIAL: "partial", GRADE_SUMMARY: "partial",
                   GRADE_STRUCTURED: "partial", GRADE_METADATA: "failed",
                   GRADE_MISSING: "failed"}


def grade_of(*, extraction_status: str | None, chars: int, from_summary: bool = False,
             structured: bool = False, has_title: bool = True) -> str:
    """把"提取结果"折算成分级。**唯一**分级入口（测试与脚本都走它，口径不会分叉）。"""
    st = (extraction_status or "").lower()
    if st == "ok" and chars >= FULLTEXT_MIN_CHARS:
        return GRADE_FULLTEXT
    if from_summary:
        return GRADE_SUMMARY if chars else (GRADE_METADATA if has_title else GRADE_MISSING)
    if chars >= SUMMARY_MIN_CHARS:
        return GRADE_PARTIAL
    if structured:
        return GRADE_STRUCTURED
    if chars > 0:
        return GRADE_PARTIAL
    return GRADE_METADATA if has_title else GRADE_MISSING


def is_fillable(grade: str | None) -> bool:
    """该分级是否还需要补全（FULLTEXT 是终点，缺正文/仅摘要/仅元数据都要补）。"""
    return (grade or GRADE_METADATA) != GRADE_FULLTEXT


def better_than(a: str | None, b: str | None) -> bool:
    return GRADE_RANK.get(a or GRADE_MISSING, 0) > GRADE_RANK.get(b or GRADE_MISSING, 0)


# ============================================================ 2. 表结构（幂等）
TABLE_QUEUE = "article_content_queue"
TABLE_VERSIONS = "article_content_versions"

DDL = (
    # ---- 补全队列：一条材料一行，跨轮次持久化 ----
    """
    CREATE TABLE IF NOT EXISTS article_content_queue (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        original_url TEXT,
        source_id VARCHAR(32),
        grade_now VARCHAR(16) NOT NULL DEFAULT 'METADATA',
        target_grade VARCHAR(16) NOT NULL DEFAULT 'FULLTEXT',
        state VARCHAR(16) NOT NULL DEFAULT 'PENDING',   -- PENDING/INFLIGHT/RETRY/DONE/DEAD
        priority INTEGER NOT NULL DEFAULT 100,
        attempts INTEGER NOT NULL DEFAULT 0,
        consecutive_failures INTEGER NOT NULL DEFAULT 0,
        last_error_code VARCHAR(32),
        last_error VARCHAR(300),
        next_attempt_at VARCHAR(32),
        last_attempt_at VARCHAR(32),
        lease_until VARCHAR(32),
        created_at VARCHAR(32),
        updated_at VARCHAR(32),
        UNIQUE (article_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_acq_state ON article_content_queue (state, next_attempt_at)",
    "CREATE INDEX IF NOT EXISTS ix_acq_fair ON article_content_queue (attempts, last_attempt_at)",
    # ---- 正文版本：每次回填写一条，旧正文可审计 ----
    """
    CREATE TABLE IF NOT EXISTS article_content_versions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article_id INTEGER NOT NULL,
        version_no INTEGER NOT NULL,
        grade_before VARCHAR(16),
        grade_after VARCHAR(16),
        chars_before INTEGER DEFAULT 0,
        chars_after INTEGER DEFAULT 0,
        content_hash_before VARCHAR(64),
        content_hash_after VARCHAR(64),
        method VARCHAR(40),
        source VARCHAR(32),
        old_content TEXT,
        published_at_snapshot VARCHAR(32),
        time_state_snapshot VARCHAR(24),
        provenance_snapshot TEXT,
        refs_checked INTEGER DEFAULT 0,
        refs_reanchored INTEGER DEFAULT 0,
        refs_invalidated INTEGER DEFAULT 0,
        offset_shift INTEGER,
        fts_synced BOOLEAN DEFAULT 0,
        note VARCHAR(300),
        created_at VARCHAR(32),
        UNIQUE (article_id, version_no)
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_acv_article ON article_content_versions (article_id, version_no)",
    # ---- articles 新增列（UI-01 + 内容分级）：老库/副本用 ALTER 补齐，ORM 不做映射，
    #      因此任何还没跑 alembic 的副本都不会因为"ORM 期望新列"而整表查询失败。
    "ALTER TABLE articles ADD COLUMN source_host VARCHAR(160)",
    "ALTER TABLE articles ADD COLUMN content_grade VARCHAR(16)",
    "CREATE INDEX IF NOT EXISTS ix_articles_source_host ON articles (source_host)",
    "CREATE INDEX IF NOT EXISTS ix_articles_content_grade ON articles (content_grade)",
)

_SCHEMA_LOCK = threading.Lock()
_SCHEMA_DONE = {"ok": False}


def ensure_schema(session: Session | None = None) -> None:
    """幂等建表 / 补列。任何入口都可以无条件调用（第二次起只查内存标记）。"""
    if _SCHEMA_DONE["ok"]:
        return
    with _SCHEMA_LOCK:
        if _SCHEMA_DONE["ok"]:
            return

        def _run(conn) -> None:
            for stmt in DDL:
                try:
                    conn.exec_driver_sql(stmt)
                except Exception as exc:  # noqa: BLE001 —— ADD COLUMN 已存在时按方言报错
                    if "duplicate column" not in str(exc).lower():
                        raise

        if session is not None:
            _run(session.connection())
        else:
            from ..db import engine
            with engine.begin() as conn:
                _run(conn)
        _SCHEMA_DONE["ok"] = True


# ============================================================ 3. 小工具
def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime | None = None) -> str:
    return (dt or _now()).isoformat()


def host_of(url: str | None) -> str | None:
    """URL → registrable host（写 `articles.source_host`；**不是**研究领域）。"""
    host = (urlparse(url or "").hostname or "").strip().lower()
    if not host:
        return None
    try:
        from . import identity
        reg = identity.registrable_domain(host)
        return (reg or host)[:160]
    except Exception:  # noqa: BLE001
        return host[:160]


def _row_dict(row) -> dict:
    return dict(row._mapping) if hasattr(row, "_mapping") else dict(row)


def _meta(art: Article) -> dict:
    return dict(art.source_metadata or {}) if isinstance(art.source_metadata, dict) else {}


def _current_grade(art: Article) -> str:
    """读材料当前分级：优先新列 `content_grade`，退回 source_metadata，再退回推导。"""
    if is_template_only(art.clean_content):
        return GRADE_METADATA
    grade = None
    try:
        grade = art.__dict__.get("content_grade")
    except Exception:  # noqa: BLE001
        grade = None
    grade = grade or _meta(art).get("content_grade")
    if grade in GRADE_RANK:
        return grade
    chars = len(art.clean_content or "")
    return grade_of(extraction_status=art.extraction_status, chars=chars,
                    from_summary=chars > 0 and (art.extraction_status or "") != "ok",
                    has_title=bool(art.original_title))


# ============================================================ 4. 队列操作
def enqueue(session: Session, *, article_id: int, url: str | None, grade: str | None,
            source_id: str | None = None, priority: int = 100,
            reason: str | None = None) -> str:
    """把一条缺正文的材料放进补全队列（幂等）。

    返回 `inserted` / `exists` / `requeued` / `skipped`。

    ★ 公平性要点（AUD-COL-02）：已存在的行**绝不重置** `attempts` / `last_attempt_at`，
    否则每轮重新入库的旧条目会把"已经尝试过"的计数刷回 0，队列又退化成"永远从第 1 条开始"。
    DONE / DEAD 的行也不会被这批重复条目拽回 PENDING（无限重试的另一种形式）。
    """
    ensure_schema(session)
    if not article_id:
        return "skipped"
    row = session.execute(
        text("SELECT * FROM article_content_queue WHERE article_id=:aid"),
        {"aid": int(article_id)}).fetchone()
    ts = _iso()
    if row is not None:
        cur = _row_dict(row)
        if cur["state"] in ("DONE", "DEAD"):
            return "exists"
        if not is_fillable(grade):
            # 已经有全文了 → 不需要补；把它从队列里退役（保留行以便审计）
            session.execute(
                text("UPDATE article_content_queue SET state='DONE', grade_now=:g, "
                     "updated_at=:ts, lease_until=NULL WHERE id=:id"),
                {"g": grade, "ts": ts, "id": cur["id"]})
            return "exists"
        session.execute(
            text("UPDATE article_content_queue SET grade_now=:g, original_url=COALESCE(:u, "
                 "original_url), source_id=COALESCE(:sid, source_id), updated_at=:ts "
                 "WHERE id=:id"),
            {"g": grade, "u": url, "sid": source_id, "ts": ts, "id": cur["id"]})
        return "requeued"
    session.execute(
        text("INSERT INTO article_content_queue (article_id, original_url, source_id, "
             "grade_now, target_grade, state, priority, attempts, consecutive_failures, "
             "next_attempt_at, created_at, updated_at) VALUES (:aid, :u, :sid, :g, "
             "'FULLTEXT', 'PENDING', :pri, 0, 0, :ts, :ts, :ts)"),
        {"aid": int(article_id), "u": (url or "")[:1200] or None, "sid": source_id,
         "g": grade or GRADE_METADATA, "pri": int(priority), "ts": ts})
    if reason:
        log.debug("fulltext queue: %s enqueued (%s) — %s", article_id, grade, reason)
    return "inserted"


def recover_stale(session: Session, *, now: datetime | None = None) -> int:
    """收回租约过期的 INFLIGHT 行（崩溃恢复）。返回收回条数。"""
    ensure_schema(session)
    ts = _iso(now)
    res = session.execute(
        text("UPDATE article_content_queue SET state='RETRY', lease_until=NULL, updated_at=:ts "
             "WHERE state='INFLIGHT' AND (lease_until IS NULL OR lease_until < :ts)"),
        {"ts": ts})
    return int(res.rowcount or 0)


def claim_batch(session: Session, limit: int, *, now: datetime | None = None,
                lease_seconds: int = 900, article_ids: list[int] | None = None,
                source_id: str | None = None) -> list[dict]:
    """领取至多 `limit` 条待补全材料，**公平轮转**。

    排序键 `attempts ASC, last_attempt_at ASC, id ASC`：
      * `attempts` 最少者优先 → 一轮内每条只被领一次，预算=1 时下一次必然换下一条；
      * 同 attempts 时按"最久没被尝试过"优先（NULL 先）→ 新入队条目不会被老的重试行压死；
      * 最后按 id，保证同一轮内顺序**确定**（可复现，利于审计）。
    `article_ids` 用于"本批刚采到的那几条"优先，但它们仍然受上面的公平键约束。
    """
    ensure_schema(session)
    now = now or _now()
    ts = _iso(now)
    lease = _iso(now + timedelta(seconds=max(30, int(lease_seconds))))
    sql = ("SELECT * FROM article_content_queue WHERE state IN ('PENDING','RETRY') "
           "AND (next_attempt_at IS NULL OR next_attempt_at <= :ts)")
    params: dict[str, Any] = {"ts": ts, "lim": int(limit)}
    if article_ids:
        marks = ",".join(":a%d" % i for i in range(len(article_ids)))
        sql += " AND article_id IN (%s)" % marks
        params.update({"a%d" % i: int(a) for i, a in enumerate(article_ids)})
    elif source_id:
        sql += " AND source_id = :sid"
        params["sid"] = source_id
    sql += " ORDER BY attempts ASC, COALESCE(last_attempt_at,'') ASC, id ASC LIMIT :lim"
    rows = [_row_dict(r) for r in session.execute(text(sql), params).fetchall()]
    claimed: list[dict] = []
    for row in rows:
        upd = session.execute(
            text("UPDATE article_content_queue SET state='INFLIGHT', lease_until=:lease, "
                 "last_attempt_at=:ts, attempts=attempts+1, updated_at=:ts "
                 "WHERE id=:id AND state IN ('PENDING','RETRY')"),
            {"lease": lease, "ts": ts, "id": row["id"]})
        if int(upd.rowcount or 0) == 1:      # 乐观并发：被别的 worker 抢走就不算自己的
            row.update({"state": "INFLIGHT", "lease_until": lease,
                        "attempts": int(row["attempts"]) + 1})
            claimed.append(row)
    return claimed


def finish_attempt(session: Session, row_id: int, *, ok: bool, grade: str | None = None,
                   error_code: str | None = None, error: str | None = None,
                   max_attempts: int = 3, retry_delay_sec: int = 6 * 3600) -> str:
    """结算一次补全尝试。成功 → DONE；失败 → RETRY 或 DEAD（**无无限重试**）。"""
    ts = _iso()
    row = session.execute(text("SELECT * FROM article_content_queue WHERE id=:id"),
                          {"id": int(row_id)}).fetchone()
    if row is None:
        return "missing"
    cur = _row_dict(row)
    if ok:
        session.execute(
            text("UPDATE article_content_queue SET state='DONE', grade_now=:g, "
                 "last_error_code=NULL, last_error=NULL, lease_until=NULL, updated_at=:ts, "
                 "consecutive_failures=0 WHERE id=:id"),
            {"g": grade or GRADE_FULLTEXT, "ts": ts, "id": cur["id"]})
        return "DONE"
    fails = int(cur["consecutive_failures"] or 0) + 1
    attempts = int(cur["attempts"] or 0)
    if fails >= int(max_attempts) or attempts >= int(max_attempts):
        session.execute(
            text("UPDATE article_content_queue SET state='DEAD', lease_until=NULL, "
                 "consecutive_failures=:f, last_error_code=:c, last_error=:e, "
                 "updated_at=:ts WHERE id=:id"),
            {"f": fails, "c": (error_code or "FAILED")[:32], "e": (error or "")[:300],
             "ts": ts, "id": cur["id"]})
        return "DEAD"
    nxt = _iso(_now() + timedelta(seconds=max(60, int(retry_delay_sec))))
    session.execute(
        text("UPDATE article_content_queue SET state='RETRY', consecutive_failures=:f, "
             "last_error_code=:c, last_error=:e, next_attempt_at=:nxt, lease_until=NULL, "
             "updated_at=:ts WHERE id=:id"),
        {"f": fails, "c": (error_code or "FAILED")[:32], "e": (error or "")[:300],
         "nxt": nxt, "ts": ts, "id": cur["id"]})
    return "RETRY"


def queue_stats(session: Session) -> dict:
    ensure_schema(session)
    rows = session.execute(text(
        "SELECT state, COUNT(*) AS n FROM article_content_queue GROUP BY state")).fetchall()
    by_state = {r[0]: int(r[1]) for r in rows}
    total = sum(by_state.values())
    now = _iso()
    due = session.execute(
        text("SELECT COUNT(*) FROM article_content_queue WHERE state IN ('PENDING','RETRY') "
             "AND (next_attempt_at IS NULL OR next_attempt_at <= :ts)"), {"ts": now}).scalar()
    return {"total": total, "by_state": by_state, "due": int(due or 0),
            "done": by_state.get("DONE", 0), "dead": by_state.get("DEAD", 0)}


# ============================================================ 5. 正文版本化回填
def _reanchor_evidence(session: Session, article_id: int, new_text: str) -> dict:
    """正文变化后重定位证据引文（`evidence_discoveries.char_start/char_end`）。

    规则（可复核，不静默）：
      * raw_quote 在新正文里能唯一定位 → 重算偏移，保留 quote_verified 原值；
      * 定位不到 → `quote_verified=0` + `quote_match_kind='reanchor_failed'`（留痕，不删证据）；
      * 出现多次 → 取第一次出现，并标 `quote_match_kind='reanchor_ambiguous'`。
    """
    from ..evidence_version import reanchor_article
    return reanchor_article(session, article_id, new_text)


def apply_fulltext(session: Session, art: Article, *, content: str, raw_html: str | None,
                   grade: str, method: str, source: str = "backfill",
                   note: str | None = None, source_host: str | None = None) -> dict:
    """把新正文**版本化**回填到既有材料，返回 FTS 同步载荷（调用方在提交后同步）。

    不改：`published_at / updated_at / time_state / source_identity / pub_id / ch_id / ep_id`。
    改：`clean_content / raw_content / content_hash / extraction_status /`
        `source_metadata.content_*`（以及可选的 `articles.source_host`）。
    """
    ensure_schema(session)
    old_text = art.clean_content or ""
    grade_before = _current_grade(art)
    hash_before = art.content_hash
    new_hash = dedup.compute_hash(art.original_title or "", content or "")
    meta = _meta(art)
    published_snapshot = art.published_at.isoformat() if art.published_at else None
    time_state_snapshot = meta.get("time_state") or getattr(art, "time_state", None)
    prov_snapshot = {k: meta.get(k) for k in
                     ("registry_source_id", "provider", "provider_record_id", "adapter",
                      "observed_format", "endpoint_kind", "access_mode", "material_key",
                      "run_id") if meta.get(k) is not None}
    refs = _reanchor_evidence(session, art.article_id, content or "")
    version_no = int(session.execute(
        text("SELECT COALESCE(MAX(version_no),0)+1 FROM article_content_versions "
             "WHERE article_id=:aid"), {"aid": art.article_id}).scalar() or 1)

    session.execute(
        text("INSERT INTO article_content_versions (article_id, version_no, grade_before, "
             "grade_after, chars_before, chars_after, content_hash_before, "
             "content_hash_after, method, source, old_content, published_at_snapshot, "
             "time_state_snapshot, provenance_snapshot, refs_checked, refs_reanchored, "
             "refs_invalidated, offset_shift, fts_synced, note, created_at) VALUES "
             "(:aid, :vno, :gb, :ga, :cb, :ca, :hb, :ha, :m, :src, :old, :pub, :ts, :prov, "
             ":rc, :rr, :ri, :shift, 0, :note, :ts2)"),
        {"aid": art.article_id, "vno": version_no, "gb": grade_before, "ga": grade,
         "cb": len(old_text), "ca": len(content or ""), "hb": hash_before, "ha": new_hash,
         "m": method[:40], "src": source[:32], "old": old_text[:200000] or None,
         "pub": published_snapshot, "ts": time_state_snapshot,
         "prov": json.dumps(prov_snapshot, ensure_ascii=False),
         "rc": refs["refs_checked"], "rr": refs["refs_reanchored"],
         "ri": refs["refs_invalidated"],
         "shift": (0 if old_text and old_text in (content or "") else None),
         "note": (note or "")[:300], "ts2": _iso()})

    art.clean_content = (content or "")[:200000]
    if raw_html:
        art.raw_content = raw_html[:200000]
    art.content_hash = new_hash
    art.extraction_status = STATUS_OF_GRADE.get(grade, "partial")
    meta.update({"content_grade": grade, "content_grade_prev": grade_before,
                 "content_method": method, "content_version": version_no,
                 "content_chars": len(content or ""),
                 "fulltext_backfill": {"version": version_no, "method": method,
                                       "source": source, "at": _iso(),
                                       "refs_checked": refs["refs_checked"],
                                       "refs_reanchored": refs["refs_reanchored"],
                                       "refs_invalidated": refs["refs_invalidated"]},
                 "thin_content": grade != GRADE_FULLTEXT})
    art.source_metadata = meta
    session.execute(text("UPDATE articles SET content_grade=:g WHERE article_id=:aid"),
                    {"g": grade, "aid": art.article_id})
    if source_host:
        session.execute(text("UPDATE articles SET source_host=:h WHERE article_id=:aid"),
                        {"h": source_host[:160], "aid": art.article_id})
    session.flush()
    return {"article_id": art.article_id, "version_no": version_no,
            "grade_before": grade_before, "grade_after": grade,
            "chars_before": len(old_text), "chars_after": len(content or ""),
            "refs": refs, "method": method,
            "fts": (art.article_id, art.original_title or "", art.title_zh or "",
                    art.summary_zh or (meta.get("summary") or "")[:500],
                    art.clean_content or "")}


# ============================================================ 6. 一轮补全
@dataclass
class RoundStats:
    claimed: int = 0
    fetched: int = 0
    filled: int = 0
    improved_partial: int = 0
    failed: int = 0
    dead: int = 0
    retried: int = 0
    skipped: int = 0
    detail_calls: list[str] = field(default_factory=list)
    reasons: dict = field(default_factory=dict)
    recovered: int = 0
    fts_synced: int = 0

    def bump(self, code: str) -> None:
        self.reasons[code] = self.reasons.get(code, 0) + 1

    def as_dict(self) -> dict:
        return {"claimed": self.claimed, "fetched": self.fetched, "filled": self.filled,
                "improved_partial": self.improved_partial, "failed": self.failed,
                "dead": self.dead, "retried": self.retried, "skipped": self.skipped,
                "recovered": self.recovered, "detail_calls": list(self.detail_calls),
                "reasons": dict(self.reasons), "fts_synced": self.fts_synced}


def backfill_round(detail_fetcher, budget: int, *, limit: int | None = None,
                   rate_limit_sec: float = 0.0, max_attempts: int = 3,
                   retry_delay_sec: int = 6 * 3600,
                   article_ids: list[int] | None = None,
                   source_id: str | None = None) -> dict:
    """消费 `budget` 次详情请求，补全队列里的材料（**公平轮转**）。

    返回 `RoundStats.as_dict()`：claimed/fetched/filled/detail_calls/reasons/...
    `budget` 的语义由调用方（B 组统一预算）决定，本函数只**消费**，绝不自己加额度。
    """
    ensure_schema()
    stats = RoundStats()
    if detail_fetcher is None or int(budget) <= 0:
        return stats.as_dict()
    remaining = int(budget)
    limit = int(limit if limit is not None else remaining)
    fts_queue: list[tuple] = []
    last_by_host: dict[str, float] = {}
    with _write_lock(), session_scope() as session:
        stats.recovered = recover_stale(session)
        rows = claim_batch(session, min(limit, remaining), article_ids=article_ids,
                           source_id=source_id)
        stats.claimed = len(rows)
        for row in rows:
            if remaining <= 0:
                # 安全网：真正消耗预算的判定在领取前（claim_batch 已按 remaining 截断），
                # 走到这里说明预算在循环中途用尽 —— 这次领取不算"尝试"，退回队列不涨计数。
                finish_attempt(session, row["id"], ok=False, error_code="BUDGET_EXHAUSTED",
                               error="预算用尽，回队等待下一轮", max_attempts=99,
                               retry_delay_sec=0)
                session.execute(
                    text("UPDATE article_content_queue SET attempts=MAX(attempts-1,0) WHERE id=:id"),
                    {"id": row["id"]})
                stats.bump("budget_exhausted")
                continue
            art = session.get(Article, int(row["article_id"]))
            if art is None:
                finish_attempt(session, row["id"], ok=False, error_code="ARTICLE_MISSING",
                               error="材料行不存在")
                stats.bump("article_missing")
                stats.failed += 1
                continue
            url = row["original_url"] or art.original_url or ""
            if not url:
                finish_attempt(session, row["id"], ok=False, error_code="NO_URL",
                               error="无 URL，无法抓详情")
                stats.bump("no_url")
                stats.failed += 1
                continue
            if rate_limit_sec > 0:
                host = host_of(url) or ""
                gap = time.time() - last_by_host.get(host, 0.0)
                if gap < rate_limit_sec:
                    time.sleep(rate_limit_sec - gap)
            remaining -= 1
            stats.fetched += 1
            stats.detail_calls.append(url)
            # The HTTP client records its budget in the same SQLite database.
            # Publish the lease and release the write transaction before fetching.
            session.commit()
            fetch_error = None
            try:
                html = detail_fetcher(url)
            except Exception as exc:  # noqa: BLE001 —— 抓取失败只记账，不炸队列
                html = None
                fetch_error = "%s: %s" % (type(exc).__name__, str(exc)[:200])
            owned = session.execute(text(
                "UPDATE article_content_queue SET state='INFLIGHT' WHERE id=:id "
                "AND state='INFLIGHT' AND lease_until=:lease AND attempts=:attempts"),
                {"id": row["id"], "lease": row["lease_until"], "attempts": row["attempts"]})
            if owned.rowcount != 1:
                stats.bump("lease_lost")
                continue
            session.refresh(art)
            if fetch_error:
                state = finish_attempt(session, row["id"], ok=False,
                                       error_code="FETCH_ERROR", error=fetch_error,
                                       max_attempts=max_attempts,
                                       retry_delay_sec=retry_delay_sec)
                stats.bump("fetch_error")
                stats.failed += 1
                if state == "DEAD":
                    stats.dead += 1
                continue
            if not html:
                state = finish_attempt(session, row["id"], ok=False,
                                       error_code="FETCH_EMPTY", error="详情页为空/被拒",
                                       max_attempts=max_attempts,
                                       retry_delay_sec=retry_delay_sec)
                stats.bump("fetch_empty")
                stats.failed += 1
                if state == "DEAD":
                    stats.dead += 1
                continue
            ex = extract.from_webpage(url, html)
            chars = len(ex.content or "")
            grade = grade_of(extraction_status=ex.status, chars=chars,
                             has_title=bool(art.original_title))
            if ex.status == "skipped":
                finish_attempt(session, row["id"], ok=False, error_code="BLOCKED",
                               error=(ex.note or "访问限制，不绕过")[:300],
                               max_attempts=max_attempts, retry_delay_sec=retry_delay_sec)
                stats.bump("blocked")
                stats.failed += 1
                continue
            prev_grade = _current_grade(art)
            prev_chars = 0 if is_template_only(art.clean_content) else len(art.clean_content or "")
            worth = (grade == GRADE_FULLTEXT and prev_grade != GRADE_FULLTEXT) or \
                    (grade == GRADE_PARTIAL and prev_grade != GRADE_FULLTEXT
                     and chars > int(prev_chars * 1.1))
            if not worth:
                state = finish_attempt(session, row["id"], ok=False, error_code="NO_GAIN",
                                       error="新正文不比现有内容更完整(%s/%d字 → %s/%d字)"
                                             % (prev_grade, prev_chars, grade, chars),
                                       max_attempts=max_attempts,
                                       retry_delay_sec=retry_delay_sec)
                stats.bump("no_gain")
                stats.failed += 1
                if state == "DEAD":
                    stats.dead += 1
                continue
            res = apply_fulltext(session, art, content=ex.content or "", raw_html=html,
                                 grade=grade, method=ex.method or "webpage",
                                 source="backfill_queue", note=ex.note,
                                 source_host=host_of(url))
            fts_queue.append(res["fts"])
            finish_attempt(session, row["id"], ok=True, grade=grade)
            if grade == GRADE_FULLTEXT:
                stats.filled += 1
            else:
                stats.improved_partial += 1
    # FTS 在写事务提交之后同步（fts_sync 走原生连接，提前调用会与自己争锁）
    if fts_queue:
        try:
            from ..internal.schema import fts_sync
            for payload in fts_queue:
                fts_sync(*payload)
                stats.fts_synced += 1
        except Exception:  # noqa: BLE001
            log.warning("fulltext_backfill: FTS 同步失败（正文已回填）", exc_info=True)
    return stats.as_dict()


def _write_lock():
    """复用 `collector_runner.WRITE_LOCK`（与 ingest_bridge 同源，避免 SQLite 多写冲突）。"""
    from .ingest_bridge import _write_lock as _lock
    return _lock()


# ============================================================ 7. 入队工人（扫描已有材料）
def backfill_content_grades(session: Session, *, limit: int | None = None) -> dict:
    """给既有材料补 `articles.content_grade`（幂等；只写分级列，不动正文/时间/溯源）。

    为什么需要：`content_grade` 是 v0.6.2 新增列，历史行一律 NULL。分级是"要不要补全"的
    唯一判据，所以存量必须先折算一次，否则队列会把 500 字的真全文也当成缺正文。
    """
    ensure_schema(session)
    sql = ("SELECT article_id, extraction_status, LENGTH(COALESCE(clean_content,'')) AS chars, "
           "content_grade, original_title FROM articles WHERE COALESCE(processing_status,'') "
           "!= 'FILTERED' ")
    params: dict[str, Any] = {}
    if limit:
        sql += "LIMIT :lim"
        params["lim"] = int(limit)
    out = {"scanned": 0, "updated": 0, "by_grade": {}}
    for aid, est, chars, cgrade, title in session.execute(text(sql), params).fetchall():
        out["scanned"] += 1
        chars = int(chars or 0)
        grade = cgrade if cgrade in GRADE_RANK else grade_of(
            extraction_status=est, chars=chars,
            from_summary=(est or "") != "ok" and chars > 0, has_title=bool(title))
        out["by_grade"][grade] = out["by_grade"].get(grade, 0) + 1
        if cgrade != grade:
            session.execute(text("UPDATE articles SET content_grade=:g WHERE article_id=:a"),
                            {"g": grade, "a": int(aid)})
            out["updated"] += 1
    return out


def enqueue_missing(session: Session, *, limit: int = 500, source_id: str | None = None,
                    only_article_ids: list[int] | None = None,
                    write: bool = True, hosts: list[str] | None = None) -> dict:
    """扫描**既有**材料，把缺正文/仅摘要的放进队列（D4 修复脚本与巡检都用它）。

    判据是分级，不是"字符数>0"：`content_grade != FULLTEXT` 就值得补。
    扫描顺序：先空正文、再短正文、最后按 article_id —— 让"最需要补的"先入队。
    `write=False` 只统计不落队（`--dry-run` 用：试运行不得改变库的状态）。
    `hosts` 限定只在这些主机上补（修复演练常用：先修有一定成功率的站点）。
    """
    ensure_schema(session)
    sql = ("SELECT article_id, original_url, pub_id, ep_id, extraction_status, "
           "LENGTH(COALESCE(clean_content,'')) AS chars, content_grade, original_title "
           "FROM articles WHERE COALESCE(processing_status,'') != 'FILTERED' "
           "AND (content_grade IS NULL OR content_grade != 'FULLTEXT') "
           "AND (COALESCE(LENGTH(clean_content),0) < :minchars "
           "     OR COALESCE(extraction_status,'') != 'ok') ")
    params: dict[str, Any] = {"lim": int(limit), "minchars": FULLTEXT_MIN_CHARS}
    if hosts:
        conds = []
        for i, h in enumerate(hosts):
            key = "h%d" % i
            params[key] = "%s%s%s" % ("%://", h.strip().lower(), "%")
            conds.append("LOWER(original_url) LIKE :%s" % key)
        sql += " AND (%s) " % " OR ".join(conds)
    if only_article_ids:
        marks = ",".join(":a%d" % i for i in range(len(only_article_ids)))
        sql += " AND article_id IN (%s) " % marks
        params.update({"a%d" % i: int(a) for i, a in enumerate(only_article_ids)})
    sql += (" ORDER BY (COALESCE(LENGTH(clean_content),0)=0) DESC, "
            "COALESCE(LENGTH(clean_content),0) ASC, article_id ASC LIMIT :lim")
    out = {"scanned": 0, "inserted": 0, "exists": 0, "skipped": 0, "requeued": 0,
           "by_grade": {}, "sample": []}
    for r in session.execute(text(sql), params).fetchall():
        aid, url, pub_id, ep_id, est, chars, cgrade, title = tuple(r)
        grade = cgrade or grade_of(extraction_status=est, chars=int(chars or 0),
                                   from_summary=(est or "") != "ok" and int(chars or 0) > 0,
                                   has_title=bool(title))
        out["scanned"] += 1
        out["by_grade"][grade] = out["by_grade"].get(grade, 0) + 1
        if not is_fillable(grade):
            out["skipped"] += 1
            continue
        if len(out["sample"]) < 50:
            out["sample"].append({"article_id": int(aid), "grade": grade,
                                  "url": url, "chars": int(chars or 0)})
        if not write:
            out["inserted"] += 1
            continue
        status = enqueue(session, article_id=int(aid), url=url, grade=grade,
                         source_id=source_id or (ep_id or pub_id))
        if status in out:
            out[status] += 1
        else:
            out["skipped"] += 1
    return out


def version_history(session: Session, article_id: int) -> list[dict]:
    ensure_schema(session)
    rows = session.execute(
        text("SELECT version_no, grade_before, grade_after, chars_before, chars_after, "
             "method, source, refs_checked, refs_reanchored, refs_invalidated, created_at "
             "FROM article_content_versions WHERE article_id=:aid ORDER BY version_no"),
        {"aid": int(article_id)}).fetchall()
    return [_row_dict(r) for r in rows]
