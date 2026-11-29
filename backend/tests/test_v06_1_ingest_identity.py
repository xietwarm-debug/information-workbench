"""
tests/test_v06_1_ingest_identity.py —— v0.6.1 审计 P0-3 回归：publisher 身份不得靠域名猜

锁定的四件事（全部离线，零网络）：
  1. **同域名 ≠ 同机构**：`www.gov.uk` 上两个互不隶属的机构（UK CMA / UK MHRA）
     必须落到**两个**不同的 `pub_id`；这正是 v0.6 的 P0-3（两条源共用
     `pub_id=rgpy5ymwkdmfkypv`，80 条材料全记成 MHRA，其中 40 条实为 CMA）。
  2. **同一机构再次入库仍复用同一 `pub_id`**（幂等：重复 tick 不得制造同义骨架）。
  3. **平台域不触发复用**：`github.com` 上两个不同机构两个 `pub_id`；且
     已存在的平台域 publisher 行**不会**因为"同域名"被复用。
  4. 判定规则本身可测：`names_match()` 的三条规则（相等 / 包含 / 相似度）
     与两侧 `PLATFORM_DOMAINS` 集合一致（后端镜像 vs 研究侧真源，防止漂移）。
"""
from __future__ import annotations

import sys
import uuid
from pathlib import Path

import pytest
from sqlalchemy import select, text

from app.db import session_scope
from app.models import Channel, Endpoint, Publisher
from app.registry import identity, ingest_bridge as ib, service
from app.registry.models import RegistrySource

ROOT = Path(__file__).resolve().parents[2]
REF_SRC = ROOT / "research" / "v0.6" / "source_engineering" / "src"

CMA_NAME = "Competition and Markets Authority (CMA)"
MHRA_NAME = "Medicines and Healthcare products Regulatory Agency (MHRA)"
GITHUB_A = "Alibaba Cloud"
GITHUB_B = "DeepSeek"


# ============================================================ 夹具
class _Box:
    def __init__(self, org_id: str):
        self.org_id = org_id
        self.sources: list[str] = []
        self.extra_pubs: list[str] = []


@pytest.fixture()
def env(db):
    org_id = "org_idt_" + uuid.uuid4().hex[:8]
    with session_scope() as s:
        service.ensure_organization(s, organization_id=org_id,
                                    display_name="identity 回归测试机构 %s" % org_id,
                                    endpoint="https://identity-test.example/")
    box = _Box(org_id)
    yield box
    _cleanup(box)


def _make_source(box: _Box, *, publisher_name: str, endpoint: str,
                 tag: str, country: str = "GB") -> str:
    sid = identity.make_id("source", "ingest-identity-test", tag, uuid.uuid4().hex)
    with session_scope() as s:
        s.add(RegistrySource(
            source_id=sid, organization_id=box.org_id, publisher_key="pub_identity_test",
            publisher_name=publisher_name, independence_key=box.org_id,
            role="primary", publisher_role="primary",
            display_name="identity 回归源 %s" % tag,
            endpoint=endpoint, endpoint_url_key=identity.url_key(endpoint),
            endpoint_kind="rss", adapter="feed_default", adapter_config={},
            observed_format="rss", access_mode="open", country=country, status="verified",
            priority_class=10, poll_interval_minutes=60, enabled=True, soft_deleted=False,
            request_budget_per_run=3, max_items=60, quality_tier="B",
        ))
    box.sources.append(sid)
    return sid


def _triple(sid: str) -> tuple[str, str, str]:
    with session_scope() as s:
        src = s.get(RegistrySource, sid)
        return ib.ensure_legacy_triple(s, src)


def _cleanup(box: _Box) -> None:
    ids = box.sources
    if not ids:
        with session_scope() as s:
            for pub in box.extra_pubs:
                s.execute(text("DELETE FROM publisher WHERE pub_id=:p"), {"p": pub})
            s.execute(text("DELETE FROM organizations WHERE organization_id=:o"), {"o": box.org_id})
        return
    marks = ",".join(":s%d" % i for i in range(len(ids)))
    params = {"s%d" % i: sid for i, sid in enumerate(ids)}
    with session_scope() as s:
        rows = s.execute(text(
            "SELECT legacy_ep_id, legacy_ch_id, legacy_pub_id FROM registry_sources "
            "WHERE source_id IN (%s)" % marks), params).all()
        eps = [r[0] for r in rows if r[0]]
        chs = [r[1] for r in rows if r[1]]
        pubs = [r[2] for r in rows if r[2]]
        s.execute(text("DELETE FROM registry_sources WHERE source_id IN (%s)" % marks), params)
        for ep in eps:
            s.execute(text("DELETE FROM endpoint WHERE ep_id=:e"), {"e": ep})
        for ch in chs:
            s.execute(text("DELETE FROM channel WHERE ch_id=:c"), {"c": ch})
        for pub in list(pubs) + list(box.extra_pubs):
            s.execute(text("DELETE FROM publisher WHERE pub_id=:p"), {"p": pub})
        s.execute(text("DELETE FROM organizations WHERE organization_id=:o "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources WHERE organization_id=:o)"),
                  {"o": box.org_id})


# ============================================================ 1. 同域名不同机构
def test_same_domain_different_institutions_get_two_publishers(env):
    """gov.uk 上两家机构：CMA 与 MHRA 必须各自一个 pub_id（P0-3 的原始复现）。"""
    cma = _make_source(env, publisher_name=CMA_NAME,
                       endpoint="https://www.gov.uk/cma-cases.atom", tag="cma")
    mhra = _make_source(env, publisher_name=MHRA_NAME,
                        endpoint="https://www.gov.uk/drug-safety-update.atom", tag="mhra")
    pub_cma, ch_cma, ep_cma = _triple(cma)
    pub_mhra, ch_mhra, ep_mhra = _triple(mhra)

    assert pub_cma != pub_mhra, "同域名不同机构被并成了同一个 publisher（P0-3 回归）"
    assert ch_cma != ch_mhra and ep_cma != ep_mhra
    with session_scope() as s:
        a = s.get(Publisher, pub_cma)
        b = s.get(Publisher, pub_mhra)
        assert a.name == CMA_NAME and b.name == MHRA_NAME
        # 平台域不得写进 publisher.domain（它是复用键的输入，写进去等于埋雷）
        assert ib.is_platform_host(a.domain or "") is False
        # channel/endpoint 必须挂在各自 publisher 下（否则 articles 外键链会串）
        assert s.get(Channel, ch_cma).pub_id == pub_cma
        assert s.get(Channel, ch_mhra).pub_id == pub_mhra
        assert s.get(Endpoint, ep_cma).ch_id == ch_cma
        assert s.get(Endpoint, ep_mhra).ch_id == ch_mhra


def test_same_domain_similar_name_still_reuses_publisher(env):
    """同域名 + 同机构名（写法略异）→ 仍然复用同一行（"同机构多入口"不能虚高）。"""
    a = _make_source(env, publisher_name="The World Bank Group",
                     endpoint="https://worldbank.example/api/a?%s" % uuid.uuid4().hex[:6],
                     tag="wb-a")
    b = _make_source(env, publisher_name="World Bank",
                     endpoint="https://worldbank.example/api/b?%s" % uuid.uuid4().hex[:6],
                     tag="wb-b")
    pub_a, pub_b = _triple(a)[0], _triple(b)[0]
    assert pub_a == pub_b, "同机构两个入口应共享 publisher（否则入口数会虚高独立数）"


# ============================================================ 2. 幂等
def test_same_institution_second_ingest_reuses_same_publisher(env):
    """同一机构再次入库：pub_id / ch_id / ep_id 全部复用（重复 tick 不得造同义骨架）。"""
    first = _make_source(env, publisher_name=CMA_NAME,
                         endpoint="https://www.gov.uk/cma-cases.atom", tag="cma-idem")
    pub1, ch1, ep1 = _triple(first)
    assert _triple(first) == (pub1, ch1, ep1)          # 同一条源连调两次

    # 另一条源：同一机构、同域名、不同端点 —— 平台域禁止按域名复用，但按"同机构名"必须复用
    second = _make_source(env, publisher_name=CMA_NAME,
                          endpoint="https://www.gov.uk/cma-cases.atom?page=2", tag="cma-idem2")
    pub2, ch2, ep2 = _triple(second)
    assert pub2 == pub1, "同机构（同名）二次入库应复用同一 publisher"
    assert ch2 != ch1 and ep2 != ep1, "不同端点必须是不同 channel/endpoint"
    with session_scope() as s:
        assert len(s.execute(select(Publisher).where(Publisher.name == CMA_NAME)).scalars().all()) == 1


# ============================================================ 3. 平台域不触发复用
def test_platform_domain_never_used_as_publisher_reuse_key(env):
    """github.com 上两家不同机构 → 两个 pub_id；平台域 publisher 行不被"同域名"复用。"""
    a = _make_source(env, publisher_name=GITHUB_A, country="CN",
                     endpoint="https://github.com/alibaba/%s" % uuid.uuid4().hex[:8], tag="gh-a")
    b = _make_source(env, publisher_name=GITHUB_B, country="CN",
                     endpoint="https://github.com/deepseek-ai/%s" % uuid.uuid4().hex[:8], tag="gh-b")
    pub_a, _ch_a, _ep_a = _triple(a)
    pub_b, _ch_b, _ep_b = _triple(b)
    assert pub_a != pub_b, "平台域上的两家机构被并成了一个 publisher"

    # 反过来也成立：先造一行"占用 github.com 域名"的 publisher，新机构不得因同域名被并进去
    decoy_id = ib.publisher_skeleton_id("github.com", "Decoy Org %s" % uuid.uuid4().hex[:6])
    with session_scope() as s:
        s.add(Publisher(pub_id=decoy_id, name="Decoy Org", domain="github.com",
                        source=ib.AUTO_MARK, publisher_status=ib.AUTO_STATUS,
                        n_channels=0, n_endpoints=0))
    env.extra_pubs.append(decoy_id)
    mozilla = _make_source(env, publisher_name="Mozilla",
                           endpoint="https://github.com/mozilla/%s" % uuid.uuid4().hex[:8],
                           tag="gh-c")
    pub_c = _triple(mozilla)[0]
    assert pub_c != decoy_id, "平台域 publisher 行被当成复用键（P0-3 回归）"


# ============================================================ 4. 规则可测 + 两侧同源
def test_names_match_rules_are_documented_and_sane():
    assert ib.names_match(CMA_NAME, CMA_NAME)
    assert not ib.names_match(CMA_NAME, MHRA_NAME)
    assert ib.names_match("The World Bank Group", "World Bank")        # 包含（短名>=8）
    assert not ib.names_match("MHRA", MHRA_NAME)                        # 短名<8 → 不靠包含硬吞
    assert ib.names_match("Federal Reserve Board", "Federal Reserve")   # 相似度
    assert not ib.names_match("GitHub", "Hugging Face")
    assert ib.name_key(CMA_NAME) == "competitionandmarketsauthoritycma"
    # 平台域判定：只认 registrable 精确命中，子域门户不当平台
    assert ib.is_platform_host("www.gov.uk") and ib.is_platform_host("github.com")
    assert ib.is_platform_host("raw.githubusercontent.com")
    assert not ib.is_platform_host("customs.gov.cn") and not ib.is_platform_host("ons.gov.uk")


def test_platform_domains_match_research_side():
    """后端镜像集合必须与研究侧真源逐项相等（漂移即失败）。"""
    if str(REF_SRC) not in sys.path:
        sys.path.insert(0, str(REF_SRC))
    try:
        from se_v06 import registry as ref
    except Exception:                     # pragma: no cover - 研究侧源码不可导入时跳过
        pytest.skip("se_v06 参考实现不可导入")
    assert ib.PLATFORM_DOMAINS == ref.PLATFORM_DOMAINS
    assert ib.is_platform_host("www.gov.uk") == ref.is_platform_domain("www.gov.uk")
    assert ib.name_key(CMA_NAME) == ref.organization_slug(CMA_NAME)
