"""
events/service.py —— 事件管理服务层（v0.4.2：四维证据计数 + 近期进展严禁混入无日期/历史补采）

人工干预优先于自动结果（§10）：任何被用户确认过的修改都会写 `locked_by_user`，
自动重聚类不得覆盖；所有合并/拆分写 `event_history`，支持撤销。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import session_scope
from ..event_models import (Event, EventArticle, EventClaim, EventHistory, EventRelation,
                            EventUpdate, EventWatch, UserEventState)
from ..models import Article
from . import dossier as dossier_mod
from . import source_identity as si
from .cluster import recompute_event_stats

EVENT_LIST_SORTS = {
    "importance": "COALESCE(e.global_importance,0) DESC",
    "recent_change": (
        "CASE WHEN e.last_material_update_at IS NOT NULL THEN 0 "
        "WHEN e.first_reported_at IS NOT NULL THEN 1 ELSE 2 END ASC, "
        "COALESCE(e.last_material_update_at, e.first_reported_at, e.occurred_at, e.created_at) DESC"
    ),
    "personal": "COALESCE(e.personal_relevance, e.global_importance, 0) DESC",
    "time": "COALESCE(e.occurred_at, e.first_reported_at, e.created_at) DESC",
    "updated": "COALESCE(e.updated_at, e.created_at) DESC",
    "evidence": (
        "COALESCE(e.verified_evidence_count,0) DESC, "
        "COALESCE(e.independent_source_count,0) DESC, "
        "COALESCE(e.article_count,0) DESC"
    ),
}

_HAS_DATED_NON_BACKFILL_ARTICLE_SQL = """
EXISTS (
    SELECT 1 FROM event_articles ea
    JOIN articles a ON a.article_id = ea.article_id
    WHERE ea.event_id = e.event_id
      AND a.published_at IS NOT NULL
      AND COALESCE(a.time_state, '') NOT IN ('BACKFILL', 'UNKNOWN_DATE')
)
"""


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _iso(dt) -> str | None:
    return dt.isoformat() if dt else None


def list_events(*, domain: str | None = None, event_type: str | None = None,
                status: str | None = None, importance_min: float | None = None,
                since_days: int | None = None, following_only: bool = False,
                min_sources: int | None = None, q: str | None = None,
                sort: str = "recent_change", limit: int = 30, offset: int = 0) -> dict:
    where = ["COALESCE(e.merged_into,'') = ''"]
    params: list = []
    if domain:
        where.append("(e.primary_domain = ? OR COALESCE(e.secondary_domains,'') LIKE ?)")
        params += [domain, "%%%s%%" % domain]
    if event_type:
        where.append("e.event_type = ?")
        params.append(event_type)
    if status:
        where.append("e.event_status = ?")
        params.append(status)
    if importance_min is not None:
        where.append("COALESCE(e.global_importance,0) >= ?")
        params.append(float(importance_min))
    if since_days:
        # 绝不用 e.created_at 冒充近期变化，且排除仅由 UNKNOWN_DATE / BACKFILL 文章组成的历史/无日期事件
        cutoff = (_now() - timedelta(days=int(since_days))).isoformat(sep=" ")
        where.append("COALESCE(e.last_material_update_at, e.first_reported_at, e.occurred_at) >= ?")
        params.append(cutoff)
        where.append(_HAS_DATED_NON_BACKFILL_ARTICLE_SQL)
    if min_sources:
        where.append("COALESCE(e.independent_source_count,0) >= ?")
        params.append(int(min_sources))
    if following_only:
        where.append("""EXISTS (SELECT 1 FROM user_event_state u WHERE u.event_id = e.event_id
                        AND u.following = 1)""")
    if q:
        where.append("(e.title_zh LIKE ? OR COALESCE(e.summary,'') LIKE ? OR "
                     "COALESCE(e.title_original,'') LIKE ?)")
        params += ["%%%s%%" % q] * 3
    order = EVENT_LIST_SORTS.get(sort, EVENT_LIST_SORTS["recent_change"])
    sql = ("SELECT e.* FROM events e WHERE " + " AND ".join(where) +
           " ORDER BY " + order + " LIMIT %d OFFSET %d" % (int(limit), int(offset)))
    count_sql = "SELECT COUNT(*) FROM events e WHERE " + " AND ".join(where)
    from ..db import raw_connect
    con = raw_connect()
    try:
        rows = con.execute(sql, params).fetchall()
        total = con.execute(count_sql, params).fetchone()[0]
        raw_items = [dict(r) for r in rows]
        ues_map = {}
        for d in raw_items:
            ues = con.execute("SELECT starred, following, read_at FROM user_event_state "
                              "WHERE event_id = ?", (d["event_id"],)).fetchone()
            ues_map[d["event_id"]] = ues
    finally:
        con.close()

    items = []
    for d in raw_items:
        eid = d["event_id"]
        art_cnt = int(d.get("article_count") or 0)
        dedup_cnt = int(d.get("deduped_material_count") or 0)
        pm_cnt = int(d.get("primary_material_count") or 0)
        ana_cnt = int(d.get("analysis_material_count") or 0)
        unk_cnt = int(d.get("unknown_role_material_count") or 0)
        ind_cnt = int(d.get("independent_source_count") or 0)
        ver_cnt = int(d.get("verified_evidence_count") or 0)
        if art_cnt > 0 and dedup_cnt == 0 and not d.get("derived_taxonomy_version"):
            c4 = si.compute_event_counts(eid, persist=True)
            art_cnt = c4["article_count"]
            dedup_cnt = c4["deduped_material_count"]
            pm_cnt = c4["primary_material_count"]
            ana_cnt = c4["analysis_material_count"]
            unk_cnt = c4["unknown_role_material_count"]
            ind_cnt = c4["independent_source_count"]
            ver_cnt = c4["verified_evidence_count"]
        ues = ues_map.get(eid)
        items.append({
            "event_id": eid,
            "title_zh": d["title_zh"],
            "summary": d["summary"],
            "event_type": d["event_type"],
            "event_status": d["event_status"],
            "primary_domain": d["primary_domain"],
            "significance_level": d["significance_level"],
            "global_importance": d["global_importance"],
            "personal_relevance": d["personal_relevance"],
            "occurred_at": d["occurred_at"],
            "occurred_precision": d["occurred_precision"],
            "first_reported_at": d["first_reported_at"],
            "last_updated_at": d["last_updated_at"],
            "last_material_update_at": d["last_material_update_at"],
            "article_count": art_cnt,
            "deduped_material_count": dedup_cnt,
            "primary_material_count": pm_cnt,
            "analysis_material_count": ana_cnt,
            "unknown_role_material_count": unk_cnt,
            "independent_source_count": ind_cnt,
            "independent_organization_count": int(d.get("independent_organization_count") or 0),
            "verified_evidence_count": ver_cnt,
            "derived_taxonomy_version": d.get("derived_taxonomy_version"),
            "update_count": d["update_count"],
            "material_update_count": d["material_update_count"],
            "claim_count": d["claim_count"],
            "review_status": d["review_status"],
            "following": bool(ues[1]) if ues else False,
            "starred": bool(ues[0]) if ues else False,
        })
    return {"items": items, "total": total, "limit": limit, "offset": offset, "sort": sort}


def get_event(event_id: str, *, mark_read: bool = False) -> dict | None:
    d = dossier_mod.build_dossier(event_id)
    if d and mark_read:
        with session_scope() as s:
            ues = s.get(UserEventState, event_id)
            if ues is None:
                ues = UserEventState(event_id=event_id, read_at=_now(), starred=False,
                                     following=False, updated_at=_now())
                s.add(ues)
            else:
                ues.read_at = _now()
                ues.updated_at = _now()
    return d


# ---------------------------------------------------------------- 人工干预
def update_event(event_id: str, *, title_zh: str | None = None,
                 primary_domain: str | None = None, event_type: str | None = None,
                 event_status: str | None = None, summary: str | None = None,
                 lock: bool | None = None) -> dict:
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return {"ok": False, "error": "NOT_FOUND"}
        for field, val in (("title_zh", title_zh), ("primary_domain", primary_domain),
                           ("event_type", event_type), ("event_status", event_status),
                           ("summary", summary)):
            if val is None:
                continue
            old = getattr(e, field)
            if old == val:
                continue
            setattr(e, field, val)
            s.add(EventHistory(event_id=event_id, field=field, old_value=str(old)[:2000],
                               new_value=str(val)[:2000], reason="用户手动修改", actor="user"))
        if lock is not None:
            e.locked_by_user = bool(lock)
            s.add(EventHistory(event_id=event_id, field="locked_by_user",
                               old_value=None, new_value=str(bool(lock)),
                               reason="用户锁定/解锁自动更新", actor="user"))
        e.review_status = "REVIEWED" if (lock is not False) else e.review_status
        e.updated_at = _now()
    return {"ok": True, "event": get_event(event_id)}


def merge_events(source_ids: list[str], target_id: str, reason: str = "用户手动合并") -> dict:
    """把若干事件合并进目标事件：文章、进展、主张全部迁移，源事件标记 merged_into"""
    moved = {"articles": 0, "updates": 0, "claims": 0}
    with session_scope() as s:
        target = s.execute(select(Event).where(Event.event_id == target_id)).scalars().first()
        if target is None:
            return {"ok": False, "error": "TARGET_NOT_FOUND"}
        for sid in source_ids:
            if sid == target_id:
                continue
            src = s.execute(select(Event).where(Event.event_id == sid)).scalars().first()
            if src is None or src.merged_into:
                continue
            for ea in s.execute(select(EventArticle).where(EventArticle.event_id == sid)
                                ).scalars().all():
                dup = s.execute(select(EventArticle).where(
                    EventArticle.event_id == target_id,
                    EventArticle.article_id == ea.article_id)).scalars().first()
                if dup:
                    s.delete(ea)
                else:
                    ea.event_id = target_id
                    ea.is_manual = True
                    moved["articles"] += 1
            for u in s.execute(select(EventUpdate).where(EventUpdate.event_id == sid)
                               ).scalars().all():
                u.event_id = target_id
                moved["updates"] += 1
            for c in s.execute(select(EventClaim).where(EventClaim.event_id == sid)
                               ).scalars().all():
                c.event_id = target_id
                moved["claims"] += 1
            src.merged_into = target_id
            src.updated_at = _now()
            s.add(EventHistory(event_id=target_id, field="merge",
                               old_value=sid, new_value=target_id,
                               reason=reason[:280], actor="user"))
            s.add(EventHistory(event_id=sid, field="merged_into",
                               old_value=None, new_value=target_id,
                               reason=reason[:280], actor="user"))
        target.locked_by_user = True
        target.updated_at = _now()
    stats_out = recompute_event_stats(target_id)
    c4 = si.compute_event_counts(target_id, persist=True)
    stats_out.update(c4)
    return {"ok": True, "moved": moved, "target": stats_out}


def split_event(event_id: str, article_ids: list[int], *, new_title: str | None = None,
                reason: str = "用户手动拆分") -> dict:
    """把指定文章从事件中拆出，组成新事件"""
    from .cluster import create_event, seed_from_article
    if not article_ids:
        return {"ok": False, "error": "NO_ARTICLE_IDS"}
    seed = seed_from_article(article_ids[0])
    if seed is None:
        return {"ok": False, "error": "ARTICLE_NOT_FOUND"}
    with session_scope() as s:
        src = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if src is None:
            return {"ok": False, "error": "NOT_FOUND"}
    if new_title:
        seed.title_zh = new_title
    new_id = create_event(seed, confidence=0.5, reason=reason)
    moved = 0
    with session_scope() as s:
        for aid in article_ids[1:]:
            ea = s.execute(select(EventArticle).where(
                EventArticle.event_id == event_id,
                EventArticle.article_id == aid)).scalars().first()
            if ea is None:
                continue
            dup = s.execute(select(EventArticle).where(
                EventArticle.event_id == new_id,
                EventArticle.article_id == aid)).scalars().first()
            if dup:
                s.delete(ea)
            else:
                ea.event_id = new_id
                ea.is_manual = True
                moved += 1
        for aid in article_ids:
            ea = s.execute(select(EventArticle).where(
                EventArticle.event_id == event_id, EventArticle.article_id == aid)
            ).scalars().first()
            if ea is not None and ea.event_id != new_id:
                ea.event_id = new_id if not s.execute(select(EventArticle).where(
                    EventArticle.event_id == new_id,
                    EventArticle.article_id == aid)).scalars().first() else None
                if ea.event_id is None:
                    s.delete(ea)
                else:
                    ea.is_manual = True
                    moved += 1
        src.locked_by_user = True
        s.add(EventHistory(event_id=event_id, field="split", old_value=str(article_ids),
                           new_value=new_id, reason=reason[:280], actor="user"))
        s.add(EventRelation(event_id=new_id, related_event_id=event_id,
                            relation_type="POSSIBLY_RELATED", confidence=1.0,
                            reason="由用户从原事件拆分而来", created_at=_now()))
    recompute_event_stats(event_id)
    recompute_event_stats(new_id)
    si.compute_event_counts(event_id, persist=True)
    si.compute_event_counts(new_id, persist=True)
    return {"ok": True, "new_event_id": new_id, "moved": moved}


def remove_article(event_id: str, article_id: int, reason: str = "用户移除错误关联") -> dict:
    with session_scope() as s:
        ea = s.execute(select(EventArticle).where(
            EventArticle.event_id == event_id, EventArticle.article_id == article_id)
        ).scalars().first()
        if ea is None:
            return {"ok": False, "error": "NOT_FOUND"}
        s.delete(ea)
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is not None:
            e.locked_by_user = True
        s.add(EventHistory(event_id=event_id, field="remove_article", old_value=str(article_id),
                           new_value=None, reason=reason[:280], actor="user"))
    recompute_event_stats(event_id)
    si.compute_event_counts(event_id, persist=True)
    return {"ok": True, "event": get_event(event_id)}


def add_article(event_id: str, article_id: int, reason: str = "用户补充遗漏文章") -> dict:
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return {"ok": False, "error": "NOT_FOUND"}
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "error": "ARTICLE_NOT_FOUND"}
        exists = s.execute(select(EventArticle).where(EventArticle.event_id == event_id,
                                                      EventArticle.article_id == article_id)
                           ).scalars().first()
        if exists:
            si.compute_event_counts(event_id, persist=True, session=s)
            return {"ok": True, "already": True}
        other = s.execute(select(EventArticle).where(
            EventArticle.article_id == article_id)).scalars().all()
        for o in other:
            if o.is_manual:
                continue
            s.delete(o)
        s.add(EventArticle(event_id=event_id, article_id=article_id,
                           relation_type="EVIDENCE", match_confidence=1.0,
                           match_reason=(reason or "")[:400], contribution_type="NEW_FACT",
                           is_manual=True, added_at=_now()))
        e.locked_by_user = True
        s.add(EventHistory(event_id=event_id, field="add_article", old_value=None,
                           new_value=str(article_id), reason=reason[:280], actor="user"))
    recompute_event_stats(event_id)
    si.compute_event_counts(event_id, persist=True)
    return {"ok": True, "event": get_event(event_id)}


def undo_last(event_id: str) -> dict:
    """撤销最近一次人工操作（合并/拆分/增删文章）—— 只回滚记录，不做级联删除"""
    restored_src = None
    with session_scope() as s:
        h = s.execute(select(EventHistory).where(EventHistory.event_id == event_id,
                                                 EventHistory.actor == "user")
                      .order_by(EventHistory.id.desc()).limit(1)).scalars().first()
        if h is None:
            return {"ok": False, "error": "NO_HISTORY"}
        field = h.field
        if field == "remove_article" and h.old_value:
            s.add(EventArticle(event_id=event_id, article_id=int(h.old_value),
                               relation_type="SUPPORTING", match_confidence=1.0,
                               match_reason="撤销移除", contribution_type="CORROBORATION",
                               is_manual=True, added_at=_now()))
        elif field == "add_article" and h.new_value:
            ea = s.execute(select(EventArticle).where(
                EventArticle.event_id == event_id,
                EventArticle.article_id == int(h.new_value))).scalars().first()
            if ea is not None:
                s.delete(ea)
        elif field == "merge" and h.old_value:
            src = s.execute(select(Event).where(Event.event_id == h.old_value)
                            ).scalars().first()
            if src is not None:
                src.merged_into = None
                restored_src = src.event_id
        else:
            return {"ok": False, "error": "NOT_UNDOABLE", "field": field}
        s.add(EventHistory(event_id=event_id, field="undo", old_value=field,
                           new_value="撤销完成", reason="用户撤销", actor="user"))
    recompute_event_stats(event_id)
    si.compute_event_counts(event_id, persist=True)
    if restored_src:
        si.compute_event_counts(restored_src, persist=True)
    return {"ok": True, "undone": field}


# ---------------------------------------------------------------- 关注 / 未读
def watch(event_id: str, notify_level: str = "MATERIAL", following: bool = True) -> dict:
    with session_scope() as s:
        w = s.execute(select(EventWatch).where(EventWatch.event_id == event_id)
                      ).scalars().first()
        if following:
            if w is None:
                w = EventWatch(event_id=event_id, notify_level=notify_level, created_at=_now())
                s.add(w)
            else:
                w.notify_level = notify_level
            ues = s.get(UserEventState, event_id)
            if ues is None:
                ues = UserEventState(event_id=event_id, following=True, starred=False,
                                     updated_at=_now())
                s.add(ues)
            else:
                ues.following = True
                ues.updated_at = _now()
        else:
            if w is not None:
                s.delete(w)
            ues = s.get(UserEventState, event_id)
            if ues is not None:
                ues.following = False
                ues.updated_at = _now()
    return {"ok": True, "following": following, "notify_level": notify_level}


def star(event_id: str, starred: bool = True) -> dict:
    with session_scope() as s:
        ues = s.get(UserEventState, event_id)
        if ues is None:
            ues = UserEventState(event_id=event_id, starred=starred, following=False,
                                 updated_at=_now())
            s.add(ues)
        else:
            ues.starred = starred
            ues.updated_at = _now()
    return {"ok": True, "starred": starred}


def set_note(event_id: str, note: str | None, tags: list[str] | None = None) -> dict:
    with session_scope() as s:
        ues = s.get(UserEventState, event_id)
        if ues is None:
            ues = UserEventState(event_id=event_id, note=note, tags=tags, starred=False,
                                 following=False, updated_at=_now())
            s.add(ues)
        else:
            if note is not None:
                ues.note = note
            if tags is not None:
                ues.tags = tags
            ues.updated_at = _now()
    return {"ok": True}


_VALID_UPDATE_PREDICATE = """
u.is_material = 1
AND COALESCE(u.is_backfill, 0) = 0
AND (
    (u.source_article_id IS NOT NULL AND EXISTS (
        SELECT 1 FROM articles sa
        WHERE sa.article_id = u.source_article_id
          AND sa.published_at IS NOT NULL
          AND COALESCE(sa.time_state, '') NOT IN ('BACKFILL', 'UNKNOWN_DATE')
    ))
    OR (u.source_article_id IS NULL AND NOT (
        COALESCE(u.occurred_precision, 'UNKNOWN') = 'UNKNOWN'
        AND u.occurred_at IS NULL
        AND u.reported_at IS NULL
    ))
)
"""


def unread_changes(*, hours: int = 168, limit: int = 50) -> dict:
    """关注更新中心：仅计入具备有效日期、非历史补采的实质进展（§19 & v0.4.2 §7.8）"""
    since = (_now() - timedelta(hours=int(hours))).isoformat(sep=" ")
    from ..db import raw_connect
    con = raw_connect()
    try:
        rows = con.execute(f"""
            SELECT e.event_id, e.title_zh, e.event_status, e.global_importance,
                   e.last_material_update_at,
                   (SELECT COUNT(*) FROM event_updates u
                     WHERE u.event_id = e.event_id
                       AND ({_VALID_UPDATE_PREDICATE})
                       AND u.discovered_at >= ?) AS new_updates,
                   u2.title AS last_update_title, u2.update_type, u2.discovered_at,
                   COALESCE(st.read_at, '') AS read_at
            FROM events e
            JOIN user_event_state st ON st.event_id = e.event_id AND st.following = 1
            LEFT JOIN event_updates u2 ON u2.id = (
                SELECT u.id FROM event_updates u
                WHERE u.event_id = e.event_id
                  AND ({_VALID_UPDATE_PREDICATE})
                ORDER BY u.discovered_at DESC LIMIT 1)
            WHERE COALESCE(e.merged_into,'') = ''
              AND {_HAS_DATED_NON_BACKFILL_ARTICLE_SQL}
            ORDER BY COALESCE(e.last_material_update_at, e.first_reported_at) DESC
            LIMIT ?""", (since, int(limit))).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            if not d.get("new_updates"):
                continue
            stale = (not d["read_at"]) or (d["last_material_update_at"] or "") > d["read_at"]
            if not stale:
                continue
            items.append(d)
        return {"items": items, "count": len(items), "hours": hours,
                "generated_at": _now().isoformat()}
    finally:
        con.close()


def review_queue(limit: int = 50) -> dict:
    """待人工复核队列（低置信 / 不确定判断 / 可能错聚）"""
    from ..db import raw_connect
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT e.event_id, e.title_zh, e.event_type, e.confidence, e.review_status,
                   e.article_count, e.primary_material_count, e.independent_source_count,
                   e.verified_evidence_count, e.created_at
            FROM events e WHERE COALESCE(e.merged_into,'')='' AND e.review_status <> 'REVIEWED'
              AND (e.review_status = 'NEEDS_REVIEW' OR COALESCE(e.confidence,1) < 0.45
                   OR COALESCE(e.independent_source_count,0) >= 0)
            ORDER BY (CASE e.review_status WHEN 'NEEDS_REVIEW' THEN 0 ELSE 1 END),
                     COALESCE(e.confidence,1) ASC, e.created_at DESC
            LIMIT ?""", (int(limit),)).fetchall()
        items = [dict(r) for r in rows
                 if r["review_status"] == "NEEDS_REVIEW" or (r["confidence"] or 1) < 0.45]
        return {"items": items, "count": len(items)}
    finally:
        con.close()


def stats() -> dict:
    from ..db import raw_connect
    con = raw_connect()
    try:
        q = lambda sql, p=(): con.execute(sql, p).fetchone()[0]   # noqa: E731
        by_status = {r[0]: r[1] for r in con.execute(
            "SELECT event_status, COUNT(*) FROM events WHERE COALESCE(merged_into,'')='' "
            "GROUP BY 1").fetchall()}
        by_type = {r[0]: r[1] for r in con.execute(
            "SELECT event_type, COUNT(*) FROM events WHERE COALESCE(merged_into,'')='' "
            "GROUP BY 1 ORDER BY 2 DESC").fetchall()}
        by_domain = {r[0] or "未分类": r[1] for r in con.execute(
            "SELECT primary_domain, COUNT(*) FROM events WHERE COALESCE(merged_into,'')='' "
            "GROUP BY 1 ORDER BY 2 DESC").fetchall()}
        return {
            "events": q("SELECT COUNT(*) FROM events WHERE COALESCE(merged_into,'')=''"),
            "events_multi_source": q("""SELECT COUNT(*) FROM events
                WHERE COALESCE(merged_into,'')='' AND independent_source_count >= 2"""),
            "events_with_verified_evidence": q("""SELECT COUNT(*) FROM events
                WHERE COALESCE(merged_into,'')='' AND COALESCE(verified_evidence_count,0) >= 1"""),
            "events_with_updates": q("""SELECT COUNT(*) FROM events
                WHERE COALESCE(merged_into,'')='' AND material_update_count >= 1"""),
            "events_pending_review": q("""SELECT COUNT(*) FROM events
                WHERE COALESCE(merged_into,'')='' AND review_status='NEEDS_REVIEW'"""),
            "articles_clustered": q("SELECT COUNT(DISTINCT article_id) FROM event_articles"),
            "article_links": q("SELECT COUNT(*) FROM event_articles"),
            "duplicate_links": q("""SELECT COUNT(*) FROM event_articles
                WHERE contribution_type='DUPLICATE' OR relation_type='ECHO'"""),
            "claims": q("SELECT COUNT(*) FROM event_claims"),
            "claims_disputed": q("SELECT COUNT(*) FROM event_claims WHERE status='DISPUTED'"),
            "claims_corroborated": q("SELECT COUNT(*) FROM event_claims "
                                     "WHERE status='CORROBORATED'"),
            "updates": q("SELECT COUNT(*) FROM event_updates"),
            "updates_material": q("""SELECT COUNT(*) FROM event_updates
                WHERE is_material=1 AND is_backfill=0"""),
            "updates_total": q("SELECT COUNT(*) FROM event_updates"),
            "updates_backfill": q("SELECT COUNT(*) FROM event_updates WHERE is_backfill=1"),
            "following": q("SELECT COUNT(*) FROM user_event_state WHERE following=1"),
            "by_status": by_status, "by_type": by_type, "by_domain": by_domain,
            "clustering_credits": round(q("SELECT COALESCE(SUM(credits),0) FROM clustering_jobs"
                                          ) or 0.0, 3),
            "clustering_jobs": q("SELECT COUNT(*) FROM clustering_jobs"),
        }
    finally:
        con.close()
