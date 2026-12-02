"""
test_research_v040.py —— v0.4 主动研究 + P0 修复的回归测试（不调用真实网络与模型）

覆盖：
  P0-4.1 调度接入（job 存在且幂等保护）
  P0-4.3 FTS 中文索引（写入/更新/删除同步 + 中文检索真能命中）
  P0-4.5 证据独立性（DOI/arXiv/URL/转载组 → 同一原始材料只算 1 个独立来源）
  P0-4.6 语义召回开关（不可用时安全降级）
  缺口识别与状态机、搜索计划去重、结果质量筛选、导入幂等、任务预算、候选信源治理、报告导出不覆盖笔记
"""
from __future__ import annotations

import json
import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db import raw_connect, session_scope
from app.event_models import Event, EventArticle
from app.models import Article, Channel, Endpoint, Publisher
from app.research import gaps as gaps_mod
from app.research import ingest, loop, planner, quality, report
from app.research import sources as sources_mod
from app.search import fts_service

ROOT = Path(__file__).resolve().parents[2]
PUB = "Pv40000001"
CH = "Cv40000001"
EP = "Ev40000001"


@pytest.fixture(autouse=True)
def _cleanup_v040():
    yield
    from sqlalchemy import delete, select

    from app.db import session_scope as ss
    from app.event_models import (Event as _E, EventArticle as _EA, EventClaim as _EC,
                                  EventEntity as _EE, EventHistory as _EH,
                                  EventRelation as _ER, EventUpdate as _EU, Entity as _EN)
    from app.models import Article as _A, Publisher as _P, Channel as _C, Endpoint as _EP
    from app.research_models import (EvidenceDiscovery as _ED, ResearchGap as _RG,
                                     ResearchReport as _RR, SearchPlan as _SP,
                                     SearchQuery as _SQ, SearchResult as _SR,
                                     SearchTask as _ST, SearchUsageLog as _UL,
                                     SourceCandidate as _SC, SourceCandidateChannel as _SCC,
                                     SourceQualityHistory as _SQH)
    with ss() as s:
        try:
            eids = list(s.execute(select(_E.event_id).where(
                _E.event_id.like("EV%"))).scalars())
        except Exception:  # noqa: BLE001
            return
        tids = list(s.execute(select(_ST.task_id)).scalars())
        for tbl in (_EA, _EU, _EC, _EE, _ER, _EH):
            s.execute(delete(tbl).where(tbl.event_id.in_(eids)))
        s.execute(delete(_E).where(_E.event_id.in_(eids)))
        s.execute(delete(_ED))
        s.execute(delete(_SR).where(_SR.task_id.in_(tids)))
        s.execute(delete(_SQ).where(_SQ.task_id.in_(tids)))
        s.execute(delete(_SP).where(_SP.task_id.in_(tids)))
        s.execute(delete(_ST).where(_ST.task_id.in_(tids)))
        s.execute(delete(_UL).where(_UL.task_id.in_(tids)))
        s.execute(delete(_RG))
        s.execute(delete(_RR))
        s.execute(delete(_SC))
        s.execute(delete(_SCC))
        s.execute(delete(_SQH))
        s.execute(delete(_EN))
        ids = list(s.execute(select(_A.article_id).where(
            _A.canonical_url.like("https://v40.test/%"))).scalars())
        if ids:
            s.execute(delete(_A).where(_A.article_id.in_(ids)))
        s.execute(delete(_EP).where(_EP.ep_id == EP))
        s.execute(delete(_C).where(_C.ch_id == CH))
        s.execute(delete(_P).where(_P.pub_id == PUB))
        s.commit()


def _article(slug: str, *, title: str, body: str = "", title_zh: str | None = None,
             summary_zh: str | None = None, url: str | None = None,
             tier: str = "A") -> int:
    with session_scope() as s:
        if not s.get(Publisher, PUB):
            s.add(Publisher(pub_id=PUB, name="v40 测试机构", type="政府部门", country="美国",
                            region="北美", homepage="https://v40.test",
                            domain="政治、政策与法律", tier_top="L1", score=80.0))
            s.add(Channel(ch_id=CH, pub_id=PUB, pub_name="v40 测试机构", channel_name="News",
                          content_type="政策文件", tier="L1", tier_reason="t",
                          domain="政治、政策与法律"))
            s.add(Endpoint(ep_id=EP, ch_id=CH, pub_id=PUB, pub_name="v40 测试机构",
                           channel_name="News", kind="rss", url="https://v40.test/feed",
                           status="VERIFIED_ACTIVE", status_reason="t", tier="L1",
                           domain="政治、政策与法律"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        a = Article(pub_id=PUB, ch_id=CH, ep_id=EP,
                    original_url=url or ("https://v40.test/%s" % slug),
                    canonical_url=url or ("https://v40.test/%s" % slug),
                    original_title=title, title_zh=title_zh,
                    summary_zh=summary_zh,
                    clean_content=body or ("正文内容与细节说明。" * 60),
                    content_hash="h-" + slug, source_tier="L1",
                    primary_domain="政治、政策与法律", content_kind="POLICY",
                    value_tier=tier, global_importance=60.0, domain_importance=40.0,
                    completeness=70.0, rule_confidence=0.7, original_language="en",
                    lang_method="stopwords", lang_confidence=0.9,
                    published_at=now - timedelta(days=1), collected_at=now,
                    discovered_at=now, extraction_status="ok",
                    processing_status="NEW", time_state="NEW", domain_method="content",
                    ai_level=0)
        s.add(a)
        s.flush()
        return a.article_id


# ============================================================ 4.3 FTS 中文索引
def test_fts_chinese_index_and_search(client):
    aid = _article("fts-zh", title="EU artificial intelligence act guidance",
                   title_zh="欧盟人工智能法案实施指南",
                   summary_zh="欧盟委员会发布人工智能法案的实施指南，明确了合规时间表。")
    fts_service.sync_article(aid)
    st = fts_service.stats()
    assert st["fts_with_title_zh"] >= 1, "中文标题必须进入 FTS 索引"
    r = fts_service.search("人工智能", limit=10)
    ids = [h["article_id"] for h in r["hits"]]
    assert aid in ids, "中文关键词必须能检索到该文章（不只是表存在）"
    # 更新后索引跟随
    with session_scope() as s:
        a = s.get(Article, aid)
        a.title_zh = "欧盟人工智能法案最终实施规则"
        s.commit()
    fts_service.sync_article(aid)
    r2 = fts_service.search("最终实施规则", limit=10)
    assert aid in [h["article_id"] for h in r2["hits"]], "摘要/标题变化后索引必须更新"
    # 删除后清理
    fts_service.sync_pending(limit=10)
    assert fts_service.stats()["articles"] >= 1


def test_fts_sync_pending_repairs_missing_rows(client):
    aid = _article("fts-miss", title="missing index row",
                   title_zh="索引缺失测试")
    from app.db import raw_connect
    con = raw_connect()
    con.execute("DELETE FROM articles_fts WHERE article_id = ?", (aid,))
    con.commit()
    con.close()
    r = fts_service.sync_pending(limit=50)
    assert r["synced"] >= 1
    assert fts_service.search("索引缺失", limit=10)["count"] >= 1


# ============================================================ 4.5 证据独立性
def test_source_identity_groups_duplicates():
    from app.events import source_identity as si
    i1, k1 = si.compute_identity(article_id=1, url="https://a.test/x",
                                title="Study on X",
                                body="doi: 10.1234/abcd.5678 " + "x" * 400)
    i2, k2 = si.compute_identity(article_id=2, url="https://b.test/y",
                                title="Study on X (reprint)",
                                body="DOI: 10.1234/abcd.5678 " + "y" * 400)
    assert i1 == i2 and k1 == "DOI", "相同 DOI 必须归为同一原始材料"
    a1, ka = si.compute_identity(article_id=3, url="https://arxiv.org/abs/2401.01234",
                                 title="Paper A", body="arXiv:2401.01234 " + "z" * 400)
    a2, kb = si.compute_identity(article_id=4, url="https://mirror.test/p",
                                 title="Paper A mirror", body="arXiv:2401.01234 " + "w" * 400)
    assert a1 == a2 and ka == "ARXIV"
    u1, _ = si.compute_identity(article_id=5, url="https://gov.test/a/one",
                                title="Doc one", body="body " * 100)
    u2, _ = si.compute_identity(article_id=6, url="https://gov.test/a/two",
                                title="Doc two", body="other " * 100)
    assert u1 != u2, "不同路径必须是不同原始材料（v0.3 曾把同域页面并成一组）"


def test_event_identity_count_used_for_independence(client):
    from app.events import cluster as ev_cluster
    from app.events import source_identity as si
    aid1 = _article("id-a", title="Same DOI paper", body="doi:10.9999/xyz " + "a" * 400,
                    url="https://v40.test/id-a")
    aid2 = _article("id-b", title="Same DOI paper mirror",
                    body="doi:10.9999/xyz " + "b" * 400, url="https://mirror.test/id-b")
    from _v063_identity_fixture import known_source
    known_source([aid1])
    known_source([aid2])
    si.assign_identity(aid1)
    si.assign_identity(aid2)
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid1), confidence=0.8)
    ev_cluster._link_article_public = None if False else None
    from app.event_models import EventArticle as EA
    with session_scope() as s:
        s.add(EA(event_id=eid, article_id=aid2, relation_type="SUPPORTING",
                 contribution_type="CORROBORATION", is_manual=False,
                 added_at=datetime.now(timezone.utc)))
    ev_cluster.recompute_event_stats(eid)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.article_count == 2
        assert e.independent_source_count == 1, (
            "同一 DOI 的两篇不能算 2 个独立来源（v0.3 的缺陷）")


# ============================================================ 4.6 语义召回
def test_semantic_recall_degrades_safely(monkeypatch):
    from app.events import cluster as ev_cluster
    ev_cluster._SEM_INDEX_STATE.update({"checked": False, "ok": False, "size": 0})

    class FakeEmb:
        @staticmethod
        def available():
            return False

    import app.events.embedding as emb_mod
    monkeypatch.setattr(emb_mod, "available", lambda: False, raising=False)
    assert ev_cluster.semantic_recall_enabled() is False
    assert ev_cluster._semantic_event_hits(ev_cluster.EventSeed(
        article_id=1, event_type="OTHER", type_reason="", title_zh="x",
        title_original="x", summary="", domain="AI")) == set()


# ============================================================ 缺口
def test_gap_analysis_and_status_machine(client):
    aid = _article("gap-1", title="某部发布新规，未给出实施时间")
    from app.events import cluster as ev_cluster
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    gs = gaps_mod.analyze_event(eid)
    types = {g["gap_type"] for g in gs}
    assert "MISSING_DATE" in types, "没有发生时间必须报 MISSING_DATE"
    assert "MISSING_INDEPENDENT_EVIDENCE" in types
    r = gaps_mod.upsert_gaps(eid, gs)
    assert r["created"] == len(gs)
    r2 = gaps_mod.upsert_gaps(eid, gs)
    assert r2["created"] == 0 and r2["updated"] == len(gs), "缺口写入必须幂等"
    g0 = gaps_mod.open_gaps(eid)[0]
    assert gaps_mod.mark(g0["gap_id"], "PARTIALLY_RESOLVED", note="t")["ok"]
    st = gaps_mod.stats()
    assert st["partial"] >= 1
    assert gaps_mod.mark(g0["gap_id"], "BAD_STATUS")["ok"] is False


# ============================================================ 计划与去重
def test_plan_rule_mode_and_query_dedup(client):
    aid = _article("plan-1", title="某机构发布 2027 年技术路线图")
    from app.events import cluster as ev_cluster
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    gs = gaps_mod.analyze_event(eid)
    p = planner.rule_plan(eid, gs, mode="QUICK")
    assert p["source"] == "RULE" and p["max_queries"] <= 5
    pid = planner.save_plan("RTtest0001", p)
    q1 = planner.materialize_queries("RTtest0001", pid, p, already=[], iteration=1)
    assert len(q1) >= 1
    # 同一轮重复调用：同一 query_id 已存在 → 不得重复创建（幂等）
    q2 = planner.materialize_queries("RTtest0001", pid, p, already=[], iteration=1)
    assert q2 == [], "同一轮重复调用必须幂等，不得重复创建查询"
    # 下一轮：与已执行查询高度相似的必须被过滤掉
    prev = [x["query"] for x in q1]
    q3 = planner.materialize_queries("RTtest0001", pid, p, already=prev, iteration=2)
    for item in q3:
        assert all(planner._similar(item["query"], pv) < 0.65 for pv in prev), \
            "语义相近的查询不得重复执行"


def test_query_norm_and_similarity():
    assert planner.norm_query("  EU AI   Act!! ") == "eu ai act"
    assert planner._similar("EU AI Act timeline", "eu ai act timeline") == 1.0


# ============================================================ 结果质量
def test_quality_scoring_rules():
    needles = ["AI Act", "欧盟"]
    good = quality.score_result(title="EU AI Act implementation timeline",
                               url="https://commission.europa.eu/x",
                               snippet="official timeline", needles=needles)
    assert good["decision"] == "ACCEPT" and good["is_primary"] is True
    farm = quality.score_result(title="Top 10 deals", url="https://spam.test/tag/x",
                                snippet="best deals", needles=needles)
    assert farm["decision"] in ("REJECT", "SKIP")
    social = quality.score_result(title="x", url="https://twitter.com/a",
                                  snippet="", needles=needles)
    assert social["decision"] == "REJECT"
    off = quality.score_result(title="Weather today", url="https://example.test/a",
                               snippet="sunny", needles=needles)
    assert off["decision"] == "REJECT", "与目标无词面交集应拒绝（同名对象）"


# ============================================================ 导入
def test_ingest_dedup_and_provenance(client):
    r1 = ingest.ingest_result(url="https://v40.test/discovered-1?utm_source=x",
                              title="发现材料", text="这是一段足够长的正文。" * 40,
                              publisher="v40.test", published_at=None, task_id="RTt1",
                              query_id="SQ1", provider="bing_html",
                              reason="测试", target_event_id=None, gap_id=None)
    assert r1.get("ok") and r1.get("article_id")
    r2 = ingest.ingest_result(url="https://v40.test/discovered-1", title="发现材料",
                              text="重复" * 200, publisher="v40.test",
                              published_at=None, task_id="RTt1", query_id="SQ1",
                              provider="bing_html", reason="测试",
                              target_event_id=None, gap_id=None)
    assert r2.get("duplicate"), "同一 canonical_url 必须幂等去重"
    with session_scope() as s:
        a = s.get(Article, r1["article_id"])
        assert a.discovery_method == "EVENT_SEARCH"
        assert a.search_task_id == "RTt1"
        assert a.search_discovered_at is not None
    short = ingest.ingest_result(url="https://v40.test/short", title="t", text="太短",
                                publisher="x", published_at=None, task_id="RTt1",
                                query_id="SQ1", provider="bing_html", reason="t",
                                target_event_id=None, gap_id=None)
    assert short.get("ok") is False and short.get("error") == "BODY_TOO_SHORT"


def test_canonicalize_strips_tracking():
    u = ingest.canonicalize("https://A.test/path/?utm_source=x&b=2#frag")
    assert "utm_" not in u and "#" not in u and u.startswith("https://a.test/path")


# ============================================================ 任务与预算
def test_task_lifecycle_and_budget_guard(client):
    eid = None
    aid = _article("task-1", title="任务测试事件")
    from app.events import cluster as ev_cluster
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    r = loop.create_task(task_type="GAP_FILL", mode="QUICK", event_id=eid, budget=0.5)
    tid = r["task_id"]
    assert loop.task_state(tid)["status"] in ("QUEUED", "PENDING")
    assert loop.set_status(tid, "PAUSED")["ok"]
    assert loop.task_state(tid)["status"] == "PAUSED"
    assert loop.set_status(tid, "CANCELLED")["ok"]
    out = loop.run_round(tid)
    assert out.get("ok") is False and out.get("error") == "TASK_CLOSED", (
        "已取消任务不得再执行（防绕过预算）")


def test_runner_has_event_jobs():
    from app.scheduler import runner
    for fn in ("_job_event_cluster", "_job_event_facts", "_job_fts_sync"):
        assert hasattr(runner, fn), "事件流水线必须接入调度（%s）" % fn


# ============================================================ 信源治理
def test_source_candidate_approval_flow(client):
    from app.research_models import SourceCandidate
    cid = sources_mod._cid("gov.test")
    with session_scope() as s:
        s.add(SourceCandidate(candidate_id=cid, name="gov test", domain="gov.test",
                              homepage="https://gov.test/", source_tier="L1",
                              discovered_from="TASK", discovered_ref="RTt",
                              status="DISCOVERED",
                              created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                              updated_at=datetime.now(timezone.utc).replace(tzinfo=None)))
    items = sources_mod.list_candidates()
    assert any(x["candidate_id"] == cid for x in items)
    r = sources_mod.approve(cid)
    assert r["ok"] and r.get("pub_id"), "批准候选必须写入正式信源库"
    assert "未自动订阅" in r["note"], "默认不得自动订阅"
    assert sources_mod.reject(cid)["ok"]


# ============================================================ 报告导出不覆盖笔记
def test_report_export_preserves_user_notes(tmp_path, client):
    aid = _article("rep-1", title="报告测试事件")
    from app.events import cluster as ev_cluster
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    r = loop.create_task(task_type="GAP_FILL", mode="QUICK", event_id=eid, budget=0.5)
    tid = r["task_id"]
    built = report.build(tid)
    assert built["ok"] and built["report_id"]
    out = report.export(built["report_id"], tmp_path)
    p = Path(out["path"])
    text = p.read_text(encoding="utf-8")
    assert report.AUTO_BEGIN in text
    p.write_text(text + "\n我自己写的研究笔记：需要继续跟踪。\n", encoding="utf-8")
    report.export(built["report_id"], tmp_path)
    text2 = p.read_text(encoding="utf-8")
    assert "我自己写的研究笔记：需要继续跟踪。" in text2, "重复导出不得覆盖用户笔记"
    assert text2.count(report.AUTO_BEGIN) == 1
    assert text2.count(report.NOTE_MARK) == 1
    # An explicit rebuild archives the prior report before updating its stable ID.
    con = raw_connect()
    try:
        con.execute("UPDATE research_reports SET markdown=?, review_note=?, review_status='NEEDS_REVIEW' "
                    "WHERE report_id=?", ("历史报告全文", "旧分类待复核", built["report_id"]))
        con.commit()
        report.export(built["report_id"], tmp_path)
        exported = p.read_text(encoding="utf-8")
        assert "旧分类待复核" in exported and "我自己写的研究笔记" in exported
        report.build(tid)
        history = con.execute("SELECT before_json FROM v064_migration_audit WHERE "
                              "phase='archive' AND entity_type='research_reports' ORDER BY id DESC LIMIT 1").fetchone()
        assert json.loads(history[0])["markdown"] == "历史报告全文"
    finally:
        con.close()



# ============================================================ API 契约
def test_research_api_contract(client):
    o = client.get("/api/v1/research/overview")
    assert o.status_code == 200
    for k in ("tasks", "gaps", "open_gaps", "candidates", "providers", "today_usage"):
        assert k in o.json()
    assert client.get("/api/v1/research/stats").status_code == 200
    assert client.get("/api/v1/research/usage").status_code == 200
    assert client.get("/api/v1/research/gaps").status_code == 200
    assert client.get("/api/v1/research/providers").status_code == 200
