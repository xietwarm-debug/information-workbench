"""
assess_service.py —— 把时间模型 / 语言识别 / 价值评估落到数据库

三个用法：
1. 采集入库时调用 `assess_one()` 计算新字段（轻量、纯规则）；
2. 存量数据用 `reprocess()` 批量回填（可断点续跑，带进度记录）；
3. 首页与简报用 `load_candidates()` 取候选并按 value.homepage_gate() 过滤。
"""
from __future__ import annotations

import json
import time
from collections import Counter
from datetime import datetime, timezone

from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from ..db import session_scope
from ..models import Article, Channel, Endpoint, Publisher, Subscription
from . import lang as lang_mod
from . import time_model, value

PROGRESS_FILE = None  # 由 reprocess() 注入（settings.data_dir / reprocess_progress.json）

# 规则重评估**永远不覆盖**的字段集合（AI 深度/基础分析写入后会被锁定）
AI_PROTECTED_FIELDS = {"content_kind", "value_tier", "primary_domain", "secondary_domains",
                       "topic_tags", "global_importance", "domain_importance",
                       "title_zh", "summary_zh"}


def _ai_locked(art) -> set[str]:
    """返回该文章被 AI 锁定、规则层不得改写的字段名"""
    if not getattr(art, "ai_verified", False):
        return set()
    raw = getattr(art, "ai_fields_locked", None) or ""
    locked = {x.strip() for x in raw.split(",") if x.strip()}
    return locked & AI_PROTECTED_FIELDS


def _publisher_info(s: Session, pub_id: str | None) -> tuple[str | None, str | None, float | None,
                                                           str | None]:
    if not pub_id:
        return None, None, None, None
    p = s.get(Publisher, pub_id)
    if p is None:
        return None, None, None, None
    return p.name, p.type, p.score, p.domain


def _channel_domain(s: Session, ch_id: str | None) -> str | None:
    if not ch_id:
        return None
    c = s.get(Channel, ch_id)
    return c.domain if c else None


def _collector_of(s: Session, ep_id: str | None) -> str | None:
    """真实采集器标识：优先取订阅上配置的适配器名（v0.2.0 曾误用 adapter_hint 自由文本）"""
    if not ep_id:
        return None
    sub = s.execute(select(Subscription).where(Subscription.ep_id == ep_id)).scalars().first()
    if sub is not None and sub.collector == "api":
        return "api:" + (sub.adapter or "").strip().lower() if sub.adapter else "api"
    ep = s.get(Endpoint, ep_id)
    if ep is None:
        return None
    return ep.kind


def _relation_group_sizes(s: Session) -> dict[str, int]:
    rows = s.execute(select(Article.relation_group, func.count())
                     .where(Article.relation_group.isnot(None))
                     .group_by(Article.relation_group)).all()
    return {g: n for g, n in rows}


def assess_one(article: Article, *, publisher_name: str | None, publisher_type: str | None,
               publisher_score: float | None, publisher_domain: str | None,
               channel_domain: str | None, collector: str | None,
               relation_group_size: int = 1, now: datetime | None = None) -> dict:
    """计算并返回需要写回的文章字段（不直接写库，便于测试与批量）"""
    text_for_lang = (article.clean_content or "")[:4000]
    lr = lang_mod.detect(text_for_lang, title=article.original_title or "")
    state, reason = time_model.compute_time_state(
        published_at=article.published_at, updated_at=article.updated_at,
        collected_at=article.collected_at, ingested_at=article.discovered_at,
        scheduled_publish=getattr(article, "scheduled_publish_at", None), now=now)
    a = value.assess(title=article.original_title or "", body=article.clean_content or "",
                     published_at=article.published_at, time_state=state,
                     source_tier=article.source_tier, publisher_type=publisher_type,
                     publisher_score=publisher_score, collector=collector,
                     channel_content_type=article.content_type,
                     relation_group_size=relation_group_size,
                     extraction_status=article.extraction_status or "ok",
                     url_hint=article.original_url,
                     publisher_domain=publisher_domain, channel_domain=channel_domain, now=now)
    return {
        "content_kind": a.content_kind,
        "value_tier": a.value_tier,
        "global_importance": round(a.global_importance, 1),
        "domain_importance": round(a.domain_importance, 1),
        "completeness": round(a.completeness, 1),
        "rule_confidence": round(a.confidence, 2),
        "assess_method": "rule",
        "assessed_at": datetime.now(timezone.utc),
        "time_state": state,
        "time_state_reason": reason[:300],
        "lang_method": lr.method,
        "lang_confidence": round(lr.confidence, 2),
        "publisher_domain": publisher_domain,
        "channel_domain": channel_domain,
        # 内容驱动的一级领域 + 多标签（不再简单继承机构领域）
        "primary_domain": a.content_domain or publisher_domain,
        "secondary_domains": ",".join(a.content_domains)[:300] or None,
        "domain_method": a.domain_method,
        "domain_confidence": a.domain_confidence,
        "topic_tags": ",".join(a.topic_tags)[:300] or None,
        "original_language": lr.lang or "UNKNOWN",   # 覆盖 v0.2.0 的错误默认值
        "_value_detail": a.as_dict(),
    }


def assess_article_id(article_id: int, now: datetime | None = None) -> dict | None:
    with session_scope() as s:
        art = s.get(Article, article_id)
        if art is None:
            return None
        name, ptype, pscore, pdom = _publisher_info(s, art.pub_id)
        cdom = _channel_domain(s, art.ch_id)
        col = _collector_of(s, art.ep_id)
        sizes = _relation_group_sizes(s) if art.relation_group else {}
        fields = assess_one(art, publisher_name=name, publisher_type=ptype,
                            publisher_score=pscore, publisher_domain=pdom,
                            channel_domain=cdom, collector=col,
                            relation_group_size=sizes.get(art.relation_group or "", 1), now=now)
        detail = fields.pop("_value_detail")
        locked = _ai_locked(art)
        kept = [k for k in fields if k in locked]
        for k, v in fields.items():
            if k in locked:
                continue          # AI 已验证过的字段，规则重算不得覆盖
            setattr(art, k, v)
        art.source_metadata = dict(art.source_metadata or {}, value_detail=detail)
        return {"article_id": article_id,
                "ai_locked_skipped": kept,
                **{k: v for k, v in fields.items() if k != "assessed_at" and k not in locked}}


def reprocess(limit: int | None = None, only_missing: bool = True, batch: int = 200,
              progress_path=None) -> dict:
    """批量回填/重算（断点续跑）"""
    started = time.time()
    done = 0
    updated = 0
    tier_counter: Counter = Counter()
    state_counter: Counter = Counter()
    lang_counter: Counter = Counter()
    last_id = 0
    prog_path = progress_path
    if prog_path and prog_path.exists():
        try:
            st = json.loads(prog_path.read_text(encoding="utf-8"))
            last_id = int(st.get("last_article_id") or 0)
        except (json.JSONDecodeError, ValueError):
            last_id = 0
    while True:
        with session_scope() as s:
            q = select(Article).where(Article.article_id > last_id).order_by(Article.article_id)
            if only_missing:
                q = q.where(Article.assessed_at.is_(None))
            rows = list(s.execute(q.limit(batch)).scalars())
            if not rows:
                break
            sizes = _relation_group_sizes(s)
            pub_cache: dict[str, tuple] = {}
            for art in rows:
                if art.pub_id not in pub_cache:
                    pub_cache[art.pub_id] = _publisher_info(s, art.pub_id)
                name, ptype, pscore, pdom = pub_cache[art.pub_id]
                fields = assess_one(
                    art, publisher_name=name, publisher_type=ptype, publisher_score=pscore,
                    publisher_domain=pdom, channel_domain=_channel_domain(s, art.ch_id),
                    collector=_collector_of(s, art.ep_id),
                    relation_group_size=sizes.get(art.relation_group or "", 1))
                detail = fields.pop("_value_detail")
                locked = _ai_locked(art)
                for k, v in fields.items():
                    if k in locked:
                        continue      # 已被 AI 验证的结论不覆盖
                    setattr(art, k, v)
                art.source_metadata = dict(art.source_metadata or {}, value_detail=detail)
                tier_counter[art.value_tier] += 1
                state_counter[fields["time_state"]] += 1
                lang_counter[fields["original_language"]] += 1
                updated += 1
                last_id = art.article_id
                done += 1
                if limit and done >= limit:
                    break
        if prog_path:
            prog_path.write_text(json.dumps({"last_article_id": last_id, "done": done,
                                             "updated_at": datetime.now(timezone.utc).isoformat()},
                                            ensure_ascii=False), encoding="utf-8")
        if limit and done >= limit:
            break
    return {
        "processed": done, "updated": updated,
        "by_tier": dict(tier_counter), "by_time_state": dict(state_counter),
        "by_language": dict(lang_counter),
        "elapsed_sec": round(time.time() - started, 1), "last_article_id": last_id,
    }


def load_candidates(window_start: datetime, window_end: datetime, limit: int = 400,
                    include_unknown_date: bool = True) -> list[dict]:
    """取首页候选（按全球重要性降序，含门槛所需字段）

    include_unknown_date：查看"今天"时把发布时间未知的内容也纳入候选（它们进"尚待判断"区）；
    查看历史某一天时传 False —— 那一天并不包含这些内容，否则每个历史日都会出现同样的未知条目。
    """
    with session_scope() as s:
        cond = and_(Article.published_at >= window_start.replace(tzinfo=None),
                    Article.published_at < window_end.replace(tzinfo=None))
        if include_unknown_date:
            cond = or_(cond, Article.published_at.is_(None))
        rows = s.execute(
            select(Article, Publisher)
            .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
            .where(Article.duplicate_of.is_(None))
            .where(Article.processing_status != "FILTERED")
            .where(Article.time_state.in_(("NEW", "UPDATED", "BACKFILL", "UNKNOWN_DATE",
                                           "FUTURE_DATE", "DATE_CONFLICT")))
            .where(cond)
            .order_by(Article.global_importance.desc().nullslast(),
                      Article.published_at.desc().nullslast())
            .limit(limit)).all()
        out = []
        for a, p in rows:
            out.append({
                "article_id": a.article_id, "pub_id": a.pub_id,
                "publisher": (p.name if p else None),
                "title": a.original_title, "title_zh": a.title_zh,
                "summary": a.summary_zh or "",
                "primary_domain": a.primary_domain, "content_kind": a.content_kind,
                "value_tier": a.value_tier, "global_importance": a.global_importance,
                "domain_importance": a.domain_importance, "confidence": a.rule_confidence,
                "completeness": a.completeness, "time_state": a.time_state,
                "time_state_reason": a.time_state_reason,
                "published_at": a.published_at.isoformat() if a.published_at else None,
                "collected_at": a.collected_at.isoformat() if a.collected_at else None,
                "relation_group": a.relation_group, "duplicate_of": a.duplicate_of,
                "source_tier": a.source_tier, "language": a.original_language,
                "extraction_status": a.extraction_status,
                "url": a.original_url,
            })
        return out
