#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
identity_repro.py —— 四个身份缺陷的**独立复现**（before）与当前状态（after）并排记录

复现原则（与审计一致）：
  * 离线、合成语料 + 真实函数调用；不联网、不调用 AI；
  * before 侧用的是 **git HEAD 基线（e7a4ead）的原始模块**：脚本把
    `backend/app/registry/identity.py`、`research/v0.6/source_engineering/src/se_v06/registry.py`、
    `backend/app/events/source_identity.py` 三份历史内容从 git 里取出来，写到临时目录后
    按模块名加载（历史版本没有相对导入，因此可直接加载），从而**不是**用我的新实现冒充旧实现；
  * 运行库只读自己的副本（`data/runtime/v062_ident.db`），绝不碰主副本。

输出：
    research/v0.6.2/records/identity_repro/before.json
    research/v0.6.2/records/identity_repro/after.json
    research/v0.6.2/records/identity_repro/summary.json

用法（backend 目录，PYTHONPATH=.）：

    python ../research/v0.6.2/scripts/identity_repro.py
"""
from __future__ import annotations

import importlib.util
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
SE_SRC = REPO / "research" / "v0.6" / "source_engineering" / "src"
for _p in (str(BACKEND), str(SE_SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DB = REPO / "data" / "runtime" / "v062_ident.db"
FUSION_V1 = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry_with_probes.json"
FUSION_V2 = REPO / "research" / "v0.6.2" / "fusion" / "out" / "merged_registry_with_probes.v2.json"
OUT = REPO / "research" / "v0.6.2" / "records" / "identity_repro"
BASELINE = "e7a4ead"

#: 审计 02 §对抗语料的身份对
#: `expected_same` 语义：True=必须同键；False=必须不同键；None=**不可判定**（同机构多域名
#: 缺少显式 alias），此时正确行为是"两端一致且标记 needs_review/uncertain"，而不是硬合并。
PAIRS = [
    ("same organization two columns", "Acme", "https://acme.com/news", "Acme", "https://acme.com/blog", True),
    ("same organization two domains (no alias → undecidable)", "Acme", "https://acme.com",
     "Acme", "https://acme.org", None),
    ("Chinese/English same org (declared alias)", "国家统计局", "https://stats.gov.cn",
     "National Bureau of Statistics of China", "", True),
    ("Chinese/English undeclared pair (must NOT merge by name)", "中国科学院文献情报中心",
     "https://chinaxiv.org", "National Science Library, Chinese Academy of Sciences",
     "https://las.cas.cn", False),
    ("GitHub tenants (platform, different orgs)", "Alibaba Cloud", "https://github.com/a",
     "Baidu", "https://github.com/b", False),
    ("government departments on gov.uk", "Competition and Markets Authority", "https://www.gov.uk/cma",
     "Medicines and Healthcare products Regulatory Agency", "https://www.gov.uk/mhra", False),
    ("Zenodo tenants", "CERN", "https://zenodo.org/records/1",
     "Center for Open Science", "https://zenodo.org/records/2", False),
    ("arXiv authors", "Cornell University", "https://arxiv.org/abs/2601.12345",
     "Hugging Face", "https://arxiv.org/abs/2601.54321", False),
    ("World Bank vs World Bank Group (boundary kept)", "World Bank", "https://worldbank.org",
     "World Bank Group", "https://data.worldbank.org", False),
    ("parent vs subsidiary", "Acme", "https://acme.com", "Acme Robotics", "https://robotics.acme.com", False),
]

#: SIG-04 语料
CITING_BODY_A = ("We review prior work 10.1234/example and present a new independent replication "
                 "of the reported effect under controlled laboratory conditions.")
CITING_BODY_B = ("We dispute 10.1234/example based on a different independent experiment that "
                 "failed to reproduce the reported throughput under the same settings.")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_baseline_module(git_path: str, module_name: str):
    """把 git HEAD 的历史文件内容写成临时模块并导入（保留基线语义，不伪装）。

    `backend/app/events/source_identity.py` 用的是相对导入（`from ..db import …`），
    因此给它配一个临时包 `iw_base`（子包 events + 三个只是转发的兄弟模块），
    这样历史函数体可以原样运行，而不是被我改写的版本冒充。
    """
    src = subprocess.run(["git", "show", "%s:%s" % (BASELINE, git_path)], cwd=str(REPO),
                         capture_output=True)
    if src.returncode != 0:
        raise RuntimeError("git show 失败：%s\n%s" % (git_path, src.stderr.decode("utf-8", "ignore")))
    text = src.stdout.decode("utf-8")
    tmp = Path(tempfile.mkdtemp(prefix="iw_baseline_"))
    if "..db import" in text or "../models import" in text:
        pkg = tmp / "iw_base"
        (pkg / "events").mkdir(parents=True, exist_ok=True)
        (pkg / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "events" / "__init__.py").write_text("", encoding="utf-8")
        (pkg / "db.py").write_text("from app.db import raw_connect, session_scope\n",
                                   encoding="utf-8")
        (pkg / "models.py").write_text("from app.models import Article\n", encoding="utf-8")
        (pkg / "event_models.py").write_text(
            "from app.event_models import Event, EventArticle, EventClaim\n", encoding="utf-8")
        (pkg / "research_models.py").write_text(
            "from app.research_models import EvidenceDiscovery\n", encoding="utf-8")
        target = pkg / "events" / ("%s.py" % module_name)
        target.write_text(text, encoding="utf-8")
        if str(tmp) not in sys.path:
            sys.path.insert(0, str(tmp))
        return importlib.import_module("iw_base.events.%s" % module_name)
    path = tmp / ("%s.py" % module_name)
    path.write_text(text, encoding="utf-8")
    spec = importlib.util.spec_from_file_location(module_name, str(path))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = mod
    spec.loader.exec_module(mod)
    return mod


# --------------------------------------------------------------------- ID-02
def identity_pairs(prod_for, research_for) -> list[dict]:
    out = []
    for label, a, au, b, bu, expect_same in PAIRS:
        pa, pb = prod_for(a, au), prod_for(b, bu)
        ra, rb = research_for(a, au), research_for(b, bu)
        got_same = pa == pb
        out.append({
            "case": label,
            "expected_same": expect_same,
            "production_same": got_same,
            "research_same": ra == rb,
            "production_ids": [pa, pb],
            "research_ids": [ra, rb],
            "parity": pa == ra and pb == rb,
            "semantic_ok": (None if expect_same is None else got_same == expect_same),
        })
    return out


# --------------------------------------------------------------------- ID-01
def delivery_drift() -> dict:
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    db = {r["source_id"]: dict(r) for r in con.execute(
        "SELECT source_id, organization_id, publisher_key, source_group_id, independence_key"
        " FROM registry_sources")}
    con.close()
    out = {}
    for tag, path in (("v0.6.1_delivery", FUSION_V1), ("v0.6.2_delivery", FUSION_V2)):
        if not path.exists():
            continue
        recs = json.loads(path.read_text(encoding="utf-8"))
        diff = {"organization_id": [], "publisher_key": [], "source_group_id": [],
                "independence_key": []}
        for rec in recs:
            row = db.get(rec["source_id"])
            if not row:
                continue
            pairs = (("organization_id", rec.get("organization_id"), row["organization_id"]),
                     ("publisher_key", rec.get("publisher_id"), row["publisher_key"]),
                     ("source_group_id", rec.get("source_group_id"), row["source_group_id"]),
                     ("independence_key", rec.get("independence_key"), row["independence_key"]))
            for field, fv, dv in pairs:
                if (fv or "") != (dv or ""):
                    diff[field].append({"source_id": rec["source_id"],
                                        "file": fv, "db": dv})
        out[tag] = {"file": str(path.relative_to(REPO)), "records": len(recs),
                    "diff_counts": {k: len(v) for k, v in diff.items()},
                    "org_diff_sample": diff["organization_id"][:10]}
    return out


# --------------------------------------------------------------------- ID-03
def independence_case():
    """同一机构的两个不同 legacy publisher 入口：旧口径=2（虚增），新口径=1。"""
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    rows = [dict(r) for r in con.execute(
        "SELECT source_id, legacy_pub_id, organization_id, publisher_name, publisher_role"
        " FROM registry_sources")]
    con.close()
    by_org: dict[str, list[dict]] = {}
    for r in rows:
        if r["publisher_role"] == "primary" and r["legacy_pub_id"]:
            by_org.setdefault(r["organization_id"], []).append(r)

    # 找一个机构下"两个及以上不同 legacy_pub_id"的例子；没有就用 github 上的两个租户
    multi = {org: rs for org, rs in by_org.items() if len({x["legacy_pub_id"] for x in rs}) > 1}
    sample_org, sample = (next(iter(multi.items())) if multi else (None, []))
    # 同平台、不同机构（同一 legacy pub_id 的 github 来源）与"同材料多索引"另算
    index_rows = [r for r in rows if r["publisher_role"] in ("index", "aggregator", "mirror",
                                                             "syndication", "republisher")]
    return {
        "orgs_with_multiple_legacy_publishers": len(multi),
        "sample": {
            "organization_id": sample_org,
            "legacy_pub_ids": sorted({x["legacy_pub_id"] for x in sample}) if sample else [],
            "old_key_semantics": "PUB:<legacy_pub_id>（每个 legacy 入口算一个独立源）",
            "old_independent_count": len({x["legacy_pub_id"] for x in sample}) if sample else 0,
            "new_key_semantics": "ORG:<organization_id>（同机构多入口 = 1）",
            "new_independent_count": 1 if sample else 0,
        },
        "non_independent_role_sources": len(index_rows),
        "note": ("审计已确认运行快照里'同 org 多 legacy pub'为 0，即现有数据尚未实际虚增；"
                 "本项复现的是**口径缺口**（旧口径无法表达机构/角色），不是声称线上数字一定错。"),
    }


def independence_behavior():
    """直接对新实现跑一组合成用例，记录 after 数字。"""
    from app.events import source_identity as si
    from app.identity_service import resolver

    cases = {}
    # 同机构两栏目（registry 有机构 + primary 角色）→ 1
    cases["same_org_two_columns"] = resolver.count_independent([
        ("mat_a", resolver.resolve_independence(organization_id="org_x", publisher_role="primary",
                                                source_group_id="grp_a").key),
        ("mat_b", resolver.resolve_independence(organization_id="org_x", publisher_role="primary",
                                                source_group_id="grp_b").key),
    ])
    # 同平台两个独立机构 → 2
    cases["same_platform_two_orgs"] = resolver.count_independent([
        ("mat_a", resolver.resolve_independence(organization_id="org_a",
                                                publisher_role="primary").key),
        ("mat_b", resolver.resolve_independence(organization_id="org_b",
                                                publisher_role="primary").key),
    ])
    # 同一论文被两个索引收录 → 两个索引角色都不计独立来源
    cases["same_paper_two_indexes"] = resolver.count_independent([
        ("DOI:10.1/x", resolver.resolve_independence(organization_id="org_idx1",
                                                     publisher_role="index").key),
        ("DOI:10.1/x", resolver.resolve_independence(organization_id="org_idx2",
                                                     publisher_role="index").key),
    ])
    # 索引 + 原始机构 → 1
    cases["index_plus_primary"] = resolver.count_independent([
        ("DOI:10.1/x", resolver.resolve_independence(organization_id="org_idx",
                                                     publisher_role="index").key),
        ("DOI:10.1/x", resolver.resolve_independence(organization_id="org_orig",
                                                     publisher_role="primary").key),
    ])
    # 两个确实独立的机构 → 2（正例）
    cases["two_real_independent_orgs"] = resolver.count_independent([
        ("mat_a", resolver.resolve_independence(organization_id="org_a",
                                                publisher_role="primary").key),
        ("mat_b", resolver.resolve_independence(organization_id="org_b",
                                                publisher_role="primary").key),
    ])
    # 未知角色 → 不计独立，且标 uncertain
    unknown = resolver.resolve_independence(organization_id="org_z")
    cases["unknown_role"] = {"count": resolver.count_independent([("mat_a", unknown.key)]),
                             "uncertain": unknown.uncertain, "independent": unknown.independent}
    cases["material_identity_note"] = si.compute_identity(
        article_id=1, url="https://a.example/x", title="t", body="plain body text")[1]
    return cases


# --------------------------------------------------------------------- SIG-04
def sig04(compute_identity) -> dict:
    a = compute_identity(article_id=1, url="https://a.example/report",
                         title="Replication report", body=CITING_BODY_A)
    b = compute_identity(article_id=2, url="https://b.example/report",
                         title="Refutation report", body=CITING_BODY_B)
    same_paper = [
        compute_identity(article_id=3, url="https://arxiv.org/abs/2601.12345",
                         title="Paper", body=""),
        compute_identity(article_id=4, url="https://index.example/paper", title="Paper record",
                         body="", meta={"arxiv_id": "2601.12345"}),
    ]
    return {
        "two_independent_reviews_same_doi": {
            "keys": [a[0], b[0]],
            "material_count": len({a[0], b[0]}),
            "expected": 2,
            "verdict": "PASS" if len({a[0], b[0]}) == 2 else "FAIL",
        },
        "same_paper_two_indexes": {
            "keys": [same_paper[0][0], same_paper[1][0]],
            "material_count": len({same_paper[0][0], same_paper[1][0]}),
            "expected": 1,
            "verdict": "PASS" if len({same_paper[0][0], same_paper[1][0]}) == 1 else "FAIL",
        },
    }


def sig04_relations() -> dict:
    """after：引用变成关系边（cites），并可查。"""
    from app.events import source_identity as si

    res = si.resolve_article_material(article_id=1, url="https://a.example/report",
                                     title="Replication", body=CITING_BODY_A)
    return {
        "material_key": res.material_key,
        "own_identifiers": list(res.own_identifiers),
        "cited_identifiers": list(res.cited_identifiers),
        "relations": [dict(r) for r in res.relations],
        "relation_type": res.relations[0]["type"] if res.relations else None,
    }


def main() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    before: dict = {"generated_at": _now(), "baseline": BASELINE,
                    "scope": "OFFLINE 合成语料 + 真实函数；不联网、不调用 AI", "defects": {}}
    after: dict = {"generated_at": _now(), "baseline": BASELINE,
                   "scope": "当前工作树（v0.6.2 Phase C 修复后）", "defects": {}}

    # ---- before：用基线模块
    base_prod = load_baseline_module("backend/app/registry/identity.py", "iw_baseline_identity")
    base_research = load_baseline_module(
        "research/v0.6/source_engineering/src/se_v06/registry.py", "iw_baseline_se_registry")
    base_si = load_baseline_module("backend/app/events/source_identity.py", "iw_baseline_source_identity")

    from app.registry import identity as prod_identity
    from se_v06 import registry as research_registry
    from app.events import source_identity as now_si

    before["defects"]["ID-01"] = delivery_drift()
    after["defects"]["ID-01"] = before["defects"]["ID-01"]

    before["defects"]["ID-02"] = identity_pairs(base_prod.organization_id_for,
                                                base_research.organization_id_for)
    after["defects"]["ID-02"] = identity_pairs(prod_identity.organization_id_for,
                                               research_registry.organization_id_for)

    before["defects"]["ID-03"] = {**independence_case(),
                                  "counting_semantics": "publisher_key_of() = PUB:<pub_id>（不读机构/角色）"}
    after["defects"]["ID-03"] = {**independence_case(), "behavior": independence_behavior()}

    # SIG-04 before：基线 compute_identity 是纯函数，可直接调用
    before["defects"]["SIG-04"] = {**sig04(base_si.compute_identity),
                                   "relations": "无：正文里的 DOI 直接变成材料键，没有关系边"}
    after["defects"]["SIG-04"] = {**sig04(now_si.compute_identity), "relations": sig04_relations()}

    # ---- 汇总数字
    id02_before = sum(1 for x in before["defects"]["ID-02"] if x["production_same"] != x["research_same"])
    id02_after = sum(1 for x in after["defects"]["ID-02"] if not x["parity"])
    id02_wrong_before = sum(1 for x in before["defects"]["ID-02"] if x["semantic_ok"] is False)
    id02_wrong_after = sum(1 for x in after["defects"]["ID-02"] if x["semantic_ok"] is False)
    summary = {
        "generated_at": _now(),
        "baseline": BASELINE,
        "ID-01": {
            "before_org_diff_rows": before["defects"]["ID-01"]["v0.6.1_delivery"]["diff_counts"]["organization_id"],
            "after_org_diff_rows": after["defects"]["ID-01"].get("v0.6.2_delivery", {}).get(
                "diff_counts", {}).get("organization_id"),
            "note": "before = v0.6.1 交付文件与运行库；after = v0.6.2 重建文件与（已迁移的）运行库",
        },
        "ID-02": {
            "before_parity_failures": id02_before,
            "after_parity_failures": id02_after,
            "before_wrong_cases": id02_wrong_before,
            "after_wrong_cases": id02_wrong_after,
            "cases": len(PAIRS),
        },
        "ID-03": {
            "old_semantics": "PUB:<pub_id>",
            "new_semantics": "ORG:<organization_id> / GROUP:<...> / UNCERTAIN:<...>",
            "same_org_two_columns_after": after["defects"]["ID-03"]["behavior"]["same_org_two_columns"],
            "same_platform_two_orgs_after": after["defects"]["ID-03"]["behavior"]["same_platform_two_orgs"],
            "same_paper_two_indexes_after": after["defects"]["ID-03"]["behavior"]["same_paper_two_indexes"],
            "two_real_independent_orgs_after": after["defects"]["ID-03"]["behavior"]["two_real_independent_orgs"],
        },
        "SIG-04": {
            "before_review_material_count": before["defects"]["SIG-04"]["two_independent_reviews_same_doi"]["material_count"],
            "after_review_material_count": after["defects"]["SIG-04"]["two_independent_reviews_same_doi"]["material_count"],
            "same_paper_two_indexes_after": after["defects"]["SIG-04"]["same_paper_two_indexes"]["material_count"],
            "cites_edges_after": len(after["defects"]["SIG-04"]["relations"].get("relations") or []),
        },
    }
    (OUT / "before.json").write_text(json.dumps(before, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    (OUT / "after.json").write_text(json.dumps(after, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    (OUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
