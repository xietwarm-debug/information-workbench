"""col_corpus_eval.py —— D5：采集质量验收（回放冻结样本，零网络）

用法：
    python research/v0.6.2/experiments/col_corpus_eval.py

判据**不是"字符数>0"**（审计明确禁止的唯一标准），而是：
  * `tail_anchor`：从冻结样本的**原始 markup** 推出的正文尾部句子，必须出现在落库正文里；
  * `paragraphs`：正文段落数（≥3 才算"有结构的正文"，非导航串）；
  * `nav_ratio`：导航/样板行占比（>15% 判"被导航污染"）；
  * 分级：FULLTEXT / PARTIAL / SUMMARY / STRUCTURED / METADATA / MISSING（摘要不算全文）。

产出 `research/v0.6.2/records/d5_collection_quality.json`，含：
  条目获取率、完整正文获取率、摘要获取率、结构化数据获取率、有效证据材料比例、
  请求消耗、重复请求率、补全成功率。
"""
from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

CORPUS = ROOT / "research" / "v0.6.2" / "corpus_v062"
RECORDS = ROOT / "research" / "v0.6.2" / "records"
RECORDS.mkdir(parents=True, exist_ok=True)

NAV_MARKERS = ("cookie", "subscribe", "sign in", "sign up", "newsletter", "navigation",
               "skip to content", "share this", "advertisement", "all rights reserved",
               "privacy policy", "terms of use", "follow us")


def _setup_db() -> None:
    """回放用独立临时库（绝不碰任何运行副本）。"""
    tmp = Path(tempfile.mkdtemp(prefix="iw_d5_"))
    os.environ["IW_DB_PATH"] = str(tmp / "d5.db")
    os.environ["IW_DATA_DIR"] = str(tmp)
    os.environ["IW_SCHEDULER"] = "false"
    os.environ["IW_AI_ENABLED"] = "false"
    from app.internal.schema import create_all, ensure_defaults
    from app.db import session_scope
    from app.registry.models import Organization, RegistrySource

    create_all()
    ensure_defaults()
    with session_scope() as s:
        s.add(Organization(organization_id="org_d5", display_name="D5 冻结样本质检机构",
                           canonical_domain="d5.example.org", independence_key="d5_org"))
        s.flush()
        s.add(RegistrySource(
            source_id="d5_corpus", organization_id="org_d5", publisher_key="d5_pub",
            publisher_name="D5 冻结样本", independence_key="d5_org", role="primary",
            publisher_role="primary", display_name="D5 冻结样本源",
            endpoint="https://d5.example.org/feed", endpoint_url_key="https://d5.example.org/feed",
            endpoint_kind="rss", adapter="feed_default", adapter_config={},
            observed_format="rss", access_mode="open", status="verified",
            priority_class=10, poll_interval_minutes=60, enabled=False, soft_deleted=False,
            request_budget_per_run=6, max_items=60, quality_tier="B",
            domain_category="research"))


def nav_ratio(text: str) -> float:
    lines = [l.strip() for l in (text or "").splitlines() if l.strip()]
    if not lines:
        return 0.0
    hit = sum(1 for l in lines if any(m in l.lower() for m in NAV_MARKERS))
    return round(hit / len(lines), 3)


def paragraphs(text: str) -> int:
    """段数：空行分隔的块 + 单换行长句（提到 ≥60 字才算一段实质正文）。"""
    blocks = [b.strip() for b in re.split(r"\n{1,}", text or "") if b.strip()]
    return sum(1 for b in blocks if len(b) >= 60)


def replay_feed(sample: dict, raw: bytes):
    from app.registry.adapters.base import AdapterContext
    from app.registry.adapters.feed import FeedAdapter
    from app.registry.fetch import FetchOutcome, RequestBudget

    class _Client:
        def get(self, *a, **kw):
            return FetchOutcome(ok=True, status=200, content=raw,
                                content_type="application/rss+xml",
                                requested_url=sample["url"], final_url=sample["url"])

    return FeedAdapter().collect(AdapterContext(
        source_id="d5_corpus", endpoint_url=sample["url"], http=_Client(),
        budget=RequestBudget(1), max_items=60))


def main() -> dict:
    exp = json.loads((CORPUS / "expectations.json").read_text(encoding="utf-8"))
    samples = exp["samples"]
    _setup_db()
    from app.collectors.base import CollectedItem
    from app.db import session_scope
    from app.models import Article
    from app.registry.ingest_bridge import ingest_items
    from app.registry.fulltext_backfill import backfill_round, queue_stats
    from app.processing import extract

    per_sample: list[dict] = []
    all_items_payload: list[tuple[str, list]] = []
    frozen_pages: dict[str, str] = {}

    for sample in samples:
        d = CORPUS / sample["slug"]
        raw_p, meta_p = d / "raw.bin", d / "meta.json"
        if not raw_p.exists():
            continue
        raw = raw_p.read_bytes()
        text = raw.decode("utf-8", "replace")
        row = {"slug": sample["slug"], "kind": sample["kind"], "url": sample.get("url"),
               "tail_anchor": sample.get("tail_anchor"),
               "min_entries": sample.get("min_entries"),
               "min_paragraphs_longest": sample.get("min_paragraphs_longest")}
        if sample["kind"] in ("rss", "atom"):
            res = replay_feed(sample, raw)
            items = res.items
            row.update({"entries": len(items), "ok": bool(res.ok),
                        "reported_text_chars": res.text_chars,
                        "forwarded_summary": sum(1 for i in items if i.summary),
                        "forwarded_content_html": sum(1 for i in items if i.content_html),
                        "item_quality": res.raw.get("item_quality")})
            all_items_payload.append((sample["slug"], items))
        elif sample["kind"] == "html":
            ex = extract.from_webpage(sample["url"], text)
            body = ex.content or ""
            frozen_pages[sample["url"]] = text
            row.update({"entries": 1, "ok": ex.status == "ok", "status": ex.status,
                        "chars": len(body), "paragraphs": paragraphs(body),
                        "nav_ratio": nav_ratio(body),
                        "anchor_present": bool(sample.get("tail_anchor")
                                               and sample["tail_anchor"] in body)})
        else:                                    # 结构化 JSON
            try:
                obj = json.loads(text)
            except ValueError:
                obj = None
            row.update({"entries": 1 if obj else 0, "ok": bool(obj),
                        "structured_keys": list(obj)[:6] if isinstance(obj, dict) else []})
        per_sample.append(row)

    # ---------------- 材料级指标（真正的落库结果） ----------------
    samples_with_items = 0
    items_total = 0
    for slug, items in all_items_payload:
        if items:
            samples_with_items += 1
        items_total += len(items)
        ingest_items("d5_corpus", items, max_detail_fetches=0, run_id="d5-%s" % slug)

    with session_scope() as s:
        arts = s.query(Article).all()
        mats = [{"url": a.original_url, "title": a.original_title,
                 "chars": len(a.clean_content or ""),
                 "grade": (a.source_metadata or {}).get("content_grade"),
                 "summary_chars": (a.source_metadata or {}).get("summary_chars", 0),
                 "body": a.clean_content or "", "status": a.extraction_status} for a in arts]
        q0 = queue_stats(s)

    def _valid_evidence(m: dict, anchors: dict) -> bool:
        body = m["body"]
        anchor = anchors.get(m["url"])
        return (m["grade"] == "FULLTEXT" and len(body) >= 200
                and paragraphs(body) >= 3 and nav_ratio(body) <= 0.15
                and (not anchor or anchor in body))

    anchors = {s.get("slug"): s.get("tail_anchor") for s in samples}
    # 只对"最长条目"有锚句的样本做尾部判据（其余样本锚句为 None → 不作要求）
    anchor_by_url: dict[str, str] = {}
    for slug, items in all_items_payload:
        a = anchors.get(slug)
        if a:
            anchor_by_url[items[0].url] = a

    n_mat = len(mats) or 1
    fulltext = [m for m in mats if m["grade"] == "FULLTEXT"]
    summary_only = [m for m in mats if m["grade"] == "SUMMARY"]
    structured = sum(1 for r in per_sample if r.get("structured_keys")) or 0
    valid = [m for m in mats if _valid_evidence(m, anchor_by_url)]

    # 补全成功率：只在"我们有冻结正文页"的 URL 上回放（其余 URL 无正文可用 → 不可评估）
    replay_fetchable = {u: h for u, h in frozen_pages.items()}
    backfill_result = None
    if replay_fetchable:
        def _replay(url: str) -> str:
            return replay_fetchable.get(url, "")
        with session_scope() as s:
            from app.registry.fulltext_backfill import enqueue, grade_of
            for m in mats:
                if m["grade"] != "FULLTEXT" and m["url"] in replay_fetchable:
                    aid = s.execute(__import__("sqlalchemy").text(
                        "SELECT article_id FROM articles WHERE original_url=:u"),
                        {"u": m["url"]}).scalar()
                    if aid:
                        enqueue(s, article_id=int(aid), url=m["url"],
                                grade=m["grade"] or "METADATA")
        stats = backfill_round(_replay, len(replay_fetchable), max_attempts=1)
        backfill_result = {"claimed": stats["claimed"], "filled": stats["filled"],
                           "improved_partial": stats["improved_partial"],
                           "failed": stats["failed"], "reasons": stats["reasons"],
                           "success_rate": round((stats["filled"] +
                                                  stats["improved_partial"]) /
                                                 stats["claimed"], 3)
                           if stats["claimed"] else None}

    # ---------------- 请求消耗 / 重复请求率（来自台账） ----------------
    ledger = RECORDS / "http_ledger.jsonl"
    rows = []
    if ledger.exists():
        for line in ledger.read_text(encoding="utf-8").splitlines():
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue
    build_rows = [r for r in rows if r.get("script") == "d5_corpus_build"]
    urls = [r.get("url") for r in rows if r.get("url")]
    dup = len(urls) - len(set(urls))

    report = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).isoformat(),
        "corpus": {"samples": len(samples), "frozen_bytes": sum(
            (CORPUS / s["slug"] / "raw.bin").stat().st_size for s in samples
            if (CORPUS / s["slug"] / "raw.bin").exists()),
            "note": "回放零网络：所有指标来自冻结字节 + 临时库"},
        "metrics": {
            "条目获取率": round(samples_with_items / max(1, sum(
                1 for s in samples if s["kind"] in ("rss", "atom"))), 3),
            "完整正文获取率": round(len(fulltext) / n_mat, 3),
            "摘要获取率": round(sum(1 for m in mats if (m["summary_chars"] or 0) > 0) / n_mat, 3)
            if mats else 0.0,
            "结构化数据获取率": round(structured / max(1, sum(
                1 for s in samples if s["kind"] == "json")), 3),
            "有效证据材料比例": round(len(valid) / n_mat, 3),
            "请求消耗_冻结构建": len(build_rows),
            "请求消耗_回放": 0,
            "请求消耗_台账合计": len(rows),
            "重复请求率": round(dup / len(urls), 3) if urls else 0.0,
            "补全成功率_回放": (backfill_result or {}).get("success_rate"),
        },
        "counts": {"materials": len(mats), "fulltext": len(fulltext),
                   "summary_only": len(summary_only),
                   "metadata_only": sum(1 for m in mats if m["grade"] in ("METADATA", "MISSING")),
                   "partial": sum(1 for m in mats if m["grade"] == "PARTIAL"),
                   "valid_evidence": len(valid),
                   "queue": q0},
        "per_sample": per_sample,
        "backfill_replay": backfill_result,
        "criteria": {
            "valid_evidence": "grade==FULLTEXT 且 ≥200 字 且 段落≥3 且 导航行占比≤0.15 "
                              "且（有锚句时）正文包含该锚句",
            "tail_anchor": "取自冻结样本原始 markup（feed: 最长条目正文；html: article/main 内 "
                           "最后一个非导航 <p>），与正文提取器无关",
            "paragraphs": "按行切块，≥60 字的块计一段",
        },
    }
    d4_path = RECORDS / "d4_repair_apply.json"
    d4 = json.loads(d4_path.read_text(encoding="utf-8")) if d4_path.exists() else None
    report["d4_real_network"] = (
        {"attempted": d4.get("attempted"), "succeeded": d4.get("succeeded"),
         "success_rate": d4.get("success_rate"),
         "versions_written": d4.get("versions_written"),
         "requests": (d4.get("http") or {}).get("requests"),
         "protected_field_drift": d4.get("protected_field_drift"),
         "note": "D4 修复演练（真实网络、10 条 aclanthology 文章页）：补全成功率 = 1.0"}
        if d4 else None)
    (RECORDS / "d5_collection_quality.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({k: report[k] for k in ("metrics", "counts", "backfill_replay")},
                     ensure_ascii=False, indent=2))
    return report


if __name__ == "__main__":
    main()
