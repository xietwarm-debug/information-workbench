"""sig_corpus_checks.py —— SIG-02 / SIG-03 对抗语料与保留语料的确定性评测（零网络、零模型）

  * SIG-02：否定/引述/双重否定/条件反事实/多语言成对语料 → 期望"降级、绝不 FALSIFIES"，
            同时校验真实强证伪正例仍为 FALSIFIES（正例不可丢）。
  * SIG-03：中英对抗集（≥15 句）全部整句阻断；有出处事实集（≥8 句）全部原样保留。

用法：python research/v0.6.2/experiments/sig_corpus_checks.py
输出：research/v0.6.2/records/sig_repro/corpus_checks.json
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
OUT = REPO / "research" / "v0.6.2" / "records" / "sig_repro" / "corpus_checks.json"
os.environ.setdefault("IW_DB_PATH", str(REPO / "data" / "runtime" / "v0.6.2_sig.db"))
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(REPO / "backend"))
sys.path.insert(0, str(REPO / "backend" / "tests"))

from app.signals import falsifier, opportunity  # noqa: E402
from test_v062_signals import _ADVERSARIAL, _SOURCED_FACTS  # noqa: E402  单一事实源

_PAD = " The laboratory also published routine maintenance notes for the shared cluster."

# SIG-02 成对语料：(句子, 锚点, 期望影响)
SIG02_PAIRS = [
    ("Coding agents were not abandoned; our independent experiment confirms that deployment remains viable.",
     ["coding agents"], "UNVERIFIED"),
    ("Coding agents were abandoned after independent experiments demonstrated repeated severe failures.",
     ["coding agents"], "FALSIFIES"),
    ("Coding agents were never abandoned by any vendor; the rumour was false.", ["coding agents"], "UNVERIFIED"),
    ("Critics claim that the coding agents programme was abandoned, according to unnamed sources.",
     ["coding agents"], "PENDING_REVIEW"),
    ("If the pilot fails, the coding agents standard would be abandoned entirely.", ["coding agents"], "UNVERIFIED"),
    ('A blog post said "the coding agents project was abandoned", but nobody verified it.',
     ["coding agents"], "PENDING_REVIEW"),
    ("It is not true that the coding agents toolchain was never abandoned.", ["coding agents"], "PENDING_REVIEW"),
    ("该编码智能体规范并未被撤回；我们的独立实验证实部署仍然可行。", ["编码智能体"], "UNVERIFIED"),
    ("从未有任何机构证实该编码智能体方案被放弃，原始报道本身即为不实消息。", ["编码智能体"], "UNVERIFIED"),
    ("该编码智能体规范已于 2025 年正式撤回，独立重复实验复现了相反的结论。", ["编码智能体"], "FALSIFIES"),
    ("The proposed agentic AI conformance specification was formally retracted and cancelled after security "
     "auditors disproved its isolation guarantees under concurrent tool calls.", ["agentic", "conformance"], "FALSIFIES"),
    ("Independent replication across three cloud providers disproved and debunked the agentic AI conformance "
     "benchmark results due to severe evaluation harness leakage.", ["agentic", "conformance"], "FALSIFIES"),
]


def collect() -> dict:
    rec: dict = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "scope": "OFFLINE deterministic; production falsifier/opportunity; no network/LLM",
        "SIG-02": {"pairs": [], "negative_all_not_falsifies": None, "positive_all_falsifies": None},
        "SIG-03": {"adversarial": [], "sourced": [], "adversarial_blocked": 0, "sourced_preserved": 0},
    }

    neg_ok = pos_ok = True
    for sentence, anchors, expected in SIG02_PAIRS:
        vq, impact = falsifier._extract_counter_quote(sentence + _PAD, anchors)
        scope = falsifier.classify_claim_scope(sentence)
        row = {
            "sentence": sentence,
            "expected": expected,
            "impact": impact,
            "reason": (vq or {}).get("claim_reason") or scope["reason"],
            "flags": (vq or {}).get("claim_flags") if vq else scope["flags"],
            "pass": impact == expected,
        }
        rec["SIG-02"]["pairs"].append(row)
        if expected == "FALSIFIES":
            pos_ok = pos_ok and row["pass"]
        else:
            neg_ok = neg_ok and (impact != "FALSIFIES")
    rec["SIG-02"]["negative_all_not_falsifies"] = neg_ok
    rec["SIG-02"]["positive_all_falsifies"] = pos_ok

    for sentence in _ADVERSARIAL:
        out = opportunity.sanitize_qualitative_text(sentence)
        blocked = out == "" and not any(
            opportunity.is_unbound_forecast_claim(s) for s in opportunity._split_sentences(out)
        )
        rec["SIG-03"]["adversarial"].append({"sentence": sentence, "output": out, "blocked": blocked})
        rec["SIG-03"]["adversarial_blocked"] += int(blocked)

    for sentence in _SOURCED_FACTS:
        out = opportunity.sanitize_qualitative_text(sentence)
        kept = out == sentence
        rec["SIG-03"]["sourced"].append({"sentence": sentence, "output": out, "preserved": kept})
        rec["SIG-03"]["sourced_preserved"] += int(kept)

    rec["SIG-03"]["adversarial_total"] = len(_ADVERSARIAL)
    rec["SIG-03"]["sourced_total"] = len(_SOURCED_FACTS)
    rec["SIG-03"]["acceptance_met"] = (
        rec["SIG-03"]["adversarial_blocked"] == len(_ADVERSARIAL)
        and rec["SIG-03"]["sourced_preserved"] == len(_SOURCED_FACTS)
    )
    rec["SIG-02"]["acceptance_met"] = neg_ok and pos_ok
    return rec


def main() -> None:
    rec = collect()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "sig02_pairs": len(rec["SIG-02"]["pairs"]),
        "sig02_negative_all_not_falsifies": rec["SIG-02"]["negative_all_not_falsifies"],
        "sig02_positive_all_falsifies": rec["SIG-02"]["positive_all_falsifies"],
        "sig02_failures": [p for p in rec["SIG-02"]["pairs"] if not p["pass"]],
        "sig03_adversarial_blocked": f'{rec["SIG-03"]["adversarial_blocked"]}/{rec["SIG-03"]["adversarial_total"]}',
        "sig03_sourced_preserved": f'{rec["SIG-03"]["sourced_preserved"]}/{rec["SIG-03"]["sourced_total"]}',
        "sig03_leaks": [a for a in rec["SIG-03"]["adversarial"] if not a["blocked"]],
        "sig03_dropped_facts": [s for s in rec["SIG-03"]["sourced"] if not s["preserved"]],
        "path": str(OUT),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
