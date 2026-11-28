"""
research/ingest.py —— 把搜索结果导入既有文章库（任务书 §13/§15）

硬性要求：
  · 不新建平行信息库：所有材料进 `articles` 表，并标注 `discovery_method` 等溯源字段；
  · 复用现有去重/语言识别/正文提取能力；
  · **不因为搜索目标是某个事件就强行归入该事件** —— 归属由聚类判定决定。

导入只做"入库 + 溯源 + 基础清洗"，不在这里跑模型，避免"每搜到一条就全文 AI 分析"。
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse

from ..db import raw_connect, session_scope
from ..models import Article


def canonicalize(url: str) -> str:
    """规范化 URL：去 tracking 参数、去片段、统一大小写域名"""
    try:
        p = urlparse(url)
        host = p.netloc.lower()
        path = re.sub(r"/+$", "", p.path or "/")
        q = [x for x in (p.query or "").split("&")
             if x and not x.lower().startswith(("utm_", "gclid", "fbclid", "ref=", "spm="))]
        scheme = "https" if p.scheme in ("http", "https") else p.scheme
        return "%s://%s%s%s" % (scheme, host, path, ("?" + "&".join(q)) if q else "")
    except Exception:  # noqa: BLE001
        return url


def existing_article(url: str) -> int | None:
    canon = canonicalize(url)
    con = raw_connect()
    try:
        r = con.execute(
            "SELECT article_id FROM articles WHERE canonical_url = ? OR original_url = ? "
            "OR canonical_url = ? LIMIT 1", (canon, url, url)).fetchone()
        return r[0] if r else None
    finally:
        con.close()


def _backfill_provenance(aid: int, *, task_id: str | None, query_id: str | None,
                         provider: str | None, result_id: str | None) -> None:
    """已有文章缺溯源时补写（只填空值，不覆盖、不编造）"""
    try:
        with session_scope() as s:
            a = s.get(Article, aid)
            if a is None:
                return
            if not a.search_task_id and task_id:
                a.search_task_id = task_id
            if not a.search_query_id and query_id:
                a.search_query_id = query_id
            if not a.search_provider and provider:
                a.search_provider = provider
            if not getattr(a, "search_result_id", None) and result_id:
                a.search_result_id = result_id
    except Exception:  # noqa: BLE001
        pass


def detect_language(text: str) -> tuple[str, float]:
    """极简语言识别（复用项目的 stopwords 思路，够用于分流）"""
    t = (text or "")[:1200]
    if not t.strip():
        return "UNKNOWN", 0.0
    zh = len(re.findall(r"[\u4e00-\u9fff]", t))
    ja = len(re.findall(r"[\u3040-\u30ff]", t))
    cyr = len(re.findall(r"[\u0400-\u04ff]", t))
    if zh > 20 and zh > ja:
        return "zh", min(1.0, zh / max(1, len(t)) * 6)
    if ja > 10:
        return "ja", 0.8
    if cyr > 20:
        return "ru", 0.8
    en_words = len(re.findall(r"\b(the|and|of|to|in|for|is|are|with)\b", t, re.I))
    return ("en", min(1.0, en_words / 12.0)) if en_words >= 3 else ("UNKNOWN", 0.3)


def ingest_result(*, url: str, title: str | None, text: str | None, publisher: str | None,
                  published_at: str | None, task_id: str | None, query_id: str | None,
                  provider: str | None, reason: str, target_event_id: str | None,
                  gap_id: str | None, method: str = "EVENT_SEARCH",
                  source_identity: str | None = None,
                  identity_kind: str | None = None,
                  search_result_id: str | None = None,
                  published_at_source: str | None = None,
                  published_at_note: str | None = None) -> dict:
    """把一条搜索材料写入 articles（幂等：同 canonical_url 只入一次）"""
    canon = canonicalize(url)
    aid = existing_article(url)
    if aid:
        _backfill_provenance(aid, task_id=task_id, query_id=query_id,
                             provider=provider, result_id=search_result_id)
        return {"ok": True, "duplicate": True, "article_id": aid}
    body = (text or "").strip()
    if len(body) < 200:
        return {"ok": False, "error": "BODY_TOO_SHORT", "chars": len(body)}
    lang, lang_conf = detect_language(body)
    dom = urlparse(canon).netloc.lower()
    chash = hashlib.sha1((title or "") .encode("utf-8") if title else body[:400].encode("utf-8")
                         ).hexdigest()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    pub = None
    if published_at:
        try:
            pub = datetime.fromisoformat(str(published_at)[:19].replace("/", "-"))
        except Exception:  # noqa: BLE001
            pub = None
    with session_scope() as s:
        a = Article(
            pub_id=None, ch_id=None, ep_id=None,
            original_url=url[:1200], canonical_url=canon[:1200],
            original_title=(title or "")[:800] or canon[:200],
            original_language=lang, lang_method="heuristic", lang_confidence=lang_conf,
            published_at=pub, discovered_at=now, collected_at=now,
            raw_content=None, clean_content=body[:200000], content_hash=chash,
            content_type="web", source_tier="L2", primary_domain=None,
            extraction_status="ok", processing_status="NEW",
            time_state=("NEW" if pub and (now - pub).days <= 3 else "BACKFILL"),
            domain_method="pending", ai_level=0,
            discovery_method=method, search_task_id=task_id, search_query_id=query_id,
            search_provider=provider, acquisition_reason=reason[:300],
            target_event_id=target_event_id, evidence_gap_id=gap_id,
            search_discovered_at=now,
            search_result_id=search_result_id,
            published_at_source=published_at_source,
            published_at_note=published_at_note,
            acquisition_pipeline_state="INGESTED",
            source_identity=source_identity, source_identity_kind=identity_kind,
            source_metadata={"search_domain": dom, "search_publisher": publisher},
        )
        s.add(a)
        s.flush()
        new_id = a.article_id
    # FTS 同步（触发器已覆盖，这里再显式做一次保证一致）
    try:
        from ..search import fts_service
        fts_service.sync_article(new_id)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "article_id": new_id, "language": lang, "chars": len(body),
            "canonical_url": canon}


def link_to_event(event_id: str, article_id: int, *, relation: str = "EVIDENCE",
                  confidence: float = 0.6, reason: str = "", contribution: str | None = None,
                  is_manual: bool = True) -> dict:
    """把新材料挂到事件（由证据判断通过后才调用）"""
    from ..event_models import EventArticle, EventHistory
    from ..events import cluster as ev_cluster
    with session_scope() as s:
        from sqlalchemy import select
        dup = s.execute(select(EventArticle).where(
            EventArticle.event_id == event_id,
            EventArticle.article_id == article_id)).scalars().first()
        if dup:
            return {"ok": True, "already": True}
        s.add(EventArticle(event_id=event_id, article_id=article_id, relation_type=relation,
                           match_confidence=confidence, match_reason=(reason or "")[:400],
                           contribution_type=contribution or "NEW_FACT",
                           is_manual=is_manual, added_at=datetime.now(timezone.utc)))
        s.add(EventHistory(event_id=event_id, field="research_link", old_value=None,
                           new_value=str(article_id),
                           reason=("主动研究补证：%s" % reason)[:280], actor="system"))
    ev_cluster.recompute_event_stats(event_id)
    return {"ok": True}
