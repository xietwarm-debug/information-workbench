"""
stage_g_extra_checks.py — Stage G 的三项"必须证明"的补充验证：

C1 同源转载不虚增独立信源（material_links / independence_summary）
C2 暂停来源后不再产生新的采集请求（enabled=0 → 调度器不认领）
C3 调度失败可恢复（记录失败 → 进入 backoff → 成功一次 → 回到 healthy 并推进 next_run_at）

全部为真实 DB 操作 + 真实调度器调用，不使用 mock。
"""
from __future__ import annotations

import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
sys.path.insert(0, str(REPO / "backend"))

OUT = REPO / "research/v0.6.1/records/stage_g_extra_checks.json"


def main() -> int:
    from sqlalchemy import func, select
    from app.db import session_scope
    from app.models import Article
    from app.registry.models import MaterialLink, RegistrySource, SourceHealth
    from app.registry import service as rsvc
    from app.registry import health_service
    from app.scheduler import registry_runner

    res: dict = {}

    # ---------- C1 独立性 ----------
    with session_scope() as s:
        links = s.execute(select(MaterialLink)).scalars().all()
        kinds: dict[str, int] = {}
        for l in links:
            kinds[l.link_kind] = kinds.get(l.link_kind, 0) + 1
        ind = rsvc.independence_summary(s)
        # 同一 material 被多源引用 = 转载；独立信源计数必须按机构口径，不按来源条目数
        multi = s.execute(
            select(MaterialLink.material_key, func.count(func.distinct(MaterialLink.source_id)))
            .group_by(MaterialLink.material_key)
            .having(func.count(func.distinct(MaterialLink.source_id)) > 1)).all()
        res["C1_independence"] = {
            "material_links": len(links),
            "link_kinds": kinds,
            "materials_cited_by_multiple_sources": len(multi),
            "naive_source_count": ind.get("naive_source_count"),
            "organization_count": ind.get("organization_count"),
            "primary_only_organization_count": ind.get("primary_only_organization_count"),
            "inflation_ratio": ind.get("inflation_ratio"),
            "note": "独立信源按 primary 机构计；索引/聚合/转载不计（link_kind=reprint 只留溯源边）",
        }

    # ---------- C2 暂停后不再请求 ----------
    with session_scope() as s:
        rows = s.execute(select(RegistrySource).where(RegistrySource.enabled.is_(True))
                         .order_by(RegistrySource.source_id)).scalars().all()
        paused_id = rows[0].source_id
        # 让所有启用来源都"到点"，这样 tick 一定会认领除暂停源以外的所有源
        for r in rows:
            r.next_run_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(minutes=5)
        rows[0].enabled = False
    before = _probe_count(paused_id)
    tick = registry_runner.run_due_sources(limit=12, deadline_seconds=180, concurrency=3)
    claimed = tick.get("claimed_ids") or []
    after = _probe_count(paused_id)
    res["C2_paused_source"] = {
        "source_id": paused_id, "claimed_in_tick": paused_id in claimed,
        "claimed_total": len(claimed), "claimed_others": [c for c in claimed if c != paused_id][:9],
        "probe_runs_before": before,
        "probe_runs_after": after, "new_requests_for_paused": after - before,
        "conclusion": "暂停源未被认领且零新增探测记录" if (paused_id not in claimed and after == before)
                      else "异常：暂停源仍被调度",
    }
    # 恢复启用，便于后续观察
    with session_scope() as s:
        row = s.get(RegistrySource, paused_id)
        row.enabled = True
        row.next_run_at = datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=30)

    # ---------- C3 失败 → 退避 → 恢复 ----------
    with session_scope() as s:
        row = s.execute(select(RegistrySource).where(RegistrySource.enabled.is_(True))
                        .order_by(RegistrySource.source_id.desc())).scalars().first()
        sid = row.source_id
        now = datetime.now(UTC).replace(tzinfo=None)
        for i in range(int(health_service._cfg().get('breaker_threshold') or 5) + 1):
            health_service.record_outcome(sid, ok=False, error_type="NETWORK",
                                          http_status=503, items=0, text_chars=0,
                                          date_coverage=None, observed_format=None,
                                          elapsed_ms=120, bytes_received=0, now=now,
                                          advance_next_run=True)
    with session_scope() as s:
        h = s.execute(select(SourceHealth).where(SourceHealth.source_id == sid)).scalars().first()
        row = s.get(RegistrySource, sid)
        res["C3_after_failures"] = {
            "source_id": sid, "consecutive_failures": h.consecutive_failures,
            "breaker_state": h.breaker_state, "backoff_level": h.backoff_level,
            "backoff_until": h.backoff_until.isoformat() if h.backoff_until else None,
            "status": row.status, "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
        }
        backoff_hours = None
        if h.backoff_until:
            backoff_hours = round((h.backoff_until - datetime.now(UTC).replace(tzinfo=None)).total_seconds() / 3600, 2)
    res["C3_after_failures"]["backoff_hours"] = backoff_hours

    # 让它"到点"，再成功一次
    with session_scope() as s:
        h = s.execute(select(SourceHealth).where(SourceHealth.source_id == sid)).scalars().first()
        h.backoff_until = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
        row = s.get(RegistrySource, sid)
        row.next_run_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
    with session_scope() as s:
        health_service.record_outcome(sid, ok=True, error_type=None, http_status=200,
                                      items=12, text_chars=900, date_coverage=0.8,
                                      observed_format="rss", elapsed_ms=300, bytes_received=8000,
                                      now=datetime.now(UTC).replace(tzinfo=None), advance_next_run=True)
    with session_scope() as s:
        h = s.execute(select(SourceHealth).where(SourceHealth.source_id == sid)).scalars().first()
        row = s.get(RegistrySource, sid)
        res["C3_after_recovery"] = {
            "consecutive_failures": h.consecutive_failures, "breaker_state": h.breaker_state,
            "status": row.status,
            "next_run_at": row.next_run_at.isoformat() if row.next_run_at else None,
            "recovers": bool(h.consecutive_failures == 0),
        }

    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2)[:2500])
    print("\nwritten:", OUT)
    return 0


def _probe_count(source_id: str) -> int:
    import sqlite3
    con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
    try:
        return con.execute("SELECT COUNT(*) FROM probe_runs WHERE source_id=?",
                           (source_id,)).fetchone()[0] + \
               con.execute("SELECT COUNT(*) FROM source_health_runs WHERE source_id=?",
                           (source_id,)).fetchone()[0] \
            if _has(con, "source_health_runs") else \
               con.execute("SELECT COUNT(*) FROM probe_runs WHERE source_id=?",
                           (source_id,)).fetchone()[0]
    finally:
        con.close()


def _has(con, name: str) -> bool:
    return con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name=?",
                       (name,)).fetchone() is not None


if __name__ == "__main__":
    raise SystemExit(main())
