"""
test_v042_evidence_gaps_dates.py —— v0.4.2 / v0.5 事实、证据、缺口、同源独立性与时间语义综合实库测试

覆盖（全部使用真实 SQLite 库，零跳过）：
  1. §7.1 引文核验 (`quote_verifier` + `pipeline`)：
       - 原文逐字匹配及精确 `(char_start, char_end)` 偏移回溯
       - Unicode NFKC / 全角 / 弯引号 / 跨行空白规范化回溯
       - 跨语言翻译锚定 (`TRANSLATION`) vs 篡改数字拦截 (`UNVERIFIED`)
       - 同语言改写 (`PARAPHRASE`) vs 幻觉引文拒绝 (`UNVERIFIED`)
       - 空引文绝不截取 `text[:400]` 冒充 `snippet`
       - 单篇多条核实主张生成独立的多行 `EvidenceDiscovery`
  2. §7.2 缺口按唯一 `gap_id` 精确更新：
       - 同一事件下 2 个同为 `MISSING_METRIC` 的缺口，解决 `gap_1` 后 `gap_2` 仍保持 `OPEN`
       - `still_missing` 非空时强制封顶 `PARTIALLY_RESOLVED`
       - 未核实引文不得改动缺口状态
  3. §7.3 统一 `final_evidence_class` 与 >30 天历史材料一致性：
       - 发布早于 30 天的文章：`evidence_class` 与 `final_evidence_class` 同为 `HISTORICAL_EVIDENCE`，
         `pipeline.stats()` 一致，不解决当前缺口、不写当日实质进展
  4. §7.4 同源材料识别与事件四维计数：
       - 同一 DOI 跨双域名 & 跨站通稿/通讯社电头转载 (`REPRINT:<sha1>`)：`is_independent=False`、
         `DUPLICATE_EVIDENCE`、`EventClaim.independent_support_count == 1`、
         四维计数 `(article_count=2, primary_material_count=1, independent_source_count=1)`
       - 真正独立第二信源核实佐证后升格 `CORROBORATED` 且 `verified_evidence_count == 2`
  5. §7.5–§7.7 检查点透传、L2/Judge 预算结算、重试幂等、部分失败留痕
  6. §7.8 多级发布时间提取 (`date_extractor`)、`UNKNOWN_DATE` 语义、24h/简报/首页过滤、导出笔记与目录兜底
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.db import session_scope
from app.event_models import (Event, EventArticle, EventClaim, EventEntity, EventHistory,
                              EventRelation, EventUpdate, EventWatch, UserEventState)
from app.events import brief as ev_brief
from app.events import cluster as ev_cluster
from app.events import dossier as ev_dossier
from app.events import export as ev_export
from app.events import service as ev_service
from app.events import source_identity as si
from app.internal.schema import create_all
from app.models import Article, Channel, DailyBrief, Endpoint, Publisher, Topic, TopicMatch
from app.research import budget as budget_mod
from app.research import date_extractor, gaps as gaps_mod, ingest, pipeline, quote_verifier
from app.research import tasks as tasks_mod
from app.research_models import (BudgetLedger, EvidenceDiscovery, ResearchGap, SearchResult,
                                 SearchTask)

create_all()

PUB_A = "Pv42A00001"
PUB_B = "Pv42B00002"


@pytest.fixture(autouse=True)
def _cleanup_v042():
    yield
    with session_scope() as s:
        eids = list(s.execute(select(Event.event_id).where(Event.event_id.like("EV42%"))).scalars())
        eids += list(s.execute(select(Event.event_id).where(Event.title_original.like("v042:%"))).scalars())
        eids = list(set(eids))
        if eids:
            for tbl in (EventArticle, EventUpdate, EventClaim, EventEntity,
                        EventRelation, EventHistory, EventWatch, UserEventState):
                s.execute(delete(tbl).where(tbl.event_id.in_(eids)))
            s.execute(delete(ResearchGap).where(ResearchGap.event_id.in_(eids)))
            s.execute(delete(EvidenceDiscovery).where(EvidenceDiscovery.event_id.in_(eids)))
            s.execute(delete(Event).where(Event.event_id.in_(eids)))

        tids = list(s.execute(select(SearchTask.task_id).where(SearchTask.task_id.like("RT42%"))).scalars())
        if tids:
            s.execute(delete(EvidenceDiscovery).where(EvidenceDiscovery.task_id.in_(tids)))
            s.execute(delete(SearchResult).where(SearchResult.task_id.in_(tids)))
            s.execute(delete(BudgetLedger).where(BudgetLedger.task_id.in_(tids)))
            s.execute(delete(SearchTask).where(SearchTask.task_id.in_(tids)))

        aids = list(s.execute(select(Article.article_id).where(
            Article.original_url.like("https://%.v42test.org/%")
        )).scalars())
        if aids:
            s.execute(delete(TopicMatch).where(TopicMatch.article_id.in_(aids)))
            s.execute(delete(EvidenceDiscovery).where(EvidenceDiscovery.article_id.in_(aids)))
            s.execute(delete(EventArticle).where(EventArticle.article_id.in_(aids)))
            s.execute(delete(Article).where(Article.article_id.in_(aids)))

        s.execute(delete(Topic).where(Topic.name.like("v042-topic-%")))
        s.execute(delete(DailyBrief).where(DailyBrief.brief_date.in_(("2026-11-28", "2098-05-20"))))
        s.execute(delete(Publisher).where(Publisher.pub_id.in_((PUB_A, PUB_B))))
        s.commit()


def _make_event(suffix: str, *, occurred_days_ago: int | None = 2,
                importance: float = 75.0) -> str:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    eid = f"EV42_{suffix}"[:24]
    occ = None if occurred_days_ago is None else (now - timedelta(days=occurred_days_ago))
    with session_scope() as s:
        s.add(Event(
            event_id=eid,
            title_zh=f"v042 测试事件 {suffix}",
            title_original=f"v042:{suffix}",
            summary="用于验证引文核验、缺口与四维计数的真实事件",
            event_type="POLICY",
            event_status="DEVELOPING",
            primary_domain="信息技术与人工智能",
            significance_level="A",
            global_importance=importance,
            confidence=0.8,
            occurred_at=occ,
            occurred_precision=("DAY" if occ else "UNKNOWN"),
            first_reported_at=occ,
            first_discovered_at=now,
            last_updated_at=now,
            last_material_update_at=None,
            created_at=now,
            updated_at=now,
        ))
    return eid


def _make_task(suffix: str, *, event_id: str | None = None, budget: float = 5.0) -> str:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    tid = f"RT42_{suffix}"[:32]
    with session_scope() as s:
        s.add(SearchTask(
            task_id=tid,
            task_type="GAP_FILL",
            mode="STANDARD",
            target_event_id=event_id,
            status="RUNNING",
            budget_limit=budget,
            actual_cost=0.0,
            created_at=now,
            started_at=now,
        ))
    return tid


class _FakeRouter:
    def __init__(self, pages: dict[str, dict]):
        self._pages = pages

    def fetch_page(self, url: str) -> dict:
        p = self._pages[url]
        return {
            "ok": True,
            "url": url,
            "final_url": p.get("final_url", url),
            "status": 200,
            "text": p["text"],
            "html": p.get("html", ""),
            "last_modified": p.get("last_modified"),
            "chars": len(p["text"]),
            "error": None,
        }


# ======================================================================
# 1. §7.1 引文核验单元测试 + Pipeline 实库联动
# ======================================================================
def test_quote_verifier_verbatim_unicode_translation_paraphrase_and_hallucination():
    article = (
        "Introductory context about semiconductor policy in Europe.\n\n"
        "On November 28, 2026, the European Commission approved a “€4.2 billion” "
        "subsidy package — covering 18 fabless startups across 7 member states.\n\n"
        "Separately, quarterly foundry utilization rose by 14.6% year-over-year to reach 89.2%."
    )

    # 1) 精确子串 + 字符偏移严格吻合
    q_exact = "quarterly foundry utilization rose by 14.6% year-over-year to reach 89.2%."
    r1 = quote_verifier.verify_quote(q_exact, "晶圆代工产能利用率同比增长14.6%至89.2%", article)
    assert r1["quote_verified"] is True
    assert r1["quote_match_kind"] == "VERBATIM"
    assert article[r1["char_start"]:r1["char_end"]] == r1["snippet"] == q_exact

    # 2) NFKC / 弯引号转直引号 / 破折号 / 多重空白折叠 -> 仍精确映射回原文区间
    q_norm = 'the European Commission   approved a "€4.2 billion"\nsubsidy package - covering 18 fabless startups'
    r2 = quote_verifier.verify_quote(q_norm, "欧盟委员会批准42亿欧元补贴，覆盖18家无晶圆厂初创企业", article)
    assert r2["quote_verified"] is True
    assert r2["quote_match_kind"] == "VERBATIM"
    assert article[r2["char_start"]:r2["char_end"]] == r2["snippet"]
    assert "“€4.2 billion”" in r2["snippet"]
    assert "— covering 18 fabless startups" in r2["snippet"]

    # 3) 跨语言翻译核验：中文引文/主张锚定英文原句并验证数字换算（42亿 <-> 4.2 billion，18，7）
    r3 = quote_verifier.verify_quote(
        "欧盟委员会于2026年11月28日批准了42亿欧元补贴方案，覆盖7个成员国的18家企业",
        "欧盟批准42亿欧元芯片补贴覆盖18家企业",
        article,
        article_lang="en",
    )
    assert r3["quote_verified"] is True
    assert r3["quote_match_kind"] == "TRANSLATION"
    assert r3["snippet"] == article[r3["char_start"]:r3["char_end"]]
    assert "European Commission approved" in r3["snippet"] and "4.2 billion" in r3["snippet"]

    # 4) 跨语言但篡改了关键数字（把 42亿 编成 95亿）-> 必须拒绝核验
    r3_bad = quote_verifier.verify_quote(
        "欧盟委员会于2026年11月28日批准了95亿欧元补贴方案",
        "欧盟批准95亿欧元补贴",
        article,
        article_lang="en",
    )
    assert r3_bad["quote_verified"] is False
    assert r3_bad["quote_match_kind"] == "UNVERIFIED"
    assert r3_bad["snippet"] is None and r3_bad["char_start"] is None

    # 5) 同语言改写（PARAPHRASE，非逐字引文）-> quote_verified=False, snippet=None
    r4 = quote_verifier.verify_quote(
        "European Commission approved semiconductor aid for 18 startups in member states",
        "EU approved startup subsidy",
        article,
    )
    assert r4["quote_verified"] is False
    assert r4["quote_match_kind"] == "PARAPHRASE"
    assert r4["snippet"] is None

    # 6) 幻觉引文 -> UNVERIFIED
    r5 = quote_verifier.verify_quote(
        "The Ministry of Finance imposed an immediate 35% export tariff on gallium wafers.",
        "财政部征收35%出口关税",
        article,
    )
    assert r5["quote_verified"] is False
    assert r5["quote_match_kind"] == "UNVERIFIED"
    assert r5["snippet"] is None

    # 7) 空引文 -> 绝不截取 article[:400]！
    r6 = quote_verifier.verify_quote("", "欧盟出台补贴政策", article)
    assert r6["quote_verified"] is False
    assert r6["quote_match_kind"] == "UNVERIFIED"
    assert r6["snippet"] is None
    assert r6["raw_quote"] is None


def test_pipeline_multiple_verified_claims_and_empty_or_hallucinated_quote_guards(monkeypatch):
    eid = _make_event("multi_claims", occurred_days_ago=1)
    tid = _make_task("multi_claims", event_id=eid)
    monkeypatch.setattr(pipeline, "_run_l2", lambda aid, task_id=None: {"ok": True, "credits": 0.0, "note": "skip"})

    url1 = "https://official.v42test.org/2026/11/28/release-1"
    body1 = (
        "Official announcement from the National Energy Regulator on grid storage expansion. "
        "Grid-scale battery installations reached 64.8 GWh in Q3 2026 across regional operators. "
        "Meanwhile, average ancillary service settlement tariffs declined by 19.4% to $41.5 per MWh "
        "following mandatory automated bidding rules."
    )
    url2 = "https://blog.v42test.org/2026/11/28/hallucinated"
    body2 = (
        "Commentary discussing general trends in renewable electricity markets and transmission "
        "planning over the next decade without any new official regulatory figures or decisions. " * 3
    )
    url3 = "https://note.v42test.org/2026/11/28/empty-quote"
    body3 = (
        "General background overview of regional power grid interconnections and historical "
        "dispatch procedures compiled from public textbooks and industry primers. " * 3
    )
    router = _FakeRouter({
        url1: {"text": body1, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T08:00:00Z"></head><body><p>{body1}</p></body></html>'},
        url2: {"text": body2, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T09:00:00Z"></head><body><p>{body2}</p></body></html>'},
        url3: {"text": body3, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T10:00:00Z"></head><body><p>{body3}</p></body></html>'},
    })

    # A: 两条已核实主张 -> 必须产生 2 条独立 EvidenceDiscovery 行，各自绑定不同 claim_id 与精确偏移
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [
            {"text": "2026年Q3电网侧储能装机达64.8 GWh",
             "quote": "Grid-scale battery installations reached 64.8 GWh in Q3 2026 across regional operators."},
            {"text": "辅助服务结算均价下降19.4%至41.5美元/MWh",
             "quote": "average ancillary service settlement tariffs declined by 19.4% to $41.5 per MWh"},
        ],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "两项关键指标均有原文逐字支撑", "confidence": 0.9, "credits": 0.1,
    })
    res1 = pipeline.process_hit(
        task_id=tid, event_id=eid,
        result={"result_id": "SR42_1", "url": url1, "title": "Grid Storage Q3", "query_id": "SQ1"},
        router=router,
    )
    assert res1["ok"] is True
    assert res1["final_evidence_class"] == "NEW_FACT_EVIDENCE"
    assert len(res1["evidence_ids"]) == 2

    with session_scope() as s:
        eds = list(s.execute(select(EvidenceDiscovery).where(
            EvidenceDiscovery.article_id == res1["article_id"]
        ).order_by(EvidenceDiscovery.id)).scalars().all())
        assert len(eds) == 2
        assert eds[0].claim_id != eds[1].claim_id
        for ed in eds:
            assert ed.quote_verified is True
            assert ed.quote_match_kind == "VERBATIM"
            assert ed.final_evidence_class == "NEW_FACT_EVIDENCE"
            assert body1[ed.char_start:ed.char_end] == ed.snippet

    # B: 幻觉引文 -> 降级为 INSUFFICIENT_EVIDENCE，snippet=None，raw_quote 保留，不生成已证实主张
    raw_fake_quote = "The regulator mandated a $120 billion nuclear bailout starting December 1."
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": False, "is_independent": True,
        "new_facts": [{"text": "监管机构强制要求1200亿美元补贴", "quote": raw_fake_quote}],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "hallucinated", "confidence": 0.85, "credits": 0.1,
    })
    res2 = pipeline.process_hit(
        task_id=tid, event_id=eid,
        result={"result_id": "SR42_2", "url": url2, "title": "Commentary", "query_id": "SQ1"},
        router=router,
    )
    assert res2["final_evidence_class"] == "INSUFFICIENT_EVIDENCE"
    assert res2["effective"] is False
    with session_scope() as s:
        ed2 = s.execute(select(EvidenceDiscovery).where(
            EvidenceDiscovery.article_id == res2["article_id"]
        )).scalars().first()
        assert ed2 is not None
        assert ed2.quote_verified is False
        assert ed2.quote_match_kind == "UNVERIFIED"
        assert ed2.snippet is None
        assert ed2.raw_quote == raw_fake_quote
        assert ed2.final_evidence_class == "INSUFFICIENT_EVIDENCE"
        claims_all = list(s.execute(select(EventClaim).where(EventClaim.event_id == eid)).scalars().all())
        assert all("1200亿" not in c.claim_text for c in claims_all)

    # C: 空引文 -> snippet 必须为 None（绝不等于 body3[:400]）
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "INDEPENDENT_CORROBORATION", "final_evidence_class": "INDEPENDENT_CORROBORATION",
        "is_primary_source": False, "is_independent": True,
        "new_facts": [{"text": "无引文的泛泛陈述", "quote": ""}],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "no quote", "confidence": 0.7, "credits": 0.1,
    })
    res3 = pipeline.process_hit(
        task_id=tid, event_id=eid,
        result={"result_id": "SR42_3", "url": url3, "title": "Empty Quote", "query_id": "SQ1"},
        router=router,
    )
    assert res3["final_evidence_class"] == "INSUFFICIENT_EVIDENCE"
    with session_scope() as s:
        ed3 = s.execute(select(EvidenceDiscovery).where(
            EvidenceDiscovery.article_id == res3["article_id"]
        )).scalars().first()
        assert ed3.snippet is None
        assert ed3.quote_verified is False


# ======================================================================
# 2. §7.2 信息缺口严格按 gap_id 解决 & still_missing 封顶 PARTIALLY_RESOLVED
# ======================================================================
def test_gap_resolution_by_exact_gap_id_still_missing_cap_and_unverified_guard():
    eid = _make_event("gaps_exact", occurred_days_ago=2)
    g1_id = "GP42_metric_capex_01"
    g2_id = "GP42_metric_yield_02"
    gaps_mod.upsert_gaps(eid, [
        {"gap_id": g1_id, "gap_type": "MISSING_METRIC",
         "description": "缺少2026年资本开支具体金额", "why_matters": "评估投资规模", "priority": 1},
        {"gap_id": g2_id, "gap_type": "MISSING_METRIC",
         "description": "缺少2nm晶圆良率实测百分比", "why_matters": "评估量产可行性", "priority": 1},
    ])
    open_list = gaps_mod.open_gaps(eid)
    assert {g["gap_id"] for g in open_list} == {g1_id, g2_id}

    # 1) 未核实引文 -> 0 个缺口状态变化
    j_unver = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": False,
        "resolved_gaps": [{"gap_id": g1_id, "resolution": "RESOLVED", "basis": "unverified"}],
        "still_missing": [],
    }
    ug0 = pipeline._update_gaps(eid, j_unver, 99901, open_list)
    assert ug0["updated"] == 0

    # 2) 按 gap_type 字符串尝试批量解决 -> 必须拒绝（绝不批量误标同类型缺口！）
    j_type_str = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": True,
        "resolved_gaps": ["MISSING_METRIC"],
        "still_missing": [],
    }
    ug_type = pipeline._update_gaps(eid, j_type_str, 99901, open_list)
    assert ug_type["updated"] == 0

    # 3) 命中 g1_id，但 still_missing 非空 -> 即使 AI 返回 RESOLVED 也必须封顶 PARTIALLY_RESOLVED，且 g2_id 仍为 OPEN
    j_partial = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": True,
        "_verified_facts": [{"text": "总资本开支为85亿美元", "verified_snippet": "total capex of $8.5 billion"}],
        "resolved_gaps": [{
            "gap_id": g1_id,
            "resolution": "RESOLVED",
            "basis": "披露总资本开支85亿美元",
            "quote": "total capex of $8.5 billion",
        }],
        "still_missing": ["各季度分期拨付明细尚未披露"],
    }
    ug1 = pipeline._update_gaps(eid, j_partial, 99902, open_list)
    assert ug1["partially_resolved"] == 1 and ug1["resolved"] == 0

    with session_scope() as s:
        r_g1 = s.execute(select(ResearchGap).where(ResearchGap.gap_id == g1_id)).scalars().first()
        r_g2 = s.execute(select(ResearchGap).where(ResearchGap.gap_id == g2_id)).scalars().first()
        assert r_g1.status == "PARTIALLY_RESOLVED"
        assert r_g2.status == "OPEN", "同为 MISSING_METRIC 的第二个缺口必须保持 OPEN"
        detail = json.loads(r_g1.resolution_detail)
        assert detail["article_id"] == 99902
        assert detail["basis"] == "披露总资本开支85亿美元"
        assert "8.5 billion" in detail["quote"]
        assert r_g1.status_reason

    # 4) 后续新证据补齐剩余信息（still_missing 为空）-> g1_id 升为 RESOLVED，g2_id 依然保持 OPEN
    open_list_2 = gaps_mod.open_gaps(eid)
    j_full = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": True,
        "_verified_facts": [{"text": "Q1至Q4分期拨付明细公布", "verified_snippet": "Q1-Q4 disbursement schedule"}],
        "resolved_gaps": [{"gap_id": g1_id, "resolution": "RESOLVED", "basis": "分期明细已完整公布"}],
        "still_missing": [],
    }
    ug2 = pipeline._update_gaps(eid, j_full, 99903, open_list_2)
    assert ug2["resolved"] == 1
    with session_scope() as s:
        assert s.execute(select(ResearchGap.status).where(ResearchGap.gap_id == g1_id)).scalar_one() == "RESOLVED"
        assert s.execute(select(ResearchGap.status).where(ResearchGap.gap_id == g2_id)).scalar_one() == "OPEN"


# ======================================================================
# 3. §7.3 >30 天历史材料一致性与 stats() 聚合
# ======================================================================
def test_historical_evidence_over_30_days_unified_across_tables(monkeypatch):
    eid = _make_event("hist_30d", occurred_days_ago=5)
    tid = _make_task("hist_30d", event_id=eid)
    gid = "GP42_hist_gap_01"
    gaps_mod.upsert_gaps(eid, [{
        "gap_id": gid, "gap_type": "MISSING_DETAIL",
        "description": "缺少实施细则条款", "why_matters": "核实合规边界", "priority": 1,
    }])
    open_g = gaps_mod.open_gaps(eid)

    old_dt = (datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=45)).strftime("%Y-%m-%d")
    url = "https://archive.v42test.org/policy-background"
    body = (
        f"Published on {old_dt}. Under Article 14 of the Regulatory Framework, operators must "
        "retain audit logs for 36 months and submit bi-annual compliance attestations. "
        "The archive contains the original implementation rules and their publication history."
    )
    router = _FakeRouter({
        url: {"text": body, "html": f'<html><head><meta name="pubdate" content="{old_dt}"></head><body><p>{body}</p></body></html>'}
    })
    monkeypatch.setattr(pipeline, "_run_l2", lambda aid, task_id=None: {"ok": True, "credits": 0.0})
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [{
            "text": "第14条规定运营商须保留审计日志36个月",
            "quote": "operators must retain audit logs for 36 months and submit bi-annual compliance attestations.",
        }],
        "quote": None,
        "resolved_gaps": [{"gap_id": gid, "resolution": "RESOLVED", "basis": "第14条"}],
        "contradicts": [], "still_missing": [], "correction": None,
        "reason": "历史条文补充", "confidence": 0.88, "credits": 0.05,
    })

    before_stats = pipeline.stats()
    out = pipeline.process_hit(
        task_id=tid, event_id=eid,
        result={"result_id": "SR42_hist", "url": url, "title": "Archive Policy", "query_id": "SQh"},
        router=router, open_gaps=open_g,
    )
    assert out["evidence_class"] == "HISTORICAL_EVIDENCE"
    assert out["final_evidence_class"] == "HISTORICAL_EVIDENCE"
    assert out["effective"] is False

    after_stats = pipeline.stats()
    assert after_stats["historical"] == before_stats["historical"] + 1
    assert after_stats["effective"] == before_stats["effective"]

    with session_scope() as s:
        ed = s.execute(select(EvidenceDiscovery).where(
            EvidenceDiscovery.article_id == out["article_id"]
        )).scalars().first()
        ea = s.execute(select(EventArticle).where(
            EventArticle.event_id == eid, EventArticle.article_id == out["article_id"]
        )).scalars().first()
        gap_row = s.execute(select(ResearchGap).where(ResearchGap.gap_id == gid)).scalars().first()
        upd_cnt = len(s.execute(select(EventUpdate).where(EventUpdate.event_id == eid)).scalars().all())
        assert ed.evidence_class == "HISTORICAL_EVIDENCE"
        assert ed.final_evidence_class == "HISTORICAL_EVIDENCE"
        assert ea.contribution_type == "HISTORICAL_EVIDENCE"
        assert gap_row.status == "OPEN", "超过 30 天的历史证据不得把当前缺口标为已解决"
        assert upd_cnt == 0, "历史证据不得生成当日实质进展"


# ======================================================================
# 4. §7.4 同源独立性（同 DOI + 跨域名电头通稿 REPRINT）与事件四维计数
# ======================================================================
def test_source_independence_same_doi_and_syndicated_reprint_and_4d_counts(monkeypatch, approve_material):
    monkeypatch.setattr(pipeline, "_run_l2", lambda aid, task_id=None: {"ok": True, "credits": 0.0})
    # This positive scenario has verified publishers; domains/AI labels alone
    # are no longer independent identity evidence.
    from _v063_identity_fixture import known_source
    original_ingest = ingest.ingest_result
    def governed_ingest(**kwargs):
        result = original_ingest(**kwargs)
        if result.get("ok"):
            known_source([result["article_id"]])
            # Classify actual original research, not the wire reprints or index.
            with session_scope() as s:
                article = s.get(Article, result["article_id"])
                if 'independent-lab.v42test.org' in article.original_url or 'journal-a.v42test.org' in article.original_url:
                    approve_material(article, "Reviewed original research", role="ORIGINAL_RESEARCH")
                    if 'independent-lab.v42test.org' in article.original_url:
                        approve_material(article, "Direct independent measurement in controlled fixture",
                                         claim="QuantumBridge 800G硅光模块功耗降低42%至3.1 pJ/bit",
                                         quote="reduced power draw by 42% at 3.1 pJ/bit under continuous 72-hour thermal stress testing.")
        return result
    monkeypatch.setattr(ingest, "ingest_result", governed_ingest)

    # ---- 场景 A：跨任意两家非美通社域名转载同一篇通讯社/新闻稿（带不同电头前缀）
    press_core = (
        "QuantumBridge Photonics Inc. today announced that its 800G silicon photonics transceiver "
        "achieved a record 3.1 picojoules per bit energy efficiency in hyperscale data center "
        "interconnect trials, cutting optical module power draw by 42% compared with legacy solutions."
    )
    wire_a = "SAN JOSE, Calif., Nov 28 (Reuters) - " + press_core
    wire_b = "【本报讯】" + press_core  # 另一站点加中文栏头但正文一致

    id_a, kind_a = si.compute_identity(
        article_id=1, url="https://techportal-one.v42test.org/articles/quantumbridge-800g",
        title="QuantumBridge Announces 800G Transceiver", body=wire_a,
    )
    id_b, kind_b = si.compute_identity(
        article_id=2, url="https://datacenter-watch.v42test.org/news/2026-reprint-99",
        title="Breaking: 800G Silicon Photonics Cuts Power 42% | DC Watch", body=wire_b,
    )
    assert id_a == id_b and id_a.startswith("REPRINT:"), (id_a, id_b, kind_a, kind_b)

    eid_rep = _make_event("reprint_4d", occurred_days_ago=1)
    tid_rep = _make_task("reprint_4d", event_id=eid_rep)
    u_rep1 = "https://techportal-one.v42test.org/2026/11/28/qb-1"
    u_rep2 = "https://datacenter-watch.v42test.org/2026/11/28/qb-2"
    u_ind3 = "https://independent-lab.v42test.org/2026/11/28/qb-benchmark"
    ind_body = (
        "Independent optical lab OpticalBench Consortium verified in its own testbed on November 28, 2026 "
        "that QuantumBridge's 800G silicon photonics module reduced power draw by 42% at 3.1 pJ/bit "
        "under continuous 72-hour thermal stress testing."
    )
    router = _FakeRouter({
        u_rep1: {"text": wire_a, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T06:00:00Z"></head><body><p>{wire_a}</p></body></html>'},
        u_rep2: {"text": wire_b, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T07:00:00Z"></head><body><p>{wire_b}</p></body></html>'},
        u_ind3: {"text": ind_body, "html": f'<html><head><meta property="article:published_time" content="2026-11-28T11:00:00Z"></head><body><p>{ind_body}</p></body></html>'},
    })

    # 第 1 篇：入库并建立主张
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": False, "is_independent": True,
        "new_facts": [{
            "text": "QuantumBridge 800G硅光模块功耗降低42%至3.1 pJ/bit",
            "quote": "cutting optical module power draw by 42% compared with legacy solutions.",
        }],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "首发报道", "confidence": 0.85, "credits": 0.05,
    })
    r_p1 = pipeline.process_hit(
        task_id=tid_rep, event_id=eid_rep,
        result={"result_id": "SR42_rep1", "url": u_rep1, "title": "QB 1", "query_id": "SQ1"},
        router=router,
    )
    assert r_p1["final_evidence_class"] == "NEW_FACT_EVIDENCE"

    # 第 2 篇：跨域名同通稿转载（即使 AI 误判为 INDEPENDENT_CORROBORATION，也必须被同源检查拦截为 DUPLICATE_EVIDENCE！）
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "INDEPENDENT_CORROBORATION", "final_evidence_class": "INDEPENDENT_CORROBORATION",
        "is_primary_source": False, "is_independent": True,
        "new_facts": [{
            "text": "QuantumBridge 800G硅光模块功耗降低42%至3.1 pJ/bit",
            "quote": "cutting optical module power draw by 42% compared with legacy solutions.",
        }],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "另一站点报道", "confidence": 0.85, "credits": 0.05,
    })
    r_p2 = pipeline.process_hit(
        task_id=tid_rep, event_id=eid_rep,
        result={"result_id": "SR42_rep2", "url": u_rep2, "title": "QB 2 reprint", "query_id": "SQ1"},
        router=router,
    )
    assert r_p2["final_evidence_class"] == "DUPLICATE_EVIDENCE"
    assert r_p2["effective"] is False

    dos_after_reprint = ev_dossier.get_dossier(eid_rep)
    assert dos_after_reprint["article_count"] == 2
    assert dos_after_reprint["primary_material_count"] == 0
    assert dos_after_reprint["independent_source_count"] == 1
    assert dos_after_reprint["deduped_material_count"] == 1
    assert dos_after_reprint["verified_evidence_count"] == 0  # Both wire copies lack a reviewed direct claim.
    with session_scope() as s:
        ed_dup = s.execute(select(EvidenceDiscovery).where(
            EvidenceDiscovery.article_id == r_p2["article_id"]
        )).scalars().first()
        cl_row = s.execute(select(EventClaim).where(EventClaim.event_id == eid_rep)).scalars().first()
        assert ed_dup.is_independent is False
        assert ed_dup.final_evidence_class == "DUPLICATE_EVIDENCE"
        assert cl_row.independent_support_count == 1
        assert cl_row.status != "CORROBORATED", "同源通稿转载绝不能把主张升格为 CORROBORATED"

    # 两个机构提供了材料，仅实验室的测量经过针对该具体主张的复核。
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "INDEPENDENT_CORROBORATION", "final_evidence_class": "INDEPENDENT_CORROBORATION",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [{
            "text": "QuantumBridge 800G硅光模块功耗降低42%至3.1 pJ/bit",
            "quote": "reduced power draw by 42% at 3.1 pJ/bit under continuous 72-hour thermal stress testing.",
        }],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "独立实验室实测印证", "confidence": 0.92, "credits": 0.05,
    })
    r_p3 = pipeline.process_hit(
        task_id=tid_rep, event_id=eid_rep,
        result={"result_id": "SR42_ind3", "url": u_ind3, "title": "Independent Lab", "query_id": "SQ1"},
        router=router,
    )
    assert r_p3["final_evidence_class"] == "INDEPENDENT_CORROBORATION"
    dos_after_ind = ev_dossier.get_dossier(eid_rep)
    assert dos_after_ind["article_count"] == 3
    assert dos_after_ind["primary_material_count"] == 1
    assert dos_after_ind["independent_source_count"] == 2
    assert dos_after_ind["deduped_material_count"] == 2
    assert dos_after_ind["verified_evidence_count"] == 1
    fact = next(f for f in dos_after_ind["facts"] if f["status"] == "DIRECTLY_SUPPORTED")
    assert fact["independent_support_count"] == 1
    assert fact["support_article_ids"] == [r_p3["article_id"]]
    with session_scope() as s:
        candidates = s.get(EventClaim, fact["claim_id"]).support_article_ids
        assert set(candidates) == {r_p1["article_id"], r_p2["article_id"], r_p3["article_id"]}
    from app.events.export import render_markdown
    from app.research.report import build as build_report
    confirmed = render_markdown(dos_after_ind).split("## 已确认事实\n")[1].split("\n## ")[0]
    assert f"[[#证据 {r_p3['article_id']}]]" in confirmed
    assert f"[[#证据 {r_p1['article_id']}]]" not in confirmed
    assert f"[[#证据 {r_p2['article_id']}]]" not in confirmed
    assert any(f["text"] == fact["text"] and f["evidence"] == fact["support_article_ids"]
               for f in build_report(tid_rep)["sections"]["6_confirmed_facts"])

    # ---- 场景 B：相同 DOI 跨两个不同域名镜像 -> 四维计数 (2, 1, 1)
    eid_doi = _make_event("same_doi_4d", occurred_days_ago=1)
    tid_doi = _make_task("same_doi_4d", event_id=eid_doi)
    u_doi1 = "https://journal-a.v42test.org/2026/11/28/paper"
    u_doi2 = "https://pubmed-mirror.v42test.org/2026/11/28/record"
    doi_txt1 = (
        "DOI: 10.1038/s41586-026-99881-2. Randomized trial of 1,240 patients showed "
        "a 38.5% reduction in 90-day hospital readmission with the biomarker protocol. "
        "The investigators describe their methods and participant selection in the original paper."
    )
    doi_txt2 = (
        "Indexed abstract (doi:10.1038/s41586-026-99881-2). Trial of 1,240 patients demonstrated "
        "a 38.5% reduction in 90-day hospital readmission under the biomarker protocol. "
        "This record indexes the same trial and links to the journal version of record."
    )
    router_doi = _FakeRouter({
        u_doi1: {"text": doi_txt1, "html": f'<html><head><meta name="citation_publication_date" content="2026/11/28"></head><body>{doi_txt1}</body></html>'},
        u_doi2: {"text": doi_txt2, "html": f'<html><head><meta name="citation_publication_date" content="2026/11/28"></head><body>{doi_txt2}</body></html>'},
    })
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [{"text": "1240名患者随机试验90天再入院率下降38.5%",
                       "quote": "38.5% reduction in 90-day hospital readmission"}],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "DOI 原文", "confidence": 0.9, "credits": 0.05,
    })
    pipeline.process_hit(
        task_id=tid_doi, event_id=eid_doi,
        result={"result_id": "SR42_doi1", "url": u_doi1, "title": "Paper 1", "query_id": "SQd"},
        router=router_doi,
    )
    r_doi2 = pipeline.process_hit(
        task_id=tid_doi, event_id=eid_doi,
        result={"result_id": "SR42_doi2", "url": u_doi2, "title": "Paper Mirror", "query_id": "SQd"},
        router=router_doi,
    )
    assert r_doi2["final_evidence_class"] == "DUPLICATE_EVIDENCE"
    cards = ev_service.list_events(q="same_doi_4d")["items"]
    assert len(cards) == 1
    assert cards[0]["article_count"] == 2
    assert cards[0]["primary_material_count"] == 1
    assert cards[0]["independent_source_count"] == 1


# ======================================================================
# 5. §7.5–§7.7 检查点、预算结算、重试幂等、部分失败留痕
# ======================================================================
def test_checkpoints_budget_idempotency_and_partial_failure(monkeypatch, approve_material):
    eid = _make_event("ops_idem", occurred_days_ago=1)
    tid = _make_task("ops_idem", event_id=eid, budget=4.0)

    # 1) L2 调用预算预留与结算
    import app.analysis.pipeline as an_pipe
    monkeypatch.setattr(an_pipe, "analyze_article", lambda aid, level=2: {
        "ok": True, "credits": 0.18, "title_zh": "L2标题",
    })
    # Keep both attempts inside the production 72-hour timeline window.
    pub_dt = (datetime.now(timezone.utc) - timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    day = pub_dt.date().isoformat()
    url = f"https://gov.v42test.org/{pub_dt:%Y/%m/%d}/notice"
    body = (
        f"The Ministry of Industry issued Notice No. 42 on {day} establishing "
        "mandatory safety testing benchmarks for autonomous logistics vehicles nationwide. " * 2
    )
    router = _FakeRouter({url: {"text": body, "html": f"<html><body><time datetime='{day}'>{body}</time></body></html>"}})
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [{"text": "工信部门发布第42号通知建立自动驾驶物流车强制安全测试基准",
                       "quote": "establishing mandatory safety testing benchmarks for autonomous logistics vehicles nationwide."}],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "官方通知", "confidence": 0.9, "credits": 0.12,
    })
    out = pipeline.process_hit(
        task_id=tid, event_id=eid,
        result={"result_id": "SR42_ops1", "url": url, "title": "Notice 42", "query_id": "SQo"},
        router=router,
    )
    assert out["ok"] is True
    b_sum = budget_mod.summarise(tid)
    assert b_sum["by_kind"]["AI"]["actual"] == pytest.approx(0.18, abs=1e-4)

    # 2) EventUpdate 与 EventClaim 重试幂等
    aid = out["article_id"]
    j_idem = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": True,
        "is_primary_source": True,
        "confidence": 0.9,
        "new_facts": [{
            "text": "工信部门发布第42号通知建立自动驾驶物流车强制安全测试基准",
            "quote": "establishing mandatory safety testing benchmarks for autonomous logistics vehicles nationwide.",
            "quote_verified": True,
        }],
    }
    pipeline._link_claims(eid, j_idem, aid, "NEW_FACT_EVIDENCE")
    assert not pipeline._write_timeline(eid, aid, j_idem, pub_dt, "NEW_FACT_EVIDENCE")["written"]
    with session_scope() as s:
        fact = j_idem["new_facts"][0]
        approve_material(s.get(Article, aid), "Reviewed the issuing department's notice",
                         role="PRIMARY_STATEMENT", claim=fact["text"], quote=fact["quote"])
    assert pipeline._write_timeline(eid, aid, j_idem, pub_dt, "NEW_FACT_EVIDENCE")["written"]
    tl_retry = pipeline._write_timeline(eid, aid, j_idem, pub_dt, "NEW_FACT_EVIDENCE")
    assert tl_retry.get("already") is True and tl_retry.get("written") is False
    with session_scope() as s:
        upds = list(s.execute(select(EventUpdate).where(EventUpdate.event_id == eid)).scalars().all())
        claims = list(s.execute(select(EventClaim).where(EventClaim.event_id == eid)).scalars().all())
        assert len(upds) == 1
        assert len(claims) == 1
        assert claims[0].support_article_ids == [aid]

    # 3) Judge 抛出带 credits 的 AiCallError 时准确结算实际已消耗费用
    from app.analysis.client import AiCallError
    import app.analysis.client as cl_mod

    class _CreditedErr(AiCallError):
        def __init__(self):
            super().__init__("upstream gateway timeout after billing")
            self.credits = 0.09

    tid_err = _make_task("judge_err", event_id=eid, budget=3.0)
    monkeypatch.undo()
    monkeypatch.setattr(cl_mod, "chat_json", lambda *a, **kw: (_ for _ in ()).throw(_CreditedErr()))
    j_err = pipeline.judge(
        event_summary={"title": "t"}, article_title="a", article_text="x" * 300,
        existing_claims=[], open_gaps=[], published_at=day,
        is_primary_domain=True, task_id=tid_err,
    )
    assert j_err["ok"] is False and j_err["credits"] == pytest.approx(0.09, abs=1e-5)
    assert budget_mod.summarise(tid_err)["spent"] == pytest.approx(0.09, abs=1e-5)

    # 4) 任务暂停后 checkpoint 必须原样抛出 TaskStopped（不得被吞掉）
    tasks_mod.pause(tid, reason="测试暂停")
    with pytest.raises(tasks_mod.TaskStopped):
        pipeline.process_hit(
            task_id=tid, event_id=eid,
            result={"result_id": "SR42_paused", "url": "https://gov.v42test.org/other", "title": "x"},
            router=router,
        )

    # 5) 关键证据写入异常时记录 partial_failure + failed_steps，结果标为 PARTIAL_ERROR 而非 DONE
    tid_pf = _make_task("partial_fail", event_id=eid, budget=3.0)
    url_pf = f"https://gov.v42test.org/{pub_dt:%Y/%m/%d}/pf-doc"
    with session_scope() as s:
        s.add(SearchResult(
            result_id="SR42_pf", query_id="SQpf", task_id=tid_pf,
            title="PF Doc", url=url_pf, canonical_url=url_pf,
            decision="ACCEPT", extraction_status="DISCOVERED",
        ))
    router_pf = _FakeRouter({url_pf: {"text": body, "html": f"<html><body><time datetime='{day}'>{body}</time></body></html>"}})
    monkeypatch.setattr(pipeline, "judge", lambda **kw: {
        "ok": True, "relation": "SAME_EVENT",
        "evidence_class": "NEW_FACT_EVIDENCE", "final_evidence_class": "NEW_FACT_EVIDENCE",
        "is_primary_source": True, "is_independent": True,
        "new_facts": [{"text": "强制安全测试基准",
                       "quote": "establishing mandatory safety testing benchmarks for autonomous logistics vehicles nationwide."}],
        "quote": None, "resolved_gaps": [], "contradicts": [], "still_missing": [],
        "correction": None, "reason": "ok", "confidence": 0.8, "credits": 0.05,
    })
    monkeypatch.setattr(pipeline, "_write_evidence_rows", lambda **kw: (_ for _ in ()).throw(RuntimeError("simulated db error")))
    res_pf = pipeline.process_hit(
        task_id=tid_pf, event_id=eid,
        result={"result_id": "SR42_pf", "url": url_pf, "title": "PF Doc", "query_id": "SQpf"},
        router=router_pf,
    )
    assert res_pf["partial_failure"] is True
    assert "13_EVIDENCE_WRITE" in res_pf["failed_steps"]
    with session_scope() as s:
        sr_pf = s.execute(select(SearchResult).where(SearchResult.result_id == "SR42_pf")).scalars().first()
        st_pf = s.execute(select(SearchTask).where(SearchTask.task_id == tid_pf)).scalars().first()
        assert sr_pf.extraction_status == "PARTIAL_ERROR"
        assert st_pf.partial_failure is True
        assert "13_EVIDENCE_WRITE" in (st_pf.failed_steps or [])


# ======================================================================
# 6. §7.8 多级发布日期抽取、UNKNOWN_DATE 禁入 24h/简报/首页、导出笔记与目录兜底
# ======================================================================
def test_date_extractor_cascade_across_all_sources():
    ref_now = datetime(2026, 11, 28, 15, 0, 0)

    # 1) Crossref / API 结构化元数据优先于页面旧日期
    d_api = date_extractor.extract_publication_date(
        html='<html><head><meta name="pubdate" content="2025-01-01"></head></html>',
        hit_published_at="2026-11-27",
        hit_date_confidence="CROSSREF",
        now=ref_now,
    )
    assert d_api["source"] == "CROSSREF" and d_api["precision"] == "DAY"
    assert d_api["published_at"] == datetime(2026, 11, 27)

    # 2) JSON-LD @graph 数组嵌套提取 datePublished 与 dateModified
    html_jsonld = """
    <html><head><script type="application/ld+json">
    {"@context": "https://schema.org", "@graph": [
      {"@type": "Organization", "name": "Inst"},
      {"@type": "NewsArticle", "datePublished": "2026-11-28T16:30:00+08:00",
       "dateModified": "2026-11-28T18:00:00+08:00"}
    ]}
    </script></head><body><p>Body</p></body></html>
    """
    d_ld = date_extractor.extract_publication_date(html=html_jsonld, now=ref_now)
    assert d_ld["source"] == "JSON_LD" and d_ld["precision"] == "EXACT"
    assert d_ld["published_at"] == datetime(2026, 11, 28, 8, 30, 0)
    assert d_ld["updated_at"] == datetime(2026, 11, 28, 10, 0, 0)

    # 3) OpenGraph & 属性逆序的 HTML <meta>
    d_og = date_extractor.extract_publication_date(
        html='<html><head><meta content="2026-11-26T09:15:00Z" property="article:published_time"></head></html>',
        now=ref_now,
    )
    assert d_og["source"] == "OPEN_GRAPH" and d_og["published_at"] == datetime(2026, 11, 26, 9, 15, 0)

    d_meta = date_extractor.extract_publication_date(
        html='<html><head><meta content="2026/11/25" name="citation_publication_date"></head></html>',
        now=ref_now,
    )
    assert d_meta["source"] == "HTML_META" and d_meta["precision"] == "DAY"
    assert d_meta["published_at"] == datetime(2026, 11, 25)

    # 4) <time datetime="...">（忽略 footer 中的旧时间）
    d_time = date_extractor.extract_publication_date(
        html='<html><body><article><time class="post-date" datetime="2026-11-24">Nov 24</time></article>'
             '<footer><time datetime="2020-01-01">2020</time></footer></body></html>',
        now=ref_now,
    )
    assert d_time["source"] == "TIME_TAG" and d_time["published_at"] == datetime(2026, 11, 24)

    # 5) arXiv ID (MONTH 精度) 与中文署名行
    d_arxiv = date_extractor.extract_publication_date(
        url="https://arxiv.org/abs/2610.04567",
        text="Title: Neural Theorem Proving. Abstract: We study ...",
        now=ref_now,
    )
    assert d_arxiv["source"] == "SITE_ADAPTER" and d_arxiv["precision"] == "MONTH"
    assert d_arxiv["published_at"] == datetime(2026, 10, 1)

    d_zh = date_extractor.extract_publication_date(
        text="工业和信息化部办公厅通知\n发布时间：2026年11月22日 14:20\n正文内容……",
        now=ref_now,
    )
    assert d_zh["source"] == "BYLINE" and d_zh["precision"] == "EXACT"
    assert d_zh["published_at"] == datetime(2026, 11, 22, 14, 20)

    # 6) URL 路径日期
    d_url = date_extractor.extract_publication_date(
        url="https://news.v42test.org/world/2026/11/21/summit-communique",
        text="The summit concluded with a joint statement.",
        now=ref_now,
    )
    assert d_url["source"] == "URL_PATH" and d_url["precision"] == "DAY"
    assert d_url["published_at"] == datetime(2026, 11, 21)

    # 7) 无日期 HTML（含页脚版权年份 © 2026）+ 动态/静态 Last-Modified -> published_at 必须为 None / UNKNOWN！
    undated_html = "<html><body><main><h1> Evergreen Technical Documentation </h1><p>No date anywhere.</p></main><footer>Copyright © 2026 Corp</footer></body></html>"
    d_dyn = date_extractor.extract_publication_date(
        html=undated_html,
        url="https://docs.v42test.org/guide/overview",
        text="Evergreen Technical Documentation. No date anywhere.",
        http_last_modified="Sat, 28 Nov 2026 14:58:00 GMT",  # 2 分钟内动态头
        now=ref_now,
    )
    assert d_dyn["published_at"] is None
    assert d_dyn["updated_at"] is None
    assert d_dyn["precision"] == "UNKNOWN" and d_dyn["source"] == "UNKNOWN"

    d_static_lm = date_extractor.extract_publication_date(
        html=undated_html,
        url="https://docs.v42test.org/guide/overview",
        text="Evergreen Technical Documentation. No date anywhere.",
        http_last_modified="Wed, 15 Oct 2025 10:00:00 GMT",
        now=ref_now,
    )
    assert d_static_lm["published_at"] is None
    assert d_static_lm["updated_at"] == datetime(2025, 10, 15, 10, 0, 0)
    assert d_static_lm["precision"] == "UNKNOWN"


def test_unknown_date_and_backfill_excluded_from_24h_brief_homepage_and_export(client, tmp_path):
    # 1) ingest 无日期文章 -> 必须是 UNKNOWN_DATE + UNKNOWN，绝不能是 BACKFILL
    ing = ingest.ingest_result(
        url="https://undated.v42test.org/evergreen-doc",
        title="无发布日期的背景技术白皮书",
        text=("这是一份没有任何发布日期标注的技术白皮书正文，详细介绍了架构规范与接口契约。" * 10),
        publisher="Undated Org",
        published_at=None,
        task_id=None,
        query_id=None,
        provider="direct",
        reason="测试无日期入库",
        target_event_id=None,
        gap_id=None,
    )
    assert ing["ok"] is True
    assert ing["time_state"] == "UNKNOWN_DATE"
    assert ing["published_precision"] == "UNKNOWN"

    undated_aid = ing["article_id"]
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        a_u = s.get(Article, undated_aid)
        assert a_u.time_state == "UNKNOWN_DATE"
        assert a_u.published_at is None
        assert a_u.published_precision == "UNKNOWN"
        # 即使人为赋予高分，也绝不能混入首页 top_changes 或 24h 事件变化
        a_u.value_tier = "S"
        a_u.global_importance = 92.0
        a_u.domain_importance = 85.0
        a_u.completeness = 80.0
        a_u.rule_confidence = 0.9

    # 创建仅含该 UNKNOWN_DATE 文章的事件，并尝试写入无日期 EventUpdate
    eid_undated = _make_event("undated_only", occurred_days_ago=None, importance=88.0)
    with session_scope() as s:
        s.add(EventArticle(event_id=eid_undated, article_id=undated_aid, relation_type="PRIMARY",
                           contribution_type="NEW_FACT", is_manual=False, added_at=now))
        s.add(EventUpdate(event_id=eid_undated, title="无日期更新", content="不应出现在今日简报",
                          update_type="NEW_FACT", occurred_at=None, occurred_precision="UNKNOWN",
                          reported_at=None, discovered_at=now, source_article_id=undated_aid,
                          is_material=True, is_backfill=False, created_at=now))
    ev_service.watch(eid_undated, "MATERIAL", True)

    # 2) 验证 24h 事件筛选 (`since_days=1`)、`unread_changes`、`brief.collect_sections`、`/api/v1/home` 全部排除该无日期条目
    recent_evs = ev_service.list_events(since_days=1)["items"]
    assert all(x["event_id"] != eid_undated for x in recent_evs)

    unread = ev_service.unread_changes(hours=24)["items"]
    assert all(x["event_id"] != eid_undated for x in unread)

    today_shanghai = datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m-%d")
    sec = ev_brief.collect_sections(today_shanghai, window_hours=24)
    assert sec["timezone"] == "Asia/Shanghai"
    # 验证东八区自然日窗口换算为 UTC naive：终点必须是 UTC 16:00:00
    assert sec["window_end"].endswith("16:00:00")
    assert all(e["event_id"] != eid_undated for e in sec["new_events"])
    assert all(u["event_id"] != eid_undated for u in sec["updates"])
    assert all(p["event_id"] != eid_undated for p in sec["personal"])

    home_resp = client.get("/api/v1/home")
    assert home_resp.status_code == 200
    home_body = home_resp.json()
    assert all(item["article_id"] != undated_aid for item in home_body["top_changes"])
    assert all(item["article_id"] != undated_aid for item in home_body["watchlist"])

    # 3) 验证 export.py：包含 user.note 且空 out_dir 自动落入 settings.data_dir / "exports"
    ev_service.set_note(eid_undated, "这是数据库中的用户关键研判笔记：待补充官方成文日期。", tags=["待核查"])
    exp_res = ev_export.export_event(eid_undated, Path(""))
    assert exp_res["ok"] is True
    exp_path = Path(exp_res["path"])
    assert exp_path.exists()
    assert "exports" in exp_path.parts
    md_text = exp_path.read_text(encoding="utf-8")
    assert "这是数据库中的用户关键研判笔记：待补充官方成文日期。" in md_text
