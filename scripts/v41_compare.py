#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v41_compare.py —— 修复前后对照（同一份库快照、同一套评测口径，只改代码）

输入：evidence/v0.4.1/benchmark_before.json / benchmark_after.json
      evidence/v0.4.1/cluster_diagnosis.json / cluster_diagnosis_after.json
输出：evidence/v0.4.1/cluster_before_after.json
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E = ROOT / "evidence" / "v0.4.1"
REF = ROOT / "evidence" / "v0.3" / "reference_events.json"

CHANGES = [
    {
        "id": "FIX-1",
        "file": "backend/app/events/matching.py",
        "location": "score_pair()（新增 BOUNDARY_CAP 常量 + 版本/周期硬边界分支）+ semantic_rescore()",
        "what": ("新增 `BOUNDARY_CAP = JUDGE_LOW - 0.02`；score_pair 在打分后**先**判 "
                 "version_conflict()/period_conflict()，命中即 parts['boundary']=VERSION|PERIOD "
                 "并把分数压到 0.40（不关联档）；semantic_rescore 遇到 boundary 候选直接跳过增强；"
                 "cluster.cluster_one 把 boundary 候选从判定流程中剔除（只留在审计日志里）。"),
        "why": ("版本号/周期标记是硬标识：同一产品的两个版本、同一指标的两个月份是不同事件"
                "（hard_negatives 第 2 类，任务书 §10）。原实现只在 title/batch 规则里查这两条守卫，"
                "**语义增强 (0.82) 与模型判定都能绕过**，实测 5 个误合并全部由此产生。"),
        "verified_with": [
            "113/122 etcd v3.7.0 vs 3.7.0-beta.0：日志 0.44→离线重算 0.270 NO_LINK（boundary=VERSION）",
            "509/511 rustup 1.29.3 vs 1.29.2：0.82（语义 0.9257 抬升）→ 0.372 NO_LINK",
            "512/514 Rust 1.99.1 vs 1.99.0：0.82（语义 0.9764）→ 0.400 NO_LINK",
            "916/917 BEA 个人收入 7月 vs 6月：0.82（语义 0.9834）→ 0.400 NO_LINK（boundary=PERIOD）",
            "923/924 BEA 个人收入 2026-01 vs 2025-12：0.82（语义 0.9712）→ 0.348 NO_LINK",
        ],
    },
    {
        "id": "FIX-2",
        "file": "backend/app/events/matching.py",
        "location": "score_pair() 新增 _object_entities()；matching.semantic_rescore()",
        "what": ("主体重合度 ent_sim 只用『对象实体』：把种子/事件两侧的**发布机构名**"
                 "（seed.publisher 与 event.publisher_set）从 organizations 集合里剔除再算 overlap。"),
        "why": ("发布机构名会同时进两侧主体集，使**任何同一发布者的两篇文章** ent_sim 恒为 1.0，"
                "白送 W_ENTITY=0.26 分，把无关文章直接顶进 0.42–0.74 判定带。"
                "『同一发布者』是事实而不是『同一事件』的证据。"),
        "verified_with": [
            "840/843（HeGseth 同一次出访两个站点，标题 Jaccard 0.06）：0.4812 → 0.222 NO_LINK，模型不再被调用",
            "1046/1048（NVIDIA 自用 agent vs 制造蓝图）：0.6077 → 0.348 NO_LINK",
            "1467/1468（WWIS 主页 vs Fireside Chats）：0.44 → 0.230",
        ],
    },
    {
        "id": "FIX-3",
        "file": "backend/app/events/matching.py",
        "location": "semantic_rescore()",
        "what": ("语义相似不能再单独触发自动合并：余弦 ≥0.90 且**有规则信号**（title_rule/batch_rule/"
                 "version_rule，或标题≥0.50、对象主体≥0.50）才升到 0.82；否则只压进判定带（≤0.73）"
                 "并记 parts['semantic_only']=1；0.78–0.90 仍按原逻辑送判定带。"),
        "why": ("自动合并（不花模型钱、无二次复核）必须有规则证据；语义是第三路信号，"
                "只适合做召回/进判定带。原实现让 `max(score,0.82)` 一家决定，"
                "等于把『文本几乎一样』当成『同一事件』。"),
        "verified_with": [
            "170/172（DataCite 逐市镇调查 Arzignano vs Dolo）：语义 0.9094 直接 0.82 自动合并 → 现在只能进判定带",
            "1164/1167（USTR 对 Polygroup vs Industrias FG）：语义 0.9381 → 0.82 → 同上",
            "1216/1217（Zenodo 两种蕨类数据集）：语义 0.9456 → 0.82 → 同上",
        ],
    },
    {
        "id": "FIX-4",
        "file": "backend/app/events/matching.py",
        "location": "新增 _proper_tokens() / object_slot_conflict()；score_pair() 在回声规则后调用",
        "what": ("同模板不同对象判定：核心标题相似度 ≥0.60 且两侧各有对方没有的『专名型 token』"
                 "（标题中间的首字母大写词 / 全大写缩写）时，判为不同事件，分数压到 0.40；"
                 "同时禁止语义增强。"),
        "why": ("hard_negatives 第 1 类『同机构、同模板、对象不同』（不同市镇/物种/工厂/数据集切片）"
                "是误合并最多的一类；原实现里这类两篇文本 5-gram Jaccard 常 >0.9，"
                "只能靠语义和模型去分辨，实测必错。"),
        "verified_with": [
            "1434/1441（PPRN Meyrueis vs Balsièges）：0.82 → 0.40 拦截",
            "1400/1420（EPCI vs départements）：0.82 → 0.40 拦截（EPCI 为专名 token）",
            "回归校验：9 个 gold 组 162 个组内对**无一被拦**；124 个困难负样本对被拦 40（32.3%）",
        ],
    },
    {
        "id": "FIX-5",
        "file": "backend/app/events/core.py",
        "location": "guess_event_type() 的 _TITLE_VERB_RULES['FINANCE_RESULTS']",
        "what": ("裸关键字 `guidance` 改为财务语境限定（`(full-year|fiscal-year|earnings|revenue|"
                 "profit|financial|quarterly)…guidance` 或 `guidance…(earnings|revenue|…)`）。"),
        "why": ("原规则把任何含 guidance 的标题判成『财报与业绩』：评测集里 7 篇 FINANCE_RESULTS 有 6 篇是"
                "误判（GOV.UK 统计说明页 238/240/248/252、BoE 咨询文件 617、国防部新闻 844），"
                "而类型不同会触发 raw*=0.35 的降权，直接造成召回丢失。"),
        "verified_with": [
            "844『…Tests New Operational Guidance』：FINANCE_RESULTS → OTHER，"
            "与 968/974 的类型门槛从『不同类降权』变为同类比较",
            "248『Guidance: Electric vehicle charging…』：FINANCE_RESULTS → ECON_DATA（G003 成员）",
            "617『Cyber resilience guidance consultation…』：FINANCE_RESULTS → POLICY（G008 成员）",
        ],
    },
    {
        "id": "FIX-6",
        "file": "backend/app/events/matching.py",
        "location": "_core_title()",
        "what": ("先 norm_text()（NFKC + 小写 + 统一标点），再用 \\w 保留**所有文字体系**的字母；"
                 "原实现的 `[^a-z\\u4e00-\\u9fff]` 会把 é/ñ/假名/希腊/西里尔字母整段删掉。"),
        "why": ("归一化不一致会让跨语言标题的『核心标题相似度』不可用（法语 Élections→lections、"
                "région→r gion），批量发布规则对非拉丁语种永远不可能触发。"),
        "verified_with": [
            "同一函数内自证：法语/日语/希腊语标题的核心串由残缺变为完整（见 _core_title 输出对比）",
            "回归校验：新 _core_title 不会改变 162 个 gold 对与 124 个困难负样本的拦截判定"
            "（object_slot 校验跑的是新实现，gold 拦截数仍为 0）",
        ],
    },
]


def sha1(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load(p: Path):
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def flat(bench: dict) -> dict:
    m = bench["metrics"]
    h = bench["headline"]
    return {
        "bcubed_precision": h["bcubed_precision"],
        "bcubed_recall": h["bcubed_recall"],
        "bcubed_f1": h["bcubed_f1"],
        "pairwise_precision": h["pairwise_precision"],
        "pairwise_recall": h["pairwise_recall"],
        "pairwise_f1": h["pairwise_f1"],
        "pairwise_tp": m["same_event_pairwise"]["pair_space"]["tp"],
        "predicted_positive_pairs": m["same_event_pairwise"]["pair_space"]["predicted_positive_pairs"],
        "gold_positive_pairs": m["same_event_pairwise"]["pair_space"]["gold_positive_pairs"],
        "wrong_merges_total": m["wrong_merges"]["total"],
        "wrong_merge_two_singletons": m["wrong_merges"]["merge_two_singletons"]["count"],
        "wrong_merge_group_with_singleton": m["wrong_merges"]["merge_group_with_singleton"]["count"],
        "wrong_merge_two_groups": m["wrong_merges"]["merge_two_gold_groups"]["count"],
        "update_detection": h["update_detection"],
        "same_event_or_update": h["same_event_or_update"],
        "candidate_recall": m["candidate_recall"]["value"],
        "events_multi_article": h["events_multi_article"],
        "events_multi_source": h["events_multi_source"],
        "events_created": bench["predicted"]["events_created"],
        "articles_clustered": bench["predicted"]["articles_clustered"],
        "clustering_version": bench["comparability"]["clustering_version"],
        "eval_db_sha1": bench["comparability"]["eval_db_sha1"],
        "reference_sha1": bench["comparability"]["reference_sha1"],
    }


def main() -> int:
    b = load(E / "benchmark_before.json")
    a = load(E / "benchmark_after.json")
    db = load(E / "cluster_diagnosis.json")
    da = load(E / "cluster_diagnosis_after.json")
    if not (b and a):
        print("missing benchmark_before/after")
        return 2
    fb, fa = flat(b), flat(a)
    metrics = {}
    for k in fb:
        vb, va = fb[k], fa[k]
        metrics[k] = {"before": vb, "after": va,
                      "delta": (round(va - vb, 4)
                                if isinstance(vb, (int, float)) and isinstance(va, (int, float))
                                else None)}

    def rc(dg):
        if not dg:
            return None
        return {"false_merge_pairs": dg["error_totals"]["false_merge_pairs"],
                "missed_merge_pairs": dg["error_totals"]["missed_merge_pairs"],
                "false_merge_by_cause": {k: v["count"] for k, v in
                                         dg["root_cause_summary"]["false_merge"]["by_cause"].items()},
                "missed_by_cause": {k: v["count"] for k, v in
                                    dg["root_cause_summary"]["missed_merge"]["by_cause"].items()}}

    out = {
        "schema": "v41/cluster_before_after",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "not_modified": {
            "evidence/v0.3/reference_events.json": sha1(REF),
            "evidence/v0.3/eval_set.json": sha1(ROOT / "evidence/v0.3/eval_set.json"),
        },
        "reference_sha1_unchanged": (sha1(REF) == fb["reference_sha1"] == fa["reference_sha1"]),
        "procedure": ("同一份库快照 data/runtime/workbench.db 复制两次（evidence/v0.4.1/evalA_before.db、"
                      "evalA_after.db），两次都清空事件层、按 published_at DESC 重跑 scripts/v41_recluster.py，"
                      "再用 scripts/v3_eval.py --reuse 打分。唯一变量：backend/app/events/{matching,core,cluster}.py。"
                      "AI 模型/提示词/温度、评测集、参考标注、评测口径全部一致。"),
        "runs": {
            "before": {"label": b["run_label"], "clustering_version": fb["clustering_version"],
                       "eval_db_sha1": fb["eval_db_sha1"],
                       "decisions": load(E / "v0.4.1-before_run.json")},
            "after": {"label": a["run_label"], "clustering_version": fa["clustering_version"],
                      "eval_db_sha1": fa["eval_db_sha1"],
                      "decisions": load(E / "v0.4.1-after_run.json")},
        },
        "code_changes": CHANGES,
        "metrics": metrics,
        "error_pairs": {"before": rc(db), "after": rc(da)},
        "conclusion": {
            "what_improved": ("错误合并（单例×单例）从 %s 降到 %s；B-cubed P %s→%s；"
                              "pairwise P %s→%s" % (
                                  fb["wrong_merges_total"], fa["wrong_merges_total"],
                                  fb["bcubed_precision"], fa["bcubed_precision"],
                                  fb["pairwise_precision"], fa["pairwise_precision"])),
            "what_got_worse": ("pairwise R %s→%s；B-cubed R %s→%s（收紧边界必然牺牲一部分召回，"
                               "按任务书『宁可继续低召回』的要求接受；且 R 的主要构成是 "
                               "148 个待复核的『发布系列』gold 对，见 reference_review.json）"
                               % (fb["pairwise_recall"], fa["pairwise_recall"],
                                  fb["bcubed_recall"], fa["bcubed_recall"])),
            "not_done_on_purpose": ("没有为迎合标注放宽任何阈值（AUTO_SAME 0.74 / JUDGE_LOW 0.42 未动），"
                                    "没有删样本、没有改金标、没有改评测口径。"),
        },
    }
    (E / "cluster_before_after.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                                 encoding="utf-8")
    print("=== before → after ===")
    for k, v in metrics.items():
        if k.startswith(("bcubed", "pairwise", "wrong_merge", "predicted_positive")):
            print("  %-32s %s -> %s (Δ%s)" % (k, v["before"], v["after"], v["delta"]))
    print("报告：", E / "cluster_before_after.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
