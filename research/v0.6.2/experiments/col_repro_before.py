"""col_repro_before.py —— Phase D 三个采集缺陷的**修复前**最小复现（自带独立临时库）。

运行：
    python research/v0.6.2/experiments/col_repro_before.py

纪律：
  * 只用 `IW_DB_PATH` 指向本目录下的独立副本（`records/col_repro/repro_before.db`），
    绝不碰 `data/runtime/workbench.db` 或其他代理的副本；
  * 详情页 HTML 为本地合成，不发任何真实网络请求；
  * 输出 `records/col_repro/before.json`（before 证据）。

三个反例（与审计 docs/audit/v0.6.1/scripts/collection_probe.py 对齐）：
  COL-01 带全文 RSS：FeedAdapter.collect() 输出的 summary/content_html 为空，
         但 AbilityResult.text_chars 报告 2441 —— "有正文"是假的。
  COL-02 固定顺序 + 详情预算=1 + 3 条空正文：每轮都抓第 1 条，抓回来的正文
         落在 duplicate 分支被丢弃，3 轮后 3 条仍全空。
  COL-03 18 字摘要 + 可用详情：_prepare_body 直接返回 partial，0 次详情请求。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

RECORDS = ROOT / "research" / "v0.6.2" / "records" / "col_repro"
RECORDS.mkdir(parents=True, exist_ok=True)
DB = RECORDS / "repro_before.db"
if DB.exists():
    DB.unlink()
os.environ["IW_DB_PATH"] = str(DB)
os.environ["IW_DATA_DIR"] = str(RECORDS)

DETAIL_HTML = (
    "<html><body><article><h1>Experimental processor design</h1>"
    + "".join(
        "<p>Researchers measured processor performance under controlled laboratory "
        "conditions. The new design reduces memory transfers while preserving the "
        "accuracy of the original algorithm. Independent replication is required "
        "before deploying this prototype in commercial systems. Experiment number "
        "%d.</p>" % i
        for i in range(8)
    )
    + "</article></body></html>"
)
TAIL_SENTENCE = "Independent replication is required before deploying this prototype"

calls: list[str] = []


def fake_fetch(url: str) -> str:
    calls.append(url)
    return DETAIL_HTML


def _setup_db() -> None:
    from app.internal.schema import create_all, ensure_defaults

    create_all()
    ensure_defaults()


def repro_col03() -> dict:
    """摘要短路：18 字摘要 + 可用详情 → 期望得到完整原文，实测 0 次详情请求。"""
    from app.collectors.base import CollectedItem
    from app.registry.ingest_bridge import _prepare_body

    calls.clear()
    budget = [1]
    item = CollectedItem(url="https://example.com/audit-summary",
                         title="Prototype research summary",
                         summary="Short teaser only.")
    status, content, _raw, note = _prepare_body(item, fake_fetch, budget)
    return {"status": status, "body_chars": len(content),
            "detail_calls": list(calls), "budget_remaining": budget[0],
            "note": note, "tail_sentence_present": TAIL_SENTENCE in content}


def repro_col02() -> dict:
    """重复旧条目耗尽预算：固定顺序、预算=1、3 条空正文，跑 4 轮。"""
    from app.collectors.base import CollectedItem
    from app.db import session_scope
    from app.models import Article
    from app.registry.ingest_bridge import ingest_items
    from app.registry.models import RegistrySource

    with session_scope() as db:
        org = db.query(RegistrySource).first()
        if org is None:
            from app.registry.models import Organization
            db.add(Organization(organization_id="org_repro", display_name="Repro Org",
                                canonical_domain="repro.example.com",
                                independence_key="repro_org"))
            db.flush()
            org_id = "org_repro"
        else:
            org_id = org.organization_id
        db.add(RegistrySource(
            source_id="repro_collection", organization_id=org_id,
            publisher_key="repro_pub", independence_key="repro_collection_org",
            display_name="Repro collection", endpoint="https://example.com/repro-feed",
            endpoint_url_key="https://example.com/repro-feed", endpoint_kind="rss",
            status="candidate", enabled=False))

    items = [CollectedItem(url="https://example.com/repro-%d" % i,
                           title="Independent prototype %d architecture research results" % i)
             for i in range(3)]
    seed = ingest_items("repro_collection", items, max_detail_fetches=0, run_id="repro-seed")
    cycles = []
    for cycle in range(4):
        calls.clear()
        stats = ingest_items("repro_collection", items, detail_fetcher=fake_fetch,
                             max_detail_fetches=1, run_id="repro-cycle-%d" % cycle)
        with session_scope() as db:
            stored = [{"url": a.original_url, "body_chars": len(a.clean_content or ""),
                       "status": a.extraction_status}
                      for a in db.query(Article).filter(
                          Article.original_url.in_([i.url for i in items])).all()]
        stored.sort(key=lambda x: x["url"])
        cycles.append({"cycle": cycle, "fetched": list(calls), "stats": stats,
                       "stored": stored})
    filled = sum(1 for c in cycles[-1]["stored"] if c["body_chars"] > 0)
    return {"seed": seed, "cycles": cycles, "filled_after_4_rounds": filled,
            "fifth_round_detail_calls": None}


def repro_col01() -> dict:
    """feed 全文丢弃：20 字摘要 + >200 字正文。"""
    from app.collectors.base import CollectedItem  # noqa: F401
    from app.registry.adapters.base import AdapterContext
    from app.registry.adapters.feed import FeedAdapter
    from app.registry.fetch import FetchOutcome, RequestBudget

    long_body = (
        "<html><body><article><h1>Original research result</h1>"
        + "".join(
            "<p>Paragraph %d: the benchmark suite re-ran every measurement with a "
            "fixed thermal budget, and the reported speedups held within one percent "
            "across three independent machines.</p>" % i
            for i in range(4)
        )
        + "<p>%s in commercial systems.</p></article></body></html>" % TAIL_SENTENCE
    )

    class FeedClient:
        def get(self, *a, **kw):
            data = (
                '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
                "<channel><title>Repro</title><item>"
                "<title>Original research result</title>"
                "<link>https://example.com/full-feed</link>"
                "<pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>"
                "<description>Actual source summary</description>"
                "<content:encoded><![CDATA[%s]]></content:encoded>"
                "</item></channel></rss>" % long_body
            ).encode()
            return FetchOutcome(ok=True, status=200, content=data,
                                content_type="application/rss+xml",
                                requested_url="https://example.com/rss",
                                final_url="https://example.com/rss")

    res = FeedAdapter().collect(AdapterContext(
        source_id="repro", endpoint_url="https://example.com/rss",
        http=FeedClient(), budget=RequestBudget(1)))
    it = res.items[0]
    return {"input_body_chars": len(long_body),
            "output_summary_chars": len(it.summary or ""),
            "output_content_html_chars": len(it.content_html or ""),
            "reported_text_chars": res.text_chars,
            "raw": it.raw}


def main() -> dict:
    _setup_db()
    out = {"col01_feed_content_loss": repro_col01(),
           "col02_duplicate_budget_drain": repro_col02(),
           "col03_summary_short_circuit": repro_col03()}
    (RECORDS / "before.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return out


if __name__ == "__main__":
    main()
