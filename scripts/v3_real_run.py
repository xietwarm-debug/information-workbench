#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v3_real_run.py —— v0.3 真实运行验收（一次跑完，产物全部落 evidence/v0.3/）

步骤（对应任务书 §24）：
  1. 历史高价值文章事件识别（若尚未完成，按需补跑）
  2. 事件档案富化：事实主张提取 + AI 档案摘要（预算内，只做高价值事件）
  3. 增量演示：把"未聚类文章"当作新到达文章 → 匹配已有事件 / 新建事件 / 识别实质进展
  4. 事件级简报生成
  5. 事件 Markdown 导出（Obsidian）
  6. 汇总真实统计并落盘

用法：
  python scripts/v3_real_run.py --enrich 40 --incremental 15 --brief --export
  python scripts/v3_real_run.py --skip-enrich --brief --export
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import raw_connect                                    # noqa: E402
from app.events import brief as ev_brief                           # noqa: E402
from app.events import cluster as ev_cluster                       # noqa: E402
from app.events import dossier as ev_dossier                       # noqa: E402
from app.events import export as ev_export                         # noqa: E402
from app.events import service as ev_service                       # noqa: E402

OUT = ROOT / "evidence" / "v0.3"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def top_events(limit: int) -> list[str]:
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT event_id FROM events WHERE COALESCE(merged_into,'')=''
            ORDER BY COALESCE(global_importance,0) DESC, COALESCE(article_count,0) DESC
            LIMIT ?""", (int(limit),)).fetchall()
        return [r[0] for r in rows]
    finally:
        con.close()


def enrich(limit: int) -> dict:
    """事实主张 + 档案摘要（只做高价值事件，预算内）"""
    ids = top_events(limit)
    report = {"events": len(ids), "claims_ok": 0, "claims_written": 0, "digest_ok": 0,
              "credits": 0.0, "errors": [], "items": []}
    for i, eid in enumerate(ids, 1):
        t0 = time.time()
        c = ev_dossier.extract_claims_for_event(eid)
        d = ev_dossier.digest(eid)
        cr = (c.get("credits") or 0.0) + (d.get("credits") or 0.0)
        report["credits"] += cr
        if c.get("ok"):
            report["claims_ok"] += 1
            report["claims_written"] += c.get("written", 0)
        else:
            report["errors"].append({"event_id": eid, "stage": "claims",
                                     "error": c.get("error"), "message": c.get("message")})
        if d.get("ok"):
            report["digest_ok"] += 1
        else:
            report["errors"].append({"event_id": eid, "stage": "digest",
                                     "error": d.get("error"), "message": d.get("message")})
        report["items"].append({"event_id": eid, "claims": c.get("total"),
                                "claims_written": c.get("written"),
                                "digest_ok": d.get("ok"), "credits": round(cr, 4),
                                "elapsed_s": round(time.time() - t0, 1)})
        print("  enrich %d/%d %s claims=%s(+%s) digest=%s cr=%.2f"
              % (i, len(ids), eid, c.get("total"), c.get("written"), d.get("ok"), cr),
              flush=True)
    report["credits"] = round(report["credits"], 3)
    return report


def incremental(limit: int) -> dict:
    """增量演示：未聚类文章当作"新到达" → 匹配/新建/进展"""
    con = raw_connect()
    try:
        before = {
            "events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "links": con.execute("SELECT COUNT(*) FROM event_articles").fetchone()[0],
            "updates": con.execute("SELECT COUNT(*) FROM event_updates").fetchone()[0],
        }
    finally:
        con.close()
    ids = ev_cluster.eligible_article_ids(limit=limit)
    if not ids:
        return {"skipped": "没有未聚类文章可用于增量演示", "before": before}
    r = ev_cluster.cluster_batch(ids, use_ai=True)
    con = raw_connect()
    try:
        after = {
            "events": con.execute("SELECT COUNT(*) FROM events").fetchone()[0],
            "links": con.execute("SELECT COUNT(*) FROM event_articles").fetchone()[0],
            "updates": con.execute("SELECT COUNT(*) FROM event_updates").fetchone()[0],
        }
    finally:
        con.close()
    return {"articles": len(ids), "batch": {k: v for k, v in r.items() if k != "errors"},
            "before": before, "after": after,
            "delta": {k: after[k] - before[k] for k in before},
            "errors": r.get("errors", [])[:5]}


def multi_article_report(limit: int = 200) -> dict:
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT e.event_id, e.title_zh, e.article_count, e.independent_source_count,
                   e.material_update_count, e.claim_count, e.global_importance,
                   e.primary_domain, e.event_type, e.event_status, e.occurred_precision,
                   (SELECT COUNT(DISTINCT ea.article_id) FROM event_articles ea
                     WHERE ea.event_id = e.event_id) AS arts
            FROM events e WHERE COALESCE(e.merged_into,'')=''
            ORDER BY e.article_count DESC, COALESCE(e.global_importance,0) DESC
            LIMIT ?""", (int(limit),)).fetchall()
        return {"items": [dict(r) for r in rows]}
    finally:
        con.close()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--enrich", type=int, default=0)
    ap.add_argument("--skip-enrich", action="store_true")
    ap.add_argument("--incremental", type=int, default=0)
    ap.add_argument("--brief", action="store_true")
    ap.add_argument("--export", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict = {"started_at": _now(), "stats_before": ev_service.stats()}

    if a.enrich and not a.skip_enrich:
        print("== 1) 事件档案富化 ==", flush=True)
        report["enrich"] = enrich(a.enrich)

    if a.incremental:
        print("== 2) 增量更新演示 ==", flush=True)
        report["incremental"] = incremental(a.incremental)

    if a.brief:
        print("== 3) 事件级简报 ==", flush=True)
        day = datetime.now().strftime("%Y-%m-%d")
        report["brief"] = ev_brief.build_event_brief(day, window_hours=24 * 7, ai=True)
        print("   brief:", report["brief"].get("ai_status"),
              report["brief"].get("stats"), flush=True)

    if a.export:
        print("== 4) Obsidian 事件档案导出 ==", flush=True)
        out = ROOT / "data" / "runtime" / "exports" / "obsidian"
        report["export"] = ev_export.export_events(None, out_dir=out, limit=0)
        print("   exported:", report["export"].get("exported"), flush=True)

    report["stats_after"] = ev_service.stats()
    report["multi_article"] = multi_article_report(60)
    report["finished_at"] = _now()
    path = OUT / "real_run.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
    print("\n=== 真实运行汇总 ===")
    sa = report["stats_after"]
    print("事件 %s｜多来源 %s｜有进展 %s｜已归入事件文章 %s｜主张 %s｜未读关注 %s"
          % (sa["events"], sa["events_multi_source"], sa["events_with_updates"],
             sa["articles_clustered"], sa["claims"], sa["following"]))
    print("聚类花费 %.3f credits｜任务 %s 次" % (sa["clustering_credits"], sa["clustering_jobs"]))
    print("报告：", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
