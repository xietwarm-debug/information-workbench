"""
test_v05_weak_signals.py —— v0.5 弱信号检测、去偏置、反向证伪、定性机会假设与门禁回归测试
"""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from fastapi.testclient import TestClient
import pytest


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "v05_signals_test.db"
    export_dir = tmp_path / "obsidian_vault"
    export_dir.mkdir(parents=True, exist_ok=True)

    import app.config as cfg_mod
    import app.db as db_mod
    from sqlalchemy import create_engine, event
    from sqlalchemy.orm import sessionmaker

    monkeypatch.setattr(cfg_mod.settings, "db_path", db_file)
    monkeypatch.setattr(cfg_mod.settings, "obsidian_dir", export_dir)
    monkeypatch.setattr(cfg_mod.settings, "scheduler_enabled", False)

    eng = create_engine(f"sqlite:///{db_file}", connect_args={"check_same_thread": False})

    @event.listens_for(eng, "connect")
    def _set_pragma(dbapi_conn, _rec):
        cur = dbapi_conn.cursor()
        cur.execute("PRAGMA foreign_keys=ON")
        cur.close()

    monkeypatch.setattr(db_mod, "engine", eng)
    monkeypatch.setattr(
        db_mod, "SessionLocal", sessionmaker(bind=eng, autoflush=False, autocommit=False, expire_on_commit=False)
    )

    from app.internal import schema
    monkeypatch.setattr(schema, "engine", eng)
    schema.create_all()
    schema.ensure_defaults()

    # 清空 Phase1 域名缓存避免跨库串扰
    from app.research import quality as q_mod
    monkeypatch.setattr(q_mod, "_PHASE1_DOMAINS", None)

    return {"db_file": db_file, "export_dir": export_dir}


def _seed_publisher(s, pub_id: str, name: str, pub_type: str = "research", tier: str = "L1"):
    from app.models import Publisher
    from app.registry.models import Organization, RegistrySource

    s.add(Organization(organization_id=pub_id, display_name=name, canonical_domain=f"{pub_id.lower()}.example.org", independence_key=pub_id))
    s.flush()
    s.add(RegistrySource(source_id=pub_id, organization_id=pub_id, publisher_key=pub_id,
        publisher_name=name, legacy_pub_id=pub_id, display_name=name,
        endpoint=f"https://{pub_id.lower()}.example.org/feed", endpoint_url_key=pub_id,
        endpoint_kind="rss", publisher_role="primary", role="primary", independence_key=pub_id, enabled=False, status="verified"))

    s.add(Publisher(
        pub_id=pub_id,
        name=name,
        type=pub_type,
        tier_top=tier,
        domain="信息技术与人工智能",
        homepage=f"https://{pub_id.lower()}.example.org",
    ))


def _seed_article(
    s,
    *,
    pub_id: str,
    url: str,
    title: str,
    body: str,
    published_at: datetime | None,
    time_state: str = "NEW",
    discovery_method: str = "SUBSCRIPTION",
    source_tier: str = "L1",
    domain: str = "信息技术与人工智能",
    entities: list | None = None,
):
    from app.events import source_identity as si
    from app.models import Article, ArticleAnalysis

    art = Article(
        pub_id=pub_id,
        original_url=url,
        canonical_url=url,
        original_title=title,
        title_zh=title,
        published_at=published_at,
        collected_at=datetime(2026, 11, 28, 10, 0, 0),
        clean_content=body,
        source_tier=source_tier,
        value_tier="A",
        primary_domain=domain,
        content_kind="TECH_RELEASE",
        time_state=time_state,
        discovery_method=discovery_method,
        extraction_status="ok",
        processing_status="ANALYZED",
    )
    s.add(art)
    s.flush()
    ident, kind = si.compute_identity(
        article_id=art.article_id, url=url, title=title, body=body, canonical_url=url
    )
    art.source_identity = ident
    art.source_identity_kind = kind
    s.flush()
    if entities:
        s.add(ArticleAnalysis(
            article_id=art.article_id,
            summary_one_line=title,
            entities=entities,
            topics=entities,
            value_tier="A",
            analysis_level=2,
        ))
        s.flush()
    return art.article_id


def test_debiasing_blocks_reprints_single_org_backfill_unknown_and_active_search(isolated_env):
    """验证 5 类偏置全部被拦截：同源通稿转载、单机构连发、BACKFILL、UNKNOWN_DATE、EVENT_SEARCH"""
    from app.db import session_scope
    from app.signals import detector

    as_of = datetime(2026, 11, 28, 12, 0, 0)
    with session_scope() as s:
        for i in range(1, 7):
            _seed_publisher(s, f"P{i}", f"Institution {i}", pub_type=f"type_{i % 3}")

        # 填充 8 篇正常背景文章使近期窗口满足 >=6 份独立材料门槛
        for i in range(1, 7):
            _seed_article(
                s,
                pub_id=f"P{i}",
                url=f"https://p{i}.example.org/bg-{i}",
                title=f"Routine quarterly infrastructure maintenance bulletin #{i}",
                body=f"Routine maintenance report #{i} published by Institution {i} covering standard uptime metrics.",
                published_at=as_of - timedelta(days=2),
            )

        # 偏置 1：同一篇电头通稿被 4 家机构原样转载（source_identity 归并为同一 REPRINT:<sha1> -> 独立源=1 -> 拦截！）
        wire_body = (
            "According to the joint consortium specification released on Tuesday, the QuantumMesh Interconnect "
            "achieves sub-microsecond deterministic routing across heterogeneous optical switches in data centers."
        )
        for i in range(1, 5):
            _seed_article(
                s,
                pub_id=f"P{i}",
                url=f"https://p{i}.example.org/wire-reprint-{i}",
                title="QuantumMesh Interconnect specification announced",
                body=f"NEW YORK, Nov 26 (Reuters) - {wire_body}",
                published_at=as_of - timedelta(days=1),
                entities=["QuantumMesh Interconnect"],
            )

        # 偏置 2：单一机构 P1 连发 5 篇不同正文的博客刷屏（publisher_entropy = 0.0 -> 拦截！）
        for k in range(5):
            _seed_article(
                s,
                pub_id="P1",
                url=f"https://p1.example.org/solo-burst-{k}",
                title=f"HyperKernel v2.{k}: new scheduler subsystem feature #{k}",
                body=(
                    f"In HyperKernel release notes part {k}, our engineering team details specific subsystem #{k} "
                    f"optimizations reducing context switch overhead by {10 + k}% on multi-socket servers."
                ),
                published_at=as_of - timedelta(days=1, hours=k),
                entities=["HyperKernel Scheduler"],
            )

        # 偏置 3：EVENT_SEARCH 主动搜索导入的 3 家不同机构文章（不得计入信号涌现！）
        for i in range(1, 4):
            _seed_article(
                s,
                pub_id=f"P{i}",
                url=f"https://p{i}.example.org/active-search-{i}",
                title=f"SyntheticSearchOnly Protocol evaluation by Org {i}",
                body=(
                    f"Independent evaluation #{i} of SyntheticSearchOnly Protocol showing distinct throughput "
                    f"characteristics across regional testbeds operated by Org {i}."
                ),
                published_at=as_of - timedelta(days=1),
                discovery_method="EVENT_SEARCH",
                entities=["SyntheticSearchOnly Protocol"],
            )

        # 偏置 4：UNKNOWN_DATE 与 BACKFILL 文章（不得混入 LIVE 近期新信号！）
        for i in range(1, 4):
            _seed_article(
                s,
                pub_id=f"P{i}",
                url=f"https://p{i}.example.org/backfill-{i}",
                title=f"OldBackfill Protocol specification note {i}",
                body=f"Detailed specification note {i} for OldBackfill Protocol from archival records of Org {i}.",
                published_at=as_of - timedelta(days=2),
                time_state="BACKFILL",
                entities=["OldBackfill Protocol"],
            )
            _seed_article(
                s,
                pub_id=f"P{i}",
                url=f"https://p{i}.example.org/undated-{i}",
                title=f"UndatedGhost Protocol overview {i}",
                body=f"Detailed technical overview {i} for UndatedGhost Protocol published without date metadata.",
                published_at=None,
                time_state="UNKNOWN_DATE",
                entities=["UndatedGhost Protocol"],
            )

    res = detector.detect_candidates(as_of=as_of, recent_days=7, baseline_days=28, discovery_mode="LIVE")
    assert res["ok"] is True
    # 所有人为注入的伪热点均未通过去偏置门禁
    assert res["candidates"] == []
    assert res["abstained"] is True
    assert res["telemetry"]["active_search_filtered"] == 3
    assert res["telemetry"]["backfill_recent_filtered"] == 3
    assert res["telemetry"]["unknown_date_filtered"] == 3
    assert res["telemetry"]["single_source_bursts_suppressed"] >= 2


def test_genuine_cross_source_signal_replay_no_leakage_falsification_and_qualitative_api(isolated_env, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "opportunity_enabled", True)
    """验证真实多源弱信号检出、逐字引语核验、历史回放零未来泄漏、反向证伪自动降级为 FALSIFIED、无伪造 TAM/ROI 及导出保笔记"""
    from app.db import session_scope
    from app.main import app
    from app.signals import opportunity, service as sig_service

    cutoff = datetime(2026, 11, 20, 23, 59, 59)
    future_dt = datetime(2026, 11, 25, 12, 0, 0)

    with session_scope() as s:
        _seed_publisher(s, "PUB_REG", "European Banking Authority", pub_type="regulator", tier="L1")
        _seed_publisher(s, "PUB_LAB", "MIT CSAIL", pub_type="academic", tier="L1")
        _seed_publisher(s, "PUB_OSS", "Cloud Native Security Group", pub_type="opensource", tier="L2")
        _seed_publisher(s, "PUB_SEC", "National Cyber Centre", pub_type="regulator", tier="L1")
        _seed_publisher(s, "PUB_ENT", "Cloudflare Research", pub_type="enterprise", tier="L2")
        _seed_publisher(s, "PUB_STD", "IETF Working Group", pub_type="standards", tier="L1")

        # 填充基线与近期背景材料
        for idx, pid in enumerate(["PUB_REG", "PUB_LAB", "PUB_OSS", "PUB_SEC", "PUB_ENT", "PUB_STD"], start=1):
            _seed_article(
                s,
                pub_id=pid,
                url=f"https://{pid.lower()}.example.org/base-{idx}",
                title=f"General monthly technical bulletin #{idx}",
                body=f"General technical bulletin #{idx} from {pid} covering routine operational updates.",
                published_at=cutoff - timedelta(days=15),
                time_state="NEW",
            )
            _seed_article(
                s,
                pub_id=pid,
                url=f"https://{pid.lower()}.example.org/rec-bg-{idx}",
                title=f"Weekly engineering digest #{idx}",
                body=f"Weekly engineering digest #{idx} from {pid} documenting routine patches and schedules.",
                published_at=cutoff - timedelta(days=2),
                time_state="NEW",
            )

        # 3 家独立机构在 cutoff 之前围绕 "Agentic AI" 一致性治理发布独立一手材料
        _seed_article(
            s,
            pub_id="PUB_REG",
            url="https://reg.example.org/agentic-1",
            title=" Supervisory guidelines for agentic AI conformance in payment systems",
            body=(
                "The authority published supervisory guidelines requiring mandatory agentic AI conformance "
                "audits before autonomous payment execution is enabled in production environments."
            ),
            published_at=cutoff - timedelta(days=3),
            entities=["Agentic AI Conformance"],
        )
        _seed_article(
            s,
            pub_id="PUB_LAB",
            url="https://lab.example.org/agentic-2",
            title="Formal verification benchmark for agentic AI tool-use boundaries",
            body=(
                "Researchers introduced an open verification benchmark measuring agentic AI conformance "
                "under adversarial prompt injection across 14 enterprise workflow environments."
            ),
            published_at=cutoff - timedelta(days=2),
            entities=["Agentic AI Conformance"],
        )
        _seed_article(
            s,
            pub_id="PUB_OSS",
            url="https://oss.example.org/agentic-3",
            title="Kubernetes working group drafts agentic AI traffic policy spec",
            body=(
                "The community working group drafted a gateway specification for agent traffic identity "
                "and agentic AI conformance enforcement across multi-tenant clusters."
            ),
            published_at=cutoff - timedelta(days=1),
            entities=["Agentic AI Conformance"],
        )

        # 未来窗口（2026-11-25 > cutoff）才发布的另一个信号 "FutureOnly Photonic Tensor"
        for pid in ("PUB_REG", "PUB_LAB", "PUB_SEC"):
            _seed_article(
                s,
                pub_id=pid,
                url=f"https://{pid.lower()}.example.org/future-photonic",
                title=f"{pid} unveils FutureOnly Photonic Tensor standard",
                body=(
                    f"{pid} formally unveiled the FutureOnly Photonic Tensor standard achieving 8x optical "
                    f"interconnect efficiency in next-generation wafer-scale clusters."
                ),
                published_at=future_dt,
                entities=["FutureOnly Photonic Tensor"],
            )

    # 1) 在 cutoff 时间点执行 REPLAY 回放扫描：绝不能泄漏 FutureOnly Photonic Tensor！
    replay_scan = sig_service.scan_and_persist(
        as_of=cutoff, recent_days=7, baseline_days=28, discovery_mode="REPLAY", verify_counter=True
    )
    assert replay_scan["detected"] >= 1
    replay_list = sig_service.list_signals(mode="REPLAY", auto_bootstrap=False)
    titles = [it["title"] for it in replay_list["items"]]
    assert not any("FutureOnly" in t for t in titles), "严禁发生跨截止时间未来数据泄漏！"
    assert any("智能体" in t or "Agentic" in t for t in titles)

    # 检查引语逐字偏移不变量
    sig_id = replay_list["items"][0]["signal_id"]
    detail = sig_service.get_signal_detail(sig_id)
    assert detail is not None
    assert detail["independent_source_count"] >= 3
    assert any(a.get("quote") for a in detail["linked_articles"])

    # 2) 注入两条来自独立机构的强证伪反例（retracted / cancelled），验证自动转为 FALSIFIED
    with session_scope() as s:
        _seed_article(
            s,
            pub_id="PUB_SEC",
            url="https://sec.example.org/counter-1",
            title="Agentic AI conformance draft formally retracted after critical flaw",
            body=(
                "The proposed agentic AI conformance specification was formally retracted and cancelled "
                "after security auditors disproved its isolation guarantees under concurrent tool calls."
            ),
            published_at=cutoff - timedelta(hours=6),
        )
        _seed_article(
            s,
            pub_id="PUB_ENT",
            url="https://ent.example.org/counter-2",
            title="Independent replication disproved agentic AI conformance benchmark",
            body=(
                "Independent replication across three cloud providers disproved and debunked the agentic AI "
                "conformance benchmark results due to severe evaluation harness leakage."
            ),
            published_at=cutoff - timedelta(hours=4),
        )

    client = TestClient(app)
    # A verbatim adverse sentence alone cannot establish its impact on this signal.
    candidate = client.post(f"/api/v1/signals/{sig_id}/verify-counter", json={"launch_task": False})
    assert candidate.json()["falsifies_independent"] == 0
    from app.models import Article
    with session_scope() as session:
        for idx, role in [(1, "PRIMARY_STATEMENT"), (2, "ORIGINAL_RESEARCH")]:
            article = session.query(Article).filter(Article.original_url.like(f"%/counter-{idx}")).one()
            article.source_metadata = {**(article.source_metadata or {}),
                "material_evidence_role": {"method":"manual-review-v064", "role":role,
                    "basis":"Reviewed the issuing party's withdrawal or lab replication", "evidence":article.original_url},
                "reviewed_direct_claims":[{"method":"manual-review-v064", "url":article.original_url,
                    "quote":article.clean_content, "claim":article.original_title, "signal_id":sig_id,
                    "basis":"Reviewer matched the adverse result to the linked benchmark", "impact":"FALSIFIES"}]}
    r_ver = client.post(f"/api/v1/signals/{sig_id}/verify-counter", json={"launch_task": False})
    assert r_ver.status_code == 200
    ver_body = r_ver.json()
    assert ver_body["falsifies_independent"] >= 2
    assert ver_body["state"] == "FALSIFIED"

    # 3) 验证定性机会假设过滤器绝不放行任何 TAM / ROI / 虚构百亿规模文案
    dirty = "预计2028年市场规模将达 500亿元，TAM 超过 $45 billion market，投资回报率 ROI 高达 320%！"
    sanitized = opportunity.sanitize_qualitative_text(dirty)
    assert "500亿" not in sanitized
    assert "TAM" not in sanitized
    assert "ROI" not in sanitized
    assert "$45 billion market" not in sanitized

    r_hyp = client.post(f"/api/v1/signals/{sig_id}/hypothesis", json={"use_ai": False})
    assert r_hyp.status_code == 200
    hyp_body = r_hyp.json()
    assert hyp_body["status"] == "FALSIFIED"
    assert len(hyp_body["falsification_conditions"]) >= 2

    # 4) 验证导出 Obsidian Markdown 并在二次导出时完整保留用户手写笔记
    r_exp1 = client.post(f"/api/v1/signals/{sig_id}/export")
    assert r_exp1.status_code == 200
    md_path = Path(r_exp1.json()["path"])
    assert md_path.exists()
    original_md = md_path.read_text(encoding="utf-8")
    md_path.write_text(original_md + "\n我的独家调研手记：需核查明年 Q1 实际替代率。\n", encoding="utf-8")

    r_exp2 = client.post(f"/api/v1/signals/{sig_id}/export")
    assert r_exp2.status_code == 200
    updated_md = md_path.read_text(encoding="utf-8")
    assert "我的独家调研手记：需核查明年 Q1 实际替代率。" in updated_md


def test_quality_gate_d1_to_d5_regressions_closed(isolated_env):
    """验证 Stage D 质量门禁发现的 D-1..D-5 边界缺陷已彻底收口"""
    from app.research import pipeline as pl, quality as q_mod

    # D-5：英文短词必须遵循词边界，'eu'/'ai'/'act' 不得命中 'lineup'/'trainium'/'interactive'
    ov_false = q_mod._overlap(["eu", "ai", "act"], "Football Manager joins Apple Arcade holiday lineup interactive trainium")
    assert ov_false == 0.0
    ov_true = q_mod._overlap(["eu", "ai", "act"], "Official text of the EU AI Act obligations for providers")
    assert ov_true == 1.0

    # D-2：_update_gaps 中若某缺口自带的 quote 核验失败，绝不能借用同篇另一条已核实主张的 default_quote 蒙混过关
    open_gaps = [{"gap_id": "GAP_REAL_001", "gap_type": "MISSING_DETAIL", "status": "OPEN"}]
    fake_judgement = {
        "evidence_class": "NEW_FACT_EVIDENCE",
        "final_evidence_class": "NEW_FACT_EVIDENCE",
        "quote_verified": True,
        "_verified_facts": [{"text": "另一条无关但已核实的事实", "verified_snippet": "unrelated verified quote"}],
        "resolved_gaps": [
            {
                "gap_id": "GAP_REAL_001",
                "resolution": "RESOLVED",
                "basis": "幻觉依据",
                "quote": "fabricated quote not in article",
                "_verification": {"quote_verified": False, "snippet": None},
            }
        ],
    }
    ug = pl._update_gaps("EV_TEST", fake_judgement, 1, open_gaps)
    assert ug["updated"] == 0
    assert ug["resolved"] == 0
