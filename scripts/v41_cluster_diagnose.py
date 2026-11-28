#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_cluster_diagnose.py —— 聚类误匹配根因诊断（只诊断，不改标注、不改算法）

输入：
  --db   重跑后的库快照（含 clustering_jobs / event_articles / events）
  --bench 同一快照的评测报告（scripts/v3_eval.py 产出，用于对齐 headline 与口径）
  --reference 冻结标注（默认 evidence/v0.3/reference_events.json，只读）

输出（--out，默认 evidence/v0.4.1/cluster_diagnosis.json）：
  · 每一个错误配对的完整证据：两篇标题、出版机构、发布时间、gold 组、pred 事件、
    算法分数/各分量/规则理由/模型判定与理由、以及根因分类
  · 误合并对（pred 正对 - gold 正对）全部逐条
  · 漏合并对（gold 正对 - pred 正对）全部逐条
  · 各根因计数与占比（误合并侧 / 漏合并侧 / 合计）

根因分类（固定词表，与任务书一致）：
  CANDIDATE_MISS               候选未召回：同 gold 组的事件根本没进候选列表
  TITLE_SIM_FALSE_POSITIVE     标题相似导致误判（无其它可区分信号，纯词面重合）
  ENTITY_ERROR                 实体抽取/主体识别错误，把不同对象当成同一主体
  TIME_BOUNDARY                时间/周期/版本边界守卫失效（July vs June、1.29.3 vs 1.29.2）
  SAME_ORG_DIFFERENT_EVENT     同机构+同模板但不同事件（不同阶段/不同对象切片）
  SAME_TOPIC_DIFFERENT_EVENT   同主题/同厂商但不同事件（不同产品/不同研究）
  SOURCE_IDENTITY_ERROR        原始材料身份判定错误（同稿多仓/多平台登记被判成两个事件，或反之）
  AI_BOUNDARY_ERROR            候选已召回、分数进入判定带，但模型边界判断错误
  REFERENCE_DISPUTE            错误来自参考标注本身有争议（标注置信度低，按任务书定义不应合并）

用法：
  python -X utf8 scripts/v41_cluster_diagnose.py \
      --db evidence/v0.4.1/evalA_before.db \
      --bench evidence/v0.4.1/benchmark_before.json \
      --out evidence/v0.4.1/cluster_diagnosis.json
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
sys.path.insert(0, str(ROOT / "backend"))

from app.events.core import (build_seed, jaccard, norm_text, tokens,   # noqa: E402
                             TIME_WINDOW_DAYS)
from app.events.matching import (_core_title, period_conflict,   # noqa: E402
                                 period_tokens, recall_candidates, score_pair,
                                 version_conflict, versions_in,
                                 JUDGE_LOW, AUTO_SAME)

DEFAULT_REF = ROOT / "evidence" / "v0.3" / "reference_events.json"
DEFAULT_OUT = ROOT / "evidence" / "v0.4.1" / "cluster_diagnosis.json"

# 参考标注里"同一版本发布系列"的两组：eval_labeling_notes.md §5 已自认边界可争议
# （置信度 0.72/0.78，"发布系列是否算一个事件"存在合理分歧）。
SERIES_GROUPS = ("G001", "G002")

CATS = ("CANDIDATE_MISS", "TITLE_SIM_FALSE_POSITIVE", "ENTITY_ERROR", "TIME_BOUNDARY",
        "SAME_ORG_DIFFERENT_EVENT", "SAME_TOPIC_DIFFERENT_EVENT", "SOURCE_IDENTITY_ERROR",
        "AI_BOUNDARY_ERROR", "REFERENCE_DISPUTE")


# --------------------------------------------------------------------------- #
def sha1_file(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_reference(path: Path) -> dict:
    ref = json.loads(path.read_text(encoding="utf-8"))
    gold, group_of = {}, {}
    for g in ref["groups"]:
        for aid in g["article_ids"]:
            gold[aid] = g["group_id"]
            group_of[aid] = g
    singles = [int(x) for x in (ref.get("singletons") or [])]
    hn_pairs, hn_of = set(), {}
    for hn in (ref.get("hard_negatives") or []):
        ids = [int(x) for x in hn["article_ids"]]
        for a, b in itertools.combinations(sorted(ids), 2):
            hn_pairs.add((a, b))
            hn_of[(a, b)] = hn.get("why_not_same") or ""
    return {"gold": gold, "group_of": group_of, "singles": singles,
            "hn_pairs": hn_pairs, "hn_of": hn_of, "raw": ref}


def read_snapshot(db: Path, eval_ids: list[int]) -> dict:
    import sqlite3

    con = sqlite3.connect("file:%s?mode=ro" % db.as_posix(), uri=True)
    try:
        marks = ",".join("?" * len(eval_ids))
        pred, rel = {}, {}
        for aid, eid, rt in con.execute(
                "SELECT article_id, event_id, relation_type FROM event_articles "
                "WHERE article_id IN (%s)" % marks, eval_ids).fetchall():
            pred[aid] = eid
            rel[aid] = rt
        jobs = {}
        for aid, jt, dec, eid, cands, conf, reason, model in con.execute(
                "SELECT article_id, job_type, decision, event_id, candidates, confidence, "
                "reason, model FROM clustering_jobs WHERE article_id IN (%s)" % marks,
                eval_ids).fetchall():
            try:
                cl = json.loads(cands) if cands else []
            except Exception:
                cl = []
            cur = jobs.setdefault(aid, {})
            cur[jt] = {"decision": dec, "event_id": eid, "candidates": cl,
                       "confidence": conf, "reason": reason, "model": model}
        ev = {}
        for r in con.execute(
                "SELECT event_id, title_zh, title_original, COALESCE(summary,''), event_type, "
                "occurred_at, occurred_precision, article_count, independent_source_count, "
                "first_reported_at, COALESCE(entity_key,''), COALESCE(merged_into,'') "
                "FROM events").fetchall():
            ev[r[0]] = {"title_zh": r[1], "title_original": r[2], "summary": r[3],
                        "event_type": r[4], "occurred_at": r[5], "occurred_precision": r[6],
                        "article_count": r[7], "independent_source_count": r[8],
                        "first_reported_at": r[9], "entity_key": r[10],
                        "merged_into": r[11]}
        arts = {}
        for r in con.execute(
                "SELECT a.article_id, a.pub_id, COALESCE(p.name,''), a.published_at, "
                "COALESCE(a.title_zh,''), COALESCE(a.original_title,''), "
                "COALESCE(a.primary_domain,''), COALESCE(a.content_kind,''), "
                "COALESCE(a.source_identity,''), COALESCE(a.source_identity_kind,'') "
                "FROM articles a LEFT JOIN publisher p ON p.pub_id = a.pub_id "
                "WHERE a.article_id IN (%s)" % marks, eval_ids).fetchall():
            arts[r[0]] = {"pub_id": r[1], "publisher": r[2], "published_at": r[3],
                          "title_zh": r[4], "title_original": r[5], "domain": r[6],
                          "content_kind": r[7], "source_identity": r[8],
                          "source_identity_kind": r[9]}
        arrival = {}
        for i, (aid,) in enumerate(con.execute(
                "SELECT article_id FROM articles WHERE article_id IN (%s) "
                "ORDER BY published_at DESC" % marks, eval_ids).fetchall()):
            arrival[aid] = i
        # ---- 重放用：文章完整字段 + L2 分析结果（只读，用于离线重算 seed）
        raw = {}
        for r in con.execute(
                "SELECT a.article_id, COALESCE(a.original_title,''), COALESCE(a.title_zh,''), "
                "COALESCE(a.summary_zh,''), COALESCE(a.clean_content,''), "
                "COALESCE(a.content_kind,''), COALESCE(a.primary_domain,''), "
                "COALESCE(a.source_tier,''), COALESCE(a.value_tier,''), a.global_importance, "
                "a.published_at, COALESCE(a.time_state,''), COALESCE(a.topic_tags,'') "
                "FROM articles a WHERE a.article_id IN (%s)" % marks, eval_ids).fetchall():
            raw[r[0]] = {"title": r[1], "title_zh": r[2], "summary_zh": r[3], "body": r[4],
                         "content_kind": r[5], "primary_domain": r[6], "source_tier": r[7],
                         "value_tier": r[8], "global_importance": r[9],
                         "published_at": r[10], "time_state": r[11], "topic_tags": r[12]}
        analysis = {}
        for r in con.execute(
                "SELECT aa.article_id, COALESCE(aa.summary_one_line,''), COALESCE(aa.key_facts,''), "
                "COALESCE(aa.topics,'') FROM article_analysis aa WHERE aa.article_id IN (%s) "
                "AND aa.analyzed_at = (SELECT MAX(analyzed_at) FROM article_analysis "
                "WHERE article_id = aa.article_id)" % marks, eval_ids).fetchall():
            analysis[r[0]] = {"summary_one_line": r[1], "key_facts": r[2], "topics": r[3]}
        # ---- 重放用：事件索引项（等价于 cluster._make_index_item 的 SQL 版本）
        ev_ents = collections.defaultdict(set)
        for eid, name in con.execute(
                "SELECT ee.event_id, en.name FROM event_entities ee "
                "JOIN entities en ON en.entity_id = ee.entity_id").fetchall():
            if name:
                ev_ents[eid].add(norm_text(name))
        ev_pubs = collections.defaultdict(set)
        ev_topics = collections.defaultdict(set)
        ev_last = {}
        for eid, pname, tags, pub_at in con.execute(
                "SELECT ea.event_id, COALESCE(p.name,''), COALESCE(a.topic_tags,''), a.published_at "
                "FROM event_articles ea JOIN articles a ON a.article_id = ea.article_id "
                "LEFT JOIN publisher p ON p.pub_id = a.pub_id").fetchall():
            if pname:
                ev_pubs[eid].add(norm_text(pname))
            for t in (tags or "").split(","):
                if t.strip():
                    ev_topics[eid].add(norm_text(t))
            if pub_at and (eid not in ev_last or str(pub_at) > str(ev_last[eid])):
                ev_last[eid] = pub_at
        for eid, meta in ev.items():
            meta["entity_set"] = ev_ents.get(eid, set())
            meta["publisher_set"] = ev_pubs.get(eid, set())
            meta["topic_norm"] = ev_topics.get(eid, set())
            meta["last_evidence_at"] = ev_last.get(eid)
            meta["token_set"] = tokens(" ".join([meta.get("title_zh") or "",
                                                 meta.get("title_original") or "",
                                                 meta.get("summary") or ""]))
    finally:
        con.close()
    return {"pred": pred, "relation": rel, "jobs": jobs, "events": ev,
            "articles": arts, "arrival": arrival, "raw": raw, "analysis": analysis}


# --------------------------------------------------------------------------- #
def pair_evidence(a: int, b: int, snap: dict, ref: dict) -> dict:
    """两篇文章的可比证据：标题/出版机构/时间/标题相似度/守卫命中情况"""
    aa, ab = snap["articles"].get(a, {}), snap["articles"].get(b, {})
    ta = aa.get("title_original") or aa.get("title_zh") or ""
    tb = ab.get("title_original") or ab.get("title_zh") or ""
    va, vb = versions_in(ta), versions_in(tb)
    pa, pb = period_tokens(ta), period_tokens(tb)
    same_pub = bool(aa.get("pub_id")) and aa.get("pub_id") == ab.get("pub_id")
    same_identity = bool(aa.get("source_identity")) and \
        aa.get("source_identity") == ab.get("source_identity")
    return {
        "a": a, "b": b,
        "a_title": ta, "b_title": tb,
        "a_title_zh": aa.get("title_zh") or "",
        "b_title_zh": ab.get("title_zh") or "",
        "a_publisher": aa.get("publisher") or "", "b_publisher": ab.get("publisher") or "",
        "a_pub_id": aa.get("pub_id"), "b_pub_id": ab.get("pub_id"),
        "a_published_at": str(aa.get("published_at") or ""),
        "b_published_at": str(ab.get("published_at") or ""),
        "a_domain": aa.get("domain"), "b_domain": ab.get("domain"),
        "a_content_kind": aa.get("content_kind"), "b_content_kind": ab.get("content_kind"),
        "same_publisher": same_pub,
        "same_source_identity": same_identity,
        "a_source_identity": aa.get("source_identity") or "",
        "b_source_identity": ab.get("source_identity") or "",
        "a_source_identity_kind": aa.get("source_identity_kind") or "",
        "b_source_identity_kind": ab.get("source_identity_kind") or "",
        "title_jaccard": round(jaccard(tokens(ta), tokens(tb)), 4),
        "core_title_jaccard": round(jaccard(tokens(_core_title(ta)),
                                            tokens(_core_title(tb))), 4),
        "a_versions": sorted(va), "b_versions": sorted(vb),
        "a_periods": sorted(pa), "b_periods": sorted(pb),
        "version_conflict": version_conflict(ta, tb),
        "period_conflict": period_conflict(ta, tb),
        "gold_a": ref["gold"].get(a) or "SINGLETON",
        "gold_b": ref["gold"].get(b) or "SINGLETON",
        "in_hard_negatives": (min(a, b), max(a, b)) in ref["hn_pairs"],
        "hard_negative_note": ref["hn_of"].get((min(a, b), max(a, b)), ""),
    }


def _later(a: int, b: int, snap: dict) -> tuple[int, int]:
    ra, rb = snap["arrival"].get(a, 1 << 30), snap["arrival"].get(b, 1 << 30)
    return (a, b) if ra < rb else (b, a)


def _algo_view(a: int, b: int, snap: dict) -> dict:
    """后到文章那次的聚类决定：候选里对方的排名/分数/分量/规则理由，以及模型判定"""
    first, later = _later(a, b, snap)
    job = (snap["jobs"].get(later) or {})
    cj = job.get("cluster") or {}
    jj = job.get("judge") or {}
    partner_event = snap["pred"].get(first)
    # 候选列表（cluster job 最多存 8 条；judge job 存 5 条）
    rank, cand = None, None
    for i, c in enumerate(cj.get("candidates") or [], 1):
        if partner_event and c.get("event_id") == partner_event:
            rank, cand = i, c
            break
    judge_rank, judge_cand = None, None
    for i, c in enumerate(jj.get("candidates") or [], 1):
        if partner_event and c.get("event_id") == partner_event:
            judge_rank, judge_cand = i, c
            break
    top = (cj.get("candidates") or [None])[0]
    return {
        "first_arrived": first, "later_arrived": later,
        "later_decision": cj.get("decision"),
        "later_confidence": cj.get("confidence"),
        "later_rule_reason": cj.get("reason"),
        "judge_decision": jj.get("decision"),
        "judge_reason": jj.get("reason"),
        "judge_model": jj.get("model"),
        "partner_event_of_first": partner_event,
        "partner_candidate_rank": rank,
        "partner_candidate": cand,
        "partner_candidate_rank_in_judge": judge_rank,
        "partner_candidate_in_judge": judge_cand,
        "top_candidate": top,
        "n_candidates_logged": len(cj.get("candidates") or []),
    }


def _dt(v):
    from datetime import datetime as _d
    if v is None or v == "":
        return None
    if isinstance(v, _d):
        return v
    s = str(v).replace(" ", "T")[:19]
    try:
        return _d.fromisoformat(s)
    except ValueError:
        return None


def build_seed_offline(aid: int, snap: dict):
    """等价于 cluster.seed_from_article()，但只读 SQL + 纯函数（不建 ORM 会话）"""
    r = snap["raw"].get(aid)
    if not r:
        return None
    an = snap["analysis"].get(aid) or {}
    facts = []
    raw_facts = an.get("key_facts") or "[]"
    try:
        facts = json.loads(raw_facts) if isinstance(raw_facts, str) else list(raw_facts or [])
    except Exception:
        facts = []
    tags = [x for x in (r.get("topic_tags") or "").split(",") if x]
    if not tags and an.get("topics"):
        try:
            tags = [str(t) for t in (json.loads(an["topics"]) or [])][:6]
        except Exception:
            tags = []
    return build_seed(
        article_id=aid, title=r.get("title") or None, title_zh=r.get("title_zh") or None,
        summary_zh=(r.get("summary_zh") or an.get("summary_one_line") or None),
        body=r.get("body") or "", content_kind=r.get("content_kind") or None,
        primary_domain=r.get("primary_domain") or None,
        publisher=(snap["articles"].get(aid) or {}).get("publisher") or None,
        source_tier=r.get("source_tier") or None, value_tier=r.get("value_tier") or None,
        global_importance=r.get("global_importance"),
        published_at=_dt(r.get("published_at")), time_state=r.get("time_state") or None,
        topic_tags=tags, key_facts=facts, rule_tier=r.get("value_tier"))


def replay_recall(a: int, b: int, snap: dict) -> dict:
    """离线重放：用最终事件状态重建索引项，重算"后到文章 vs 同组伙伴事件"的召回与打分

    注意：重建的不是历史快照（聚类是流式的），只用于解释"这条边为什么没被召回/为什么被误并"。
    """
    first, later = _later(a, b, snap)
    seed = build_seed_offline(later, snap)
    aid_first, aid_later = first, later
    eid = snap["pred"].get(aid_first)
    ev = snap["events"].get(eid) or {}
    if seed is None or not ev:
        return {"available": False}
    item = dict(ev)
    item["event_id"] = eid
    item["occurred_at"] = _dt(ev.get("occurred_at"))
    item["first_reported_at"] = _dt(ev.get("first_reported_at"))
    item["last_evidence_at"] = _dt(ev.get("last_evidence_at"))
    item.setdefault("numbers", [])
    item.setdefault("topic_tags", [])
    # 召回门槛逐条判定（与 matching.recall_candidates 一致）
    gate_type = (ev.get("event_type") == seed.event_type)
    gate_time = None
    ref_time = seed.occurred_at or seed.published_at
    ev_time = item.get("occurred_at") or item.get("first_reported_at")
    window = TIME_WINDOW_DAYS.get(seed.event_type, 180)
    if ref_time and ev_time:
        gap = abs((ref_time - ev_time).total_seconds()) / 86400.0
        gate_time = {"gap_days": round(gap, 2), "window_days": window,
                     "inside_window_x15": gap <= window * 1.5}
    ent_seed = {norm_text(x) for k in ("organizations", "products", "regulations")
                for x in (seed.entities.get(k) or [])}
    ent_ev = set(ev.get("entity_set") or set())
    title_jac = jaccard(seed.token_set, set(ev.get("token_set") or set()))
    same_pub = bool(seed.publisher) and norm_text(seed.publisher) in (
        ev.get("publisher_set") or set()) and title_jac >= 0.18
    quick = {"fts_hit": None, "ent_overlap": bool(ent_ev & ent_seed),
             "entity_key_equal": bool(ev.get("entity_key")) and ev.get("entity_key") == seed.entity_key,
             "title_jac_ge_0.55": title_jac >= 0.55,
             "same_pub_and_type": bool(same_pub and gate_type),
             "title_jaccard": round(title_jac, 4)}
    cand = score_pair(seed, item)
    return {"available": True, "later_article": aid_later, "partner_event": eid,
            "later_seed_type": seed.event_type, "partner_event_type": ev.get("event_type"),
            "type_gate_same": gate_type, "time_gate": gate_time,
            "recall_quick_gates": quick,
            "would_pass_quick": any(v for k, v in quick.items()
                                    if k not in ("fts_hit", "title_jaccard")
                                    and isinstance(v, bool)),
            "replayed_score": round(cand.score, 4), "replayed_parts": cand.parts,
            "replayed_reason": cand.reason,
            "replayed_bucket": ("AUTO_SAME" if cand.score >= AUTO_SAME else
                                ("NEED_JUDGE" if cand.score >= JUDGE_LOW else "NO_LINK"))}


def mechanism_of(ev: dict, algo: dict) -> str:
    """这条边是**被什么机制**判成/推向"同一事件"的（与语义根因分类互补）"""
    c = (algo.get("partner_candidate") or algo.get("partner_candidate_in_judge") or {})
    parts = c.get("parts") or {}
    if parts.get("boundary"):
        return "BOUNDARY_GUARD_MISSING(旧)" if algo.get("judge_decision") or \
            (algo.get("later_decision") == "SAME_EVENT") else "BOUNDARY_GUARD_MISSING(旧)"
    if parts.get("semantic", 0) >= 0.90 and algo.get("judge_decision") is None:
        return "SEMANTIC_DUP_BOOST"
    if parts.get("batch_rule"):
        return "BATCH_RULE"
    if parts.get("title_rule"):
        return "TITLE_RULE"
    if parts.get("version_rule"):
        return "VERSION_RULE(进判定带)"
    if algo.get("judge_decision"):
        return "AI_JUDGE"
    if "自动合并" in (algo.get("later_rule_reason") or ""):
        return "RULE_AUTO_MERGE"
    return "OTHER"


# --------------------------------------------------------------------------- #
# 根因判定（规则化 + 可复核；每条都写清用了哪条证据）
# --------------------------------------------------------------------------- #
# 只有两类"人工判读覆盖"：极少数配对靠上面的规则仍无法区分语义，
# 由分析者读标题后给出结论，理由一并存档（不改标注、不改分数）。
_MANUAL: dict[tuple[int, int], tuple[str, str]] = {}


def classify_false_merge(ev: dict, algo: dict) -> tuple[str, str]:
    key = (min(ev["a"], ev["b"]), max(ev["a"], ev["b"]))
    if key in _MANUAL:
        return _MANUAL[key]
    if ev["version_conflict"]:
        return ("TIME_BOUNDARY",
                "两篇标题各有不同版本号 %s vs %s，version_conflict() 本应拦住合并"
                % (ev["a_versions"], ev["b_versions"]))
    if ev["period_conflict"]:
        return ("TIME_BOUNDARY",
                "两篇标题各有不同周期标记 %s vs %s，period_conflict() 本应拦住合并"
                % (ev["a_periods"], ev["b_periods"]))
    if ev["same_source_identity"]:
        return ("SOURCE_IDENTITY_ERROR",
                "同一 source_identity=%s 被拆成两个事件却又被判成同一事件（身份口径自相矛盾）"
                % ev["a_source_identity"])
    if ev["core_title_jaccard"] >= 0.99 and ev["in_hard_negatives"]:
        return ("SAME_ORG_DIFFERENT_EVENT" if ev["same_publisher"]
                else "SAME_TOPIC_DIFFERENT_EVENT",
                "去掉数字/周期后核心标题几乎相同（%.2f），只有对象/阶段不同，"
                "模板化标题把不同事件拉到同一分数带" % ev["core_title_jaccard"])
    if ev["same_publisher"]:
        return ("SAME_ORG_DIFFERENT_EVENT",
                "同出版机构（%s）+ 标题词面重合 %.2f，但对象/阶段不同"
                % (ev["a_publisher"], ev["title_jaccard"]))
    return ("TITLE_SIM_FALSE_POSITIVE",
            "跨机构但标题词面重合 %.2f 触发合并，无其它可区分信号"
            % ev["title_jaccard"])


def classify_missed(ev: dict, algo: dict, ref: dict) -> tuple[str, str]:
    key = (min(ev["a"], ev["b"]), max(ev["a"], ev["b"]))
    grp = ref["gold"].get(ev["a"]) if ref["gold"].get(ev["a"]) == ref["gold"].get(ev["b"]) \
        else (ref["gold"].get(ev["a"]) or ref["gold"].get(ev["b"]))
    if key in _MANUAL:
        return _MANUAL[key]
    if grp in SERIES_GROUPS:
        return ("REFERENCE_DISPUTE",
                "%s 是「同一版本发布周的多篇官方系列文章」标注（置信度 %s）；"
                "按任务书的「对象+行为+时间+变化」四项，各篇报道的是同一版本下"
                "不同特性/不同变化，是否算同一事件存在合理分歧"
                % (grp, (ref["group_of"].get(ev["a"]) or {}).get("confidence")))
    rank = algo["partner_candidate_rank"]
    jrank = algo["partner_candidate_rank_in_judge"]
    if rank is None and jrank is None:
        return ("CANDIDATE_MISS",
                "同组伙伴事件（%s）不在后到文章的候选列表里（cluster/judge 候选均无），"
                "召回阶段就没送到判定" % (algo["partner_event_of_first"] or "?"))
    if algo["judge_decision"] in ("SAME_TOPIC_ONLY", "RELATED_EVENT", "UNRELATED",
                                  "UNCERTAIN"):
        return ("AI_BOUNDARY_ERROR",
                "候选已召回（rank=%s，分数 %s），模型判定 %s：%s"
                % (jrank or rank,
                   (algo["partner_candidate_in_judge"] or algo["partner_candidate"] or {})
                   .get("score"),
                   algo["judge_decision"], (algo["judge_reason"] or "")[:160]))
    if ev["same_source_identity"]:
        return ("SOURCE_IDENTITY_ERROR",
                "同一 source_identity=%s（%s）的两篇本应按「同一原始材料」合并，实际未合并"
                % (ev["a_source_identity"], ev["a_source_identity_kind"]))
    if algo["later_decision"] in ("UNRELATED", "SAME_TOPIC_ONLY"):
        return ("AI_BOUNDARY_ERROR",
                "后到文章判定 %s（置信度 %s）：%s"
                % (algo["later_decision"], algo["later_confidence"],
                   (algo["later_rule_reason"] or "")[:160]))
    return ("CANDIDATE_MISS",
            "候选/判定未落到同组伙伴事件（decision=%s）" % algo["later_decision"])


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--bench", default="")
    ap.add_argument("--reference", default=str(DEFAULT_REF))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--label", default="")
    a = ap.parse_args()

    db = Path(a.db).resolve()
    refp = Path(a.reference).resolve()
    out = Path(a.out).resolve()
    ref = load_reference(refp)
    eval_ids = sorted(set(list(ref["gold"].keys()) + ref["singles"]))
    snap = read_snapshot(db, eval_ids)

    bench = None
    if a.bench:
        bp = Path(a.bench).resolve()
        if bp.exists():
            bench = json.loads(bp.read_text(encoding="utf-8"))

    gold, pred = ref["gold"], snap["pred"]
    gold_pairs, pred_pairs = set(), set()
    for x, y in itertools.combinations(eval_ids, 2):
        if gold.get(x) and gold.get(x) == gold.get(y):
            gold_pairs.add((x, y))
        if pred.get(x) and pred.get(y) and pred[x] == pred[y]:
            pred_pairs.add((x, y))
    tp = len(gold_pairs & pred_pairs)
    false_pairs = sorted(pred_pairs - gold_pairs)
    missed_pairs = sorted(gold_pairs - pred_pairs)

    def _detail(pair, kind):
        ev = pair_evidence(pair[0], pair[1], snap, ref)
        algo = _algo_view(pair[0], pair[1], snap)
        if kind == "FALSE_MERGE":
            cat, why = classify_false_merge(ev, algo)
        else:
            cat, why = classify_missed(ev, algo, ref)
        pe = snap["events"].get(snap["pred"].get(pair[0])) or {}
        rec = dict(ev)
        rec.update({
            "kind": kind,
            "root_cause": cat,
            "root_cause_evidence": why,
            "mechanism": mechanism_of(ev, algo),
            "pred_event": snap["pred"].get(pair[0]),
            "pred_event_title": (pe.get("title_zh") or pe.get("title_original") or "")[:160],
            "pred_event_article_count": pe.get("article_count"),
            "pred_event_type": pe.get("event_type"),
            "algo": algo,
            "replay": replay_recall(pair[0], pair[1], snap),
        })
        return rec

    false_detail = [_detail(p, "FALSE_MERGE") for p in false_pairs]
    missed_detail = [_detail(p, "MISSED_MERGE") for p in missed_pairs]

    def _count(rows):
        c = collections.Counter(r["root_cause"] for r in rows)
        total = sum(c.values())
        return {k: {"count": c.get(k, 0),
                    "share": round(c.get(k, 0) / total, 4) if total else 0.0}
                for k in CATS if c.get(k)}, total

    fc, ft = _count(false_detail)
    mc, mt = _count(missed_detail)
    allc = collections.Counter()
    for r in false_detail + missed_detail:
        allc[r["root_cause"]] += 1
    at = sum(allc.values())
    all_summary = {k: {"count": allc.get(k, 0),
                       "share": round(allc.get(k, 0) / at, 4) if at else 0.0}
                   for k in CATS if allc.get(k)}
    mech = collections.Counter(r["mechanism"] for r in false_detail)
    mech_summary = {k: {"count": v, "share": round(v / len(false_detail), 4) if false_detail else 0.0}
                    for k, v in sorted(mech.items(), key=lambda x: -x[1])}

    # 误合并按"pred 事件"聚合，说明哪些事件是错并的源头
    by_pred_event = collections.defaultdict(list)
    for r in false_detail:
        by_pred_event[r["pred_event"]].append(f"{r['a']}/{r['b']}")

    result = {
        "schema": "v41/cluster_diagnosis",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "label": a.label or out.stem,
        "inputs": {
            "eval_db": str(db),
            "eval_db_sha1": sha1_file(db),
            "reference": str(refp),
            "reference_sha1": sha1_file(refp),
            "benchmark": a.bench or None,
            "benchmark_sha1": sha1_file(Path(a.bench).resolve()) if a.bench
                              and Path(a.bench).resolve().exists() else None,
            "eval_articles": len(eval_ids),
            "gold_pairs": len(gold_pairs),
            "pred_pairs": len(pred_pairs),
            "tp_pairs": tp,
            "series_groups": list(SERIES_GROUPS),
        },
        "metrics_this_snapshot": (bench or {}).get("headline"),
        "error_totals": {
            "false_merge_pairs": len(false_pairs),
            "missed_merge_pairs": len(missed_pairs),
            "total_error_pairs": len(false_pairs) + len(missed_pairs),
            "note": "对 C(335,2)=55945 个文章对逐对判定；false=pred 正对-gold 正对，"
                    "missed=gold 正对-pred 正对",
        },
        "root_cause_summary": {
            "false_merge": {"total": ft, "by_cause": fc},
            "missed_merge": {"total": mt, "by_cause": mc},
            "all": {"total": at, "by_cause": all_summary},
        },
        "false_merge_by_mechanism": mech_summary,
        "false_merges_by_pred_event": {k: v for k, v in
                                       sorted(by_pred_event.items(), key=lambda x: -len(x[1]))},
        "false_merges": false_detail,
        "missed_merges": missed_detail,
        "replay_note": (
            "每条记录里的 replay 段是**用运行时本文件所在代码**重建事件索引项后离线重算的结果，"
            "用于解释『这条边为什么被召回/被打分/被误并』；它不是历史快照（聚类是流式的，"
            "事件的当时状态没有落库）。因此同一个 --db 在代码改动前后跑本脚本，"
            "可执行路径（replay）会变，而已记录的 algo 段（当时真实的分数与判定）不变。"
        ),
        "category_definitions": {            "CANDIDATE_MISS": "候选未召回：同 gold 组的事件没进候选列表",
            "TITLE_SIM_FALSE_POSITIVE": "标题词面相似导致误判，无其它可区分信号",
            "ENTITY_ERROR": "实体抽取/主体识别错误，把不同对象当成同一主体",
            "TIME_BOUNDARY": "时间/周期/版本边界守卫失效（period_conflict / version_conflict 应拦住）",
            "SAME_ORG_DIFFERENT_EVENT": "同机构+同模板但不同事件（不同阶段/不同对象切片）",
            "SAME_TOPIC_DIFFERENT_EVENT": "同主题/同厂商但不同事件（不同产品/不同研究）",
            "SOURCE_IDENTITY_ERROR": "原始材料身份判定错误（同稿多仓/多平台登记被判成两个事件）",
            "AI_BOUNDARY_ERROR": "候选已召回且进入判定带，模型边界判断错误",
            "REFERENCE_DISPUTE": "错误来自参考标注本身可争议（低置信度'发布系列'组）",
        },
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=== 诊断（%s）===" % result["label"])
    print("  gold 对 %d / pred 对 %d / TP %d" % (len(gold_pairs), len(pred_pairs), tp))
    print("  误合并 %d 对；漏合并 %d 对" % (len(false_pairs), len(missed_pairs)))
    print("  误合并根因：")
    for k, v in sorted(fc.items(), key=lambda x: -x[1]["count"]):
        print("    %-28s %3d  %.1f%%" % (k, v["count"], v["share"] * 100))
    print("  漏合并根因：")
    for k, v in sorted(mc.items(), key=lambda x: -x[1]["count"]):
        print("    %-28s %3d  %.1f%%" % (k, v["count"], v["share"] * 100))
    print("  误合并机制（是哪条通道把边判成同一事件）：")
    for k, v in mech_summary.items():
        print("    %-28s %3d  %.1f%%" % (k, v["count"], v["share"] * 100))
    print("报告：", out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
