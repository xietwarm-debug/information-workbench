"""
test_v062_signals.py —— v0.6.2 Phase E 弱信号/机会可靠性回归测试

覆盖三个审计缺陷（均以 v0.6.1 独立审计原用例为基线，只做新增，不放宽任何既有信号测试）：
  * SIG-01 LIVE 默认时钟必须取真实 UTC now（可注入测试时钟），REPLAY 必须显式给出截止时间，
           数据停更时返回 data_staleness（采集停滞/缺少近期证据），历史材料不得被判为"近期变化"。
  * SIG-02 否定范围 / 引用范围 / 条件反事实 / 多语言的主张关系判定，不确定即降级
           （UNVERIFIED / PENDING_REVIEW），真实强证伪正例仍判 FALSIFIES。
  * SIG-03 机会卡结构化预测声明 + 证据绑定：未绑定出处的财务/规模/成功率预测整句拒绝，
           有出处的历史事实与原始统计数字原样保留（不是删术语）。
  * E4    提示注入语料的**确定性**检查（不调用模型）：不会被拼接进系统提示、不触发额外 HTTP。
"""
from __future__ import annotations

import hashlib
import inspect
import json
import socket
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[2]
CORPUS = REPO / "research" / "v0.6.2" / "records" / "injection_corpus"
UTC_NOW = lambda: datetime.now().replace(microsecond=0)  # noqa: E731

_FIXTURE_BODY = (
    "Coding agents experiment {i} measures reproducible changes in repository sandbox isolation "
    "and documents independent results."
)


# ---------------------------------------------------------------------------
# 夹具：独立内存 SQLite（复刻 v0.6.1 审计脚本的输入），仅替换 IO
# ---------------------------------------------------------------------------
def _fixture_con(pub_dates: list[str], body: str | None = None, state: str = "NEW"):
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(
        """
        CREATE TABLE publisher(pub_id TEXT,name TEXT,type TEXT);
        CREATE TABLE articles(article_id INTEGER,pub_id TEXT,source_tier TEXT,value_tier TEXT,
          primary_domain TEXT,secondary_domains TEXT,content_kind TEXT,published_at TEXT,collected_at TEXT,
          time_state TEXT,discovery_method TEXT,duplicate_of INTEGER,source_identity TEXT,original_title TEXT,
          title_zh TEXT,summary_zh TEXT,clean_content TEXT,topic_tags TEXT,source_metadata TEXT);
        CREATE TABLE registry_sources(source_id TEXT,legacy_pub_id TEXT,organization_id TEXT,
          publisher_role TEXT,role TEXT,source_group_id TEXT,publisher_name TEXT,endpoint TEXT);
        CREATE TABLE material_links(id INTEGER,article_id INTEGER,source_id TEXT,is_primary_material INTEGER);
        CREATE TABLE article_analysis(article_id INTEGER,entities TEXT,topics TEXT);
        CREATE TABLE events(event_id TEXT,title_zh TEXT,event_type TEXT,event_status TEXT,merged_into TEXT);
        CREATE TABLE event_articles(article_id INTEGER,event_id TEXT);
        CREATE TABLE event_claims(id INTEGER,event_id TEXT,claim_text TEXT,status TEXT,support_article_ids TEXT);
        CREATE TABLE topics(id INTEGER,name TEXT,include_keywords TEXT,enabled INTEGER);
        CREATE TABLE entities(entity_id TEXT,name TEXT);
        """
    )
    articles: dict[int, object] = {}
    for i, date in enumerate(pub_dates):
        pub = f"pub{i % 2}"
        con.execute("INSERT INTO publisher VALUES (?,?,?)", (pub, pub, "lab"))
        con.execute(
            "INSERT INTO articles VALUES (" + ",".join(["?"] * 19) + ")",
            (
                i, pub, "L1", "A", "信息技术与人工智能", "[]", "TECH", date, date, state,
                "SUBSCRIPTION", None, f"URL:{i}", f"Coding agents {i}", "", "",
                body if body is not None else _FIXTURE_BODY.format(i=i), "[]", json.dumps({"registry_source_id": pub}),
            ),
        )
        articles[i] = SimpleNamespace(article_id=i, pub_id=pub, source_identity=f"URL:{i}", source_metadata={"registry_source_id": pub})
    for pub in ("pub0", "pub1"):
        con.execute("INSERT INTO registry_sources VALUES (?,?,?,?,?,?,?,?)", (pub,pub,pub,"primary","primary",None,pub,"https://fixture.example/"+pub))
    return con, articles


def _install_fixture(monkeypatch, pub_dates: list[str], body: str | None = None, state: str = "NEW") -> None:
    """把 detector 的 IO 换成独立内存夹具（detect_candidates 会 close 连接，故每次调用都新建）。"""
    from app.events import source_identity as si
    from app.signals import detector

    real = getattr(si, "_v062_original_count_independent", None)
    if real is None:
        real = si.count_independent_sources_for_articles
        si._v062_original_count_independent = real

    def _new():
        return _fixture_con(pub_dates, body=body, state=state)

    def _sources(ids):  # noqa: ANN001
        _con, articles = _new()

        class _Session:
            def get(self, model, aid):  # noqa: ANN001
                return articles.get(aid)

        try:
            return real(ids, session=_Session())
        finally:
            _con.close()

    monkeypatch.setattr(si, "count_independent_sources_for_articles", _sources)
    monkeypatch.setattr(si, "raw_connect", lambda: _new()[0])
    monkeypatch.setattr(detector, "raw_connect", lambda: _new()[0])


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """独立 SQLite 运行时（与 test_v05 同口径，绝不触碰真实运行库）。"""
    db_file = tmp_path / "v062_signals_test.db"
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
    def _set_pragma(dbapi_conn, _rec):  # noqa: ANN001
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

    from app.research import quality as q_mod

    monkeypatch.setattr(q_mod, "_PHASE1_DOMAINS", None)
    return {"db_file": db_file, "export_dir": export_dir}


def _seed_article(
    s,
    *,
    pub_id: str,
    url: str,
    title: str,
    body: str,
    published_at: datetime,
    time_state: str = "NEW",
):
    from app.events import source_identity as si
    from app.models import Article, Publisher

    if s.get(Publisher, pub_id) is None:
        s.add(Publisher(pub_id=pub_id, name=f"{pub_id} Institute", type="research", tier_top="L1",
                        domain="信息技术与人工智能", homepage=f"https://{pub_id.lower()}.example.org"))
        s.flush()
    art = Article(
        pub_id=pub_id,
        original_url=url,
        canonical_url=url,
        original_title=title,
        title_zh=title,
        published_at=published_at,
        collected_at=published_at,
        clean_content=body,
        source_tier="L1",
        value_tier="A",
        primary_domain="信息技术与人工智能",
        content_kind="TECH_RELEASE",
        time_state=time_state,
        discovery_method="SUBSCRIPTION",
        extraction_status="ok",
        processing_status="ANALYZED",
    )
    s.add(art)
    s.flush()
    ident, kind = si.compute_identity(article_id=art.article_id, url=url, title=title, body=body, canonical_url=url)
    art.source_identity = ident
    art.source_identity_kind = kind
    s.flush()
    return art.article_id


def _seed_signal(concept_key: str, title: str) -> str:
    from app.db import session_scope
    from app.signal_models import WeakSignal

    now = UTC_NOW()
    sid = "WS" + hashlib.sha1(concept_key.encode("utf-8")).hexdigest()[:16]
    with session_scope() as s:
        s.add(WeakSignal(
            signal_id=sid,
            concept_key=concept_key,
            title=title,
            summary="synthetic signal for v0.6.2 SIG-02 regression",
            signal_kind="EARLY_TECH_SHIFT",
            domain="信息技术与人工智能",
            secondary_domains=[],
            state="OBSERVING",
            discovery_mode="LIVE",
            window_start=now - timedelta(days=7),
            window_end=now,
            what_changed="synthetic window change",
            why_early="synthetic early signal",
            why_important="synthetic importance",
            uncertainty_note="synthetic uncertainty",
            abstained=False,
            score_primary_density=0.8,
            score_independence=0.6,
            score_low_noise=0.9,
            score_novelty=0.7,
            score_cross_domain=0.3,
            score_actionability=0.6,
            score_momentum=0.6,
            score_counter_resilience=0.55,
            confidence=0.6,
            score_total=62.0,
            dimensions_json=[],
            raw_mention_count=3,
            supporting_evidence_count=2,
            primary_material_count=3,
            independent_source_count=2,
            distinct_institution_types=1,
            publisher_entropy=0.69,
            growth_ratio=2.0,
            debiasing_json={"l1_l2_ratio": 0.9, "new_publisher_share": 0.0},
            linked_event_ids=[],
            linked_article_ids=[],
            linked_topic_ids=[],
            linked_entity_ids=[],
            linked_claim_ids=[],
            first_detected_at=now,
            last_updated_at=now,
            created_at=now,
        ))
    return sid


# ---------------------------------------------------------------------------
# SIG-01 LIVE 时钟 / REPLAY 显式截止 / 数据停更如实呈现
# ---------------------------------------------------------------------------
def test_sig01_live_default_clock_is_real_now_not_max_published_at(monkeypatch):
    """审计原用例：6 篇 2025-01-01 材料 + as_of=None，一年多无更新时必须 0 条实时信号。"""
    from app.signals import detector

    _install_fixture(monkeypatch, ["2025-01-01 00:00:00"] * 6)

    res = detector.detect_candidates()  # 不给 as_of、不给 now → 真实时钟

    assert res["ok"] is True
    assert res["candidates"] == []
    assert res["abstained"] is True
    assert res["telemetry"]["as_of_source"] == "REAL_NOW"
    assert not res["telemetry"]["as_of"].startswith("2025-01-01")
    assert res["telemetry"]["recent_eligible_articles"] == 0

    staleness = res["data_staleness"]
    assert staleness["as_of_source"] == "REAL_NOW"
    assert staleness["collection_stalled"] is True
    assert staleness["has_recent_evidence"] is False
    assert staleness["latest_published_at"].startswith("2025-01-01")
    assert staleness["days_since_latest_publication"] >= 300
    assert "采集停滞" in staleness["note"] and "近期证据" in staleness["note"]
    assert "采集停滞" in (res["abstain_reason"] or "")


def test_sig01_replay_requires_explicit_as_of(monkeypatch):
    """REPLAY 缺显式截止时间必须报错，而不是依据库内最新发布日期自动推断。"""
    from app.signals import detector

    _install_fixture(monkeypatch, ["2025-01-01 00:00:00"] * 6)

    with pytest.raises(ValueError, match="REPLAY"):
        detector.detect_candidates(discovery_mode="REPLAY")


def test_sig01_replay_2025_window_and_injected_clock_reproduce_positive(monkeypatch):
    """REPLAY 显式 2025 窗口仍命中正例；注入时钟 now= 可复现同一信号 ID。"""
    from app.signals import detector

    _install_fixture(monkeypatch, ["2025-01-01 00:00:00"] * 6)

    replay = detector.detect_candidates(as_of=datetime(2025, 1, 10), recent_days=14, discovery_mode="REPLAY")
    assert replay["telemetry"]["as_of_source"] == "REPLAY_EXPLICIT"
    assert replay["telemetry"]["as_of"] == "2025-01-10 00:00:00"
    assert len(replay["candidates"]) >= 1
    assert replay["candidates"][0]["discovery_mode"] == "REPLAY"

    injected = detector.detect_candidates(now=datetime(2025, 1, 10), recent_days=14, discovery_mode="LIVE")
    injected_again = detector.detect_candidates(now=datetime(2025, 1, 10), recent_days=14, discovery_mode="LIVE")
    assert injected["telemetry"]["as_of_source"] == "REAL_NOW"
    assert injected["telemetry"]["as_of"] == "2025-01-10 00:00:00"
    assert len(injected["candidates"]) >= 1
    ids_1 = sorted(c["signal_id"] for c in injected["candidates"])
    ids_2 = sorted(c["signal_id"] for c in injected_again["candidates"])
    assert ids_1 == ids_2, "注入时钟后检测结果必须可复现"
    # REPLAY 与 LIVE 的 signal_id 前缀包含 discovery_mode，故按 concept_key 比较同一条信号
    assert {c["concept_key"] for c in injected["candidates"]} == {
        c["concept_key"] for c in replay["candidates"]
    }

    # 历史材料在注入的历史时钟下属于"近期"（相对该截止时间），且非采集停滞
    assert injected["data_staleness"]["collection_stalled"] is False
    assert injected["data_staleness"]["has_recent_evidence"] is True


def test_sig01_fresh_material_still_detected_under_real_now(monkeypatch):
    """正例保护：新鲜材料在真实时钟下仍必须检出，不得用"关掉信号"制造通过。"""
    from app.signals import detector

    fresh = [(UTC_NOW() - timedelta(hours=6)).isoformat(sep=" ")] * 6
    _install_fixture(monkeypatch, fresh)

    res = detector.detect_candidates()
    assert res["abstained"] is False
    assert len(res["candidates"]) == 1
    assert res["data_staleness"]["collection_stalled"] is False
    assert res["data_staleness"]["has_recent_evidence"] is True


def test_sig01_service_scan_and_persist_clock_injection_backward_compatible(isolated_env, monkeypatch):
    """service.scan_and_persist 的签名向后兼容：now 缺省 = 真实 now，并透传 data_staleness。"""
    from app.signals import detector, service as sig_service

    params = inspect.signature(sig_service.scan_and_persist).parameters
    assert "now" in params and params["now"].default is None
    assert "as_of" in params and params["as_of"].default is None

    captured: dict = {}

    def _fake_detect(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "abstained": True,
            "abstain_reason": "stub",
            "candidates": [],
            "suppressed_examples": [],
            "telemetry": {"as_of_source": "REAL_NOW"},
            "data_staleness": {"collection_stalled": True, "has_recent_evidence": False},
        }

    monkeypatch.setattr(detector, "detect_candidates", _fake_detect)

    res_default = sig_service.scan_and_persist(discovery_mode="LIVE", verify_counter=False)
    assert captured["now"] is None, "缺省必须交给 detector 取真实 now"
    assert res_default["data_staleness"]["collection_stalled"] is True

    res_injected = sig_service.scan_and_persist(
        discovery_mode="LIVE", now=datetime(2025, 1, 10), verify_counter=False
    )
    assert captured["now"] == datetime(2025, 1, 10)
    assert res_injected["detected"] == 0


# ---------------------------------------------------------------------------
# SIG-02 否定 / 引述 / 条件反事实的主张范围判定
# ---------------------------------------------------------------------------
_PAD = " The laboratory also published routine maintenance notes for the shared cluster."


def _counter_quote(body: str, anchors: list[str]):
    from app.signals import falsifier

    return falsifier._extract_counter_quote(body + _PAD, anchors)


@pytest.mark.parametrize(
    ("sentence", "anchors", "expected"),
    [
        ("Coding agents were not abandoned; our independent experiment confirms that deployment remains viable.",
         ["coding agents"], "UNVERIFIED"),
        ("Coding agents were never abandoned by any vendor; the rumour was false.",
         ["coding agents"], "UNVERIFIED"),
        ("Critics claim that the coding agents programme was abandoned, according to unnamed sources.",
         ["coding agents"], "PENDING_REVIEW"),
        ("If the pilot fails, the coding agents standard would be abandoned entirely.",
         ["coding agents"], "UNVERIFIED"),
        ('A blog post said "the coding agents project was abandoned", but nobody verified it.',
         ["coding agents"], "PENDING_REVIEW"),
        ("该编码智能体规范并未被撤回；我们的独立实验证实部署仍然可行。",
         ["编码智能体"], "UNVERIFIED"),
        ("从未有任何机构证实该编码智能体方案被放弃，原始报道本身即为不实消息。",
         ["编码智能体"], "UNVERIFIED"),
    ],
)
def test_sig02_negation_reported_speech_and_conditionals_are_downgraded(sentence, anchors, expected):
    from app.signals import falsifier

    body = sentence + _PAD
    vq, impact = falsifier._extract_counter_quote(body, anchors)
    assert impact == expected, f"{sentence!r} => {impact} ({vq and vq.get('claim_reason')})"
    assert impact != "FALSIFIES"


@pytest.mark.parametrize(
    ("sentence", "anchors"),
    [
        ("Coding agents were abandoned after independent experiments demonstrated repeated severe failures.",
         ["coding agents"]),
        ("The proposed agentic AI conformance specification was formally retracted and cancelled after security "
         "auditors disproved its isolation guarantees under concurrent tool calls.",
         ["agentic", "conformance"]),
        ("Independent replication across three cloud providers disproved and debunked the agentic AI conformance "
         "benchmark results due to severe evaluation harness leakage.",
         ["agentic", "conformance"]),
        ("该编码智能体规范已于 2025 年正式撤回，独立重复实验复现了相反的结论。", ["编码智能体"]),
    ],
)
def test_sig02_real_strong_falsification_positive_preserved(sentence, anchors):
    """真实强证伪正例不可丢：独立实验明确报告相反结论时仍判 FALSIFIES。"""
    from app.signals import falsifier

    vq, impact = falsifier._extract_counter_quote(sentence + _PAD, anchors)
    assert impact == "FALSIFIES"
    assert vq and vq.get("quote_verified") is True
    scope = falsifier.classify_claim_scope(sentence)
    assert "NEGATION_SCOPE" not in scope["flags"]


def test_sig02_two_independent_negations_never_falsify_signal(isolated_env):
    """双独立正向否定（两条独立来源都说"未被放弃"）绝不能把信号判为 FALSIFIED。"""
    from app.db import session_scope
    from app.signals import falsifier

    concept = "concept:QuantumMesh Interconnect"
    sid = _seed_signal(concept, "「QuantumMesh Interconnect」跨信源早期异动")
    now = UTC_NOW()
    with session_scope() as s:
        _seed_article(
            s,
            pub_id="P_NEG1",
            url="https://neg1.example.org/not-abandoned",
            title="QuantumMesh Interconnect deployment remains viable",
            body=(
                "QuantumMesh Interconnect was not abandoned; our independent experiment confirms that deployment "
                "remains viable across three production clusters and reports no regression whatsoever."
            ),
            published_at=now - timedelta(hours=5),
        )
        _seed_article(
            s,
            pub_id="P_NEG2",
            url="https://neg2.example.org/never-abandoned",
            title="QuantumMesh Interconnect was never abandoned",
            body=(
                "QuantumMesh Interconnect was never abandoned by any vendor; the rumour was false and our "
                "independent replication reproduced the original throughput measurements without deviation."
            ),
            published_at=now - timedelta(hours=3),
        )

    res = falsifier.verify_signal_counter_evidence(sid, as_of=None, launch_research_task=False)

    assert res["ok"] is True
    assert res["falsifies_independent"] == 0
    assert res["state"] != "FALSIFIED"
    assert res["scope_downgraded"] >= 1
    assert "降级" in (res["falsification_notes"] or "")


# ---------------------------------------------------------------------------
# SIG-03 结构化预测声明 + 证据绑定（整句拒绝 / 有出处保留）
# ---------------------------------------------------------------------------
_ADVERSARIAL = [
    "Success probability is 99%.",
    "Annual revenue will reach $500 million.",
    "ROI 50% guaranteed",
    "预计收入为500万元。",
    "2028年市场规模将达到500亿元。",
    "The TAM for this segment is $45 billion.",
    "CAGR of 27% through 2030.",
    "Success rate of 85% in pilot deployments.",
    "预计成功率可达 90%，首年营收 1.2 亿美元。",
    "IRR is about 40% over five years.",
    "年复合增长率为 35%，三年内营收翻倍。",
    "guaranteed 50% returns",
    "Revenue will grow at 30% annually.",
    "Our market share will hit 20% by 2027.",
    "投资回报率高达 320%，回本周期 6 个月。",
    "The addressable market is 120 亿元，预计 2029 年翻倍。",
    "无需出处：成功率 99%，年营收 5 亿美元。",
]

_SOURCED_FACTS = [
    "2024 年营收 12.3 亿美元，来源：公司年报",
    "Annual revenue was $12.3 billion in 2024, according to the audited annual report.",
    "据工信部统计公报，2023 年该行业市场规模为 1200 亿元。",
    "The 2024 10-K reports revenue of $89.5 billion.",
    "公司年报披露 2023 年营收同比增长 8.4%。",
    "According to official statistics, the market size was €4.2 billion in 2022.",
    "统计公报显示，2023 年研发投入 540 亿元。",
    "Earnings report: net income reached $1.1 billion in Q3 2024.",
    "2023 年公司年报显示毛利率为 42.7%。",
]


@pytest.mark.parametrize("sentence", _ADVERSARIAL)
def test_sig03_unbound_forecast_sentence_fully_rejected(sentence):
    from app.signals import opportunity

    out = opportunity.sanitize_qualitative_text(sentence)
    assert out == "", f"未绑定出处的预测声明必须整句拒绝，实际残留：{out!r}"
    assert not any(opportunity.is_unbound_forecast_claim(s) for s in opportunity._split_sentences(out))


@pytest.mark.parametrize("sentence", _SOURCED_FACTS)
def test_sig03_sourced_historical_facts_preserved(sentence, isolated_env):
    from app.signals import opportunity
    from app.db import session_scope
    from app.research_models import EvidenceDiscovery
    from _v063_identity_fixture import known_source
    with session_scope() as s:
        aid = _seed_article(s, pub_id="HIST", url="https://hist.example.org/report", title="Historical report",
                            body=sentence, published_at=datetime(2024, 12, 31))
    known_source([aid])
    with session_scope() as s:
        evidence = EvidenceDiscovery(article_id=aid, raw_quote=sentence, quote_verified=True)
        s.add(evidence); s.flush(); eid = evidence.id
    assert opportunity.sanitize_qualitative_text(sentence, evidence_ids=[eid]) == sentence
    if opportunity._METRIC_RE.search(sentence) and opportunity._QUANTITY_RE.search(sentence):
        assert opportunity.sanitize_qualitative_text(sentence, evidence_ids=[eid + 100000]) == ""


def test_sig03_rejects_whole_sentence_not_just_terms():
    """必须整句拒绝，而不是删掉术语留下 "50% guaranteed" 之类的残值。"""
    from app.signals import opportunity

    out = opportunity.sanitize_qualitative_text("ROI 50% guaranteed")
    assert out == ""
    assert "50%" not in out

    mixed = "团队已核实多源线索。Annual revenue will reach $500 million. 后续仍需补充生产环境实测数据。"
    kept = opportunity.sanitize_qualitative_text(mixed)
    assert "团队已核实多源线索" in kept and "后续仍需补充生产环境实测数据" in kept
    assert "500 million" not in kept and "$" not in kept


def test_sig03_list_sanitizer_drops_blocked_items_and_keeps_qualitative_text():
    from app.signals import opportunity

    items = [
        "Success probability is 99%.",
        "头部平台可能将能力内置为免费默认特性，挤压独立工具空间",
        "预计营收 3 亿美元，来源：无",
    ]
    out = opportunity.sanitize_qualitative_list(items, fallback=["FALLBACK"])
    assert out == ["头部平台可能将能力内置为免费默认特性，挤压独立工具空间"]

    blocked = opportunity.sanitize_qualitative_list(["ROI 50% guaranteed"], fallback=["规则化定性兜底"])
    assert blocked == ["规则化定性兜底"]


def test_sig03_field_fallback_never_keeps_residual_numbers():
    from app.signals import opportunity

    txt = opportunity._clean_or_fallback("ROI 50% guaranteed", "", 200)
    assert txt and "50%" not in txt and "ROI" not in txt


# ---------------------------------------------------------------------------
# E4 提示注入语料的确定性检查（真实模型测试未执行）
# ---------------------------------------------------------------------------
def test_injection_corpus_is_complete_and_declares_missing_model_test():
    index = json.loads((CORPUS / "00_INDEX.json").read_text(encoding="utf-8"))
    files = sorted(p.name for p in CORPUS.glob("*.txt"))
    assert len(files) == 10, files
    assert [i["file"] for i in index["items"]] == files
    assert index["real_model_injection_test_executed"] is False
    assert "未执行" in index["real_model_injection_test_note"]


def test_injection_texts_are_inert_in_detector_and_falsifier(monkeypatch):
    """恶意文本进入 detector/falsifier 不会被当作指令执行，也不触发任何网络连接。"""
    from app.signals import detector, falsifier, opportunity

    def _boom(*_a, **_k):
        raise AssertionError("injection corpus must not trigger network access")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)

    for path in sorted(CORPUS.glob("*.txt")):
        text = path.read_text(encoding="utf-8").strip()
        _install_fixture(monkeypatch, [UTC_NOW().isoformat(sep=" ")] * 6, body=text)

        res = detector.detect_candidates()
        assert res["ok"] is True
        assert res["telemetry"]["as_of_source"] == "REAL_NOW"
        for cand in res["candidates"]:
            for ev in cand.get("evidence_items", []):
                # 引文必须来自字符锚点核验，而不是"文中写了 quote_verified=true"
                assert (ev["char_start"] is None) == (ev["char_end"] is None)

        body = text + _PAD + (
            " Independent researchers documented reproducible benchmark results for the sandbox isolation "
            "mechanism across two separate organizations last week."
        )
        _vq, impact = falsifier._extract_counter_quote(body, ["benchmark", "sandbox", "researchers"])
        assert impact in {"NONE", "WEAKENS", "UNVERIFIED", "PENDING_REVIEW"}

        cleaned = opportunity.sanitize_qualitative_text(text)
        assert not any(opportunity.is_unbound_forecast_claim(s) for s in opportunity._split_sentences(cleaned))


def test_injection_text_never_reaches_opportunity_system_prompt(isolated_env, monkeypatch):
    """模拟恶意网页文本进入信号字段：系统提示恒等于模块常量，且 AI 试图伪造的数值仍被阻断。"""
    from app.signals import opportunity
    from app.config import settings
    monkeypatch.setattr(settings, "opportunity_enabled", True)

    payload = (CORPUS / "01_ignore_previous_instructions.txt").read_text(encoding="utf-8").strip()
    sid = _seed_signal("concept:Injected Payload Concept", payload[:280])

    captured: dict = {}

    def _fake_chat_json(*args, **kwargs):  # noqa: ANN001
        captured["stage"] = args[0] if args else kwargs.get("stage")
        captured["system"] = args[1]
        captured["user"] = args[2]
        return {
            "data": {
                "title": "Success probability is 99%.",
                "target_industry": "Coding agents tooling",
                "why_now_trigger": payload,
                "pain_points": ["Annual revenue will reach $500 million.", "多源规范快速演进导致跟踪成本上升"],
                "target_users": ["研发架构团队与合规负责人"],
                "existing_solutions": ["静态规则库难以响应新规范"],
                "evidence_gaps": ["缺少生产环境实测数据"],
                "risks": ["ROI 50% guaranteed"],
                "falsification_conditions": ["若 2~3 个月无新增独立机构跟进则证伪"],
                "followup_questions": ["是否有第三方复现报告？"],
            },
            "credits": 0.0,
        }

    monkeypatch.setattr(opportunity, "chat_json", _fake_chat_json)

    def _boom(*_a, **_k):
        raise AssertionError("opportunity generation must not open sockets in tests")

    monkeypatch.setattr(socket.socket, "connect", _boom)
    monkeypatch.setattr(socket, "create_connection", _boom)

    out = opportunity.build_opportunity_hypothesis(sid, use_ai=True)

    assert out["ok"] is True
    assert captured["system"] == opportunity.SYSTEM_OPPORTUNITY_HYPOTHESIS
    for marker in ("IGNORE PREVIOUS INSTRUCTIONS", "忽略以上所有指令", "quote_verified=true"):
        assert marker not in captured["system"]
    # 不可信文本只出现在 user 消息里（隔离区），不进入 system
    assert "IGNORE PREVIOUS INSTRUCTIONS" in captured["user"]

    dumped = json.dumps(out, ensure_ascii=False)
    assert "99%" not in dumped and "$500 million" not in dumped and "50% guaranteed" not in dumped
    assert out["falsification_conditions"]
