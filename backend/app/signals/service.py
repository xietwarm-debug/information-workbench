"""
signals/service.py —— 弱信号扫描入库、查询聚合、用户状态管理与联动研究编排层
"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..signal_models import (
    OpportunityHypothesisRow,
    SignalCounterEvidence,
    SignalEvidenceLink,
    SignalSnapshot,
    WeakSignal,
)
from . import detector, export as export_mod, falsifier, opportunity


def _iso(dt) -> str | None:
    if dt is None:
        return None
    return dt.isoformat() if hasattr(dt, "isoformat") else str(dt)


def scan_and_persist(
    *,
    as_of: datetime | None = None,
    now: datetime | str | None = None,
    recent_days: int = 7,
    baseline_days: int = 28,
    discovery_mode: str = "LIVE",
    domain: str | None = None,
    min_independent_sources: int = 2,
    verify_counter: bool = True,
    strict_collected: bool = False,
    limit: int = 20,
    staleness_days: int = 30,
) -> dict:
    """运行去偏置检测并幂等写入数据库，默认自动对每条信号执行本地反向证伪核查。

    v0.6.2 SIG-01：`now` 为可选测试时钟注入（缺省 = 真实 UTC now，向后兼容既有调用方）；
    `as_of` 仅在显式回放/历史时点场景传入，REPLAY 模式缺省会由 detector 直接报错。
    """
    det = detector.detect_candidates(
        as_of=as_of,
        now=now,
        recent_days=recent_days,
        baseline_days=baseline_days,
        discovery_mode=discovery_mode,
        domain_filter=domain,
        min_independent_sources=min_independent_sources,
        strict_collected=strict_collected,
        limit=limit,
        staleness_days=staleness_days,
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    created_n = 0
    updated_n = 0
    saved_ids: list[str] = []

    with session_scope() as s:
        for cand in det["candidates"]:
            sid = cand["signal_id"]
            row = s.execute(
                select(WeakSignal).where(
                    WeakSignal.concept_key == cand["concept_key"],
                    WeakSignal.discovery_mode == cand["discovery_mode"],
                )
            ).scalars().first()

            if row is None:
                row = WeakSignal(
                    signal_id=sid,
                    concept_key=cand["concept_key"],
                    title=cand["title"],
                    summary=cand["summary"],
                    signal_kind=cand["signal_kind"],
                    domain=cand["domain"],
                    secondary_domains=cand["secondary_domains"],
                    state=cand["state"],
                    discovery_mode=cand["discovery_mode"],
                    window_start=cand["window_start"],
                    window_end=cand["window_end"],
                    what_changed=cand["what_changed"],
                    why_early=cand["why_early"],
                    why_important=cand["why_important"],
                    uncertainty_note=cand["uncertainty_note"],
                    abstained=False,
                    score_primary_density=cand["score_primary_density"],
                    score_independence=cand["score_independence"],
                    score_low_noise=cand["score_low_noise"],
                    score_novelty=cand["score_novelty"],
                    score_cross_domain=cand["score_cross_domain"],
                    score_actionability=cand["score_actionability"],
                    score_momentum=cand["score_momentum"],
                    score_counter_resilience=cand["score_counter_resilience"],
                    confidence=cand["confidence"],
                    score_total=cand["score_total"],
                    dimensions_json=cand["dimensions"],
                    raw_mention_count=cand["raw_mention_count"],
                    independent_organization_count=cand.get("independent_organization_count", 0),
                    deduped_material_count=cand.get("deduped_material_count", 0),
                    supporting_evidence_count=cand["supporting_evidence_count"],
                    primary_material_count=cand["primary_material_count"],
                    analysis_material_count=cand.get("analysis_material_count", 0),
                    unknown_role_material_count=cand.get("unknown_role_material_count", 0),
                    independent_source_count=cand["independent_source_count"],
                    taxonomy_version="v0.6.4",
                    review_status="AUTO",
                    distinct_institution_types=cand["distinct_institution_types"],
                    reprint_filtered_count=cand["reprint_filtered_count"],
                    backfill_filtered_count=cand["backfill_filtered_count"],
                    active_search_filtered_count=cand["active_search_filtered_count"],
                    publisher_entropy=cand["publisher_entropy"],
                    baseline_rate=cand["baseline_rate"],
                    recent_rate=cand["recent_rate"],
                    growth_ratio=cand["growth_ratio"],
                    debiasing_json=cand["debiasing_check"],
                    linked_event_ids=cand["linked_event_ids"],
                    linked_article_ids=cand["linked_article_ids"],
                    linked_topic_ids=cand["linked_topic_ids"],
                    linked_entity_ids=cand["linked_entity_ids"],
                    linked_claim_ids=cand["linked_claim_ids"],
                    first_detected_at=now,
                    last_updated_at=now,
                    created_at=now,
                )
                s.add(row)
                created_n += 1
            else:
                sid = row.signal_id
                row.title = cand["title"]
                row.summary = cand["summary"]
                row.signal_kind = cand["signal_kind"]
                row.domain = cand["domain"]
                row.secondary_domains = cand["secondary_domains"]
                if row.state not in ("ARCHIVED", "FALSIFIED"):
                    row.state = cand["state"]
                row.window_start = cand["window_start"]
                row.window_end = cand["window_end"]
                row.what_changed = cand["what_changed"]
                row.why_early = cand["why_early"]
                row.why_important = cand["why_important"]
                row.uncertainty_note = cand["uncertainty_note"]
                row.score_primary_density = cand["score_primary_density"]
                row.score_independence = cand["score_independence"]
                row.score_low_noise = cand["score_low_noise"]
                row.score_novelty = cand["score_novelty"]
                row.score_cross_domain = cand["score_cross_domain"]
                row.score_actionability = cand["score_actionability"]
                row.score_momentum = cand["score_momentum"]
                row.score_counter_resilience = cand["score_counter_resilience"]
                row.confidence = cand["confidence"]
                row.score_total = cand["score_total"]
                row.dimensions_json = cand["dimensions"]
                row.raw_mention_count = cand["raw_mention_count"]
                row.independent_organization_count = cand.get("independent_organization_count", 0)
                row.deduped_material_count = cand.get("deduped_material_count", 0)
                row.supporting_evidence_count = cand["supporting_evidence_count"]
                row.primary_material_count = cand["primary_material_count"]
                row.analysis_material_count = cand.get("analysis_material_count", 0)
                row.unknown_role_material_count = cand.get("unknown_role_material_count", 0)
                row.independent_source_count = cand["independent_source_count"]
                row.taxonomy_version = "v0.6.4"
                row.distinct_institution_types = cand["distinct_institution_types"]
                row.reprint_filtered_count = cand["reprint_filtered_count"]
                row.backfill_filtered_count = cand["backfill_filtered_count"]
                row.active_search_filtered_count = cand["active_search_filtered_count"]
                row.publisher_entropy = cand["publisher_entropy"]
                row.baseline_rate = cand["baseline_rate"]
                row.recent_rate = cand["recent_rate"]
                row.growth_ratio = cand["growth_ratio"]
                row.debiasing_json = cand["debiasing_check"]
                row.linked_event_ids = cand["linked_event_ids"]
                row.linked_article_ids = cand["linked_article_ids"]
                row.linked_topic_ids = cand["linked_topic_ids"]
                row.linked_entity_ids = cand["linked_entity_ids"]
                row.linked_claim_ids = cand["linked_claim_ids"]
                row.last_updated_at = now
                updated_n += 1

            s.flush()
            saved_ids.append(sid)

            existing_ev = {
                lk.article_id: lk
                for lk in s.execute(
                    select(SignalEvidenceLink).where(
                        SignalEvidenceLink.signal_id == sid,
                        SignalEvidenceLink.role == "SUPPORTING",
                    )
                ).scalars().all()
            }
            for ev in cand["evidence_items"]:
                aid = ev["article_id"]
                if aid in existing_ev:
                    lk = existing_ev[aid]
                    lk.quote_snippet = ev["quote_snippet"]
                    lk.quote_verified = ev["quote_verified"]
                    lk.char_start = ev["char_start"]
                    lk.char_end = ev["char_end"]
                    lk.event_id = ev["event_id"]
                else:
                    s.add(SignalEvidenceLink(
                        signal_id=sid,
                        article_id=aid,
                        event_id=ev["event_id"],
                        pub_id=ev["pub_id"],
                        publisher_name=ev["publisher_name"],
                        source_tier=ev["source_tier"],
                        source_identity=ev["source_identity"],
                        role="SUPPORTING",
                        quote_snippet=ev["quote_snippet"],
                        quote_verified=ev["quote_verified"],
                        char_start=ev["char_start"],
                        char_end=ev["char_end"],
                        published_at=ev["published_at"],
                        created_at=now,
                    ))

            s.add(SignalSnapshot(
                taxonomy_version=row.taxonomy_version, review_status=row.review_status, review_note=row.review_note,
                signal_id=sid,
                window_end=cand["window_end"],
                state=row.state,
                score_total=row.score_total,
                independent_source_count=row.independent_source_count,
                counter_evidence_count=row.counter_evidence_count,
                note=f"{discovery_mode} 扫描快照",
                snapshot_at=now,
            ))

    # 强制同步执行本地反例核查（克制确认偏误）
    if verify_counter:
        for sid in saved_ids:
            falsifier.verify_signal_counter_evidence(sid, as_of=as_of, launch_research_task=False)

    return {
        "ok": True,
        "detected": len(saved_ids),
        "created": created_n,
        "updated": updated_n,
        "signal_ids": saved_ids,
        "abstained": det["abstained"],
        "abstain_reason": det["abstain_reason"],
        "suppressed_examples": det["suppressed_examples"],
        "telemetry": det["telemetry"],
        "data_staleness": det.get("data_staleness"),
        "message": (
            f"去偏置扫描完成：共检出 {len(saved_ids)} 条跨信源弱信号"
            f"（拦截单机构/转载假热点 {det['telemetry']['single_source_bursts_suppressed']} 组）"
            if saved_ids
            else (det["abstain_reason"] or "当前窗口未检出满足去偏置门槛的弱信号")
        ),
    }


def _serialize_signal_item(row: WeakSignal, ce_list: list[SignalCounterEvidence] | None = None, hyp: OpportunityHypothesisRow | None = None) -> dict:
    from ..config import settings
    opportunity_enabled = bool(getattr(settings, "opportunity_enabled", False))
    ces = [
        {
            "id": c.id,
            "check_type": c.check_type,
            "title": c.title,
            "summary": c.summary,
            "source": c.source,
            "article_id": c.article_id,
            "url": c.url,
            "quote_snippet": c.quote_snippet,
            "verified": bool(c.quote_verified),
            "impact": c.impact,
            "published_at": _iso(c.published_at),
        }
        for c in (ce_list or [])
    ]
    hyp_dict = None
    if hyp is not None and opportunity_enabled and hyp.status != "EVIDENCE_STALE":
        hyp_dict = {
            "hypothesis_id": hyp.hypothesis_id,
            "title": hyp.title,
            "target_industry": hyp.target_industry,
            "why_now_trigger": hyp.why_now_trigger,
            "pain_points": hyp.pain_points or [],
            "target_users": hyp.target_users or [],
            "existing_solutions": hyp.existing_solutions or [],
            "evidence_gaps": hyp.evidence_gaps or [],
            "risks": hyp.risks or [],
            "falsification_conditions": hyp.falsification_conditions or [],
            "followup_questions": hyp.followup_questions or [],
            "status": hyp.status,
            "generation_mode": hyp.generation_mode,
            "updated_at": _iso(hyp.updated_at),
        }

    return {
        "signal_id": row.signal_id,
        "concept_key": row.concept_key,
        "title": row.title,
        "summary": row.summary,
        "domain": row.domain,
        "secondary_domains": row.secondary_domains or [],
        "signal_kind": row.signal_kind,
        "state": row.state,
        "discovery_mode": row.discovery_mode,
        "window_start": _iso(row.window_start),
        "window_end": _iso(row.window_end),
        "what_changed": row.what_changed,
        "why_early": row.why_early,
        "why_important": row.why_important,
        "uncertainty_note": row.uncertainty_note,
        "falsification_notes": row.falsification_notes,
        "confidence": row.confidence,
        "score_total": row.score_total,
        "dimensions": row.dimensions_json or [],
        "raw_mention_count": row.raw_mention_count,
        "independent_organization_count": row.independent_organization_count,
        "deduped_material_count": getattr(row, "deduped_material_count", 0) or 0,
        "supporting_evidence_count": row.supporting_evidence_count,
        "counter_evidence_count": row.counter_evidence_count,
        "independent_source_count": row.independent_source_count,
        "primary_material_count": row.primary_material_count,
        "analysis_material_count": getattr(row, "analysis_material_count", 0) or 0,
        "unknown_role_material_count": getattr(row, "unknown_role_material_count", 0) or 0,
        "taxonomy_version": getattr(row, "taxonomy_version", None),
        "review_status": getattr(row, "review_status", None),
        "review_note": getattr(row, "review_note", None),
        "reprint_filtered_count": row.reprint_filtered_count,
        "publisher_entropy": row.publisher_entropy,
        "growth_ratio": row.growth_ratio,
        "first_detected_at": _iso(row.first_detected_at),
        "last_updated_at": _iso(row.last_updated_at),
        "linked_event_ids": row.linked_event_ids or [],
        "linked_article_ids": row.linked_article_ids or [],
        "linked_topic_ids": row.linked_topic_ids or [],
        "linked_entity_ids": row.linked_entity_ids or [],
        "linked_claim_ids": row.linked_claim_ids or [],
        "following": bool(row.following),
        "starred": bool(row.starred),
        "ignored": bool(row.ignored),
        "user_note": row.user_note,
        "counter_evidences": ces,
        "hypothesis": hyp_dict,
        "opportunity_enabled": opportunity_enabled,
        "hypothesis_review_status": hyp.review_status if hyp else None,
        "hypothesis_status": hyp.status if hyp is not None else None,
        "debiasing_check": row.debiasing_json,
    }


def list_signals(
    *,
    domain: str | None = None,
    state: str | None = None,
    q: str | None = None,
    mode: str = "LIVE",
    include_ignored: bool = False,
    auto_bootstrap: bool = True,
    limit: int = 50,
) -> dict:
    with session_scope() as s:
        total_mode_rows = s.execute(
            select(WeakSignal).where(WeakSignal.discovery_mode == mode.upper())
        ).scalars().all()

    # 若 LIVE 信号池尚未首次扫描，自动在真实语料上执行一次无损去偏置扫描（样本不足时诚实为空）
    bootstrap_meta = None
    if not total_mode_rows and auto_bootstrap and mode.upper() == "LIVE":
        bootstrap_meta = scan_and_persist(discovery_mode="LIVE", verify_counter=True, limit=limit)

    with session_scope() as s:
        stmt = select(WeakSignal).where(WeakSignal.discovery_mode == mode.upper())
        if not include_ignored:
            stmt = stmt.where(WeakSignal.ignored.is_(False))
        if domain:
            stmt = stmt.where(WeakSignal.domain == domain)
        if state:
            stmt = stmt.where(WeakSignal.state == state)
        rows = list(s.execute(stmt.order_by(WeakSignal.score_total.desc())).scalars().all())
        if q and q.strip():
            ql = q.strip().lower()
            rows = [
                r for r in rows
                if ql in (r.title or "").lower()
                or ql in (r.summary or "").lower()
                or ql in (r.what_changed or "").lower()
            ]
        rows = rows[:limit]

        sids = [r.signal_id for r in rows]
        ce_map: dict[str, list[SignalCounterEvidence]] = {sid: [] for sid in sids}
        hyp_map: dict[str, OpportunityHypothesisRow] = {}
        if sids:
            for ce in s.execute(select(SignalCounterEvidence).where(SignalCounterEvidence.signal_id.in_(sids))).scalars().all():
                ce_map.setdefault(ce.signal_id, []).append(ce)
            for hp in s.execute(select(OpportunityHypothesisRow).where(OpportunityHypothesisRow.signal_id.in_(sids))).scalars().all():
                hyp_map[hp.signal_id] = hp

        items = [_serialize_signal_item(r, ce_map.get(r.signal_id), hyp_map.get(r.signal_id)) for r in rows]

        all_live = list(
            s.execute(select(WeakSignal).where(WeakSignal.discovery_mode == mode.upper())).scalars().all()
        )
        assessed = [x for x in all_live if x.deduped_material_count]
        avg_primary = (round(100 * sum(x.primary_material_count / x.deduped_material_count
                                       for x in assessed) / len(assessed)) if assessed else None)
        summary = {
            "total": len(all_live),
            "strengthening_count": sum(1 for x in all_live if x.state in ("STRENGTHENING", "TREND_CANDIDATE")),
            "observing_count": sum(1 for x in all_live if x.state == "OBSERVING"),
            "falsified_count": sum(1 for x in all_live if x.state == "FALSIFIED"),
            "weakening_count": sum(1 for x in all_live if x.state == "WEAKENING"),
            "min_independent_sources": "≥ 2 独立机构",
            "min_primary_ratio": f"{avg_primary}%" if avg_primary is not None else "暂无样本",
            "bootstrap": bootstrap_meta["telemetry"] if bootstrap_meta else None,
        }
        return {"items": items, "summary": summary}


def get_signal_detail(signal_id: str) -> dict | None:
    with session_scope() as s:
        row = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if row is None:
            return None
        ces = list(
            s.execute(select(SignalCounterEvidence).where(SignalCounterEvidence.signal_id == signal_id)).scalars().all()
        )
        hyp = s.execute(
            select(OpportunityHypothesisRow).where(OpportunityHypothesisRow.signal_id == signal_id)
        ).scalars().first()
        ev_links = list(
            s.execute(
                select(SignalEvidenceLink).where(
                    SignalEvidenceLink.signal_id == signal_id,
                    SignalEvidenceLink.role == "SUPPORTING",
                )
            ).scalars().all()
        )
        snaps = list(
            s.execute(
                select(SignalSnapshot)
                .where(SignalSnapshot.signal_id == signal_id)
                .order_by(SignalSnapshot.id.desc())
                .limit(12)
            ).scalars().all()
        )

        base = _serialize_signal_item(row, ces, hyp)
        eids = list(row.linked_event_ids or [])
        cids = list(row.linked_claim_ids or [])
        ev_quote_by_aid = {lk.article_id: lk.quote_snippet for lk in ev_links if lk.quote_verified}
        ev_status_by_aid = {lk.article_id: {
            "quote_verified": bool(lk.quote_verified), "content_digest": lk.content_digest,
            "verification_status": lk.verification_status, "verified_at": _iso(lk.verified_at),
            "char_start": lk.char_start, "char_end": lk.char_end,
        } for lk in ev_links}
        aids = [lk.article_id for lk in ev_links] or list(row.linked_article_ids or [])

        snap_list = [
            {
                "window_end": _iso(sn.window_end),
                "state": sn.state,
                "score_total": sn.score_total,
                "independent_source_count": sn.independent_source_count,
                "counter_evidence_count": sn.counter_evidence_count,
                "note": sn.note,
                "snapshot_at": _iso(sn.snapshot_at),
                "taxonomy_version": sn.taxonomy_version, "review_status": sn.review_status, "review_note": sn.review_note,
            }
            for sn in snaps
        ]

    con = raw_connect()
    try:
        linked_events = []
        if eids:
            ph = ",".join("?" for _ in eids)
            for r in con.execute(
                f"SELECT event_id, title_zh, event_status, independent_source_count, occurred_at "
                f"FROM events WHERE event_id IN ({ph})",
                tuple(eids),
            ).fetchall():
                linked_events.append(dict(r))

        linked_articles = []
        if aids:
            ph = ",".join("?" for _ in aids)
            for r in con.execute(
                f"SELECT a.article_id, a.original_title AS title, a.title_zh, p.name AS publisher, "
                f"       a.source_tier, a.published_at, a.original_url AS url "
                f"FROM articles a LEFT JOIN publisher p ON p.pub_id = a.pub_id "
                f"WHERE a.article_id IN ({ph})",
                tuple(aids),
            ).fetchall():
                d = dict(r)
                d["quote"] = ev_quote_by_aid.get(int(d["article_id"]))
                d.update(ev_status_by_aid.get(int(d["article_id"]), {"quote_verified": False, "verification_status": "UNVERIFIED"}))
                linked_articles.append(d)

        linked_claims = []
        if cids:
            ph = ",".join("?" for _ in cids)
            for r in con.execute(
                f"SELECT id AS claim_id, claim_text AS text, status, independent_support_count "
                f"FROM event_claims WHERE id IN ({ph})",
                tuple(cids),
            ).fetchall():
                linked_claims.append(dict(r))
    finally:
        con.close()

    base["linked_events"] = linked_events
    base["linked_articles"] = linked_articles
    base["linked_claims"] = linked_claims
    base["snapshots"] = snap_list
    return base


def update_signal_user_state(
    signal_id: str,
    *,
    following: bool | None = None,
    starred: bool | None = None,
    ignored: bool | None = None,
    user_note: str | None = None,
    state: str | None = None,
) -> dict:
    with session_scope() as s:
        row = s.execute(select(WeakSignal).where(WeakSignal.signal_id == signal_id)).scalars().first()
        if row is None:
            return {"ok": False, "error": "SIGNAL_NOT_FOUND"}
        if following is not None:
            row.following = bool(following)
        if starred is not None:
            row.starred = bool(starred)
        if ignored is not None:
            row.ignored = bool(ignored)
        if user_note is not None:
            row.user_note = str(user_note)[:4000]
        if state and state in ("ARCHIVED", "OBSERVING", "FALSIFIED", "PENDING_VERIFICATION"):
            row.state = state
        row.last_updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        return {
            "ok": True,
            "signal_id": signal_id,
            "state": row.state,
            "following": row.following,
            "starred": row.starred,
            "ignored": row.ignored,
            "user_note": row.user_note,
        }


def launch_signal_research(signal_id: str, *, mode: str = "STANDARD", counter: bool = False) -> dict:
    detail = get_signal_detail(signal_id)
    if not detail:
        return {"ok": False, "error": "SIGNAL_NOT_FOUND"}
    from ..research import loop as loop_mod

    eids = detail.get("linked_event_ids") or []
    task_type = "COUNTER_EVIDENCE" if counter else "MANUAL"
    q_prefix = "反向证伪求证" if counter else "弱信号深度求证"
    q_text = f"{q_prefix}：{detail['title']}（重点核实一手原始文档、独立第三方实测及相反证据）"
    res = loop_mod.create_task(
        task_type=task_type,
        mode=mode,
        event_id=(eids[0] if eids else None),
        question=q_text,
        priority=2,
    )
    return {"ok": True, "signal_id": signal_id, **res}


def export_signal(signal_id: str, out_dir: str | None = None) -> dict:
    detail = get_signal_detail(signal_id)
    if not detail:
        return {"ok": False, "error": "SIGNAL_NOT_FOUND"}
    return export_mod.export_signal_markdown(detail, out_dir=out_dir)


def generate_hypothesis(signal_id: str, *, use_ai: bool = True) -> dict:
    return opportunity.build_opportunity_hypothesis(signal_id, use_ai=use_ai)
