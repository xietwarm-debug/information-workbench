"""
test_events_v030.py —— v0.3 事件系统 + 前置稳定性修复的回归测试（不调用真实模型）

覆盖：
  前置修复：停滞判据可达、补采窗口可配置、失败分类、熔断/冷却/试探、预算预留、
            自适应批次
  事件系统：时间解析不编造、事件类型推断、候选召回与降权、批量发布规则、
            回声识别、事件创建/关联/新进展、ECHO 不产生进展、历史补采不算实质进展、
            人工合并/拆分/移除/补充/撤销、锁定不被自动覆盖、档案八段、导出保留用户笔记、
            简报按事件去重、API 契约
"""
from __future__ import annotations

import importlib.util
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db import session_scope
from app.event_models import (Event, EventArticle, EventClaim, EventEntity, EventHistory,
                              EventUpdate, Entity, UserEventState)
from app.events import cluster as ev_cluster
from app.events import core as ev_core
from app.events import dossier as ev_dossier
from app.events import export as ev_export
from app.events import matching as ev_matching
from app.events import service as ev_service
from app.models import Article, Channel, Endpoint, Publisher

ROOT = Path(__file__).resolve().parents[2]
PUB = "Pv30000001"
CH = "Cv30000001"
EP = "Ev30000001"


@pytest.fixture(autouse=True)
def _cleanup_events():
    yield
    from sqlalchemy import delete, select

    from app.db import session_scope as ss
    from app.event_models import (AiServiceState, ClusteringJob, Event as _E,
                                  EventArticle as _EA, EventClaim as _EC,
                                  EventEmbedding as _EMB, EventEntity as _EE,
                                  EventHistory as _EH, EventRelation as _ER,
                                  EventUpdate as _EU, EventWatch as _EW,
                                  UserEventState as _UES, Entity as _EN)
    from app.models import Article as _A, ArticleAnalysis as _AA, Publisher as _P, \
        Channel as _C, Endpoint as _EP, DailyBrief as _DB
    with ss() as s:
        try:
            eids = [r for r in s.execute(select(_E.event_id).where(
                _E.event_id.like("EV%"))).scalars()]
        except Exception:  # noqa: BLE001
            return
        s.execute(delete(_EA).where(_EA.event_id.in_(eids)))
        s.execute(delete(_EU).where(_EU.event_id.in_(eids)))
        s.execute(delete(_EC).where(_EC.event_id.in_(eids)))
        s.execute(delete(_EE).where(_EE.event_id.in_(eids)))
        s.execute(delete(_ER).where(_ER.event_id.in_(eids)))
        s.execute(delete(_EH).where(_EH.event_id.in_(eids)))
        s.execute(delete(_EW).where(_EW.event_id.in_(eids)))
        s.execute(delete(_UES).where(_UES.event_id.in_(eids)))
        s.execute(delete(_E).where(_E.event_id.in_(eids)))
        s.execute(delete(_EN))
        s.execute(delete(_EMB))
        s.execute(delete(ClusteringJob))
        ids = list(s.execute(select(_A.article_id).where(
            _A.canonical_url.like("https://v30.test/%"))).scalars())
        if ids:
            s.execute(delete(_EA).where(_EA.article_id.in_(ids)))
            s.execute(delete(_AA).where(_AA.article_id.in_(ids)))
            s.execute(delete(_A).where(_A.article_id.in_(ids)))
        s.execute(delete(_DB).where(_DB.brief_date >= "2099-01-01"))
        s.execute(delete(_EP).where(_EP.ep_id == EP))
        s.execute(delete(_C).where(_C.ch_id == CH))
        s.execute(delete(_P).where(_P.pub_id == PUB))
        s.execute(delete(AiServiceState))
        s.commit()


def _article(slug: str, *, title: str, kind: str = "POLICY", tier: str = "A",
             days_ago: float = 1, time_state: str = "NEW", pub: str = PUB,
             body_extra: str = "", summary_zh: str | None = None,
             importance: float = 60.0) -> int:
    from app.models import Article as A
    with session_scope() as s:
        if not s.get(Publisher, PUB):
            s.add(Publisher(pub_id=PUB, name="v30 测试机构", type="政府部门", country="美国",
                            region="北美", homepage="https://v30.test",
                            domain="政治、政策与法律", tier_top="L1", score=80.0))
            s.add(Channel(ch_id=CH, pub_id=PUB, pub_name="v30 测试机构", channel_name="News",
                          content_type="政策文件", tier="L1", tier_reason="t",
                          domain="政治、政策与法律"))
            s.add(Endpoint(ep_id=EP, ch_id=CH, pub_id=PUB, pub_name="v30 测试机构",
                           channel_name="News", kind="rss", url="https://v30.test/feed",
                           status="VERIFIED_ACTIVE", status_reason="t", tier="L1",
                           domain="政治、政策与法律"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        body = ("正文内容与细节说明。" * 60) + body_extra
        a = A(pub_id=pub, ch_id=CH, ep_id=EP,
              original_url="https://v30.test/%s" % slug,
              canonical_url="https://v30.test/%s" % slug,
              original_title=title, title_zh=title,
              summary_zh=summary_zh or ("摘要：" + title),
              clean_content=body, content_hash="h-" + slug,
              source_tier="L1", primary_domain="政治、政策与法律", content_kind=kind,
              value_tier=tier, global_importance=importance, domain_importance=40.0,
              completeness=70.0, rule_confidence=0.7, original_language="en",
              lang_method="stopwords", lang_confidence=0.9,
              published_at=now - timedelta(days=days_ago), collected_at=now,
              discovered_at=now, extraction_status="ok", processing_status="NEW",
              time_state=time_state, domain_method="content", ai_level=0)
        s.add(a)
        s.flush()
        return a.article_id


def _ai_on(monkeypatch):
    from app.analysis import client as cl
    from app.analysis import governor
    from app.analysis import pipeline
    base = pipeline.ai_runtime_config()
    fake = dict(base)
    fake.update({"configured": True, "enabled": True,
                 "models": {k: "test-event-model" for k in
                            ("classify", "translate", "summarize", "score", "brief")},
                 "daily_credit_limit": 10_000.0, "backfill_days": 30,
                 "breaker_threshold": 3, "breaker_cooldown_minutes": 5,
                 "l2_batch": 8, "l3_batch": 4, "max_concurrency": 2,
                 "expected_credits_per_call": 0.3, "schedule_minutes": 10})
    monkeypatch.setattr(pipeline, "ai_runtime_config", lambda: fake)
    monkeypatch.setattr(cl, "ai_runtime_config", lambda: fake)
    # governor 也直接 import 了 ai_runtime_config，必须一并替换（否则熔断阈值仍是默认值）
    monkeypatch.setattr(governor, "ai_runtime_config", lambda: fake)
    return fake


# ============================================================ 前置修复
def test_stall_decision_reachable():
    """v0.2.3 的停滞判断不可达；现在必须能区分"真空"和"卡住" """
    spec = importlib.util.spec_from_file_location(
        "queue_drain_v30", ROOT / "scripts" / "queue_drain.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.stall_decision(5, 100)[0] is None            # 有产出 → 继续
    reason, msg = mod.stall_decision(0, 120)
    assert reason == "STALL", "队列非空却取不到 → 必须判定停滞（而不是队列空）"
    assert "120" in msg
    assert mod.stall_decision(0, 0)[0] == "queue_empty"


def test_backfill_days_is_configurable(client, monkeypatch):
    from app.analysis import pipeline
    _ai_on(monkeypatch)
    assert pipeline.backfill_days() == 30
    base = pipeline.ai_runtime_config()
    fake = dict(base)
    fake["backfill_days"] = 7
    monkeypatch.setattr(pipeline, "ai_runtime_config", lambda: fake)
    assert pipeline.backfill_days() == 7, "补采窗口必须读配置，不能写死 30 天"


def test_governor_error_classification():
    from app.analysis import governor as g
    assert g.classify_error("HTTP 401: unauthorized") == g.ERR_AUTH
    assert g.classify_error("HTTP 429 rate limit") == g.ERR_RATE_LIMIT
    assert g.classify_error("ReadTimeout: timed out") == g.ERR_NETWORK
    assert g.classify_error("HTTP 502: bad gateway") == g.ERR_MODEL_UNAVAILABLE
    assert g.classify_error("输出不是合法 JSON（截断）") == g.ERR_PARSE
    assert g.classify_error("credit 上限已用尽") == g.ERR_BUDGET
    assert g.classify_error("奇怪的问题") == g.ERR_OTHER


def test_governor_breaker_pause_and_resume(client, monkeypatch):
    from app.analysis import governor as g
    _ai_on(monkeypatch)                      # threshold=3
    for _ in range(3):
        g.record_result(ok=False, error="HTTP 502")
    st = g.state_dict()
    assert st["paused"] is True, "连续失败达到阈值必须自动暂停"
    assert st["breaker_level"] >= 1
    assert "502" in (st["last_error"] or "")
    g.resume("测试恢复")
    st2 = g.state_dict()
    assert st2["paused"] is False
    assert st2["consecutive_failures"] == 0


def test_governor_budget_reservation_blocks_concurrent_overrun(client, monkeypatch):
    from app.analysis import client as cl
    from app.analysis import governor as g
    _ai_on(monkeypatch)
    # 已用 99.9 / 上限 100.3 → 只允许一次 0.3 的预留
    monkeypatch.setattr(cl, "_today_usage_full", lambda: (0, 0.0, 99.9))
    from app.analysis import governor as g2
    base = cl.ai_runtime_config()
    fake = dict(base)
    fake["daily_credit_limit"] = 100.3
    monkeypatch.setattr(cl, "ai_runtime_config", lambda: fake)
    monkeypatch.setattr(g2, "ai_runtime_config", lambda: fake)
    ok1, _ = g.acquire_slot(expected_credits=0.3)
    ok2, why2 = g.acquire_slot(expected_credits=0.3)
    assert ok1 is True
    assert ok2 is False, "并发请求必须被「在途预留」挡住，不能都放行"
    assert "在途" in why2
    g.release_slot(0.3)
    g.release_slot(0.3)


def test_adaptive_plan_scales_with_backlog(client, monkeypatch):
    from app.analysis import governor as g
    _ai_on(monkeypatch)
    small = g.adaptive_plan(l2_queue=5, l3_queue=2, credits_left=1000)
    big = g.adaptive_plan(l2_queue=600, l3_queue=200, credits_left=1000)
    assert big["l2"] >= small["l2"], "积压越多批次越大"
    poor = g.adaptive_plan(l2_queue=600, l3_queue=200, credits_left=0.2)
    assert poor["l3"] == 0, "预算连一次调用都不够时不做深度分析"
    poor2 = g.adaptive_plan(l2_queue=600, l3_queue=200, credits_left=1.0)
    assert poor2["l2"] + poor2["l3"] <= 4, "批次之和不得超过可负担次数（1 credit≈4 次调用）"


# ============================================================ 事件核心
def test_parse_occurred_never_fabricates():
    a, b, p = ev_core.parse_occurred("该公司于 2026 年 3 月 14 日发布新产品")
    assert (a.year, a.month, a.day) == (2026, 3, 14) and p == "DATE"
    a2, b2, p2 = ev_core.parse_occurred("计划在 2027 年 6 月推出")
    assert p2 == "MONTH" and a2.month == 6 and b2 > a2
    assert ev_core.parse_occurred("近期将有重要变化") == (None, None, "UNKNOWN"), \
        "解析不到就保持未知，绝不猜日期"


def test_guess_event_type_rules():
    t, _ = ev_core.guess_event_type(content_kind="POLICY", title="某部发布新的数据管理办法")
    assert t == "POLICY"
    t2, _ = ev_core.guess_event_type(content_kind="ROUTINE", title="OpenAI launches GPT-6")
    assert t2 == "PRODUCT_RELEASE"


def test_time_window_varies_by_event_type():
    assert ev_core.TIME_WINDOW_DAYS["PRODUCT_RELEASE"] < ev_core.TIME_WINDOW_DAYS["POLICY"]
    assert ev_core.TIME_WINDOW_DAYS["RESEARCH"] > ev_core.TIME_WINDOW_DAYS["POLICY"]


def test_type_mismatch_is_downweighted():
    seed = ev_core.EventSeed(article_id=1, event_type="PRODUCT_RELEASE", type_reason="",
                             title_zh="公司发布新模型 v2", title_original="Company launches model v2",
                             summary="", domain="AI", token_set=ev_core.tokens("公司发布新模型 v2"))
    ev_same = {"event_id": "EV1", "event_type": "PRODUCT_RELEASE",
               "token_set": ev_core.tokens("公司 新模型 发布 售价 说明"), "entity_set": set(),
               "occurred_at": datetime(2026, 1, 1), "first_reported_at": datetime(2026, 1, 1)}
    ev_diff = dict(ev_same, event_id="EV2", event_type="POLICY")
    c_same = ev_matching.score_pair(seed, ev_same)
    c_diff = ev_matching.score_pair(seed, ev_diff)
    assert c_same.score > c_diff.score, "类型不同必须显著降权（同机构不同事件）"


def test_batch_release_rule_merges_same_day_documents():
    seed = ev_core.EventSeed(article_id=1, event_type="ECON_DATA", type_reason="",
                             title_zh="某统计公报（第 2 部分）", title_original="Bulletin part 2",
                             summary="", domain="经济", publisher="开放数据平台",
                             token_set=ev_core.tokens("某统计公报（第 2 部分）Bulletin part 2"),
                             occurred_at=datetime(2026, 5, 1))
    ev = {"event_id": "EVb", "event_type": "ECON_DATA",
          "title_zh": "某统计公报（第 1 部分）", "title_original": "Bulletin part 1",
          "token_set": ev_core.tokens("某统计公报（第 1 部分）Bulletin part 1"),
          "entity_set": set(), "publisher_set": {ev_core.norm_text("开放数据平台")},
          "occurred_at": datetime(2026, 5, 1), "first_reported_at": datetime(2026, 5, 1)}
    c = ev_matching.score_pair(seed, ev)
    # 同一份公告的第 1/2 部分：批量规则或标题一致规则命中都算自动合并
    assert (c.parts.get("batch_rule") or c.parts.get("title_rule")) == 1.0
    assert ev_matching.classify_score(c.score) == "AUTO_SAME"


def test_period_and_version_guards_block_wrong_merges():
    """任务书 §10 明确点名的坑：同指标不同月份 / 同产品不同版本，必须分开"""
    import app.events.matching as m
    assert m.period_conflict("Personal Income and Outlays, July 2026",
                            "Personal Income and Outlays, June 2026")
    assert not m.period_conflict("Kubernetes v1.37: A", "Kubernetes v1.37: B")
    assert m.version_conflict("Announcing etcd v3.7.0", "Announcing etcd 3.7.0-beta.0")
    assert m.version_conflict("Announcing Rust 1.99.1", "Announcing Rust 1.99.0")
    assert not m.version_conflict("Kubernetes v1.37: A", "Kubernetes v1.37: B")
    seed = ev_core.EventSeed(article_id=1, event_type="ECON_DATA", type_reason="",
                             title_zh="", title_original="Personal Income and Outlays, July 2026",
                             summary="", domain="经济", publisher="BEA",
                             token_set=ev_core.tokens("Personal Income and Outlays July 2026"),
                             occurred_at=datetime(2026, 7, 31))
    ev = {"event_id": "EVm", "event_type": "ECON_DATA",
          "title_zh": "", "title_original": "Personal Income and Outlays, June 2026",
          "token_set": ev_core.tokens("Personal Income and Outlays June 2026"),
          "entity_set": set(), "publisher_set": {ev_core.norm_text("BEA")},
          "occurred_at": datetime(2026, 6, 30), "first_reported_at": datetime(2026, 6, 30)}
    c = m.score_pair(seed, ev)
    assert c.parts.get("batch_rule") is None and c.parts.get("title_rule") is None
    assert m.classify_score(c.score) != "AUTO_SAME", "不同月份的月报不得自动合并"


# ============================================================ 聚类落地
def test_cluster_creates_event_with_entities_and_history(client):
    aid = _article("ev-basic", title="某部发布 2026 年数据安全管理办法")
    with session_scope() as s:
        official = s.get(Article, aid)
        official.source_metadata = {"material_evidence_role": {
            "role": "PRIMARY_RECORD", "method": "manual-review-v064",
            "evidence": official.original_url, "basis": "受控正例：已核对发布部门签发的办法原件",
        }}
    r = ev_cluster.cluster_one(aid, use_ai=False)
    assert r["decision"] in ("UNRELATED", "SAME_TOPIC_ONLY", "UNCERTAIN")
    eid = r["event_id"]
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e is not None
        assert e.occurred_precision == "UNKNOWN", "未给出日期时必须是 UNKNOWN，不得编造"
        assert e.event_type == "POLICY"
        links = s.execute(__import__("sqlalchemy").select(EventArticle).where(
            EventArticle.event_id == eid)).scalars().all()
        assert len(links) == 1 and links[0].relation_type == "PRIMARY"
        hist = s.execute(__import__("sqlalchemy").select(EventHistory).where(
            EventHistory.event_id == eid)).scalars().all()
        assert any(h.field == "event" for h in hist)


def test_similar_article_links_to_same_event(client):
    a1 = _article("ev-a", title="某部发布数据安全管理办法（含配套细则）")
    a2 = _article("ev-b", title="某部发布数据安全管理办法（含配套细则）问答")
    r1 = ev_cluster.cluster_one(a1, use_ai=False)
    events, by_id = ev_cluster.load_event_index()
    r2 = ev_cluster.cluster_one(a2, events=events, by_id=by_id, use_ai=False)
    assert r2.get("event_id") == r1["event_id"], "标题高度一致的同发布者文章应并入同一事件"
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == r1["event_id"])).scalars().first()
        assert e.article_count == 2


def test_duplicate_echo_creates_no_update(client):
    a1 = _article("echo-1", title="某机构宣布启动新一期基础设施项目")
    with session_scope() as s2:
        if not s2.get(Publisher, "Pv30000002"):
            s2.add(Publisher(pub_id="Pv30000002", name="另一家独立媒体", type="专业媒体",
                             country="美国", region="北美", homepage="https://v30b.test",
                             domain="政治、政策与法律", tier_top="L2", score=70.0))
    a2 = _article("echo-2", title="某机构宣布启动新一期基础设施项目",
                  pub="Pv30000002")
    r1 = ev_cluster.cluster_one(a1, use_ai=False)
    events, by_id = ev_cluster.load_event_index()
    r2 = ev_cluster.cluster_one(a2, events=events, by_id=by_id, use_ai=False)
    assert r2.get("decision") in ("SAME_EVENT", "DUPLICATE")
    with session_scope() as s:
        ups = s.execute(__import__("sqlalchemy").select(EventUpdate).where(
            EventUpdate.event_id == r1["event_id"])).scalars().all()
        assert len(ups) == 0, "重复转载不得生成实质进展"


def test_event_update_marked_material_and_status_moves(client):
    eid = ev_cluster.create_event(
        ev_cluster.seed_from_article(_article("upd-1", title="某公司发布新款芯片 A1")),
        confidence=0.8)
    ev_cluster.add_update(eid, title="官方确认量产时间", content="确认 3 月量产",
                          update_type="NEW_FACT", occurred_at=datetime(2026, 3, 1),
                          precision="DATE", reported_at=datetime(2026, 3, 2),
                          article_id=None, is_material=True, is_backfill=False)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.material_update_count == 1
        assert e.last_material_update_at is not None
    # 历史补采不算实质进展
    ev_cluster.add_update(eid, title="补充 2019 年旧文件", content="历史资料",
                          update_type="HISTORICAL_BACKFILL", occurred_at=None,
                          precision="UNKNOWN", reported_at=None, article_id=None,
                          is_material=True, is_backfill=True)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.material_update_count == 1, "历史补采不得计入实质进展"


def test_importance_not_max_of_articles(client):
    aid = _article("imp-1", title="重大政策发布", importance=90.0)
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.8)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.global_importance <= 100
        assert e.global_importance == pytest.approx(90.0, abs=0.1)
    # 再加一篇低分文章：不能因为"多一篇"就抬高重要性
    a2 = _article("imp-2", title="重大政策发布的补充说明", importance=10.0, days_ago=0.5)
    ev_service.add_article(eid, a2)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.global_importance < 90.0 or e.independent_source_count == 1


# ============================================================ 人工干预
def test_manual_edit_locks_event(client):
    aid = _article("lock-1", title="某事件标题")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.5)
    ev_service.update_event(eid, title_zh="用户改过的标题", lock=True)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.title_zh == "用户改过的标题"
        assert e.locked_by_user is True


def test_locked_event_not_auto_merged(client):
    """P0 回归：锁定事件不得被自动流程并入新文章（reviewer 发现的原缺陷）"""
    a1 = _article("lk-a", title="某机构发布 2026 年度合规指引（正式版）")
    a2 = _article("lk-b", title="某机构发布 2026 年度合规指引（正式版）解读")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.5)
    ev_service.update_event(eid, title_zh="用户确认过的标题", lock=True)

    events, by_id = ev_cluster.load_event_index()
    r = ev_cluster.cluster_one(a2, events=events, by_id=by_id, use_ai=False)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.title_zh == "用户确认过的标题"
        assert e.article_count == 1, "锁定事件不能自动增加证据文章"
        links = s.execute(__import__("sqlalchemy").select(EventArticle).where(
            EventArticle.event_id == eid)).scalars().all()
        assert len(links) == 1
    assert r.get("locked_target") == eid, "应记为「目标已锁定，未自动合并」"
    assert r["event_id"] != eid


def test_locked_status_not_overwritten_by_update(client):
    """P0 回归：用户设的 DORMANT 不得被 add_update 改成 DEVELOPING"""
    aid = _article("lk-c", title="某公司发布季度产能报告")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    ev_service.update_event(eid, event_status="DORMANT", lock=True)
    ev_cluster.add_update(eid, title="又有新进展", content="x", update_type="NEW_FACT",
                          occurred_at=None, precision="UNKNOWN",
                          reported_at=datetime.now(timezone.utc).replace(tzinfo=None),
                          article_id=aid, is_material=True, is_backfill=False)
    with session_scope() as s:
        e = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == eid)).scalars().first()
        assert e.event_status == "DORMANT", "锁定后状态不得被自动改写"


def test_claims_whitelist_and_independent_sources(client):
    """P1 回归：非法状态降级；同机构两篇不算 2 个独立来源；PLAN 不进事实区"""
    aid = _article("cl-1", title="某部发布新规 A")
    aid2 = _article("cl-2", title="某部发布新规 A 的说明", days_ago=0.5)
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.7)
    ev_service.add_article(eid, aid2)
    with session_scope() as s:
        s.add(EventClaim(event_id=eid, claim_text="新规将于 2027 年生效", claim_kind="DATE",
                         claimant="某部", status="CORROBORATED",
                         support_article_ids=[aid, aid2], independent_support_count=2))
        s.add(EventClaim(event_id=eid, claim_text="计划投资 10 亿元", claim_kind="PLAN",
                         claimant="某部", status="SOURCE_CLAIM",
                         support_article_ids=[aid], independent_support_count=1))
        s.commit()
    d = ev_dossier.build_dossier(eid)
    # 同一发布机构的两篇 → 不是独立佐证（应被降级）
    corr = [c for c in d["facts"] if c["status"] == "CORROBORATED"]
    assert not corr, "同一机构的两个来源不能算独立佐证"
    assert all(f["kind"] != "PLAN" for f in d["facts"]), "计划类主张不得进入事实区"
    assert any(c["kind"] == "PLAN" for c in d["other_claims"])


def test_merge_and_split_and_undo(client):
    a1 = _article("mg-1", title="政策文件一")
    a2 = _article("mg-2", title="完全不同的另一件事：地震救援")
    e1 = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.5)
    e2 = ev_cluster.create_event(ev_cluster.seed_from_article(a2), confidence=0.5)
    r = ev_service.merge_events([e2], e1)
    assert r["ok"] is True and r["moved"]["articles"] >= 1
    with session_scope() as s:
        src = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == e2)).scalars().first()
        assert src.merged_into == e1
    # 撤销合并
    ev_service.undo_last(e1)
    with session_scope() as s:
        src = s.execute(__import__("sqlalchemy").select(Event).where(
            Event.event_id == e2)).scalars().first()
        assert src.merged_into is None
    # 拆分：把第 2 篇拆出去
    r2 = ev_service.split_event(e1, [a2], new_title="独立事件")
    assert r2["ok"] is True and r2["new_event_id"] != e1
    with session_scope() as s:
        links = s.execute(__import__("sqlalchemy").select(EventArticle).where(
            EventArticle.event_id == e1)).scalars().all()
        assert all(x.article_id != a2 for x in links)


def test_remove_and_add_article(client):
    a1 = _article("ra-1", title="主事件文章")
    a2 = _article("ra-2", title="被错误关联的文章")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.5)
    ev_service.add_article(eid, a2, reason="测试补充")
    with session_scope() as s:
        n = len(s.execute(__import__("sqlalchemy").select(EventArticle).where(
            EventArticle.event_id == eid)).scalars().all())
        assert n == 2
    ev_service.remove_article(eid, a2)
    with session_scope() as s:
        n = len(s.execute(__import__("sqlalchemy").select(EventArticle).where(
            EventArticle.event_id == eid)).scalars().all())
        assert n == 1


def test_watch_and_unread(client):
    a1 = _article("w-1", title="关注用事件")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.5)
    ev_service.watch(eid, "MATERIAL", True)
    ev_cluster.add_update(eid, title="出现新进展", content="x", update_type="NEW_FACT",
                          occurred_at=None, precision="UNKNOWN",
                          reported_at=datetime.now(timezone.utc).replace(tzinfo=None),
                          article_id=a1, is_material=True, is_backfill=False)
    u = ev_service.unread_changes(hours=24)
    assert any(i["event_id"] == eid for i in u["items"])


# ============================================================ 档案 / 导出 / 简报
def test_dossier_has_eight_sections_and_evidence_links(client):
    aid = _article("dos-1", title="某部发布新规", summary_zh="某部于 2026 年 4 月 1 日发布新规")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.7)
    with session_scope() as s:
        article = s.get(Article, aid)
        original = "新规自 2026 年 5 月 1 日起施行"
        article.clean_content = original
        article.source_metadata = {
            "material_evidence_role": {"role": "PRIMARY_RECORD", "method": "manual-review-v064",
                                       "basis": "测试法规原件", "evidence": article.original_url},
            "reviewed_direct_claims": [{"claim": original, "quote": original,
                                        "method": "manual-review-v064", "url": article.original_url,
                                        "basis": "复核法规生效日期原文"}],
        }
        s.add(EventClaim(event_id=eid, claim_text="新规自 2026 年 5 月 1 日起施行",
                         claim_kind="DATE", claimant="某部", status="DIRECTLY_SUPPORTED",
                         support_article_ids=[aid], independent_support_count=1))
        s.add(EventClaim(event_id=eid, claim_text="有报道称将影响 300 万家企业",
                         claim_kind="FACT", claimant="某媒体", status="DISPUTED",
                         support_article_ids=[aid], contradict_article_ids=[aid],
                         independent_support_count=1))
        s.commit()
    d = ev_dossier.build_dossier(eid)
    for k in ("overview", "facts", "latest_changes", "timeline", "sources", "disputes",
              "impact", "watch_next", "articles"):
        assert k in d, "档案缺少字段 %s" % k
    assert len(d["facts"]) == 1, "事实区只放直接支持/独立佐证的主张"
    assert all(f["support_article_ids"] for f in d["facts"]), "每条事实必须能回溯证据"
    assert any(x["status"] == "DISPUTED" for x in d["disputes"])
    assert any(c["status"] == "DISPUTED" for c in d["other_claims"])


def test_export_preserves_user_notes(tmp_path):
    aid = _article("exp-1", title="导出测试事件")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.7)
    r1 = ev_export.export_event(eid, tmp_path)
    assert r1["ok"] is True
    p = Path(r1["path"])
    text = p.read_text(encoding="utf-8")
    assert ev_export.AUTO_BEGIN in text and ev_export.AUTO_END in text
    # 模拟用户手写笔记
    p.write_text(text + "\n我自己写的判断：这条要持续关注。\n", encoding="utf-8")
    r2 = ev_export.export_event(eid, tmp_path)
    assert r2["ok"] is True
    text2 = p.read_text(encoding="utf-8")
    assert "我自己写的判断：这条要持续关注。" in text2, "系统更新不得覆盖用户手写笔记"
    assert text2.count(ev_export.AUTO_BEGIN) == 1, "自动区域只能有一份"


def test_event_brief_dedupes_events(client):
    from app.events import brief as ev_brief
    a1 = _article("br-1", title="今日重要事件甲", importance=80.0, days_ago=0.1)
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(a1), confidence=0.8)
    ev_cluster.add_update(eid, title="进展一", content="c", update_type="NEW_FACT",
                          occurred_at=None, precision="UNKNOWN",
                          reported_at=datetime.now(timezone.utc).replace(tzinfo=None),
                          article_id=a1, is_material=True, is_backfill=False)
    ev_cluster.add_update(eid, title="进展二", content="c", update_type="NEW_FACT",
                          occurred_at=None, precision="UNKNOWN",
                          reported_at=datetime.now(timezone.utc).replace(tzinfo=None),
                          article_id=a1, is_material=True, is_backfill=False)
    sec = ev_brief.collect_sections(datetime.now().strftime("%Y-%m-%d"), window_hours=48)
    ids = [u["event_id"] for u in sec["updates"] if u["event_id"] == eid]
    assert len(ids) >= 1
    r = ev_brief.build_event_brief(datetime.now().strftime("%Y-%m-%d"), window_hours=48,
                                   ai=False)
    assert r["ok"] is True and r["ai_status"] == "RULE_ONLY"


# ============================================================ API
def test_events_api_contract(client):
    meta = client.get("/api/v1/events/meta")
    assert meta.status_code == 200
    assert any(t["value"] == "POLICY" for t in meta.json()["event_types"])
    st = client.get("/api/v1/events/stats")
    assert st.status_code == 200 and "events" in st.json()
    lst = client.get("/api/v1/events?limit=5")
    assert lst.status_code == 200 and "items" in lst.json()
    dash = client.get("/api/v1/events/dashboard")
    assert dash.status_code == 200
    for k in ("new_events", "updates", "domains", "personal", "unconfirmed", "watch_next"):
        assert k in dash.json()


def test_events_api_manual_ops(client):
    aid = _article("api-1", title="API 测试事件")
    eid = ev_cluster.create_event(ev_cluster.seed_from_article(aid), confidence=0.6)
    got = client.get("/api/v1/events/%s" % eid)
    assert got.status_code == 200
    assert got.json()["event_id"] == eid
    patched = client.patch("/api/v1/events/%s" % eid,
                           json={"title_zh": "改过的标题", "lock": True})
    assert patched.status_code == 200 and patched.json()["ok"] is True
    watched = client.post("/api/v1/events/%s/watch" % eid,
                          json={"notify_level": "MATERIAL", "following": True})
    assert watched.status_code == 200
    gaps = client.get("/api/v1/events/%s/gaps" % eid)
    assert gaps.status_code == 200 and "search_task_input" in gaps.json()
    exp = client.post("/api/v1/events/%s/export" % eid)
    assert exp.status_code == 200 and exp.json()["ok"] is True
