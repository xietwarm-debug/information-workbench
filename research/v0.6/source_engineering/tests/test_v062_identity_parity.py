"""
test_v062_identity_parity.py —— 研究侧与生产侧**同一身份规则**的独立校验（v0.6.2 Phase C / ID-02）

本文件只依赖 `se_v06`（研究侧包，不需要 SQLAlchemy / backend 应用），因此可以在
`research/v0.6/source_engineering` 的独立 venv 里跑。它要证明三件事：

  1. 规则**只有一个真源**：`config/source_identity.rules.v1.json`。
     `se_v06.registry.PLATFORM_DOMAINS` / `LEGAL_FORM_SUFFIXES` 必须与该文件的
     `platform_domains` / `legal_form_suffixes` 完全相等 —— 反向排除"研究侧自己硬编码一份"；
  2. 研究侧 `organization_id_for()` 用的是**同一个解析实现**（`backend/app/identity_service`），
     不是复制品：对交付文件里的 390 条真实记录逐条复算，必须与研究侧历史键规则一致；
  3. 平台域名 / 多租户 / 中英别名三个方向的研究侧行为与研究口径一致
     （错误合并与错误拆分各有断言）。

阈值说明（与生产侧测试 `backend/tests/test_v062_identity.py` 对应）：
  * 生产侧负责"两端逐项对拍"（import 双方模块）；
  * 本文件负责"研究侧单独跑也是同一套规则"，两边合起来才覆盖 ID-02 的验收。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[4]
SE_SRC = REPO / "research" / "v0.6" / "source_engineering" / "src"
if str(SE_SRC) not in sys.path:
    sys.path.insert(0, str(SE_SRC))

from se_v06 import registry as R  # noqa: E402

RULES_PATH = REPO / "config" / "source_identity.rules.v1.json"
DELIVERY_V2 = (REPO / "research" / "v0.6.2" / "fusion" / "out"
               / "merged_registry_with_probes.v2.json")


@pytest.fixture(scope="module")
def rules_json() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


# ============================================================ 1. 单一真源
def test_platform_domains_come_from_the_rules_file(rules_json):
    assert R.PLATFORM_DOMAINS == frozenset(d.lower() for d in rules_json["platform_domains"])
    # 关键反例：如果把平台域名清单又写死在研究侧，这里必然失配
    assert "github.com" in R.PLATFORM_DOMAINS
    assert "worldbank.org" in R.PLATFORM_DOMAINS


def test_legal_form_suffixes_come_from_the_rules_file(rules_json):
    assert R.LEGAL_FORM_SUFFIXES == frozenset(s.lower() for s in rules_json["legal_form_suffixes"])
    assert R.organization_slug("Acme Robotics Inc.") == "acmerobotics"
    assert R.organization_slug("Example GmbH") == "example"


def test_rules_engine_is_the_single_implementation(rules_json):
    """研究侧拿到的是**同一个引擎模块**（按文件路径加载 backend 唯一实现）。"""
    assert R.RESOLVER.__name__.endswith("resolver")
    # 引擎读到的是同一份规则文件
    loaded = R.RULES.load()
    assert loaded.version == rules_json["version"]
    assert loaded.sha256 and len(loaded.sha256) == 64
    assert loaded.platform_domains == frozenset(d.lower() for d in rules_json["platform_domains"])


# ============================================================ 2. 平台域名不当机构键
@pytest.mark.parametrize("name,url,platform", [
    ("Alibaba Cloud", "https://github.com/QwenLM/qwen-code", "github.com"),
    ("Baidu", "https://github.com/baidu", "github.com"),
    ("Competition and Markets Authority", "https://www.gov.uk/cma", "gov.uk"),
    ("CERN", "https://zenodo.org/records/1", "zenodo.org"),
])
def test_platform_host_is_not_the_organization_key(name, url, platform):
    oid = R.organization_id_for(name, url)
    assert oid != R.make_id("organization", platform)
    assert oid == R.make_id("organization", R.organization_slug(name))


def test_platform_tenants_are_not_merged():
    a = R.organization_id_for("Alibaba Cloud", "https://github.com/a")
    b = R.organization_id_for("Baidu", "https://github.com/b")
    assert a != b, "同平台不同机构被合并（错误合并）"
    a2 = R.organization_id_for("Competition and Markets Authority", "https://www.gov.uk/cma")
    b2 = R.organization_id_for("Medicines and Healthcare products Regulatory Agency",
                               "https://www.gov.uk/mhra")
    assert a2 != b2


# ============================================================ 3. 名称/语言归一
def test_same_org_two_columns_is_one_key():
    assert R.organization_id_for("Acme", "https://acme.com/news") == \
        R.organization_id_for("Acme", "https://acme.com/blog")


def test_declared_language_alias_merges_and_undeclared_does_not():
    zh = R.organization_id_for("国家统计局", "")
    en = R.organization_id_for("National Bureau of Statistics of China", "")
    assert zh == en, "显式声明的中英别名必须合并"
    # 未声明的一对：只在名称层面不同语言，**不合并**
    zh2 = R.organization_id_for("中国科学院文献情报中心", "")
    en2 = R.organization_id_for("National Science Library, Chinese Academy of Sciences", "")
    assert zh2 != en2, "未声明的中英名称不得自动合并（错误合并）"


def test_world_bank_boundary_is_preserved():
    assert R.organization_id_for("World Bank", "https://worldbank.org") != \
        R.organization_id_for("World Bank Group", "https://data.worldbank.org")


# ============================================================ 4. 390 条交付记录逐条复算
def test_research_side_reproduces_delivery_identities():
    """按**审定调用方式**（带 publisher_name）复算 390 条交付身份，必须逐条一致。

    为什么必须传 `publisher_name`：多品牌机构（Zenodo/CERN、Cell Press/Elsevier、
    Papers with Code/Meta）里 `organization_name` 指向母体，而机构键在 v0.6.1 审定后
    是用**发布主体名**定的（平台域行 → 名称 slug）。审计要求"托管平台 / 原始发布者 /
    所属机构"分开表达，正是这个区别：两参旧接口只能看到母体名。
    """
    records = json.loads(DELIVERY_V2.read_text(encoding="utf-8"))
    assert len(records) == 390
    bad = []
    for rec in records:
        res = R.organization_resolution(
            rec.get("organization_name") or rec.get("publisher_name") or "",
            rec.get("endpoint") or "",
            publisher_name=rec.get("publisher_name") or None)
        if res.organization_id != rec["organization_id"]:
            bad.append((rec["source_id"], rec["organization_id"], res.organization_id, res.rule))
    assert bad == [], "研究侧无法复算 %d 条交付身份：%s" % (len(bad), bad[:5])


def test_two_arg_api_documents_multi_brand_behaviour():
    """两参旧接口（无 publisher_name）在多品牌行上落到母体机构——这是**已知且有意的**差异，
    所以凡是要复现交付身份的调用点都必须传 publisher_name（import/migration 都已如此）。"""
    with_pub = R.organization_resolution("CERN", "https://zenodo.org/records/1",
                                         publisher_name="Zenodo")
    without = R.organization_resolution("CERN", "https://zenodo.org/records/1")
    assert with_pub.organization_id != without.organization_id
    assert with_pub.organization_id == R.make_id("organization", R.organization_slug("Zenodo"))
    assert without.organization_id == R.make_id("organization", R.organization_slug("CERN"))


def test_research_side_resolution_reports_status_and_rule():
    res = R.organization_resolution("Statistics Canada / Statistique Canada",
                                   "https://www150.statcan.gc.ca/t1/tbl1")
    assert res.organization_id.startswith("org_")
    assert res.rule in ("domain", "name", "alias_language", "binding", "name_slug")
    assert res.status in ("confirmed", "needs_review")
