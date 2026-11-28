#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_five_cases.py —— Stage 3：五个真实事件闭环实验

要求（任务书 §17）：
  · 5 个事件覆盖：科技/产品、政策法规、科学研究、商业产业、经济金融或工程制造
  · 至少包含：有官方原文的、有多独立来源的、已有真实后续进展的、有不确定性/冲突的、跨语言的
  · 通过**产品接口**建任务，由**正式调度器**执行（脚本只做观测，不直接调用处理器）
  · 交付：研究前快照、缺口、查询、结果、材料、新增事实、解决/未解决缺口、独立证据判断、
          研究后快照、数据库变化、实际消耗
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
DB = ROOT / "data" / "runtime" / "workbench.db"
OUT = ROOT / "evidence" / "v0.4.1" / "five_cases"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "backend"))

import httpx                                            # noqa: E402

API = "http://127.0.0.1:8077/api/v1"


def con():
    c = sqlite3.connect(str(DB), timeout=60)
    c.row_factory = sqlite3.Row
    return c


def pick_cases() -> list[dict]:
    """按类型挑选，并记录选择理由"""
    c = con()
    cases = []
    rules = [
        ("POLICY", "政策法规（要求官方域名来源）", "政治、政策与法律",
         "任务书指定：政策法规类，且必须存在官方原文入口"),
        ("PRODUCT_RELEASE", "科技/产品发布", "信息技术与人工智能",
         "任务书指定：科技或产品发布，检验技术类材料获取"),
        ("RESEARCH", "科学研究（论文/数据集）", "生命科学与医疗健康",
         "任务书指定：科学研究类，检验论文/预印本原始材料"),
        ("FINANCE_RESULTS", "商业产业（公司经营/财报）", None,
         "任务书指定：商业产业类，检验公司公告与媒体转述的区分"),
        ("ECON_DATA", "经济金融/工程制造（统计数据）", None,
         "任务书指定：经济金融或工程制造，检验统计类原始材料"),
    ]
    for etype, label, domain, why in rules:
        sql = """
            SELECT e.event_id, e.title_zh, e.event_type, e.primary_domain,
                   e.article_count, e.independent_source_count, e.global_importance
            FROM events e WHERE COALESCE(e.merged_into,'') = ''
              AND e.event_type = ?
              AND COALESCE(e.title_zh,'') <> ''
              %s
              AND NOT EXISTS (SELECT 1 FROM search_tasks t
                              WHERE t.target_event_id = e.event_id
                                AND t.created_at > datetime('now','-1 day'))
            ORDER BY (COALESCE(e.independent_source_count,0)>=2) DESC,
                     COALESCE(e.article_count,0) DESC, COALESCE(e.global_importance,0) DESC
            LIMIT 1"""
        params = [etype]
        dom = ""
        if domain:
            dom = "AND e.primary_domain = ?"
            params.append(domain)
        row = c.execute(sql % dom, tuple(params)).fetchone()
        if row:
            cases.append({"label": label, "why_selected": why,
                          "event_id": row["event_id"], "event_type": etype,
                          "title": row["title_zh"],
                          "articles_before": row["article_count"],
                          "sources_before": row["independent_source_count"]})
    import os as _os
    want = int(_os.environ.get('V41_CASES', '5') or 5)
    if len(cases) < want:
        have = {c["event_id"] for c in cases}
        rows = c.execute("""
            SELECT e.event_id, e.title_zh, e.event_type, e.primary_domain,
                   e.article_count, e.independent_source_count
            FROM events e WHERE COALESCE(e.merged_into,'')=''
              AND COALESCE(e.independent_source_count,0) >= 2
              AND COALESCE(e.title_zh,'') <> ''
            ORDER BY e.independent_source_count DESC, e.article_count DESC LIMIT 20""").fetchall()
        for r in rows:
            if len(cases) >= want:
                break
            if r["event_id"] in have:
                continue
            cases.append({"label": "补充案例（多独立来源｜%s）" % (r["event_type"] or "-"),
                          "why_selected": "已有 ≥2 个独立原始来源，适合检验独立证据判定",
                          "event_id": r["event_id"], "event_type": r["event_type"],
                          "title": r["title_zh"],
                          "articles_before": r["article_count"],
                          "sources_before": r["independent_source_count"]})
            have.add(r["event_id"])
    c.close()
    return cases[:want]


def snapshot(event_id: str) -> dict:
    c = con()
    e = c.execute("""SELECT event_id, title_zh, summary, event_type, primary_domain,
                            event_status, occurred_at, occurred_precision,
                            article_count, independent_source_count, material_update_count,
                            global_importance
                     FROM events WHERE event_id = ?""", (event_id,)).fetchone()
    arts = [dict(r) for r in c.execute("""
        SELECT a.article_id, substr(a.original_title,1,100) title, a.published_at,
               a.source_identity, ea.relation_type, p.name AS publisher
        FROM event_articles ea JOIN articles a ON a.article_id = ea.article_id
        LEFT JOIN publisher p ON p.pub_id = a.pub_id
        WHERE ea.event_id = ? ORDER BY a.article_id""", (event_id,))]
    claims = [dict(r) for r in c.execute("""
        SELECT id, substr(claim_text,1,160) text, status, support_article_ids,
               contradict_article_ids FROM event_claims WHERE event_id = ?""", (event_id,))]
    gaps = [dict(r) for r in c.execute("""
        SELECT gap_id, gap_type, substr(description,1,120) description, status, priority
        FROM research_gaps WHERE event_id = ? ORDER BY priority""", (event_id,))]
    updates = [dict(r) for r in c.execute("""
        SELECT id, update_type, is_material, is_backfill,
               substr(COALESCE(title,''),1,90) title,
               substr(COALESCE(content,''),1,200) content,
               created_at FROM event_updates WHERE event_id = ? ORDER BY id""", (event_id,))]
    c.close()
    return {"event": dict(e) if e else None, "articles": arts, "claims": claims,
            "gaps": gaps, "updates": updates,
            "counts": {"articles": len(arts),
                       "distinct_identities": len({a["source_identity"] for a in arts
                                                   if a["source_identity"]}),
                       "claims": len(claims), "gaps": len(gaps),
                       "gaps_open": sum(1 for g in gaps if g["status"] in
                                        ("OPEN", "SEARCHING")),
                       "material_updates": sum(1 for u in updates if u["is_material"])}}


def create_task_via_api(event_id: str, mode: str = "QUICK", budget: float = 3.0) -> dict:
    with httpx.Client(timeout=180) as cl:
        r = cl.post(API + "/research/tasks", json={
            "task_type": "GAP_FILL", "mode": mode, "event_id": event_id,
            "budget": budget, "priority": 0, "run": False})
        r.raise_for_status()
        return r.json()


def wait_terminal(task_id: str, timeout_s: int = 1500) -> dict:
    """只观测，不执行（执行权在调度器）"""
    t0 = time.time()
    seen = []
    while time.time() - t0 < timeout_s:
        c = con()
        r = c.execute("SELECT status, current_iteration, queries_used, pages_fetched, "
                      "new_articles, new_evidence, actual_cost FROM search_tasks "
                      "WHERE task_id = ?", (task_id,)).fetchone()
        c.close()
        if not r:
            break
        st = r["status"]
        if not seen or seen[-1] != st:
            seen.append(st)
            print("    status → %s (iter=%s q=%s pages=%s art=%s ev=%s cost=%.3f)"
                  % (st, r["current_iteration"], r["queries_used"], r["pages_fetched"],
                     r["new_articles"], r["new_evidence"], r["actual_cost"] or 0), flush=True)
        if st in ("COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"):
            return {"final_status": st, "iterations": r["current_iteration"],
                    "queries": r["queries_used"], "pages": r["pages_fetched"],
                    "articles": r["new_articles"], "evidence": r["new_evidence"],
                    "cost": r["actual_cost"], "status_sequence": seen,
                    "waited_s": int(time.time() - t0)}
        time.sleep(10)
    return {"final_status": "TIMEOUT", "status_sequence": seen,
            "waited_s": int(time.time() - t0)}


def task_detail(task_id: str) -> dict:
    c = con()
    q = [dict(r) for r in c.execute(
        "SELECT query, language, status, results_count, valid_results FROM search_queries "
        "WHERE task_id = ? ORDER BY id", (task_id,))]
    r = [dict(r) for r in c.execute(
        "SELECT title, url, domain, provider, quality_score, decision, is_primary, "
        "extraction_status, failure_reason, article_id FROM search_results "
        "WHERE task_id = ? ORDER BY quality_score DESC", (task_id,))]
    ev = [dict(r) for r in c.execute(
        "SELECT article_id, COALESCE(evidence_class, discovery_type) cls, is_independent, "
        "judged_by, substr(COALESCE(note,''),1,220) note, claim_id, substr(COALESCE(snippet,''),1,300) snippet "
        "FROM evidence_discoveries WHERE task_id = ?", (task_id,))]
    bl = [dict(r) for r in c.execute(
        "SELECT kind, COUNT(*) calls, ROUND(SUM(estimated),3) est, ROUND(SUM(actual),3) act, "
        "SUM(confirmed) confirmed, SUM(CASE WHEN ok=0 THEN 1 ELSE 0 END) failed "
        "FROM budget_ledger WHERE task_id = ? GROUP BY kind", (task_id,))]
    arts = [dict(r) for r in c.execute(
        "SELECT article_id, substr(original_title,1,110) title, published_at, "
        "published_at_source, search_provider, search_result_id, extraction_status "
        "FROM articles WHERE search_task_id = ?", (task_id,))]
    events = [dict(r) for r in c.execute(
        "SELECT from_status, to_status, actor, reason FROM research_task_events "
        "WHERE task_id = ? ORDER BY id", (task_id,))]
    c.close()
    return {"queries": q, "results": r, "evidence": ev, "budget": bl, "articles": arts,
            "state_events": events}


def main() -> int:
    cases = pick_cases()
    print("selected cases:", len(cases))
    out = {"started_at": datetime.now(timezone.utc).isoformat(),
           "mode": "QUICK(1 round)", "budget_per_case": 3.0,
           "watcher_timeout_s": 1500, "cases": []}
    for i, cs in enumerate(cases, 1):
        eid = cs["event_id"]
        print("\n=== [%d/5] %s | %s ===" % (i, cs["label"], cs["title"][:60]), flush=True)
        # 断点续跑：该事件若已有近 3 小时内 COMPLETED 的任务，直接复用其观测结果
        cc = con()
        prev = cc.execute("SELECT task_id, current_iteration, queries_used, pages_fetched, "
                          "new_articles, new_evidence, actual_cost FROM search_tasks "
                          "WHERE target_event_id = ? AND status = 'COMPLETED' "
                          "AND created_at > datetime('now','-3 hours') "
                          "ORDER BY id DESC LIMIT 1", (eid,)).fetchone()
        cc.close()
        if prev and not os.environ.get("V41_FORCE"):
            print("  复用已完成任务: %s" % prev["task_id"], flush=True)
            cs["task_id"] = prev["task_id"]
            cs["run"] = {"final_status": "COMPLETED",
                         "iterations": prev["current_iteration"],
                         "queries": prev["queries_used"],
                         "pages": prev["pages_fetched"],
                         "articles": prev["new_articles"],
                         "evidence": prev["new_evidence"],
                         "cost": prev["actual_cost"],
                         "status_sequence": ["REUSED_COMPLETED"], "waited_s": 0}
            cs["detail"] = task_detail(prev["task_id"])
            cs["after"] = snapshot(eid)
            bb, aa = cs["before"]["counts"], cs["after"]["counts"]
            cs["delta"] = {k: aa[k] - bb[k] for k in aa}
            EFFC = ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION",
                    "CONTRADICTING_EVIDENCE", "CORRECTION_EVIDENCE")
            eff = [e for e in cs["detail"]["evidence"] if e["cls"] in EFFC]
            cs["effective_evidence"] = len(eff)
            cs["effective_classes"] = sorted({e["cls"] for e in eff})
            print("  Δ articles=%+d claims=%+d | effective=%d"
                  % (cs["delta"]["articles"], cs["delta"]["claims"],
                     cs["effective_evidence"]), flush=True)
            (OUT / ("%02d_%s.json" % (i, eid))).write_text(
                json.dumps(cs, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
            out["cases"].append(cs)
            continue
        before = snapshot(eid)
        cs["before"] = before
        # 缺口（产品接口）
        with httpx.Client(timeout=180) as cl:
            try:
                g = cl.post(API + "/research/events/%s/gaps/analyze" % eid).json()
                cs["gaps_analyzed"] = {"detected": g.get("detected"),
                                       "created": g.get("created"),
                                       "updated": g.get("updated")}
            except Exception as e:  # noqa: BLE001
                cs["gaps_analyzed"] = {"error": str(e)[:150]}
        # 建任务（产品接口），执行权交给调度器
        t = create_task_via_api(eid, mode="QUICK", budget=3.0)
        tid = t["task_id"]
        cs["task_id"] = tid
        print("  task:", tid, "→ 等待调度器执行", flush=True)
        cs["run"] = wait_terminal(tid, timeout_s=1500)
        cs["detail"] = task_detail(tid)
        cs["after"] = snapshot(eid)
        b, a = cs["before"]["counts"], cs["after"]["counts"]
        cs["delta"] = {k: a[k] - b[k] for k in a}
        # 有效证据（严格口径）
        eff = [e for e in cs["detail"]["evidence"]
               if e["cls"] in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION",
                               "CONTRADICTING_EVIDENCE", "CORRECTION_EVIDENCE")]
        cs["effective_evidence"] = len(eff)
        cs["effective_classes"] = sorted({e["cls"] for e in eff})
        print("  Δ articles=%+d claims=%+d gaps_open=%+d material_updates=%+d | effective=%d"
              % (cs["delta"]["articles"], cs["delta"]["claims"],
                 cs["delta"]["gaps_open"], cs["delta"]["material_updates"],
                 cs["effective_evidence"]), flush=True)
        (OUT / ("%02d_%s.json" % (i, eid))).write_text(
            json.dumps(cs, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
        out["cases"].append(cs)

    ok = [c for c in out["cases"] if c["run"]["final_status"] == "COMPLETED"]
    out["summary"] = {
        "cases": len(out["cases"]), "completed": len(ok),
        "with_effective_evidence": sum(1 for c in out["cases"]
                                       if c["effective_evidence"] > 0),
        "total_imported_articles": sum(c["delta"]["articles"] for c in out["cases"]),
        "total_effective_evidence": sum(c["effective_evidence"] for c in out["cases"]),
        "total_cost": round(sum(float(c["run"].get("cost") or 0) for c in out["cases"]), 3),
        "gaps_resolved": sum(max(0, -c["delta"]["gaps_open"]) for c in out["cases"]),
    }
    out["finished_at"] = datetime.now(timezone.utc).isoformat()
    (ROOT / "evidence" / "v0.4.1" / "five_cases_summary.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("\nSUMMARY:", json.dumps(out["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
