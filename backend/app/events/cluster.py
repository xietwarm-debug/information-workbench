"""
events/cluster.py —— 事件识别的编排层（第 1/2/4/5 阶段）

流程（每篇文章）：
  1) 资格判断（§07）：值不值得建事件
  2) 生成事件种子（复用 L2 结果，零额外成本）
  3) 召回候选（FTS5 + 实体 + 类型 + 时间窗 + 粗粒度同机构/同发布者）
  4) 打分 → 高分自动判同、中分交模型、低分不关联
  5) 落地：关联 / 新进展 / 新建事件 / 关联事件 / 待复核
  6) 更新事件统计、重要性、生命周期
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..event_models import (ClusteringJob, Entity, Event, EventArticle, EventClaim,
                            EventEntity, EventHistory, EventRelation, EventUpdate,
                            EventWatch, UserEventState)
from ..models import Article, ArticleAnalysis, Publisher
from . import matching
from .core import (CLUSTER_VERSION, NON_EVENT_KINDS, EventSeed, build_seed, make_event_id,
                   norm_text, tokens)
from .judge import judge

MIN_BODY_CHARS = 400
ELIGIBLE_TIERS = ("S", "A", "B", "C")


# ---------------------------------------------------------------- 资格判断
def why_not_eligible(*, content_kind: str | None, value_tier: str | None,
                     body_len: int, title: str | None, duplicate_of: int | None) -> str | None:
    """返回不适合作事件的原因；None 表示可进入事件流程（任务书 §07）"""
    if duplicate_of:
        return "已被去重标记为重复文章"
    if (content_kind or "").upper() in NON_EVENT_KINDS:
        return "营销/活动类内容不建事件"
    if body_len < MIN_BODY_CHARS:
        return "正文不足 %d 字，证据不充分" % MIN_BODY_CHARS
    if not (title or "").strip():
        return "缺少标题"
    if (value_tier or "U") not in ELIGIBLE_TIERS:
        return "价值层级 %s 过低（仅 S/A/B/C 建事件）" % value_tier
    return None


def eligible_article_ids(*, limit: int = 0, days: int = 0, tiers: tuple = ELIGIBLE_TIERS,
                         include_backfill: bool = True,
                         unclustered_only: bool = True) -> list[int]:
    """挑选可聚类的文章：优先高价值、近期；可按时间窗限制"""
    sql = """
        SELECT a.article_id FROM articles a
        WHERE a.duplicate_of IS NULL
          AND COALESCE(a.content_kind,'') NOT IN ('MARKETING','EVENT_PROMO')
          AND length(COALESCE(a.clean_content,'')) >= ?
          AND COALESCE(a.value_tier,'U') IN (%s)
          AND COALESCE(a.original_title,'') <> ''
    """ % ",".join("'%s'" % t for t in tiers)
    params: list = [MIN_BODY_CHARS]
    if unclustered_only:
        sql += (" AND NOT EXISTS (SELECT 1 FROM event_articles ea "
                "WHERE ea.article_id = a.article_id)")
    if days:
        sql += " AND (a.published_at IS NULL OR a.published_at >= ?)"
        params.append((datetime.now(timezone.utc).replace(tzinfo=None)
                       - timedelta(days=days)).isoformat(sep=" "))
    if not include_backfill:
        sql += " AND COALESCE(a.time_state,'') <> 'BACKFILL'"
    sql += """
        ORDER BY CASE COALESCE(a.value_tier,'U') WHEN 'S' THEN 0 WHEN 'A' THEN 1
                 WHEN 'B' THEN 2 WHEN 'C' THEN 3 ELSE 4 END,
                 COALESCE(a.global_importance,0) DESC,
                 a.published_at DESC
    """
    if limit:
        sql += " LIMIT %d" % int(limit)
    con = raw_connect()
    try:
        return [r[0] for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


# ---------------------------------------------------------------- 索引
def _event_index_extras(event_id: str) -> dict:
    """聚拢事件关联文章的发布者、主题、原始材料标识、正文指纹与命名锚点，支撑多通道高召回与边界判定。"""
    from .core import compute_body_shingles, extract_named_anchors
    from .matching import _OFFICIAL_STAT_ANCHOR_RE

    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT p.name, a.topic_tags, a.source_identity, a.original_title,
                   substr(COALESCE(a.clean_content,''), 1, 1500)
            FROM event_articles ea
            JOIN articles a ON a.article_id = ea.article_id
            LEFT JOIN publisher p ON p.pub_id = a.pub_id
            WHERE ea.event_id = ?""", (event_id,)).fetchall()
        pubs = {norm_text(r[0]) for r in rows if r[0]}
        topics: set[str] = set()
        idents: set[str] = set()
        shingles: set[str] = set()
        ops: set[str] = set()
        cves: set[str] = set()
        rare_ids: set[str] = set()
        series_key: str | None = None
        has_stat_anchor = False

        for r in rows:
            for t in (r[1] or "").split(","):
                if t.strip():
                    topics.add(norm_text(t))
            if r[2]:
                idents.add(str(r[2]))
            t_orig = r[3] or ""
            b_snip = r[4] or ""
            if _OFFICIAL_STAT_ANCHOR_RE.search(t_orig):
                has_stat_anchor = True
            if len(shingles) < 220:
                shingles |= compute_body_shingles(b_snip)
            anc = extract_named_anchors(t_orig, b_snip)
            ops.update(anc.get("operations") or [])
            cves.update(anc.get("cves") or [])
            rare_ids.update(anc.get("rare_ids") or [])
            if not series_key and anc.get("series_key"):
                series_key = anc["series_key"]

        return {
            "pubs": pubs,
            "topics": topics,
            "idents": idents,
            "shingles": shingles,
            "anchors": {
                "operations": sorted(ops),
                "cves": sorted(cves),
                "rare_ids": sorted(rare_ids),
                "series_key": series_key,
            },
            "series_key": series_key,
            "has_official_stat_anchor": has_stat_anchor,
        }
    finally:
        con.close()


def load_event_index() -> tuple[list[dict], dict]:
    """把既有事件加载成轻量索引（内存里做召回，避免每次查库）"""
    with session_scope() as s:
        rows = s.execute(select(Event)).scalars().all()
        idx: list[dict] = []
        by_id: dict[str, dict] = {}
        for e in rows:
            if e.merged_into:
                continue
            ents = s.execute(select(Entity.name).join(
                EventEntity, EventEntity.entity_id == Entity.entity_id).where(
                EventEntity.event_id == e.event_id)).scalars().all()
            item = _make_index_item(e, {norm_text(x) for x in ents if x})
            idx.append(item)
            by_id[e.event_id] = item
    return idx, by_id


def _event_last_evidence_at(event_id: str) -> datetime | None:
    """该事件最新一条证据的发布时间（用于"系列材料"链式合并，而不是只看首篇）"""
    con = raw_connect()
    try:
        row = con.execute("""
            SELECT MAX(a.published_at) FROM event_articles ea
            JOIN articles a ON a.article_id = ea.article_id
            WHERE ea.event_id = ?""", (event_id,)).fetchone()
        v = row[0] if row else None
        if not v:
            return None
        try:
            return datetime.fromisoformat(str(v).replace(" ", "T")[:19])
        except ValueError:
            return None
    finally:
        con.close()


def _make_index_item(e, ent_set: set[str]) -> dict:
    ext = _event_index_extras(e.event_id)
    anc = ext["anchors"]
    extra_toks = " ".join(
        list(anc.get("operations") or []) + list(anc.get("rare_ids") or [])
    )
    return {
        "event_id": e.event_id,
        "event_type": e.event_type,
        "title_zh": e.title_zh,
        "title_original": e.title_original,
        "summary": e.summary,
        "primary_domain": e.primary_domain,
        "occurred_at": e.occurred_at,
        "first_reported_at": e.first_reported_at,
        "last_evidence_at": _event_last_evidence_at(e.event_id),
        "entity_set": ent_set,
        "token_set": tokens(" ".join([
            e.title_zh or "", e.title_original or "", e.summary or "", extra_toks
        ])),
        "publisher_set": ext["pubs"],
        "topic_norm": ext["topics"],
        "identity_set": ext["idents"],
        "body_shingles": ext["shingles"],
        "named_anchors": anc,
        "series_key": getattr(e, "series_key", None) or ext["series_key"],
        "has_official_stat_anchor": ext["has_official_stat_anchor"],
        "numbers": [],
        "topic_tags": [],
        "entity_key": e.entity_key,
        "merged_into": e.merged_into,
        "status": e.event_status,
    }


_SEM_INDEX_STATE: dict = {"checked": False, "ok": False, "size": 0}


def semantic_recall_enabled() -> bool:
    """语义召回开关：默认开启，但必须真实可用（依赖 + 索引 + 开关配置）"""
    if _SEM_INDEX_STATE["checked"]:
        return _SEM_INDEX_STATE["ok"]
    _SEM_INDEX_STATE["checked"] = True
    try:
        from ..services.settings_service import ai_runtime_config
        if not bool(ai_runtime_config().get("semantic_recall", True)):
            return False
    except Exception:  # noqa: BLE001
        pass
    try:
        from . import embedding as emb
        if not emb.available():
            return False
        size = emb.index_size() if hasattr(emb, "index_size") else 0
        _SEM_INDEX_STATE["size"] = int(size or 0)
        _SEM_INDEX_STATE["ok"] = int(size or 0) > 0
    except Exception:  # noqa: BLE001
        _SEM_INDEX_STATE["ok"] = False
    return _SEM_INDEX_STATE["ok"]


def _semantic_event_hits(seed: EventSeed, topk: int = 12) -> set[str]:
    """用多语言向量找"内容相近的文章"，再映射到它们所属的事件（跨语言召回通道）"""
    if not semantic_recall_enabled():
        return set()
    try:
        from . import embedding as emb
        text = " ".join([seed.title_zh or "", seed.title_original or "",
                         (seed.summary or "")[:300]])[:600]
        if not text.strip():
            return set()
        vec = emb.encode_texts([text])
        if vec is None or len(vec) == 0:
            return set()
        hits = emb.search(vec, target_type="article", topk=topk,
                          exclude_id=seed.article_id)
        ids = [h.get("target_id") or h.get("article_id") for h in hits
               if (h.get("score") or 0) >= 0.72]
        ids = [int(i) for i in ids if i]
        if not ids:
            return set()
        con = raw_connect()
        try:
            rows = con.execute(
                "SELECT DISTINCT event_id FROM event_articles WHERE article_id IN (%s)"
                % ",".join("?" * len(ids)), ids).fetchall()
            return {r[0] for r in rows}
        finally:
            con.close()
    except Exception:  # noqa: BLE001 —— 语义通道永远不能影响主流程
        return set()


def _fts_event_hits(seed: EventSeed, events: list[dict]) -> set[str]:
    """用 FTS5 在文章索引里找相似文章，再看它们属于哪些既有事件"""
    if not seed.token_set:
        return set()
    terms = [t for t in sorted(seed.token_set, key=len, reverse=True) if len(t) >= 2][:4]
    if not terms:
        return set()
    con = raw_connect()
    try:
        hits: set[int] = set()
        for t in terms:
            try:
                rows = con.execute(
                    "SELECT article_id FROM articles_fts WHERE articles_fts MATCH ? LIMIT 40",
                    ('"%s"' % t,)).fetchall()
            except Exception:  # noqa: BLE001 —— FTS 语法异常不影响主流程
                continue
            hits.update(r[0] for r in rows)
        if not hits:
            return set()
        ids = list(hits)[:200]
        rows = con.execute(
            "SELECT DISTINCT event_id FROM event_articles WHERE article_id IN (%s)"
            % ",".join("?" * len(ids)), ids).fetchall()
        return {r[0] for r in rows}
    finally:
        con.close()


# ---------------------------------------------------------------- 种子
def seed_from_article(article_id: int) -> EventSeed | None:
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return None
        an = s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                       .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
        pub = s.get(Publisher, a.pub_id) if a.pub_id else None
        facts = list((an.key_facts if an else None) or [])
        tags = [x for x in (a.topic_tags or "").split(",") if x]
        if not tags and an and an.topics:
            tags = [str(t) for t in an.topics][:6]
        return build_seed(
            article_id=article_id, title=a.original_title, title_zh=a.title_zh,
            summary_zh=a.summary_zh or (an.summary_one_line if an else None),
            body=a.clean_content or "", content_kind=a.content_kind,
            primary_domain=a.primary_domain,
            publisher=(pub.name if pub else None), source_tier=a.source_tier,
            value_tier=a.value_tier, global_importance=a.global_importance,
            published_at=a.published_at, time_state=a.time_state, topic_tags=tags,
            key_facts=facts, rule_tier=a.value_tier,
            source_identity=a.source_identity,
            source_identity_kind=a.source_identity_kind)


# ---------------------------------------------------------------- 落地
def create_event(seed: EventSeed, *, review_status: str = "AUTO", confidence: float = 0.6,
                 reason: str = "") -> str:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    ev_id = make_event_id("%s|%s" % (seed.article_id, seed.title_original[:120]))
    with session_scope() as s:
        exists = s.execute(select(Event).where(Event.event_id == ev_id)).scalars().first()
        if exists:
            return exists.event_id
        s_key = (seed.named_anchors or {}).get("series_key")
        e = Event(
            event_id=ev_id, title_zh=seed.title_zh, title_original=seed.title_original,
            summary=seed.summary, event_type=seed.event_type, event_status="EMERGING",
            primary_domain=seed.domain,
            significance_level=_sig_level(seed.global_importance, seed.value_tier),
            global_importance=seed.global_importance,
            personal_relevance=None, confidence=confidence,
            occurred_at=seed.occurred_at, occurred_end_at=seed.occurred_end_at,
            occurred_precision=seed.occurred_precision,
            first_reported_at=seed.published_at, first_discovered_at=now,
            last_updated_at=now,
            last_material_update_at=None,
            review_status=review_status, clustering_version=CLUSTER_VERSION,
            entity_key=seed.entity_key, series_key=s_key,
            created_at=now, updated_at=now)
        s.add(e)
        _link_article(s, ev_id, seed.article_id, relation_type="PRIMARY",
                      confidence=confidence, reason=reason or "事件首篇证据",
                      contribution="NEW_FACT")
        _attach_entities(s, ev_id, seed)
        s.add(EventHistory(event_id=ev_id, field="event", old_value=None,
                           new_value="创建事件：%s" % (seed.title_zh or "")[:120],
                           reason=(reason or "自动聚类创建")[:280], actor="system"))
        s.flush()
    recompute_event_stats(ev_id)
    return ev_id


def _sig_level(importance: float | None, tier: str | None) -> str:
    if tier in ("S", "A", "B", "C", "D"):
        return tier
    v = importance or 0
    if v >= 76:
        return "S"
    if v >= 62:
        return "A"
    if v >= 48:
        return "B"
    if v >= 34:
        return "C"
    return "D"


def _link_article(s, event_id: str, article_id: int, *, relation_type: str,
                  confidence: float, reason: str, contribution: str,
                  is_manual: bool = False) -> bool:
    exists = s.execute(select(EventArticle).where(
        EventArticle.event_id == event_id,
        EventArticle.article_id == article_id)).scalars().first()
    if exists:
        return False
    from ..material_evidence import classify_material
    if relation_type == "PRIMARY" and not classify_material(s.get(Article, article_id))["is_primary"]:
        relation_type = "SUPPORTING"
    s.add(EventArticle(event_id=event_id, article_id=article_id, relation_type=relation_type,
                       match_confidence=confidence, match_reason=(reason or "")[:400],
                       contribution_type=contribution, is_manual=is_manual,
                       clustering_version=CLUSTER_VERSION,
                       added_at=datetime.now(timezone.utc)))
    return True


def _attach_entities(s, event_id: str, seed: EventSeed) -> None:
    ents = []
    for name in (seed.entities.get("organizations") or [])[:4]:
        ents.append((name, "ORGANIZATION", "发布者/参与者"))
    for name in (seed.entities.get("products") or [])[:3]:
        ents.append((name, "PRODUCT", "对象"))
    for name in (seed.entities.get("regulations") or [])[:2]:
        ents.append((name, "REGULATION", "对象"))
    for name, etype, role in ents:
        eid = _ensure_entity(s, name, etype)
        exists = s.execute(select(EventEntity).where(
            EventEntity.event_id == event_id, EventEntity.entity_id == eid)).scalars().first()
        if not exists:
            s.add(EventEntity(event_id=event_id, entity_id=eid, role=role,
                              is_primary=(role != "对象"), evidence_article_id=seed.article_id))


def _ensure_entity(s, name: str, etype: str) -> str:
    import hashlib
    eid = "EN" + hashlib.sha1(norm_text(name).encode("utf-8")).hexdigest()[:16]
    row = s.execute(select(Entity).where(Entity.entity_id == eid)).scalars().first()
    if row is None:
        s.add(Entity(entity_id=eid, name=name[:200], entity_type=etype,
                     created_at=datetime.now(timezone.utc)))
        s.flush()
    return eid


def add_update(event_id: str, *, title: str, content: str | None, update_type: str,
               occurred_at: datetime | None, precision: str, reported_at: datetime | None,
               article_id: int | None, is_material: bool, is_backfill: bool,
               confidence: float | None = None, importance: float | None = None) -> int:
    now = datetime.now(timezone.utc)
    with session_scope() as s:
        u = EventUpdate(event_id=event_id, title=title[:300], content=content,
                        update_type=update_type, occurred_at=occurred_at,
                        occurred_precision=precision, reported_at=reported_at,
                        discovered_at=now, source_article_id=article_id,
                        evidence_article_ids=[article_id] if article_id else None,
                        importance=importance, confidence=confidence,
                        is_material=is_material, is_backfill=is_backfill, created_at=now)
        s.add(u)
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is not None:
            e.last_updated_at = now
            if is_material and not is_backfill:
                e.last_material_update_at = now
                # 人工锁定的状态不允许被自动改写（用户明确确认过）
                if e.event_status in ("DORMANT", "MONITORING", "CLOSED") and \
                        not e.locked_by_user:
                    old = e.event_status
                    e.event_status = "DEVELOPING"
                    s.add(EventHistory(event_id=event_id, field="event_status",
                                       old_value=old, new_value="DEVELOPING",
                                       reason="出现新的实质进展，重新进入活跃", actor="system"))
        s.flush()
        new_id = u.id
    recompute_event_stats(event_id)
    return new_id


def recompute_event_stats(event_id: str) -> dict:
    """重算四维来源计数（文章数、原始材料数、独立来源数、核实证据数）、进展数、主张数与重要性"""
    from .source_identity import compute_event_counts
    counts4d = compute_event_counts(event_id, persist=True)
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return {}
        arts = s.execute(select(EventArticle).where(EventArticle.event_id == event_id)
                         ).scalars().all()
        gis: list[float] = []
        pub_times = []
        for ea in arts:
            a = s.get(Article, ea.article_id)
            if a is None:
                continue
            gis.append(a.global_importance or 0)
            if a.published_at:
                pub_times.append(a.published_at)
        ups = s.execute(select(EventUpdate).where(EventUpdate.event_id == event_id)
                        ).scalars().all()
        claim_rows = s.execute(select(EventClaim).where(EventClaim.event_id == event_id)
                               ).scalars().all()
        e.article_count = counts4d["article_count"]
        e.deduped_material_count = counts4d.get("deduped_material_count", 0)
        e.primary_material_count = counts4d["primary_material_count"]
        e.analysis_material_count = counts4d.get("analysis_material_count", 0)
        e.unknown_role_material_count = counts4d.get("unknown_role_material_count", 0)
        e.independent_source_count = counts4d["independent_source_count"]
        e.verified_evidence_count = counts4d["verified_evidence_count"]
        e.derived_taxonomy_version = counts4d.get("derived_taxonomy_version")
        e.update_count = len(ups)
        e.material_update_count = sum(1 for u in ups if u.is_material and not u.is_backfill)
        e.claim_count = len(claim_rows)
        e.disputed_claim_count = sum(1 for c in claim_rows if c.status == "DISPUTED")
        top = sorted(gis, reverse=True)[:3]
        base = sum(top) / len(top) if top else 0.0
        evidence_bonus = min(8.0, 2.5 * max(0, e.independent_source_count - 1))
        update_bonus = min(6.0, 1.5 * e.material_update_count)
        e.global_importance = round(min(100.0, base + evidence_bonus + update_bonus), 1)
        e.significance_level = _sig_level(e.global_importance, None)
        if pub_times:
            e.first_reported_at = min(pub_times)
        e.updated_at = datetime.now(timezone.utc)
        s.flush()
        return {
            "article_count": e.article_count,
            "primary_material_count": e.primary_material_count,
            "sources": e.independent_source_count,
            "verified_evidence_count": e.verified_evidence_count,
            "updates": e.update_count,
            "material": e.material_update_count,
            "importance": e.global_importance,
        }


# ---------------------------------------------------------------- 生命周期
def refresh_lifecycle(event_id: str, *, now: datetime | None = None) -> str:
    """根据最近实质进展时间推进/回退状态（§14：不得因为没人报道就判定结束）"""
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None or e.locked_by_user:
            return e.event_status if e else ""
        ref = e.last_material_update_at or e.last_updated_at or e.created_at
        days = (now - ref).days if ref else 0
        old = e.event_status
        if e.event_status in ("CLOSED", "ARCHIVED"):
            new = e.event_status
        elif (e.material_update_count or 0) >= 1 or (e.independent_source_count or 0) >= 2:
            new = "DEVELOPING"        # 已有实质进展或多个独立来源 → 正在发展
        elif days <= 7:
            new = "EMERGING"
        elif days <= 60:
            new = "MONITORING"
        else:
            new = "DORMANT"
        if new != old:
            e.event_status = new
            e.updated_at = now
            s.add(EventHistory(event_id=event_id, field="event_status", old_value=old,
                               new_value=new,
                               reason="按最近实质进展时间自动推进（%d 天前）" % days,
                               actor="system"))
        return e.event_status


# ---------------------------------------------------------------- 主流程

def _log_cluster(article_id: int, *, candidates: list, decision: str, confidence: float,
                 reason: str, event_id: str | None, credits: float = 0.0,
                 seed_type: str | None = None) -> None:
    """写一条聚类审计记录（不含模型成本，只为可追溯与评测）"""
    with session_scope() as s:
        s.add(ClusteringJob(
            job_type="cluster", status="DONE", article_id=article_id, event_id=event_id,
            clustering_version=CLUSTER_VERSION,
            candidates=[{"event_id": c["event_id"], "score": c["score"],
                         "parts": c["parts"], "reason": c["reason"]} for c in candidates[:8]],
            decision=decision, confidence=confidence, reason=(reason or "")[:2000],
            credits=round(credits, 4), ok=True,
            finished_at=datetime.now(timezone.utc)))


def cluster_one(article_id: int, *, events: list[dict] | None = None,
                by_id: dict | None = None, use_ai: bool = True,
                body_limit: int = 1200) -> dict:
    """处理一篇文章：召回 → 判定 → 落地。返回决策详情（供评测与日志）"""
    seed = seed_from_article(article_id)
    if seed is None:
        return {"article_id": article_id, "skipped": "NOT_FOUND"}
    with session_scope() as s:
        a = s.get(Article, article_id)
        body = (a.clean_content or "")[:body_limit]
        why = why_not_eligible(content_kind=a.content_kind, value_tier=a.value_tier,
                               body_len=len(a.clean_content or ""),
                               title=a.original_title, duplicate_of=a.duplicate_of)
    if why:
        return {"article_id": article_id, "skipped": why}

    if events is None:
        events, by_id = load_event_index()
    by_id = by_id or {}

    with session_scope() as s:
        exists = s.execute(select(EventArticle).where(
            EventArticle.article_id == article_id)).scalars().first()
    if exists:
        return {"article_id": article_id, "skipped": "ALREADY_CLUSTERED",
                "event_id": exists.event_id}

    fts_hits = _fts_event_hits(seed, events)
    sem_hits = _semantic_event_hits(seed, topk=20)
    recall_hits = fts_hits | sem_hits
    cands = matching.recall_candidates(seed, events, limit=20, fts_hits=recall_hits)
    sem = matching.semantic_rescore(seed, cands, by_id, topn=5) if cands else {"used": False}

    # 保留完整 Stage-1 召回列表（最多 12 个）写入聚类审计表，真实反映候选召回率
    all_recalled_dicts = [c.as_dict() for c in cands[:12]]

    boundary_cands = [c for c in cands
                      if (c.parts or {}).get("boundary") or (c.parts or {}).get("object_slot")]
    if boundary_cands:
        cands = [c for c in cands if c not in boundary_cands]

    # 成本闸（v0.5 修复：补齐 version_rule / series_rule / named_operation / incident_anchor /
    # companion_pkg / joint_or_mirror_body / identity_match / body_shingle / semantic 等真实强信号！）
    def _has_signal(c) -> bool:
        p = c.parts or {}
        return (
            bool(c.suggested_decision)
            or p.get("identity_match", 0) >= 1.0
            or p.get("joint_or_mirror_body", 0) >= 1.0
            or p.get("companion_pkg", 0) >= 1.0
            or p.get("series_rule", 0) >= 1.0
            or p.get("version_rule", 0) >= 1.0
            or p.get("named_operation", 0) >= 1.0
            or p.get("incident_anchor", 0) >= 1.0
            or p.get("batch_rule", 0) >= 1.0
            or p.get("body_shingle", 0) >= 0.25
            or p.get("semantic", 0) >= 0.78
            or p.get("title", 0) >= 0.22
            or p.get("entity", 0) >= 0.5
            or p.get("numbers", 0) >= 0.5
            or p.get("topic", 0) >= 0.5
        )
    weak = bool(cands) and not _has_signal(cands[0])
    cands = [c for c in cands if _has_signal(c)]
    top = cands[0] if cands else None
    suggested = matching.classify_score(top.score) if top else "NO_LINK"

    decision, conf, reason, ev_id, contrib, material, new_title, credits = (
        "UNRELATED", 0.0, "无候选", None, None, False, None, 0.0)

    if top is None:
        decision, conf, reason = ("UNRELATED", 0.85,
                                  "候选信号太弱（仅同发布者/同主题），不调用模型"
                                  if weak else "召回阶段没有候选事件")
    elif suggested == "AUTO_SAME":
        decision = top.suggested_decision or "SAME_EVENT"
        conf, reason, ev_id = (
            top.score,
            "结构化高置信归并（%.2f）：%s" % (top.score, top.reason),
            top.event_id,
        )
        if decision == "EVENT_UPDATE":
            contrib, material = "NEW_FACT", True
            new_title = (seed.title_zh or seed.title_original or "新进展")[:120]
        else:
            contrib, material = "CORROBORATION", False
    elif suggested == "NEED_JUDGE" and use_ai:
        j = judge(seed, cands, by_id, body=body)
        credits = j.get("credits", 0.0)
        decision, conf, reason = j["decision"], j["confidence"], j["reason"]
        ev_id, contrib, material, new_title = (j.get("event_id"), j.get("contribution_type"),
                                               j.get("is_material"), j.get("new_title"))
    else:
        decision, conf, reason = ("UNRELATED", round(1.0 - top.score, 3),
                                  "规则低分（%.2f）不关联：%s" % (top.score, top.reason))

    outcome: dict = {"article_id": article_id, "decision": decision, "confidence": conf,
                     "reason": reason, "credits": credits, "article_type": seed.event_type,
                     "top_score": round(top.score, 4) if top else None,
                     "candidates": [c.as_dict() for c in cands[:5]],
                     "semantic": {k: v for k, v in (sem or {}).items() if k != "sims"}}
    _cands_for_log = all_recalled_dicts

    def _is_echo_of(event_id: str) -> bool:
        with session_scope() as s:
            me = s.get(Article, article_id)
            others = s.execute(select(EventArticle).where(
                EventArticle.event_id == event_id)).scalars().all()
            for ea in others:
                a2 = s.get(Article, ea.article_id)
                if a2 is None:
                    continue
                if me is not None and a2.canonical_url and a2.canonical_url == me.canonical_url:
                    return True
                if matching.is_echo(seed, a2.original_title or "", a2.pub_id):
                    return True
        return False

    if decision in ("SAME_EVENT", "EVENT_UPDATE", "DUPLICATE") and ev_id:
        with session_scope() as s:
            tgt = s.execute(select(Event).where(Event.event_id == ev_id)).scalars().first()
            locked = bool(tgt and tgt.locked_by_user)
        if locked:
            # 用户已确认过的事件：自动流程不得并入/改写，改为"待复核的独立事件 + 可能相关"
            new_id = create_event(seed, review_status="NEEDS_REVIEW", confidence=0.3,
                                  reason="疑似与已锁定事件相同，等待人工确认（不自动并入）")
            with session_scope() as s:
                dup = s.execute(select(EventRelation).where(
                    EventRelation.event_id == new_id,
                    EventRelation.related_event_id == ev_id,
                    EventRelation.relation_type == "POSSIBLY_RELATED")).scalars().first()
                if not dup:
                    s.add(EventRelation(event_id=new_id, related_event_id=ev_id,
                                        relation_type="POSSIBLY_RELATED",
                                        confidence=float(conf or 0.0),
                                        reason="目标事件已被用户锁定，未自动合并",
                                        evidence_article_ids=[article_id],
                                        created_at=datetime.now(timezone.utc)))
            outcome["event_id"] = new_id
            outcome["locked_target"] = ev_id
            _log_cluster(article_id, candidates=_cands_for_log, decision="LOCKED_SKIP_MERGE",
                         confidence=conf, reason="目标事件已锁定，未自动合并",
                         event_id=new_id, credits=credits)
            return outcome

        echo = (decision == "DUPLICATE") or _is_echo_of(ev_id)
        with session_scope() as s:
            a = s.get(Article, article_id)
            rel = "ECHO" if (echo and decision in ("SAME_EVENT", "DUPLICATE")) else (
                "PRIMARY" if (not echo and decision == "SAME_EVENT" and conf >= 0.85)
                else "SUPPORTING")
            _link_article(s, ev_id, article_id, relation_type=rel, confidence=conf,
                          reason=reason,
                          contribution=("DUPLICATE" if echo
                                        else (contrib or "CORROBORATION")))
        if decision == "EVENT_UPDATE" and not echo:
            is_undated = bool(
                a is None
                or a.published_at is None
                or (a.time_state or "") == "UNKNOWN_DATE"
            )
            is_backfill = bool(is_undated or (a is not None and a.time_state == "BACKFILL"))
            add_update(ev_id, title=(new_title or seed.title_zh or "新进展")[:300],
                       content=seed.summary, update_type=contrib or "NEW_FACT",
                       occurred_at=seed.occurred_at, precision=seed.occurred_precision,
                       reported_at=seed.published_at, article_id=article_id,
                       is_material=bool(material and not is_undated), is_backfill=is_backfill,
                       confidence=conf, importance=seed.global_importance)
            if material and not is_backfill:
                _notify_watch(ev_id)
        recompute_event_stats(ev_id)
        refresh_lifecycle(ev_id)
        if conf is not None and conf < 0.85:
            with session_scope() as s2:
                e2 = s2.execute(select(Event).where(Event.event_id == ev_id)).scalars().first()
                if e2 is not None and e2.review_status == "AUTO":
                    e2.review_status = "NEEDS_REVIEW"
        outcome["event_id"] = ev_id
        outcome["relation"] = ("ECHO(重复转载)" if echo
                               else ("新进展" if decision == "EVENT_UPDATE" else "同一事件"))
        if echo:
            outcome["decision"] = "DUPLICATE"
        _log_cluster(article_id, candidates=_cands_for_log, decision=outcome["decision"],
                     confidence=conf, reason=reason, event_id=ev_id, credits=credits)
        return outcome

    if decision == "RELATED_EVENT" and ev_id:
        new_id = create_event(seed, confidence=conf, reason="关联但独立：%s" % reason)
        with session_scope() as s:
            dup = s.execute(select(EventRelation).where(
                EventRelation.event_id == new_id,
                EventRelation.related_event_id == ev_id,
                EventRelation.relation_type == "RELATED_IMPACT")).scalars().first()
            if not dup:
                s.add(EventRelation(event_id=new_id, related_event_id=ev_id,
                                    relation_type="RELATED_IMPACT", confidence=conf,
                                    reason=(reason or "")[:400],
                                    evidence_article_ids=[article_id],
                                    created_at=datetime.now(timezone.utc)))
        outcome["event_id"] = new_id
        outcome["related_to"] = ev_id
        _log_cluster(article_id, candidates=_cands_for_log, decision=decision,
                     confidence=conf, reason=reason, event_id=new_id, credits=credits)
        return outcome

    if decision in ("SAME_TOPIC_ONLY", "UNRELATED", "UNCERTAIN"):
        review = "NEEDS_REVIEW" if decision == "UNCERTAIN" else "AUTO"
        new_id = create_event(seed, review_status=review,
                              confidence=(conf if decision != "UNCERTAIN" else 0.3),
                              reason=reason)
        outcome["event_id"] = new_id
        if decision == "UNCERTAIN" and ev_id:
            with session_scope() as s:
                s.add(EventRelation(event_id=new_id, related_event_id=ev_id,
                                    relation_type="POSSIBLY_RELATED", confidence=conf,
                                    reason=("判定不确定：%s" % reason)[:400],
                                    evidence_article_ids=[article_id],
                                    created_at=datetime.now(timezone.utc)))
        _log_cluster(article_id, candidates=_cands_for_log, decision=decision,
                     confidence=conf, reason=reason, event_id=new_id, credits=credits)
        return outcome

    new_id = create_event(seed, confidence=0.5, reason="兜底：独立建档")
    outcome["event_id"] = new_id
    _log_cluster(article_id, candidates=_cands_for_log, decision=decision,
                 confidence=conf, reason=reason, event_id=new_id, credits=credits)
    return outcome


def _notify_watch(event_id: str) -> None:
    with session_scope() as s:
        w = s.execute(select(EventWatch).where(EventWatch.event_id == event_id)
                      ).scalars().first()
        ues = s.get(UserEventState, event_id)
        if w is None and ues is None:
            return
        if w is not None:
            w.last_notified_at = datetime.now(timezone.utc)


# ---------------------------------------------------------------- 批量
def cluster_batch(article_ids: list[int] | None = None, *, limit: int = 50,
                  use_ai: bool = True, days: int = 0, tiers: tuple = ELIGIBLE_TIERS,
                  progress=None) -> dict:
    """批量聚类（增量：每篇文章只和已存在的事件比，不重跑历史）"""
    ids = article_ids or eligible_article_ids(limit=limit, days=days, tiers=tiers)
    events, by_id = load_event_index()
    started = datetime.now(timezone.utc)
    stats = {"articles": 0, "created": 0, "linked": 0, "updates": 0, "duplicates": 0,
             "related": 0, "skipped": 0, "uncertain": 0, "credits": 0.0,
             "decisions": {}, "errors": []}
    for i, aid in enumerate(ids, 1):
        try:
            r = cluster_one(aid, events=events, by_id=by_id, use_ai=use_ai)
        except Exception as e:  # noqa: BLE001
            stats["errors"].append({"article_id": aid, "error": str(e)[:200]})
            continue
        if r.get("skipped"):
            stats["skipped"] += 1
            continue
        stats["articles"] += 1
        stats["credits"] += r.get("credits") or 0.0
        d = r.get("decision")
        stats["decisions"][d] = stats["decisions"].get(d, 0) + 1
        if d == "SAME_EVENT":
            stats["linked"] += 1
        elif d == "EVENT_UPDATE":
            stats["updates"] += 1
        elif d == "DUPLICATE":
            stats["duplicates"] += 1
        elif d == "RELATED_EVENT":
            stats["related"] += 1
            stats["created"] += 1
        elif d == "UNCERTAIN":
            stats["uncertain"] += 1
            stats["created"] += 1
        else:
            stats["created"] += 1
        if r.get("event_id"):
            events, by_id = _reindex_event(r["event_id"], events, by_id)
        if progress and i % 20 == 0:
            progress(i, len(ids), stats)
    stats["elapsed_s"] = round((datetime.now(timezone.utc) - started).total_seconds(), 1)
    return stats


def _reindex_event(event_id: str, events: list[dict], by_id: dict) -> tuple[list, dict]:
    with session_scope() as s:
        e = s.execute(select(Event).where(Event.event_id == event_id)).scalars().first()
        if e is None:
            return events, by_id
        ents = s.execute(select(Entity.name).join(
            EventEntity, EventEntity.entity_id == Entity.entity_id).where(
            EventEntity.event_id == event_id)).scalars().all()
        item = _make_index_item(e, {norm_text(x) for x in ents if x})
    by_id[event_id] = item
    if all(x["event_id"] != event_id for x in events):
        events.append(item)
    return events, by_id
