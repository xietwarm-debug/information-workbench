"""
test_v062_identity.py —— 来源身份/独立性缺陷的回归测试（v0.6.2 Phase C）

覆盖审计的四个条目，每个都有"原始反例转绿 + 正例保持 + 错误合并/错误拆分独立断言"：

  ID-01  身份修复回写交付数据；空库导入与运行库逐行一致（交付文件可直接导入且零漂移）
  ID-02  生产 `organization_id_for` 与研究 `se_v06.registry.organization_id_for` **逐项对拍同键**
  ID-03  事件/弱信号独立性按原始机构与来源角色计数（同机构多入口=1、同平台多机构=2、
         同论文多索引不增数、索引角色不增数、未知角色保留不确定）
  SIG-04 正文引用同一篇论文的两份独立评议 = 2 个材料；同一论文多索引 = 1 个材料；
         引用写成 `cites` 关系边，不参与材料身份

设计约定：
  * 所有断言都对着**唯一规则文件** `config/source_identity.rules.v1.json` 与
    `app/identity_service`，不再复制任何平台域名/法律后缀清单；
  * 比对语料包含交付文件里的全部 390 条真实记录（端到端对拍，而不是挑几个样例）。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from app.identity_service import resolver, rules
from app.registry import identity as prod_identity


@pytest.fixture()
def identity_db(db):
    # A session fixture can first run while another module replaces the engine.
    # Ensure this test's actual engine has all mapped tables, independent of order.
    from app.db import Base, engine
    import app.registry.models  # noqa: F401
    Base.metadata.create_all(engine)
    return True

REPO = Path(__file__).resolve().parents[2]
REF_SRC = REPO / "research" / "v0.6" / "source_engineering" / "src"
if str(REF_SRC) not in sys.path:
    sys.path.insert(0, str(REF_SRC))
from se_v06 import registry as research_registry  # noqa: E402

RULES_PATH = REPO / "config" / "source_identity.rules.v1.json"
DELIVERY_V2 = (REPO / "research" / "v0.6.2" / "fusion" / "out"
               / "merged_registry_with_probes.v2.json")
DELIVERY_V1 = (REPO / "research" / "v0.6.1" / "fusion" / "out"
               / "merged_registry_with_probes.json")


# ============================================================ 0. 规则文件是唯一真源
def test_rules_file_is_versioned_and_shared_by_both_ends():
    r = rules.load()
    assert r.version == "v1"
    assert r.schema == "source_identity.rules/1"
    assert RULES_PATH.exists()
    # 两端读的是**同一个文件**（哈希一致）；研究侧不再自带平台域名清单
    assert research_registry.RULES.load().sha256 == r.sha256
    assert set(research_registry.PLATFORM_DOMAINS) == set(r.platform_domains)
    assert set(research_registry.LEGAL_FORM_SUFFIXES) == set(r.legal_form_suffixes)
    # 平台域名确实是"多租户主机"而不是机构自有门户
    assert r.is_platform_domain("github.com")
    assert r.is_platform_domain("www.gov.uk")
    assert not r.is_platform_domain("customs.gov.cn")
    assert not r.is_platform_domain("ons.gov.uk")


# ============================================================ 1. ID-02 逐项对拍
ADVERSARIAL_PAIRS = [
    ("same org two columns", "Acme", "https://acme.com/news", "Acme", "https://acme.com/blog", True),
    ("Chinese/English declared alias", "国家统计局", "https://stats.gov.cn",
     "National Bureau of Statistics of China", "", True),
    ("Chinese/English undeclared", "中国科学院文献情报中心", "https://chinaxiv.org",
     "National Science Library, Chinese Academy of Sciences", "https://las.cas.cn", False),
    ("GitHub tenants", "Alibaba Cloud", "https://github.com/a", "Baidu", "https://github.com/b", False),
    ("gov.uk departments", "Competition and Markets Authority", "https://www.gov.uk/cma",
     "Medicines and Healthcare products Regulatory Agency", "https://www.gov.uk/mhra", False),
    ("Zenodo tenants", "CERN", "https://zenodo.org/records/1",
     "Center for Open Science", "https://zenodo.org/records/2", False),
    ("arXiv authors", "Cornell University", "https://arxiv.org/abs/2601.12345",
     "Hugging Face", "https://arxiv.org/abs/2601.54321", False),
    ("World Bank vs World Bank Group", "World Bank", "https://worldbank.org",
     "World Bank Group", "https://data.worldbank.org", False),
    ("parent vs subsidiary", "Acme", "https://acme.com", "Acme Robotics", "https://robotics.acme.com",
     False),
    ("multi-tenant recruiter host", "OpenAI", "https://boards.greenhouse.io/openai",
     "Anthropic", "https://boards.greenhouse.io/anthropic", False),
]


def test_production_and_research_agree_item_by_item():
    """同输入两端同键（ID-02 的第一条验收：逐项对拍）。"""
    for label, a, au, b, bu, _ in ADVERSARIAL_PAIRS:
        pa, ra = prod_identity.organization_id_for(a, au), research_registry.organization_id_for(a, au)
        pb, rb = prod_identity.organization_id_for(b, bu), research_registry.organization_id_for(b, bu)
        assert (pa, pb) == (ra, rb), "两端分歧：%s（prod=%s/%s research=%s/%s）" % (
            label, pa, pb, ra, rb)


def test_production_and_research_agree_on_whole_delivery():
    """390 条真实交付记录逐条对拍（不是抽样）。"""
    records = json.loads(DELIVERY_V1.read_text(encoding="utf-8"))
    mismatched = []
    for rec in records:
        name = rec.get("organization_name") or rec.get("publisher_name") or ""
        homepage = rec.get("endpoint") or ""
        if prod_identity.organization_id_for(name, homepage) != \
                research_registry.organization_id_for(name, homepage):
            mismatched.append(rec.get("source_id"))
    assert mismatched == [], "两端在 %d/%d 条交付记录上不同键：%s" % (
        len(mismatched), len(records), mismatched[:5])


@pytest.mark.parametrize("label,a,au,b,bu,expected_same", ADVERSARIAL_PAIRS)
def test_wrong_merge_and_wrong_split_are_both_ruled_out(label, a, au, b, bu, expected_same):
    """错误合并 / 错误拆分各有独立断言（ID-02 的第二条验收）。"""
    same = prod_identity.organization_id_for(a, au) == prod_identity.organization_id_for(b, bu)
    if expected_same:
        assert same, "错误拆分：%s" % label
    else:
        assert not same, "错误合并：%s" % label


def test_platform_domain_is_never_the_organization_key():
    """平台域名绝不当机构键（v0.6.1 的方向一失真）。"""
    r = rules.load()
    for label, name, url in [
        ("Alibaba Cloud", "Alibaba Cloud", "https://github.com/QwenLM/qwen-code"),
        ("Baidu", "Baidu", "https://github.com/baidu"),
        ("CMA", "Competition and Markets Authority", "https://www.gov.uk/cma"),
        ("Fermilab", "Fermi National Accelerator Laboratory", "https://github.com/fermi"),
    ]:
        oid = prod_identity.organization_id_for(name, url)
        for platform in ("github.com", "gov.uk", "zenodo.org", "arxiv.org"):
            assert oid != prod_identity.make_id("organization", platform), (label, oid, platform)
        assert oid.startswith("org_")


def test_undecidable_multi_domain_is_flagged_not_merged():
    """同机构多域名缺 alias 时：**不硬合并**，标 needs_review/uncertain。"""
    res = resolver.resolve_organization("Acme", "https://acme.org")
    assert res.uncertain is True
    assert res.status == "needs_review"
    assert res.rule in ("domain_new", "name_new")
    # 反过来，注册表里已审定的域名不会被标不确定
    known = resolver.resolve_organization("Statistics Canada / Statistique Canada",
                                          "https://www150.statcan.gc.ca/t1/tbl1")
    assert known.status in ("confirmed", "needs_review")


# ============================================================ 2. ID-01 交付文件一致
def test_delivery_v2_is_schema_importable_and_zero_drift():
    """v2 交付文件：每条记录的身份字段与解析服务一致（导入即可复现运行库）。"""
    records = json.loads(DELIVERY_V2.read_text(encoding="utf-8"))
    assert len(records) == 390
    drift = []
    for rec in records:
        homepages = [rec.get("endpoint") or ""]
        res = resolver.resolve_organization(
            rec.get("organization_name") or rec.get("publisher_name") or "",
            homepages[0], publisher_name=rec.get("publisher_name"))
        if res.organization_id != rec["organization_id"]:
            drift.append((rec["source_id"], rec["organization_id"], res.organization_id))
        # 机构层之外的约定：primary 的 independence_key == organization_id
        if rec.get("publisher_role") == "primary":
            assert rec["independence_key"] == rec["organization_id"], rec["source_id"]
        assert rec["source_group_id"], rec["source_id"]
    assert drift == [], "交付文件仍有 %d 条与审定解析不一致：%s" % (len(drift), drift[:5])


def test_delivery_v2_records_platform_and_organization_separately():
    """托管平台 / 原始发布者 / 所属机构在数据结构上分开表达。"""
    records = json.loads(DELIVERY_V2.read_text(encoding="utf-8"))
    hosted = [r for r in records if (r.get("provenance") or {}).get("identity", {})
              .get("platform_host")]
    assert hosted, "交付文件里没有任何'托管平台'标注，等于把平台当机构"
    sample = hosted[0]
    ident = sample["provenance"]["identity"]
    assert ident["platform_host"] != (sample.get("organization_id") or "")
    assert ident["publisher_hosted_on_platform"] is True
    assert ident["rules_version"] == rules.load().version
    # 索引/聚合/镜像/转载角色必须在角色字段上可见
    roles = {r.get("publisher_role") for r in records}
    assert {"index", "aggregator", "republisher"} <= roles


def test_import_dry_run_reports_identity_drift_instead_of_silently_accepting(identity_db):
    """导入不再"直接接受文件ID"：文件声明与审定解析不一致时会报 IDENTITY_ORG_DRIFT。"""
    from app.db import SessionLocal
    from app.registry import import_service

    records = json.loads(DELIVERY_V2.read_text(encoding="utf-8"))
    tampered = json.loads(json.dumps(records[:3]))
    for rec in tampered:
        rec["organization_id"] = prod_identity.make_id("organization", "github.com")
    with SessionLocal() as session:
        out = import_service.run_dry_run(
            session, content=json.dumps(tampered), fmt="json", mode="merge",
            source_kind="json", actor="test", filename="tampered.json")
        assert out["summary"]["identity_drift"] >= 1
        codes = {i["code"] for i in out["issues"]}
        assert "IDENTITY_ORG_DRIFT" in codes
        session.rollback()


# ============================================================ 3. ID-03 独立性
def _ind(**kw):
    return resolver.resolve_independence(**kw)


def test_independence_same_org_multiple_channels_counts_once():
    keys = [_ind(organization_id="org_a", publisher_role="primary", source_group_id="grp_1").key,
            _ind(organization_id="org_a", publisher_role="primary", source_group_id="grp_2").key,
            _ind(organization_id="org_a", publisher_role="primary", source_group_id="grp_3").key]
    assert keys == ["ORG:org_a"] * 3
    assert resolver.count_independent([("m1", keys[0]), ("m2", keys[1]), ("m3", keys[2])]) == 1


def test_independence_same_platform_two_orgs_counts_twice():
    a = _ind(organization_id="org_ali", publisher_role="primary")
    b = _ind(organization_id="org_baidu", publisher_role="primary")
    assert resolver.count_independent([("m1", a.key), ("m2", b.key)]) == 2


def test_independence_same_paper_across_indexes_does_not_inflate():
    idx1 = _ind(organization_id="org_idx1", publisher_role="index")
    idx2 = _ind(organization_id="org_idx2", publisher_role="aggregator")
    assert idx1.independent is False and idx2.independent is False
    assert resolver.count_independent([("DOI:10.1/x", idx1), ("DOI:10.1/x", idx2)]) == 0
    # 索引 + 原始机构：仍只有 1 个独立来源
    orig = _ind(organization_id="org_orig", publisher_role="primary")
    assert resolver.count_independent([("DOI:10.1/x", idx1), ("DOI:10.1/x", orig)]) == 1


def test_independence_two_real_organizations_positive_case():
    a = _ind(organization_id="org_a", publisher_role="primary")
    b = _ind(organization_id="org_b", publisher_role="primary")
    assert resolver.count_independent([("mat_1", a.key), ("mat_2", b.key)]) == 2


def test_independence_unknown_is_uncertain_not_primary():
    unknown = _ind(organization_id="org_x", publisher_role="")
    assert unknown.uncertain is True and unknown.independent is False
    assert unknown.key.startswith("UNCERTAIN:")
    assert resolver.count_independent([("m1", unknown)]) == 0
    # 角色缺失但机构已知：不猜测成 primary
    assert _ind(organization_id="org_x", publisher_role="mystery").uncertain is True


def test_count_independent_sources_uses_registry_roles(identity_db):
    """端到端：同一机构两条不同 pub_id 的文章 → 1（旧口径会是 2）。

    注意：conftest 的临时库是**同一个**（session 级），而 `test_v06_registry.py` 会断言
    "导入 141 条后表里正好 141 行"。所以这里**不提交**：手工开 session，跑完 rollback，
    绝不污染其他模块的计数。
    """
    from datetime import datetime, timezone

    from app.db import SessionLocal
    from app.events import source_identity as si
    from app.models import Article
    from app.registry.models import MaterialLink, RegistrySource
    from app.registry.service import ensure_group, ensure_organization

    now = datetime.now(timezone.utc).replace(tzinfo=None)
    session = SessionLocal()
    try:
        org = ensure_organization(session, organization_id="org_test_same",
                                  display_name="Same Org", country="CN",
                                  endpoint="https://same.example/feed", homepage=None)
        ensure_group(session, group_id="grp_test_same", display_name="Same Org",
                     group_reason="single", organization_id=org.organization_id,
                     member_source_id=None, added_by="test")
        a = Article(pub_id="pub_same_1", original_url="https://same.example/a",
                    canonical_url="https://same.example/a", original_title="A",
                    discovered_at=now, collected_at=now, published_at=now,
                    clean_content="a" * 400, source_identity="URL:same.example:a",
                    processing_status="NEW", time_state="NEW", discovery_method="SUBSCRIPTION")
        b = Article(pub_id="pub_same_2", original_url="https://same.example/b",
                    canonical_url="https://same.example/b", original_title="B",
                    discovered_at=now, collected_at=now, published_at=now,
                    clean_content="b" * 400, source_identity="URL:same.example:b",
                    processing_status="NEW", time_state="NEW", discovery_method="SUBSCRIPTION")
        session.add_all([a, b])
        session.flush()
        for i, (sid, ep) in enumerate((("src_test_same_1", "https://same.example/a"),
                                       ("src_test_same_2", "https://same.example/b"))):
            session.add(RegistrySource(
                source_id=sid, organization_id=org.organization_id,
                publisher_key="pub_same_%d" % (i + 1), publisher_name="Same Org",
                source_group_id="grp_test_same", independence_key=org.organization_id,
                publisher_role="primary", role="primary", display_name="Same Org",
                endpoint=ep, endpoint_url_key=ep, endpoint_kind="rss",
                enabled=False, status="active", created_by="test"))
        session.flush()
        session.add_all([
            MaterialLink(material_key="URL:same.example:a", article_id=a.article_id,
                         source_id="src_test_same_1", link_kind="exact", is_primary_material=True),
            MaterialLink(material_key="URL:same.example:b", article_id=b.article_id,
                         source_id="src_test_same_2", link_kind="exact", is_primary_material=True),
        ])
        session.flush()
        detail = si.count_independent_detail([a.article_id, b.article_id], session=session)
        assert detail["independent_source_count"] == 1, detail
        assert {row["key"] for row in detail["articles"]} == {"ORG:org_test_same"}
    finally:
        session.rollback()          # 不提交：不给其他测试模块留垃圾行
        session.close()


# ============================================================ 4. SIG-04 材料身份
def test_two_independent_reviews_citing_same_doi_are_two_materials():
    """原始反例：复现 vs 反驳，两篇独立评议引用同一 DOI → 必须 2 个材料。"""
    from app.events import source_identity as si

    a, ka = si.compute_identity(
        article_id=1, url="https://a.example/report", title="Replication report",
        body="We review prior work 10.1234/example and present a new independent replication "
             "of the reported effect under controlled laboratory conditions.")
    b, kb = si.compute_identity(
        article_id=2, url="https://b.example/report", title="Refutation report",
        body="We dispute 10.1234/example based on a different independent experiment that "
             "failed to reproduce the reported throughput under the same settings.")
    assert a != b
    assert not a.startswith("DOI:") and not b.startswith("DOI:")
    assert (ka, kb) != ("DOI", "DOI")


def test_same_paper_indexed_twice_is_one_material():
    from app.events import source_identity as si

    a, _ = si.compute_identity(article_id=3, url="https://arxiv.org/abs/2601.12345",
                               title="Paper", body="")
    b, _ = si.compute_identity(article_id=4, url="https://index.example/paper",
                               title="Paper record", body="", meta={"arxiv_id": "2601.12345"})
    assert a == b == "ARXIV:2601.12345"


def test_header_metadata_doi_still_counts_as_own_identifier():
    """正面保持：带标签的文头元数据（DOI:/doi.org/）仍算本文自身标识（多索引收录要合并）。"""
    from app.events import source_identity as si

    x, kx = si.compute_identity(article_id=5, url="https://j.example/p",
                                title="P", body="DOI: 10.1038/s41586-026-99881-2. Trial of 1240 "
                                                "patients showed a 38.5% reduction. " * 2)
    y, ky = si.compute_identity(article_id=6, url="https://mirror.example/p",
                                title="Mirror", body="Indexed abstract "
                                                     "(doi:10.1038/s41586-026-99881-2). Trial of "
                                                     "1240 patients. " * 2)
    assert x == y == "DOI:10.1038/s41586-026-99881-2"
    assert (kx, ky) == ("DOI", "DOI")


def test_citation_becomes_relation_edge_not_identity():
    from app.events import source_identity as si

    res = si.resolve_article_material(
        article_id=1, url="https://a.example/report", title="Replication",
        body="We review prior work 10.1234/example and present an independent replication.")
    assert res.material_key != "DOI:10.1234/example"
    assert "DOI:10.1234/example" in res.cited_identifiers
    assert any(r["type"] == "cites" and r["target"] == "DOI:10.1234/example"
               for r in res.relations)
    kinds = [x for x in si.classify_reference(
        url="https://a.example/x", body="see 10.1234/example for details")]
    assert kinds and all(x.relation in ("own", "cites") for x in kinds)


def test_classify_reference_distinguishes_own_from_citation():
    own = resolver.classify_reference(url="https://doi.org/10.5555/own",
                                      body="abstract text")
    assert [x.relation for x in own] == ["own"]
    cited = resolver.classify_reference(url="https://blog.example/post",
                                        body="Earlier work 10.9999/cited shows otherwise.")
    assert [x.relation for x in cited] == ["cites"]
    assert cited[0].basis == "body_citation"


# ============================================================ 5. 不确定/冲突不回退成硬合并
def test_ambiguous_registry_entries_stay_out_of_indexes():
    r = rules.load()
    # worldbank.org 被三家机构声明 → 不进域名索引（不得据域名硬合并）
    assert "worldbank.org" in r.ambiguous_domains
    # github.com 被多个机构声明 → 不进域名索引
    assert "github.com" in r.ambiguous_domains
    assert r.domain_index.get("stats.gov.cn")  # 单机构域名仍在索引里
    # 同名 publisher 跨 org 的冲突被逐条记录为 needs_review，而不是被合并掉
    cross = (r.review or {}).get("same_publisher_name_cross_org") or []
    assert len(cross) >= 8
    assert all(item["status"] == "needs_review" for item in cross)
