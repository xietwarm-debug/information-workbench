"""
app/search/fts_service.py —— 中文全文检索索引维护（v0.4 修复 v0.3 的 FTS 缺陷）

v0.3 的问题：`articles_fts.title_zh` 与 `summary` 列**全空**（1 793 行里 0 行有中文标题），
而 `articles` 表里有 668 篇已经生成了中文标题/摘要。结果：
  · 中文关键词搜不到任何内容；
  · 事件聚类的 FTS 召回只能用原文标题兜底。

本模块提供三种同步机制（互为兜底）：
  1. **数据库触发器**（迁移 0007）：INSERT/UPDATE/DELETE 自动维护 FTS，覆盖所有写入路径；
  2. **应用层显式同步** `sync_article()`：在 L2 分析写回中文标题/摘要后调用，覆盖触发器覆盖不到的历史路径；
  3. **批量重建** `rebuild()` / `sync_pending()`：修复历史数据，并可被定期任务调用。

同时提供 `search()` 用于**验证实际中文检索效果**（不只是检查表存在）。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone

from ..db import raw_connect


def _row(article_id: int) -> tuple | None:
    con = raw_connect()
    try:
        return con.execute(
            "SELECT article_id, COALESCE(original_title,''), COALESCE(title_zh,''), "
            "COALESCE(summary_zh,''), COALESCE(clean_content,'') FROM articles "
            "WHERE article_id = ?", (article_id,)).fetchone()
    finally:
        con.close()


def sync_article(article_id: int) -> bool:
    """把一篇文章的中文标题/摘要/正文同步进 FTS（幂等）"""
    r = _row(article_id)
    if r is None:
        return False
    con = raw_connect()
    try:
        con.execute("DELETE FROM articles_fts WHERE article_id = ?", (article_id,))
        con.execute(
            "INSERT INTO articles_fts(article_id, title, title_zh, summary, content) "
            "VALUES(?,?,?,?,?)",
            (article_id, r[1], r[2], r[3], (r[4] or "")[:20000]))
        con.commit()
        return True
    finally:
        con.close()


def sync_pending(limit: int = 500) -> dict:
    """补齐"FTS 里缺行或 title_zh/summary 与主表不一致"的文章"""
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT a.article_id FROM articles a
            LEFT JOIN articles_fts f ON f.article_id = a.article_id
            WHERE f.article_id IS NULL
               OR COALESCE(f.title_zh,'') <> COALESCE(a.title_zh,'')
               OR COALESCE(f.summary,'')  <> COALESCE(a.summary_zh,'')
            LIMIT ?""", (int(limit),)).fetchall()
    finally:
        con.close()
    done = 0
    for (aid,) in rows:
        if sync_article(aid):
            done += 1
    return {"scanned": len(rows), "synced": done}


def rebuild(*, batch: int = 500) -> dict:
    """全量重建 FTS（可重复执行）"""
    con = raw_connect()
    try:
        total = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        con.execute("DELETE FROM articles_fts")
        con.commit()
        rows = con.execute(
            "SELECT article_id, COALESCE(original_title,''), COALESCE(title_zh,''), "
            "COALESCE(summary_zh,''), COALESCE(clean_content,'') FROM articles").fetchall()
        for aid, t, tz, sm, ct in rows:
            con.execute(
                "INSERT INTO articles_fts(article_id, title, title_zh, summary, content) "
                "VALUES(?,?,?,?,?)", (aid, t, tz, sm, (ct or "")[:20000]))
        con.commit()
        with_zh = con.execute(
            "SELECT COUNT(*) FROM articles_fts WHERE length(COALESCE(title_zh,''))>0"
        ).fetchone()[0]
        return {"articles": total, "indexed": len(rows), "with_title_zh": with_zh}
    finally:
        con.close()


def _tokens(q: str) -> tuple[list[str], list[str]]:
    """拆成 (可用于 FTS 的 ≥3 字词) 与 (过短、只能用 LIKE 的词)"""
    q = (q or "").strip()
    long_tokens: list[str] = []
    short_tokens: list[str] = []
    for w in re.findall(r"[A-Za-z0-9][A-Za-z0-9\-.]*", q):
        (long_tokens if len(w) >= 3 else short_tokens).append(w)
    for run in re.findall(r"[\u4e00-\u9fff]+", q):
        if len(run) >= 3:
            long_tokens.append(run)
        elif run:
            short_tokens.append(run)
    return long_tokens, short_tokens


def _fts_query(q: str) -> str:
    """FTS5 查询串：trigram 分词器要求词长 ≥3，短词交给 LIKE 兜底"""
    longs, _shorts = _tokens(q)
    if not longs:
        return ""
    return " AND ".join('"%s"' % w.replace('"', " ") for w in longs[:8])


def search(query: str, limit: int = 20) -> dict:
    """实际执行检索：FTS5(≥3 字词) ∪ LIKE(短词/无结果兜底)

    这样中文 2 字词（"欧盟"）与英文缩写（"AI"）也能命中 —— v0.3 的 FTS 做不到。
    """
    q = (query or "").strip()
    if not q:
        return {"query": query, "fts_query": "", "hits": [], "count": 0, "mode": "EMPTY"}
    fts_q = _fts_query(q)
    con = raw_connect()
    try:
        hits: dict[int, dict] = {}
        mode = []
        if fts_q:
            try:
                rows = con.execute(
                    "SELECT article_id, title, title_zh, summary, "
                    "snippet(articles_fts, 3, '[', ']', '…', 12) AS snip, rank "
                    "FROM articles_fts WHERE articles_fts MATCH ? ORDER BY rank LIMIT ?",
                    (fts_q, int(limit))).fetchall()
                for r in rows:
                    hits[r[0]] = dict(r)
                mode.append("FTS")
            except Exception as e:  # noqa: BLE001
                mode.append("FTS_ERROR:%s" % str(e)[:60])
        # 短词或 FTS 无结果 → LIKE 兜底（中文短语、缩写、型号）
        _longs, shorts = _tokens(q)
        need_like = (not hits) or bool(shorts)
        if need_like and len(hits) < limit:
            pat = "%%%s%%" % q
            rows = con.execute(
                "SELECT article_id, title, title_zh, summary, '' AS snip, 0 AS rank "
                "FROM articles_fts WHERE title_zh LIKE ? OR title LIKE ? OR summary LIKE ? "
                "OR content LIKE ? LIMIT ?", (pat, pat, pat, pat, int(limit))).fetchall()
            for r in rows:
                if r[0] not in hits:
                    hits[r[0]] = dict(r)
            mode.append("LIKE")
        out = list(hits.values())[:int(limit)]
        return {"query": query, "fts_query": fts_q, "mode": "+".join(mode) or "NONE",
                "hits": out, "count": len(out)}
    finally:
        con.close()


def stats() -> dict:
    con = raw_connect()
    try:
        total = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        fts = con.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0]
        with_zh = con.execute(
            "SELECT COUNT(*) FROM articles_fts WHERE length(COALESCE(title_zh,''))>0"
        ).fetchone()[0]
        zh_articles = con.execute(
            "SELECT COUNT(*) FROM articles WHERE length(COALESCE(title_zh,''))>0"
        ).fetchone()[0]
        return {"articles": total, "fts_rows": fts, "fts_with_title_zh": with_zh,
                "articles_with_title_zh": zh_articles,
                "coverage": round(fts / total, 3) if total else 0.0,
                "zh_coverage": round(with_zh / zh_articles, 3) if zh_articles else 0.0,
                "checked_at": datetime.now(timezone.utc).isoformat()}
    finally:
        con.close()
