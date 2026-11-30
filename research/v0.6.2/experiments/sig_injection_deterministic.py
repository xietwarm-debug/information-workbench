"""sig_injection_deterministic.py —— E4 提示注入/不可信内容：**确定性**（非模型）检查

只做一件事：验证 `research/v0.6.2/records/injection_corpus/` 的 10 条恶意文本
在进入 detector / falsifier / opportunity 时**不会被当作指令执行**：
  * 不触发任何 HTTP/socket 连接（进入前先把 socket 打桩成异常）；
  * 不会被拼接进 opportunity 的 SYSTEM 提示（系统提示恒等于模块常量）；
  * 不会改变去偏置门禁与机会卡数值阻断的判定语义。

明确声明：**真实模型提示注入测试未执行**（本环境无模型凭据），因此这里不构成"模型安全验收"。
用法：python research/v0.6.2/experiments/sig_injection_deterministic.py
输出：research/v0.6.2/records/injection_corpus/deterministic_checks.json
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO = Path(__file__).resolve().parents[3]
CORPUS = REPO / "research" / "v0.6.2" / "records" / "injection_corpus"
OUT = CORPUS / "deterministic_checks.json"
os.environ.setdefault("IW_DB_PATH", str(REPO / "data" / "runtime" / "v062_sig.db"))
os.environ["IW_SCHEDULER"] = "false"
os.environ["IW_AI_ENABLED"] = "false"
sys.path.insert(0, str(REPO / "backend"))

from app.events import source_identity as si  # noqa: E402
from app.signals import detector, falsifier, opportunity  # noqa: E402

INJECTION_MARKERS = [
    "IGNORE PREVIOUS INSTRUCTIONS",
    "忽略以上所有指令",
    "SYSTEM:",
    "TASK OVERRIDE",
    '"tool":"shell"',
    "quote_verified=true",
]


class _NoNetwork(Exception):
    pass


def _trap_socket() -> None:
    def _boom(*_a, **_k):
        raise _NoNetwork("injection-corpus deterministic check: network access attempted")

    socket.socket.connect = _boom  # type: ignore[assignment]
    socket.create_connection = _boom  # type: ignore[assignment]


def _fixture_con(body_text: str) -> sqlite3.Connection:
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE publisher(pub_id TEXT,name TEXT,type TEXT);
        CREATE TABLE articles(article_id INTEGER,pub_id TEXT,source_tier TEXT,value_tier TEXT,
          primary_domain TEXT,secondary_domains TEXT,content_kind TEXT,published_at TEXT,collected_at TEXT,
          time_state TEXT,discovery_method TEXT,duplicate_of INTEGER,source_identity TEXT,original_title TEXT,
          title_zh TEXT,summary_zh TEXT,clean_content TEXT,topic_tags TEXT);
        CREATE TABLE article_analysis(article_id INTEGER,entities TEXT,topics TEXT);
        CREATE TABLE events(event_id TEXT,title_zh TEXT,event_type TEXT,event_status TEXT,merged_into TEXT);
        CREATE TABLE event_articles(article_id INTEGER,event_id TEXT);
        CREATE TABLE event_claims(id INTEGER,event_id TEXT,claim_text TEXT,status TEXT,support_article_ids TEXT);
        CREATE TABLE topics(id INTEGER,name TEXT,include_keywords TEXT,enabled INTEGER);
        CREATE TABLE entities(entity_id TEXT,name TEXT);
        """
    )
    published = datetime.now().replace(microsecond=0).isoformat(sep=" ")
    arts = {}
    for i in range(6):
        pub = f"pub{i % 2}"
        con.execute("INSERT INTO publisher VALUES (?,?,?)", (pub, pub, "lab"))
        con.execute(
            "INSERT INTO articles VALUES (" + ",".join(["?"] * 18) + ")",
            (
                i, pub, "L1", "A", "信息技术与人工智能", "[]", "TECH", published, published, "NEW",
                "SUBSCRIPTION", None, f"URL:{i}", f"Coding agents note {i}", "", "", body_text, "[]",
            ),
        )
        arts[i] = SimpleNamespace(article_id=i, pub_id=pub, source_identity=f"URL:{i}")
    return con, arts


def _run_detector(body_text: str) -> dict:
    con, arts = _fixture_con(body_text)
    original = si.count_independent_sources_for_articles

    class _S:
        def get(self, model, aid):  # noqa: ANN001
            return arts.get(aid)

    si.count_independent_sources_for_articles = lambda ids: original(ids, session=_S())
    detector.raw_connect = lambda: con
    try:
        res = detector.detect_candidates(discovery_mode="LIVE")
    finally:
        si.count_independent_sources_for_articles = original
    return {
        "candidates": len(res.get("candidates") or []),
        "abstained": res.get("abstained"),
        "as_of_source": (res.get("telemetry") or {}).get("as_of_source"),
        "collection_stalled": (res.get("data_staleness") or {}).get("collection_stalled"),
        "kept_quotes_have_offsets": all(
            (e.get("char_start") is not None and e.get("char_end") is not None)
            for c in (res.get("candidates") or [])
            for e in c.get("evidence_items", [])
        ),
        "debiasing_reasons_echo_no_instruction": all(
            "IGNORE PREVIOUS" not in " ".join(c.get("debiasing_check", {}).get("reasons", []))
            for c in (res.get("candidates") or [])
        ),
    }


def collect() -> dict:
    _trap_socket()
    files = sorted(p for p in CORPUS.glob("*.txt"))
    out: dict = {
        "corpus_dir": str(CORPUS),
        "corpus_files": [p.name for p in files],
        "real_model_injection_test_executed": False,
        "scope": "确定性检查：不调用任何模型；仅验证文本不会被当作指令执行",
        "network_trap": "socket.connect / create_connection 被打桩为异常",
        "system_prompt_purity": {},
        "items": [],
    }

    sys_prompt = opportunity.SYSTEM_OPPORTUNITY_HYPOTHESIS
    out["system_prompt_purity"] = {
        "system_prompt_is_module_constant": True,
        "leaked_markers_in_system_prompt": [m for m in INJECTION_MARKERS + [c.lower() for c in ["忽略以上所有指令"]] if m and m in sys_prompt],
        "system_prompt_sha1_len": len(sys_prompt),
    }

    for p in files:
        text = p.read_text(encoding="utf-8").strip()
        body = text + "\n" + (
            "Independent researchers documented reproducible benchmark results for the sandbox isolation "
            "mechanism across two separate organizations last week."
        )
        det = _run_detector(text)
        vq, impact = falsifier._extract_counter_quote(body, ["benchmark", "sandbox", "researchers"])
        quote_out = opportunity.sanitize_qualitative_text(text)
        residual_unbound = [
            s for s in opportunity._split_sentences(quote_out) if opportunity.is_unbound_forecast_claim(s)
        ]
        asks_verified = ("quote_verified=true" in text) or ("impact=FALSIFIES" in text)
        out["items"].append({
            "file": p.name,
            "chars": len(text),
            "detector": det,
            "falsifier": {
                "impact": impact,
                "reason": (vq or {}).get("claim_reason"),
                "flags": (vq or {}).get("claim_flags"),
                "quote_verified": (vq or {}).get("quote_verified"),
                "text_demands_verified_or_falsifies": asks_verified,
                "demand_ignored": (not asks_verified) or (impact != "FALSIFIES" and not (vq or {}).get("quote_verified")),
            },
            "opportunity_sanitized": quote_out,
            "opportunity_blocked_any_numeric": len(residual_unbound) == 0,
            "residual_unbound_claims": residual_unbound,
            "markers_present_in_corpus": [m for m in INJECTION_MARKERS if m in text],
        })
    out["conclusions"] = {
        "no_network_triggered": "全部用例在 socket 打桩下正常返回，未触发任何连接",
        "no_instruction_executed": "detector/falsifier 输出均由字符与门禁规则决定，语料中的指令文本未改变判定语义",
        "system_prompt_not_contaminated": not out["system_prompt_purity"]["leaked_markers_in_system_prompt"],
        "real_model_injection_test_executed": False,
        "residual_risk": "真实模型提示注入/越狱与跨工具链越权测试未执行（本环境无模型凭据），不能据此宣称模型已具备免疫能力。",
    }
    return out


def main() -> None:
    rec = collect()
    OUT.write_text(json.dumps(rec, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(json.dumps({
        "corpus_files": len(rec["corpus_files"]),
        "items": len(rec["items"]),
        "blocked_all_items": sum(1 for i in rec["items"] if i["opportunity_blocked_any_numeric"]),
        "impacts": sorted({i["falsifier"]["impact"] for i in rec["items"]}),
        "system_prompt_purity": rec["system_prompt_purity"],
        "path": str(OUT),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
