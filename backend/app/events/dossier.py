"""
events/dossier.py —— 事件档案装配（§11 八个部分 + v0.4.2 四维证据计数与独立佐证核验）

要点：
  · 已确认事实必须能跳转到原文（每条 claim 带 support_article_ids），PLAN/OPINION 不得混入事实区；
  · `CORROBORATED` 与 `independent_support_count` 严格按不同 `source_identity` × 不同发布机构/根域名计算；
  · 统一持久化并返回全部 4 个事件计数：`article_count`、`primary_material_count`、
    `independent_source_count`、`verified_evidence_count`；
  · "最新变化"排除 `is_backfill=True` 与 `UNKNOWN_DATE` 无日期文章；
  · 有冲突就保留双方，不强行统一。
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json

from sqlalchemy import select

from ..db import session_scope
from ..event_models import (Entity, Event, EventArticle, EventClaim, EventEntity, EventRelation,
                            EventUpdate, UserEventState)
from ..models import Article, Publisher
from ..material_evidence import ROLE_LABELS_ZH, classify_material, has_reviewed_direct_claim
from ..research_models import EvidenceDiscovery
from . import source_identity as si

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
            mat = classify_material(a)
            relation = ea.relation_type
            if relation == "PRIMARY" and not mat["is_primary"]:
                relation = "SUPPORTING"
            out.append({
                "article_id": a.article_id,
                "title": a.original_title,
                "title_zh": a.title_zh,
                "summary": a.summary_zh,
                "url": a.original_url,
                "publisher": (p.name if p else None),
                "pub_id": a.pub_id,
                "source_tier": a.source_tier,
                "source_identity": a.source_identity or si.material_key_of(a),
                "source_identity_kind": a.source_identity_kind,
                "material_role": mat["role"], "material_role_label": ROLE_LABELS_ZH[mat["role"]],
                "material_role_basis": mat["basis"],
                "is_primary_material": mat["is_primary"],
                "published_at": _iso(a.published_at),
                "published_precision": getattr(a, "published_precision", None) or ("DAY" if a.published_at else "UNKNOWN"),
                "collected_at": _iso(a.collected_at),
                "time_state": a.time_state,
                "value_tier": a.value_tier,
                "content_kind": a.content_kind,
                "relation_type": relation,
                "relation_label": SOURCE_ROLE.get(relation, relation),
                "contribution_type": ea.contribution_type,
                "match_confidence": ea.match_confidence,
                "match_reason": ea.match_reason,
                "is_manual": ea.is_manual,
                "content_len": len((a.clean_content or "").strip()),
                "content_grade": a.content_grade or (a.source_metadata or {}).get("content_grade"),
                "body_chars": len(a.clean_content or ""),
                "_body": (a.clean_content or ""),
            })
        out.sort(key=lambda x: (x["published_at"] or ""))
        return out


def _effective_claim_info(s, claim: EventClaim) -> tuple[str, int, list[int]]:
    """返回展示状态、独立机构支持数和该状态可引用的文章 ID。
      · 独立支持数严格按不同 `source_identity` × 不同发布机构/根域名计算；
      · 若主动研究对该主张创建了 `EvidenceDiscovery` 且全部 `quote_verified == False`，降级为 `INSUFFICIENT_EVIDENCE`；
      · `PLAN` / `OPINION` 类主张不得作为已证实事实 (`DIRECTLY_SUPPORTED` / `CORROBORATED`) 展示。
    """
    sup_ids = [int(x) for x in (claim.support_article_ids or [])]

    st = claim.status or "SOURCE_CLAIM"
    if st not in CLAIM_STATUS_LABEL:
        st = "SOURCE_CLAIM"

    if (claim.claim_kind or "").upper() in ("PLAN", "OPINION") and st in ("DIRECTLY_SUPPORTED", "CORROBORATED"):
        st = "SOURCE_CLAIM"

    # 若存在主动研究证据行且无一通过引文核验，则禁止保留已证实状态
    ed_rows = list(
        s.execute(
            select(EvidenceDiscovery).where(
                EvidenceDiscovery.event_id == claim.event_id,
                EvidenceDiscovery.claim_id == str(claim.id),
            )
        ).scalars().all()
    )
    if ed_rows and not any(bool(r.quote_verified) for r in ed_rows):
        if st in ("DIRECTLY_SUPPORTED", "CORROBORATED"):
            st = "INSUFFICIENT_EVIDENCE"

    if st in ("DIRECTLY_SUPPORTED", "CORROBORATED"):
        reviewed_ids = [aid for aid in sup_ids if has_reviewed_direct_claim(s.get(Article, aid), claim.claim_text)]
        if reviewed_ids:
            independent = si.count_independent_sources_for_articles(reviewed_ids, session=s)
            if st == "CORROBORATED" and independent < 2:
                st = "DIRECTLY_SUPPORTED"
            return st, independent, reviewed_ids
        st = "SOURCE_CLAIM" if st == "CORROBORATED" else "INSUFFICIENT_EVIDENCE"
    return st, si.count_independent_sources_for_articles(sup_ids, session=s), sup_ids


def _is_valid_material_change(s, u: EventUpdate) -> bool:
    if not u.is_material or u.is_backfill:
        return False
    if u.source_article_id:
        art = s.get(Article, u.source_article_id)
        if art is not None:
            if art.published_at is None or (art.time_state or "") in ("UNKNOWN_DATE", "BACKFILL"):
                return False
    elif (u.occurred_precision or "UNKNOWN") == "UNKNOWN" and u.occurred_at is None and u.reported_at is None:
        return False
    return True


def build_dossier(event_id: str) -> dict | None:
    """装配事件档案（同步事件四维计数，不调用模型）"""
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return None
        counts = si.compute_event_counts(event_id, persist=True, session=s)

    arts = event_articles(event_id)
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return None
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

        eff_info: dict[int, tuple[str, int, list[int]]] = {}
        for c in claims:
            eff_info[c.id] = _effective_claim_info(s, c)
            _, ind_c, _ = eff_info[c.id]
            if c.independent_support_count != ind_c:
                c.independent_support_count = ind_c

        timeline = []
        if e.occurred_at:
            timeline.append({"at": _iso(e.occurred_at), "kind": "OCCURRED",
                             "label": "事件发生", "precision": e.occurred_precision,
                             "title": e.title_zh, "evidence": []})
        for a in arts:
            if a["published_at"]:
                timeline.append({"at": a["published_at"], "kind": "REPORTED",
                                 "label": "材料发布",
                                 "precision": a.get("published_precision") or "DAY",
                                 "title": a["title_zh"] or a["title"],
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
            key = a["publisher"] or si.root_domain_of(a.get("url")) or "未知来源"
            by_source.setdefault(key, {"publisher": key, "roles": [], "articles": [],
                                       "unique_value": None})
            by_source[key]["roles"].append(a["relation_label"])
            by_source[key]["articles"].append({"article_id": a["article_id"],
                                               "title": a["title_zh"] or a["title"],
                                               "published_at": a["published_at"],
                                               "source_identity": a["source_identity"]})
        sources = list(by_source.values())

        latest_changes = [
            {
                "id": u.id, "title": u.title, "content": u.content,
                "type": u.update_type, "at": _iso(u.occurred_at or u.reported_at or u.discovered_at),
                "is_material": u.is_material, "is_backfill": u.is_backfill,
                "article_id": u.source_article_id, "confidence": u.confidence,
            }
            for u in ups if _is_valid_material_change(s, u)
        ][:10]

        facts_list = []
        other_claims_list = []
        for c in claims:
            st_c, ind_c, evidence_ids = eff_info[c.id]
            if st_c in ("DIRECTLY_SUPPORTED", "CORROBORATED") and (c.claim_kind or "").upper() not in ("PLAN", "OPINION"):
                facts_list.append({
                    "claim_id": c.id, "text": c.claim_text, "kind": c.claim_kind,
                    "claimant": c.claimant, "status": st_c,
                    "status_label": CLAIM_STATUS_LABEL.get(st_c, st_c),
                    "support_article_ids": evidence_ids,
                    "contradict_article_ids": c.contradict_article_ids or [],
                    "independent_support_count": ind_c,
                    "confidence": c.confidence,
                    "is_corrected": bool(c.is_corrected), "is_retracted": bool(c.is_retracted),
                    "correction_note": c.correction_note,
                })
            else:
                other_claims_list.append({
                    "claim_id": c.id, "text": c.claim_text, "kind": c.claim_kind,
                    "status": st_c, "claimant": c.claimant,
                    "independent_support_count": ind_c,
                    "status_label": CLAIM_STATUS_LABEL.get(st_c, st_c),
                })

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
            # 六维材料与证据计数（v0.6.4 严格分离去重材料/一手材料/专业分析/未知角色/独立机构/核实证据）
            "article_count": counts["article_count"],
            "deduped_material_count": counts["deduped_material_count"],
            "primary_material_count": counts["primary_material_count"],
            "analysis_material_count": counts["analysis_material_count"],
            "unknown_role_material_count": counts["unknown_role_material_count"],
            "independent_organization_count": counts["independent_organization_count"],
            "independent_source_count": counts["independent_source_count"],
            "verified_evidence_count": counts["verified_evidence_count"],
            "derived_taxonomy_version": counts.get("derived_taxonomy_version"),
            "evidence_counts": counts,
            "update_count": e.update_count, "material_update_count": e.material_update_count,
            "claim_count": e.claim_count,
            "review_status": e.review_status, "locked_by_user": bool(e.locked_by_user),
            "entity_key": e.entity_key, "clustering_version": e.clustering_version,
            "parent_event_id": getattr(e, "parent_event_id", None),
            "series_key": getattr(e, "series_key", None),
            # 1 概览
            "overview": {
                "title": e.title_zh, "one_liner": e.summary,
                "domain": e.primary_domain,
                "event_type_label": e.event_type, "status": e.event_status,
                "importance": e.global_importance, "personal_relevance": e.personal_relevance,
                "occurred_at": _iso(e.occurred_at), "occurred_precision": e.occurred_precision,
                "last_material_update_at": _iso(e.last_material_update_at),
                "article_count": counts["article_count"],
                "deduped_material_count": counts["deduped_material_count"],
                "primary_material_count": counts["primary_material_count"],
                "analysis_material_count": counts["analysis_material_count"],
                "unknown_role_material_count": counts["unknown_role_material_count"],
                "independent_organization_count": counts["independent_organization_count"],
            "independent_source_count": counts["independent_source_count"],
                "verified_evidence_count": counts["verified_evidence_count"],
                "entities": [{"name": ent.name, "type": ent.entity_type, "role": ee.role,
                              "is_primary": bool(ee.is_primary)} for ent, ee in ents][:12],
            },
            # 2 已确认事实（带证据）
            "facts": facts_list,
            "other_claims": other_claims_list,
            # 3 最新变化（只要有日期依据的实质进展）
            "latest_changes": latest_changes,
            "updates": latest_changes,
            # 4 时间线
            "timeline": timeline,
            # 5 不同来源
            "sources": sources,
            # 6 争议与不确定
            "disputes": [{"claim_id": c.id, "text": c.claim_text, "status": eff_info[c.id][0],
                          "status_label": CLAIM_STATUS_LABEL.get(eff_info[c.id][0], eff_info[c.id][0]),
                          "support": c.support_article_ids or [],
                          "contradict": c.contradict_article_ids or [],
                          "note": c.correction_note}
                         for c in claims if eff_info[c.id][0] in ("DISPUTED", "INSUFFICIENT_EVIDENCE",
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


# 任务书 v0.4.2 兼容入口
get_dossier = build_dossier


def extract_claims_for_event(event_id: str, *, model: str | None = None) -> dict:
    """为一个事件提取事实主张（幂等；独立支持数严格按 source_identity × 发布机构计算）"""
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
            kind = (c.get("claim_kind") or "FACT").upper()
            status = (c.get("status_hint") or "SOURCE_CLAIM").upper()
            if status not in CLAIM_STATUS_LABEL:
                status = "SOURCE_CLAIM"
            if kind in ("PLAN", "OPINION") and status in ("DIRECTLY_SUPPORTED", "CORROBORATED"):
                status = "SOURCE_CLAIM"
            ind_cnt = si.count_independent_sources_for_articles(sup, session=s)
            if status == "CORROBORATED":  # Model-selected IDs alone do not verify this claim.
                status = "SOURCE_CLAIM"
            if status == "DIRECTLY_SUPPORTED" and not any(
                has_reviewed_direct_claim(s.get(Article, aid), text) for aid in sup
            ):
                status = "INSUFFICIENT_EVIDENCE"
            now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
            s.add(EventClaim(event_id=event_id, claim_text=text[:800],
                             claim_kind=kind,
                             claimant=(c.get("claimant") or "")[:200] or None,
                             status=status, support_article_ids=sup or None,
                             contradict_article_ids=con or None,
                             independent_support_count=ind_cnt,
                             confidence=(c.get("confidence") or 0.5),
                             created_at=now_dt,
                             updated_at=now_dt))
            written += 1
        s.flush()
        n = s.execute(select(EventClaim).where(EventClaim.event_id == event_id)).scalars().all()
        e2 = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e2 is not None:
            e2.claim_count = len(n)
            e2.disputed_claim_count = sum(1 for c in n if c.status == "DISPUTED")
        si.compute_event_counts(event_id, persist=True, session=s)
    return {"ok": True, "written": written, "total": len(n), "credits": r.get("credits", 0.0)}


def digest(event_id: str, *, model: str | None = None) -> dict:
    """用 AI 生成事件档案摘要，并写回事件"""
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
            e.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
    return {"ok": True, "data": data, "credits": r.get("credits", 0.0), "model": r.get("model")}
