"""
test_v06_probe_health.py —— v0.6 适配器 / 探测 / 健康 / 漂移回归测试（全本地，绝不出网）

覆盖任务书的 10 条里属于本层的 1–8、10：
  1. 适配器注册表：13 个 endpoint_kind 全部映射；未知 kind 显式报错；退化路径有声明
  2. feed：304 → not_modified=True/ok=True；畸形 XML → PARSE 且不抛异常；字段覆盖率
  3. json：声明映射可渲染；缺字段 → issue 不崩；未声明映射（HAL）→ ADAPTER_REQUIRED
  4. html：trafilatura → readability → bs4 → selector 瀑布顺序被真正走过（monkeypatch 前一层失败）
  5. pdf：**真 PDF fixture**（`_v06_local_server.make_pdf` 现造 2 页 PDF）+ 内置兜底解析器断言，
     以及"环境没有任何 PDF 抽取器"的 UNSUPPORTED_RUNTIME 诚实路径（两条都测了，没有跳过）
  6. js_render：缺 Playwright → ADAPTER_REQUIRED + 明确 note，items 恒空（不伪造内容）
  7. probe_service：happy → verified；robots → suspended；403 → degraded；404 → dead；15 分钟去重
  8. health_service：5 连续失败 → 熔断打开；退避单调；RSS(40)→HTML 漂移被检出；稳定源无假漂移
 10. 每日请求预算耗尽 → 停止探测并把 PROBE_BUDGET_EXCEEDED 记进 probe_runs

SSRF 说明：`registry.fetch.assert_safe_url()` 是生产唯一入口，本测试只在**进程内**把它换成
"仅放行 127.0.0.1、其余仍走原实现"的桩（与 stage_f/run_local_http_benchmark.py:45-58 同法），
并额外断言该桩对 169.254.169.254 一类地址仍然拒绝——SSRF 规则本身没有被放宽。
"""
from __future__ import annotations

import sys
import time
from datetime import datetime, timedelta

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db import session_scope
from app.registry import adapters, health_service, identity, probe_service, service
from app.registry.fetch import (DailyRequestBudget, RequestBudget, UnsafeURLError,
                                check_scheme, is_public_ip, resolve_host)
from app.registry.models import ProbeRun, RegistrySource, ReviewQueueItem, SourceHealth
from _v06_local_server import LocalServer, html_article_body, make_pdf

API = "/api/v1/registry"
_ORG_ID = "org_v06probe"


# ============================================================ fixtures
@pytest.fixture(scope="module", autouse=True)
def _db(db):
    """确保建表完成（conftest 的 db 是 session 级，这里只是显式依赖一次）。"""
    yield db


@pytest.fixture(scope="module")
def local():
    """本地 fixture 服务器 + 只放行 loopback 的 SSRF 桩（生产实现原样保留，测完立刻还原）。"""
    from app.registry import fetch as fetch_mod

    real_assert = fetch_mod.assert_safe_url

    def _loopback_only(url: str):
        host = fetch_mod.check_scheme(url)      # 生产实现：协议/单标签/内部后缀仍照旧拒绝
        if host not in ("127.0.0.1", "localhost"):
            return real_assert(url)             # 其它目标仍走生产校验（解析并拒绝私网）
        return fetch_mod.DNSResult(host=host, ok=True, addresses=["127.0.0.1"])

    srv = LocalServer().start()
    fetch_mod.assert_safe_url = _loopback_only
    try:
        yield srv
    finally:
        fetch_mod.assert_safe_url = real_assert
        srv.stop()


@pytest.fixture(scope="module")
def sources(db):
    """建源工厂：每个用例自建 unique source_id，模块结束时统一清理（不污染共享测试库）。"""
    created: list[str] = []
    seq = {"n": 0}

    def _make(*, kind: str = "rss", endpoint: str, status: str = "verified",
              adapter_config: dict | None = None, source_id: str | None = None,
              **kw) -> str:
        # 表上有 UNIQUE(endpoint_url_key, endpoint_kind)：给每次建源加一个无害的唯一查询参数，
        # 这样多个用例可以指向同一条 fixture 路径（本地服务器忽略该参数）。
        seq["n"] += 1
        endpoint = "%s%s_u=%d" % (endpoint, "&" if "?" in endpoint else "?", seq["n"])
        sid = source_id or identity.make_id("source", endpoint, kind, str(time.perf_counter()))
        with session_scope() as s:
            org = service.ensure_organization(s, organization_id=_ORG_ID,
                                             display_name="v0.6 探测测试机构",
                                             endpoint=endpoint)
            row = RegistrySource(
                source_id=sid, organization_id=org.organization_id,
                publisher_key="pub_v06probe", publisher_name="v0.6 探测测试",
                independence_key=org.independence_key, role="primary",
                display_name="本地测试源 %s" % kind, endpoint=endpoint,
                endpoint_url_key=identity.url_key(endpoint) or endpoint,
                endpoint_kind=kind, adapter="feed_default",
                adapter_config=adapter_config, access_mode="open", status=status,
                priority_class=int(kw.pop("priority_class", 10)),
                poll_interval_minutes=int(kw.pop("poll_interval_minutes", 60)),
                enabled=bool(kw.pop("enabled", True)), max_items=60,
                request_budget_per_run=6, soft_deleted=False, **kw)
            s.add(row)
            s.flush()
            service.record_initial_status(s, sid, status)
        created.append(sid)
        return sid

    yield _make

    health_service._ensure_drift_table()
    with session_scope() as s:
        for sid in created:
            s.execute(text("DELETE FROM probe_issues WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM probe_runs WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_drift_events WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_health WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM source_status_history WHERE source_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM review_queue WHERE subject_type='source' "
                           "AND subject_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        # 测试机构也要清掉：organizations 的计数被 test_v06_registry 断言着（141 源 → 109 机构）；
        # 只有没有源再引用时才删（外键 RESTRICT）
        s.execute(text("DELETE FROM organizations WHERE organization_id=:oid "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:oid)"), {"oid": _ORG_ID})


@pytest.fixture(scope="module")
def client(local):
    """按契约把 registry_health.router 挂到最小 FastAPI 应用上（main.py 由 lead 装配）。"""
    from app.api import registry_health
    app = FastAPI()
    app.include_router(registry_health.router, prefix="/api/v1")
    with TestClient(app) as c:
        yield c


def _ctx(endpoint: str, *, config: dict | None = None, client=None,
         budget: RequestBudget | None = None, etag=None, kind="rss"):
    from app.registry import fetch as fetch_mod
    return adapters.AdapterContext(
        source_id="src_unit", endpoint_url=endpoint, config=config or {},
        http=client or fetch_mod.HttpClient(sleep=False),
        budget=budget or RequestBudget(3), etag=etag, max_items=60, kind=kind)


# ============================================================ 1. 适配器注册表
def test_adapter_registry_maps_every_kind_and_declares_degradation():
    kinds = adapters.registered_kinds()
    assert {"feed", "json", "sitemap", "html_list", "html_detail", "pdf", "js_render",
            "api_auth", "manual"} <= set(kinds)

    for kind in service.SOURCE_KINDS:            # 13 个声明 kind 全部有适配器
        adapter = adapters.adapter_for_kind(kind)
        assert adapter.kind in kinds, kind
        assert adapter.adapter_name, kind

    with pytest.raises(adapters.UnknownAdapterError) as exc:      # 未知 kind：显式报错
        adapters.adapter_for_kind("telepathy")
    assert exc.value.code == "UNKNOWN_ADAPTER_KIND"
    assert "telepathy" in str(exc.value)

    for desc in adapters.list_adapters():        # 每个适配器都声明了退化路径（manual 允许 None）
        assert "degradation_path" in desc and "runtime_available" in desc
        assert desc["degradation_path"] is not None or desc["kind"] == "manual"
    assert adapters.degradation_path("rss") == "feed_to_html_list"
    assert adapters.degradation_target("rss") == "html_list"
    assert len(adapters.kind_table()) == len(service.SOURCE_KINDS)


def test_ssrf_guard_still_rejects_internal_targets(local):
    """loopback 桩只放行 127.0.0.1；内网/云元数据地址仍按生产实现拒绝。"""
    from app.registry import fetch as fetch_mod

    assert _loopback_only_ok(local.url("/feed.xml"))
    for bad in ("http://169.254.169.254/latest/meta-data/", "http://10.1.2.3/x",
                "http://127.0.0.1.localhost/x", "file:///etc/passwd"):
        with pytest.raises(UnsafeURLError):
            fetch_mod.assert_safe_url(bad)
    assert check_scheme(local.url("/feed.xml")) == "127.0.0.1"
    assert is_public_ip("127.0.0.1") is False
    assert resolve_host("127.0.0.1").ok is True


def _loopback_only_ok(url: str) -> bool:
    from app.registry import fetch as fetch_mod
    try:
        fetch_mod.assert_safe_url(url)
        return True
    except UnsafeURLError:
        return False


# ============================================================ 2. feed 适配器
def test_feed_adapter_304_and_malformed_xml(local):
    adapter = adapters.adapter_for_kind("rss")
    res = adapter.probe(_ctx(local.url("/feed.xml")))
    assert res.ok and res.items and res.sample_count == 40
    assert res.levels["sample_obtained"] and res.levels["sample_parsed"]
    assert res.observed_format == "rss"
    cov = res.raw["feed"]["date_field_coverage"]
    assert cov["with_any_date"] > 0.9 and cov["with_published"] > 0.9
    assert res.raw["feed"]["content_field_coverage"]["with_link"] == 1.0
    assert res.etag, "服务器必须回 ETag，否则增量采集无从谈起"

    res304 = adapter.collect(_ctx(local.url("/feed.xml"), etag=res.etag))
    assert res304.ok is True and res304.not_modified is True
    assert res304.items == [] and res304.http_status == 304

    bad = adapter.probe(_ctx(local.url("/feed-malformed.xml")))
    assert bad.ok is False
    assert bad.error_type == "PARSE"
    assert bad.levels["sample_obtained"] is False
    assert any(i["code"] in ("PARSE_EMPTY", "KIND_FORMAT_MISMATCH") for i in bad.issues)


# ============================================================ 3. json 适配器
def test_json_adapter_declared_mapping(local):
    adapter = adapters.adapter_for_kind("json_api")
    cfg = {"record_path": "data.items", "title_field": "headline",
           "date_field": "published_at", "url_field": "link", "id_field": "id"}
    res = adapter.probe(_ctx(local.url("/json/mapped.json"), config=cfg, kind="json_api"))
    assert res.ok and len(res.items) == 4
    assert res.items[0].title == "Mapped record 0"
    assert res.items[0].published_at is not None
    assert res.items[0].url.endswith("/html/article-0.html")
    assert res.raw["field_coverage"]["title"] == 1.0
    assert res.levels["sample_parsed"] is True

    cfg_missing = dict(cfg, title_field="no_such_field")
    res2 = adapter.probe(_ctx(local.url("/json/mapped.json"), config=cfg_missing,
                              kind="json_api"))
    assert any(i["code"] == "FIELD_MISSING" for i in res2.issues)
    assert len(res2.items) == 4            # 记录仍被渲染（标题为空），没有抛异常
    assert res2.levels["sample_parsed"] is False


def test_json_adapter_unmapped_requires_adapter(local):
    adapter = adapters.adapter_for_kind("json_api")
    res = adapter.probe(_ctx(local.url("/json/hal.json"), config={}, kind="json_api"))
    assert res.ok is False
    assert res.error_type == "ADAPTER"
    assert res.reason_code == "ADAPTER_REQUIRED"
    assert any(i["code"] == "ADAPTER_REQUIRED" for i in res.issues)
    assert res.raw["structural_scan"]["count"] >= 0     # 扫描给了线索，但没有替人猜契约


# ============================================================ 4. html 瀑布
def test_html_adapter_list_and_detail(local):
    list_adapter = adapters.adapter_for_kind("html_list")
    res = list_adapter.probe(_ctx(local.url("/html/list.html"), kind="html_list"))
    assert res.ok and res.sample_count >= 5
    assert res.levels["sample_obtained"] and res.levels["sample_parsed"]
    assert res.raw["list_quality"]["dated_links"] >= 2
    assert res.raw["extract"]["adapter"] in ("trafilatura", "readability", "bs4_heuristic",
                                             "selector")

    detail_adapter = adapters.adapter_for_kind("html_detail")
    dres = detail_adapter.probe(_ctx(local.url("/html/article.html"), kind="html_detail"))
    assert dres.ok and dres.levels["sample_parsed"] is True
    assert dres.text_chars >= 300


def test_html_extraction_fallback_order_is_actually_exercised(monkeypatch):
    from app.registry.adapters import html as htmlmod

    body = html_article_body().decode("utf-8")

    def _fail(name):
        def _inner(*_a, **_k):
            return htmlmod.ExtractionResult(name, False, error="patched failure")
        return _inner

    # ① 显式模拟两层失败，不能依赖机器是否安装 readability。
    monkeypatch.setitem(htmlmod.EXTRACTORS, "trafilatura", _fail("trafilatura"))
    monkeypatch.setitem(htmlmod.EXTRACTORS, "readability", _fail("readability"))
    res = htmlmod.extract_content(body, "http://127.0.0.1/html/article.html")
    stages = [a["stage"] for a in res["attempts"]]
    assert stages[:3] == ["trafilatura", "readability", "bs4_heuristic"], stages
    assert res["attempts"][0]["ok"] is False
    assert res["attempts"][1]["ok"] is False
    assert res["ok"] is True and res["adapter"] == "bs4_heuristic"

    # ② 给 readability 装一个可用实现 → 第二层真的被采用（证明它排在 bs4 之前）
    monkeypatch.setitem(
        htmlmod.EXTRACTORS, "readability",
        lambda h, u="", **_k: htmlmod.ExtractionResult(
            "readability", True, text="readability 备用正文" * 40, metrics={}))
    res2 = htmlmod.extract_content(body, "http://127.0.0.1/html/article.html")
    assert res2["adapter"] == "readability"
    assert [a["stage"] for a in res2["attempts"]][:2] == ["trafilatura", "readability"]

    # ③ 前三层全失败 → selector（需配置选择器）
    monkeypatch.setitem(htmlmod.EXTRACTORS, "bs4_heuristic", _fail("bs4_heuristic"))
    monkeypatch.setitem(htmlmod.EXTRACTORS, "readability", _fail("readability"))
    res3 = htmlmod.extract_content(body, "http://127.0.0.1/html/article.html",
                                   config={"selectors": ["article"]})
    assert res3["adapter"] == "selector" and res3["ok"] is True
    assert [a["stage"] for a in res3["attempts"]] == list(htmlmod.CHAIN)

    # ④ 全失败且没有选择器 → ok=False，attempts 完整（不静默返回空正文）
    monkeypatch.setitem(htmlmod.EXTRACTORS, "selector", _fail("selector"))
    res4 = htmlmod.extract_content(body, "http://127.0.0.1/html/article.html")
    assert res4["ok"] is False and res4["text"] == ""
    assert len(res4["attempts"]) == 4


# ============================================================ 5. pdf 适配器
def test_pdf_adapter_real_fixture_and_unsupported_runtime(local, monkeypatch):
    """
    **内置兜底解析器这条路径**的回归（DEP-02 修正后）：

    v0.6.1 这里断言 `capabilities() == []`（默认"本机没装 PDF 库"），于是审计机装上
    pypdf 7.2.0 后本用例失败、卸掉又通过 —— 测试结论取决于开发者机器上偶然装了什么包。
    现在改成**显式模拟无库**（`_has` / `shutil.which` / `sys.modules` 三重打桩），
    与真实环境彻底解耦；有库/无库两个完整矩阵见 `test_v062_pdf_matrix.py`。

    本用例仍然两条都测：
      a) 真 PDF fixture（测试内现造 2 页 PDF）→ 内置兜底解析器成功抽出文本与页数；
      b) 关掉内置兜底 → reason_code=UNSUPPORTED_RUNTIME（诚实路径，不伪造正文）。
    """
    from app.registry.adapters import pdf as pdfmod

    # 只模拟"没有 PDF 库"，不假设也不依赖本机装没装（这是 DEP-02 的核心修正点）
    monkeypatch.setattr(pdfmod, "_has", lambda module: False)
    monkeypatch.setattr(pdfmod.shutil, "which", lambda name: None)
    for _mod in ("fitz", "pdfminer.high_level", "pypdf", "PyPDF2"):
        monkeypatch.setitem(sys.modules, _mod, None)
    assert pdfmod.capabilities() == [], "打桩后必须探测不到任何 PDF 库"
    data = make_pdf(["Local fixture page one 2026-03-04 public notice",
                     "Local fixture page two 2026-03-05 second page text"])
    assert data.startswith(b"%PDF-")

    got = pdfmod.extract_pdf_text(data)
    assert got.ok is True
    assert got.pages == 2
    assert got.chars > 0
    assert "Local fixture page one" in got.text_sample
    assert got.extractor == "builtin"
    assert got.date_hint == "2026-03-04"

    unsupported = pdfmod.extract_pdf_text(data, allow_builtin=False)
    assert unsupported.ok is False
    assert unsupported.reason_code == "UNSUPPORTED_RUNTIME"
    assert "PyMuPDF" in (unsupported.error or "")

    adapter = adapters.adapter_for_kind("pdf_doc")
    res = adapter.probe(_ctx(local.url("/doc.pdf"), kind="pdf_doc"))
    assert res.ok is True
    assert res.observed_format == "pdf"
    assert res.raw["pdf"]["pages"] == 2
    assert res.levels["sample_obtained"] is True
    assert any(i["code"] == "PDF_EXTRACTOR_DEGRADED" for i in res.issues)


# ============================================================ 6. js_render 适配器
def test_js_render_without_playwright_is_honest(local, monkeypatch):
    from app.registry.adapters import js_render as jsmod

    monkeypatch.setattr(jsmod, "playwright_available", lambda: False)
    assert jsmod.playwright_available() is False
    adapter = adapters.adapter_for_kind("js_render")
    res = adapter.probe(_ctx(local.url("/html/list.html"), config={"enabled": True},
                             kind="js_render"))
    assert res.ok is False
    assert res.reason_code == "ADAPTER_REQUIRED"
    assert res.items == []                                   # 绝不伪造渲染内容
    assert "Playwright" in (res.note or "")
    assert any(i["code"] == "ADAPTER_REQUIRED" for i in res.issues)
    assert res.raw["capabilities"]["playwright"] is False


# ============================================================ 7. probe_service
def test_probe_happy_path_verifies_source(local, sources):
    sid = sources(endpoint=local.url("/feed.xml?items=5"), status="candidate")
    res = probe_service.probe_source(sid, force=True)
    assert res["cached"] is False
    levels = res["result"]["levels"]
    assert levels["official_entry_reachable"] is True
    assert levels["endpoint_reachable"] is True
    assert levels["sample_obtained"] is True
    assert levels["sample_parsed"] is True
    assert levels["lts_stable"] is None, "单次探测不得声明长期稳定"
    assert res["result"]["capability_class"] == "direct"

    with session_scope() as s:
        run = s.get(ProbeRun, res["probe_run_id"])
        assert run is not None and run.source_id == sid
        assert run.schema_version == "se_v06.probe/1"
        assert run.lts_stable is None
        row = s.get(RegistrySource, sid)
        assert row.status == "verified", row.status
        assert row.observed_format == "rss"
        assert (row.legal or {}).get("robots_status") == "allowed"


def test_probe_robots_disallow_suspends(local, sources):
    sid = sources(endpoint=local.url("/feed.xml"), status="verified")
    local.set(robots="disallow")
    try:
        res = probe_service.probe_source(sid, force=True)
    finally:
        local.set(robots="allow")
    assert res["result"]["robots_status"] == "disallowed"
    assert res["result"]["failure"]["stage"] == "policy"
    assert any(i["code"] == "ROBOTS_DISALLOW" for i in res["result"]["issues"])
    with session_scope() as s:
        assert s.get(RegistrySource, sid).status == "suspended"
        assert s.get(RegistrySource, sid).legal["robots_status"] == "disallowed"
        assert s.query(ReviewQueueItem).filter(
            ReviewQueueItem.subject_id == sid,
            ReviewQueueItem.reason_code == "ROBOTS_DISALLOW").count() >= 1


def test_probe_403_degrades_and_404_kills(local, sources):
    sid403 = sources(endpoint=local.url("/forbidden"))
    res = probe_service.probe_source(sid403, force=True)
    assert res["result"]["http_status"] == 403
    assert any(i["code"] == "AUTH_REQUIRED" for i in res["result"]["issues"])
    with session_scope() as s:
        assert s.get(RegistrySource, sid403).status == "degraded"

    sid404 = sources(endpoint=local.url("/gone"))
    res2 = probe_service.probe_source(sid404, force=True)
    assert res2["result"]["http_status"] == 404
    with session_scope() as s:
        assert s.get(RegistrySource, sid404).status == "dead"


def test_probe_dedupe_cache_within_15_minutes(local, sources):
    sid = sources(endpoint=local.url("/feed.xml?items=3"))
    first = probe_service.probe_source(sid, force=True)
    hits_after_first = local.hits("/feed.xml")
    second = probe_service.probe_source(sid)          # 不 force：命中缓存
    assert second["cached"] is True
    assert second["probe_run_id"] == first["probe_run_id"]
    assert local.hits("/feed.xml") == hits_after_first, "命中缓存时不得再次发请求"

    third = probe_service.probe_source(sid, force=True)
    assert third["cached"] is False
    assert third["probe_run_id"] != first["probe_run_id"]
    assert third["result"]["requests_used"] <= 3      # 每源请求数 ≤ 3


def test_probe_batch_runs_without_network_leaks(local, sources):
    ids = [sources(endpoint=local.url("/feed.xml?items=2")),
           sources(endpoint=local.url("/sitemap.xml"), kind="sitemap")]
    out = probe_service.probe_many(ids, concurrency=2, run_kind="batch")
    assert out["summary"]["attempted"] == 2
    assert out["summary"]["failed"] == 0
    assert out["budget"]["daily"]["limit"] > 0


# ============================================================ 8. health_service
def test_breaker_opens_after_five_consecutive_failures(sources, local):
    sid = sources(endpoint=local.url("/feed.xml"))
    base = datetime(2026, 11, 1, 12, 0, 0)
    states = []
    for i in range(5):
        res = health_service.record_outcome(
            sid, ok=False, error_type="TIMEOUT", http_status=None,
            now=base + timedelta(minutes=10 * i))
        states.append(res["breaker_state"])
    assert states[:4] == ["closed"] * 4
    assert states[-1] == "open"
    with session_scope() as s:
        h = s.get(SourceHealth, sid)
        assert h.breaker_state == "open"
        assert h.consecutive_failures == 5
        assert h.next_half_open_at is not None and h.backoff_until is not None
        assert h.backoff_level >= 5

    ok = health_service.record_outcome(sid, ok=True, items=40, text_chars=3000,
                                       date_coverage=1.0, observed_format="rss",
                                       now=base + timedelta(hours=3))
    assert ok["breaker_state"] == "closed"
    assert ok["consecutive_failures"] == 0


def test_backoff_schedule_is_monotonic_and_capped():
    seq = [health_service.compute_backoff(level) for level in range(1, 12)]
    assert seq == sorted(seq), "退避必须单调不减"
    assert seq[1] > seq[0]
    cfg = health_service._cfg()
    assert seq[-1] == cfg["backoff_max_minutes"] * 60      # 封顶
    assert all(v <= cfg["backoff_max_minutes"] * 60 for v in seq)
    cool = [health_service.breaker_cooldown_seconds(i) for i in range(1, 6)]
    assert cool == sorted(cool) and cool[-1] <= cfg["breaker_max_minutes"] * 60


def test_drift_detected_on_format_switch_but_not_on_stable_source(sources, local):
    # ---- 稳定源：4 次完全相同的运行 → 不允许出现任何漂移标记（假阳性会让治理失效）
    stable = sources(endpoint=local.url("/feed.xml?items=40"))
    for i in range(4):
        health_service.record_outcome(stable, ok=True, items=40, text_chars=3400,
                                      date_coverage=1.0, observed_format="rss",
                                      now=datetime(2026, 11, 1, 8, i))
    with session_scope() as s:
        h = s.get(SourceHealth, stable)
        assert list(h.drift_flags or []) == []
        assert float(h.drift_score or 0) == 0.0
    assert health_service.drift_events(source_id=stable)["total"] == 0

    # ---- 漂移源：RSS(40 条) → HTML(4 条、无日期、正文变短)
    drift = sources(endpoint=local.url("/drift/feed.xml"), kind="rss")
    for i in range(4):
        health_service.record_outcome(drift, ok=True, items=40, text_chars=3400,
                                      date_coverage=1.0, observed_format="rss",
                                      now=datetime(2026, 11, 2, 8, i))
    first = health_service.record_outcome(drift, ok=True, items=4, text_chars=600,
                                          date_coverage=0.0, observed_format="html",
                                          kind="rss", now=datetime(2026, 11, 2, 9))
    assert first["drift"]["confirmed"] == [], "第一次只算候选（连续 2 次才确认）"
    assert set(first["drift"]["pending"]) >= {"FORMAT_CHANGED", "ITEM_COLLAPSE"}

    second = health_service.record_outcome(drift, ok=True, items=4, text_chars=600,
                                           date_coverage=0.0, observed_format="html",
                                           kind="rss", now=datetime(2026, 11, 2, 10))
    confirmed = set(second["drift"]["confirmed"])
    assert {"FORMAT_CHANGED", "ITEM_COLLAPSE", "DATE_FIELD_LOST", "TEXT_SHORTER"} <= confirmed
    assert second["drift_score"] >= 60
    assert second.get("status_changed") == "degraded"

    events = health_service.drift_events(source_id=drift, limit=50)
    kinds = {e["kind"] for e in events["items"]}
    assert {"format_change", "item_count_collapse", "date_field_lost",
            "body_length_shift"} <= kinds
    assert any(e["before"] or e["after"] for e in events["items"])
    with session_scope() as s:
        h = s.get(SourceHealth, drift)
        assert set(h.drift_flags or []) >= {"FORMAT_CHANGED", "ITEM_COLLAPSE"}
        assert s.get(RegistrySource, drift).status == "degraded"


# ============================================================ 10. 每日请求预算
def test_daily_request_budget_stops_probes_and_records_reason(local, sources):
    sid = sources(endpoint=local.url("/feed.xml?items=2"))
    daily = DailyRequestBudget(limit=2, persist=False)
    daily.take(2)                                    # 先把预算用尽
    assert daily.exhausted() is True

    hits_before = local.hits("/feed.xml")
    res = probe_service.probe_source(sid, force=True, daily=daily)
    assert res["error"]["code"] == "PROBE_BUDGET_EXCEEDED"
    assert local.hits("/feed.xml") == hits_before, "预算耗尽后不得再发任何请求"

    with session_scope() as s:
        run = s.get(ProbeRun, res["probe_run_id"])
        assert run is not None, "预算耗尽也必须留一条可审计的 probe_runs"
        assert run.failure_stage == "budget"
        assert run.failure_reason == "PROBE_BUDGET_EXCEEDED"
        assert run.sample_obtained is False

    # 半途耗尽：第 2 次请求被拦住 → 探测失败但进程不崩、原因可追溯
    daily2 = DailyRequestBudget(limit=1, persist=False)
    res2 = probe_service.probe_source(sid, force=True, daily=daily2)
    assert daily2.used >= 1
    assert (res2.get("result") or {}).get("levels", {}).get("sample_parsed") is not True


def test_per_source_request_budget_never_exceeded(local, sources):
    sid = sources(endpoint=local.url("/html/list.html"), kind="html_list")
    before = local.hits("/html")
    res = probe_service.probe_source(sid, force=True, requests_budget=3)
    used = local.hits("/html") - before
    assert used <= 3, "每源探测不得超过 3 次请求（robots + 入口 + 详情）"
    assert res["result"]["requests_used"] <= 3


# ============================================================ §4/§5 API
def test_health_api_overview_drift_and_probe(client, local, sources):
    sid = sources(endpoint=local.url("/feed.xml?items=4"))
    r = client.post("%s/sources/%s/probe" % (API, sid), params={"force": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["cached"] is False
    assert set(body["result"]["levels"]) == {"official_entry_reachable", "endpoint_reachable",
                                             "sample_obtained", "sample_parsed", "lts_stable"}
    assert isinstance(body["probe_run_id"], int)

    again = client.post("%s/sources/%s/probe" % (API, sid))
    assert again.status_code == 200 and again.json()["cached"] is True
    strict = client.post("%s/sources/%s/probe" % (API, sid), params={"strict": "true"})
    assert strict.status_code == 429
    assert strict.json()["error"]["code"] == "PROBE_RATE_LIMITED"

    missing = client.post("%s/sources/src_does_not_exist/probe" % API)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SOURCE_NOT_FOUND"

    ov = client.get("%s/health/overview" % API)
    assert ov.status_code == 200
    ov_body = ov.json()
    for key in ("generated_at", "totals", "by_domain_category", "by_organization",
                "top_failures", "drift_open"):
        assert key in ov_body, key
    assert set(ov_body["totals"]) >= {"sources", "healthy", "degraded", "suspended",
                                     "dead", "probing"}
    assert ov_body["totals"]["sources"] >= 1

    dr = client.get("%s/health/drift" % API, params={"source_id": sid, "limit": 10})
    assert dr.status_code == 200
    assert dr.json()["total"] == 0
    assert client.get("%s/health/drift" % API, params={"since": "not-a-date"}).status_code == 422
