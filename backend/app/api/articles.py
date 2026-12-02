"""articles.py —— 信息流 / 详情 / 搜索 / 仪表盘"""
from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Query
from sqlalchemy import func, or_, select

from ..db import raw_connect, session_scope
from ..models import (Article, ArticleAnalysis, Channel, Publisher, Subscription,
                      UserArticleState)
from ..search import fts_service
from ..material_evidence import ANALYSIS_ROLES
from .common import ApiError, Page, article_card, iso

router = APIRouter(tags=["articles"])


def _search_article_ids(q: str, limit: int = 500) -> tuple[list[int], str]:
    """支持 2 字中文词（如“欧盟”“芯片”“算力”）、英文与多词 AND 的全文检索"""
    raw_terms = [t.strip() for t in re.split(r"[\s\u3000]+", (q or "").strip()) if t.strip()][:8]
    if not raw_terms:
        return [], "EMPTY"

    # 若主表与 FTS 行数不一致（例如直接经 ORM 写入的新记录），增量补齐 FTS
    con = raw_connect()
    try:
        a_cnt = con.execute("SELECT COUNT(*) FROM articles").fetchone()[0]
        f_cnt = con.execute("SELECT COUNT(*) FROM articles_fts").fetchone()[0]
    except sqlite3.Error:
        a_cnt, f_cnt = 0, 0
    finally:
        con.close()
    if a_cnt != f_cnt:
        try:
            fts_service.sync_pending(limit=max(500, abs(a_cnt - f_cnt)))
        except Exception:  # noqa: BLE001
            pass

    long_terms = [t for t in raw_terms if len(t) >= 3 and '"' not in t]
    short_terms = [t for t in raw_terms if t not in long_terms]

    ids: list[int] = []
    seen: set[int] = set()
    modes: list[str] = []

    con = raw_connect()
    try:
        # 1) 优先走 articles_fts：≥3 字符词用 trigram MATCH，<3 字符短词在同一查询叠加全列 LIKE AND
        if long_terms:
            fts_expr = " AND ".join('"%s"' % t.replace('"', " ") for t in long_terms)
            where_parts = ["articles_fts MATCH ?"]
            params: list = [fts_expr]
            for st in short_terms:
                pat = "%%%s%%" % st
                where_parts.append(
                    "(title LIKE ? OR title_zh LIKE ? OR summary LIKE ? OR content LIKE ?)"
                )
                params.extend([pat, pat, pat, pat])
            params.append(int(limit))
            try:
                rows = con.execute(
                    "SELECT article_id FROM articles_fts WHERE "
                    + " AND ".join(where_parts)
                    + " ORDER BY bm25(articles_fts) LIMIT ?",
                    params,
                ).fetchall()
                for r in rows:
                    aid = int(r[0])
                    if aid not in seen:
                        seen.add(aid)
                        ids.append(aid)
                modes.append("FTS5(trigram)" if not short_terms else "FTS5(trigram)+LIKE")
            except sqlite3.OperationalError:
                pass

        # 2) 纯短词（如 2 字中文“欧盟”或“欧盟 芯片”）或 FTS 语法回退：在 articles_fts 全列做多词 AND LIKE
        if not long_terms or (not ids and short_terms):
            where_parts = []
            params = []
            for term in raw_terms:
                pat = "%%%s%%" % term
                where_parts.append(
                    "(title LIKE ? OR title_zh LIKE ? OR summary LIKE ? OR content LIKE ?)"
                )
                params.extend([pat, pat, pat, pat])
            first_pat = "%%%s%%" % raw_terms[0]
            params.extend([first_pat, first_pat, first_pat, int(limit)])
            try:
                rows = con.execute(
                    "SELECT article_id FROM articles_fts WHERE "
                    + " AND ".join(where_parts)
                    + " ORDER BY CASE WHEN title_zh LIKE ? OR title LIKE ? THEN 0 "
                    + "WHEN summary LIKE ? THEN 1 ELSE 2 END LIMIT ?",
                    params,
                ).fetchall()
                for r in rows:
                    aid = int(r[0])
                    if aid not in seen:
                        seen.add(aid)
                        ids.append(aid)
                if "LIKE" not in "+".join(modes):
                    modes.append("FTS_LIKE(AND)")
            except sqlite3.Error:
                pass

        # 3) 兜底查询 articles 主表（覆盖 >20000 字符正文尾部或尚未同步进 FTS 的记录）
        if len(ids) < limit:
            where_parts = []
            params = []
            for term in raw_terms:
                pat = "%%%s%%" % term
                where_parts.append(
                    "(COALESCE(original_title,'') LIKE ? OR COALESCE(title_zh,'') LIKE ? "
                    "OR COALESCE(summary_zh,'') LIKE ? OR COALESCE(clean_content,'') LIKE ?)"
                )
                params.extend([pat, pat, pat, pat])
            params.append(int(limit - len(ids)))
            rows = con.execute(
                "SELECT article_id FROM articles WHERE "
                + " AND ".join(where_parts)
                + " ORDER BY collected_at DESC LIMIT ?",
                params,
            ).fetchall()
            added_fallback = False
            for r in rows:
                aid = int(r[0])
                if aid not in seen:
                    seen.add(aid)
                    ids.append(aid)
                    added_fallback = True
            if added_fallback:
                modes.append("ARTICLES_LIKE")
    finally:
        con.close()

    return ids[:limit], ("+".join(modes) if modes else "NONE")

# 支持的排序：时间 / 全局重要性 / 采集时间（用户关注优先通过主题页实现）


def _apply_filters(q, *, domain=None, subdomain=None, country=None, region=None, lang=None,
                   content_type=None, pub_id=None, ch_id=None, tier=None, min_score=None,
                   read=None, starred=None, since_hours=None, include_dups=False,
                   topic_ids=None):
    if not include_dups:
        q = q.where(Article.duplicate_of.is_(None))
    if domain == "__UNKNOWN__":
        from ..registry.domain_taxonomy import RESEARCH_DOMAINS
        q = q.where(or_(Article.primary_domain.is_(None), Article.primary_domain.notin_(RESEARCH_DOMAINS)))
    elif domain:
        q = q.where(or_(Article.primary_domain == domain,
                        Article.secondary_domains.like("%%%s%%" % domain)))
    if country:
        q = q.where(Publisher.country == country)
    if region:
        q = q.where(Publisher.region == region)
    if lang:
        q = q.where(Article.original_language == lang)
    if content_type:
        q = q.where(Article.content_type == content_type)
    if pub_id:
        q = q.where(Article.pub_id == pub_id)
    if ch_id:
        q = q.where(Article.ch_id == ch_id)
    if tier:
        q = q.where(Article.source_tier.in_(tier.split(",")))
    if min_score is not None:
        q = q.where(ArticleAnalysis.importance_score >= min_score)
    if read is not None:
        q = q.where(UserArticleState.read.is_(read))
    if starred is not None:
        q = q.where(UserArticleState.starred.is_(starred))
    if since_hours:
        start = datetime.now(timezone.utc) - timedelta(hours=since_hours)
        q = q.where(or_(Article.published_at >= start,
                        (Article.published_at.is_(None)) & (Article.collected_at >= start)))
    return q


def _base_query():
    latest_analysis = (select(ArticleAnalysis.id)
                       .where(ArticleAnalysis.article_id == Article.article_id)
                       .order_by(ArticleAnalysis.analyzed_at.desc(), ArticleAnalysis.id.desc())
                       .limit(1).correlate(Article).scalar_subquery())
    return (select(Article, ArticleAnalysis, Publisher, UserArticleState)
            .outerjoin(ArticleAnalysis, ArticleAnalysis.id == latest_analysis)
            .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
            .outerjoin(UserArticleState, UserArticleState.article_id == Article.article_id))


QUALITY_TABS = {
    "all": "全部信息",
    "high_value": "高价值信息（S/A）",
    "primary": "一手材料",
    "research": "专业研究（论文/数据集/科研）",
    "backfill": "历史补采",
    "pending": "尚待分析（U）",
    "routine": "常规更新（C）",
}


@router.get("/articles")
def list_articles(page: int = Query(1, ge=1), size: int = Query(30, ge=1, le=200),
                  sort: str = Query("time", pattern="^(time|importance|collected|global)$"),
                  q: str | None = None, domain: str | None = None, subdomain: str | None = None,
                  country: str | None = None, region: str | None = None, lang: str | None = None,
                  content_type: str | None = None, pub_id: str | None = None,
                  ch_id: str | None = None, tier: str | None = None,
                  min_score: float | None = None, read: bool | None = None,
                  starred: bool | None = None, since_hours: int | None = None,
                  unread_only: bool = False,
                  quality: str | None = Query(None, description="快捷质量筛选: %s"
                                              % ",".join(QUALITY_TABS)),
                  value_tier: str | None = None, content_kind: str | None = None,
                  time_state: str | None = None, include_backfill: bool = True,
                  domain_scope: str = "any", material_view: str = "all",
                  content_grade: str | None = None, publisher_role: str | None = None,
                  material_role: str | None = None,
                  exclude_future: bool = False):
    with session_scope() as s:
        if q:
            ids, _mode = _search_article_ids(q, limit=500)
            if not ids:
                return Page([], 0, page, size).as_dict()
            base = _base_query().where(Article.article_id.in_(ids))
        else:
            base = _base_query()
        if unread_only:
            read = False
        # ---- 质量快捷筛选（v0.2.1）
        qs = (quality or "").strip()
        if qs == "high_value":
            base = base.where(Article.value_tier.in_(("S", "A")))
        elif qs == "primary":
            pass  # Article evidence role is evaluated below, before pagination.
        elif qs == "research":
            base = base.where(Article.content_kind.in_(("PAPER", "DATASET", "SCIENCE")))
        elif qs == "backfill":
            base = base.where(Article.time_state == "BACKFILL")
        elif qs == "pending":
            base = base.where(Article.value_tier == "U")
        elif qs == "routine":
            base = base.where(Article.value_tier == "C")
        if value_tier:
            base = base.where(Article.value_tier.in_([t.strip().upper()
                                                      for t in value_tier.split(",") if t.strip()]))
        if content_kind:
            base = base.where(Article.content_kind.in_([k.strip().upper()
                                                        for k in content_kind.split(",") if k.strip()]))
        if time_state:
            base = base.where(Article.time_state.in_([s_.strip().upper()
                                                      for s_ in time_state.split(",") if s_.strip()]))
        elif not qs and not include_backfill:
            base = base.where(Article.time_state != "BACKFILL")
        base = _apply_filters(base, domain=domain, subdomain=subdomain, country=country,
                              region=region, lang=lang, content_type=content_type,
                              pub_id=pub_id, ch_id=ch_id, tier=tier, min_score=min_score,
                              read=read, starred=starred, since_hours=since_hours)
        if domain and domain != "__UNKNOWN__" and domain_scope == "primary":
            base = base.where(Article.primary_domain == domain)
        from .common import material_fields
        from ..events.source_identity import _load_registry
        lookup = _load_registry(s)
        eligible = []
        counts = {
            "future": 0, "no_body": 0, "index": 0, "nonprimary": 0,
            "primary": 0, "original_research": 0, "analysis": 0, "unknown": 0,
        }
        matching_count = 0
        candidates = s.execute(base).all()
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        wanted_roles = (
            {r.strip().upper() for r in material_role.split(",") if r.strip()}
            if material_role else None
        )
        for a, an, pub, st in candidates:
            fields = material_fields(a, lookup)
            future = a.time_state == "FUTURE_DATE" or (a.published_at is not None and a.published_at.replace(tzinfo=None) > now)
            no_body = not (a.clean_content or "").strip() or fields["content_grade"] in ("METADATA", "MISSING")
            nonprimary = not fields["is_primary_material"]
            role = fields['material_role']
            if qs == 'primary' and nonprimary: continue
            if content_grade and fields["content_grade"] not in content_grade.split(","): continue
            if publisher_role and fields["publisher_role"] not in publisher_role.split(","): continue
            if wanted_roles and role not in wanted_roles: continue
            if exclude_future and future: continue
            matching_count += 1
            counts["future"] += int(future); counts["no_body"] += int(no_body)
            counts["index"] += int(role in ('INDEX_OR_AGGREGATOR', 'REPRINT_OR_MIRROR'))
            counts["nonprimary"] += int(nonprimary)
            counts["primary"] += int(fields["is_primary_material"])
            counts["original_research"] += int(role == 'ORIGINAL_RESEARCH')
            counts["analysis"] += int(role in ANALYSIS_ROLES)
            counts["unknown"] += int(role == 'UNKNOWN')
            if material_view == "readable" and (future or no_body or nonprimary): continue
            if material_view == "original_research" and (future or no_body or role != 'ORIGINAL_RESEARCH'): continue
            if material_view == "analysis" and (future or no_body or role not in ANALYSIS_ROLES): continue
            if material_view == "unknown" and role != 'UNKNOWN': continue
            eligible.append(a.article_id)
        base = base.where(Article.article_id.in_(eligible))
        sub = base.subquery()
        total = s.execute(select(func.count()).select_from(sub)).scalar_one()
        if sort in ("importance", "global"):
            base = base.order_by(Article.global_importance.desc().nullslast(),
                                 ArticleAnalysis.importance_score.desc().nullslast(),
                                 Article.published_at.desc().nullslast())
        elif sort == "collected":
            base = base.order_by(Article.collected_at.desc())
        else:
            base = base.order_by(Article.published_at.desc().nullslast(),
                                 Article.collected_at.desc())
        base = base.order_by(Article.article_id.desc())
        rows = s.execute(base.offset((page - 1) * size).limit(size)).all()
        items = [article_card(a, an, pub, st) for a, an, pub, st in rows]
    result = Page(items, total, page, size).as_dict()
    result["material_summary"] = {"total": matching_count, "visible": total,
                                  "hidden": matching_count-total, "counts": counts}
    return result


@router.get("/articles/{article_id}")
def get_article(article_id: int):
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            raise ApiError(404, "ARTICLE_NOT_FOUND", "信息不存在：%s" % article_id)
        an = s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                       .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
        pub = s.get(Publisher, a.pub_id) if a.pub_id else None
        ch = s.get(Channel, a.ch_id) if a.ch_id else None
        st = s.get(UserArticleState, article_id)
        related = []
        if a.relation_group:
            rel = s.execute(select(Article, Publisher)
                            .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                            .where(Article.relation_group == a.relation_group,
                                   Article.article_id != article_id).limit(8)).all()
            related = [article_card(r[0], None, r[1], None) for r in rel]
        out = article_card(a, an, pub, st)
        from ..quality import time_model as _tm
        from ..quality import value as _v
        out.update({
            "value": {
                "value_tier": a.value_tier,
                "value_tier_zh": _v.VALUE_TIERS.get(a.value_tier or "", ""),
                "content_kind": a.content_kind,
                "content_kind_zh": _v.CONTENT_KINDS.get(a.content_kind or "", ""),
                "global_importance": a.global_importance,
                "domain_importance": a.domain_importance,
                "completeness": a.completeness,
                "rule_confidence": a.rule_confidence,
                "assess_method": a.assess_method,
                "assessed_at": iso(a.assessed_at),
                "detail": (a.source_metadata or {}).get("value_detail"),
            },
            "time": {
                "published_at": iso(a.published_at),
                "updated_at": iso(a.updated_at),
                "first_seen_at": iso(a.discovered_at),
                "collected_at": iso(a.collected_at),
                "ingested_at": iso(a.discovered_at),
                "scheduled_publish_at": iso(a.scheduled_publish_at),
                "analyzed_at": iso(an.analyzed_at) if an else None,
                "time_state": a.time_state,
                "time_state_zh": _tm.TIME_STATES.get(a.time_state or "", ""),
                "time_state_reason": a.time_state_reason,
            },
            "domain_fields": {
                "content_domain": a.primary_domain,
                "content_domains": (a.secondary_domains or "").split(",") if a.secondary_domains else [],
                "publisher_domain": a.publisher_domain,
                "channel_domain": a.channel_domain,
                "domain_method": a.domain_method,
                "domain_confidence": a.domain_confidence,
                "topic_tags": (a.topic_tags or "").split(",") if a.topic_tags else [],
            },
            "language": {
                "original": a.original_language,
                "method": a.lang_method,
                "confidence": a.lang_confidence,
                "title_zh_present": bool(a.title_zh),
            },
            "clean_content": a.clean_content if out["content_len"] else "",
            "raw_content": (a.raw_content or "")[:20000],
            "canonical_url": a.canonical_url,
            "source_metadata": a.source_metadata or {},
            "channel": {"ch_id": ch.ch_id, "name": ch.channel_name, "content_type": ch.content_type,
                        "tier": ch.tier, "tier_reason": ch.tier_reason,
                        "update_freq": ch.update_freq, "access": ch.access} if ch else None,
            "publisher": {
                "pub_id": pub.pub_id, "name": pub.name, "type": pub.type,
                "country": pub.country, "region": pub.region, "homepage": pub.homepage,
                "domain": pub.domain, "score": pub.score, "tier_top": pub.tier_top,
                "interest_note": pub.interest_note, "background": pub.background,
            } if pub else None,
            "analysis": {
                "summary_one_line": an.summary_one_line,
                "key_facts": an.key_facts or [], "key_numbers": an.key_numbers or [],
                "entities": an.entities or [], "why_matters": an.why_matters,
                "potential_impact": an.potential_impact, "uncertainties": an.uncertainties,
                "evidence_quotes": an.evidence_quotes or [],
                "importance_score": an.importance_score, "score_reason": an.score_reason,
                "dimensions": {"impact_scope": an.impact_scope, "novelty": an.novelty,
                               "evidence_value": an.evidence_value,
                               "long_term_impact": an.long_term_impact,
                               "uniqueness": an.uniqueness, "timeliness": an.timeliness,
                               "user_relevance": an.user_relevance},
                "confidence": an.confidence, "needs_verification": an.needs_verification,
                "category": an.category, "topics": an.topics or [],
                "classification_reason": an.classification_reason,
                "model": an.model, "prompt_version": an.prompt_version,
                "analyzed_at": iso(an.analyzed_at),
                "tokens_in": an.tokens_in, "tokens_out": an.tokens_out, "cost_usd": an.cost_usd,
            } if an else None,
            "related": related,
        })
    return out


@router.get("/search")
def search(q: str = Query(..., min_length=1), limit: int = Query(30, ge=1, le=100),
           domain: str | None = None, tier: str | None = None):
    ids, method = _search_article_ids(q, limit=limit * 3)
    if not ids:
        return {"query": q, "total": 0, "items": [], "method": method}
    with session_scope() as s:
        base = _base_query().where(Article.article_id.in_(ids))
        base = _apply_filters(base, domain=domain, tier=tier)
        rows = s.execute(base.limit(limit * 3)).all()
        order = {aid: i for i, aid in enumerate(ids)}
        rows.sort(key=lambda r: order.get(r[0].article_id, 999))
        items = [article_card(a, an, pub, st) for a, an, pub, st in rows[:limit]]
    return {"query": q, "total": len(items), "items": items,
            "method": method, "highlight": True}


@router.get("/dashboard")
def dashboard():
    now = datetime.now(timezone.utc)
    day_start = now - timedelta(hours=24)
    with session_scope() as s:
        total = s.execute(select(func.count()).select_from(Article)).scalar_one()
        last24 = s.execute(select(func.count()).select_from(Article)
                           .where(Article.collected_at >= day_start)).scalar_one()
        pub24 = s.execute(select(func.count()).select_from(Article)
                          .where(Article.published_at >= day_start)).scalar_one()
        analyzed = s.execute(select(func.count()).select_from(ArticleAnalysis)).scalar_one()
        subs = s.execute(select(func.count()).select_from(Subscription)
                         .where(Subscription.enabled.is_(True))).scalar_one()
        dom = s.execute(select(Article.primary_domain, func.count())
                        .where(Article.collected_at >= day_start)
                        .group_by(Article.primary_domain)
                        .order_by(func.count().desc()).limit(12)).all()
        top = s.execute(select(Article, ArticleAnalysis, Publisher)
                        .join(ArticleAnalysis, ArticleAnalysis.article_id == Article.article_id)
                        .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                        .where(Article.duplicate_of.is_(None),
                               ArticleAnalysis.importance_score.isnot(None))
                        .order_by(ArticleAnalysis.importance_score.desc())
                        .limit(12)).all()
        recent = s.execute(select(Article, ArticleAnalysis, Publisher)
                           .outerjoin(ArticleAnalysis,
                                      ArticleAnalysis.article_id == Article.article_id)
                           .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                           .where(Article.duplicate_of.is_(None))
                           .order_by(Article.collected_at.desc()).limit(12)).all()
        unread = s.execute(select(func.count()).select_from(UserArticleState)
                           .where(UserArticleState.read.is_(False))).scalar_one()
        starred = s.execute(select(func.count()).select_from(UserArticleState)
                            .where(UserArticleState.starred.is_(True))).scalar_one()
        with_body = s.execute(select(func.count()).select_from(Article)
                              .where(Article.extraction_status == "ok")).scalar_one()
    return {
        "generated_at": now.isoformat(),
        "counts": {"articles": total, "last_24h_collected": last24,
                   "last_24h_published": pub24, "analyzed": analyzed,
                   "active_subscriptions": subs, "unread": unread, "starred": starred,
                   "full_text_ok": with_body},
        "domains_24h": [{"domain": d or "未分类", "count": c} for d, c in dom],
        "top_importance": [article_card(a, an, p, None) for a, an, p in top],
        "recent": [article_card(a, an, p, None) for a, an, p in recent],
    }
