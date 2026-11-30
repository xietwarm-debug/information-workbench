"""
test_v062_round2.py —— Gemini 第二轮（107 条）隔离集成的回归测试（Phase G）。

覆盖范围（对齐任务书两条缺陷 + 隔离约束）：
  A. R2-02 枚举契约：别名表精确、**未知值抛错而不是静默丢弃**、107 条全部通过统一 schema、
     原值 discovery_method_raw 逐字保留、第一轮 44 字段 + 本轮 7 字段 + 1 保真字段 = 52、
     映射后总数仍 107。
  B. R2-01 端点派生：19 条 GitHub `/releases` HTML 入口全部派生出 `releases.atom`/API 机器端点，
     OCDS 文档页派生官方 release package 资源；**原始研究入口逐字保留**；
     没有真实样本的记录绝不出现 `SAMPLE_VALIDATED`。
  C. 隔离候选池：107 条落库后 `enabled=false` / `status=candidate` / `next_run_at IS NULL`；
     `health_service._due_candidates()` 为空；`admission.admit()` 明确拒绝（Phase B 已落地）。
  D. 试采纪律：HTTP 台账总量与单源预算、SMX/SDMX 统计语义六要素检查。
  E. 台账片段 `research/v0.6.2/register/{R2-01,R2-02}.json` 可机读。

为什么隔离池用**独立临时库 + monkeypatch session_scope**：
conftest 的临时库是 session 级共享的，v0.6 系列测试会在里面导入 390 条源。
如果把 107 条候选池也写进去，`_due_candidates` / 独立性计数 / 数量断言会互相污染，
而且测试顺序一变结论就变。这里给本模块单独开一个 sqlite 文件，把 `session_scope`
换成指向它的作用域，`health_service` 与 `admission` 都跑在同一份隔离库上 —— 这才是
"隔离候选池"应当被验证的样子。
"""
from __future__ import annotations

import json
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[2]
R2DIR = ROOT / "research" / "v0.6.2" / "round2"
RECORDS = ROOT / "research" / "v0.6.2" / "records"
REGISTER = ROOT / "research" / "v0.6.2" / "register"
UPSTREAM = Path(r"E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\evidence")

sys.path.insert(0, str(R2DIR / "scripts"))
sys.path.insert(0, str(ROOT / "research" / "v0.6.2" / "scripts"))

import r2_schema as S            # noqa: E402

NORMALIZED = R2DIR / "data" / "round2_normalized.json"
DERIVATION = R2DIR / "data" / "r2_endpoint_derivation.json"
SAMPLES = R2DIR / "data" / "r2_sample_results.json"
LEDGER = RECORDS / "round2_http_ledger.jsonl"
REPRO = RECORDS / "r2_repro" / "before.json"


def _load(p: Path):
    return json.loads(p.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def records() -> list[dict]:
    assert NORMALIZED.exists(), "缺少规范化产物：先跑 research/v0.6.2/round2/scripts/r2_normalize.py"
    return _load(NORMALIZED)


@pytest.fixture(scope="module")
def derivation() -> dict:
    assert DERIVATION.exists(), "缺少端点派生产物：先跑 r2_endpoints.py"
    return _load(DERIVATION)


@pytest.fixture(scope="module")
def upstream_rows() -> list[dict]:
    """上游原始 107 条（只读；缺失时跳过，不让 CI 依赖外部审计目录）。"""
    z = UPSTREAM / "round2_original.zip"
    review = UPSTREAM / "round2_records_review_copy.json"
    if review.exists():
        return _load(review)
    if z.exists():
        with zipfile.ZipFile(z) as zf:
            with zf.open("02_NEW_SOURCE_REGISTRY.json") as fh:
                return json.loads(fh.read().decode("utf-8-sig"))
    pytest.skip("上游第二轮交付物不可用（既无 review copy 也无 zip）")


# ============================================================ A. R2-02 枚举契约
def test_alias_table_is_exactly_the_three_audited_values():
    """别名表只能有审计认定的三条；多一条就意味着有人偷偷做了语义改写。"""
    assert S.DISCOVERY_ALIASES == {
        "B_VALUE_CHAIN": "B_SUPPLY_CHAIN",
        "C_INSTITUTION_NETWORK": "C_INSTITUTIONAL_NETWORK",
        "D_EVENT_BACKTRACE": "D_EVENT_BACKTRACK",
    }
    assert set(S.DISCOVERY_ALIASES.values()) <= set(S.CANONICAL_DISCOVERY)
    assert len(S.CANONICAL_DISCOVERY) == 7


@pytest.mark.parametrize("raw,expected", [
    ("B_VALUE_CHAIN", "B_SUPPLY_CHAIN"),
    ("C_INSTITUTION_NETWORK", "C_INSTITUTIONAL_NETWORK"),
    ("D_EVENT_BACKTRACE", "D_EVENT_BACKTRACK"),
    ("A_CITATION_CHAIN", "A_CITATION_CHAIN"),
    ("F_INTERFACE_DISCOVERY", "F_INTERFACE_DISCOVERY"),
])
def test_normalize_discovery_method_maps_and_keeps_canonical(raw, expected):
    value, raw_kept, mapped = S.normalize_discovery_method(raw, "src_test")
    assert value == expected
    assert raw_kept == raw
    assert mapped is (raw != expected)


def test_unknown_discovery_method_raises_instead_of_silent_drop():
    """R2-02 验收点：未知值必须**报错**，不得静默丢弃、也不得兜底成某个默认值。"""
    with pytest.raises(S.DiscoveryMethodError) as ei:
        S.normalize_discovery_method("Z_MADE_UP_CHAIN", "src_r2_bad")
    assert "Z_MADE_UP_CHAIN" in str(ei.value)
    with pytest.raises(S.DiscoveryMethodError):
        S.normalize_discovery_method(None, "src_r2_none")
    with pytest.raises(S.DiscoveryMethodError):
        S.normalize_discovery_method("b_value_chain", "src_r2_lowercase")


def test_all_107_records_pass_unified_schema(records):
    assert len(records) == 107
    failures = [(r["source_id"], S.validate_record(r)) for r in records]
    failures = [(sid, errs) for sid, errs in failures if errs]
    assert not failures, "以下记录未通过 v0.6.2 统一 schema：%s" % failures[:3]


def test_schema_is_52_fields_and_round1_compatible(records):
    assert len(S.ROUND1_FIELDS) == 44
    assert len(S.ROUND2_EXT_FIELDS) == 7
    assert len(S.R2_FIELDS) == 52
    for r in records:
        assert set(r) == set(S.R2_FIELDS), r["source_id"]
        for f in S.ROUND1_FIELDS:            # 第一轮字段一个都不能少
            assert f in r


def test_normalized_counts_and_raw_preserved(records, upstream_rows):
    raw_before = {}
    for r in upstream_rows:
        raw_before[r["discovery_method"]] = raw_before.get(r["discovery_method"], 0) + 1
    after = {}
    for r in records:
        after[r["discovery_method"]] = after.get(r["discovery_method"], 0) + 1
    assert sum(after.values()) == 107            # 映射后总数仍 107
    assert set(after) <= set(S.CANONICAL_DISCOVERY)   # 越界值清零
    assert after["B_SUPPLY_CHAIN"] == 30
    assert after["C_INSTITUTIONAL_NETWORK"] == 20
    assert after["D_EVENT_BACKTRACK"] == 2
    assert after["E_MULTILINGUAL"] == 23 and after["F_INTERFACE_DISCOVERY"] == 22
    assert sum(n for v, n in after.items() if v not in S.CANONICAL_DISCOVERY) == 0
    # 原值逐字保留，且只有被映射的 52 条 raw != canonical
    diff = [r for r in records if r["discovery_method_raw"] != r["discovery_method"]]
    assert len(diff) == 52
    for r in diff:
        assert S.DISCOVERY_ALIASES[r["discovery_method_raw"]] == r["discovery_method"]
    assert len(raw_before) == 7                  # 上游确实用了 7 个值


def test_alias_mapping_is_idempotent_and_stable(records):
    """再规范化一次必须完全不动（幂等），否则重跑导入会漂移。"""
    for r in records:
        again, raw, mapped = S.normalize_discovery_method(r["discovery_method"], r["source_id"])
        assert again == r["discovery_method"]
        assert mapped is False
        assert raw == r["discovery_method"]


def test_repro_numbers_match_audit():
    """先复算后动手：52 / 19 / 25 三个数字必须与审计复算逐条一致。"""
    if not REPRO.exists():
        pytest.skip("缺少复算证据 research/v0.6.2/records/r2_repro/before.json")
    before = _load(REPRO)
    assert before["verdict"] == "MATCH"
    assert before["recomputed"]["rows"] == 107
    assert before["recomputed"]["invalid_discovery_enum_count"] == 52
    assert before["recomputed"]["invalid_discovery_enum_values"] == {
        "B_VALUE_CHAIN": 30, "C_INSTITUTION_NETWORK": 20, "D_EVENT_BACKTRACE": 2}
    assert before["recomputed"]["github_releases_html_count"] == 19
    assert before["recomputed"]["corrections_count"] == 25
    assert all(before["verification"].values())


# ============================================================ B. R2-01 端点派生
def test_19_github_html_endpoints_all_derived(derivation):
    gh = [r for r in derivation["results"] if r["kind"] == "github_releases"]
    assert len(gh) == 19
    for r in gh:
        d = r["derived"]
        assert d["primary_machine_endpoint"].endswith("/releases.atom")
        assert any("api.github.com/repos/" in u for u in d["alt_machine_endpoints"])
        assert d["endpoint_kind"] == "github_releases"
        # 原始研究入口逐字保留（不删除、不改写）
        orig = r["original_research_entry"]["collection_endpoints"]
        assert orig, r["source_id"]
        assert r["original_research_entry"]["publication_url"].startswith("http")


def test_ocds_doc_page_replaced_by_release_packages_endpoint(derivation):
    ocds = [r for r in derivation["results"] if r["kind"] == "ocds_release_packages"]
    assert len(ocds) == 1
    r = ocds[0]
    assert r["source_id"] == "src_r2_uk_find_a_tender_ocds"
    assert "apidocumentation" in r["original_research_entry"]["collection_endpoints"][0]
    assert r["derived"]["primary_machine_endpoint"].startswith(
        "https://www.find-tender.service.gov.uk/api/1.0/ocdsReleasePackages")
    assert "updatedFrom" in r["derived"]["adapter_config"]["params"]
    assert "cursor" in r["derived"]["adapter_config"]["pagination"]


def test_never_sample_validated_without_a_real_sample(derivation):
    """红线：没有"≥1 条 + 发布时间可得"的真实样本，就不得出现 SAMPLE_VALIDATED。"""
    for r in derivation["results"]:
        if r["verification_status_after"] == "SAMPLE_VALIDATED":
            assert r["sample"]["entries"] >= 1, r["source_id"]
            assert r["sample"]["date_available"] is True, r["source_id"]
            assert r["attempt"]["http_status"] == 200, r["source_id"]
        else:
            assert r["enable_decision"] == "keep_disabled", r["source_id"]


def test_derivation_records_full_evidence_per_attempt(derivation):
    """每条尝试都必须留下：最终 URL / MIME / HTTP 状态 / 发布时间 / 主体 / 请求次数。"""
    for r in derivation["results"]:
        a = r["attempt"]
        for k in ("requested_url", "final_url", "mime", "http_status", "elapsed_ms", "requests"):
            assert k in a, (r["source_id"], k)
        assert a["requests"] >= 1
        assert "pagination" in r["derived"]["adapter_config"]
        assert "incremental" in r["derived"]["adapter_config"]
        if r["verification_status_after"] == "SAMPLE_VALIDATED":
            # 发布时间必须落到样本上：GitHub 取 atom 首条 updated，OCDS 取首条 release date
            stamp = r["sample"].get("latest_published") or (
                (r["sample"]["items"][0].get("date") or r["sample"]["items"][0].get("published"))
                if r["sample"].get("items") else None)
            assert stamp, r["source_id"]


# ============================================================ C. 隔离候选池
@pytest.fixture(scope="module")
def isolated_db(tmp_path_factory):
    """给本模块一条干净的库 + 一条指向它的 session_scope。"""
    from app.db import Base
    import app.registry.models  # noqa: F401  确保 12 张治理表注册进 Base.metadata

    d = tmp_path_factory.mktemp("round2_iso")
    eng = create_engine("sqlite+pysqlite:///%s" % (d / "iso.db").as_posix(), future=True)
    Base.metadata.create_all(eng)
    Sess = sessionmaker(bind=eng, autoflush=False, expire_on_commit=False)

    @contextmanager
    def scope():
        s = Sess()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    return {"engine": eng, "session": Sess, "scope": scope, "path": d / "iso.db"}


@pytest.fixture(scope="module")
def imported(isolated_db, monkeypatch_module):
    """把 107 条跑一遍真实导入路径，返回统计。"""
    import importlib
    imp = importlib.import_module("import_round2")
    monkeypatch_module.setattr(imp, "session_scope", isolated_db["scope"], raising=True)
    recs, deriv, dedup = imp.load_inputs()
    rows = []
    for rec in recs:
        row = imp.plan_row(rec, deriv.get(rec["source_id"]))
        row["_provider_sid"] = rec["source_id"]
        rows.append(row)
    stats = imp.apply_rows(rows, {r["source_id"]: r for r in recs},
                           {f["source_id"]: f for f in dedup["findings"]}, mode="commit")
    stats["rows"] = rows
    stats["scope"] = isolated_db["scope"]
    return stats


@pytest.fixture(scope="module")
def monkeypatch_module():
    from _pytest.monkeypatch import MonkeyPatch
    mp = MonkeyPatch()
    yield mp
    mp.undo()


def test_import_is_fully_isolated_and_disabled(imported):
    """107 条全部 enabled=false / candidate / next_run_at=NULL，且没有任何一条被启用。"""
    from app.registry.models import RegistrySource
    with imported["scope"]() as s:
        rows = s.query(RegistrySource).all()
    assert len(rows) >= 100, "至少应有 100+ 条候选入池（重复条目会被跳过，见 review_queue）"
    assert all(r.enabled is False for r in rows)
    assert all(r.status == "candidate" for r in rows)
    assert all(r.next_run_at is None for r in rows)
    assert all((r.created_by or "") == "import_round2" for r in rows)
    # 端点唯一键冲突的重复条目不进池，但必须进人工复核队列（不自动合并）
    assert imported["skipped"] + imported["sources"] == 107
    if imported["skipped"]:
        from app.registry.models import ReviewQueueItem
        with imported["scope"]() as s:
            n = s.query(ReviewQueueItem).filter(
                ReviewQueueItem.reason_code == "R2_DUPLICATE_CANDIDATE").count()
        assert n >= imported["skipped"]


def test_due_candidates_never_pick_round2_pool(imported, monkeypatch_module):
    """调度器视角：`_due_candidates()` 必须一条都捞不到。"""
    from datetime import datetime, timedelta, timezone
    from app.registry import health_service
    monkeypatch_module.setattr(health_service, "session_scope", imported["scope"], raising=True)
    far_future = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=3650)
    due = health_service._due_candidates(far_future)
    assert due == [], "隔年也不会到期：候选池不得进入调度，实得 %d 条" % len(due)
    # 双保险：即使有人错误地把 enabled 置 True，candidate 也不在可调度状态集合内
    assert "candidate" not in health_service.SCHEDULABLE_STATUSES


def test_admission_service_rejects_round2_pool(imported):
    """Phase B 的统一准入服务必须对候选池明确拒绝（而不是"没试过"）。"""
    try:
        from app.registry import admission
    except Exception as exc:  # noqa: BLE001
        pytest.skip("待 B 组接线：backend/app/registry/admission.py 尚不可导入（%s）" % exc)
    from app.registry.models import RegistrySource
    with imported["scope"]() as s:
        sids = [r.source_id for r in s.query(RegistrySource).limit(5)]
        assert sids
        for sid in sids:
            d = admission.admit(s, sid, actor="test_v062_round2",
                                reason="round2 candidate pool / 未验证")
            assert d.ok is False, "%s 不应通过准入" % sid
            codes = {c.code for c in d.checks if not c.ok}
            assert "STATUS_NOT_ADMITTABLE" in codes, codes
            assert "NO_PROBE" in codes or "NO_PARSED_SAMPLE" in codes, codes
            # 落库侧也必须是关闭状态
            row = s.get(RegistrySource, sid)
            assert row.enabled is False


def test_import_plan_keeps_original_research_entry(imported):
    """派生机器端点后，原始研究入口必须在 alt_endpoints / evidence / payload 里留痕。"""
    deriv = _load(DERIVATION)
    by_sid = {r["source_id"]: r for r in deriv["results"]}
    for row in imported["rows"]:
        d = by_sid.get(row["_provider_sid"])
        if not d:
            continue
        orig = [u for u in d["original_research_entry"]["collection_endpoints"] if u]
        if not orig:
            continue
        blob = json.dumps({"alt": row["alt_endpoints"], "ev": row["evidence"],
                           "notes": row["notes"]}, ensure_ascii=False)
        first = orig[0].replace("https://", "").replace("http://", "").rstrip("/")
        assert first.split("/")[0] in blob or orig[0] in blob, (row["_provider_sid"], orig[0])


def test_adapter_is_aligned_with_endpoint_kind(imported):
    """
    适配器必须与端点种类对齐：RSS/JSON/PDF 端点挂 html_trafilatura 会在 probe 阶段
    触发 KIND_FORMAT_MISMATCH（v0.6.1 的 review_queue 里就有这一类），候选池也不该例外。
    """
    allowed = {
        "rss": {"feed_default"}, "atom": {"feed_default"}, "json_api": {"json_generic"},
        "open_data": {"json_generic"}, "pdf_doc": {"pdf_pymupdf"},
        "html_list": {"html_trafilatura"}, "manual_only": {"manual"},
        "github_releases": {"github_releases"}, "sdmx": {"sdmx"},
    }
    for row in imported["rows"]:
        if row["endpoint_kind"] in allowed:
            assert row["adapter"] in allowed[row["endpoint_kind"]], (
                row["_provider_sid"], row["endpoint_kind"], row["adapter"])


# ============================================================ D. 试采纪律
def test_http_ledger_budget_and_rate_limits():
    assert LEDGER.exists(), "缺少 HTTP 台账 research/v0.6.2/records/round2_http_ledger.jsonl"
    rows = [json.loads(l) for l in LEDGER.read_text(encoding="utf-8").splitlines() if l.strip()]
    assert rows, "台账为空"
    assert len(rows) <= 40, "累计请求 %d 超出 40 次上限" % len(rows)
    for r in rows:
        for k in ("ts", "phase", "purpose", "source_id", "requested_url", "final_url",
                  "http_status", "mime", "bytes", "elapsed_ms", "host"):
            assert k in r, (r.get("source_id"), k)
    # 正式试采阶段（sample）每条来源 ≤3 次；越界的必须被显式记录为偏差
    sample_rows = [r for r in rows if r["phase"] == "sample"]
    per_source: dict[str, int] = {}
    for r in sample_rows:
        per_source[r["source_id"]] = per_source.get(r["source_id"], 0) + 1
    over = {k: v for k, v in per_source.items() if v > 3}
    if over:
        dev = RECORDS / "r2_repro" / "budget_deviations.json"
        assert dev.exists(), "单源超预算但没有偏差说明：%s" % over
        doc = _load(dev)
        assert set(over) <= {d["source_id"] for d in doc["deviations"]}, over


def test_sampling_covers_complementary_mechanisms_and_reports_numbers():
    if not SAMPLES.exists():
        pytest.skip("尚未执行真实试采 r2_sample.py")
    doc = _load(SAMPLES)
    mechanisms = {s["mechanism"] for s in doc["samples"]}
    assert len(doc["samples"]) >= 3
    assert {"github_releases", "ocds_procurement", "official_rss"} <= mechanisms
    for s in doc["samples"]:
        assert "entries" in s["sample"] and "date_available" in s["sample"]
        assert s["needs_adapter"] in (True, False)
        assert s["adapter"]


def test_sdmx_semantics_keep_statistical_fields_not_news_text():
    """统计接口命中时，必须保留 数值/单位/统计周期/发布时间/修订状态/出处 六要素。"""
    if not SAMPLES.exists():
        pytest.skip("尚未执行真实试采 r2_sample.py")
    doc = _load(SAMPLES)
    sdmx = [s for s in doc["samples"] if s["mechanism"] == "sdmx_statistics"]
    assert sdmx, "试采必须覆盖 SDMX 统计机制"
    s = sdmx[0]
    sc = s["extra"].get("semantic_check")
    assert sc is not None
    assert set(sc) == {"value_present", "unit_present", "stat_period_present",
                       "published_present", "revision_status_present", "attribution_present"}
    # 无论成功与否，"统计 JSON 不得当新闻正文"这条约束都必须在产物里可判读
    if s["sample"]["entries"]:
        assert all(k in (s["sample"]["items"][0] or {})
                   for k in ("value", "stat_period", "dimensions"))


# ============================================================ E. 台账片段
def test_sdmx_extractor_keeps_six_statistical_elements_on_real_shape():
    """
    统计接口**命中时**的语义契约：用一条与 SDMX-JSON 2.0 同形的报文验证抽取器只取
    数值/单位/统计周期/发布时间/修订状态/出处，且不产生任何"正文"字段。

    为什么用夹具而不是只靠实网：OECD 的 TiVA 数据端点本轮两次都返回 500
    （`all` 与 `/.` 两种写法，见台账），实网拿不到观测值；但抽取器的正确性不能
    因此免检 —— 否则"以后能连上时"照样会把统计 JSON 当新闻正文。
    """
    import r2_sample as RS
    doc = {
        "meta": {"prepared": "2026-11-29T10:00:00Z"},
        "data": {
            "dataSets": [{"series": {"0:0:0": {"attributes": [[0]],
                                               "observations": {"0": [1234.5, 0]}}}}],
            "structures": [{
                "id": "DSD_TIVA_MAINLV", "agencyID": "OECD.STI.PIE", "version": "1.2",
                "dimensions": {
                    "series": [{"id": "REF_AREA", "values": [{"id": "CHN"}]},
                               {"id": "COUNTERPART_AREA", "values": [{"id": "W"}]},
                               {"id": "UNIT_MEASURE", "values": [{"id": "USD_MN"}]}],
                    "observation": [{"id": "TIME_PERIOD", "values": [{"id": "2026"}]}],
                },
                "attributes": {"observation": [{"id": "OBS_STATUS",
                                                "values": [{"id": "A"}, {"id": "E"}]}]},
            }],
        },
    }
    out = RS.extract_sdmx(json.dumps(doc))
    assert out["entries"] == 1
    obs = out["observations"][0]
    assert obs["value"] == 1234.5                     # 数值
    assert obs["unit"] == "USD_MN"                    # 单位
    assert obs["stat_period"] == "2026"               # 统计周期
    assert out["header_prepared"] == "2026-11-29T10:00:00Z"   # 发布时间
    assert obs["revision_status"] == "A"              # 修订状态
    assert out["structure_ref"]["agencyID"] == "OECD.STI.PIE"  # 出处
    assert out["semantic_check"] == {"value_present": True, "unit_present": True,
                                     "stat_period_present": True, "published_present": True,
                                     "revision_status_present": True, "attribution_present": True}
    # 统计 JSON 不得被当成新闻正文：抽取结果里不允许出现正文/标题类字段
    assert not {"body", "text", "title", "content"} & set(obs)


@pytest.mark.parametrize("defect", ["R2-01", "R2-02"])
def test_register_fragment_is_machine_readable(defect):
    p = REGISTER / ("%s.json" % defect)
    assert p.exists(), "缺少台账片段 %s" % p
    doc = _load(p)
    for k in ("defect_id", "severity", "status", "summary", "evidence", "verification",
              "residual_risk"):
        assert k in doc, (defect, k)
    assert doc["defect_id"] == defect
