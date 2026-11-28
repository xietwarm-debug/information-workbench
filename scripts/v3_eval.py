#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v3_eval.py —— 事件聚类质量评测（v0.4 口径，原地升级自 v0.3）

本文件是 **v0.4 评测脚本**：只改评测口径，不改产品算法（backend/app/** 一行未动）。

v0.3 口径缺陷（任务书 4.4）与 v0.4 修正：
  1. B-cubed 只在"有 gold 组且有 pred"的文章上算（排除 294 单例）→ 精确率虚高到 1.0。
     v0.4：335 篇全部入分母；gold 落单（单例）的文章被并进 k 篇簇时 precision=1/k、
     recall=1.0。另附"仅 41 篇 gold 组文章"的诊断子集，便于与旧口径对照。
  2. wrong_merges 只数 `(ga or gb) and ga != gb`，两个 gold 单例被并到一起不算错。
     v0.4：错误合并分三类分别计数并给例子（组×组 / 组×单例 / 单例×单例）。
  3. update_detection 把 SAME_EVENT 也算作"进展识别成功"。
     v0.4：update_detection 只认 EVENT_UPDATE / DUPLICATE；另给 same_event_or_update。
  4. 报告没区分"多篇文章"与"多独立来源"。
     v0.4：article_count_vs_sources 分开统计。
  5. 分母不完整 / 轮次不可比。
     v0.4：所有指标都带 numerator/denominator/coverage(参与文章数/335)，
     并记录 clustering_version / eval_db_sha1 / reference_sha1。

用法：
  # 纯重算（不重跑聚类、不花模型钱）：对已有 eval_db 快照打分
  python -X utf8 scripts/v3_eval.py --reuse --db evidence/v0.3/eval_db.db \
      --out evidence/v0.4/clustering_benchmark_v03_baseline.json

  # 之后拿到新快照，只换 --db 即可（同一套口径，可直接比）
  python -X utf8 scripts/v3_eval.py --reuse --db evidence/v0.4/eval_db_v04.db \
      --out evidence/v0.4/clustering_benchmark_v04.json

  # 全新跑聚类（需要花钱，谨慎）：不加 --reuse，会先把运行时库复制到 --db
  python -X utf8 scripts/v3_eval.py --use-ai 1 --db evidence/v0.3/eval_db.db
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import itertools
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EVID = ROOT / "evidence" / "v0.3"
OUT_V04 = ROOT / "evidence" / "v0.4"
SRC_DB = ROOT / "data" / "runtime" / "workbench.db"
DEFAULT_DB = EVID / "eval_db.db"
DEFAULT_REF = EVID / "reference_events.json"
EVAL_ARTICLES = 335

SCHEMA = "clustering_benchmark/v0.4"


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #
def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ratio(num, den, unit: str, articles_involved: int, n_eval: int, **extra) -> dict:
    """统一的 值/分子/分母/覆盖率 结构。"""
    d = {
        "value": round(num / den, 4) if den else None,
        "numerator": round(num, 4) if isinstance(num, float) else num,
        "denominator": den,
        "unit": unit,
        "coverage": round(articles_involved / n_eval, 4) if n_eval else None,
        "articles_involved": articles_involved,
        "eval_articles": n_eval,
    }
    d.update(extra)
    return d


def load_reference(path: Path) -> tuple[dict[int, str], list[int], list[dict], dict]:
    ref = json.loads(path.read_text(encoding="utf-8"))
    gold: dict[int, str] = {}
    for g in ref["groups"]:
        for aid in g["article_ids"]:
            gold[aid] = g["group_id"]
    singles = [int(x) for x in (ref.get("singletons") or [])]
    hard_neg = ref.get("hard_negatives") or []
    return gold, singles, hard_neg, ref


# --------------------------------------------------------------------------- #
# 快照读取（纯 sqlite3，不 import 后端、不写库）
# --------------------------------------------------------------------------- #
def read_snapshot(db_path: Path, eval_ids: list[int]) -> dict:
    import sqlite3

    con = sqlite3.connect("file:%s?mode=ro" % db_path.as_posix(), uri=True)
    try:
        marks = ",".join("?" * len(eval_ids))
        pred, rel = {}, {}
        for aid, eid, rt in con.execute(
                "SELECT article_id, event_id, relation_type FROM event_articles "
                "WHERE article_id IN (%s)" % marks, eval_ids).fetchall():
            pred[aid] = eid
            rel[aid] = rt
        jobs, models, versions = {}, set(), set()
        for aid, dec, eid, model, cv in con.execute(
                "SELECT article_id, decision, event_id, model, clustering_version "
                "FROM clustering_jobs WHERE job_type='cluster' AND article_id IN (%s)"
                % marks, eval_ids).fetchall():
            jobs[aid] = {"decision": dec, "event_id": eid}
            if model:
                models.add(model)
            if cv:
                versions.add(cv)
        cands = {}
        for aid, cj in con.execute(
                "SELECT article_id, candidates FROM clustering_jobs "
                "WHERE job_type='cluster' AND article_id IN (%s)" % marks,
                eval_ids).fetchall():
            try:
                lst = json.loads(cj) if cj else []
            except Exception:
                lst = []
            cands[aid] = [c.get("event_id") for c in lst
                          if isinstance(c, dict) and c.get("event_id")]

        ev_rows = con.execute(
            "SELECT event_id, occurred_at, occurred_precision, article_count, "
            "independent_source_count, COALESCE(merged_into,'') FROM events").fetchall()
        ev_meta = {r[0]: {"occurred_at": r[1], "occurred_precision": r[2],
                          "stored_article_count": r[3],
                          "stored_independent_source_count": r[4],
                          "merged_into": r[5]} for r in ev_rows}
        art_rows = con.execute(
            "SELECT article_id, pub_id, publisher_domain, primary_domain, "
            "COALESCE(title_zh,'') || ' ' || COALESCE(original_title,'') || ' ' "
            "|| COALESCE(summary_zh,''), COALESCE(title_zh,''), COALESCE(original_title,'') "
            "FROM articles WHERE article_id IN (%s)" % marks, eval_ids).fetchall()
        art_meta = {r[0]: {"pub_id": r[1], "publisher_domain": r[2],
                           "primary_domain": r[3], "text": r[4] or "",
                           "title_zh": r[5] or "", "title_original": r[6] or ""}
                    for r in art_rows}
        claims = con.execute(
            "SELECT event_id, support_article_ids FROM event_claims").fetchall()
        # 到达顺序（与 v0.3 的聚类顺序完全一致：只按 published_at DESC，同刻并列时按 rowid，
        # 刻意不加 article_id 兜底，否则并列对的"后到方"会与 v0.3 不一致，导致数字无法对齐）
        arrival = {}
        for i, (aid,) in enumerate(con.execute(
                "SELECT article_id FROM articles WHERE article_id IN (%s) "
                "ORDER BY published_at DESC" % marks, eval_ids).fetchall()):
            arrival[aid] = i
        for aid, cv in con.execute(
                "SELECT article_id, clustering_version FROM event_articles "
                "WHERE article_id IN (%s)" % marks, eval_ids).fetchall():
            if cv:
                versions.add(cv)
        credit_jobs = con.execute(
            "SELECT COALESCE(SUM(credits),0) FROM clustering_jobs").fetchone()[0]
        credit_ai = con.execute(
            "SELECT COALESCE(SUM(credits),0) FROM ai_usage_logs WHERE task LIKE 'event%'"
        ).fetchone()[0]
    finally:
        con.close()

    return {"pred": pred, "relation_type": rel, "jobs": jobs, "candidates": cands,
            "models": sorted(models), "clustering_versions": sorted(versions),
            "events": ev_meta, "articles": art_meta, "claims": claims,
            "arrival_rank": arrival,
            "credits_cluster_jobs": round(credit_jobs or 0, 3),
            "credits_ai_usage_logs": round(credit_ai or 0, 3)}


# --------------------------------------------------------------------------- #
# B-cubed（全 335 篇）
# --------------------------------------------------------------------------- #
def bcubed(eval_ids: list[int], gold: dict[int, str], pred: dict[int, str]) -> dict:
    """对每一篇文章都算 precision/recall，逐篇平均。

    gold 簇：有 gold 组的取组号；gold 单例取自身独立簇（簇大小 1）。
    pred 簇：进 event_articles 的取 event_id；**未被聚类的文章记为自身单篇簇**
             （即"系统没有把它并进任何簇"，precision 惩罚不了它，但 recall
             仍按 gold 簇大小受罚，见 method 说明）。
    """
    by_gold: dict[tuple, set[int]] = collections.defaultdict(set)
    by_pred: dict[tuple, set[int]] = collections.defaultdict(set)
    for aid in eval_ids:
        g = gold.get(aid)
        by_gold[("G", g) if g else ("GS", aid)].add(aid)
        p = pred.get(aid)
        by_pred[("P", p) if p else ("PS", aid)].add(aid)

    per_article = []
    for aid in eval_ids:
        g = gold.get(aid)
        gk = ("G", g) if g else ("GS", aid)
        p = pred.get(aid)
        pk = ("P", p) if p else ("PS", aid)
        gc, pc = by_gold[gk], by_pred[pk]
        inter = len(gc & pc)
        per_article.append({
            "article_id": aid,
            "gold_cluster": g or "SINGLETON",
            "gold_size": len(gc),
            "pred_event": p,
            "pred_size": len(pc),
            "precision": round(inter / len(pc), 6) if pc else 0.0,
            "recall": round(inter / len(gc), 6) if gc else 0.0,
        })

    n = len(per_article)
    sum_p = sum(x["precision"] for x in per_article)
    sum_r = sum(x["recall"] for x in per_article)
    p = sum_p / n if n else 0.0
    r = sum_r / n if n else 0.0
    # F1 = 2PR/(P+R)；因 P、R 分母同为 n，等价于 2*sumP*sumR / (n*(sumP+sumR))，可写出整数分子分母
    f1_num = 2 * sum_p * sum_r
    f1_den = n * (sum_p + sum_r)
    return {"n": n, "sum_p": sum_p, "sum_r": sum_r,
            "precision": p, "recall": r,
            "f1": (f1_num / f1_den) if f1_den else 0.0,
            "f1_num": f1_num, "f1_den": f1_den,
            "per_article": per_article}


# --------------------------------------------------------------------------- #
# 主评测
# --------------------------------------------------------------------------- #
def evaluate(db_path: Path, ref_path: Path, label: str,
             extra_conditions: dict | None = None) -> dict:
    gold, singles, hard_neg, ref_raw = load_reference(ref_path)
    eval_ids = sorted(set(list(gold.keys()) + list(singles)))
    n_eval = len(eval_ids)
    snap = read_snapshot(db_path, eval_ids)
    pred = snap["pred"]
    jobs = snap["jobs"]

    gold_clusters = set(gold.values())
    unclustered = [a for a in eval_ids if a not in pred]
    pred_clusters = collections.defaultdict(list)
    for aid, eid in pred.items():
        pred_clusters[eid].append(aid)

    # ---------------- 1. B-cubed（全部 335 篇） ----------------
    bc = bcubed(eval_ids, gold, pred)
    bc_metrics = {
        "precision": _ratio(bc["sum_p"], bc["n"], "article", bc["n"], n_eval,
                            note="逐篇 precision=1/pred簇大小 的平均；分子为逐篇比值之和"),
        "recall": _ratio(bc["sum_r"], bc["n"], "article", bc["n"], n_eval,
                         note="逐篇 recall=1/gold簇大小 的平均；分子为逐篇比值之和"),
        "f1": _ratio(bc["f1_num"], bc["f1_den"], "article", bc["n"], n_eval,
                     note="F1=2PR/(P+R)；分子=2*Σp*Σr，分母=n*(Σp+Σr)"),
    }
    # 诊断子集：仅 41 篇 gold 组文章（旧口径实际就在这个子集上算，便于对照）
    grouped_ids = [a for a in eval_ids if gold.get(a)]
    bc_g = bcubed(grouped_ids, gold, pred)
    bc_grouped = {
        "n_articles": len(grouped_ids),
        "precision": round(bc_g["precision"], 4),
        "recall": round(bc_g["recall"], 4),
        "f1": round(bc_g["f1"], 4),
        "note": "仅 41 篇 gold 多篇组文章；v0.3 旧口径的 B-cubed 等价于此子集（294 单例被排除）",
    }
    # 敏感性：剔除 9 篇未聚类文章后的全量 B-cubed
    clustered_ids = [a for a in eval_ids if a in pred]
    bc_c = bcubed(clustered_ids, gold, pred)
    bc_sensitivity = {"n_articles": len(clustered_ids),
                      "precision": round(bc_c["precision"], 4),
                      "recall": round(bc_c["recall"], 4),
                      "f1": round(bc_c["f1"], 4),
                      "note": "剔除未聚类文章后的敏感性对照（未聚类文章按自身单篇簇计入正式口径）"}

    # ---------------- 2. pairwise（全 335 篇所有对） ----------------
    all_pairs = n_eval * (n_eval - 1) // 2
    gold_pairs = set()
    pred_pairs = set()
    comparable = 0
    for a, b in itertools.combinations(eval_ids, 2):
        has_p = bool(pred.get(a) and pred.get(b))
        has_g = bool(gold.get(a) and gold.get(b))
        if has_p:
            comparable += 1
        if has_g and gold[a] == gold[b]:
            gold_pairs.add((a, b))
        if has_p and pred[a] == pred[b]:
            pred_pairs.add((a, b))
    tp = len(gold_pairs & pred_pairs)
    pairwise_articles = len({x for p in (gold_pairs | pred_pairs) for x in p})
    pairwise = {
        "precision": _ratio(tp, len(pred_pairs), "pair", pairwise_articles, n_eval,
                            tp=tp, predicted_positive_pairs=len(pred_pairs)),
        "recall": _ratio(tp, len(gold_pairs), "pair", pairwise_articles, n_eval,
                         tp=tp, gold_positive_pairs=len(gold_pairs)),
        "f1": _ratio(2 * tp, len(pred_pairs) + len(gold_pairs), "pair",
                     pairwise_articles, n_eval,
                     note="F1=2TP/(|pred_pairs|+|gold_pairs|)"),
        "pair_space": {
            "all_pairs_C335_2": all_pairs,
            "comparable_pairs_both_predicted": comparable,
            "pairs_excluded_no_prediction": all_pairs - comparable,
            "gold_positive_pairs": len(gold_pairs),
            "predicted_positive_pairs": len(pred_pairs),
            "tp": tp, "fp": len(pred_pairs) - tp, "fn": len(gold_pairs) - tp,
            "note": "分母写明：全对空间 C(335,2)=%d；实际可比较对=%d"
                    "（9 篇未聚类文章无法构成预测对，已从可比较对中排除，"
                    "但它们全部是 gold 单例，不影响 gold 正对）" % (all_pairs, comparable),
        },
    }

    # ---------------- 3. 错误合并三类 ----------------
    wrong = {"merge_two_gold_groups": [], "merge_group_with_singleton": [],
             "merge_two_singletons": []}
    for a, b in pred_pairs - gold_pairs:
        ga, gb = gold.get(a), gold.get(b)
        if ga and gb:
            k = "merge_two_gold_groups"
        elif ga or gb:
            k = "merge_group_with_singleton"
        else:
            k = "merge_two_singletons"
        wrong[k].append({"a": a, "b": b, "gold_a": ga, "gold_b": gb,
                         "pred_event": pred.get(a),
                         "a_title": (snap["articles"].get(a, {}).get("title_zh")
                                     or snap["articles"].get(a, {}).get("title_original") or "")[:70],
                         "b_title": (snap["articles"].get(b, {}).get("title_zh")
                                     or snap["articles"].get(b, {}).get("title_original") or "")[:70],
                         "a_pub": snap["articles"].get(a, {}).get("pub_id"),
                         "b_pub": snap["articles"].get(b, {}).get("pub_id"),
                         "gold_cluster_sizes": [len([x for x in eval_ids if gold.get(x) == ga]) if ga else 1,
                                                len([x for x in eval_ids if gold.get(x) == gb]) if gb else 1]})
    wrong_merges = {
        "total_predicted_pairs_false": len(pred_pairs - gold_pairs),
        "total": sum(len(v) for v in wrong.values()),
        "merge_two_gold_groups": {
            "count": len(wrong["merge_two_gold_groups"]),
            "examples": wrong["merge_two_gold_groups"][:5],
            "meaning": "两个不同 gold 组被判为同一事件（最严重的语义错误）"},
        "merge_group_with_singleton": {
            "count": len(wrong["merge_group_with_singleton"]),
            "examples": wrong["merge_group_with_singleton"][:5],
            "meaning": "gold 组里的一篇把一篇 gold 单例吸收进同一事件"},
        "merge_two_singletons": {
            "count": len(wrong["merge_two_singletons"]),
            "examples": wrong["merge_two_singletons"][:5],
            "meaning": "两个 gold 单例被并成同一事件（v0.3 旧口径 `(ga or gb) and ga != gb` 完全漏计）"},
        "old_rule_count": sum(1 for a, b in pred_pairs - gold_pairs
                              if (gold.get(a) or gold.get(b)) and gold.get(a) != gold.get(b)),
        "old_rule_note": "old_rule_count 是 v0.3 旧判据在同一快照上的计数，用于说明漏计规模",
    }

    # ---------------- 4. update_detection（只认 EVENT_UPDATE/DUPLICATE） ----------------
    rank = snap["arrival_rank"]

    def _ordered(pair: tuple[int, int]) -> tuple[int, int]:
        """(先到, 后到)：按 published_at DESC 的到达序，与 v0.3 聚类顺序一致。"""
        a, b = pair
        return (a, b) if rank.get(a, 1 << 30) < rank.get(b, 1 << 30) else (b, a)

    ordered_gold_pairs = [_ordered(p) for p in sorted(gold_pairs)]
    upd_hit, dup_hit, se_hit = 0, 0, 0
    upd_total = 0
    upd_misses, art_level = [], collections.defaultdict(dict)
    for a, b in ordered_gold_pairs:
        j = jobs.get(b)
        if not j:
            continue
        d = j.get("decision")
        if d is None:
            continue
        upd_total += 1
        art_level[b]["decision"] = d
        art_level[b]["is_update"] = d in ("EVENT_UPDATE", "DUPLICATE")
        art_level[b]["is_same_event"] = d == "SAME_EVENT"
        art_level[b]["is_any"] = d in ("SAME_EVENT", "EVENT_UPDATE", "DUPLICATE")
        if d == "EVENT_UPDATE":
            upd_hit += 1
        elif d == "DUPLICATE":
            dup_hit += 1
        elif d == "SAME_EVENT":
            se_hit += 1
        else:
            upd_misses.append({"a": a, "b": b, "decision": d})
    upd_ok = upd_hit + dup_hit
    any_ok = upd_ok + se_hit
    upd_articles = len({x for p in gold_pairs for x in p})
    upd_article_level_n = len(art_level)
    upd_article_level_ok = sum(1 for v in art_level.values() if v["is_update"])
    upd_article_level_any = sum(1 for v in art_level.values() if v["is_any"])
    update_metrics = {
        "update_detection": _ratio(
            upd_ok, upd_total, "pair", upd_articles, n_eval,
            detail={"EVENT_UPDATE": upd_hit, "DUPLICATE": dup_hit},
            rule="只认 EVENT_UPDATE / DUPLICATE；SAME_EVENT 不再算成功（v0.3 缺陷 3）",
            misses=upd_misses[:10],
            note="分母=162 个 gold 同事件对（与 v0.3 的 162 对齐，可直接比）"),
        "same_event_or_update": _ratio(
            any_ok, upd_total, "pair", upd_articles, n_eval,
            detail={"SAME_EVENT": se_hit, "EVENT_UPDATE": upd_hit, "DUPLICATE": dup_hit},
            note="参考值：v0.3 的 update_detection 实际就是这个口径（SAME_EVENT 也计成功）"),
        "article_level": {
            "update_detection": _ratio(upd_article_level_ok, upd_article_level_n,
                                       "article", upd_articles, n_eval,
                                       note="同一篇后到文章的判定在多个对里会被重复计入，"
                                            "故另给文章级口径"),
            "same_event_or_update": _ratio(upd_article_level_any, upd_article_level_n,
                                           "article", upd_articles, n_eval),
            "denominator_note": "分母=32 篇'后到文章'（41 篇 gold 组文章里每组第一篇之外的文章）",
        },
    }

    # ---------------- 5. 多篇文章 vs 多独立来源 ----------------
    ev_articles = collections.defaultdict(list)
    for aid, eid in pred.items():
        ev_articles[eid].append(aid)
    multi_article, multi_source, multi_article_single_source = 0, 0, 0
    both_multi = 0
    source_dist = collections.Counter()
    recompute_mismatch = []
    multi_article_detail = []
    for eid, arts in ev_articles.items():
        n_art = len(arts)
        pubs = {snap["articles"].get(a, {}).get("pub_id") for a in arts}
        pubs.discard(None)
        doms = {snap["articles"].get(a, {}).get("publisher_domain") for a in arts}
        doms.discard(None)
        n_src = len(pubs)
        source_dist[n_src] += 1
        if n_art >= 2:
            multi_article += 1
            if n_src >= 2:
                both_multi += 1
            else:
                multi_article_single_source += 1
            multi_article_detail.append({
                "event_id": eid, "article_ids": sorted(arts),
                "article_count": n_art, "independent_source_count": n_src,
                "pub_ids": sorted(pubs),
                "gold_groups": sorted({gold.get(a) or "SINGLETON" for a in arts}),
            })
        if n_src >= 2:
            multi_source += 1
        meta = snap["events"].get(eid) or {}
        if meta.get("stored_article_count") not in (None, n_art) or \
                meta.get("stored_independent_source_count") not in (None, n_src):
            recompute_mismatch.append({
                "event_id": eid, "articles": n_art, "sources": n_src,
                "stored_article_count": meta.get("stored_article_count"),
                "stored_independent_source_count": meta.get("stored_independent_source_count")})
    # gold 侧对照：多篇组里有多少真正是多来源
    gold_group_sources = []
    for g in ref_raw["groups"]:
        pubs = {snap["articles"].get(a, {}).get("pub_id") for a in g["article_ids"]}
        pubs.discard(None)
        gold_group_sources.append({"group_id": g["group_id"],
                                   "article_count": len(g["article_ids"]),
                                   "independent_source_count": len(pubs)})
    gold_multi_source = sum(1 for x in gold_group_sources if x["independent_source_count"] >= 2)
    article_vs_sources = {
        "events_total": len(ev_articles),
        "events_article_count_ge2": {
            "count": multi_article,
            "value": round(multi_article / len(ev_articles), 4) if ev_articles else None,
            "denominator": len(ev_articles)},
        "events_independent_source_ge2": {
            "count": multi_source,
            "value": round(multi_source / len(ev_articles), 4) if ev_articles else None,
            "denominator": len(ev_articles)},
        "events_multi_article_single_source": {
            "count": multi_article_single_source,
            "denominator": multi_article,
            "value": round(multi_article_single_source / multi_article, 4) if multi_article else None,
            "meaning": "多篇文章但只有 1 个独立来源——只是同源重复，不构成多源互证"},
        "events_multi_article_multi_source": {"count": both_multi},
        "multi_article_to_multi_source_rate": {
            "value": round(both_multi / multi_article, 4) if multi_article else None,
            "numerator": both_multi, "denominator": multi_article,
            "note": "多篇文章事件中真正达到 >=2 独立来源的比例"},
        "independent_source_count_distribution": {str(k): v for k, v in sorted(source_dist.items())},
        "gold_side": {
            "gold_multi_article_groups": len(ref_raw["groups"]),
            "gold_groups_with_ge2_sources": gold_multi_source,
            "gold_groups_single_source": len(ref_raw["groups"]) - gold_multi_source,
            "per_group": gold_group_sources,
            "note": "标注侧同样只有 %d/%d 组真正多来源" % (gold_multi_source, len(ref_raw["groups"])),
        },
        "source_independence_rule": "independent_source_count = 该事件内文章 pub_id 去重数"
                                    "（与 backend/app/events/cluster.py 聚合口径一致）；"
                                    "快照里 publisher_domain 列为空，不采用域名去重",
        "stored_vs_recomputed_mismatch": recompute_mismatch[:10],
        "stored_vs_recomputed_mismatch_count": len(recompute_mismatch),
        "multi_article_events_detail": sorted(multi_article_detail,
                                             key=lambda x: (-x["independent_source_count"],
                                                            -x["article_count"])),
    }

    # ---------------- 6. 候选召回 / 时间线 / 证据覆盖（保留，补分母） ----------------
    cand_hits = cand_total = 0
    cand_misses = []
    cand_articles = set()
    for a, b in ordered_gold_pairs:
        if b not in jobs:
            continue
        cand_total += 1
        cand_articles.update((a, b))
        a_event = pred.get(a)
        if a_event and a_event in (snap["candidates"].get(b) or []):
            cand_hits += 1
        elif a_event and pred.get(b) == a_event:
            cand_hits += 1
        else:
            cand_misses.append({"a": a, "b": b, "a_event": a_event,
                                "b_decision": jobs[b]["decision"]})
    candidate_recall = _ratio(cand_hits, cand_total, "pair", len(cand_articles), n_eval,
                              misses=cand_misses[:10], target=0.95)

    tl_total, tl_ok = 0, 0
    tl_bad = []
    tl_articles = set()
    for eid, meta in snap["events"].items():
        occ, prec = meta.get("occurred_at"), meta.get("occurred_precision")
        arts = ev_articles.get(eid) or []
        if not occ or prec == "UNKNOWN" or not arts:
            continue
        tl_total += 1
        tl_articles.update(arts)
        d = str(occ)[:10]
        y, m, dd = d.split("-")
        pats = ["%s-%s" % (y, m), "%s年%s月" % (y, int(m)),
                "%s 年 %s 月" % (y, int(m)), "%s/%s" % (y, m)]
        if prec != "MONTH":
            pats = [d, "%s年%s月%s日" % (y, int(m), int(dd)),
                    "%s-%s-%s" % (y, m, dd), "%s 年 %s 月 %s 日" % (y, int(m), int(dd))] + pats
        hit = any(any(p in snap["articles"].get(a, {}).get("text", "") for p in pats)
                  for a in arts)
        if hit:
            tl_ok += 1
        else:
            tl_bad.append({"event_id": eid, "occurred_at": d, "articles": arts[:3]})
    timeline = _ratio(tl_ok, tl_total, "event", len(tl_articles), n_eval,
                      bad=tl_bad[:10], target=1.0)

    claim_total = len(snap["claims"])
    claim_ok = sum(1 for r in snap["claims"] if r[1] and json.loads(r[1]))
    claim_articles = set()
    for eid, sup in snap["claims"]:
        if sup:
            try:
                claim_articles.update(json.loads(sup))
            except Exception:
                pass
    claim_articles &= set(eval_ids)
    evidence = _ratio(claim_ok, claim_total, "claim", len(claim_articles), n_eval,
                      target=1.0,
                      note="分母 0 说明该快照没有 event_claims（断言层未产出），非 0 分")

    # ---------------- 组装 ----------------
    n_pred_events = len(pred_clusters)
    result = {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "run_label": label,
        "comparability": {
            "clustering_version": ",".join(snap["clustering_versions"]) or None,
            "eval_db_path": str(db_path.relative_to(ROOT)) if str(db_path).startswith(str(ROOT))
                            else str(db_path),
            "eval_db_sha1": sha1_file(db_path),
            "eval_db_bytes": db_path.stat().st_size,
            "reference_path": str(ref_path.relative_to(ROOT)) if str(ref_path).startswith(str(ROOT))
                              else str(ref_path),
            "reference_sha1": sha1_file(ref_path),
            "model": ",".join(snap["models"]) or None,
            "order": "published_at DESC（模拟真实到达顺序）",
            "rulebook": "v0.4（本脚本 scripts/v3_eval.py 定义的口径）",
            "note": "任意两轮只要 reference_sha1 相同且口径同一，即可直接比较；"
                    "eval_db_sha1 相同表示同一快照（数字必然相同，可用作自检）",
        },
        "conditions": dict(extra_conditions or {}),
        "reference": {
            "articles": n_eval,
            "multi_article_groups": len(ref_raw["groups"]),
            "grouped_articles": len(gold),
            "singleton_articles": len(singles),
            "hard_negatives": len(hard_neg),
            "gold_clusters_total": len(gold_clusters) + len(singles),
        },
        "predicted": {
            "events_created": n_pred_events,
            "articles_clustered": len(pred),
            "articles_unclustered": len(unclustered),
            "unclustered_article_ids": unclustered,
            "relation_type_counts": dict(collections.Counter(snap["relation_type"].values())),
            "pred_cluster_size_distribution": dict(sorted(
                collections.Counter(len(v) for v in pred_clusters.values()).items())),
            "credits_cluster_jobs": snap["credits_cluster_jobs"],
            "credits_ai_usage_logs": snap["credits_ai_usage_logs"],
        },
        "coverage": {
            "eval_articles": n_eval,
            "articles_with_prediction": len(pred),
            "prediction_coverage": round(len(pred) / n_eval, 4),
            "articles_with_decision": len(jobs),
            "decision_coverage": round(len(jobs) / n_eval, 4),
            "note": "所有指标的 coverage 字段都按 参与计算文章数/%d 计算" % n_eval,
        },
        "method": {
            "bcubed": (
                "全 335 篇逐篇计算后算术平均。gold 簇：有 gold 组的取组号；gold 单例取"
                "自身独立簇（大小 1）。pred 簇：进 event_articles 的取 event_id；"
                "未聚类文章记为自身单篇簇（pred 大小 1）。"
                "precision_i=|pred_cluster(i)∩gold_cluster(i)|/|pred_cluster(i)|，"
                "recall_i=|pred_cluster(i)∩gold_cluster(i)|/|gold_cluster(i)|。"
                "因此 gold 落单文章若被并进 k 篇簇，则 precision=1/k、recall=1/1=1.0；"
                "若它保持独立则 precision=recall=1.0。v0.3 只统计'有 gold 组且有 pred'"
                "的文章（排除全部 294 个单例），故精确率恒为 1.0；v0.4 把单例的错误合并"
                "计入精确率，精确率必然下降。"
            ),
            "same_event_pairwise": (
                "对 C(335,2)=55945 个文章对计算。gold 正对=同 gold 组（单例不产生正对），"
                "共 162；pred 正对=同一 event_id，共 18。P=TP/|pred对|，R=TP/|gold对|，"
                "F1=2TP/(|pred对|+|gold对|)。9 篇未聚类文章无法构成预测对，"
                "已从'可比较对'中排除并单独报数；它们全是 gold 单例，不影响 recall 分母。"
            ),
            "update_detection": (
                "分母=162 个 gold 同事件对；对每个对取'后到文章'的 clustering_jobs.decision，"
                "'后到'按 published_at DESC 的到达序判定（与 v0.3 聚类顺序一致，不是按 article_id）。"
                "v0.4 只认 EVENT_UPDATE 或 DUPLICATE 为命中；SAME_EVENT 不再算作进展识别成功"
                "（v0.3 把它计入，虚增命中）。另给 same_event_or_update 作为"
                "v0.3 旧口径对齐参考，以及去掉'同一判定被多对重复计入'的文章级口径。"
            ),
            "wrong_merges": (
                "取 pred 正对中不属于 gold 正对的边，按 gold 归属分三类计数，"
                "并给例子。旧判据 `(ga or gb) and ga != gb` 会在两侧都是 gold 单例时返回假"
                "而完全漏计——本快照里 14 个错误合并全部属于这一类。"
            ),
            "article_count_vs_sources": (
                "多篇文章（article_count>=2）与多独立来源（independent_source_count>=2）"
                "是两个不同指标：前者只说明同一事件挂了多篇，若都来自同一 pub_id 则只是"
                "同源重复，不构成互证。两者都用本脚本从 event_articles + articles.pub_id "
                "重算，并与快照里存储值交叉校验。"
            ),
        },
        "metrics": {
            "bcubed": {
                "n_articles": bc["n"],
                "coverage_articles": bc["n"],
                "precision": bc_metrics["precision"],
                "recall": bc_metrics["recall"],
                "f1": bc_metrics["f1"],
                "grouped_only_diagnostic": bc_grouped,
                "exclude_unclustered_sensitivity": bc_sensitivity,
                "precision_value_distribution": dict(sorted(
                    collections.Counter(round(x["precision"], 4) for x in bc["per_article"]).items())),
                "recall_value_distribution": dict(sorted(
                    collections.Counter(round(x["recall"], 4) for x in bc["per_article"]).items())),
            },
            "same_event_pairwise": pairwise,
            "update_detection_group": update_metrics,
            "wrong_merges": wrong_merges,
            "article_count_vs_sources": article_vs_sources,
            "candidate_recall": candidate_recall,
            "timeline_accuracy": timeline,
            "evidence_coverage": evidence,
        },
        "headline": {
            "bcubed_precision": bc_metrics["precision"]["value"],
            "bcubed_recall": bc_metrics["recall"]["value"],
            "bcubed_f1": bc_metrics["f1"]["value"],
            "pairwise_precision": pairwise["precision"]["value"],
            "pairwise_recall": pairwise["recall"]["value"],
            "pairwise_f1": pairwise["f1"]["value"],
            "wrong_merges_total": wrong_merges["total"],
            "update_detection": update_metrics["update_detection"]["value"],
            "same_event_or_update": update_metrics["same_event_or_update"]["value"],
            "events_multi_article": multi_article,
            "events_multi_source": multi_source,
            "events_multi_article_single_source": multi_article_single_source,
        },
        "legacy_v03_report": _legacy_compare(EVID / "clustering_benchmark.json", {
            "bcubed_precision": bc_metrics["precision"]["value"],
            "bcubed_recall": bc_metrics["recall"]["value"],
            "bcubed_f1": bc_metrics["f1"]["value"],
            "pairwise_precision": pairwise["precision"]["value"],
            "pairwise_recall": pairwise["recall"]["value"],
            "pairwise_f1": pairwise["f1"]["value"],
            "wrong_merges_total": wrong_merges["total"],
            "update_detection": update_metrics["update_detection"]["value"],
            "candidate_recall": candidate_recall["value"],
        }),
    }
    return result


def _legacy_compare(legacy_path: Path, new_values: dict) -> dict:
    """把 v0.3 旧口径原报告的数字与 v0.4 数字并排，并说明差值来源。"""
    if not legacy_path.exists():
        return {"available": False, "note": "未找到 %s" % legacy_path}
    try:
        old = json.loads(legacy_path.read_text(encoding="utf-8"))["metrics"]
    except Exception as exc:                                # pragma: no cover
        return {"available": False, "note": "读取失败：%s" % exc}
    old_flat = {
        "bcubed_precision": old["bcubed"]["precision"],
        "bcubed_recall": old["bcubed"]["recall"],
        "bcubed_f1": old["bcubed"]["f1"],
        "pairwise_precision": old["same_event_pairwise"]["precision"],
        "pairwise_recall": old["same_event_pairwise"]["recall"],
        "pairwise_f1": old["same_event_pairwise"]["f1"],
        "wrong_merges_total": old["wrong_merges"]["count"],
        "update_detection": old["update_detection"]["value"],
        "candidate_recall": old["candidate_recall"]["value"],
    }
    why = {
        "bcubed_precision": "旧口径只在 41 篇 gold 组文章上算（294 单例被排除），"
                            "而错并的 14 对全是两个 gold 单例 → 精确率恒等于 1.0；"
                            "v0.4 把单例纳入分母后，28 篇文章 precision=0.5",
        "bcubed_recall": "294 个 gold 单例的 recall 恒为 1.0 进入分母（它们要么独立、"
                         "要么被并进簇也是 recall=1.0），把整体召回从 0.2967 抬到 0.9139；"
                         "41 篇 gold 组子集仍是 0.2967（见 grouped_only_diagnostic）",
        "bcubed_f1": "P/R 口径同时变化后的合成值，不可与旧值直接比较",
        "pairwise_precision": "口径未变（分子分母都只涉及预测对），数值一致",
        "pairwise_recall": "口径未变，数值一致",
        "pairwise_f1": "口径未变，数值一致",
        "wrong_merges_total": "旧判据 `(ga or gb) and ga != gb` 在两侧都是 gold 单例时"
                              "返回假，14 个错误合并被完全漏计（旧报 0）",
        "update_detection": "旧口径把 SAME_EVENT 也算成功命中；v0.4 只认 EVENT_UPDATE/"
                            "DUPLICATE。旧值与 v0.4 的 same_event_or_update 口径等价",
        "candidate_recall": "口径未变（仅补齐分母/覆盖率），数值一致",
    }
    table = {}
    for k, v in new_values.items():
        o = old_flat.get(k)
        table[k] = {
            "v03_value": o,
            "v04_value": v,
            "delta": (round(v - o, 4) if isinstance(v, (int, float)) and isinstance(o, (int, float)) else None),
            "why": why.get(k),
        }
    return {"available": True,
            "source": "evidence/v0.3/clustering_benchmark.json（v0.3 旧口径原报告，同一快照）",
            "same_snapshot_expected": True,
            "table": table}


# --------------------------------------------------------------------------- #
# 可选：重新跑聚类（会花钱；默认不用）
# --------------------------------------------------------------------------- #
def run_clustering(db_path: Path, use_ai: bool) -> dict:
    import sqlite3
    gold, singles, _hn, _ref = load_reference(DEFAULT_REF)
    os.environ["IW_DB_PATH"] = str(db_path)
    os.environ["IW_DATA_DIR"] = str(db_path.parent)
    os.environ["IW_SCHEDULER"] = "false"
    sys.path.insert(0, str(ROOT / "backend"))

    from app.db import raw_connect                      # noqa: E402
    from app.events import cluster as ev_cluster         # noqa: E402

    if db_path.exists():
        db_path.unlink()
    src = sqlite3.connect(str(SRC_DB), timeout=60)
    dst = sqlite3.connect(str(db_path))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()
    print("copied db ->", db_path)

    con = raw_connect()
    try:
        con.execute("PRAGMA foreign_keys=OFF")
        for t in ("event_articles", "event_updates", "event_claims", "event_entities",
                  "event_relations", "event_history", "clustering_jobs",
                  "event_embeddings", "user_event_state", "event_watchlist", "events",
                  "entities"):
            con.execute("DELETE FROM %s" % t)
        con.commit()
        eval_ids = sorted(set(list(gold.keys()) + list(singles)))
        order = con.execute(
            "SELECT article_id FROM articles WHERE article_id IN (%s) "
            "ORDER BY published_at DESC" % ",".join("?" * len(eval_ids)), eval_ids).fetchall()
        ids = [r[0] for r in order]
    finally:
        con.close()
    print("eval set:", len(ids), "articles")
    t0 = datetime.now(timezone.utc)
    stats = ev_cluster.cluster_batch(ids, use_ai=use_ai,
                                     progress=lambda i, n, s: print(
                                         "  %d/%d %s" % (i, n, s["decisions"]), flush=True))
    return {"elapsed_s": round((datetime.now(timezone.utc) - t0).total_seconds(), 1),
            "decisions": stats["decisions"], "errors": len(stats.get("errors") or [])}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DEFAULT_DB), help="要打分的 eval_db 快照（默认 v0.3 快照）")
    ap.add_argument("--reference", default=str(DEFAULT_REF), help="冻结标注")
    ap.add_argument("--out", default=str(OUT_V04 / "clustering_benchmark_v04.json"))
    ap.add_argument("--label", default="", help="本轮标签，例如 v0.3-baseline")
    ap.add_argument("--reuse", action="store_true", help="只对已有快照重算，不重跑聚类（默认模式）")
    ap.add_argument("--use-ai", type=int, default=1, help="仅在不加 --reuse 时生效")
    a = ap.parse_args()

    db_path = Path(a.db).resolve()
    ref_path = Path(a.reference).resolve()
    out = Path(a.out).resolve()
    if not db_path.exists():
        print("missing eval db:", db_path, file=sys.stderr)
        return 2
    if not ref_path.exists():
        print("missing reference:", ref_path, file=sys.stderr)
        return 2

    cond: dict = {"mode": "reuse-snapshot（只重算口径，不重跑聚类）"}
    if not a.reuse:
        run_info = run_clustering(db_path, bool(a.use_ai))
        cond = {"mode": "fresh-cluster（重新聚类）", "use_ai": bool(a.use_ai),
                **run_info}

    result = evaluate(db_path, ref_path, a.label or out.stem, cond)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    h = result["headline"]
    print("\n=== v0.4 口径评测结果（%s）===" % (a.label or out.stem))
    print("  快照 sha1      %s" % result["comparability"]["eval_db_sha1"][:12])
    print("  标注 sha1      %s" % result["comparability"]["reference_sha1"][:12])
    print("  聚类版本       %s" % result["comparability"]["clustering_version"])
    print("  B-cubed(335)   P=%.4f R=%.4f F1=%.4f" % (h["bcubed_precision"], h["bcubed_recall"], h["bcubed_f1"]))
    print("  pairwise       P=%.4f R=%.4f F1=%.4f  (tp=%d, pred=%d, gold=%d)" % (
        h["pairwise_precision"], h["pairwise_recall"], h["pairwise_f1"],
        result["metrics"]["same_event_pairwise"]["pair_space"]["tp"],
        result["metrics"]["same_event_pairwise"]["pair_space"]["predicted_positive_pairs"],
        result["metrics"]["same_event_pairwise"]["pair_space"]["gold_positive_pairs"]))
    wm = result["metrics"]["wrong_merges"]
    print("  错误合并       组×组=%d 组×单例=%d 单例×单例=%d 合计=%d（旧判据漏计，只报 %d）" % (
        wm["merge_two_gold_groups"]["count"], wm["merge_group_with_singleton"]["count"],
        wm["merge_two_singletons"]["count"], wm["total"], wm["old_rule_count"]))
    ud = result["metrics"]["update_detection_group"]
    print("  update_det    %.4f (%d/%d)   same_event_or_update %.4f (%d/%d)" % (
        ud["update_detection"]["value"] or 0, ud["update_detection"]["numerator"],
        ud["update_detection"]["denominator"],
        ud["same_event_or_update"]["value"] or 0, ud["same_event_or_update"]["numerator"],
        ud["same_event_or_update"]["denominator"]))
    av = result["metrics"]["article_count_vs_sources"]
    print("  多篇文章事件   %d ; 多独立来源事件 %d ; 多篇但单来源 %d" % (
        av["events_article_count_ge2"]["count"], av["events_independent_source_ge2"]["count"],
        av["events_multi_article_single_source"]["count"]))
    print("报告：", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
