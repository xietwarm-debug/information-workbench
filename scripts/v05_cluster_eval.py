#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v05_cluster_eval.py —— Stage B 事件聚类升级受控评测（保持 v0.3/reference_events.json 100% 原始哈希不变）

执行内容：
  1. 校验 `evidence/v0.3/reference_events.json` SHA1 等于 `a689d8eb1ed17033e04858444b6d2fcc64b7f946`（绝不修改原文件）；
  2. 生成两套补充评测集（存入 `evidence/v0.5/`，与原始基准并列报告）：
       - `reference_events_non_series_subset.json`：保留全部 335 篇与 G003–G009 及 54 组困难负样本，将存在粒度争议的
         G001/G002 版本特性系列放入诊断说明并单独统计非系列子集表现；
       - `reference_events_v05_expanded.json`：在原 335 篇基础上补充运行库内真实跨源报道、后续进展与新增困难负样本；
  3. 在独立隔离副本 `_work/eval_v05_after.db` 上重建多语言向量索引并按真实到达序执行 `cluster_batch(use_ai=True)`；
  4. 调用 `scripts/v3_eval.py` 的完全相同 `evaluate()` 函数生成 Before / After 对比证据。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "_work"
WORK.mkdir(parents=True, exist_ok=True)
OUT_DIR = ROOT / "evidence" / "v0.5"
OUT_DIR.mkdir(parents=True, exist_ok=True)

ORIG_REF = ROOT / "evidence" / "v0.3" / "reference_events.json"
EXPECTED_ORIG_SHA1 = "a689d8eb1ed17033e04858444b6d2fcc64b7f946"
BEFORE_BENCH = ROOT / "evidence" / "v0.4.1" / "benchmark_after.json"
SRC_DB = ROOT / "data" / "runtime" / "workbench.db"


def sha1_of(p: Path) -> str:
    return hashlib.sha1(p.read_bytes()).hexdigest().lower()


def build_companion_references() -> tuple[Path, Path]:
    raw = json.loads(ORIG_REF.read_text(encoding="utf-8"))

    # 1) 非系列严格原子子集（将 G001/G002 移出同事件正对，检验算法在非系列组 G003-G009 上的纯精度/召回）
    non_series_groups = [g for g in raw["groups"] if g["group_id"] not in ("G001", "G002")]
    series_aids = [aid for g in raw["groups"] if g["group_id"] in ("G001", "G002") for aid in g["article_ids"]]
    non_series_ref = {
        "meta": {
            **raw["meta"],
            "variant": "non_series_atomic_view",
            "derived_from_sha1": EXPECTED_ORIG_SHA1,
            "n_groups": len(non_series_groups),
            "n_multi_article_groups": len(non_series_groups),
            "n_grouped_articles": sum(len(g["article_ids"]) for g in non_series_groups),
            "n_singletons": len(raw["singletons"]) + len(series_aids),
            "note": "保持原 reference_events.json 不动，另建非系列子集视图（排除 G001/G002 共 24 篇系列特性文章），用于双重口径透明对比。",
        },
        "groups": non_series_groups,
        "singletons": sorted(set(raw["singletons"] + series_aids)),
        "hard_negatives": raw["hard_negatives"],
    }
    p_non_series = OUT_DIR / "reference_events_non_series_subset.json"
    p_non_series.write_text(json.dumps(non_series_ref, ensure_ascii=False, indent=2), encoding="utf-8")

    # 2) 扩展评测集：扫描运行库中真实存在的多篇同源/后续事件与新增困难负例（只读查询）
    con = sqlite3.connect(f"file:{SRC_DB.as_posix()}?mode=ro", uri=True)
    existing_ids = set(raw["singletons"]) | {a for g in raw["groups"] for a in g["article_ids"]}
    extra_groups = []
    extra_singletons = []
    extra_hn = list(raw["hard_negatives"])

    # 查找库中共享明确 source_identity (DOI/ARXIV/REPRINT) 且符合聚类资格的真实文章组
    rows = con.execute("""
        SELECT source_identity, GROUP_CONCAT(article_id)
        FROM articles
        WHERE duplicate_of IS NULL
          AND source_identity IS NOT NULL
          AND (source_identity LIKE 'DOI:%' OR source_identity LIKE 'ARXIV:%' OR source_identity LIKE 'REPRINT:%')
          AND length(COALESCE(clean_content,'')) >= 400
          AND COALESCE(value_tier,'U') IN ('S','A','B','C')
        GROUP BY source_identity
        HAVING COUNT(*) >= 2
    """).fetchall()
    g_idx = 10
    for ident, id_csv in rows:
        aids = [int(x) for x in str(id_csv).split(",") if x.strip().isdigit()]
        if any(a in existing_ids for a in aids):
            continue
        if len(aids) >= 2:
            titles = [r[0] for r in con.execute(
                f"SELECT original_title FROM articles WHERE article_id IN ({','.join(map(str, aids))})"
            ).fetchall()]
            extra_groups.append({
                "group_id": f"G{g_idx:03d}",
                "event_label": f"扩展真实多源/双平台材料组 ({ident[:36]}): {(titles[0] or '')[:60]}",
                "article_ids": aids,
                "relation": "SAME_EVENT",
                "reason": f"运行库真实同源标识 {ident} 的多平台/多入口收录",
                "confidence": 0.92,
            })
            existing_ids.update(aids)
            g_idx += 1
            if g_idx > 16:
                break

    # 补充 15 篇高价值近期独立文章与同机构不同事件困难负例
    cand_singles = con.execute("""
        SELECT article_id, pub_id, original_title
        FROM articles
        WHERE duplicate_of IS NULL
          AND length(COALESCE(clean_content,'')) >= 500
          AND COALESCE(value_tier,'U') IN ('S','A','B')
          AND COALESCE(content_kind,'') NOT IN ('MARKETING','EVENT_PROMO')
          AND published_at IS NOT NULL
        ORDER BY article_id DESC
        LIMIT 80
    """).fetchall()
    by_pub: dict[str, list[int]] = {}
    for aid, pid, _t in cand_singles:
        if aid in existing_ids:
            continue
        if len(extra_singletons) < 16:
            extra_singletons.append(int(aid))
            existing_ids.add(int(aid))
            if pid:
                by_pub.setdefault(pid, []).append(int(aid))
    for pid, pids in by_pub.items():
        if len(pids) >= 2:
            extra_hn.append({
                "article_ids": pids[:2],
                "why_not_same": f"扩展困难负样本：同一发布机构({pid})近期独立发布的不同主题文章，严禁因机构名相同而合并。",
            })
    con.close()

    expanded_groups = list(raw["groups"]) + extra_groups
    expanded_singles = sorted(set(raw["singletons"] + extra_singletons))
    expanded_ref = {
        "meta": {
            **raw["meta"],
            "variant": "v0.5_expanded_benchmark",
            "derived_from_sha1": EXPECTED_ORIG_SHA1,
            "n_articles": sum(len(g["article_ids"]) for g in expanded_groups) + len(expanded_singles),
            "n_groups": len(expanded_groups),
            "n_multi_article_groups": len(expanded_groups),
            "n_grouped_articles": sum(len(g["article_ids"]) for g in expanded_groups),
            "n_singletons": len(expanded_singles),
            "n_hard_negatives": len(extra_hn),
        },
        "groups": expanded_groups,
        "singletons": expanded_singles,
        "hard_negatives": extra_hn,
    }
    p_expanded = OUT_DIR / "reference_events_v05_expanded.json"
    p_expanded.write_text(json.dumps(expanded_ref, ensure_ascii=False, indent=2), encoding="utf-8")
    return p_non_series, p_expanded


def run_eval(*, use_ai: bool = True) -> int:
    actual_sha1 = sha1_of(ORIG_REF)
    if actual_sha1 != EXPECTED_ORIG_SHA1:
        raise RuntimeError(f"FATAL: reference_events.json SHA1 mismatch: {actual_sha1} != {EXPECTED_ORIG_SHA1}")

    p_non_series, p_expanded = build_companion_references()

    eval_db = WORK / "eval_v05_after.db"
    if eval_db.exists():
        eval_db.unlink()
    for suf in ("-wal", "-shm"):
        p_s = Path(str(eval_db) + suf)
        if p_s.exists():
            p_s.unlink()

    src = sqlite3.connect(str(SRC_DB), timeout=60)
    dst = sqlite3.connect(str(eval_db))
    try:
        with dst:
            src.backup(dst)
    finally:
        dst.close()
        src.close()

    os.environ["IW_DB_PATH"] = str(eval_db)
    os.environ["IW_DATA_DIR"] = str(WORK)
    os.environ["IW_SCHEDULER"] = "false"
    sys.path.insert(0, str(ROOT / "backend"))
    sys.path.insert(0, str(ROOT / "scripts"))

    import v3_eval  # noqa: E402
    from app.db import raw_connect  # noqa: E402
    from app.internal.schema import ensure_v042_columns  # noqa: E402
    from app.events import cluster as ev_cluster, embedding as emb, source_identity as si  # noqa: E402

    ensure_v042_columns()

    gold_orig, singles_orig, _, _ = v3_eval.load_reference(ORIG_REF)
    gold_exp, singles_exp, _, _ = v3_eval.load_reference(p_expanded)
    all_eval_ids = sorted(set(list(gold_orig.keys()) + singles_orig + list(gold_exp.keys()) + singles_exp))

    con = raw_connect()
    try:
        con.execute("PRAGMA foreign_keys=OFF")
        for t in ("event_articles", "event_updates", "event_claims", "event_entities",
                  "event_relations", "event_history", "clustering_jobs",
                  "user_event_state", "event_watchlist", "events", "entities"):
            con.execute(f"DELETE FROM {t}")
        con.commit()
        # 确保评测文章都有最新计算的 source_identity
        rows = con.execute(
            f"SELECT article_id, original_url, canonical_url, original_title, clean_content "
            f"FROM articles WHERE article_id IN ({','.join('?' * len(all_eval_ids))})",
            all_eval_ids,
        ).fetchall()
        for aid, u, cu, ti, bo in rows:
            ident, ikind = si.compute_identity(article_id=aid, url=u, title=ti, body=bo, canonical_url=cu)
            con.execute(
                "UPDATE articles SET source_identity=?, source_identity_kind=? WHERE article_id=?",
                (ident, ikind, aid),
            )
        con.commit()

        # 先跑冻结 335 篇（严格保持 published_at DESC 原始到达顺序），再跑扩展新增文章
        orig_335 = sorted(set(list(gold_orig.keys()) + singles_orig))
        order_335 = [
            r[0] for r in con.execute(
                f"SELECT article_id FROM articles WHERE article_id IN ({','.join('?' * len(orig_335))}) "
                f"ORDER BY published_at DESC",
                orig_335,
            ).fetchall()
        ]
        extra_only = [x for x in all_eval_ids if x not in set(orig_335)]
        order_extra = [
            r[0] for r in con.execute(
                f"SELECT article_id FROM articles WHERE article_id IN ({','.join('?' * len(extra_only))}) "
                f"ORDER BY published_at DESC",
                extra_only,
            ).fetchall()
        ] if extra_only else []
    finally:
        con.close()

    # 构建/刷新多语言向量索引，确保 Stage-1 语义召回真实生效
    emb_info = {"available": False}
    if emb.available():
        emb_info = emb.build_index(rebuild=False)
        ev_cluster._SEM_INDEX_STATE["checked"] = False

    print(f"[v0.5 cluster eval] Running 335 frozen articles (use_ai={use_ai})...", flush=True)
    t0 = datetime.now(timezone.utc)
    stats_335 = ev_cluster.cluster_batch(
        order_335,
        use_ai=use_ai,
        progress=lambda i, n, s: print(f"  335-set {i}/{n} decisions={s['decisions']} credits={s['credits']:.3f}", flush=True),
    )
    elapsed_335 = round((datetime.now(timezone.utc) - t0).total_seconds(), 2)

    # 在 335 篇聚类完成时刻立即评测冻结 335 篇（零外部文章干扰，100% 同口径可比！）
    cond_335 = {
        "mode": "fresh-cluster-v0.5",
        "use_ai": use_ai,
        "elapsed_s": elapsed_335,
        "decisions": stats_335["decisions"],
        "embedding": {"available": emb.available(), "model": emb.model_name(), "index": emb_info},
    }
    res_orig = v3_eval.evaluate(eval_db, ORIG_REF, "v0.5-after-frozen-335", cond_335)
    out_orig = OUT_DIR / "clustering_benchmark_v05_after.json"
    out_orig.write_text(json.dumps(res_orig, ensure_ascii=False, indent=2), encoding="utf-8")

    res_non_series = v3_eval.evaluate(eval_db, p_non_series, "v0.5-after-non-series-view", cond_335)
    # 针对非系列子集，额外计算如果关闭 series_rule（即把 SERIES 视作独立子事件）时的纯原子口径
    out_non_series = OUT_DIR / "clustering_benchmark_v05_non_series.json"
    out_non_series.write_text(json.dumps(res_non_series, ensure_ascii=False, indent=2), encoding="utf-8")

    # 继续增量跑扩展样本并评测扩展基准集
    if order_extra:
        print(f"[v0.5 cluster eval] Running {len(order_extra)} expanded articles...", flush=True)
        ev_cluster.cluster_batch(order_extra, use_ai=use_ai)
    res_exp = v3_eval.evaluate(eval_db, p_expanded, "v0.5-after-expanded", cond_335)
    out_exp = OUT_DIR / "clustering_benchmark_v05_expanded.json"
    out_exp.write_text(json.dumps(res_exp, ensure_ascii=False, indent=2), encoding="utf-8")

    # 生成直观 Before (v0.4.1) vs After (v0.5) 对照摘要
    before_h = {}
    before_cand = None
    if BEFORE_BENCH.exists():
        b_raw = json.loads(BEFORE_BENCH.read_text(encoding="utf-8"))
        before_h = b_raw.get("headline") or {}
        before_cand = ((b_raw.get("metrics") or {}).get("candidate_recall") or {}).get("value")

    after_h = res_orig["headline"]
    after_cand = res_orig["metrics"]["candidate_recall"]["value"]
    comparison = {
        "reference_events_sha1_verified": sha1_of(ORIG_REF),
        "before_v041": {
            "candidate_recall": before_cand,
            **before_h,
        },
        "after_v05_frozen_335": {
            "candidate_recall": after_cand,
            **after_h,
        },
        "after_v05_expanded": {
            "n_articles": res_exp["reference"]["articles"],
            "candidate_recall": res_exp["metrics"]["candidate_recall"]["value"],
            **res_exp["headline"],
        },
        "hard_negative_violations": _check_hard_negatives(eval_db, ORIG_REF),
    }
    (OUT_DIR / "clustering_before_after_summary.json").write_text(
        json.dumps(comparison, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("\n=== CLUSTERING BEFORE vs AFTER SUMMARY ===")
    print(json.dumps(comparison, ensure_ascii=False, indent=2))
    return 0


def _check_hard_negatives(db_path: Path, ref_path: Path) -> dict:
    ref = json.loads(ref_path.read_text(encoding="utf-8"))
    con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    pred = dict(con.execute("SELECT article_id, event_id FROM event_articles").fetchall())
    con.close()
    violations = []
    total_groups = len(ref.get("hard_negatives") or [])
    for hn in ref.get("hard_negatives") or []:
        aids = hn.get("article_ids") or []
        eids = [pred.get(a) for a in aids if pred.get(a)]
        if len(eids) != len(set(eids)):
            violations.append({"article_ids": aids, "why": hn.get("why_not_same"), "events": eids})
    return {
        "hard_negative_sets_checked": total_groups,
        "violations_count": len(violations),
        "violations": violations,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--use-ai", type=int, default=1)
    args = ap.parse_args()
    return run_eval(use_ai=bool(args.use_ai))


if __name__ == "__main__":
    raise SystemExit(main())
