"""
tests/test_v06_1_adapters.py —— v0.6.1 采集适配器离线回归（全部不发网络请求）

语料来源（真实抓取，见 `research/v0.6.1/adapter_samples/requests.jsonl`）：
  * `ecb_sdmx_ml.xml` / `ecb_sdmx_json.json` —— ECB `EXR/D.USD.EUR.SP00.A`，2026-11-29 抓取；
  * `eurostat_jsonstat.json` —— Eurostat `nama_10_gdp`（geo=DE&time=2023&format=JSON）；
  * `worldbank_indicator.json` —— World Bank `NY.GDP.MKTP.CD`（`[meta,[rows]]` 数组套数组）；
  * `github_flask_releases_rest.json` —— `api.github.com/repos/pallets/flask/releases`；
  * `github_flask_releases_atom_fixture.atom` —— **结构真实、字节非抓取**（github.com 出口超时，
    详见文件头注释），仅用于验证 atom 解析路径。

覆盖：json_generic（嵌套/数组套数组/别名/分页/时间格式/缺字段/溯源/单位周期）、
sdmx（三形态解析 + 三个 reason_code + "不作为正文"）、github_releases、changelog_diff 三态、
多语言编码与日期、map 接入与降级路径。
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from app.registry import adapters, service
from app.registry.adapters import (changelog_diff, github_releases, html, json_generic, sdmx)
from app.registry.adapters.base import AdapterContext
from app.registry.fetch import FetchOutcome, RequestBudget, BudgetExhausted

SAMPLES = Path(__file__).resolve().parents[2] / "research" / "v0.6.1" / "adapter_samples"
NOW = datetime(2026, 11, 29, 12, 0, tzinfo=timezone.utc)


# ============================================================ 工具
def sample(name: str) -> bytes:
    path = SAMPLES / name
    if not path.exists():                       # 语料缺失时跳过而不是伪装通过
        pytest.skip("缺少存档样本 %s（research/v0.6.1/adapter_samples/）" % name)
    return path.read_bytes()


class FakeHttp:
    """最小 HttpClient 替身：按 URL 返回预置响应，并记录请求过的 URL。"""

    def __init__(self, body: bytes = b"", ctype: str = "text/html; charset=utf-8",
                 routes: dict | None = None):
        self.body = body
        self.ctype = ctype
        self.routes = routes or {}
        self.calls: list[str] = []
        self.budget = None

    def get(self, url, *, etag=None, last_modified=None, extra_headers=None, accept=None):
        if self.budget is not None:
            try:
                self.budget.take()
            except BudgetExhausted:
                return FetchOutcome(requested_url=url, error_type="REQUEST_BUDGET", reason_code="REQUEST_BUDGET")
        self.calls.append(url)
        body, ctype = self.routes.get(url, (self.body, self.ctype))
        return FetchOutcome(requested_url=url, final_url=url, ok=True, status=200,
                            headers={"content-type": ctype}, content=body,
                            content_type=ctype, bytes_received=len(body), attempts=1,
                            total_ms=1, etag=None, last_modified=None)


def _ctx(url: str, config: dict, http: FakeHttp, *, cursor: str | None = None,
         budget: int = 3, max_items: int = 60, kind: str = "json_api") -> AdapterContext:
    return AdapterContext(source_id="src_test", endpoint_url=url, config=config, http=http,
                          budget=RequestBudget(budget), cursor=cursor, max_items=max_items,
                          now=NOW, kind=kind)


# ============================================================ 1. json_generic
def test_json_array_in_array_explicit_and_auto_unwrap():
    """World Bank `[meta,[rows]]`：显式 `$[1]` 与"唯一候选自动解包"都要能取到记录。"""
    data = sample("worldbank_indicator.json")
    cfg = {"record_path": "$[1]", "title_field": "indicator.value",
           "date_field": "date", "id_field": "indicator.id", "unit_field": "unit"}
    res = json_generic.ADAPTER.probe(_ctx("https://api.worldbank.org/v2/x", cfg,
                                          FakeHttp(data, "application/json")))
    assert res.ok and len(res.items) == 3
    assert res.items[0].title == "GDP (current US$)"
    assert res.items[0].published_at is not None            # "2025" → 2025-01-01（年精度）
    assert res.items[0].published_at.year == 2025

    # 不声明 record_path：根是数组套数组 → 按唯一候选解包，并留下可审计的 issue
    cfg2 = {"title_field": "indicator.value", "date_field": "date"}
    res2 = json_generic.ADAPTER.probe(_ctx("https://api.worldbank.org/v2/x", cfg2,
                                            FakeHttp(data, "application/json")))
    assert res2.ok and len(res2.items) == 3
    assert res2.raw["auto_unwrapped_path"] == "$[1]"
    assert any(i["code"] == "RECORD_ARRAY_UNWRAPPED" for i in res2.issues)


def test_json_dot_path_aliases_record_nested_and_raw_provenance():
    """点号嵌套路径 + 字段别名列表 + 记录内再嵌套 + `raw["record"]` 溯源。"""
    payload = json.dumps({"response": {"results": {"result": [
        {"metadata": {"title": "Nested A"}, "title_s": "alias A", "producedDate_s": "2026-11-01",
         "uri_s": "https://x/1", "unit": "USD", "period": "2026M11"},
        {"metadata": {"title": "Nested B"}, "name": "alias B", "producedDate_s": "2026-11-02",
         "uri_s": "https://x/2"},
    ]}}}).encode()
    cfg = {"record_path": "$.response.results.result",
           "title_field": ["title_s", "name", "metadata.title"],
           "date_field": "producedDate_s", "url_field": "uri_s", "id_field": "uri_s",
           "unit_field": "unit", "period_field": "period"}
    res = json_generic.ADAPTER.probe(_ctx("https://x/api", cfg,
                                          FakeHttp(payload, "application/json")))
    assert res.ok and len(res.items) == 2
    assert [i.title for i in res.items] == ["alias A", "alias B"]     # 别名按声明顺序命中
    # 记录内嵌套路径单独可用（第 3 个别名没有机会被用到时也要能直取）
    assert json_generic._record_field({"metadata": {"title": "deep"}}, "metadata.title") == "deep"
    assert json_generic.pluck({"a": {"b": [{"c": 7}]}}, "$.a.b[0].c") == 7
    # 溯源：原始记录随条目落库（裁剪后），不是只有键名
    assert res.items[0].raw["record"]["metadata"] == {"title": "Nested A"}
    assert res.items[0].raw["record_keys"]
    # 单位/周期透传
    assert res.items[0].raw["unit"] == "USD" and res.items[0].raw["period"] == "2026M11"
    assert res.raw["passthrough"]["unit_coverage"] == 0.5


def test_json_pagination_offset_stops_at_budget():
    """offset 分页：按预算上限取页；预算耗尽时停在已取页并记原因（不超发请求）。"""
    page1 = json.dumps({"data": {"items": [{"title": "p1-a", "date": "2026-11-01",
                                            "url": "https://x/1"}]}}).encode()
    page2 = json.dumps({"data": {"items": [{"title": "p2-a", "date": "2026-11-02",
                                            "url": "https://x/2"}]}}).encode()
    base = "https://x/api?limit=1"
    http = FakeHttp(routes={base: (page1, "application/json"),
                            base + "&offset=1": (page2, "application/json")})
    cfg = {"record_path": "data.items", "title_field": "title", "date_field": "date",
           "url_field": "url", "id_field": "url",
           "pagination": {"kind": "offset", "param": "offset", "page_size": 1, "max_pages": 3}}
    res = json_generic.ADAPTER.probe(_ctx(base, cfg, http, budget=2))
    assert res.ok
    assert [i.title for i in res.items] == ["p1-a", "p2-a"]
    assert res.raw["pagination"]["pages_fetched"] == 2
    assert res.raw["pagination"]["stop_reason"] == "REQUEST_BUDGET"
    assert len(http.calls) == 2                     # 预算 2 次：入口 1 + 第 2 页 1


def test_json_date_formats_iso_epoch_yyyymmdd_custom():
    """四种声明式时间格式都能解析；非法日期只记 issue，不填采集时间。"""
    payload = json.dumps({"items": [
        {"title": "iso", "d": "2026-11-29T10:30:00Z", "u": "https://x/1"},
        {"title": "epoch", "d": 1796000000, "u": "https://x/2"},
        {"title": "yyyymmdd", "d": "20261129", "u": "https://x/3"},
        {"title": "custom", "d": "29/11/2026", "u": "https://x/4"},
        {"title": "bad", "d": "not-a-date", "u": "https://x/5"},
    ]}).encode()
    base = {"record_path": "items", "title_field": "title", "date_field": "d", "url_field": "u"}
    res = json_generic.ADAPTER.probe(_ctx("https://x/a", dict(base, date_format="iso"),
                                          FakeHttp(payload, "application/json")))
    assert res.items[0].published_at.isoformat().startswith("2026-11-29T10:30")
    res = json_generic.ADAPTER.probe(_ctx("https://x/a", dict(base, date_format="epoch"),
                                          FakeHttp(payload, "application/json")))
    assert res.items[0].published_at is None            # 第 1 条不是 epoch，不算失败
    assert res.items[1].published_at.year >= 2026
    res = json_generic.ADAPTER.probe(_ctx("https://x/a", dict(base, date_format="yyyymmdd"),
                                          FakeHttp(payload, "application/json")))
    assert res.items[2].published_at.date().isoformat() == "2026-11-29"
    res = json_generic.ADAPTER.probe(_ctx("https://x/a",
                                          dict(base, date_format="custom:%d/%m/%Y"),
                                          FakeHttp(payload, "application/json")))
    assert res.items[3].published_at.date().isoformat() == "2026-11-29"
    assert any(i["code"] == "DATE_PARSE_FAILED" for i in res.issues)


def test_json_missing_fields_produce_issues_not_crash():
    """缺字段只产 issue，条目照常渲染（与既有契约一致，不新增崩溃路径）。"""
    payload = json.dumps({"items": [{"headline": "只有标题"}, {"id": "no-title"}]}).encode()
    cfg = {"record_path": "items", "title_field": "headline", "date_field": "pub",
           "url_field": "link", "id_field": "id"}
    res = json_generic.ADAPTER.probe(_ctx("https://x/a", cfg,
                                          FakeHttp(payload, "application/json")))
    codes = {i["code"] for i in res.issues}
    assert "FIELD_MISSING" in codes
    assert res.items and res.error_type in (None, "PARSE")


# ============================================================ 2. sdmx
def test_sdmx_json_real_sample_yields_data_point():
    """ECB SDMX-JSON：value/period/unit/status 全部非空，且来源可追溯。"""
    data = sample("ecb_sdmx_json.json")
    ctx = _ctx("https://data-api.ecb.europa.eu/service/data/EXR", {},
               FakeHttp(data, "application/vnd.sdmx.data+json;version=1.0.0-wd"),
               kind="sdmx")
    res = sdmx.ADAPTER.probe(ctx)
    assert res.ok and len(res.items) >= 1
    point = res.items[0]
    assert point.raw["value"] == pytest.approx(1.0956)
    assert point.raw["period"] == "2024-01-02"
    assert point.raw["unit"] and "USD" in point.raw["unit"]
    assert point.raw["status"] == "A"
    assert point.raw["source_url"].startswith("https://data-api.ecb.europa.eu")
    assert point.raw["retrieved_at"].startswith("2026-11-29")
    # 维度按代码而不是下标保留（可读、可做主键）
    assert point.raw["series_key"]["CURRENCY"] == "USD"
    assert point.raw["indicator"] == "Exchange Rates"
    assert res.raw["extractor"] == "sdmx_native"
    assert res.raw["html_extractor_used"] is False


def test_sdmx_ml_real_sample_and_never_html_extracted():
    """ECB SDMX-ML 2.1：解析出数据点；并且**不会**被当作正文交给 HTML 提取器。"""
    data = sample("ecb_sdmx_ml.xml")
    ctype = "application/vnd.sdmx.genericdata+xml;version=2.1"
    res = sdmx.ADAPTER.probe(_ctx("https://data-api.ecb.europa.eu/service/data/EXR", {},
                                   FakeHttp(data, ctype), kind="sdmx"))
    assert res.ok and len(res.items) == 1
    assert res.items[0].raw["value"] == pytest.approx(1.0956)
    assert res.items[0].raw["period"] == "2024-01-02"
    assert res.items[0].raw["status"] == "A"
    assert "extract" not in res.raw                       # 没跑正文瀑布
    assert res.raw["html_extractor_used"] is False

    # 同一段字节投给 HTML 适配器 → 明确拒绝（SDMX_REQUIRES_ADAPTER），不产出"正文"
    guard = html._sdmx_guard(data, ctype)
    assert guard is not None and guard.reason_code == html.SDMX_GUARD_REASON
    assert guard.raw["html_extractor_used"] is False
    assert guard.raw["degrade_to"] == "sdmx"
    # 讲 SDMX 的普通 HTML 文档页不受影响（不误杀）
    doc = b"<!doctype html><html><body><h1>SDMX API docs</h1><p>genericdata</p></body></html>"
    assert html._sdmx_guard(doc, "text/html") is None


def test_sdmx_jsonstat_real_sample_has_unit_status_published():
    """Eurostat JSON-stat 2.0：维度还原出 indicator/geo/period + 单位 + 修订状态 + 发布时间。"""
    data = sample("eurostat_jsonstat.json")
    res = sdmx.ADAPTER.probe(_ctx("https://ec.europa.eu/eurostat/api/dissemination/statistics",
                                   {"max_points": 20}, FakeHttp(data, "application/json"),
                                   kind="sdmx", max_items=20))
    assert res.ok and len(res.items) == 20
    point = res.items[0].raw
    assert point["indicator"] and point["geo"] == "Germany" and point["period"] == "2023"
    assert isinstance(point["value"], float)
    assert point["unit"]
    assert point["status"] == "p"                     # 临时值
    assert point["revision_flag"] is True             # p 属"非最终值"
    assert point["published_at"].startswith("2026-11-27")
    assert res.raw["sdmx"]["structure"]["time_dim"] == "time"


def test_sdmx_ml_structure_specific_3x_attributes():
    """SDMX-ML StructureSpecific（3.0 形态：维度与观测值是元素属性）也要能解析。"""
    xml = b"""<?xml version="1.0" encoding="UTF-8"?>
    <mes:StructureSpecificData xmlns:mes="http://www.sdmx.org/resources/sdmxml/schemas/v3_0/message"
        xmlns:data="http://www.sdmx.org/resources/sdmxml/schemas/v3_0/data/structurespecific">
      <mes:Header><mes:Prepared>2026-11-20T08:00:00Z</mes:Prepared></mes:Header>
      <mes:DataSet>
        <Series FREQ="A" REF_AREA="DE" INDICATOR="GDP">
          <Obs TIME_PERIOD="2024" OBS_VALUE="43210.5" OBS_STATUS="E" UNIT_MEASURE="EUR"/>
        </Series>
      </mes:DataSet>
    </mes:StructureSpecificData>"""
    parsed = sdmx.parse_sdmx_ml(xml, source_url="https://example/sdmx")
    assert parsed.ok and len(parsed.points) == 1
    p = parsed.points[0]
    assert p.period == "2024" and p.geo == "DE" and p.indicator == "GDP"
    assert p.value == pytest.approx(43210.5) and p.unit == "EUR"
    assert p.status == "E" and p.revision_flag is True       # E = 估计值（非最终）


def test_sdmx_reason_codes_no_data_parse_error_unknown_dimension():
    """三个失败原因码各一例（都不抛异常，都带 reason_code）。"""
    # ① SDMX_NO_DATA：结构完整但没有任何观测
    empty = json.dumps({"dataSets": [{"series": {}}],
                        "structure": {"dimensions": {"observation": [
                            {"id": "TIME_PERIOD", "role": "time", "values": []}]}}}).encode()
    res = sdmx.ADAPTER.probe(_ctx("https://x/sdmx", {}, FakeHttp(empty, "application/json"),
                                   kind="sdmx"))
    assert res.ok is False and res.reason_code == "SDMX_NO_DATA"

    # ② SDMX_PARSE_ERROR：不是统计载荷 / 结构不可读
    res = sdmx.ADAPTER.probe(_ctx("https://x/sdmx", {},
                                   FakeHttp(b'{"hello": "world"}', "application/json"),
                                   kind="sdmx"))
    assert res.ok is False and res.reason_code == "SDMX_PARSE_ERROR"
    res = sdmx.ADAPTER.probe(_ctx("https://x/sdmx", {},
                                   FakeHttp(b"<html><body>not sdmx</body></html>",
                                            "text/html"), kind="sdmx"))
    assert res.ok is False and res.reason_code == "SDMX_PARSE_ERROR"

    # ③ SDMX_UNKNOWN_DIMENSION：识别不出时间维（period 是数据点主键，缺它无法定身份）
    no_time = json.dumps({"dataSets": [{"series": {"0": {"observations": {"0": [1.0]}}}}],
                          "structure": {"dimensions": {"series": [
                              {"id": "GEO", "values": [{"id": "DE"}]}],
                              "observation": [{"id": "SOMETHING", "values": [{"id": "x"}]}]}}}).encode()
    res = sdmx.ADAPTER.probe(_ctx("https://x/sdmx", {}, FakeHttp(no_time, "application/json"),
                                   kind="sdmx"))
    assert res.ok is False and res.reason_code == "SDMX_UNKNOWN_DIMENSION"


def test_json_adapter_delegates_stats_payload_instead_of_rendering_articles():
    """声明 json_api 的统计源：自动分流成数据点，而不是渲染成"一条文章"。"""
    data = sample("eurostat_jsonstat.json")
    res = json_generic.ADAPTER.probe(_ctx("https://ec.europa.eu/eurostat/api/x", {},
                                          FakeHttp(data, "application/json"), max_items=5,
                                          kind="json_api"))
    assert res.ok
    assert res.raw["delegated_from"] == "json_generic"
    assert res.raw["stats_format"] == "jsonstat"
    assert all("value" in i.raw for i in res.items)         # 数据点语义，不是文章字段
    assert any(i["code"] == "STATS_PAYLOAD" for i in res.issues)


# ============================================================ 3. github_releases
def test_github_releases_rest_real_sample():
    """真实 REST 响应：tag / published_at / prerelease / body 摘要 / repo 全部到位。"""
    data = sample("github_flask_releases_rest.json")
    res = github_releases.ADAPTER.probe(
        _ctx("https://api.github.com/repos/pallets/flask/releases", {},
             FakeHttp(data, "application/json"), kind="atom", max_items=10))
    assert res.ok and len(res.items) == 3
    assert res.raw["channel"] == "rest" and res.raw["repo"] == "pallets/flask"
    first = res.items[0]
    assert first.raw["tag"] == "3.1.3"
    assert first.published_at is not None and first.published_at.year == 2026
    assert first.raw["prerelease"] is False and first.raw["prerelease_known"] is True
    assert first.summary.startswith("This is the Flask 3.1.3")
    assert first.url.endswith("/releases/tag/3.1.3")


def test_github_releases_atom_path_does_not_guess_prerelease():
    """atom 通道：解析 tag/时间；`prerelease` 明确记 None（不按标题猜 -rc/-beta）。"""
    data = sample("github_flask_releases_atom_fixture.atom")
    res = github_releases.ADAPTER.probe(
        _ctx("https://github.com/pallets/flask/releases", {},
             FakeHttp(data, "application/atom+xml"), kind="atom"))
    assert res.ok
    assert res.raw["channel"] == "atom"
    assert [i.raw["tag"] for i in res.items] == ["3.1.3", "3.1.2", "3.1.1"]
    assert res.items[0].published_at is not None
    assert res.items[0].raw["prerelease"] is None
    assert res.items[0].raw["prerelease_known"] is False
    assert any(i["code"] == "PRERELEASE_UNKNOWN" for i in res.issues)


def test_github_releases_repo_parsing_and_config_validation():
    assert github_releases.parse_repo("https://github.com/vllm-project/vllm/releases") \
        == "vllm-project/vllm"
    assert github_releases.parse_repo("https://github.com/pytorch/pytorch") == "pytorch/pytorch"
    assert github_releases.parse_repo("https://api.github.com/repos/pallets/flask/releases") \
        == "pallets/flask"
    assert github_releases.parse_repo("https://example.com/a/b") is None
    assert github_releases.ADAPTER.validate_config({"repo": "not-a-repo"})
    res = github_releases.ADAPTER.probe(_ctx("https://example.com/a/b", {},
                                              FakeHttp(b"", "text/plain"), kind="atom"))
    assert res.ok is False and res.reason_code == "REPO_NOT_RESOLVED"


# ============================================================ 4. changelog_diff
CHANGELOG_V1 = """<html><head><title>Changelog</title></head><body><main><article>
<h1>API Changelog</h1>
<h2>2026-11-20 · v1.4.0</h2>
<p>Added the Responses API with structured outputs support for all models.</p>
<p>Deprecated the legacy completions endpoint, migration guide published.</p>
<h2>2026-11-01 · v1.3.2</h2>
<p>Fixed a bug in prompt caching that caused a 502 error for very long prompts.</p>
<p>Improved latency by 12 percent for cached requests under load.</p>
</article></main></body></html>"""

CHANGELOG_V2 = CHANGELOG_V1.replace(
    "<h2>2026-11-20 · v1.4.0</h2>",
    "<h2>2026-11-28 · v1.5.0</h2>\n<p>Introduced the Agents API with tool orchestration.</p>\n"
    "<h2>2026-11-20 · v1.4.0</h2>")


def _changelog_run(body: str, cursor: str | None = None, *, budget: int = 3):
    ctx = _ctx("https://developers.openai.com/api/docs/changelog",
               {"min_chars": 80, "excerpt_lines": 5},
               FakeHttp(body.encode("utf-8"), "text/html; charset=utf-8"),
               cursor=cursor, kind="html_detail", budget=budget)
    return changelog_diff.ADAPTER.probe(ctx)


def test_changelog_diff_three_states():
    """首抓 → 无变化 → 有变化：三态语义正确，且每次最多 1 条记录。"""
    first = _changelog_run(CHANGELOG_V1)
    assert first.ok and len(first.items) == 1               # 首抓：1 条基线记录
    assert first.items[0].raw["mode"] == "baseline"
    assert first.items[0].raw["after_excerpt"]             # 有"当前片段"
    assert first.cursor and len(first.cursor) <= 300        # 游标能落 String(300)
    assert len(first.cursor) <= changelog_diff.MAX_CURSOR_CHARS

    same = _changelog_run(CHANGELOG_V1, cursor=first.cursor)
    assert same.ok and same.items == []
    assert same.not_modified is True and same.note == "unchanged"
    assert same.levels["sample_parsed"] is True             # 页面确实解析成功，不是塌陷

    changed = _changelog_run(CHANGELOG_V2, cursor=first.cursor)
    assert changed.ok and len(changed.items) == 1           # 变化时**只**产出 1 条
    item = changed.items[0]
    assert item.raw["changed"] is True
    assert item.raw["chars_delta"] > 0
    assert "2026-11-28 · v1.5.0" in " ".join(item.raw["added_lines"])
    assert item.raw["before_excerpt"] and item.raw["after_excerpt"]   # 前后片段都在
    assert item.raw["before_excerpt"][1] == "2026-11-20 · v1.4.0"
    assert item.raw["after_excerpt"][1] == "2026-11-28 · v1.5.0"
    assert item.raw["first_change_line"] == 1
    assert changed.cursor != first.cursor                   # 游标推进
    assert "更新日志变更" in item.title


def test_changelog_diff_removed_line_detected_from_cursor_window():
    """
    删除行：**落在游标窗口内**的旧行在新页面里检不到 → 报为 removed 并带原文。

    窗口之外的移动只能看 `chars_delta`（游标列 String(300) 放不下整页行表，
    这是本适配器的已知边界，已在模块 docstring 与 `raw["changelog"]` 里说明）。
    """
    first = _changelog_run(CHANGELOG_V1)
    shrunk = CHANGELOG_V1.replace(
        "<p>Deprecated the legacy completions endpoint, migration guide published.</p>", "")
    res = _changelog_run(shrunk, cursor=first.cursor)
    assert res.ok and len(res.items) == 1
    assert res.items[0].raw["chars_delta"] < 0
    # 游标里的行文本按容量截断（实测约 20 字符），所以用前缀匹配而不是全文匹配
    assert any(line.startswith("Deprecated the") for line in res.items[0].raw["removed_lines"])


def test_changelog_diff_ignores_yaml_metadata_header_and_needs_no_db():
    """trafilatura 的 YAML 头不参与指纹（否则"无变化"永远判不中）；状态只在 cursor 里。"""
    res = _changelog_run(CHANGELOG_V1)
    text = res.raw["extract"]
    assert text["adapter"] in ("trafilatura", "readability", "bs4_heuristic", "selector")
    assert not any(line.startswith("fingerprint:") for line in res.items[0].raw["after_excerpt"])
    # 游标是自包含字符串，不含对象/库句柄（纯 JSON）
    assert json.loads(res.cursor)["v"] == 1


# ============================================================ 5. 多语言编码与日期
def test_html_decode_chain_multilang_no_mojibake():
    """ja/ko/fr/de/es 页面按真实编码解出正确文本（不产生替换符或 mojibake）。"""
    cases = [
        ("euc-jp", "<html><body><p>2026年11月29日 発表</p></body></html>", "2026年11月29日"),
        ("shift_jis", "<html><body><p>2026年11月29日 更新</p></body></html>", "2026年11月29日"),
        ("euc-kr", "<html><body><p>2026년 11월 29일 보도자료</p></body></html>", "11월 29일"),
        ("cp1252", "<html><body><p>Grüße für März 2026 – Straße</p></body></html>", "Grüße"),
        ("utf-8", "<html><body><p>Révision du 29 novembre 2026</p></body></html>", "novembre"),
        ("utf-8", "<html><body><p>Actualización del 29 de noviembre de 2026</p></body></html>",
         "noviembre"),
    ]
    for enc, source, must_contain in cases:
        text, used, evidence = html.decode_html_bytes(source.encode(enc), "text/html")
        assert must_contain in text, (enc, used, text[:80])
        assert "\ufffd" not in text
        assert evidence and any(e.startswith("picked=") for e in evidence)


def test_localized_date_formats_at_least_eight():
    """≥8 种日期排版：中日韩 + 欧洲长月名 + 点分/斜杠 + ISO。"""
    cases = {
        "2026年11月29日": "2026-11-29",
        "2026年11月29日(日) 10時30分": "2026-11-29",
        "2026년 11월 29일": "2026-11-29",
        "29 Nov 2026": "2026-11-29",
        "Nov 29, 2026": "2026-11-29",
        "2026.11.29": "2026-11-29",
        "29.11.2026": "2026-11-29",
        "2026/11/29": "2026-11-29",
        "29/11/2026": "2026-11-29",
        "29 novembre 2026": "2026-11-29",
        "29. November 2026": "2026-11-29",
        "29 de noviembre de 2026": "2026-11-29",
        "2026-11-29": "2026-11-29",
        "2026-11-29T10:30:00Z": "2026-11-29",
    }
    for text, expected in cases.items():
        got = html.parse_localized_date(text)
        assert got is not None, text
        assert got["date"].date().isoformat() == expected, (text, got)
    # 时分在日式排版里要保真
    detail = html.parse_localized_date("2026年11月29日(日) 10時30分")
    assert (detail["date"].hour, detail["date"].minute) == (10, 30)
    # 歧义格式显式标注（不静默替人决定 日月顺序）
    assert html.parse_localized_date("05/11/2026")["ambiguous"] is True
    assert html.parse_localized_date("没有日期的正文") is None


def test_html_extract_date_uses_multilang_fallback():
    """仓内日期瀑布取不到时，多语言文本兜底仍能给出日期（并标出来源）。"""
    page = ("<html><head><title>t</title></head><body><p>公表日：29 novembre 2026</p>"
            "<p>" + "本文" * 200 + "</p></body></html>")
    info = html.extract_date(page, "https://example.fr/news")
    assert info["date"] is not None


# ============================================================ 6. map / 注册表接入
def test_map_wires_new_adapters_with_degradation_paths():
    """新适配器可被 kind 解析；退化路径按 SDMX→JSON→HTML、changelog_diff→html_detail 声明。"""
    kinds = adapters.registered_kinds()
    assert {"sdmx", "github_releases", "changelog_diff"} <= set(kinds)
    for kind in ("sdmx", "github_releases", "changelog_diff"):
        adapter = adapters.adapter_for_kind(kind)       # 直接按适配器 kind 取
        assert adapter.kind == kind and adapter.degradation_path

    assert adapters.degradation_path("sdmx") == "sdmx_to_json"
    assert adapters.degradation_target("sdmx") == "json"
    assert adapters.degradation_target("json") == "html_list"      # sdmx → json → html_list
    assert adapters.degradation_target("changelog_diff") == "html_detail"
    assert adapters.degradation_target("github_releases") == "feed"

    # v0.6.1：新增 3 个可声明 kind（sdmx / github_releases / changelog_diff），
    # 由 lead 侧在 service.SOURCE_KINDS + import_service.KIND_COMPAT + ADAPTER_NAMES 单点登记后，
    # 表长从 13 变为 16；两边必须始终一致（否则导入会写入调度器不认识的值）。
    assert len(adapters.kind_table()) == len(service.SOURCE_KINDS) == 16
    rows = {r["adapter"]: r for r in adapters.adapter_table()}
    # lead 侧已把这三个 kind 登记为可声明值（service.SOURCE_KINDS），因此现在可选
    assert rows["sdmx"]["selectable_as_endpoint_kind"] is True
    assert rows["json"]["selectable_as_endpoint_kind"] is True


def test_map_recommend_adapter_from_delivery_metadata():
    """按交付表 content_types / URL 主机推荐适配器（只建议，不改配置）。"""
    assert adapters.recommend_adapter(["sdmx_api"])["adapter"] == "sdmx"
    assert adapters.recommend_adapter(["api_updates"])["adapter"] == "changelog_diff"
    assert adapters.recommend_adapter(["json_api"])["adapter"] == "json"
    github = adapters.recommend_adapter(["releases"], "https://github.com/QwenLM/qwen-code/releases")
    assert github["adapter"] == "github_releases" and github["reason"] == "url_host=github.com"
    assert adapters.recommend_adapter([], "https://example.com/x")["adapter"] is None
    assert set(adapters.EXTRA_ADAPTER_KINDS) == {"sdmx", "github_releases", "changelog_diff"}


def test_all_adapters_declare_degradation_and_runtime_availability():
    """所有已注册适配器都声明了退化路径与运行时可用性（治理层判断依据）。"""
    for desc in adapters.list_adapters():
        assert "degradation_path" in desc and "runtime_available" in desc
        assert desc["degradation_path"] is not None or desc["kind"] == "manual"
