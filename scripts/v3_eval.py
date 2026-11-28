#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v3_eval.py —— 事件聚类质量评测（对冻结参考标注，不改标注、不改口径）

做法：
  1. 把运行时库**复制**一份到 evidence/v0.3/eval_db.db（不污染真实事件索引）
  2. 在副本里清空事件，按"发布时间倒序"逐篇聚类（模拟真实到达顺序）
  3. 与 evidence/v0.3/reference_events.json（独立标注、已冻结）比对，计算：
     - 候选召回率（模型/规则是否把正确的候选送到判定环节）
     - 同事件匹配 Precision / Recall
     - Pairwise P/R/F1 与 B-cubed P/R/F1
     - 实质进展（同事件或新进展）识别准确率
     - 严重错误：把不同事件硬合并（错误合并数）
     - 时间线准确率（occurred_at 是否真的能在原文里找到）
     - 事实证据覆盖率（每条主张是否都有可回溯证据）
  4. 全部数字带**样本量/分母/失败数**，写入 evidence/v0.3/clustering_benchmark.json

用法：python scripts/v3_eval.py [--use-ai 0|1]
"""
from __future__ import annotations

import argparse
import itertools
import json
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.3"
SRC_DB = ROOT / "data" / "runtime" / "workbench.db"
EVAL_DB = EVID / "eval_db.db"


def _copy_db() -> None:
    """用 SQLite 在线备份复制（WAL 模式下直接复制文件会拿到不一致快照，且文件被占用）"""
    EVID.mkdir(parents=True, exist_ok=True)
    if EVAL_DB.exists():
        EVAL_DB.unlink()
    import sqlite3
    src = sqlite3.connect(str(SRC_DB), timeout=60)
    dst = sqlite3.connect(str(EVAL_DB))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    print("copied db ->", EVAL_DB)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--use-ai", type=int, default=1)
    ap.add_argument("--reuse", action="store_true", help="复用已有 eval_db（不重新复制/清空）")
    a = ap.parse_args()

    if not a.reuse:
        _copy_db()
    os.environ["IW_DB_PATH"] = str(EVAL_DB)
    os.environ["IW_DATA_DIR"] = str(EVID)
    os.environ["IW_SCHEDULER"] = "false"
    sys.path.insert(0, str(ROOT / "backend"))

    from app.db import raw_connect, session_scope              # noqa: E402
    from app.event_models import ClusteringJob                 # noqa: E402
    from app.events import cluster as ev_cluster               # noqa: E402

    ref = json.loads((EVID / "reference_events.json").read_text(encoding="utf-8"))
    gold: dict[int, str] = {}
    for g in ref["groups"]:
        for aid in g["article_ids"]:
            gold[aid] = g["group_id"]
    singles = set(ref.get("singletons") or [])
    hard_neg = ref.get("hard_negatives") or []
    eval_ids = sorted(set(list(gold.keys()) + list(singles)))

    con = raw_connect()
    try:
        if not a.reuse:
            con.execute("PRAGMA foreign_keys=OFF")
            for t in ("event_articles", "event_updates", "event_claims", "event_entities",
                      "event_relations", "event_history", "clustering_jobs",
                      "event_embeddings", "user_event_state", "event_watchlist", "events",
                      "entities"):
                con.execute("DELETE FROM %s" % t)
            con.commit()
        order = con.execute(
            "SELECT article_id, published_at FROM articles WHERE article_id IN (%s) "
            "ORDER BY published_at DESC" % ",".join("?" * len(eval_ids)), eval_ids).fetchall()
        ids = [r[0] for r in order]
    finally:
        con.close()
    print("eval set:", len(ids), "articles")

    t0 = datetime.now(timezone.utc)
    stats = ev_cluster.cluster_batch(ids, use_ai=bool(a.use_ai),
                                     progress=lambda i, n, s: print(
                                         "  %d/%d %s" % (i, n, s["decisions"]), flush=True))
    elapsed = (datetime.now(timezone.utc) - t0).total_seconds()

    # ---------- 预测结果 ----------
    con = raw_connect()
    try:
        rows = con.execute(
            "SELECT article_id, event_id FROM event_articles WHERE article_id IN (%s)"
            % ",".join("?" * len(ids)), ids).fetchall()
        pred = {r[0]: r[1] for r in rows}
        jobs = {}
        for r in con.execute(
                "SELECT article_id, decision, candidates FROM clustering_jobs "
                "WHERE article_id IN (%s) AND job_type='cluster'"
                % ",".join("?" * len(ids)), ids).fetchall():
            cands = json.loads(r[2]) if r[2] else []
            jobs[r[0]] = {"decision": r[1],
                          "candidates": [c.get("event_id") for c in cands if c.get("event_id")]}
        # 时间线与证据覆盖
        ev_rows = con.execute(
            "SELECT e.event_id, e.occurred_at, e.occurred_precision FROM events e "
            "WHERE COALESCE(e.merged_into,'')=''").fetchall()
        ev_time = {r[0]: (r[1], r[2]) for r in ev_rows}
        claim_rows = con.execute(
            "SELECT event_id, support_article_ids FROM event_claims").fetchall()
        art_text = {r[0]: (r[1] or "") for r in con.execute(
            "SELECT article_id, COALESCE(title_zh,'') || ' ' || COALESCE(original_title,'') "
            "|| ' ' || COALESCE(summary_zh,'') FROM articles WHERE article_id IN (%s)"
            % ",".join("?" * len(ids)), ids).fetchall()}
        ev_articles = {}
        for r in con.execute(
                "SELECT event_id, article_id FROM event_articles WHERE article_id IN (%s)"
                % ",".join("?" * len(ids)), ids).fetchall():
            ev_articles.setdefault(r[0], []).append(r[1])
        total_credits = con.execute(
            "SELECT COALESCE(SUM(credits),0) FROM clustering_jobs").fetchone()[0]
        ai_credits = con.execute(
            "SELECT COALESCE(SUM(credits),0) FROM ai_usage_logs WHERE task LIKE 'event%'"
        ).fetchone()[0]
    finally:
        con.close()

    # ---------- 指标 ----------
    pairs_all = list(itertools.combinations(ids, 2))
    gold_pairs = {(a, b) for a, b in pairs_all
                  if gold.get(a) and gold.get(b) and gold[a] == gold[b]}
    pred_pairs = {(a, b) for a, b in pairs_all
                  if pred.get(a) and pred.get(b) and pred[a] == pred[b]}
    tp = len(gold_pairs & pred_pairs)
    pair_p = tp / len(pred_pairs) if pred_pairs else 1.0
    pair_r = tp / len(gold_pairs) if gold_pairs else 0.0
    pair_f1 = (2 * pair_p * pair_r / (pair_p + pair_r)) if (pair_p + pair_r) else 0.0

    # B-cubed
    def _bcubed(groups: dict, preds: dict) -> tuple[float, float, float]:
        precs, recs = [], []
        by_pred: dict[str, list[int]] = {}
        by_gold: dict[str, list[int]] = {}
        for aid in ids:
            if preds.get(aid):
                by_pred.setdefault(preds[aid], []).append(aid)
            if groups.get(aid):
                by_gold.setdefault(groups[aid], []).append(aid)
        for aid in ids:
            if not preds.get(aid) or not groups.get(aid):
                continue
            pc = by_pred.get(preds[aid], [])
            gc = by_gold.get(groups[aid], [])
            common = len(set(pc) & set(gc))
            precs.append(common / len(pc) if pc else 0.0)
            recs.append(common / len(gc) if gc else 0.0)
        if not precs:
            return 0.0, 0.0, 0.0
        p = sum(precs) / len(precs)
        r = sum(recs) / len(recs)
        return p, r, (2 * p * r / (p + r) if (p + r) else 0.0)

    b_p, b_r, b_f1 = _bcubed(gold, pred)

    # 候选召回：金标准同事件对中，"后到的那篇"的候选列表里是否出现了前者所在的事件
    cand_hits = cand_total = 0
    cand_misses = []
    for a_id, b_id in gold_pairs:
        b_job = jobs.get(b_id)
        if not b_job:
            continue
        cand_total += 1
        a_event = pred.get(a_id)
        if a_event and a_event in (b_job.get("candidates") or []):
            cand_hits += 1
        elif a_event and pred.get(b_id) == a_event:
            cand_hits += 1          # 已被正确合并，等价于候选被找到
        else:
            cand_misses.append({"a": a_id, "b": b_id, "a_event": a_event,
                                "b_candidates": (b_job.get("candidates") or [])[:5],
                                "b_decision": b_job.get("decision")})

    # 实质进展/同事件识别
    upd_ok = upd_total = 0
    upd_detail = []
    for a_id, b_id in gold_pairs:
        j = jobs.get(b_id) or {}
        d = j.get("decision")
        if d is None:
            continue
        upd_total += 1
        ok = d in ("SAME_EVENT", "EVENT_UPDATE", "DUPLICATE")
        upd_ok += 1 if ok else 0
        if not ok:
            upd_detail.append({"a": a_id, "b": b_id, "decision": d})

    # 错误合并（硬负样本 / 不同组被并到一起）
    wrong_merges = []
    for a_id, b_id in pred_pairs:
        ga, gb = gold.get(a_id), gold.get(b_id)
        if (ga or gb) and ga != gb:
            wrong_merges.append({"a": a_id, "b": b_id, "gold_a": ga, "gold_b": gb,
                                 "pred_event": pred.get(a_id)})

    # 时间线准确率：occurred_at 的日期是否能在原文里找到
    tl_total = tl_ok = 0
    tl_bad = []
    for eid, (occ, prec) in ev_time.items():
        if not occ or prec == "UNKNOWN":
            continue
        arts = ev_articles.get(eid) or []
        if not arts:
            continue
        tl_total += 1
        d = str(occ)[:10]
        y, m, dd = d.split("-")
        # 按月精度解析出来的时间（如 "2026-10" → 2026-10-01）只要求月份能对上，
        # 否则会把"月份精度"误判成编造日期（这是检查器的假阴性，必须区分清楚）。
        month_only = (prec == "MONTH")
        patterns = [("%s-%s" % (y, m)), ("%s年%s月" % (y, int(m))),
                    ("%s 年 %s 月" % (y, int(m))), ("%s/%s" % (y, m))]
        if not month_only:
            patterns = [d, "%s年%s月%s日" % (y, int(m), int(dd)),
                        "%s-%s-%s" % (y, m, dd), "%s 年 %s 月 %s 日" % (y, int(m), int(dd))
                        ] + patterns
        hit = False
        for aid in arts:
            t = art_text.get(aid, "")
            if any(p in t for p in patterns):
                hit = True
                break
        if hit:
            tl_ok += 1
        else:
            tl_bad.append({"event_id": eid, "occurred_at": d, "articles": arts[:3]})

    # 证据覆盖率
    claim_total = len(claim_rows)
    claim_with_ev = sum(1 for r in claim_rows if r[1] and json.loads(r[1]))

    result = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "conditions": {"eval_articles": len(ids), "use_ai": bool(a.use_ai),
                       "clustering_version": ev_cluster.CLUSTER_VERSION,
                       "prompt_version": __import__("app.analysis.prompts",
                                                    fromlist=["x"]).EVENT_PROMPT_VERSION,
                       "order": "published_at DESC（模拟真实到达顺序）",
                       "reference": "reference_events.json（独立标注，冻结）",
                       "elapsed_s": round(elapsed, 1),
                       "credits_cluster_jobs": round(total_credits or 0, 3),
                       "credits_ai_usage_logs": round(ai_credits or 0, 3)},
        "reference": {"articles": len(eval_ids), "multi_article_groups": len(ref["groups"]),
                      "grouped_articles": len(gold),
                      "singleton_articles": len(singles),
                      "hard_negatives": len(hard_neg)},
        "predicted": {"events_created": len(set(pred.values())),
                      "articles_clustered": len(pred),
                      "decisions": stats["decisions"],
                      "errors": len(stats.get("errors") or [])},
        "metrics": {
            "candidate_recall": {
                "value": round(cand_hits / cand_total, 4) if cand_total else None,
                "hits": cand_hits, "denominator": cand_total,
                "target": 0.95, "misses": cand_misses[:10]},
            "same_event_pairwise": {
                "precision": round(pair_p, 4), "recall": round(pair_r, 4),
                "f1": round(pair_f1, 4), "tp": tp, "predicted_pairs": len(pred_pairs),
                "gold_pairs": len(gold_pairs),
                "target_precision": 0.90, "target_recall": 0.75},
            "bcubed": {"precision": round(b_p, 4), "recall": round(b_r, 4),
                       "f1": round(b_f1, 4)},
            "update_detection": {
                "value": round(upd_ok / upd_total, 4) if upd_total else None,
                "ok": upd_ok, "denominator": upd_total, "target": 0.85,
                "misses": upd_detail[:10]},
            "wrong_merges": {"count": len(wrong_merges), "examples": wrong_merges[:10]},
            "timeline_accuracy": {
                "value": round(tl_ok / tl_total, 4) if tl_total else None,
                "ok": tl_ok, "denominator": tl_total, "bad": tl_bad[:10]},
            "evidence_coverage": {
                "value": round(claim_with_ev / claim_total, 4) if claim_total else None,
                "with_evidence": claim_with_ev, "denominator": claim_total,
                "target": 1.0},
        },
        "cost": {"articles": len(ids),
                 "credits_per_100_articles": round((ai_credits or 0) * 100.0 / max(1, len(ids)), 3),
                 "credits_new_event": round((ai_credits or 0) / max(1, len(set(pred.values()))), 4)},
    }
    out = EVID / "clustering_benchmark.json"
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
    print("\n=== 评测结果 ===")
    for k, v in result["metrics"].items():
        if isinstance(v, dict) and "value" in v:
            print("  %-22s %s  (%s/%s)" % (k, v["value"], v.get("hits", v.get("ok")),
                                           v["denominator"]))
        elif isinstance(v, dict) and "f1" in v:
            print("  %-22s P=%s R=%s F1=%s" % (k, v["precision"], v["recall"], v["f1"]))
        elif isinstance(v, dict) and "count" in v:
            print("  %-22s %s" % (k, v["count"]))
    print("报告：", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
