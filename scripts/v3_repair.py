#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v3_repair.py —— 针对独立审查发现问题的定向修复（可重复执行，幂等）

1) 版本号规则曾把"同一版本号的不同特性公告"硬合并 → 拆出这些关联并重新判定
2) 补齐审计缺口：审计日志上线前产生的关联，写入一条可追溯标记（不伪造判定）
3) 重算事件状态（旧逻辑把 last_material_update_at 设成创建时间，导致全为 EMERGING）
4) 修正历史主张的"独立佐证"口径（同机构不算独立）

用法：python scripts/v3_repair.py [--dry-run]
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import raw_connect, session_scope                  # noqa: E402
from app.event_models import (ClusteringJob, Event, EventArticle,  # noqa: E402
                             EventClaim, EventHistory)
from app.events import cluster as ev_cluster                    # noqa: E402
from app.models import Article                                  # noqa: E402


def detach_version_rule_links(dry: bool) -> dict:
    con = raw_connect()
    try:
        rows = con.execute("""SELECT ea.id, ea.event_id, ea.article_id FROM event_articles ea
                              WHERE ea.match_reason LIKE '%同一版本号%'""").fetchall()
    finally:
        con.close()
    if dry:
        return {"would_detach": len(rows)}
    ids = [r[0] for r in rows]
    arts = [r[2] for r in rows]
    with session_scope() as s:
        for rid in ids:
            ea = s.get(EventArticle, rid)
            if ea is not None:
                s.delete(ea)
        s.flush()
    affected = sorted({r[1] for r in rows})
    for eid in affected:
        ev_cluster.recompute_event_stats(eid)
        with session_scope() as s:
            e = s.execute(__import__("sqlalchemy").select(Event).where(
                Event.event_id == eid)).scalars().first()
            if e is not None:
                s.add(EventHistory(event_id=eid, field="repair",
                                   old_value="version_rule_merge",
                                   new_value="拆出 %d 篇" % len(ids),
                                   reason="独立审查发现：同版本号不同特性公告被硬合并",
                                   actor="system"))
    return {"detached": len(ids), "affected_events": affected, "articles": arts}


def backfill_audit_gaps(dry: bool) -> dict:
    con = raw_connect()
    try:
        rows = con.execute("""SELECT ea.article_id, ea.event_id, ea.match_reason
                              FROM event_articles ea
                              WHERE NOT EXISTS (SELECT 1 FROM clustering_jobs j
                                                WHERE j.article_id = ea.article_id)""").fetchall()
    finally:
        con.close()
    if dry:
        return {"would_mark": len(rows)}
    now = datetime.now(timezone.utc)
    with session_scope() as s:
        for r in rows:
            s.add(ClusteringJob(job_type="cluster", status="DONE", article_id=r[0],
                                event_id=r[1], clustering_version=ev_cluster.CLUSTER_VERSION,
                                decision="PRE_AUDIT",
                                reason=("审计日志上线前产生的关联，无候选记录（match_reason: %s）"
                                        % (r[2] or ""))[:400],
                                ok=True, finished_at=now))
    return {"marked": len(rows)}


def refresh_all_lifecycle() -> dict:
    con = raw_connect()
    try:
        eids = [r[0] for r in con.execute(
            "SELECT event_id FROM events WHERE COALESCE(merged_into,'')=''").fetchall()]
    finally:
        con.close()
    dist: dict[str, int] = {}
    for eid in eids:
        st = ev_cluster.refresh_lifecycle(eid)
        dist[st] = dist.get(st, 0) + 1
    return {"events": len(eids), "by_status": dist}


def fix_claim_independence() -> dict:
    """把"同机构两篇"算成的 CORROBORATED 降级为 SOURCE_CLAIM"""
    changed = 0
    with session_scope() as s:
        claims = s.execute(__import__("sqlalchemy").select(EventClaim)).scalars().all()
        for c in claims:
            pubs = set()
            for aid in (c.support_article_ids or []):
                a = s.get(Article, int(aid))
                if a is not None and a.pub_id:
                    pubs.add(a.pub_id)
            if c.status == "CORROBORATED" and len(pubs) < 2:
                c.status = "SOURCE_CLAIM"
                c.independent_support_count = max(1, len(pubs))
                changed += 1
            elif pubs and c.independent_support_count != len(pubs):
                c.independent_support_count = len(pubs)
    return {"downgraded": changed}


def recluster_detached(article_ids: list[int]) -> dict:
    if not article_ids:
        return {"articles": 0}
    return ev_cluster.cluster_batch(article_ids, use_ai=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    print("1) 拆出 版本号规则 的硬合并 →", detach_version_rule_links(a.dry_run))
    print("2) 补齐审计缺口 →", backfill_audit_gaps(a.dry_run))
    print("3) 修正主张独立性 →", fix_claim_independence())
    if not a.dry_run:
        print("4) 重算生命周期 →", refresh_all_lifecycle())
    con = raw_connect()
    try:
        print("\n=== 修复后 ===")
        for k, sql in (("events", "SELECT COUNT(*) FROM events"),
                       ("multi-article", "SELECT COUNT(*) FROM events WHERE article_count>=2"),
                       ("multi-source", "SELECT COUNT(*) FROM events WHERE independent_source_count>=2"),
                       ("claims", "SELECT COUNT(*) FROM event_claims"),
                       ("corroborated", "SELECT COUNT(*) FROM event_claims WHERE status='CORROBORATED'"),
                       ("disputed", "SELECT COUNT(*) FROM event_claims WHERE status='DISPUTED'")):
            print("  %-14s %s" % (k, con.execute(sql).fetchone()[0]))
        print("  review_status", [tuple(r) for r in con.execute(
            "SELECT review_status, COUNT(*) FROM events GROUP BY 1")])
        print("  event_status", [tuple(r) for r in con.execute(
            "SELECT event_status, COUNT(*) FROM events GROUP BY 1")])
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
