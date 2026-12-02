"""
research/ingest.py —— 把搜索结果导入既有文章库（任务书 §13/§15 & v0.4.2 §7.8）

硬性要求：
  · 不新建平行信息库：所有材料进 `articles` 表，并标注 `discovery_method` 等溯源字段；
  · 复用现有去重/语言识别/正文提取能力；
  · **不因为搜索目标是某个事件就强行归入该事件** —— 归属由聚类判定决定；
  · **发布时间未知 (`pub is None`) 时必须标为 `UNKNOWN_DATE` + `published_precision="UNKNOWN"`，
    绝不标成 `BACKFILL` 或用采集时间冒充发布时间**。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import re
from urllib.parse import urlparse

from ..db import raw_connect, session_scope
from ..models import Article
from ..quality import time_model
from . import date_extractor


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


def _parse_dt_naive(val: str | datetime | None) -> tuple[datetime | None, str]:
    if val is None:
        return None, "UNKNOWN"
    if isinstance(val, datetime):
        dt = val.astimezone(timezone.utc).replace(tzinfo=None) if val.tzinfo else val
        prec = "EXACT" if (dt.hour or dt.minute or dt.second) else "DAY"
        return dt, prec
    dt, prec = date_extractor._parse_flexible_date(val)
    return dt, prec


def ingest_result(
    *,
    url: str,
    title: str | None,
    text: str | None,
    publisher: str | None,
    published_at: str | datetime | None,
    task_id: str | None,
    query_id: str | None,
    provider: str | None,
    reason: str,
    target_event_id: str | None,
    gap_id: str | None,
    method: str = "EVENT_SEARCH",
    source_identity: str | None = None,
    identity_kind: str | None = None,
    search_result_id: str | None = None,
    published_at_source: str | None = None,
    published_precision: str | None = None,
    published_at_note: str | None = None,
    updated_at: str | datetime | None = None,
    html: str | None = None,
    hit_date_confidence: str | None = None,
    hit_extra: dict | None = None,
    http_last_modified: str | None = None,
) -> dict:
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
    chash = hashlib.sha1((title or "").encode("utf-8") if title else body[:400].encode("utf-8")
                         ).hexdigest()
    now = datetime.now(timezone.utc).replace(tzinfo=None)

    pub, parsed_prec = _parse_dt_naive(published_at)
    upd, _ = _parse_dt_naive(updated_at)

    # 若调用方尚未执行多级发布时间抽取，但提供了 HTML / hit 元数据 / HTTP Last-Modified，则在此统一抽取
    if pub is None and (html or hit_extra or http_last_modified or (published_at and hit_date_confidence)):
        dt_res = date_extractor.extract_publication_date(
            html=html or "",
            url=canon or url,
            text=body,
            hit_published_at=(str(published_at) if published_at else None),
            hit_date_confidence=hit_date_confidence,
            hit_extra=hit_extra,
            http_last_modified=http_last_modified,
            now=now,
        )
        pub = dt_res["published_at"]
        if upd is None:
            upd = dt_res["updated_at"]
        published_at_source = published_at_source or dt_res["source"]
        published_precision = published_precision or dt_res["precision"]
        published_at_note = published_at_note if published_at_note is not None else dt_res["note"]

    if pub is None:
        t_state = "UNKNOWN_DATE"
        t_reason = "来源未提供可解析的发布时间"
        pub_prec = "UNKNOWN"
        pub_src = published_at_source or "UNKNOWN"
    else:
        t_state, t_reason = time_model.compute_time_state(
            published_at=pub, updated_at=upd, collected_at=now, ingested_at=now,
            now=now.replace(tzinfo=timezone.utc),
        )
        pub_prec = published_precision or (parsed_prec if parsed_prec != "UNKNOWN" else "DAY")
        pub_src = published_at_source or "EXTRACTED"

    if not source_identity:
        try:
            from ..events import source_identity as si
            source_identity, identity_kind = si.compute_identity(
                article_id=0, url=url, title=title, body=body, canonical_url=canon,
            )
        except Exception:  # noqa: BLE001
            pass

    with session_scope() as s:
        a = Article(
            pub_id=None, ch_id=None, ep_id=None,
            original_url=url[:1200], canonical_url=canon[:1200],
            original_title=(title or "")[:800] or canon[:200],
            original_language=lang, lang_method="heuristic", lang_confidence=lang_conf,
            published_at=pub, updated_at=upd, discovered_at=now, collected_at=now,
            raw_content=None, clean_content=body[:200000], content_hash=chash,
            content_type="web", source_tier="L2", primary_domain=None,
            extraction_status="ok", processing_status="NEW",
            time_state=t_state, time_state_reason=t_reason[:300],
            domain_method="pending", ai_level=0,
            discovery_method=method, search_task_id=task_id, search_query_id=query_id,
            search_provider=provider, acquisition_reason=(reason or "")[:300],
            target_event_id=target_event_id, evidence_gap_id=gap_id,
            search_discovered_at=now,
            search_result_id=search_result_id,
            published_at_source=pub_src[:24],
            published_precision=pub_prec[:16],
            published_at_note=(published_at_note or "")[:200] or None,
            acquisition_pipeline_state="INGESTED",
            source_identity=source_identity, source_identity_kind=identity_kind,
            source_metadata={"search_domain": dom, "search_publisher": publisher},
        )
        s.add(a)
        s.flush()
        new_id = a.article_id
    try:
        from ..search import fts_service
        fts_service.sync_article(new_id)
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True, "article_id": new_id, "language": lang, "chars": len(body),
            "canonical_url": canon, "time_state": t_state,
            "published_at": pub.isoformat() if pub else None,
            "published_precision": pub_prec, "published_source": pub_src}


def ingest_hit(
    hit,
    *,
    page: dict | None = None,
    publisher: str | None = None,
    task_id: str | None = None,
    query_id: str | None = None,
    target_event_id: str | None = None,
    gap_id: str | None = None,
    reason: str = "",
    method: str = "EVENT_SEARCH",
) -> dict:
    """兼容 SearchHit 对象或结果字典的一站式导入入口（自动走 date_extractor + source_identity）。"""
    get_v = (lambda k, d=None: hit.get(k, d)) if isinstance(hit, dict) else (lambda k, d=None: getattr(hit, k, d))
    raw_url = (page or {}).get("final_url") or get_v("url") or ""
    title = get_v("title") or (page or {}).get("title")
    text = (page or {}).get("text") if page is not None else get_v("text")
    html = (page or {}).get("html") or get_v("html") or ""
    last_mod = (page or {}).get("last_modified") or get_v("last_modified")
    dt_info = date_extractor.extract_publication_date(
        html=html,
        url=raw_url,
        text=text or "",
        hit_published_at=get_v("published_at"),
        hit_date_confidence=get_v("date_confidence"),
        hit_extra=get_v("extra"),
        http_last_modified=last_mod,
    )
    return ingest_result(
        url=raw_url,
        title=title,
        text=text,
        publisher=publisher,
        published_at=dt_info["published_at"],
        updated_at=dt_info["updated_at"],
        published_at_source=dt_info["source"],
        published_precision=dt_info["precision"],
        published_at_note=dt_info["note"],
        task_id=task_id or get_v("task_id"),
        query_id=query_id or get_v("query_id"),
        provider=get_v("provider"),
        reason=reason or ("主动研究命中：%s" % (get_v("query") or ""))[:200],
        target_event_id=target_event_id,
        gap_id=gap_id or get_v("gap_id"),
        method=method,
        search_result_id=get_v("result_id"),
    )


def link_to_event(event_id: str, article_id: int, *, relation: str = "EVIDENCE",
                  confidence: float = 0.6, reason: str = "", contribution: str | None = None,
                  is_manual: bool = True) -> dict:
    """把新材料挂到事件（由证据判断通过后才调用），并同步四维事件计数。"""
    from sqlalchemy import select
    from ..event_models import EventArticle, EventHistory
    from ..events import cluster as ev_cluster
    from ..events import source_identity as si

    with session_scope() as s:
        dup = s.execute(select(EventArticle).where(
            EventArticle.event_id == event_id,
            EventArticle.article_id == article_id)).scalars().first()
        if dup:
            si.compute_event_counts(event_id, persist=True)
            return {"ok": True, "already": True}
        from ..material_evidence import classify_material
        if relation == "PRIMARY" and not classify_material(s.get(Article, article_id))["is_primary"]:
            relation = "EVIDENCE"
        s.add(EventArticle(event_id=event_id, article_id=article_id, relation_type=relation,
                           match_confidence=confidence, match_reason=(reason or "")[:400],
                           contribution_type=contribution or "NEW_FACT",
                           is_manual=is_manual, added_at=datetime.now(timezone.utc).replace(tzinfo=None)))
        s.add(EventHistory(event_id=event_id, field="research_link", old_value=None,
                           new_value=str(article_id),
                           reason=("主动研究补证：%s" % reason)[:280], actor="system"))
    ev_cluster.recompute_event_stats(event_id)
    si.compute_event_counts(event_id, persist=True)
    return {"ok": True}
