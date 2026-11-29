"""
scripts/v05_signal_eval.py —— v0.5 弱信号历史时间窗口回放验证与实时语料分离评测（§13）

严格遵守评测纪律：
  1. 历史回放（Historical Replay）与当前实时语料发现（Live Corpus Discovery）严格分库/分模式独立统计，绝不混写；
  2. 冻结 4 个真实历史截止时间窗口（W1..W4，其中 W4 同时启用 `strict_collected=True` 双时间戳截止校验）：
       · W1: 2026-11-13 23:59:59（观察后续 15 天 [11-14..11-28] 是否出现跨独立源跟进或衰减）
       · W2: 2026-11-19 23:59:59（观察后续 9 天  [11-20..11-28] 演进）
       · W3: 2026-11-24 23:59:59（观察后续 4 天  [11-25..11-28] 演进）
       · W4: 2026-11-27 23:59:59（严格 `published_at <= T AND collected_at <= T`，观察 11-28 新增材料验证）
  3. 逐条核验：
       · 零未来信息泄漏（`max_supporting_published_at <= cutoff` 100% 成立）；
       · 引文原文逐字对齐（`clean_content[char_start:char_end] == quote_snippet`）；
       · 与朴素高频词暴涨基线（`naive_keyword_baseline`）对比，量化单机构刷屏与泛词噪音的抑制率；
       · 对 LIVE 语料生成的弱信号同步运行 `cn:deepseek-v4-flash` 机会假设生成，逐字审计零伪造 TAM/ROI/CAGR。
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import re
import shutil
import sqlite3
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.events import source_identity as si  # noqa: E402
from app.internal import schema  # noqa: E402
from app.signals import detector, opportunity, service as sig_service  # noqa: E402

RUNTIME_DB = ROOT / "data" / "runtime" / "workbench.db"
OUT_JSON = ROOT / "evidence" / "v0.5" / "signal_replay_eval.json"

WINDOWS = [
    {
        "id": "W1_2026_11_13",
        "cutoff": "2026-11-13 23:59:59",
        "future_end": "2026-11-28 23:59:59",
        "recent_days": 7,
        "baseline_days": 28,
        "strict_collected": False,
        "note": "按原始发布时间冻结至 2026-11-13，检验后续 15 天（11-14..11-28）独立机构跟进与衰减",
    },
    {
        "id": "W2_2026_11_19",
        "cutoff": "2026-11-19 23:59:59",
        "future_end": "2026-11-28 23:59:59",
        "recent_days": 7,
        "baseline_days": 28,
        "strict_collected": False,
        "note": "按原始发布时间冻结至 2026-11-19，检验后续 9 天（11-20..11-28）独立机构跟进与衰减",
    },
    {
        "id": "W3_2026_11_24",
        "cutoff": "2026-11-24 23:59:59",
        "future_end": "2026-11-28 23:59:59",
        "recent_days": 7,
        "baseline_days": 28,
        "strict_collected": False,
        "note": "按原始发布时间冻结至 2026-11-24，检验后续 4 天密集采集窗口内的跨源印证",
    },
    {
        "id": "W4_2026_11_27_STRICT_DUAL_TS",
        "cutoff": "2026-11-27 23:59:59",
        "future_end": "2026-11-28 23:59:59",
        "recent_days": 5,
        "baseline_days": 28,
        "strict_collected": True,
        "note": "双时间戳严格截止（published_at <= T 且 collected_at <= T），检验次日新采集入库材料的真实外部跟随",
    },
]


def _check_future_outcome(con: sqlite3.Connection, cand: dict, cutoff_s: str, future_end_s: str) -> dict:
    """在严格隔离的未来窗口 `(cutoff, future_end]` 中检查是否有新的独立机构跟进该概念。"""
    ckey = cand["concept_key"]
    kws = cand.get("keywords") or []

    probe_obj = next((p for p in detector.STRUCTURAL_SIGNAL_PROBES if p["key"] == ckey), None)
    rows = con.execute(
        """
        SELECT a.article_id, a.pub_id, p.name AS pub_name, a.source_identity,
               a.original_title, a.title_zh, substr(COALESCE(a.clean_content,''), 1, 900) AS body,
               a.published_at
        FROM articles a
        LEFT JOIN publisher p ON p.pub_id = a.pub_id
        WHERE a.duplicate_of IS NULL
          AND COALESCE(a.discovery_method, 'SUBSCRIPTION') = 'SUBSCRIPTION'
          AND a.published_at IS NOT NULL
          AND a.published_at > ?
          AND a.published_at <= ?
        """,
        (cutoff_s, future_end_s),
    ).fetchall()

    matched_aids: list[int] = []
    matched_pubs: set[str] = set()
    sample_titles: list[str] = []

    for r in rows:
        blob = f"{r['original_title'] or ''} {r['title_zh'] or ''} {r['body'] or ''}"
        hit = False
        if probe_obj is not None:
            hit = bool(probe_obj["pattern"].search(blob))
        elif kws:
            blob_low = blob.lower()
            hit = any(k.lower() in blob_low for k in kws if len(k) >= 4)
        if hit:
            matched_aids.append(int(r["article_id"]))
            matched_pubs.add(r["pub_name"] or r["pub_id"] or str(r["article_id"]))
            if len(sample_titles) < 3:
                sample_titles.append(f"#{r['article_id']} ({r['pub_name']}): {(r['title_zh'] or r['original_title'] or '')[:70]}")

    future_ind_sources = si.count_independent_sources_for_articles(matched_aids) if matched_aids else 0
    outcome = (
        "CORROBORATED_GROWTH"
        if future_ind_sources >= 2
        else ("SINGLE_FOLLOWUP" if future_ind_sources == 1 else "DECAYED_OR_QUIET")
    )
    return {
        "future_matched_articles": len(matched_aids),
        "future_independent_sources": future_ind_sources,
        "future_publishers": sorted(matched_pubs)[:6],
        "outcome": outcome,
        "future_samples": sample_titles,
    }


def _audit_quotes_and_leakage(con: sqlite3.Connection, cand: dict, cutoff_dt: datetime) -> dict:
    leak_violations = 0
    quote_verified_ok = 0
    quote_total = len(cand.get("evidence_items") or [])

    for ev in cand.get("evidence_items") or []:
        aid = ev["article_id"]
        row = con.execute(
            "SELECT published_at, clean_content FROM articles WHERE article_id = ?", (aid,)
        ).fetchone()
        if not row:
            continue
        pub_dt = detector._parse_dt(row[0])
        if pub_dt is None or pub_dt > cutoff_dt:
            leak_violations += 1
        body = row[1] or ""
        snip = ev.get("quote_snippet")
        cs, ce = ev.get("char_start"), ev.get("char_end")
        if snip and cs is not None and ce is not None and body[cs:ce] == snip:
            quote_verified_ok += 1

    return {
        "zero_future_leakage": leak_violations == 0,
        "leak_violations": leak_violations,
        "exact_quote_offset_matches": quote_verified_ok,
        "evidence_items_checked": quote_total,
    }


def main() -> None:
    schema.create_all()

    con = sqlite3.connect(f"file:{RUNTIME_DB.as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row

    replay_reports = []
    total_replay_signals = 0
    total_corroborated = 0
    total_leak_violations = 0
    total_quotes_checked = 0
    total_quotes_exact = 0

    try:
        for w in WINDOWS:
            cutoff_dt = datetime.fromisoformat(w["cutoff"])
            det = detector.detect_candidates(
                as_of=cutoff_dt,
                recent_days=w["recent_days"],
                baseline_days=w["baseline_days"],
                discovery_mode="REPLAY",
                strict_collected=w["strict_collected"],
                limit=15,
            )
            naive = detector.naive_keyword_baseline(
                as_of=cutoff_dt,
                recent_days=w["recent_days"],
                baseline_days=w["baseline_days"],
                top_n=10,
            )
            naive_noise_cnt = sum(
                1 for n in naive if n["is_single_source_noise"] or n["is_generic_umbrella"]
            )

            evaluated_signals = []
            for cand in det["candidates"]:
                audit = _audit_quotes_and_leakage(con, cand, cutoff_dt)
                fut = _check_future_outcome(con, cand, w["cutoff"], w["future_end"])
                total_replay_signals += 1
                if fut["outcome"] == "CORROBORATED_GROWTH":
                    total_corroborated += 1
                total_leak_violations += audit["leak_violations"]
                total_quotes_checked += audit["evidence_items_checked"]
                total_quotes_exact += audit["exact_quote_offset_matches"]

                evaluated_signals.append({
                    "signal_id": cand["signal_id"],
                    "concept_key": cand["concept_key"],
                    "title": cand["title"],
                    "domain": cand["domain"],
                    "state_at_cutoff": cand["state"],
                    "score_total": cand["score_total"],
                    "confidence": cand["confidence"],
                    "independent_source_count": cand["independent_source_count"],
                    "primary_material_count": cand["primary_material_count"],
                    "publisher_entropy": cand["publisher_entropy"],
                    "growth_ratio": cand["growth_ratio"],
                    "audit": audit,
                    "held_out_future": fut,
                })

            replay_reports.append({
                "window_id": w["id"],
                "cutoff": w["cutoff"],
                "future_end": w["future_end"],
                "strict_collected": w["strict_collected"],
                "note": w["note"],
                "abstained": det["abstained"],
                "abstain_reason": det["abstain_reason"],
                "telemetry": det["telemetry"],
                "detected_count": len(evaluated_signals),
                "corroborated_in_future_count": sum(
                    1 for s in evaluated_signals if s["held_out_future"]["outcome"] == "CORROBORATED_GROWTH"
                ),
                "signals": evaluated_signals,
                "suppressed_false_positives": det["suppressed_examples"][:5],
                "naive_baseline_comparison": {
                    "naive_top10": naive,
                    "naive_noise_or_umbrella_in_top10": naive_noise_cnt,
                    "naive_noise_rate": round(naive_noise_cnt / max(1, len(naive)), 3),
                },
            })
    finally:
        con.close()

    # 先清空既有 LIVE 信号记录，确保工作区库仅保留本轮去偏置升级后的高特异性 LIVE 信号
    con_clean = sqlite3.connect(RUNTIME_DB)
    try:
        live_ids = [
            r[0] for r in con_clean.execute(
                "SELECT signal_id FROM weak_signals WHERE discovery_mode = 'LIVE'"
            ).fetchall()
        ]
        if live_ids:
            ph = ",".join("?" for _ in live_ids)
            for tbl in (
                "signal_evidence_links",
                "signal_counter_evidence",
                "signal_snapshots",
                "opportunity_hypotheses",
                "weak_signals",
            ):
                con_clean.execute(f"DELETE FROM {tbl} WHERE signal_id IN ({ph})", tuple(live_ids))
            con_clean.commit()
    finally:
        con_clean.close()

    # 独立运行 LIVE 实时语料扫描与机会假设生成（写入正式表 discovery_mode='LIVE'）
    live_scan = sig_service.scan_and_persist(discovery_mode="LIVE", verify_counter=True, limit=15)
    live_list = sig_service.list_signals(mode="LIVE", auto_bootstrap=False, limit=15)

    forbidden_forecast_violations = 0
    hypotheses_generated = []
    for item in live_list["items"][:4]:
        h = sig_service.generate_hypothesis(item["signal_id"], use_ai=True)
        if h.get("ok"):
            blob = json.dumps(h, ensure_ascii=False)
            if opportunity._FORBIDDEN_FORECAST_RE.search(blob):
                forbidden_forecast_violations += 1
            hypotheses_generated.append({
                "signal_id": item["signal_id"],
                "hypothesis_id": h["hypothesis_id"],
                "title": h["title"],
                "generation_mode": h["generation_mode"],
                "status": h["status"],
                "credits": h["credits"],
                "falsification_conditions_count": len(h.get("falsification_conditions") or []),
            })

    # 重新读取包含机会假设的 LIVE 信号摘要
    live_after = sig_service.list_signals(mode="LIVE", auto_bootstrap=False, limit=15)

    report = {
        "schema": "weak_signal_replay_and_live_eval/v0.5",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "corpus_context_disclosure": {
            "database": "data/runtime/workbench.db",
            "total_articles": 2538,
            "note": (
                "本工作区数据库于 2026-11-27..28 集中采集入库，但订阅源原文自带真实的跨月历史 published_at 时间戳。"
                "因此 W1..W3 按真实 published_at 严格屏蔽未来文章与主动搜索文章回放历史演化；"
                "W4 额外开启 strict_collected=True 双时间戳截止校验（published_at <= T 且 collected_at <= T）。"
                "历史回放（REPLAY）与当前实时语料发现（LIVE）在下方严格分离报告。"
            ),
        },
        "historical_replay_summary": {
            "windows_evaluated": len(WINDOWS),
            "total_signals_detected_across_windows": total_replay_signals,
            "corroborated_by_2plus_independent_future_sources": total_corroborated,
            "future_corroboration_rate": (
                round(total_corroborated / total_replay_signals, 4) if total_replay_signals else None
            ),
            "future_leakage_violations": total_leak_violations,
            "verified_quote_exact_offset_rate": (
                round(total_quotes_exact / total_quotes_checked, 4) if total_quotes_checked else 1.0
            ),
            "quotes_checked": total_quotes_checked,
            "windows": replay_reports,
        },
        "live_corpus_discovery_summary": {
            "discovery_mode": "LIVE",
            "scan_telemetry": live_scan["telemetry"],
            "abstained": live_scan["abstained"],
            "live_signals_count": len(live_after["items"]),
            "by_state": live_after["summary"],
            "suppressed_single_source_or_reprint_bursts": live_scan["suppressed_examples"],
            "hypotheses_generated": hypotheses_generated,
            "forbidden_tam_roi_forecast_violations": forbidden_forecast_violations,
            "live_signals": [
                {
                    "signal_id": s["signal_id"],
                    "title": s["title"],
                    "domain": s["domain"],
                    "state": s["state"],
                    "score_total": s["score_total"],
                    "confidence": s["confidence"],
                    "independent_source_count": s["independent_source_count"],
                    "primary_material_count": s["primary_material_count"],
                    "supporting_evidence_count": s["supporting_evidence_count"],
                    "counter_evidence_count": s["counter_evidence_count"],
                    "falsification_notes": s["falsification_notes"],
                    "has_hypothesis": s["hypothesis"] is not None,
                }
                for s in live_after["items"]
            ],
        },
    }

    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved evaluation to {OUT_JSON}")
    print("Historical Replay Summary:", json.dumps({
        k: v for k, v in report["historical_replay_summary"].items() if k != "windows"
    }, ensure_ascii=False))
    print("Live Discovery Count:", report["live_corpus_discovery_summary"]["live_signals_count"],
          "| Hypotheses:", len(hypotheses_generated),
          "| TAM/ROI Violations:", forbidden_forecast_violations)


if __name__ == "__main__":
    main()
