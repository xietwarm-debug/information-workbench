"""
events/source_identity.py —— 证据独立性：识别"同一原始材料"（任务书 4.5）

问题：不同站点/数据库/论文索引平台指向**同一份原始研究**时，不能算多个独立证据。
典型同源情形：
  · DOI 相同 / arXiv ID 相同
  · 同一篇通讯社稿件被多家转载（标题高度一致 + 正文首段几乎一致）
  · 同一数据集在 Zenodo 与 DataCite 双登记
  · 同一公告在不同语言站点镜像

做法：给每篇文章算一个 `source_identity`（分组键）与 `source_identity_kind`：
  DOI / ARXIV / URL / PRESS_RELEASE / TITLE_FINGERPRINT
同一 identity 组内的文章视为**同一原始材料**，在事件里只算 1 个独立来源。
"""
from __future__ import annotations

import hashlib
import re

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..models import Article

_DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.I)
_ARXIV_RE = re.compile(r"\b(?:arxiv[:/\s]*)(\d{4}\.\d{4,5})(?:v\d+)?\b", re.I)
_ISSN_RE = re.compile(r"\b(\d{4}-\d{3}[\dXx])\b")
_PRESS_HINTS = re.compile(
    r"(press release|news release|for immediate release|media release|新闻稿|通稿|"
    r"embargoed until|all rights reserved)", re.I)


def _norm_title(t: str | None) -> str:
    s = (t or "").lower()
    s = re.sub(r"[\s\u3000]+", " ", s)
    s = re.sub(r"[^a-z0-9\u4e00-\u9fff ]+", "", s)
    return s.strip()


def _fingerprint(title: str | None, lead: str | None) -> str:
    """标题 + 正文首段的 shingle 指纹（识别"逐字转载"）"""
    base = _norm_title(title)[:120] + "|" + re.sub(r"\s+", " ", (lead or "")[:400]).lower()
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:24]


def compute_identity(*, article_id: int, url: str | None, title: str | None,
                     body: str | None, canonical_url: str | None = None,
                     meta: dict | None = None) -> tuple[str, str]:
    """返回 (identity, kind)"""
    text = " ".join([(url or ""), (canonical_url or ""), (title or ""),
                     (body or "")[:3000]])
    m = _DOI_RE.search(text)
    if m:
        return "DOI:" + m.group(1).lower().rstrip("."), "DOI"
    m = _ARXIV_RE.search(text)
    if m:
        return "ARXIV:" + m.group(1), "ARXIV"
    if meta:
        doi = (meta.get("doi") or "").strip().lower()
        if doi.startswith("10."):
            return "DOI:" + doi, "DOI"
        aid = (meta.get("arxiv_id") or "").strip()
        if aid:
            return "ARXIV:" + aid, "ARXIV"
    host = ""
    path = ""
    for u in (canonical_url, url):
        if not u:
            continue
        mm = re.match(r"https?://([^/]+)(/.*)?$", u)
        if mm:
            host = mm.group(1).lower().replace("www.", "")
            path = (mm.group(2) or "/").rstrip("/")
            break
    lead = (body or "")[:400]
    if _PRESS_HINTS.search(lead) or _PRESS_HINTS.search((body or "")[:1500]):
        # 新闻稿：同标题 + 同首段 → 同一原始材料（不论挂在哪个站点）
        if host.startswith("prnewswire") or host.startswith("businesswire") or \
                host.startswith("globenewswire") or "news" in host:
            return "PRESS:" + _fingerprint(title, lead), "PRESS_RELEASE"
    if host and path and path not in ("/", ""):
        # 完整路径哈希：不同数据集页面/不同文章页面必须是不同原始材料
        return "URL:%s:%s" % (host, hashlib.sha1(path.encode("utf-8")).hexdigest()[:16]), "URL"
    if title:
        return "TITLE:" + _fingerprint(title, lead), "TITLE_FINGERPRINT"
    return "UNKNOWN:%d" % article_id, "UNKNOWN"


def assign_identity(article_id: int) -> dict:
    """计算并写回一篇文章的 source_identity（幂等，已有则跳过）"""
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "error": "NOT_FOUND"}
        if a.source_identity:
            return {"ok": True, "skipped": True, "identity": a.source_identity,
                    "kind": a.source_identity_kind}
        ident, kind = compute_identity(
            article_id=article_id, url=a.original_url, title=a.original_title,
            body=a.clean_content, canonical_url=a.canonical_url,
            meta=(a.source_metadata if isinstance(a.source_metadata, dict) else None))
        a.source_identity = ident
        a.source_identity_kind = kind
        return {"ok": True, "identity": ident, "kind": kind}


def backfill(limit: int = 0) -> dict:
    """给历史文章补 source_identity"""
    con = raw_connect()
    try:
        sql = ("SELECT article_id FROM articles WHERE COALESCE(source_identity,'')=''")
        if limit:
            sql += " LIMIT %d" % int(limit)
        ids = [r[0] for r in con.execute(sql).fetchall()]
    finally:
        con.close()
    done = 0
    for aid in ids:
        try:
            if assign_identity(aid).get("ok"):
                done += 1
        except Exception:  # noqa: BLE001
            continue
    return {"pending": len(ids), "assigned": done}


def group_of(article_id: int) -> str:
    con = raw_connect()
    try:
        r = con.execute("SELECT COALESCE(source_identity,'') FROM articles WHERE article_id=?",
                        (article_id,)).fetchone()
        return (r[0] if r else "") or ("AID:%d" % article_id)
    finally:
        con.close()


def independence_stats(event_id: str | None = None) -> dict:
    """统计某事件（或全库）的"文章数 vs 独立原始材料数 vs 独立发布机构数"""
    con = raw_connect()
    try:
        where = "WHERE ea.event_id = ?" if event_id else ""
        params = (event_id,) if event_id else ()
        rows = con.execute("""
            SELECT ea.event_id,
                   COUNT(*) AS articles,
                   COUNT(DISTINCT COALESCE(a.source_identity, 'AID:'||a.article_id)) AS identities,
                   COUNT(DISTINCT COALESCE(a.pub_id,'')) AS publishers
            FROM event_articles ea JOIN articles a ON a.article_id = ea.article_id
            %s GROUP BY ea.event_id""" % where, params).fetchall()
        if event_id:
            r = rows[0] if rows else None
            return dict(r) if r else {"articles": 0, "identities": 0, "publishers": 0}
        return {"events": [dict(r) for r in rows]}
    finally:
        con.close()
