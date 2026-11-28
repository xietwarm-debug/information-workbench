#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_reference_review.py —— 参考标注"发布系列"组复核（只读标注，不改一个字节）

背景：冻结标注 evidence/v0.3/reference_events.json 里 G001(16 篇/120 对)、G002(8 篇/28 对)
共 **148 个 gold 正对**（占全部 162 个 gold 正对的 91.4%），是召回率低的主因。
本脚本逐组给出：组内标题、发布机构、URL、发布时间、正文 5-gram 相似度、是否同批次、
是否同一原始材料，并按任务书"同事件＝对象+行为+时间+变化内容"四项给出
ORIGINAL_LABEL_KEEP / ORIGINAL_LABEL_QUESTIONABLE 与理由，最后给两种口径下的指标：
  A. 保持原标注（162 个 gold 正对）
  B. 有争议组被独立复核推翻（组内成员降为单例）
标注文件只读，脚本跑完前后各算一次 sha1，写入报告。

用法：
  python -X utf8 scripts/v41_reference_review.py \
      --db evidence/v0.4.1/evalA_before.db \
      --out evidence/v0.4.1/reference_review.json
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import itertools
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REF = ROOT / "evidence" / "v0.3" / "reference_events.json"
OUT = ROOT / "evidence" / "v0.4.1" / "reference_review.json"

# ---------------------------------------------------------------- 人工复核结论
# key=group_id；verdict + 判定依据（结论是分析者读标题/正文/时间后给出，
# 依据里的每个数字都由本脚本从库里重算，见 per-group evidence 段）
VERDICTS: dict[str, dict] = {
    "G001": {
        "verdict": "ORIGINAL_LABEL_QUESTIONABLE",
        "series_group": True,
        "why": "组内只有 105 是 v1.37 的发布公告，其余 15 篇是同一版本下**各自不同**的特性文章"
               "（Metrics API 转 GA、Pod Certificates、Storage Version Migration、DRA、HPA scale-to-zero、"
               "Rootless 转 Beta、工作负载感知调度、Node Lifecycle Conditions、就地扩缩抢占、原生直方图、"
               "Memory QoS、Pod 级资源管理器、Bind Mount 加固、PVC 最后使用时间…）；"
               "组内正文 5-gram Jaccard 仅 0.000–0.033，说明它们不是同一份材料的多次发布，"
               "而是同一主题（v1.37 版本）下的**不同变化**。按任务书四项中的"
               "『变化内容相同：报道的是同一处变化，而非同一主题下的不同变化』，除 105 之外不应合并。",
    },
    "G002": {
        "verdict": "ORIGINAL_LABEL_QUESTIONABLE",
        "series_group": True,
        "why": "组内 8 篇全部是 v1.36 的特性文章，**没有**主发布公告；标题只共享"
               "『Kubernetes v1.36:』前缀（Server-Side Sharded List and Watch、DRA 新驱动、"
               "Volume Group Snapshot GA、PSI Metrics GA、工作负载感知调度、Service ExternalIPs 移除、"
               "Mixed Version Proxy Beta、CCM 路由同步指标），正文 5-gram Jaccard 0.000–0.001。"
               "『对象』层面共享版本号，但『变化内容』层面是 8 处不同变化 → 按任务书定义不应合并。",
    },
    "G003": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "同一次统计发布的三份配套材料（正文 Official Statistics / 数据表 EVCI / 说明页 Guidance），"
               "发布时间 09:30:05、09:30:05、09:30:07（秒级同刻），同一 reference date（1 October 2026），"
               "说明页自述为该统计的 supporting documents；对象、行为、时点、变化内容四项一致。",
    },
    "G004": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "同一演习 JPMRC Rotation 27-01 的 4 篇连续报道，同一站点 war.gov，"
               "2026-11-06→11-18 覆盖同一演习期（标注口径明确允许『同一演习期』作为一个连续过程）。",
    },
    "G005": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "同一次结果数据集发布的两个投票类型切分，同一天相隔 26 分钟，正文 5-gram Jaccard 0.871"
               "（除投票类型外近乎逐字相同），字段清单一致。",
    },
    "G006": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "两篇 source_identity 完全相同（同一 DOI 10.5281/zenodo.24583140），标题逐字相同，"
               "正文 Jaccard 0.86 —— 同一份原始材料的两次登记，属同一发布行为。",
    },
    "G007": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "标题逐字相同，同日两次登记（DOI …24127922 与 …24127921，同一「数据与代码」包的 data/code 两个 DOI），"
               "正文 Jaccard 0.56，属同一材料的多份登记（形态 C）。",
    },
    "G008": {
        "verdict": "ORIGINAL_LABEL_KEEP",
        "series_group": False,
        "why": "BoE 与 FCA 对同一份联合咨询公告（BoE/FCA/PRA 网络韧性指引）的两次发布，同日 2026-11-19，"
               "正文 Jaccard 0.778，跨信源同一公告（形态 D）。",
    },
    "G009": {
        "verdict": "ORIGINAL_LABEL_QUESTIONABLE",
        "series_group": False,
        "why": "两篇不同信源、正文 Jaccard 0.000，相隔 6 天（2026-10-30 Cloudflare 追踪利用与修补 / "
               "2026-11-05 PSF 记录生态应对），更接近『同一根事件的后续进展（EVENT_UPDATE）』，"
               "而非同一时间点上的同一处变化；标注自身置信度仅 0.60。",
    },
}


def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def shingles(txt: str | None, n: int = 5) -> set:
    t = re.sub(r"\s+", " ", (txt or "").lower())
    w = re.findall(r"\w+", t)
    return {tuple(w[i:i + n]) for i in range(max(0, len(w) - n + 1))}


def jac(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


def bcubed(ids, gold, pred):
    by_gold, by_pred = collections.defaultdict(set), collections.defaultdict(set)
    for aid in ids:
        g = gold.get(aid)
        by_gold[("G", g) if g else ("GS", aid)].add(aid)
        p = pred.get(aid)
        by_pred[("P", p) if p else ("PS", aid)].add(aid)
    sp = sr = 0.0
    for aid in ids:
        g = gold.get(aid)
        p = pred.get(aid)
        gc = by_gold[("G", g) if g else ("GS", aid)]
        pc = by_pred[("P", p) if p else ("PS", aid)]
        inter = len(gc & pc)
        sp += inter / len(pc)
        sr += inter / len(gc)
    n = len(ids)
    return {"precision": sp / n, "recall": sr / n, "f1": 2 * sp * sr / (n * (sp + sr))}


def pairwise(ids, gold, pred):
    gp, pp = set(), set()
    for a, b in itertools.combinations(ids, 2):
        if gold.get(a) and gold.get(a) == gold.get(b):
            gp.add((a, b))
        if pred.get(a) and pred.get(a) == pred.get(b):
            pp.add((a, b))
    tp = len(gp & pp)
    p = tp / len(pp) if pp else 0.0
    r = tp / len(gp) if gp else 0.0
    f1 = 2 * tp / (len(pp) + len(gp)) if (pp or gp) else 0.0
    return {"tp": tp, "pred_pairs": len(pp), "gold_pairs": len(gp),
            "precision": p, "recall": r, "f1": f1,
            "false_merge_pairs": len(pp - gp), "missed_pairs": len(gp - pp)}


def candidate_recall(pairs, snap_jobs, pred):
    hit = tot = 0
    miss = []
    for a, b in pairs:
        job = snap_jobs.get(b) or {}
        cj = job.get("cluster") or {}
        if not cj:
            continue
        tot += 1
        ae = pred.get(a)
        cands = [c.get("event_id") for c in (cj.get("candidates") or [])]
        if ae and (ae in cands or pred.get(b) == ae):
            hit += 1
        else:
            miss.append([a, b])
    return {"value": round(hit / tot, 4) if tot else None, "hits": hit, "total": tot,
            "misses": miss[:20]}


def read_snapshot(db: Path, ids: list[int]):
    con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
    try:
        marks = ",".join("?" * len(ids))
        pred = dict(con.execute(
            "SELECT article_id, event_id FROM event_articles WHERE article_id IN (%s)"
            % marks, ids).fetchall())
        jobs = collections.defaultdict(dict)
        for aid, dec, cands in con.execute(
                "SELECT article_id, decision, candidates FROM clustering_jobs "
                "WHERE job_type='cluster' AND article_id IN (%s)" % marks, ids).fetchall():
            try:
                cl = json.loads(cands) if cands else []
            except Exception:
                cl = []
            jobs[aid]["cluster"] = {"decision": dec, "candidates": cl}
        arrival = {aid: i for i, (aid,) in enumerate(con.execute(
            "SELECT article_id FROM articles WHERE article_id IN (%s) ORDER BY published_at DESC"
            % marks, ids).fetchall())}
    finally:
        con.close()
    return {"pred": pred, "jobs": dict(jobs), "arrival": arrival}


def group_evidence(ref: dict, con, gold: dict) -> dict:
    out = {}
    for g in ref["groups"]:
        ids = [int(x) for x in g["article_ids"]]
        rows = []
        for aid in ids:
            r = con.execute(
                "SELECT a.article_id, COALESCE(p.name,''), a.published_at, "
                "COALESCE(a.original_title,''), COALESCE(a.title_zh,''), "
                "COALESCE(a.original_url,''), COALESCE(a.canonical_url,''), "
                "COALESCE(a.source_identity,''), COALESCE(a.clean_content,'') "
                "FROM articles a LEFT JOIN publisher p ON p.pub_id = a.pub_id "
                "WHERE a.article_id = ?", (aid,)).fetchone()
            rows.append({"article_id": r[0], "publisher": r[1],
                         "published_at": str(r[2])[:19] if r[2] else None,
                         "title": r[3] or r[4], "title_zh": r[4],
                         "url": r[5] or r[6], "source_identity": r[7],
                         "_body": r[8] or ""})
        sims = []
        for i, j in itertools.combinations(range(len(rows)), 2):
            sims.append({"pair": [rows[i]["article_id"], rows[j]["article_id"]],
                         "content_5gram_jaccard": round(
                             jac(shingles(rows[i]["_body"]), shingles(rows[j]["_body"])), 3)})
        times = [r["published_at"] for r in rows if r["published_at"]]
        pubs = sorted({r["publisher"] for r in rows if r["publisher"]})
        idents = sorted({r["source_identity"] for r in rows if r["source_identity"]})
        verdict = VERDICTS.get(g["group_id"], {"verdict": "UNREVIEWED", "why": ""})
        out[g["group_id"]] = {
            "group_id": g["group_id"],
            "label": g["event_label"],
            "label_confidence": g.get("confidence"),
            "relation": g.get("relation"),
            "n_articles": len(ids),
            "n_gold_pairs": len(ids) * (len(ids) - 1) // 2,
            "publishers": pubs,
            "n_distinct_source_identity": len(idents),
            "same_source_identity_all": len(idents) == 1,
            "time_span": {"min": min(times) if times else None,
                          "max": max(times) if times else None},
            "same_batch": (bool(times) and (max(times)[:10] == min(times)[:10])),
            "content_similarity": {"min": min((s["content_5gram_jaccard"] for s in sims),
                                              default=None),
                                   "max": max((s["content_5gram_jaccard"] for s in sims),
                                              default=None)},
            "verdict": verdict["verdict"],
            "series_group": verdict.get("series_group", False),
            "verdict_reason": verdict["why"],
            "articles": [{k: v for k, v in r.items() if k != "_body"} for r in rows],
            "pair_similarities": sims if len(sims) <= 30 else (
                "省略：%d 对，最小 %.3f / 最大 %.3f" % (
                    len(sims), min(s["content_5gram_jaccard"] for s in sims),
                    max(s["content_5gram_jaccard"] for s in sims))),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="重跑后的评测库快照（用于算两种口径的指标）")
    ap.add_argument("--db-before", default="", help="可选：修复前的快照，同时给出修复前的两种口径")
    ap.add_argument("--out", default=str(OUT))
    a = ap.parse_args()
    db = Path(a.db).resolve()
    out = Path(a.out).resolve()

    sha_before = sha1_file(REF)
    ref = json.loads(REF.read_text(encoding="utf-8"))
    gold_orig, group_ids = {}, {}
    for g in ref["groups"]:
        for aid in g["article_ids"]:
            gold_orig[int(aid)] = g["group_id"]
            group_ids[int(aid)] = g["group_id"]
    singles = [int(x) for x in ref["singletons"]]
    ids = sorted(set(list(gold_orig.keys()) + singles))

    snap = read_snapshot(db, ids)
    pred = snap["pred"]

    con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
    try:
        groups_ev = group_evidence(ref, con, gold_orig)
    finally:
        con.close()

    questionable_series = [g for g, v in VERDICTS.items()
                           if v["verdict"] == "ORIGINAL_LABEL_QUESTIONABLE" and v["series_group"]]
    questionable_all = [g for g, v in VERDICTS.items()
                        if v["verdict"] == "ORIGINAL_LABEL_QUESTIONABLE"]

    def metrics_with(gold: dict, snapshot: dict) -> dict:
        gp = set()
        for a, b in itertools.combinations(ids, 2):
            if gold.get(a) and gold.get(a) == gold.get(b):
                gp.add((a, b))
        ordered = [(a, b) if snapshot["arrival"].get(a, 1 << 30) < snapshot["arrival"].get(b, 1 << 30)
                   else (b, a) for a, b in sorted(gp)]
        return {"pairwise": pairwise(ids, gold, snapshot["pred"]),
                "bcubed": bcubed(ids, gold, snapshot["pred"]),
                "candidate_recall": candidate_recall(ordered, snapshot["jobs"], snapshot["pred"])}

    def bundle(snapshot: dict) -> dict:
        m_keep = metrics_with(gold_orig, snapshot)
        m_series = metrics_with({a: g for a, g in gold_orig.items()
                                 if g not in questionable_series}, snapshot)
        m_all = metrics_with({a: g for a, g in gold_orig.items()
                              if g not in questionable_all}, snapshot)
        return {
            "A_keep_original_labels": {
                "gold_pairs": m_keep["pairwise"]["gold_pairs"],
                "pairwise_recall": round(m_keep["pairwise"]["recall"], 4),
                "pairwise_precision": round(m_keep["pairwise"]["precision"], 4),
                "pairwise_f1": round(m_keep["pairwise"]["f1"], 4),
                "bcubed_recall": round(m_keep["bcubed"]["recall"], 4),
                "bcubed_precision": round(m_keep["bcubed"]["precision"], 4),
                "candidate_recall": m_keep["candidate_recall"]["value"],
                "tp": m_keep["pairwise"]["tp"],
            },
            "B_series_groups_overturned": {
                "assumption": "G001+G002 被判为『不是同一事件』，这两组的 24 篇降为单例",
                "overturned_groups": questionable_series,
                "overturned_gold_pairs": series_pairs,
                "gold_pairs": m_series["pairwise"]["gold_pairs"],
                "pairwise_recall": round(m_series["pairwise"]["recall"], 4),
                "pairwise_precision": round(m_series["pairwise"]["precision"], 4),
                "pairwise_f1": round(m_series["pairwise"]["f1"], 4),
                "bcubed_recall": round(m_series["bcubed"]["recall"], 4),
                "bcubed_precision": round(m_series["bcubed"]["precision"], 4),
                "candidate_recall": m_series["candidate_recall"]["value"],
                "tp": m_series["pairwise"]["tp"],
            },
            "C_all_questionable_overturned_sensitivity": {
                "assumption": "G001+G002+G009 一并推翻（G009 只影响 1 个 gold 对）",
                "overturned_groups": questionable_all,
                "overturned_gold_pairs": all_pairs,
                "gold_pairs": m_all["pairwise"]["gold_pairs"],
                "pairwise_recall": round(m_all["pairwise"]["recall"], 4),
                "pairwise_precision": round(m_all["pairwise"]["precision"], 4),
                "pairwise_f1": round(m_all["pairwise"]["f1"], 4),
                "bcubed_recall": round(m_all["bcubed"]["recall"], 4),
                "bcubed_precision": round(m_all["bcubed"]["precision"], 4),
                "candidate_recall": m_all["candidate_recall"]["value"],
                "tp": m_all["pairwise"]["tp"],
            },
        }

    series_pairs = sum(groups_ev[g]["n_gold_pairs"] for g in questionable_series)
    all_pairs = sum(groups_ev[g]["n_gold_pairs"] for g in questionable_all)
    calibers = bundle(snap)
    calibers_before = None
    if a.db_before:
        snap_b = read_snapshot(Path(a.db_before).resolve(), ids)
        calibers_before = bundle(snap_b)

    result = {
        "schema": "v41/reference_review",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "reference_file": str(REF),
        "reference_sha1_before": sha_before,
        "reference_is_unmodified": None,        # 下面写文件后再校验
        "frozen_claim": "本脚本只读 reference_events.json；未修改、未增删任何标注。",
        "eval_db": str(db),
        "criteria": (
            "按任务书『同一事件＝对象相同 + 行为相同 + 时间相容 + 变化内容相同』四项判定；"
            "『变化内容相同』要求是同一处变化，而不是同一主题下的不同变化。"
            "证据：同批次（同日/同秒级发布）、同一原始材料（source_identity/DOI 相同 或 正文 5-gram "
            "Jaccard）、组内标题与 URL 是否指向同一份材料。"
        ),
        "groups_reviewed": len(groups_ev),
        "questionable_series_groups": questionable_series,
        "questionable_series_gold_pairs": series_pairs,
        "questionable_all_groups": questionable_all,
        "questionable_all_gold_pairs": all_pairs,
        "total_gold_pairs": len(set(
            p for p in itertools.combinations(ids, 2)
            if gold_orig.get(p[0]) and gold_orig.get(p[0]) == gold_orig.get(p[1]))),
        "groups": groups_ev,
        "recall_two_calibers": calibers,
        "recall_two_calibers_before_fix": calibers_before,
        "note_on_metrics": (
            "两种口径用的是同一份聚类结果（同一 --db 快照），只换 gold 分组；"
            "A 与 B 的差完全来自 148 个『发布系列』gold 正对被移除。"
            "B 口径不等于『算法变好』：它说明的是『若这 148 个待复核标注不成立，"
            "当前召回率应如何解读』，两把尺子都必须报。"
        ),
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    sha_after = sha1_file(REF)
    result["reference_sha1_after"] = sha_after
    result["reference_is_unmodified"] = (sha_after == sha_before)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=== 参考标注复核 ===")
    print("  标注 sha1 修复前/后： %s / %s  -> %s" % (
        sha_before[:12], sha_after[:12],
        "未改动" if sha_after == sha_before else "！已变化"))
    for gid, g in groups_ev.items():
        print("  %s n=%2d pairs=%3d conf=%.2f sim=%.3f-%.3f %s" % (
            gid, g["n_articles"], g["n_gold_pairs"], g["label_confidence"] or 0,
            (g["content_similarity"]["min"] if isinstance(g["content_similarity"]["min"], float) else 0),
            (g["content_similarity"]["max"] if isinstance(g["content_similarity"]["max"], float) else 0),
            g["verdict"]))
    print("  A 保持原标注：gold 对=%d  pairwise R=%.4f  B-cubed R=%.4f  候选召回=%s" % (
        calibers["A_keep_original_labels"]["gold_pairs"],
        calibers["A_keep_original_labels"]["pairwise_recall"],
        calibers["A_keep_original_labels"]["bcubed_recall"],
        calibers["A_keep_original_labels"]["candidate_recall"]))
    print("  B 发布系列被推翻：gold 对=%d  pairwise R=%.4f  B-cubed R=%.4f  候选召回=%s" % (
        calibers["B_series_groups_overturned"]["gold_pairs"],
        calibers["B_series_groups_overturned"]["pairwise_recall"],
        calibers["B_series_groups_overturned"]["bcubed_recall"],
        calibers["B_series_groups_overturned"]["candidate_recall"]))
    print("  C 全部争议推翻：  gold 对=%d  pairwise R=%.4f  B-cubed R=%.4f" % (
        calibers["C_all_questionable_overturned_sensitivity"]["gold_pairs"],
        calibers["C_all_questionable_overturned_sensitivity"]["pairwise_recall"],
        calibers["C_all_questionable_overturned_sensitivity"]["bcubed_recall"]))
    if calibers_before:
        print("  [修复前] A: gold 对=%d pairwise R=%.4f B-cubed R=%.4f | B: gold 对=%d R=%.4f R=%.4f" % (
            calibers_before["A_keep_original_labels"]["gold_pairs"],
            calibers_before["A_keep_original_labels"]["pairwise_recall"],
            calibers_before["A_keep_original_labels"]["bcubed_recall"],
            calibers_before["B_series_groups_overturned"]["gold_pairs"],
            calibers_before["B_series_groups_overturned"]["pairwise_recall"],
            calibers_before["B_series_groups_overturned"]["bcubed_recall"]))
    print("报告：", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
