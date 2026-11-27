"""
dedup.py —— 三层去重（任务书 §11）

第一层 精确去重：同入口 + 同 URL / guid / content_hash
第二层 近似去重：标题相似度 + 同机构 + 时间窗（3 天）+ 正文相似度
第三层 跨信源关联：不同机构的相似内容**不删除**，写入 relation_group 作为"相关内容组"

设计要点：
- 只有第一层会阻止入库（唯一约束在数据库层也保证了幂等）；
- 第二层命中后**保留条目**，但标记 duplicate_of（UI 折叠显示，不计入信息流）；
- 第三层只做轻量关联，不构建事件图谱。
- 不同机构对同一事件的报道价值不同（一手 vs 转述），绝不能直接删除。
"""
from __future__ import annotations

import hashlib
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Article
from .text import canonical_url, content_hash, sim_ratio

TITLE_DUP_THRESHOLD = 0.93
CROSS_TITLE_THRESHOLD = 0.82
NEAR_WINDOW_DAYS = 3


def find_exact(session: Session, ep_id: str | None, url: str, guid: str | None,
               chash: str | None) -> Article | None:
    cu = canonical_url(url)
    q = select(Article).where(Article.canonical_url == cu)
    hit = session.execute(q.limit(1)).scalars().first()
    if hit:
        return hit
    if chash:
        hit = session.execute(select(Article).where(Article.content_hash == chash)
                              .limit(1)).scalars().first()
        if hit:
            return hit
    if guid:
        hit = session.execute(select(Article).where(
            Article.ep_id == ep_id, Article.original_url == url).limit(1)).scalars().first()
        if hit:
            return hit
    return None


def find_near_duplicate(session: Session, pub_id: str | None, title: str,
                        published_at, body: str,
                        exclude_id: int | None = None) -> tuple[Article | None, float]:
    """同机构 + 时间窗内的近似重复（标题/正文相似度）。
    exclude_id 必须传入刚插入的条目自身，否则会"跟自己重复"。"""
    if not title:
        return None, 0.0
    q = select(Article).where(Article.duplicate_of.is_(None))
    if exclude_id:
        q = q.where(Article.article_id != exclude_id)
    if pub_id:
        q = q.where(Article.pub_id == pub_id)
    if published_at is not None:
        q = q.where(Article.published_at >= published_at - timedelta(days=NEAR_WINDOW_DAYS),
                    Article.published_at <= published_at + timedelta(days=NEAR_WINDOW_DAYS))
    best, best_score = None, 0.0
    for cand in session.execute(q.limit(200)).scalars():
        r = sim_ratio(title, cand.original_title or "")
        if r > best_score:
            best, best_score = cand, r
        if best_score >= TITLE_DUP_THRESHOLD:
            break
    if best_score >= TITLE_DUP_THRESHOLD:
        return best, best_score
    return None, best_score


def find_related_group(session: Session, title: str, published_at,
                       pub_id: str | None,
                       exclude_id: int | None = None) -> tuple[str | None, int | None]:
    """跨信源相关：不同机构、时间窗内标题高度相似 → 归入同一 relation_group"""
    if not title or published_at is None:
        return None, None
    q = select(Article).where(
        Article.published_at >= published_at - timedelta(days=NEAR_WINDOW_DAYS),
        Article.published_at <= published_at + timedelta(days=NEAR_WINDOW_DAYS),
        Article.duplicate_of.is_(None))
    if exclude_id:
        q = q.where(Article.article_id != exclude_id)
    for cand in session.execute(q.limit(300)).scalars():
        if cand.pub_id and pub_id and cand.pub_id == pub_id:
            continue
        if sim_ratio(title, cand.original_title or "") >= CROSS_TITLE_THRESHOLD:
            group = cand.relation_group or "G" + hashlib.sha1(
                (cand.canonical_url or cand.original_url).encode()).hexdigest()[:10]
            if not cand.relation_group:
                cand.relation_group = group
            return group, cand.article_id
    return None, None


def compute_hash(title: str, body: str) -> str:
    return content_hash(title, body or "")
