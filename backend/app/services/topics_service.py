"""
topics_service.py —— 关注主题的可解释规则匹配

首版只用规则（任务书 §15 允许）：
  include_keywords（任一命中，支持中英文，标题权重更高）
  exclude_keywords（任一命中即排除）
  domains / regions / pub_ids（限定范围）
命中原因写入 topic_matches.reason，用户可以看到"为什么这条被匹配到"。
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import session_scope
from ..models import Article, ArticleAnalysis, Publisher, Topic, TopicMatch


def _norm(s: str) -> str:
    return (s or "").lower()


def match_score(topic: Topic, title: str, body: str) -> tuple[bool, str]:
    inc = [k for k in (topic.include_keywords or []) if str(k).strip()]
    exc = [k for k in (topic.exclude_keywords or []) if str(k).strip()]
    t, b = _norm(title), _norm(body)
    for k in exc:
        kk = _norm(k)
        if kk and (kk in t or kk in b):
            return False, "命中排除词：%s" % k
    if not inc:
        return True, "无包含词限制（按领域/信源筛选）"
    hits = []
    for k in inc:
        kk = _norm(k)
        if not kk:
            continue
        if kk in t:
            hits.append("%s(标题)" % k)
        elif kk in b:
            hits.append("%s(正文)" % k)
    if hits:
        return True, "命中：" + "、".join(hits[:4])
    return False, ""


def run_topic_matching(topic_id: int | None = None, days: int = 7) -> dict:
    """对最近 N 天的信息跑一次主题匹配（幂等：唯一约束 topic_id+article_id）"""
    since = datetime.now(timezone.utc) - timedelta(days=days)
    matched = 0
    with session_scope() as s:
        tq = select(Topic).where(Topic.enabled.is_(True))
        if topic_id:
            tq = tq.where(Topic.id == topic_id)
        topics = list(s.execute(tq).scalars())
        if not topics:
            return {"topics": 0, "matched": 0}
        arts = s.execute(select(Article, Publisher)
                         .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
                         .where(Article.duplicate_of.is_(None))
                         .where((Article.published_at >= since) | (Article.collected_at >= since))
                         .limit(3000)).all()
        existing = {(tm.topic_id, tm.article_id) for tm in
                    s.execute(select(TopicMatch)).scalars().all()}
        for t in topics:
            for a, pub in arts:
                if (t.id, a.article_id) in existing:
                    continue
                if t.domains and a.primary_domain not in t.domains:
                    continue
                if t.regions and (pub.region if pub else None) not in t.regions:
                    continue
                if t.pub_ids and a.pub_id not in t.pub_ids:
                    continue
                body = (a.clean_content or "")[:6000]
                ok, reason = match_score(t, a.original_title or "", body)
                if ok:
                    s.add(TopicMatch(topic_id=t.id, article_id=a.article_id, reason=reason[:300]))
                    matched += 1
    return {"topics": len(topics), "matched": matched}


def topic_feed(topic_id: int, limit: int = 30, page: int = 1) -> dict:
    with session_scope() as s:
        t = s.get(Topic, topic_id)
        if t is None:
            return {"items": [], "total": 0}
        rows = s.execute(
            select(TopicMatch, Article, ArticleAnalysis, Publisher)
            .join(Article, Article.article_id == TopicMatch.article_id)
            .outerjoin(ArticleAnalysis, ArticleAnalysis.article_id == Article.article_id)
            .outerjoin(Publisher, Publisher.pub_id == Article.pub_id)
            .where(TopicMatch.topic_id == topic_id)
            .order_by(Article.published_at.desc().nullslast())
            .offset((page - 1) * limit).limit(limit)).all()
        items = []
        from ..api.common import article_card
        for tm, a, an, pub in rows:
            card = article_card(a, an, pub, None)
            card["match_reason"] = tm.reason
            items.append(card)
        from sqlalchemy import func as _func
        total = s.execute(select(_func.count())
                          .select_from(TopicMatch)
                          .where(TopicMatch.topic_id == topic_id)).scalar_one()
    return {"topic": {"id": t.id, "name": t.name,
                      "include_keywords": t.include_keywords or [],
                      "exclude_keywords": t.exclude_keywords or [],
                      "domains": t.domains or [], "regions": t.regions or [],
                      "pub_ids": t.pub_ids or [], "enabled": t.enabled,
                      "note": t.note},
            "items": items, "total": total}
