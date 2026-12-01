"""
test_v06_registry.py —— v0.6 信源注册中心回归测试

覆盖范围（与任务书 9 条一一对应）：
  1. 身份原语与 `se_v06` 参考实现**逐值对拍**（normalize_url / url_key / make_id / 计数 / 质量分）；
  2. 07 交付物（141 条真实源）dry-run → commit → 重跑幂等；
  3. 08 CSV 交付物走同一套校验，结论一致；
  4. 状态机白名单（含 verified → probed 必须 409）；
  5. 独立性汇总与 `se_v06.registry.inflation_report` 同口径；
  6. 列表过滤/分面/分页 + 详情块 + PATCH；
  7. 复核队列（种子问题 → 处理 → 汇总变化）；
  8. 导出 CSV 带 UTF-8 BOM 且行数完整；
  9. `create_all()` 在全新库与“v0.5 旧库”上均可重复执行。

为什么 API 用自建 TestClient 而不是 conftest 的 `client`：
`main.py` 的路由装配由 lead 负责（本模块不得修改 main.py）。为了让本测试不依赖
“lead 是否已经 include_router”，这里按契约把 `app.api.registry.router` 挂到
一个最小 FastAPI 应用上，前缀与正式环境一致（`/api/v1`）。DB 仍用 conftest 的临时库。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text

from app.db import session_scope
from app.registry import identity, import_service, service
from app.registry.models import (Organization, ProbeRun, RegistrySource, ReviewQueueItem,
                                 SourceGroup, SourceStatusHistory)

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs" / "v0.6" / "source_engineering"
SEED_JSON = DOCS / "07_VALIDATED_EXPERIMENTAL_SOURCES.json"
SEED_CSV = DOCS / "08_VALIDATED_EXPERIMENTAL_SOURCES.csv"
REF_SRC = ROOT / "research" / "v0.6" / "source_engineering" / "src"

API = "/api/v1/registry"


# ---------------------------------------------------------------- fixtures
@pytest.fixture(scope="module")
def isolated_registry_db(db, tmp_path_factory):
    """The 141-source import contract needs an empty registry, not prior modules' fixtures."""
    from sqlalchemy.orm import sessionmaker
    from app import db as db_module
    from app.config import settings
    from app.internal import schema
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(settings, "db_path", tmp_path_factory.mktemp("registry_module") / "registry.db")
        engine = db_module._make_engine()
        patch.setattr(db_module, "engine", engine)
        patch.setattr(db_module, "SessionLocal", sessionmaker(bind=engine, autoflush=False, expire_on_commit=False))
        patch.setattr(schema, "engine", engine)
        schema.create_all()
        schema.ensure_defaults()
        try:
            yield
        finally:
            engine.dispose()


@pytest.fixture(scope="module")
def client(isolated_registry_db) -> TestClient:
    from app.api import registry as registry_api
    app = FastAPI()
    app.include_router(registry_api.router, prefix="/api/v1")
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="module")
def seed_records() -> list[dict]:
    return import_service.load_records(SEED_JSON.read_text(encoding="utf-8-sig"), "json")


@pytest.fixture(scope="module")
def imported(client, seed_records) -> dict:
    """一次性完成 dry-run + commit，后续用例共享这批真实数据。"""
    payload = SEED_JSON.read_text(encoding="utf-8-sig")
    dry = client.post("%s/import/dry-run" % API,
                      json={"format": "json", "content": payload, "mode": "merge"})
    assert dry.status_code == 200, dry.text
    dry_body = dry.json()
    commit = client.post("%s/import/%s/commit" % (API, dry_body["batch_id"]))
    assert commit.status_code == 200, commit.text
    return {"dry": dry_body, "commit": commit.json()}


# ---------------------------------------------------------------- 1. 身份对拍
def _ref():
    if str(REF_SRC) not in sys.path:
        sys.path.insert(0, str(REF_SRC))
    try:
        from se_v06 import registry as ref_registry  # noqa: F401
    except Exception:  # pragma: no cover - 参考实现不可导入时退化为“硬编码期望值”
        return None
    return ref_registry


REF = _ref()

# 参考实现不可用时的期望值（由 se_v06.registry 直接算出后写死，来源见 README 说明）
HARDCODED = {
    "https://WWW.Example.COM:443/a//b/index.html?utm_source=x&b=2&a=1#frag":
        ("https://www.example.com/a/b/?a=1&b=2", "www.example.com/a/b/?a=1&b=2"),
    "example.com": ("https://example.com/", "example.com/"),
    "http://news.example.com:8080/x/?b=2&a=1": ("http://news.example.com:8080/x/?a=1&b=2",
                                                "news.example.com:8080/x/?a=1&b=2"),
    "https://www.stats.gov.cn/sj/zxfb/": ("https://www.stats.gov.cn/sj/zxfb/",
                                          "www.stats.gov.cn/sj/zxfb/"),
    "  HTTPS://Example.com/Path/To/File.pdf?x=1  ": (
        "https://example.com/Path/To/File.pdf?x=1", "example.com/Path/To/File.pdf?x=1"),
    "https://example.com/default.aspx": ("https://example.com/", "example.com/"),
}

IDENTITY_CASES = [
    "https://WWW.Example.COM:443/a//b/index.html?utm_source=x&b=2&a=1#frag",
    "example.com",
    "http://news.example.com:8080/x/?b=2&a=1",
    "https://www.stats.gov.cn/sj/zxfb/",
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=0000320193&type=8-K",
    "http://arxiv.org/list/cs.AI/recent",
    "https://openai.com/news/rss.xml",
    "HTTPS://GitHub.com/openai/whisper",
    "https://example.com/a/index.php?utm_campaign=spring&q=%E5%8D%8A%E5%AF%BC%E4%BD%93",
    "https://example.com:8443/api/v1/items?limit=100&page=2",
    "https://xn--fiqs8s.example.cn/",
    "ftp://example.com/file",
    "",
    "   ",
    "https://example.com/a/b/../c/",
    "https://example.com/?fbclid=abc",
    "https://sub.deep.example.co.uk/news/index.htm",
    "https://example.com/公告/2026",
    "https://example.com:80/x",
    "https://example.com//",
]


@pytest.mark.parametrize("url", IDENTITY_CASES)
def test_normalize_url_and_url_key_parity(url: str):
    got_norm = identity.normalize_url(url)
    got_key = identity.url_key(url)
    if REF is not None:
        assert got_norm == REF.normalize_url(url)
        assert got_key == REF.url_key(url)
    elif url in HARDCODED:
        assert (got_norm, got_key) == HARDCODED[url]


def test_make_id_and_prefix_parity():
    cases = [
        ("source", ["example.com/a/"]),
        ("organization", ["example.com"]),
        ("publisher", ["example.com", "Example Org"]),
        ("channel", ["src_3zqlvrmanm37ydoj", "news"]),
        ("group", ["a", "b"]),
        ("material", ["example.com/a/", "2026-01-01"]),
    ]
    for kind, parts in cases:
        got = identity.make_id(kind, *parts)
        assert len(got.split("_", 1)[1]) == 16
        if REF is not None:
            assert got == REF.make_id(kind, *parts)
        with pytest.raises(ValueError):
            identity.make_id(kind)


def test_id_helpers_parity():
    endpoints = ["https://openai.com/news/rss.xml", "http://www.stats.gov.cn/sj/zxfb/",
                 "https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany"]
    for ep in endpoints:
        got = identity.source_id_for(ep)
        assert got.startswith("src_")
        if REF is not None:
            assert got == REF.source_id_for(ep)
    for name, home in (("国家统计局", "https://www.stats.gov.cn/"), ("OpenAI", "https://openai.com/"),
                       ("No Homepage Org", "")):
        got_org = identity.organization_id_for(name, home)
        got_pub = identity.publisher_id_for(name, home)
        assert got_org.startswith("org_") and got_pub.startswith("pub_")
        if REF is not None:
            assert got_org == REF.organization_id_for(name, home)
            assert got_pub == REF.publisher_id_for(name, home)
    if REF is not None:
        assert identity.channel_id_for("src_x", "news") == REF.channel_id_for("src_x", "news")
        assert identity.slugify("国家统计局 News") == REF.slugify("国家统计局 News")


def test_counts_and_quality_parity(seed_records):
    assert identity.QUALITY_WEIGHTS == {"access": 0.25, "metadata": 0.20, "freshness": 0.15,
                                        "authority": 0.20, "stability": 0.10, "legal": 0.10}
    if REF is not None:
        assert identity.QUALITY_WEIGHTS == REF.QUALITY_WEIGHTS
        assert {k: set(v) for k, v in service.STATUS_TRANSITIONS.items()} == \
            {k: set(v) for k, v in REF.STATUS_TRANSITIONS.items()}
        for rec in seed_records[:20]:
            dims = rec.get("quality") or {}
            got = identity.quality_score({k: dims.get(k) for k in identity.QUALITY_WEIGHTS})
            assert got == REF.quality_score({k: dims.get(k) for k in identity.QUALITY_WEIGHTS})
        assert identity.independence_count(seed_records, "group") == \
            REF.independence_count(seed_records, "group")
        assert identity.independence_count(seed_records, "org") == \
            REF.independence_count(seed_records, "org")
        assert identity.inflation_report(seed_records) == REF.inflation_report(seed_records)
    assert identity.quality_score({})[0] == 0.0
    assert identity.quality_score({"access": 1, "metadata": 1, "freshness": 1, "authority": 1,
                                   "stability": 1, "legal": 1}) == (100.0, "A")


# ---------------------------------------------------------------- 2. JSON 导入
def test_dry_run_on_seed_json(imported, seed_records):
    body = imported["dry"]
    summary = body["summary"]
    assert summary["total"] == 141 == len(seed_records)
    assert summary["valid"] >= 130
    assert summary["errors"] == 0
    assert summary["duplicates"] == 0
    assert body["duplicates"] == []
    assert summary["new"] == 141
    assert body["probe_tasks"] == 138          # 141 - 3 条 manual_only
    assert body["status"] == "dry_run"
    # publisher_role 必须进 dry-run 摘要：角色错了独立性口径就错了
    assert summary["by_publisher_role"] == {"primary": 115, "index": 20,
                                            "republisher": 3, "manual": 3}
    assert summary["primary_sources"] == 115 and summary["non_primary_sources"] == 26
    # 已知的 2 条 KIND_UNVERIFIED 警告（实测格式 empty，无法验证接入声明）
    codes = [i["code"] for i in body["issues"]]
    assert codes.count("KIND_UNVERIFIED") == 2
    assert "SCHEMA" not in codes and "BAD_PUBLISHER_ROLE" not in codes


def test_commit_creates_rows(imported, seed_records, client):
    commit = imported["commit"]
    assert commit["status"] == "committed"
    assert commit["created"] == 141, commit
    assert commit["updated"] == 0
    assert commit["skipped"] == 0
    with session_scope() as s:
        assert s.query(RegistrySource).count() == 141
        assert s.query(Organization).count() == 109
        assert s.query(SourceGroup).count() == 127
        assert s.query(ProbeRun).count() == 141
        assert s.query(SourceStatusHistory).count() >= 141
        # 每条 source_id 必须与参考算法复算一致（说明没有“随手编号”）
        ids = {r.source_id for r in s.query(RegistrySource).all()}
        roles = dict(s.execute(text(
            "SELECT publisher_role, COUNT(*) FROM registry_sources "
            "GROUP BY publisher_role")).all())
    assert roles == {"primary": 115, "index": 20, "republisher": 3, "manual": 3}
    if REF is not None:
        assert ids == {REF.source_id_for(r["endpoint"]) for r in seed_records}


def test_import_dry_run_accepts_multipart_upload(client):
    """契约 §7 的 multipart `file` 上传（venv 无 python-multipart 时走标准库回退解析）。"""
    files = {"file": ("08_VALIDATED_EXPERIMENTAL_SOURCES.csv", SEED_CSV.read_bytes(),
                      "text/csv")}
    r = client.post("%s/import/dry-run" % API, files=files, data={"mode": "merge"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["summary"]["total"] == 141
    assert body["summary"]["errors"] == 0
    assert body["summary"]["skipped"] == 141

    bad = client.post("%s/import/dry-run" % API,
                      json={"format": "json", "content": "{not json"})
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "IMPORT_FORMAT_ERROR"


def test_reimport_is_idempotent(client, imported):
    payload = SEED_JSON.read_text(encoding="utf-8-sig")
    again = client.post("%s/import/dry-run" % API,
                        json={"format": "json", "content": payload})
    assert again.status_code == 200
    body = again.json()
    assert body["summary"]["new"] == 0
    assert body["summary"]["updated"] == 0
    assert body["summary"]["skipped"] == 141
    assert {p["action"] for p in body["preview"]} == {"skip"}
    commit = client.post("%s/import/%s/commit" % (API, body["batch_id"]))
    assert commit.status_code == 200
    assert commit.json()["created"] == 0 and commit.json()["skipped"] == 141
    with session_scope() as s:
        assert s.query(RegistrySource).count() == 141      # 没有重复行


# ---------------------------------------------------------------- 3. CSV 导入
def test_csv_import_same_counts(client, imported):
    csv_text = SEED_CSV.read_text(encoding="utf-8-sig")
    r = client.post("%s/import/dry-run" % API, json={"format": "csv", "content": csv_text})
    assert r.status_code == 200, r.text
    body = r.json()
    summary = body["summary"]
    assert summary["total"] == 141
    assert summary["valid"] == 141
    assert summary["errors"] == 0
    assert summary["duplicates"] == 0
    assert summary["warnings"] == 2
    assert body["probe_tasks"] == 138
    # 新 CSV 自带 publisher_role 列 → CSV 路径的角色分布必须与 JSON 完全一致
    assert summary["by_publisher_role"] == {"primary": 115, "index": 20,
                                            "republisher": 3, "manual": 3}
    # 库里已有同一批源 → CSV 路径也必须是全 skip（证明两条路径算出同一个 source_id）
    assert summary["new"] == 0 and summary["updated"] == 0 and summary["skipped"] == 141


def test_csv_unknown_columns_are_tolerated_not_errors(client):
    """人工在 CSV 里加一列不应该让整批导入失败（显式容忍未知列，并在 dry-run 里如实回传）。"""
    text = SEED_CSV.read_text(encoding="utf-8-sig")
    lines = text.splitlines()
    header, body = lines[0] + ",my_extra_column", lines[1:]
    patched = "\n".join([header] + [ln + ",whatever" for ln in body])
    records = import_service.load_records(patched, "csv")
    assert len(records) == 141
    assert all("my_extra_column" not in r for r in records)
    assert import_service.ignored_csv_columns(patched) == ["my_extra_column"]
    outcome = import_service.validate_records(records)
    assert [i for i in outcome["issues"] if i["severity"] == "error"] == []
    assert len([i for i in outcome["issues"] if i["severity"] == "warning"]) == 2

    r = client.post("%s/import/dry-run" % API, json={"format": "csv", "content": patched})
    assert r.status_code == 200, r.text
    body_json = r.json()
    assert body_json["summary"]["errors"] == 0
    assert body_json["ignored_columns"] == ["my_extra_column"]


def test_csv_and_json_yield_same_source_ids():
    js = import_service.load_records(SEED_JSON.read_text(encoding="utf-8-sig"), "json")
    cs = import_service.load_records(SEED_CSV.read_text(encoding="utf-8-sig"), "csv")
    assert {r["source_id"] for r in js} == {r["source_id"] for r in cs}
    assert {import_service.record_key(r) for r in cs} == {r["source_id"] for r in js}


# ---------------------------------------------------------------- 4. 状态机
def test_status_machine(client):
    with session_scope() as s:
        probed = s.query(RegistrySource).filter(RegistrySource.status == "probed").first()
        assert probed is not None
        sid = probed.source_id
        verified = s.query(RegistrySource).filter(RegistrySource.status == "verified").first()
        vid = verified.source_id

    ok = client.patch("%s/sources/%s" % (API, sid), json={"status": "verified",
                                                         "reason": "单测：合法迁移"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["source"]["status"] == "verified"
    assert "status" in body["changed"]

    bad = client.patch("%s/sources/%s" % (API, vid), json={"status": "probed"})
    assert bad.status_code == 409
    err = bad.json()["error"]
    assert err["code"] == "INVALID_STATUS_TRANSITION"
    assert err["detail"]["from"] == "verified" and err["detail"]["to"] == "probed"

    with session_scope() as s:
        row = s.get(RegistrySource, vid)
        assert row.status == "verified"                       # 未被改动
        hist = s.query(SourceStatusHistory).filter(
            SourceStatusHistory.source_id == sid).order_by(SourceStatusHistory.id.desc()).first()
        assert hist.to_status == "verified" and hist.actor == "user"
        # 越权尝试必须留在复核队列（自动入队，不允许静默失败）
        open_codes = {r.reason_code for r in s.query(ReviewQueueItem).filter(
            ReviewQueueItem.subject_id == vid, ReviewQueueItem.status == "open").all()}
        assert "MANUAL_STATUS_OVERRIDE" in open_codes


# ---------------------------------------------------------------- 5. 独立性
def test_independence_summary_matches_reference(client, seed_records, imported):
    """显式依赖 `imported`，不靠用例顺序：独立性汇总必须跑在 141 条入库之后。"""
    r = client.get("%s/independence/summary" % API)
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["naive_source_count"] == 141
    if REF is not None:
        ref = REF.inflation_report(seed_records)
        assert body["publisher_count"] == ref["publisher_count"] == 122
        assert body["organization_count"] == ref["organization_count"] == 109
        assert body["group_count"] == ref["group_count"] == 127
        # naive 口径（不区分角色）与参考实现逐值一致，保留以便回归对比
        assert body["naive_inflation_ratio"] == ref["naive_inflation_ratio"] == 1.29
    else:
        assert (body["publisher_count"], body["organization_count"], body["group_count"]) == \
            (122, 109, 127)
    # 角色感知口径：只有 primary 才算独立一手来源（分录索引不得虚增机构数）
    assert body["primary_source_count"] == 115
    assert body["primary_only_organization_count"] == 89
    assert body["index_role_sources"] == 20
    assert body["republisher_role_sources"] == 3
    assert body["manual_role_sources"] == 3
    assert body["by_role"]["primary"] == 115 and body["by_role"]["index"] == 20
    # 膨胀比 = 入口数 / 仅 primary 机构数 = 141 / 89 = 1.58
    assert body["inflation_ratio"] == round(141 / 89, 2) == 1.58
    cat = {c["domain_category"]: c for c in body["by_domain_category"]}
    assert cat["research"]["sources"] == 29
    assert cat["research"]["primary_only_organizations"] <= cat["research"]["organizations"]
    assert round(sum(c["sources"] for c in body["by_domain_category"])) == 141
    assert sum(c["primary_sources"] for c in body["by_domain_category"]) == 115


def test_patch_publisher_role_changes_independence(client):
    """把一条 index 改成 primary 必须让“仅 primary 机构数”+1，并且可回退、有审计。"""
    with session_scope() as s:
        row = s.query(RegistrySource).filter(
            RegistrySource.publisher_role == "index").first()
        assert row is not None
        sid, org_id = row.source_id, row.organization_id
        org_has_primary = s.query(RegistrySource).filter(
            RegistrySource.organization_id == org_id,
            RegistrySource.publisher_role == "primary").count()

    before = client.get("%s/independence/summary" % API).json()
    assert before["index_role_sources"] == 20

    ok = client.patch("%s/sources/%s" % (API, sid),
                      json={"publisher_role": "primary",
                            "reason": "单测：人工确认该入口是一手发布而非书目索引"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["source"]["publisher_role"] == "primary"
    assert "publisher_role" in ok.json()["changed"]

    after = client.get("%s/independence/summary" % API).json()
    assert after["primary_source_count"] == before["primary_source_count"] + 1
    assert after["index_role_sources"] == before["index_role_sources"] - 1
    # 该机构此前没有任何 primary 入口 → 仅 primary 机构数 +1
    assert after["primary_only_organization_count"] == \
        before["primary_only_organization_count"] + (0 if org_has_primary else 1)
    assert after["inflation_ratio"] != before["inflation_ratio"] or org_has_primary

    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.publisher_role == "primary" and row.role == "primary"
        audit = s.query(SourceStatusHistory).filter(
            SourceStatusHistory.source_id == sid,
            SourceStatusHistory.reason_code == "MANUAL_PATCH").first()
        assert audit is not None and "publisher_role" in (audit.reason or "")

    # 回退到 index，保证后续用例看到的分布仍是 115/20/3/3
    back = client.patch("%s/sources/%s" % (API, sid), json={"publisher_role": "index"})
    assert back.status_code == 200
    assert back.json()["source"]["publisher_role"] == "index"
    assert client.get("%s/independence/summary" % API).json()["index_role_sources"] == 20

    bad = client.patch("%s/sources/%s" % (API, sid), json={"publisher_role": "authority"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "BAD_PUBLISHER_ROLE"


def test_invalid_publisher_role_in_import_is_rejected():
    rec = dict(import_service.load_records(
        SEED_JSON.read_text(encoding="utf-8-sig"), "json")[0])
    rec["publisher_role"] = "bibliography"
    outcome = import_service.validate_records([rec])
    codes = [i["code"] for i in outcome["issues"] if i["severity"] == "error"]
    assert "BAD_PUBLISHER_ROLE" in codes


def test_groups_and_organizations_endpoints(client):
    groups = client.get("%s/groups" % API, params={"page_size": 200}).json()
    assert groups["total"] == 127
    multi = [g for g in groups["items"] if g["member_count"] > 1]
    assert len(multi) == 9                    # 6*2 + 2*4 + 1*3 = 23 条源落在 9 个多成员组
    assert sum(g["member_count"] for g in multi) == 23
    orgs = client.get("%s/organizations" % API, params={"page_size": 200}).json()
    assert orgs["total"] == 109
    stats = next(o for o in orgs["items"] if o["source_count"] > 1)
    assert stats["publisher_count"] >= 1 and stats["domains"]


# ---------------------------------------------------------------- 6. 列表 / 详情 / PATCH
def _db_status_counts() -> dict[str, int]:
    with session_scope() as s:
        return {k: int(v) for k, v in s.execute(
            text("SELECT status, COUNT(*) FROM registry_sources GROUP BY status")).all()}


def test_list_filters_facets_pagination(client):
    status_counts = _db_status_counts()
    allrows = client.get("%s/sources" % API, params={"page_size": 200}).json()
    assert allrows["total"] == 141
    assert len(allrows["items"]) == 141
    assert sum(allrows["facets"]["status"].values()) == 141
    for st, n in status_counts.items():
        assert allrows["facets"]["status"][st] == n
    assert set(allrows["facets"]["tier"]) <= {"A", "B", "C", "D", "E"}

    first = allrows["items"][0]
    for key in ("source_id", "display_name", "organization_id", "organization_name",
                "publisher_id", "publisher_role", "source_group_id", "independence_key",
                "endpoint", "endpoint_kind", "access_mode", "status", "quality", "probe",
                "health", "needs_manual_review", "updated_at"):
        assert key in first, key
    assert set(first["quality"]) >= {"score", "tier", "access", "metadata", "freshness",
                                     "authority", "stability", "legal"}
    assert first["publisher_role"] in {"primary", "index", "republisher", "manual"}

    index_only = client.get("%s/sources" % API, params={"publisher_role": "index"}).json()
    assert index_only["total"] == 20
    assert {i["publisher_role"] for i in index_only["items"]} == {"index"}
    primary_only = client.get("%s/sources" % API, params={"publisher_role": "primary"}).json()
    assert primary_only["total"] == 115

    page1 = client.get("%s/sources" % API,
                       params={"page": 1, "page_size": 25, "sort": "name_asc"}).json()
    page2 = client.get("%s/sources" % API,
                       params={"page": 2, "page_size": 25, "sort": "name_asc"}).json()
    assert page1["pages"] == page2["pages"] == 6
    assert len(page1["items"]) == 25
    assert page1["items"][0]["display_name"] <= page2["items"][0]["display_name"]
    assert not ({i["source_id"] for i in page1["items"]} &
                {i["source_id"] for i in page2["items"]})

    degraded = status_counts.get("degraded", 0)
    filtered = client.get("%s/sources" % API, params={"status": "degraded"}).json()
    assert filtered["total"] == degraded
    assert {i["status"] for i in filtered["items"]} == {"degraded"} if degraded else True
    assert filtered["facets"]["status"].get("degraded") == degraded

    multi = client.get("%s/sources" % API, params={"status": "degraded,suspended"}).json()
    assert multi["total"] == status_counts.get("degraded", 0) + status_counts.get("suspended", 0)

    q = client.get("%s/sources" % API, params={"q": "openai"}).json()
    assert 0 < q["total"] < 141

    reviewed = client.get("%s/sources" % API, params={"needs_review": "true"}).json()
    assert reviewed["total"] >= 1
    assert all(i["needs_manual_review"] for i in reviewed["items"])

    low = client.get("%s/sources" % API, params={"min_quality": 80}).json()
    assert all(i["quality"]["score"] >= 80 for i in low["items"])

    bad = client.get("%s/sources" % API, params={"sort": "nonsense"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "BAD_FILTER"

    org_id = first["organization_id"]
    by_org = client.get("%s/sources" % API, params={"organization_id": org_id}).json()
    assert by_org["total"] >= 1
    assert {i["organization_id"] for i in by_org["items"]} == {org_id}


def test_detail_returns_identity_probes_history_reviews(client):
    with session_scope() as s:
        row = s.query(RegistrySource).filter(RegistrySource.status == "verified").first()
        sid = row.source_id
    r = client.get("%s/sources/%s" % (API, sid))
    assert r.status_code == 200, r.text
    body = r.json()
    for block in ("source", "identity", "probes", "status_history", "review_items",
                  "drift_events"):
        assert block in body, block
    assert body["identity"]["organization"]["organization_id"]
    assert body["identity"]["publisher"]["publisher_id"].startswith("pub_")
    assert body["identity"]["publisher"]["role"] in {"primary", "index", "republisher", "manual"}
    assert body["source"]["publisher_role"] == body["identity"]["publisher"]["role"]
    assert body["identity"]["group"]["source_group_id"]
    assert body["source"]["status"] == "verified"
    assert body["probes"] and body["probes"][0]["probe_id"].startswith("prb_")
    assert body["status_history"] and body["status_history"][0]["to"] == "verified"
    assert body["source"]["adapter"]["name"]
    assert body["source"]["evidence"]

    missing = client.get("%s/sources/src_doesnotexist" % API)
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "SOURCE_NOT_FOUND"


def test_patch_updates_fields_and_audits(client):
    with session_scope() as s:
        row = s.query(RegistrySource).filter(RegistrySource.status == "active").first() \
            or s.query(RegistrySource).filter(RegistrySource.status == "degraded").first()
        sid, before = row.source_id, row.status
    target = "suspended" if service.can_transition(before, "suspended") else "degraded"
    r = client.patch("%s/sources/%s" % (API, sid),
                     json={"status": target, "notes": "单测：robots 复核", "access_mode": "manual",
                           "quality_overrides": {"legal": 0.0}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["source"]["status"] == target
    assert "notes" in body["changed"] and "quality" in body["changed"]
    assert body["source"]["quality"]["legal"] == 0.0

    bad = client.patch("%s/sources/%s" % (API, sid), json={"endpoint": "https://x.example/"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "BAD_FIELD"


# ---------------------------------------------------------------- 7. 复核队列
def test_review_queue_lifecycle(client):
    summary = client.get("%s/review/summary" % API).json()
    assert summary["open"] >= 1
    listed = client.get("%s/review" % API, params={"state": "open", "limit": 100}).json()
    assert listed["total"] == summary["open"]
    item = listed["items"][0]
    assert item["source_id"].startswith("src_")
    assert item["code"]

    resolved = client.post("%s/review/%s" % (API, item["item_id"]),
                           json={"decision": "valid", "note": "单测：人工确认", "reviewer": "tester"})
    assert resolved.status_code == 200, resolved.text
    assert resolved.json()["status"] == "resolved"

    after = client.get("%s/review/summary" % API).json()
    assert after["open"] == summary["open"] - 1
    assert after["resolved_today"] >= summary["resolved_today"] + 1

    stale = client.post("%s/review/%s" % (API, item["item_id"]), json={"decision": "valid"})
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "REVIEW_STALE"


# ---------------------------------------------------------------- 8. 导出
def test_export_csv_has_bom_and_all_rows(client):
    r = client.get("%s/export" % API, params={"format": "csv"})
    assert r.status_code == 200
    assert r.content.startswith(b"\xef\xbb\xbf")
    text_body = r.content.decode("utf-8-sig")
    lines = [ln for ln in text_body.splitlines() if ln.strip()]
    assert len(lines) == 142                      # 1 行表头 + 141 行数据
    header = lines[0].split(",")
    assert header[:4] == ["source_id", "organization_id", "publisher_id", "channel_id"]
    assert "quality_score" in header and "evidence_urls" in header
    assert "publisher_role" in header                    # 角色必须能导出再导回
    # 导出的 CSV 能被自己的导入器读回（闭环，不是两套列名），且角色分布不丢
    reread = import_service.load_records(text_body, "csv")
    assert len(reread) == 141
    assert all(r_["status"] for r_ in reread)
    roles: dict[str, int] = {}
    for r_ in reread:
        roles[r_["publisher_role"]] = roles.get(r_["publisher_role"], 0) + 1
    assert roles == {"primary": 115, "index": 20, "republisher": 3, "manual": 3}

    js = client.get("%s/export" % API, params={"format": "json"})
    assert js.status_code == 200
    payload = js.json()
    assert payload["registry_version"].startswith("v0.6")
    assert len(payload["sources"]) == 141
    required = ("source_id", "organization_id", "publisher_id", "source_group_id",
                "independence_key", "display_name", "organization_name", "publisher_name",
                "country", "languages", "domain_category", "endpoint", "endpoint_kind",
                "access_mode", "status", "evidence")
    assert set(payload["sources"][0]) >= set(required)

    filtered = client.get("%s/export" % API, params={"format": "csv", "status": "degraded"})
    expected = _db_status_counts().get("degraded", 0)
    assert len([ln for ln in filtered.content.decode("utf-8-sig").splitlines() if ln.strip()]) \
        == expected + 1

    bad = client.get("%s/export" % API, params={"format": "xml"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "BAD_FORMAT"


# ---------------------------------------------------------------- 9. 迁移友好
EXPECTED_V06_TABLES = ("organizations", "registry_sources", "registry_channels", "source_groups",
                       "source_group_members", "probe_runs", "probe_issues", "source_health",
                       "material_links", "import_batches", "review_queue",
                       "source_status_history")


def _create_all_on(engine, db_file, monkeypatch) -> None:
    """
    把 `create_all()` 整体指向临时库：既换 SQLAlchemy engine，也换 `settings.db_path`，
    因为 `ensure_v042_columns()` / `ensure_v06_columns()` 走的是 `raw_connect()`
    （原生 sqlite 连接，只认 settings.db_path）——这一点必须如实模拟，否则测不到 ALTER。
    """
    import app.config as cfg_mod
    import app.db as db_mod
    import app.internal.schema as schema_mod
    monkeypatch.setattr(cfg_mod.settings, "db_path", db_file)
    monkeypatch.setattr(db_mod, "engine", engine)
    monkeypatch.setattr(schema_mod, "engine", engine)
    schema_mod.create_all()


def test_create_all_is_idempotent_on_fresh_and_v05_db(tmp_path, monkeypatch):
    # (a) 全新库：连续两次 create_all 都必须成功
    fresh_file = tmp_path / "fresh.db"
    fresh = create_engine("sqlite:///%s" % fresh_file, future=True)
    _create_all_on(fresh, fresh_file, monkeypatch)
    _create_all_on(fresh, fresh_file, monkeypatch)
    insp = inspect(fresh)
    tables = set(insp.get_table_names())
    for t in EXPECTED_V06_TABLES:
        assert t in tables, "缺少表 %s" % t
    pub_cols = {c["name"] for c in insp.get_columns("publisher")}
    for col in ("runtime_org_id", "runtime_publisher_key", "runtime_role",
                "runtime_independence_key", "runtime_status_v06", "runtime_quality_score",
                "runtime_quality_tier", "runtime_updated_at"):
        assert col in pub_cols, "publisher 缺少列 %s" % col

    # (b) 模拟“已存在的 v0.5 库”：只留 v0.5 形状的 publisher/channel 表与一行旧数据，
    #     再跑两次 create_all —— 新表要建出来、publisher 要补 runtime_* 列、旧行不能被动
    old_file = tmp_path / "old_v05.db"
    old = create_engine("sqlite:///%s" % old_file, future=True)
    with old.begin() as con:
        con.exec_driver_sql(
            "CREATE TABLE publisher (pub_id VARCHAR(16) PRIMARY KEY, name VARCHAR(300) NOT NULL, "
            "domain VARCHAR(60), homepage VARCHAR(500), imported_at DATETIME)")
        con.exec_driver_sql(
            "CREATE TABLE channel (ch_id VARCHAR(16) PRIMARY KEY, "
            "pub_id VARCHAR(16) NOT NULL REFERENCES publisher(pub_id) ON DELETE CASCADE, "
            "channel_name VARCHAR(400) NOT NULL, tier VARCHAR(4) NOT NULL)")
        con.exec_driver_sql("INSERT INTO publisher(pub_id,name,domain) "
                            "VALUES('Plegacy01','Legacy Publisher','legacy.example')")
    _create_all_on(old, old_file, monkeypatch)
    _create_all_on(old, old_file, monkeypatch)
    insp2 = inspect(old)
    tables2 = set(insp2.get_table_names())
    for t in EXPECTED_V06_TABLES:
        assert t in tables2, "旧库升级后缺少表 %s" % t
    cols2 = {c["name"] for c in insp2.get_columns("publisher")}
    assert {"runtime_independence_key", "runtime_org_id", "runtime_quality_score"} <= cols2
    with old.begin() as con:
        assert con.execute(text("SELECT name FROM publisher WHERE pub_id='Plegacy01'")
                           ).scalar_one() == "Legacy Publisher"
    # 恢复全局 engine 指向真实测试库，避免影响同模块之后的用例
    monkeypatch.undo()


def test_registry_disabled_flag(monkeypatch):
    from app.config import settings
    from app.api import registry as registry_api
    monkeypatch.setattr(settings, "registry_enabled", False, raising=False)
    app = FastAPI()
    app.include_router(registry_api.router, prefix="/api/v1")
    with TestClient(app) as c:
        r = c.get("%s/sources" % API)
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "REGISTRY_DISABLED"
