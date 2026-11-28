"""
events/dossier.py —— 事件档案装配（§11 八个部分）与 AI 摘要

要点：
  · 已确认事实必须能跳转到原文（每条 claim 带 support_article_ids）；
  · "最新变化"只显示相对上一版真正新增的内容（实质进展 update），转载不算；
  · 时间线区分"发生时间/首次公开/报道时间/系统采集/未来计划"；
  · 影响分析严格区分 actual / potential / 无证据；
  · 有冲突就保留双方，不强行统一。
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone

from sqlalchemy import select

from ..db import session_scope
from ..event_models import (Event, EventArticle, EventClaim, EventEntity, EventRelation,
                            EventUpdate, Entity, UserEventState)
from ..models import Article, Publisher
from . import judge

CLAIM_STATUS_LABEL = {
    "DIRECTLY_SUPPORTED": "原始材料直接支持",
    "CORROBORATED": "获得独立来源佐证",
    "SOURCE_CLAIM": "仅有单一来源陈述",
    "DISPUTED": "存在明确争议",
    "INSUFFICIENT_EVIDENCE": "证据不足",
    "CORRECTED": "已被修正",
    "RETRACTED": "已被撤回",
}
SOURCE_ROLE = {
    "PRIMARY": "原始发布", "SUPPORTING": "其他报道", "ECHO": "转载回声",
    "BACKGROUND": "背景资料", "EVIDENCE": "补充证据",
}


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def event_articles(event_id: str) -> list[dict]:
    with session_scope() as s:
        rows = s.execute(select(EventArticle).where(EventArticle.event_id == event_id)
                         ).scalars().all()
        out = []
        for ea in rows:
            a = s.get(Article, ea.article_id)
            if a is None:
                continue
            p = s.get(Publisher, a.pub_id) if a.pub_id else None
            out.append({"article_id": a.article_id, "title": a.original_title,
                        "title_zh": a.title_zh, "summary": a.summary_zh,
                        "url": a.original_url, "publisher": (p.name if p else None),
                        "pub_id": a.pub_id, "source_tier": a.source_tier,
                        "published_at": _iso(a.published_at),
                        "collected_at": _iso(a.collected_at),
                        "time_state": a.time_state, "value_tier": a.value_tier,
                        "content_kind": a.content_kind,
                        "relation_type": ea.relation_type,
                        "relation_label": SOURCE_ROLE.get(ea.relation_type, ea.relation_type),
                        "contribution_type": ea.contribution_type,
                        "match_confidence": ea.match_confidence,
                        "match_reason": ea.match_reason,
                        "is_manual": ea.is_manual,
                        "body_chars": len(a.clean_content or ""),
                        "_body": (a.clean_content or "")})
        out.sort(key=lambda x: (x["published_at"] or ""))
        return out


def _effective_status(s, claim) -> str:
    """读路径也要兜住"假独立佐证"：CORROBORATED 必须真的来自 ≥2 个不同发布机构。

    写路径（extract_claims_for_event）已经会降级；这里再兜一层，
    保证即使库里存着历史数据，界面与导出也不会把"同一家发两篇"说成独立佐证。
    """
    st = claim.status or "SOURCE_CLAIM"
    if st == "CORROBORATED":
        pubs = set()
        for aid in (claim.support_article_ids or []):
            a = s.get(Article, int(aid))
            if a is not None and a.pub_id:
                pubs.add(a.pub_id)
        if len(pubs) < 2:
            return "SOURCE_CLAIM"
    if st == "DIRECTLY_SUPPORTED" and not (claim.support_article_ids or []):
        return "INSUFFICIENT_EVIDENCE"
    return st if st in CLAIM_STATUS_LABEL else "SOURCE_CLAIM"


def build_dossier(event_id: str) -> dict | None:
    """装配事件档案（纯读，不调用模型）"""
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return None
        arts = event_articles(event_id)
        ups = s.execute(select(EventUpdate).where(EventUpdate.event_id == event_id)
                        .order_by(EventUpdate.discovered_at.desc())).scalars().all()
        claims = s.execute(select(EventClaim).where(EventClaim.event_id == event_id)
                           .order_by(EventClaim.id)).scalars().all()
        ents = s.execute(select(Entity, EventEntity).join(
            EventEntity, Entity.entity_id == EventEntity.entity_id)
            .where(EventEntity.event_id == event_id)).all()
        rels = s.execute(select(EventRelation).where(
            (EventRelation.event_id == event_id) |
            (EventRelation.related_event_id == event_id))).scalars().all()
        ues = s.get(UserEventState, event_id)
        eff = {c.id: _effective_status(s, c) for c in claims}

        timeline = []
        if e.occurred_at:
            timeline.append({"at": _iso(e.occurred_at), "kind": "OCCURRED",
                             "label": "事件发生", "precision": e.occurred_precision,
                             "title": e.title_zh, "evidence": []})
        for a in arts:
            timeline.append({"at": a["published_at"], "kind": "REPORTED",
                             "label": "信息首次公开" if a["relation_type"] == "PRIMARY" else "后续报道",
                             "precision": "DATE", "title": a["title_zh"] or a["title"],
                             "source": a["publisher"], "article_id": a["article_id"],
                             "is_backfill": a["time_state"] == "BACKFILL"})
        for u in ups:
            timeline.append({"at": _iso(u.occurred_at or u.reported_at or u.discovered_at),
                             "kind": "UPDATE", "label": u.update_type,
                             "precision": u.occurred_precision, "title": u.title,
                             "is_material": u.is_material, "is_backfill": u.is_backfill,
                             "article_id": u.source_article_id,
                             "evidence": u.evidence_article_ids or []})
        timeline = [t for t in timeline if t.get("at")]
        timeline.sort(key=lambda x: x["at"])

        by_source = {}
        for a in arts:
            key = a["publisher"] or "未知来源"
            by_source.setdefault(key, {"publisher": key, "roles": [], "articles": [],
                                       "unique_value": None})
            by_source[key]["roles"].append(a["relation_label"])
            by_source[key]["articles"].append({"article_id": a["article_id"],
                                               "title": a["title_zh"] or a["title"],
                                               "published_at": a["published_at"]})
        sources = list(by_source.values())

        d = {
            "event_id": e.event_id,
            "title_zh": e.title_zh, "title_original": e.title_original,
            "summary": e.summary, "event_type": e.event_type,
            "event_status": e.event_status, "primary_domain": e.primary_domain,
            "secondary_domains": (e.secondary_domains or "").split(",") if e.secondary_domains else [],
            "significance_level": e.significance_level,
            "global_importance": e.global_importance,
            "personal_relevance": e.personal_relevance,
            "confidence": e.confidence,
            "occurred_at": _iso(e.occurred_at), "occurred_end_at": _iso(e.occurred_end_at),
            "occurred_precision": e.occurred_precision,
            "first_reported_at": _iso(e.first_reported_at),
            "first_discovered_at": _iso(e.first_discovered_at),
            "last_updated_at": _iso(e.last_updated_at),
            "last_material_update_at": _iso(e.last_material_update_at),
            "article_count": e.article_count, "independent_source_count": e.independent_source_count,
            "update_count": e.update_count, "material_update_count": e.material_update_count,
            "claim_count": e.claim_count,
            "review_status": e.review_status, "locked_by_user": bool(e.locked_by_user),
            "entity_key": e.entity_key, "clustering_version": e.clustering_version,
            # 1 概览
            "overview": {
                "title": e.title_zh, "one_liner": e.summary,
                "domain": e.primary_domain,
                "event_type_label": e.event_type, "status": e.event_status,
                "importance": e.global_importance, "personal_relevance": e.personal_relevance,
                "occurred_at": _iso(e.occurred_at), "occurred_precision": e.occurred_precision,
                "last_material_update_at": _iso(e.last_material_update_at),
                "entities": [{"name": ent.name, "type": ent.entity_type, "role": ee.role,
                              "is_primary": bool(ee.is_primary)} for ent, ee in ents][:12],
            },
            # 2 已确认事实（带证据）
            "facts": [{"claim_id": c.id, "text": c.claim_text, "kind": c.claim_kind,
                       "claimant": c.claimant, "status": eff[c.id],
                       "status_label": CLAIM_STATUS_LABEL.get(eff[c.id], eff[c.id]),
                       "support_article_ids": c.support_article_ids or [],
                       "contradict_article_ids": c.contradict_article_ids or [],
                       "independent_support_count": c.independent_support_count,
                       "confidence": c.confidence,
                       "is_corrected": bool(c.is_corrected), "is_retracted": bool(c.is_retracted),
                       "correction_note": c.correction_note}
                      for c in claims if eff[c.id] in ("DIRECTLY_SUPPORTED", "CORROBORATED")],
            "other_claims": [{"claim_id": c.id, "text": c.claim_text, "kind": c.claim_kind,
                              "status": eff[c.id], "claimant": c.claimant,
                              "status_label": CLAIM_STATUS_LABEL.get(eff[c.id], eff[c.id])}
                             for c in claims if eff[c.id] not in ("DIRECTLY_SUPPORTED",
                                                                  "CORROBORATED")],
            # 3 最新变化（只要实质进展）
            "latest_changes": [{"id": u.id, "title": u.title, "content": u.content,
                                "type": u.update_type, "at": _iso(u.occurred_at or u.reported_at),
                                "is_material": u.is_material, "is_backfill": u.is_backfill,
                                "article_id": u.source_article_id,
                                "confidence": u.confidence} for u in ups if u.is_material][:10],
            # 4 时间线
            "timeline": timeline,
            # 5 不同来源
            "sources": sources,
            # 6 争议与不确定
            "disputes": [{"claim_id": c.id, "text": c.claim_text, "status": eff[c.id],
                          "status_label": CLAIM_STATUS_LABEL.get(eff[c.id], eff[c.id]),
                          "support": c.support_article_ids or [],
                          "contradict": c.contradict_article_ids or [],
                          "note": c.correction_note}
                         for c in claims if eff[c.id] in ("DISPUTED", "INSUFFICIENT_EVIDENCE",
                                                          "CORRECTED", "RETRACTED")],
            # 7 影响分析
            "impact": {
                "actual": [{"text": u.content or u.title, "article_id": u.source_article_id}
                           for u in ups if u.update_type == "NEW_IMPACT"][:5],
                "potential": [{"text": c.claim_text, "kind": c.claim_kind}
                              for c in claims if c.claim_kind in ("PLAN", "OPINION")][:5],
                "no_evidence_yet": [],
            },
            # 8 后续观察
            "watch_next": [{"text": c.claim_text, "kind": c.claim_kind,
                            "claimed_at": _iso(c.claimed_at)}
                           for c in claims if c.claim_kind in ("PLAN", "DATE")][:5],
            "articles": [{k: v for k, v in a.items() if not k.startswith("_")} for a in arts],
            "relations": [{"event_id": (r.related_event_id if r.event_id == event_id else r.event_id),
                           "type": r.relation_type, "confidence": r.confidence,
                           "reason": r.reason} for r in rels],
            "user": {"starred": bool(ues.starred) if ues else False,
                     "following": bool(ues.following) if ues else False,
                     "read_at": _iso(ues.read_at) if ues else None,
                     "tags": (ues.tags if ues else None) or [],
                     "note": (ues.note if ues else None)},
            "_dossier_hash": None,
        }
        d["_dossier_hash"] = hashlib.sha1(json.dumps(
            {"t": e.title_zh, "a": sorted(a["article_id"] for a in arts),
             "u": [x["id"] for x in d["latest_changes"]],
             "c": [x["claim_id"] for x in d["facts"]]}, ensure_ascii=False,
            sort_keys=True).encode("utf-8")).hexdigest()[:16]
        return d


def extract_claims_for_event(event_id: str, *, model: str | None = None) -> dict:
    """为一个事件提取事实主张（会写库；幂等：同一批文章哈希不变则跳过）"""
    from . import judge as judge_mod
    d = build_dossier(event_id)
    if not d:
        return {"ok": False, "error": "NOT_FOUND"}
    arts = event_articles(event_id)
    if not arts:
        return {"ok": False, "error": "NO_ARTICLES"}
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        title = e.title_zh if e else event_id
    r = judge_mod.extract_claims(title, arts, model=model)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "message": r.get("message"),
                "credits": 0.0}
    valid_ids = {a["article_id"] for a in arts}
    written = 0
    with session_scope() as s:
        existing = {(c.claim_text or "").strip() for c in s.execute(
            select(EventClaim).where(EventClaim.event_id == event_id)).scalars().all()}
        for c in r["claims"]:
            text = (c.get("claim_text") or "").strip()
            if not text or text in existing:
                continue
            sup = [int(x) for x in (c.get("support_article_ids") or []) if int(x) in valid_ids]
            con = [int(x) for x in (c.get("contradict_article_ids") or []) if int(x) in valid_ids]
            status = (c.get("status_hint") or "SOURCE_CLAIM").upper()
            if status not in CLAIM_STATUS_LABEL:
                status = "SOURCE_CLAIM"          # 白名单：模型给的非法状态一律降级
            # "独立佐证"必须来自不同发布机构（同一家发两篇不算两条独立证据）
            pubs = set()
            if sup:
                with session_scope() as s2:
                    for aid in sup:
                        a2 = s2.get(Article, aid)
                        if a2 is not None and a2.pub_id:
                            pubs.add(a2.pub_id)
            if status == "CORROBORATED" and len(pubs) < 2:
                status = "SOURCE_CLAIM"
            if status == "DIRECTLY_SUPPORTED" and not sup:
                status = "INSUFFICIENT_EVIDENCE"
            s.add(EventClaim(event_id=event_id, claim_text=text[:800],
                             claim_kind=(c.get("claim_kind") or "FACT").upper(),
                             claimant=(c.get("claimant") or "")[:200] or None,
                             status=status, support_article_ids=sup or None,
                             contradict_article_ids=con or None,
                             independent_support_count=len(pubs) if pubs else len(sup),
                             confidence=(c.get("confidence") or 0.5),
                             created_at=datetime.now(timezone.utc),
                             updated_at=datetime.now(timezone.utc)))
            written += 1
        s.flush()
        n = s.execute(select(EventClaim).where(EventClaim.event_id == event_id)).scalars().all()
        e2 = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e2 is not None:
            e2.claim_count = len(n)
            e2.disputed_claim_count = sum(1 for c in n if c.status == "DISPUTED")
    return {"ok": True, "written": written, "total": len(n), "credits": r.get("credits", 0.0)}


def digest(event_id: str, *, model: str | None = None) -> dict:
    """用 AI 生成事件档案摘要（标题/概述/事实/最新变化/争议/影响/观察点），并写回事件"""
    from . import judge as judge_mod
    d = build_dossier(event_id)
    if not d:
        return {"ok": False, "error": "NOT_FOUND"}
    arts = event_articles(event_id)
    payload = {"title": d["title_zh"], "etype": d["event_type"], "domain": d["primary_domain"],
               "status": d["event_status"],
               "occurred": d["occurred_at"] or "未知",
               "first_reported": d["first_reported_at"] or "未知"}
    r = judge_mod.digest_event(payload, arts, model=model)
    if not r.get("ok"):
        return {"ok": False, "error": r.get("error"), "message": r.get("message"),
                "credits": 0.0}
    data = r["data"] or {}
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is not None and not e.locked_by_user:
            if data.get("title_zh"):
                e.title_zh = str(data["title_zh"])[:300]
            if data.get("summary"):
                e.summary = str(data["summary"])[:1200]
            if (data.get("event_type") or "").upper() in {
                    k for k in __import__("app.events.core", fromlist=["x"]).EVENT_TYPES}:
                e.event_type = str(data["event_type"]).upper()
            e.confidence = float(data.get("confidence") or e.confidence or 0.6)
            e.updated_at = datetime.now(timezone.utc)
    return {"ok": True, "data": data, "credits": r.get("credits", 0.0), "model": r.get("model")}
