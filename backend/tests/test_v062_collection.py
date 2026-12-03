"""tests/test_v062_collection.py —— Phase D 采集/全文质量回归（v0.6.2）

覆盖三条审计缺陷 + 两项交付的可复核口径（全部离线：详情页 HTML 为本地合成）：

  AUD-COL-01  RSS/Atom 正文被适配器丢弃 → 现在 summary/content_html 原样透传，
              能力指标（`text_chars`）与最终材料同源；有完整原文时**零**详情请求。
  AUD-COL-02  重复旧条目耗尽详情预算且成功正文不回填 → 先去重再决定抓详情；
              持久化补全队列公平轮转（预算=1 × 3 条 → ≤3 轮补全，第 4 轮 0 请求）；
              正文版本化回填（旧版本可审计、FTS/引用偏移/证据关联不被静默破坏）。
  AUD-COL-03  任意非空摘要阻止抓原文 → 摘要降级为**兜底**，完整原文优先；
              分级 FULLTEXT / PARTIAL / SUMMARY / STRUCTURED / METADATA / MISSING。
  UI-01       `articles.primary_domain` 只写受控研究领域，站点主机落在 `source_host`。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import text

from app.collectors.base import CollectedItem
from app.db import session_scope
from app.models import Article
from app.registry import identity
from app.registry.adapters.base import AdapterContext
from app.registry.adapters.feed import FeedAdapter
from app.registry.fulltext_backfill import (GRADE_FULLTEXT, GRADE_METADATA, GRADE_MISSING,
                                            GRADE_PARTIAL, GRADE_STRUCTURED, GRADE_SUMMARY,
                                            apply_fulltext, backfill_round, claim_batch,
                                            enqueue, grade_of, queue_stats, recover_stale,
                                            version_history)
from app.registry.ingest_bridge import _prepare_body, ingest_items
from app.registry.models import RegistrySource
from app.registry.fetch import FetchOutcome, RequestBudget

# ============================================================ 夹具与工具
TAIL = "Independent replication is required before deploying this prototype"
SHORT_SUMMARY = "Short teaser only, eighteen"          # 18 字摘要（审计反例口径）


def _detail_html(tail: str = TAIL, paragraphs: int = 8) -> str:
    """可被 L2/L3/L4 提取器稳定识别的本地 article 页（≥200 字正文，含尾部句子）。"""
    return ("<html><body><article><h1>Experimental processor design</h1>"
            + "".join(
                "<p>Researchers measured processor performance under controlled laboratory "
                "conditions. The new design reduces memory transfers while preserving the "
                "accuracy of the original algorithm. Experiment number %d.</p>" % i
                for i in range(paragraphs))
            + "<p>%s in commercial systems.</p></article></body></html>" % tail)


class _Fetcher:
    """计数型详情抓取器：`calls` 就是"详情请求数"（验收的核心数字）。"""

    def __init__(self, html: str | None = None, fail: bool = False):
        self.html = html if html is not None else _detail_html()
        self.fail = fail
        self.calls: list[str] = []

    def __call__(self, url: str) -> str:
        self.calls.append(url)
        if self.fail:
            raise RuntimeError("detail fetch failed")
        return self.html


class _Env:
    def __init__(self, org_id: str):
        self.org_id = org_id
        self.sources: list[str] = []


@pytest.fixture()
def env(db):
    org_id = "org_col_" + uuid.uuid4().hex[:8]
    with session_scope() as s:
        from app.registry.models import Organization
        s.add(Organization(organization_id=org_id,
                           display_name="collection 测试机构 %s" % org_id,
                           canonical_domain="%s.example.org" % org_id,
                           independence_key=org_id))
    box = _Env(org_id)
    yield box
    _cleanup(box)


def _source(box: _Env, tag: str, *, domain_category: str | None = "research",
            kind: str = "rss") -> str:
    endpoint = "https://%s.example.org/feed.xml?t=%s" % (tag, uuid.uuid4().hex[:8])
    sid = identity.make_id("source", "v062-col-test", tag, uuid.uuid4().hex)
    with session_scope() as s:
        s.add(RegistrySource(
            source_id=sid, organization_id=box.org_id, publisher_key="pub_v062_col",
            publisher_name="Collection 测试机构", independence_key=box.org_id,
            role="primary", publisher_role="primary",
            display_name="collection 源 %s" % tag, endpoint=endpoint,
            endpoint_url_key=identity.url_key(endpoint), endpoint_kind=kind,
            adapter="feed_default", adapter_config={}, observed_format="rss",
            access_mode="open", status="verified", priority_class=10,
            poll_interval_minutes=60, enabled=True, soft_deleted=False,
            request_budget_per_run=3, max_items=60, quality_tier="B",
            domain_category=domain_category))
    box.sources.append(sid)
    return sid


def _cleanup(box: _Env) -> None:
    ids = box.sources
    if not ids:
        return
    marks = ",".join(":s%d" % i for i in range(len(ids)))
    params = {"s%d" % i: sid for i, sid in enumerate(ids)}
    with session_scope() as s:
        eps = [r[0] for r in s.execute(text(
            "SELECT legacy_ep_id FROM registry_sources WHERE legacy_ep_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        chs = [r[0] for r in s.execute(text(
            "SELECT legacy_ch_id FROM registry_sources WHERE legacy_ch_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        pubs = [r[0] for r in s.execute(text(
            "SELECT legacy_pub_id FROM registry_sources WHERE legacy_pub_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        aids: list[int] = []
        s.execute(text("DELETE FROM material_links WHERE source_id IN (%s)" % marks), params)
        if eps:
            eps_sql = ",".join("'%s'" % e for e in eps)
            aids = [int(r[0]) for r in s.execute(text(
                "SELECT article_id FROM articles WHERE ep_id IN (%s)" % eps_sql))]
        if aids:
            body = ",".join(str(a) for a in aids)
            s.execute(text("DELETE FROM user_article_state WHERE article_id IN (%s)" % body))
            s.execute(text("DELETE FROM evidence_discoveries WHERE article_id IN (%s)" % body))
            s.execute(text("DELETE FROM material_links WHERE article_id IN (%s)" % body))
            s.execute(text("DELETE FROM article_content_queue WHERE article_id IN (%s)" % body))
            s.execute(text("DELETE FROM article_content_versions WHERE article_id IN (%s)" % body))
            s.execute(text("DELETE FROM articles WHERE article_id IN (%s)" % body))
        s.execute(text("DELETE FROM article_content_queue WHERE article_id NOT IN "
                       "(SELECT article_id FROM articles)"))
        s.execute(text("DELETE FROM registry_sources WHERE source_id IN (%s)" % marks), params)
        if eps:
            s.execute(text("DELETE FROM endpoint WHERE ep_id IN (%s)"
                           % ",".join("'%s'" % e for e in eps)))
        if chs:
            s.execute(text("DELETE FROM channel WHERE ch_id IN (%s)"
                           % ",".join("'%s'" % c for c in chs)))
        if pubs:
            s.execute(text("DELETE FROM publisher WHERE pub_id IN (%s)"
                           % ",".join("'%s'" % p for p in pubs)))
        s.execute(text("DELETE FROM organizations WHERE organization_id=:o"), {"o": box.org_id})


def _rss(long_body: str, *, description: str = "Actual source summary text") -> bytes:
    return ('<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
            "<channel><title>Fixture</title><item>"
            "<title>Original research result</title>"
            "<link>https://fixture.example.org/full-feed</link>"
            "<pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>"
            "<description>%s</description>"
            "<content:encoded><![CDATA[%s]]></content:encoded>"
            "</item></channel></rss>" % (description, long_body)).encode()


def _collect(data: bytes):
    class _Client:
        def get(self, *a, **kw):
            return FetchOutcome(ok=True, status=200, content=data,
                                content_type="application/rss+xml",
                                requested_url="https://fixture.example.org/rss",
                                final_url="https://fixture.example.org/rss")

    return FeedAdapter().collect(AdapterContext(
        source_id="v062-col", endpoint_url="https://fixture.example.org/rss",
        http=_Client(), budget=RequestBudget(1)))


# ============================================================ AUD-COL-01
def test_col01_feed_adapter_forwards_actual_text():
    """RSS 的 description + content:encoded **实际文本**必须进 CollectedItem。"""
    body = _detail_html()
    res = _collect(_rss(body, description="Small teaser paragraph about the result"))
    assert res.ok and res.items
    item = res.items[0]
    assert item.summary and "Small teaser" in item.summary      # 摘要原样保留
    assert item.content_html and "<p>" in item.content_html      # 正文 HTML 保留
    assert TAIL in item.content_html
    # 能力指标与交付材料同源：text_chars 是**实际文本**长度（≤ 输入 HTML 长度），不是字节数
    assert 600 < res.text_chars <= len(body)
    assert item.raw["content_grade_hint"] == GRADE_FULLTEXT
    assert res.raw["item_quality"]["forwarded_content_html"] == 1
    assert res.raw["item_quality"]["forwarded_summary"] == 1


def test_col01_description_only_feed_is_still_body():
    """RSS 2.0 常把全文放在 <description>（无 content:encoded）——同样要当正文透传。"""
    long_text = ("<p>Paragraph one of the release explains the regulatory decision in "
                 "detail and gives the full reasoning behind it.</p>"
                 "<p>Paragraph two adds the timetable and the affected institutions.</p>"
                 "<p>%s.</p>" % TAIL)
    data = ('<rss version="2.0"><channel><title>D</title><item>'
            "<title>Decision notice</title><link>https://fixture.example.org/desc</link>"
            "<pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate>"
            "<description><![CDATA[%s]]></description></item></channel></rss>"
            % long_text).encode()
    res = _collect(data)
    item = res.items[0]
    assert item.content_html and TAIL in item.content_html
    assert res.text_chars > 200


def test_col01_short_summary_is_not_promoted_to_body():
    """短摘要不是正文：content_html 必须为空（不得把摘要冒充完整原文）。"""
    data = ('<rss version="2.0"><channel><title>S</title><item>'
            "<title>Short entry</title><link>https://fixture.example.org/short</link>"
            "<description>%s</description></item></channel></rss>"
            % SHORT_SUMMARY).encode()
    res = _collect(data)
    item = res.items[0]
    assert item.summary == SHORT_SUMMARY
    assert item.content_html == ""
    assert item.raw["content_grade_hint"] == GRADE_SUMMARY
    assert res.text_chars == len(SHORT_SUMMARY)


def test_registry_detail_fetch_can_write_budget_after_feed_commit(env):
    from app.db import raw_connect

    sid = _source(env, "manual-budget")
    item = CollectedItem(url="https://manual-budget.example.org/a", title="Manual collection test",
                         summary=SHORT_SUMMARY)

    def fetch_detail(url):
        con = raw_connect()
        try:
            con.execute("PRAGMA busy_timeout=50")
            con.execute("BEGIN IMMEDIATE")
            assert con.execute("SELECT 1 FROM articles WHERE original_url=?", (url,)).fetchone()
            con.commit()
        finally:
            con.close()
        return _detail_html()

    result = ingest_items(sid, [item], detail_fetcher=fetch_detail, defer_details=True,
                          max_detail_fetches=1, run_id="manual-budget")
    assert result["new_articles"] == result["backfill"]["filled"] == 1
    with session_scope() as session:
        assert TAIL in session.get(Article, result["first_new_article_id"]).clean_content


def test_col01_feed_fulltext_costs_zero_detail_requests(env):
    """feed 已给完整原文 → 从 collect 到 articles 全链路**零**详情请求，正文含尾部句子。"""
    sid = _source(env, "col01")
    res = _collect(_rss(_detail_html()))
    fetcher = _Fetcher()
    stats = ingest_items(sid, res.items, detail_fetcher=fetcher, max_detail_fetches=5,
                         run_id="col01")
    assert stats["new_articles"] == 1 and stats["fulltext_articles"] == 1
    assert fetcher.calls == [], "已有完整原文时不得再请求详情页"
    with session_scope() as s:
        art = s.query(Article).filter(
            Article.original_url == "https://fixture.example.org/full-feed").one()
        assert art.clean_content and TAIL in art.clean_content
        assert len(art.clean_content) > 200
        assert art.extraction_status == "ok"
        assert art.source_metadata["content_grade"] == GRADE_FULLTEXT
        assert art.source_metadata["detail_fetched"] is False


# ============================================================ AUD-COL-02
def _empty_items(tag: str, count: int = 3) -> list[CollectedItem]:
    token = uuid.uuid4().hex[:6]
    return [CollectedItem(url="https://%s.example.org/a/%s-%d" % (tag, token, i),
                          title="Independent prototype %d architecture research results" % i)
            for i in range(count)]


def _ids_for(tag: str) -> list[int]:
    """取本测试自建材料的 article_id（只对本测试的 URL 前缀生效）。

    测试库是**全量共享**的：其他测试文件也会经 `ingest_items` 留下队列行，所以我的断言
    必须按自己的 article_id 收窄，否则"队列里有多少 DONE"这种全局计数会被别人污染。
    """
    with session_scope() as s:
        return [int(r[0]) for r in s.execute(
            text("SELECT article_id FROM articles WHERE original_url LIKE :p ORDER BY article_id"),
            {"p": "https://%s.example.org/%%" % tag}).fetchall()]


def _queue_rows(ids: list[int]) -> dict:
    """按 article_id 收窄的队列状态（due = 现在可领的条数）。"""
    if not ids:
        return {"by_state": {}, "due": 0}
    marks = ",".join(str(int(i)) for i in ids)
    with session_scope() as s:
        rows = s.execute(text(
            "SELECT state, COUNT(*) FROM article_content_queue WHERE article_id IN (%s) "
            "GROUP BY state" % marks)).fetchall()
        due = s.execute(text(
            "SELECT COUNT(*) FROM article_content_queue WHERE article_id IN (%s) AND state IN "
            "('PENDING','RETRY') AND (next_attempt_at IS NULL OR next_attempt_at <= :ts)"
            % marks), {"ts": __import__("datetime").datetime.now(
                timezone.utc).isoformat()}).scalar()
    return {"by_state": {r[0]: int(r[1]) for r in rows}, "due": int(due or 0)}


def test_col02_fair_backfill_fills_within_three_rounds_then_zero_requests(env):
    """审计原反例：固定顺序、预算=1、3 条初始空正文。

    期望：≤3 轮全部补全；**第 4 轮 0 次详情请求**（第 5 轮同样 0）。
    """
    sid = _source(env, "col02")
    items = _empty_items("col02")
    seed = ingest_items(sid, items, max_detail_fetches=0, run_id="col02-seed")
    assert seed["new_articles"] == 3 and seed["metadata_only"] == 3

    fetcher = _Fetcher()
    rounds = []
    for cycle in range(5):
        fetcher.calls.clear()
        stats = ingest_items(sid, items, detail_fetcher=fetcher, max_detail_fetches=1,
                             run_id="col02-%d" % cycle)
        with session_scope() as s:
            bodies = sorted(len(a.clean_content or "") for a in s.query(Article).filter(
                Article.original_url.in_([i.url for i in items])).all())
        rounds.append({"cycle": cycle, "calls": list(fetcher.calls),
                       "bodies": bodies, "duplicates": stats["duplicates"]})

    # 每轮恰好 1 次请求，且请求的对象**每次不同**（公平轮转，不是老抓第一条）
    assert [len(r["calls"]) for r in rounds[:3]] == [1, 1, 1]
    first_three = [r["calls"][0] for r in rounds[:3]]
    assert len(set(first_three)) == 3, first_three
    # 至多 3 轮内 3 条全部有正文
    assert rounds[2]["bodies"][0] > 200, rounds[2]["bodies"]
    # 第四轮起 0 次详情请求（幂等、不重复消耗预算）
    assert rounds[3]["calls"] == [] and rounds[4]["calls"] == []
    assert all(r["duplicates"] == 3 for r in rounds)      # 仍然是重复条目，没有多造材料
    q = _queue_rows(_ids_for("col02"))
    assert q["by_state"].get("DONE") == 3 and q["due"] == 0, q


def test_col02_duplicate_with_fulltext_does_not_spend_budget(env):
    """已有完整正文的旧材料不再消耗预算（验收要求 2）。"""
    sid = _source(env, "col02b")
    items = [CollectedItem(url="https://col02b.example.org/full", title="Full body item",
                           content_html=_detail_html())]
    first = ingest_items(sid, items, max_detail_fetches=3, run_id="c-dupe-1")
    assert first["fulltext_articles"] == 1
    fetcher = _Fetcher()
    second = ingest_items(sid, items, detail_fetcher=fetcher, max_detail_fetches=3,
                          run_id="c-dupe-2")
    assert second["duplicates"] == 1
    assert fetcher.calls == []
    assert second["backfill_requests"] == 0


def test_col02_backfill_is_versioned_and_keeps_time_and_provenance(env):
    """版本化回填：旧正文可审计，发布时间/time_state/溯源一律不动。"""
    sid = _source(env, "col02c")
    items = [CollectedItem(url="https://col02c.example.org/item",
                           title="Versioned backfill material item",
                           summary=SHORT_SUMMARY,
                           published_at=datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc))]
    ingest_items(sid, items, max_detail_fetches=0, run_id="ver-seed")
    with session_scope() as s:
        art = s.query(Article).filter(
            Article.original_url == "https://col02c.example.org/item").one()
        before = {"published_at": art.published_at, "time_state": art.source_metadata.get(
            "time_state"), "provenance": art.source_metadata.get("registry_source_id"),
            "body": art.clean_content, "grade": art.source_metadata.get("content_grade"),
            "article_id": art.article_id}
        assert before["grade"] == GRADE_SUMMARY
        # 第一次回填
        payload = apply_fulltext(s, art, content=_detail_html().replace("<p>", "").replace(
            "</p>", "\n"), raw_html=_detail_html(), grade=GRADE_FULLTEXT,
            method="trafilatura", source="test", source_host="col02c.example.org")
        s.flush()
        assert payload["version_no"] == 1 and payload["grade_before"] == GRADE_SUMMARY
        # 第二次回填（更长）→ 第二版
        longer = (_detail_html().replace("<p>", "").replace("</p>", "\n") +
                  "Additional concluding paragraph with further verification details.")
        apply_fulltext(s, art, content=longer, raw_html=None, grade=GRADE_FULLTEXT,
                       method="readability", source="test")
        s.flush()
        assert art.published_at == before["published_at"], "不得改原发布时间"
        assert art.source_metadata.get("time_state") == before["time_state"]
        assert art.source_metadata.get("registry_source_id") == before["provenance"]
        assert art.source_metadata["content_version"] == 2
        hist = version_history(s, before["article_id"])
        assert [h["version_no"] for h in hist] == [1, 2]
        assert hist[0]["grade_before"] == GRADE_SUMMARY
        assert hist[0]["chars_before"] == len(before["body"] or "")
        assert hist[0]["method"] == "trafilatura"


def test_col02_backfill_reanchors_quotes_and_syncs_fts(env):
    """正文变化后：引用偏移重算、证据不静默消失、FTS 能搜到新正文。"""
    sid = _source(env, "col02d")
    items = [CollectedItem(url="https://col02d.example.org/item",
                           title="Evidence reanchor material item",
                           summary="Official summary sentence about the processor benchmark.")]
    ingest_items(sid, items, max_detail_fetches=0, run_id="reanchor-seed")
    quote = "Independent replication is required"
    with session_scope() as s:
        art = s.query(Article).filter(
            Article.original_url == "https://col02d.example.org/item").one()
        aid = art.article_id
        s.execute(text(
            "INSERT INTO evidence_discoveries (article_id, evidence_class, final_evidence_class,"
            " raw_quote, quote_verified, char_start, char_end, discovery_type, is_independent,"
            " created_at) VALUES (:a,'RELATED_MATERIAL','RELATED_MATERIAL',:q,1,0,0,"
            "'NEW_EVIDENCE',0,:ts)"),
            {"a": aid, "q": quote, "ts": datetime.now(timezone.utc).isoformat()})
    with session_scope() as s:
        art = s.get(Article, aid)
        text_body = _detail_html().replace("<p>", "").replace("</p>", "\n")
        payload = apply_fulltext(s, art, content=text_body, raw_html=None,
                                 grade=GRADE_FULLTEXT, method="trafilatura", source="test")
        assert payload["refs"]["refs_checked"] == 1
        assert payload["refs"]["refs_reanchored"] == 1
        row = s.execute(text("SELECT char_start, char_end, quote_verified, quote_match_kind "
                             "FROM evidence_discoveries WHERE article_id=:a"),
                        {"a": aid}).fetchone()
        assert row[2] in (1, True), "重定位成功必须保留 verified"
        assert row[0] is not None and text_body[row[0]:row[1]] == quote
    # FTS 同步（apply_fulltext 的调用方负责同步；这里验证载荷与 FTS 表能对上）
    from app.internal.schema import fts_sync, fts_search
    with session_scope() as s:
        art = s.get(Article, aid)
        fts_sync(aid, art.original_title or "", art.title_zh or "",
                 art.summary_zh or "", art.clean_content or "")
    hits = [h[0] for h in fts_search("Independent replication is required", limit=10)]
    assert aid in hits


def test_col02_queue_rotates_fairly_under_small_budget(env):
    """公平性可证明：小预算下每条被尝试次数几乎均匀，且不重复领同一条。"""
    sid = _source(env, "col02e")
    items = _empty_items("col02e", count=5)
    ingest_items(sid, items, max_detail_fetches=0, run_id="fair-seed")
    ids = _ids_for("col02e")
    fetcher = _Fetcher()
    claimed_order: list[str] = []
    for _ in range(2):
        fetcher.calls.clear()
        backfill_round(fetcher, 2, article_ids=ids)
        claimed_order.extend(fetcher.calls)
    assert len(claimed_order) == 4
    assert len(set(claimed_order)) == 4, claimed_order      # 一次也没重复
    with session_scope() as s:
        rows = s.execute(text(
            "SELECT attempts, COUNT(*) FROM article_content_queue WHERE article_id IN (%s) "
            "GROUP BY attempts" % ",".join(str(int(i)) for i in ids))).fetchall()
        attempts = {int(r[0]): int(r[1]) for r in rows}
    assert max(attempts) - min(attempts) <= 1               # 均匀：差不超过 1 次
    assert 0 in attempts and 1 in attempts                  # 有一条被领两次，其余各一次


def test_col02_lease_recovery_requeues_crashed_claims(env):
    """可恢复：崩溃留下的 INFLIGHT（租约过期）会被收回并重新可领。"""
    sid = _source(env, "col02f")
    items = _empty_items("col02f", count=1)
    ingest_items(sid, items, max_detail_fetches=0, run_id="lease-seed")
    ids = _ids_for("col02f")
    with session_scope() as s:
        rows = claim_batch(s, 1, article_ids=ids)
        assert len(rows) == 1 and rows[0]["state"] == "INFLIGHT"
        # 模拟进程崩溃：租约到期但没人结算
        s.execute(text("UPDATE article_content_queue SET lease_until=:past WHERE id=:i"),
                  {"past": "2000-01-01T00:00:00+00:00", "i": rows[0]["id"]})
        assert recover_stale(s) >= 1
        again = claim_batch(s, 1, article_ids=ids)
        assert len(again) == 1 and again[0]["article_id"] == rows[0]["article_id"]


# ============================================================ AUD-COL-03
def test_col03_short_summary_is_fallback_not_terminal():
    """18 字摘要 + 可用详情 → 完整原文（修复前：0 次请求、18 字 partial）。"""
    fetcher = _Fetcher()
    budget = [1]
    plan = _prepare_body(CollectedItem(url="https://x.example.org/a",
                                       title="Prototype research summary",
                                       summary=SHORT_SUMMARY), fetcher, budget)
    assert plan.grade == GRADE_FULLTEXT and plan.status == "ok"
    assert TAIL in plan.content and len(plan.content) > 200
    assert fetcher.calls == ["https://x.example.org/a"] and budget[0] == 0
    assert plan.summary_text == SHORT_SUMMARY            # 摘要仍作为元数据保留
    assert plan.fetched is True


def test_col03_detail_failure_keeps_partial_summary():
    """详情失败才保留 partial 摘要——且**不会**因此无限重试。"""
    fetcher = _Fetcher(fail=True)
    plan = _prepare_body(CollectedItem(url="https://x.example.org/b",
                                       title="Prototype research summary",
                                       summary=SHORT_SUMMARY), fetcher, [1])
    assert plan.grade == GRADE_SUMMARY and plan.status == "partial"
    assert plan.content == SHORT_SUMMARY
    assert len(fetcher.calls) == 1


def test_col03_grade_matrix_is_explicit():
    """分级矩阵：摘要/片段/结构化/元数据/缺失各不相同，摘要绝不算全文。"""
    assert grade_of(extraction_status="ok", chars=500) == GRADE_FULLTEXT
    assert grade_of(extraction_status="partial", chars=500) == GRADE_PARTIAL
    assert grade_of(extraction_status="partial", chars=18, from_summary=True) == GRADE_SUMMARY
    assert grade_of(extraction_status="partial", chars=500, from_summary=True) == GRADE_SUMMARY
    assert grade_of(extraction_status="failed", chars=0, structured=True) == GRADE_STRUCTURED
    assert grade_of(extraction_status="failed", chars=0, has_title=True) == GRADE_METADATA
    assert grade_of(extraction_status="failed", chars=0, has_title=False) == GRADE_MISSING

    # 结构化记录：无散文正文时不得冒充全文
    structured = CollectedItem(url="https://x.example.org/c", title="SDMX observation",
                               raw={"structured": True})
    plan = _prepare_body(structured, None, None)
    assert plan.grade == GRADE_STRUCTURED and plan.status == "partial"
    # 什么都没有
    empty = CollectedItem(url="https://x.example.org/d", title="Only a title")
    assert _prepare_body(empty, None, None).grade == GRADE_METADATA


def test_col03_no_infinite_retry_on_persistent_failure(env):
    """持续失败 → 队列 attempts 有上限，最终 DEAD，不再发请求。"""
    sid = _source(env, "col03")
    items = [CollectedItem(url="https://col03.example.org/item",
                           title="Persistently broken detail page item",
                           summary=SHORT_SUMMARY)]
    ingest_items(sid, items, max_detail_fetches=0, run_id="retry-seed")
    ids = _ids_for("col03")
    fetcher = _Fetcher(fail=True)
    spent = []
    for _ in range(5):
        fetcher.calls.clear()
        backfill_round(fetcher, 2, max_attempts=2, retry_delay_sec=0, article_ids=ids)
        spent.append(len(fetcher.calls))
        with session_scope() as s:      # 把退避时间清零，让下一轮真的能再领（模拟时间流逝）
            s.execute(text("UPDATE article_content_queue SET next_attempt_at=:past "
                           "WHERE original_url='https://col03.example.org/item'"),
                      {"past": "2000-01-01T00:00:00+00:00"})
    assert sum(spent) == 2, spent   # 最多 2 次尝试（max_attempts=2），之后不再发请求
    assert spent[-2:] == [0, 0], spent
    with session_scope() as s:
        state = s.execute(text("SELECT state, attempts FROM article_content_queue "
                               "WHERE original_url='https://col03.example.org/item'")).fetchone()
    assert state[0] == "DEAD", state
    assert int(state[1]) <= 2


# ============================================================ UI-01（domain）
def test_ui01_primary_domain_is_controlled_not_hostname(env):
    """primary_domain 只写受控研究领域；站点主机进 source_host + metadata。"""
    sid = _source(env, "ui01", domain_category="ai_compute")
    items = [CollectedItem(url="https://www.carbonbrief.org/story/1",
                           title="Carbon and compute policy story",
                           summary="A short official summary about the analysis.")]
    ingest_items(sid, items, max_detail_fetches=0, run_id="ui01")
    with session_scope() as s:
        art = s.query(Article).filter(
            Article.original_url == "https://www.carbonbrief.org/story/1").one()
        # Content classification takes precedence over the source category.
        assert art.primary_domain == "能源、资源与生态环境"
        assert "." not in (art.primary_domain or "")
        row = s.execute(text("SELECT source_host FROM articles WHERE article_id=:a"),
                        {"a": art.article_id}).one()
        assert row[0] == "carbonbrief.org"
        assert art.source_metadata["source_host"] == "carbonbrief.org"
        assert art.source_metadata["domain_category"] == "ai_compute"


def test_ui01_unknown_category_falls_back_to_UNKNOWN(env):
    sid = _source(env, "ui01b", domain_category="not_a_real_category")
    items = [CollectedItem(url="https://data.ourworldindata.org/chart",
                           title="Data note about long run series",
                           summary="A short official summary of the data note.")]
    ingest_items(sid, items, max_detail_fetches=0, run_id="ui01b")
    with session_scope() as s:
        art = s.query(Article).filter(
            Article.original_url == "https://data.ourworldindata.org/chart").one()
        assert art.primary_domain == "UNKNOWN"


# ============================================================ 队列入队幂等
def test_enqueue_is_idempotent_and_idempotent_for_done_rows(env):
    """重复入队不得清零 attempts（否则公平轮转退化成"永远第一条"）。"""
    sid = _source(env, "qidem")
    items = _empty_items("qidem", count=2)
    ingest_items(sid, items, max_detail_fetches=0, run_id="qidem-seed")
    with session_scope() as s:
        aid = s.execute(text("SELECT article_id FROM articles WHERE original_url LIKE "
                             "'https://qidem.example.org/a/%'ORDER BY article_id")).first()[0]
        assert enqueue(s, article_id=aid, url=items[0].url, grade=GRADE_METADATA) == "requeued"
        s.execute(text("UPDATE article_content_queue SET attempts=2, state='DONE', "
                       "grade_now='FULLTEXT' WHERE article_id=:a"), {"a": aid})
        assert enqueue(s, article_id=aid, url=items[0].url, grade=GRADE_SUMMARY) == "exists"
        row = s.execute(text("SELECT attempts, state FROM article_content_queue "
                             "WHERE article_id=:a"), {"a": aid}).first()
        assert int(row[0]) == 2 and row[1] == "DONE"


@pytest.mark.parametrize("category", sorted(__import__('app.registry.domain_taxonomy',fromlist=['REGISTRY_CATEGORIES']).REGISTRY_CATEGORIES))
def test_all_registry_categories_use_research_taxonomy(env, category, monkeypatch):
    from app.registry.domain_taxonomy import CATEGORY_TO_DOMAIN
    from app.registry.ingest_bridge import controlled_primary_domain
    from app.quality import assess_service
    def no_inference(**kwargs):
        raise RuntimeError("Controlled absence of content inference")
    monkeypatch.setattr(assess_service, 'assess_one', no_inference)
    assert controlled_primary_domain(None,category)==CATEGORY_TO_DOMAIN[category]
    sid=_source(env,'taxonomy-'+category,domain_category=category)
    url='https://taxonomy.example/'+category
    ingest_items(sid,[CollectedItem(url=url,title='Neutral bulletin',summary='No research subject specified.')],max_detail_fetches=0)
    with session_scope() as session:
        a=session.query(Article).filter_by(original_url=url).one()
        from app.registry.domain_taxonomy import LEGAL_DOMAINS
        assert a.primary_domain in LEGAL_DOMAINS
        assert a.primary_domain not in CATEGORY_TO_DOMAIN
        assert a.primary_domain == CATEGORY_TO_DOMAIN[category]
    assert controlled_primary_domain(None,'unrecognised-category')=='UNKNOWN'
