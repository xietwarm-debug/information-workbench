"""col_repro_after.py —— 同一批反例的**修复后**验收（严格断言，非只看字符数）。

运行：
    python research/v0.6.2/experiments/col_repro_after.py

输出 `research/v0.6.2/records/col_repro/after.json`。

三条验收（逐字对齐审计 AUD-COL-01/02/03 的 acceptance_criteria）：
  COL-01 同一 feed 夹具（20 字摘要 + >200 字正文）从 collect 到 articles：
         clean_content 非空、**包含正文尾部句子**、**零**详情请求。
  COL-02 固定顺序、详情预算=1、3 条初始空正文：**至多 3 轮内全部补全**，**第四轮 0 次详情请求**。
  COL-03 短摘要 + 可用详情 → 完整原文；详情失败才保留 partial 摘要；无无限重试。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))

RECORDS = ROOT / "research" / "v0.6.2" / "records" / "col_repro"
RECORDS.mkdir(parents=True, exist_ok=True)
DB = RECORDS / "repro_after.db"
if DB.exists():
    DB.unlink()
os.environ["IW_DB_PATH"] = str(DB)
os.environ["IW_DATA_DIR"] = str(RECORDS)

TAIL = "Independent replication is required before deploying this prototype"
SHORT_SUMMARY = "Short teaser only, eighteen"          # 18 字摘要（审计反例）

ARTICLE_HTML = (
    "<html><body><article><h1>Experimental processor design</h1>"
    + "".join(
        "<p>Researchers measured processor performance under controlled laboratory "
        "conditions. The new design reduces memory transfers while preserving the "
        "accuracy of the original algorithm. Experiment number %d.</p>" % i
        for i in range(8)
    )
    + "<p>%s in commercial systems.</p></article></body></html>" % TAIL
)
detail_calls: list[str] = []


def fake_fetch(url: str) -> str:
    detail_calls.append(url)
    return ARTICLE_HTML


def _setup() -> None:
    from app.internal.schema import create_all, ensure_defaults
    from app.db import session_scope
    from app.registry.models import Organization, RegistrySource

    create_all()
    ensure_defaults()
    with session_scope() as db:
        if db.query(Organization).count() == 0:
            db.add(Organization(organization_id="org_after", display_name="After Org",
                                canonical_domain="repro.example.com",
                                independence_key="repro_after_org"))
            db.flush()
        org = db.query(Organization).first()
        for sid, ep in (("after_collection", "https://example.com/repro-feed"),
                        ("after_feed", "https://example.com/rss")):
            db.add(RegistrySource(
                source_id=sid, organization_id=org.organization_id,
                publisher_key=sid + "_pub", independence_key=sid + "_org",
                display_name="After %s" % sid, endpoint=ep, endpoint_url_key=ep,
                endpoint_kind="rss", domain_category="research",
                status="candidate", enabled=False))


def _feed_result():
    """跑 FeedAdapter.collect()，返回 (result, html)。"""
    from app.registry.adapters.base import AdapterContext
    from app.registry.adapters.feed import FeedAdapter
    from app.registry.fetch import FetchOutcome, RequestBudget

    long_body = ("<html><body><article><h1>Original research result</h1>"
                 + "".join("<p>Paragraph %d: the benchmark suite re-ran every measurement "
                           "with a fixed thermal budget, and the reported speedups held "
                           "within one percent across three independent machines.</p>" % i
                           for i in range(4))
                 + "<p>%s in commercial systems.</p></article></body></html>" % TAIL)

    class FeedClient:
        def get(self, *a, **kw):
            data = ('<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
                    "<channel><title>After</title><item>"
                    "<title>Original research result</title>"
                    "<link>https://example.com/full-feed</link>"
                    "<pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>"
                    "<description>Actual source summary text</description>"
                    "<content:encoded><![CDATA[%s]]></content:encoded>"
                    "</item></channel></rss>" % long_body).encode()
            return FetchOutcome(ok=True, status=200, content=data,
                                content_type="application/rss+xml",
                                requested_url="https://example.com/rss",
                                final_url="https://example.com/rss")

    res = FeedAdapter().collect(AdapterContext(
        source_id="after_feed", endpoint_url="https://example.com/rss",
        http=FeedClient(), budget=RequestBudget(1)))
    return res, long_body


def check_col01() -> dict:
    """feed 全文 → articles，零详情请求，正文含尾部句子。"""
    from app.db import session_scope
    from app.models import Article
    from app.registry.ingest_bridge import ingest_items

    res, long_body = _feed_result()
    item = res.items[0]
    detail_calls.clear()
    stats = ingest_items("after_feed", res.items, detail_fetcher=fake_fetch,
                         max_detail_fetches=3, run_id="after-feed")
    with session_scope() as db:
        art = db.query(Article).filter(
            Article.original_url == "https://example.com/full-feed").first()
        body = art.clean_content or ""
        out = {"url": art.original_url, "body_chars": len(body),
               "contains_tail_sentence": TAIL in body,
               "grade": (art.source_metadata or {}).get("content_grade"),
               "primary_domain": art.primary_domain,
               "source_host": art.source_metadata.get("source_host"),
               "published_at": art.published_at.isoformat() if art.published_at else None}
    return {"adapter": {"forwarded_summary_chars": len(item.summary or ""),
                        "forwarded_content_html_chars": len(item.content_html or ""),
                        "reported_text_chars": res.text_chars,
                        "content_grade_hint": item.raw.get("content_grade_hint")},
            "stats": stats, "article": out,
            "detail_calls": list(detail_calls), "detail_calls_count": len(detail_calls),
            "input_body_chars": len(long_body)}


def check_col02() -> dict:
    """固定顺序 + 预算=1 + 3 条空正文：≤3 轮补全，第 4 轮零请求。"""
    from app.collectors.base import CollectedItem
    from app.db import session_scope
    from app.models import Article
    from app.registry.ingest_bridge import ingest_items
    from app.registry.fulltext_backfill import queue_stats

    items = [CollectedItem(url="https://example.com/repro-%d" % i,
                           title="Independent prototype %d architecture research results" % i)
             for i in range(3)]
    seed = ingest_items("after_collection", items, max_detail_fetches=0, run_id="after-seed")
    cycles = []
    for cycle in range(5):
        detail_calls.clear()
        stats = ingest_items("after_collection", items, detail_fetcher=fake_fetch,
                            max_detail_fetches=1, run_id="after-cycle-%d" % cycle)
        with session_scope() as db:
            stored = sorted(
                [{"url": a.original_url, "body_chars": len(a.clean_content or ""),
                  "status": a.extraction_status,
                  "grade": (a.source_metadata or {}).get("content_grade")}
                 for a in db.query(Article).filter(
                     Article.original_url.in_([i.url for i in items])).all()],
                key=lambda x: x["url"])
            q = queue_stats(db)
        cycles.append({"cycle": cycle, "fetched": list(detail_calls),
                       "requests": len(detail_calls), "stored": stored,
                       "queue": q, "stats_duplicates": stats["duplicates"]})
    filled_at = next((c["cycle"] for c in cycles
                      if all(s["body_chars"] > 0 for s in c["stored"])), None)
    return {"seed": seed, "cycles": cycles, "filled_all_at_cycle": filled_at,
            "fourth_round_requests": cycles[3]["requests"],
            "fifth_round_requests": cycles[4]["requests"]}


def check_col03() -> dict:
    """短摘要 + 可用详情 → FULLTEXT；详情失败 → 保留 partial 摘要；无无限重试。"""
    from app.collectors.base import CollectedItem
    from app.registry.ingest_bridge import _prepare_body
    from app.registry.fulltext_backfill import backfill_round, queue_stats
    from app.db import session_scope
    from app.models import Article

    detail_calls.clear()
    budget = [1]
    plan = _prepare_body(CollectedItem(url="https://example.com/short",
                                       title="Prototype research summary",
                                       summary=SHORT_SUMMARY), fake_fetch, budget)
    ok_case = {"grade": plan.grade, "status": plan.status, "body_chars": len(plan.content),
               "contains_tail_sentence": TAIL in plan.content,
               "detail_calls": list(detail_calls), "budget_left": budget[0],
               "summary_kept": plan.summary_text}

    # 摘要 + 无详情 → SUMMARY（不是 FULLTEXT），且**不再无条件重试**：队列 attempts 有上限
    calls2: list[str] = []

    def failing_fetch(url: str) -> str:
        calls2.append(url)
        return ""

    budget2 = [1]
    plan2 = _prepare_body(CollectedItem(url="https://example.com/short2",
                                        title="Prototype research summary 2",
                                        summary=SHORT_SUMMARY), failing_fetch, budget2)
    fail_case = {"grade": plan2.grade, "status": plan2.status,
                 "body_chars": len(plan2.content),
                 "summary_is_partial_not_fulltext": plan2.grade == "SUMMARY",
                 "detail_calls": list(calls2)}

    from app.registry.ingest_bridge import ingest_items
    from app.collectors.base import CollectedItem as CI
    trib = [CI(url="https://example.com/trial-%d" % i,
               title="Trial %d partial summary material" % i, summary=SHORT_SUMMARY)
            for i in range(2)]
    ingest_items("after_collection", trib, max_detail_fetches=0, run_id="after-trial-seed")
    attempts = []
    for _ in range(6):
        st = backfill_round(failing_fetch, 2, max_attempts=2, retry_delay_sec=0)
        attempts.append(st["fetched"])
    with session_scope() as db:
        q = queue_stats(db)
        arts = [{"url": a.original_url, "grade": (a.source_metadata or {}).get("content_grade"),
                 "chars": len(a.clean_content or "")}
                for a in db.query(Article).filter(Article.original_url.like(
                    "%example.com/trial-%")).all()]
    return {"fulltext_case": ok_case, "detail_failed_case": fail_case,
            "no_infinite_retry": {"requests_per_round": attempts,
                                  "queue_after": q, "articles": arts}}


def main() -> dict:
    _setup()
    out = {"col01_feed_fulltext_passthrough": check_col01(),
           "col02_fair_backfill_rounds": check_col02(),
           "col03_summary_is_fallback": check_col03()}
    (RECORDS / "after.json").write_text(json.dumps(out, ensure_ascii=False, indent=2),
                                        encoding="utf-8")

    c1, c2, c3 = (out["col01_feed_fulltext_passthrough"],
                  out["col02_fair_backfill_rounds"], out["col03_summary_is_fallback"])
    assert c1["detail_calls_count"] == 0, c1["detail_calls"]
    assert c1["article"]["body_chars"] > 200 and c1["article"]["contains_tail_sentence"], c1
    assert c2["filled_all_at_cycle"] is not None and c2["filled_all_at_cycle"] <= 2, c2
    assert c2["fourth_round_requests"] == 0, c2["cycles"][3]
    assert c3["fulltext_case"]["grade"] == "FULLTEXT" and c3["fulltext_case"][
        "contains_tail_sentence"], c3["fulltext_case"]
    assert c3["detail_failed_case"]["summary_is_partial_not_fulltext"], c3["detail_failed_case"]
    tail = c3["no_infinite_retry"]
    assert tail["queue_after"]["by_state"].get("DEAD", 0) >= 1 or not tail["requests_per_round"][-1], tail
    print(json.dumps(out, ensure_ascii=False, indent=2))
    print("\nALL ACCEPTANCE ASSERTIONS PASSED")
    return out


if __name__ == "__main__":
    main()
