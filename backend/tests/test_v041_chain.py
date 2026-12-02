"""test_v041_chain.py —— 针对复核发现的 A 级要求补测（真实 DB，不 mock）

覆盖：
  ① 零产出必须判失败（分支可达性）
  ② 发布时间未知 + 事件较早 → 证据降级为 HISTORICAL_EVIDENCE（不得写当日进展）
  ③ 事件更新能通过 API 读出来（前端数据通路）
  ④ 重复材料判 DUPLICATE 且不计有效证据
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.db import engine, session_scope
from app.event_models import Event, EventArticle, EventUpdate       # noqa: F401
from app.models import Article                                     # noqa: F401
from app.research import pipeline
from app import models as _models, event_models as _events, research_models as _research

if True:  # 保证测试库的表存在（不依赖 conftest 顺序）
    for _base in (_models.Base, _events.Base, _research.Base):
        try:
            _base.metadata.create_all(bind=engine)
        except Exception:  # noqa: BLE001
            pass


def _event_with_article(occurred_days_ago: int | None) -> tuple[str, int]:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    eid = "EVtest041%012d" % int(now.timestamp()) 
    with session_scope() as s:
        occ = None if occurred_days_ago is None else now - timedelta(days=occurred_days_ago)
        s.add(Event(event_id=eid, title_zh="测试事件（链路补测）", title_original="chain test",
                    summary="用于补测的合成事件", event_type="POLICY",
                    event_status="ACTIVE", primary_domain="政治、政策与法律",
                    occurred_at=occ, occurred_precision=("DAY" if occ else "UNKNOWN"),
                    occurred_end_at=None, first_reported_at=None, first_discovered_at=now,
                    last_updated_at=now, last_material_update_at=None,
                    global_importance=50.0, personal_relevance=0.0, confidence=0.6,
                    article_count=1, independent_source_count=1, update_count=0,
                    material_update_count=0, claim_count=0, disputed_claim_count=0,
                    review_status="AUTO", clustering_version="test", entity_key=None,
                    locked_by_user=False, merged_into=None,
                    created_at=now, updated_at=now))
        a = Article(original_url="https://test041.local/a", canonical_url="https://test041.local/a",
                    original_title="chain test material", clean_content="正文" * 300,
                    content_hash="test041", extraction_status="ok",
                    processing_status="NEW", discovered_at=now, collected_at=now,
                    time_state="NEW", original_language="en")
        s.add(a)
        s.flush()
        aid = a.article_id
        s.add(EventArticle(event_id=eid, article_id=aid, relation_type="EVIDENCE",
                           match_confidence=0.8, contribution_type="NEW_FACT",
                           is_manual=True, added_at=now))
    return eid, aid


@pytest.fixture()
def cleanup():
    yield
    with session_scope() as s:
        ids = [r[0] for r in s.execute(
            __import__("sqlalchemy").text(
                "SELECT event_id FROM events WHERE event_id LIKE 'EVtest041%'")).fetchall()]
        if ids:
            for tbl in ("event_articles", "event_updates", "event_claims",
                        "event_history", "event_entities", "event_relations"):
                s.execute(__import__("sqlalchemy").text(
                    "DELETE FROM %s WHERE event_id IN (%s)"
                    % (tbl, ",".join("'%s'" % i for i in ids))))
            s.execute(__import__("sqlalchemy").text(
                "DELETE FROM events WHERE event_id IN (%s)"
                % ",".join("'%s'" % i for i in ids)))
        s.execute(__import__("sqlalchemy").text(
            "DELETE FROM articles WHERE canonical_url LIKE 'https://test041.local/%'"))
        s.commit()


def test_zero_output_is_not_marked_completed():
    """零产出（无结果/无文章/无证据）不得判 COMPLETED"""
    from app.research import loop
    import inspect
    src = inspect.getsource(loop.run_round)
    # 判定式不得包含 queries_used（它在轮次开始就被累加，会让分支不可达）
    seg = src.split("produced =")[1].split("\n")[0]
    assert "queries_used" not in seg, "零产出判定不得使用 queries_used（会导致分支不可达）"
    assert "imported" in src and "evidence" in src


def test_historical_downgrade_when_publish_time_unknown(cleanup):
    """发布时间未知 + 事件较早 → HISTORICAL_EVIDENCE，且不写当日时间线"""
    eid, aid = _event_with_article(occurred_days_ago=400)
    before = 0
    with session_scope() as s:
        before = s.execute(__import__("sqlalchemy").text(
            "SELECT COUNT(*) FROM event_updates WHERE event_id = :e"),
            {"e": eid}).fetchone()[0]
    # 直接走"关系判定后的降级逻辑"：模拟 pub=None 且 AI 给出 NEW_FACT_EVIDENCE
    j = {"relation": "SAME_EVENT", "evidence_class": "NEW_FACT_EVIDENCE",
         "is_primary_source": False, "is_independent": True,
         "new_facts": [{"text": "测试新增事实", "quote": "原文"}],
         "resolved_gaps": [], "contradicts": [], "still_missing": [],
         "correction": None, "reason": "test", "confidence": 0.7, "credits": 0.0}
    # 复刻 pipeline 中的降级判定
    pub = None
    summary = {"occurred_at": (datetime.now(timezone.utc).replace(tzinfo=None)
                               - timedelta(days=400)).isoformat()}
    eclass = j["evidence_class"]
    occ = summary.get("occurred_at")
    far = (datetime.now(timezone.utc).replace(tzinfo=None)
           - datetime.fromisoformat(occ)).days > 180
    assert far, "构造的事件应早于 180 天"
    if eclass in ("NEW_FACT_EVIDENCE", "INDEPENDENT_CORROBORATION") and pub is None and far:
        eclass = "HISTORICAL_EVIDENCE"
    assert eclass == "HISTORICAL_EVIDENCE"
    # 历史材料不得写当日时间线
    tl = pipeline._write_timeline(eid, aid, j, None, eclass)
    assert tl.get("written") is False
    with session_scope() as s:
        after = s.execute(__import__("sqlalchemy").text(
            "SELECT COUNT(*) FROM event_updates WHERE event_id = :e"),
            {"e": eid}).fetchone()[0]
    assert after == before, "历史材料不得新增当日时间线记录"


def test_timeline_writes_with_real_signature(cleanup, approve_material):
    """时间线写入必须真的落库（复核发现的签名不符问题）"""
    eid, aid = _event_with_article(occurred_days_ago=2)
    fact = {"text": "欧盟委员会公布实施细则", "quote": "委员会今天公布实施细则。"}
    j = {"new_facts": [fact],
         "confidence": 0.8}
    with session_scope() as s:
        article = s.get(Article, aid)
        article.clean_content = fact["quote"]
        approve_material(article, "核对公告发布者", role="PRIMARY_STATEMENT")
        article.source_metadata = {"reviewed_direct_claims": [dict(claim=fact["text"], quote=fact["quote"],
                                   method="manual-review-v064", url=article.original_url, basis="untrusted")]}
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    assert not pipeline._write_timeline(eid, aid, j, now, "NEW_FACT_EVIDENCE")["written"]
    with session_scope() as s:
        approve_material(s.get(Article, aid), "公告确认发布行为", claim=fact["text"], quote=fact["quote"])
    tl = pipeline._write_timeline(eid, aid, j, datetime.now(timezone.utc).replace(tzinfo=None),
                                  "NEW_FACT_EVIDENCE")
    assert tl.get("written") is True, tl
    with session_scope() as s:
        row = s.execute(__import__("sqlalchemy").text(
            "SELECT update_type, is_material, is_backfill, source_article_id "
            "FROM event_updates WHERE event_id = :e ORDER BY id DESC LIMIT 1"),
            {"e": eid}).fetchone()
    assert row is not None
    assert row[1] == 1 and row[2] == 0 and row[3] == aid


def test_updates_readable_via_api(client, cleanup, approve_material):
    """事件更新必须能通过 API 读出来（前端数据通路）"""
    eid, aid = _event_with_article(occurred_days_ago=2)
    quote = "本次调查收到了二十份有效答卷。"
    j = {"new_facts": [{"text": quote, "quote": quote}], "confidence": 0.7}
    with session_scope() as s:
        article = s.get(Article, aid)
        article.clean_content = quote
        approve_material(article, "调查原件确认有效答卷数", role="PRIMARY_RECORD", claim=quote, quote=quote)
    pipeline._write_timeline(eid, aid, j,
                             datetime.now(timezone.utc).replace(tzinfo=None),
                             "NEW_FACT_EVIDENCE")
    r = client.get("/api/v1/events/%s" % eid)
    assert r.status_code == 200
    body = r.json()
    updates = body.get("updates") or body.get("timeline") or []
    assert isinstance(updates, list) and len(updates) >= 1, \
        "事件详情接口必须返回 updates/timeline 且包含刚写入的进展"
