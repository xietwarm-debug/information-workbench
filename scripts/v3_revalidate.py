#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3_revalidate.py —— 用当前规则重新校验既有"自动合并"关联

背景：周期守卫（不同月份/季度）与完整版本守卫（1.99.1 vs 1.99.0）是后加的，
之前靠"批量发布/标题一致/版本号"规则合并进来的关联需要用新规则复核一遍。
规则不再成立的关联 → 拆出，并重新交给聚类判定。
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select                                        # noqa: E402

from app.db import raw_connect, session_scope                        # noqa: E402
from app.event_models import Event, EventArticle, EventHistory       # noqa: E402
from app.events import cluster as ev_cluster                         # noqa: E402
from app.events import matching as ev_matching                       # noqa: E402

AUTO_RULES = ("批量发布", "标题几乎完全一致", "同一版本号", "规则高分自动合并")


def main() -> int:
    con = raw_connect()
    try:
        rows = con.execute("""SELECT ea.id, ea.event_id, ea.article_id, ea.match_reason
                              FROM event_articles ea
                              WHERE ea.match_reason LIKE '%批量发布%'
                                 OR ea.match_reason LIKE '%标题几乎完全一致%'
                                 OR ea.match_reason LIKE '%同一版本号%'""").fetchall()
    finally:
        con.close()
    print("待复核的自动合并关联:", len(rows))
    detached = []
    for r in rows:
        rid, eid, aid, reason = r[0], r[1], r[2], (r[3] or "")
        with session_scope() as s:
            e = s.execute(select(Event).where(Event.event_id == eid)).scalars().first()
            other = s.execute(select(EventArticle).where(
                EventArticle.event_id == eid,
                EventArticle.article_id != aid)).scalars().first()
            if e is None:
                continue
            ev_title = e.title_original or e.title_zh or ""
        # 用新守卫直接判断：周期冲突 / 版本冲突 都不允许自动合并
        a_title = ""
        with session_scope() as s:
            from app.models import Article
            a = s.get(Article, aid)
            a_title = (a.original_title or a.title_zh or "") if a else ""
        if ev_matching.period_conflict(a_title, ev_title) or \
                ev_matching.version_conflict(a_title, ev_title):
            detached.append((rid, eid, aid, reason[:60], a_title[:60], ev_title[:60]))
            with session_scope() as s:
                ea = s.get(EventArticle, rid)
                if ea is not None:
                    s.delete(ea)
                    s.add(EventHistory(event_id=eid, field="revalidate",
                                       old_value=str(aid), new_value=None,
                                       reason="周期/版本守卫：该关联不再成立，已拆出", actor="system"))
    print("拆出:", len(detached))
    for d in detached:
        print("  ", d)
    affected = sorted({d[1] for d in detached})
    for eid in affected:
        ev_cluster.recompute_event_stats(eid)
    arts = sorted({d[2] for d in detached})
    if arts:
        r = ev_cluster.cluster_batch(arts, use_ai=True)
        print("重新判定:", {k: v for k, v in r.items() if k != "errors"})
    print("done", datetime.now(timezone.utc).isoformat())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
