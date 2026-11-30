"""sig_repro_audit_cases.py —— SIG-01/02/03 审计原用例复现（before/after 同一脚本，零网络、零 AI 调用）

直接导入生产 `app.signals.detector / falsifier / opportunity`，只把 SQLite 连接替换为内存夹具，
复刻 v0.6.1 独立审计脚本 (identity_signal_audit.py) 的三个原用例：
  * SIG-01：6 篇 2025-01-01 材料 + `detect_candidates(as_of=None)`（LIVE 默认时钟）
  * SIG-02：`...were not abandoned; ...` 与 `...were abandoned after ...` 成对语料
  * SIG-03：机会卡清洗器的 4 条审计原句

用法（backend 无需 cd，脚本自行注入 sys.path）：
    python research/v0.6.2/experiments/sig_repro_audit_cases.py --label before
    python research/v0.6.2/experiments/sig_repro_audit_cases.py --label after
输出：research/v0.6.2/records/sig_repro/<label>.json
"""
from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[3]
OUT = REPO_ROOT / "research" / "v0.6.2" / "records" / "sig_repro"


def _bootstrap(code_root: Path) -> None:
    os.environ.setdefault("IW_DB_PATH", str(REPO_ROOT / "data" / "runtime" / "v062_sig.db"))
    os.environ["IW_SCHEDULER"] = "false"
    os.environ["IW_AI_ENABLED"] = "false"
    sys.path.insert(0, str(code_root / "backend"))


CODE_ROOT, _args = (Path(sys.argv[sys.argv.index("--root") + 1]) if "--root" in sys.argv else REPO_ROOT), None
_bootstrap(CODE_ROOT)

from app.events import source_identity as si  # noqa: E402
from app.signals import detector, falsifier, opportunity  # noqa: E402

AUDIT_BODY = (
    "Coding agents experiment {i} measures reproducible changes in repository sandbox isolation "
    "and documents independent results."
)


def _fixture_con(pub_dates: list[str], state: str = "NEW") -> tuple[sqlite3.Connection, dict]:
    """复刻审计内存夹具：同一 schema、6 篇文章、2 个发布机构（同源指纹各自独立）。"""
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
    articles: dict[int, object] = {}
    for i, date in enumerate(pub_dates):
        pub = "pub" + str(i % 2)
        con.execute("INSERT INTO publisher VALUES (?,?,?)", (pub, pub, "lab"))
        con.execute(
            "INSERT INTO articles VALUES (" + ",".join(["?"] * 18) + ")",
            (
                i, pub, "L1", "A", "信息技术与人工智能", "[]", "TECH", date, date, state,
                "SUBSCRIPTION", None, f"URL:{i}", f"Coding agents {i}", "", "",
                AUDIT_BODY.format(i=i), "[]",
            ),
        )
        articles[i] = SimpleNamespace(article_id=i, pub_id=pub, source_identity=f"URL:{i}")
    return con, articles


def _run_detect(pub_dates: list[str], *, state: str = "NEW", **kwargs) -> dict:
    con, articles = _fixture_con(pub_dates, state=state)
    original = si.count_independent_sources_for_articles

    class _Session:
        def get(self, model, aid):  # noqa: ANN001
            return articles.get(aid)

    si.count_independent_sources_for_articles = lambda ids: original(ids, session=_Session())
    detector.raw_connect = lambda: con
    try:
        res = detector.detect_candidates(**kwargs)
    except TypeError as exc:  # 未实现 now= 注入时如实记录，不伪造通过
        return {"error": f"TypeError: {exc}", "candidates": [], "supports_clock_injection": False}
    except ValueError as exc:
        return {"error": f"ValueError: {exc}", "candidates": [], "rejected": True}
    finally:
        si.count_independent_sources_for_articles = original
    out = {
        "ok": res.get("ok"),
        "abstained": res.get("abstained"),
        "abstain_reason": res.get("abstain_reason"),
        "candidate_count": len(res.get("candidates") or []),
        "candidate_modes": sorted({c.get("discovery_mode") for c in (res.get("candidates") or [])}),
        "telemetry": res.get("telemetry"),
        "data_staleness": res.get("data_staleness"),
        "supports_clock_injection": True,
    }
    if out["candidate_count"]:
        c0 = res["candidates"][0]
        out["first_candidate"] = {
            "signal_id": c0.get("signal_id"),
            "discovery_mode": c0.get("discovery_mode"),
            "window_start": str(c0.get("window_start")),
            "window_end": str(c0.get("window_end")),
            "independent_source_count": c0.get("independent_source_count"),
        }
    return out


def collect(label: str, code_root: Path) -> dict:
    rec: dict = {
        "label": label,
        "code_root": str(code_root),
        "scope": "OFFLINE synthetic SQLite fixtures; production detector/falsifier/opportunity; no network/LLM",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
    }
    old_dates = ["2025-01-01 00:00:00"] * 6
    recent_dates = ["2026-11-29 00:00:00"] * 6

    # SIG-01: LIVE 默认时钟（不给 as_of）——旧库一年无更新
    rec["SIG-01_live_default_clock_stale_db"] = _run_detect(old_dates, discovery_mode="LIVE")
    # SIG-01: 同一旧库在 2025-01-10 的 REPLAY 窗口仍应命中正例
    rec["SIG-01_replay_2025_window"] = _run_detect(
        old_dates, as_of=datetime(2025, 1, 10), recent_days=14, discovery_mode="REPLAY"
    )
    # SIG-01: REPLAY 缺显式 as_of 必须报错而非猜
    rec["SIG-01_replay_missing_as_of"] = _run_detect(old_dates, discovery_mode="REPLAY")
    # SIG-01: 注入时钟 now= 复现（LIVE 语义 + 历史时点）
    rec["SIG-01_injected_clock_live"] = _run_detect(
        old_dates, discovery_mode="LIVE", now=datetime(2025, 1, 10), recent_days=14
    )
    # SIG-01 正例保护：新鲜材料在真实 now 下仍必须检出
    rec["SIG-01_fresh_db_live_default"] = _run_detect(recent_dates, discovery_mode="LIVE")

    # SIG-02: 成对语料
    pairs = {
        "Coding agents were not abandoned; our independent experiment confirms that deployment remains viable.": None,
        "Coding agents were abandoned after independent experiments demonstrated repeated severe failures.": None,
        "Coding agents were never abandoned by any vendor; the rumour was false.": None,
        "Our independent experiment confirms the results were not reproducible; we abandoned the approach after repeated severe failures.": None,
    }
    rec["SIG-02_counter_quotes"] = {}
    for sent in pairs:
        try:
            vq, impact = falsifier._extract_counter_quote(sent, ["coding agents"])
        except TypeError as exc:
            vq, impact = None, f"TypeError: {exc}"
        rec["SIG-02_counter_quotes"][sent] = {
            "impact": impact,
            "quote_snippet": (vq or {}).get("snippet"),
            "reason": (vq or {}).get("claim_reason") if isinstance(vq, dict) else None,
            "flags": (vq or {}).get("claim_flags") if isinstance(vq, dict) else None,
        }
    # 真强证伪正例（现有 test_v05 期望 FALSIFIES）
    for s in [
        "The proposed agentic AI conformance specification was formally retracted and cancelled after security auditors disproved its isolation guarantees under concurrent tool calls.",
        "Independent replication across three cloud providers disproved and debunked the agentic AI conformance benchmark results due to severe evaluation harness leakage.",
    ]:
        vq, impact = falsifier._extract_counter_quote(s, ["agentic", "conformance"])
        rec["SIG-02_counter_quotes"][s] = {
            "impact": impact,
            "quote_snippet": (vq or {}).get("snippet"),
            "reason": (vq or {}).get("claim_reason") if isinstance(vq, dict) else None,
            "flags": (vq or {}).get("claim_flags") if isinstance(vq, dict) else None,
        }

    # SIG-03: 审计原句
    rec["SIG-03_audit_sentences"] = {
        s: opportunity.sanitize_qualitative_text(s)
        for s in [
            "Success probability is 99%.",
            "预计收入为500万元。",
            "ROI 50% guaranteed",
            "Annual revenue will reach $500 million.",
            "2024 年营收 12.3 亿美元，来源：公司年报",
            "Annual revenue was $12.3 billion in 2024, according to the audited annual report.",
        ]
    }
    return rec


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="before")
    ap.add_argument("--root", default=None, help="被测代码根（默认本仓库；可指向只读旧代码克隆做 before 复现）")
    args = ap.parse_args()
    code_root = Path(args.root).resolve() if args.root else REPO_ROOT
    rec = collect(args.label, code_root)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{args.label}.json"
    path.write_text(json.dumps(rec, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    summary = {
        "label": args.label,
        "SIG-01_live_stale_candidates": rec["SIG-01_live_default_clock_stale_db"].get("candidate_count"),
        "SIG-01_live_stale_as_of": (rec["SIG-01_live_default_clock_stale_db"].get("telemetry") or {}).get("as_of"),
        "SIG-01_replay_2025_candidates": rec["SIG-01_replay_2025_window"].get("candidate_count"),
        "SIG-01_injected_clock_candidates": rec["SIG-01_injected_clock_live"].get("candidate_count"),
        "SIG-01_data_staleness": rec["SIG-01_live_default_clock_stale_db"].get("data_staleness"),
        "SIG-02_impacts": {k[:48]: v["impact"] for k, v in rec["SIG-02_counter_quotes"].items()},
        "SIG-03_outputs": rec["SIG-03_audit_sentences"],
        "path": str(path),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
