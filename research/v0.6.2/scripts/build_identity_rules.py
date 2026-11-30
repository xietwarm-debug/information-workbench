#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
build_identity_rules.py —— 生成**唯一版本化规则文件** `config/source_identity.rules.v1.json`

为什么需要生成而不是手写：规则文件里的「机构注册表」是 275 家机构的人工审定结果
（v0.6.1 审计 P0-1 回写后的运行库状态），手写必然漏行、必然与库漂移。生成器的输出
**可复算**：同一个库 + 同一份融合交付文件 → 同一份 JSON（逐字节，除 generated_at）。

生成内容与理由：
  1. `platform_domains` / `legal_form_suffixes` / `generic_subdomains`：从既有实现
     迁入的唯一真源（ID-02：两端不得再各自硬编码）；
  2. `organizations`：机构注册表 —— 名称（审定名 + 观察到的发布名 + 交付文件里的
     organization_name 作二级 alias）、自有域名（canonical + extra）、状态与证据；
  3. `name_aliases`：跨语言/跨写法别名（**只有显式声明才合并**，ID-02 验收要求）；
  4. `organization_bindings`：规则无法唯一定位的行的人工裁决（逐条带证据与状态）；
  5. `review`：同位冲突清单（8 个同名 publisher 跨 org、歧义域名/名称）——**不硬合并**。

用法（在 backend 目录，PYTHONPATH=.）：

    python ../research/v0.6.2/scripts/build_identity_rules.py --db ../data/runtime/v062_ident.db
    python ../research/v0.6.2/scripts/build_identity_rules.py --check   # 只校验不写
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
for p in (str(BACKEND),):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.identity_service import resolver, rules as R  # noqa: E402

OUT = REPO / "config" / "source_identity.rules.v1.json"
FUSION = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry_with_probes.json"
DEFAULT_DB = REPO / "data" / "runtime" / "v062_ident.db"

GENERIC_SUBDOMAINS = [
    "www", "m", "mobile", "amp", "news", "press", "media", "blog",
    "blogs", "ir", "investor", "investors", "docs", "en", "zh", "cn",
]

PLATFORM_DOMAINS = [
    # 代码/内容托管
    "github.com", "github.io", "githubusercontent.com", "gitlab.com", "bitbucket.org",
    "readthedocs.io", "pages.dev", "netlify.app", "vercel.app", "sourceforge.net",
    # 内容发布平台
    "medium.com", "substack.com", "wordpress.com", "blogspot.com", "notion.site",
    "tumblr.com", "wixsite.com", "webflow.io",
    # 学术仓储/预印本（多主体共用同一主机）
    "zenodo.org", "figshare.com", "osf.io", "arxiv.org", "huggingface.co", "openreview.net",
    # 社交/视频
    "youtube.com", "x.com", "twitter.com", "linkedin.com",
    # 多机构共用的政府/国际组织门户（同一主机承载若干互不隶属的机构）
    "ec.europa.eu", "europa.eu", "gov.uk", "gov.cn", "gov.br", "go.jp", "gov.au",
    "gc.ca", "gov.in", "gov.sg", "gov.hk", "nasa.gov", "who.int", "worldbank.org",
    "un.org", "wikipedia.org",
]

LEGAL_FORM_SUFFIXES = [
    "inc", "incorporated", "ltd", "limited", "gmbh", "co", "corp", "corporation",
    "llc", "plc", "ag", "sa", "sas", "bv", "nv", "pty", "oy", "ab", "as", "srl",
    "spa", "kk", "kg", "se", "sl", "sro",
]

#: 人工裁决的跨语言/跨写法别名：**只有列在这里**的名称才会被合并到同一机构。
#: 依据：机构官方页面同时使用两种写法（中英/日英），此外一律不合并（审计§"World Bank
#: 与 World Bank Group 不能仅凭英文相似度决定独立性"）。
NAME_ALIASES = [
    {"alias": "国家统计局", "organization_id": "TARGET_NBS", "lang": "zh",
     "lang_name": "en", "canonical_name": "National Bureau of Statistics of China",
     "status": "confirmed",
     "evidence": "国家统计局官网 stats.gov.cn 英文名为 National Bureau of Statistics of China（同一机构的中英写法）"},
    {"alias": "National Bureau of Statistics of China", "organization_id": "TARGET_NBS", "lang": "en",
     "lang_name": "zh", "canonical_name": "国家统计局", "status": "confirmed",
     "evidence": "同上：中英写法互为别名，只有此条显式声明才合并"},
    {"alias": "世界银行", "organization_id": "TARGET_WORLDBANK", "lang": "zh",
     "lang_name": "en", "canonical_name": "World Bank", "status": "confirmed",
     "evidence": "世界银行（World Bank）是世界银行集团成员机构；本文件只把中英写法合并，"
                 "不改 World Bank 与 World Bank Group 的机构边界（该边界见 review.world_bank_group）"},
    {"alias": "国际货币基金组织", "organization_id": "TARGET_IMF", "lang": "zh", "lang_name": "en",
     "canonical_name": "International Monetary Fund", "status": "confirmed",
     "evidence": "国际货币基金组织官网 imf.org 英文名为 International Monetary Fund（同一机构的中英写法）"},
]

#: **禁止**自动成为机构 alias 的交付文件 organization_name（语义不等于同一机构）。
#: 生成器会自动把"交付文件里出现的 organization_name"补成二级 alias —— 这是为了让
#: 融合文件的历史写法仍能解析到同一机构；但下面这两条是审计明确点名的**不同**机构关系，
#: 必须留在 review 而不是 alias 表里（宁可漏并，不可错并）。
RISKY_ALIAS_DENY = {
    "worldbankgroup": ("World Bank Group", "world bankslash group 是集团母体，World Bank 是成员机构；"
                                         "审计明确要求该边界由人工证据裁决，不得按名称相似合并"),
    "cornelluniversity": ("Cornell University", "arXiv 由康奈尔大学图书馆运营，但 arXiv ≠ Cornell University；"
                                               "运营方关系应记为 related_organization，不是同一机构"),
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_state(db: Path, fusion: Path) -> dict:
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    orgs = [dict(o) for o in con.execute("SELECT * FROM organizations")]
    srcs = [dict(r) for r in con.execute(
        "SELECT source_id,legacy_pub_id,organization_id,publisher_key,publisher_name,"
        "source_group_id,independence_key,publisher_role,role,display_name,endpoint,status "
        "FROM registry_sources")]
    groups = [dict(g) for g in con.execute(
        "SELECT group_id,independence_key,display_name,group_reason,organization_id FROM source_groups")]
    con.close()
    recs = {r["source_id"]: r for r in json.loads(fusion.read_text(encoding="utf-8"))}
    return {"orgs": orgs, "sources": srcs, "groups": groups, "records": recs}


def build(state: dict) -> dict:
    orgs = {o["organization_id"]: o for o in state["orgs"]}
    srcs = state["sources"]
    recs = state["records"]
    used = {s["organization_id"] for s in srcs}

    # ---- 每个机构观察到的名称（发布名 / 交付文件里的 organization_name）
    pub_names: dict[str, set] = defaultdict(set)
    file_orgnames: dict[str, set] = defaultdict(set)
    for s in srcs:
        if s["publisher_name"]:
            pub_names[s["organization_id"]].add(s["publisher_name"].strip())
        rec = recs.get(s["source_id"]) or {}
        if rec.get("organization_name"):
            file_orgnames[s["organization_id"]].add(str(rec["organization_name"]).strip())

    def _unique(names_map: dict[str, set]) -> dict[str, list[str]]:
        """只保留"该名称只指向一个机构"的条目；歧义的留给 review（禁止按名硬合并）。"""
        owner: dict[str, set] = defaultdict(set)
        for oid, names in names_map.items():
            for n in names:
                owner[R.normalize_name(n)].add(oid)
        out: dict[str, list[str]] = defaultdict(list)
        for oid, names in names_map.items():
            for n in names:
                if len(owner[R.normalize_name(n)]) == 1:
                    out[oid].append(n)
        return out

    pub_uniq = _unique(pub_names)
    file_uniq = _unique(file_orgnames)

    blocked_aliases = []
    entries = []
    for oid, o in sorted(orgs.items()):
        if oid not in used and o["soft_deleted"]:
            continue                                   # 已清场的旧平台 org 不进注册表
        names = []
        for n in [o["display_name"], o["display_name_local"]]:
            if n and n not in names:
                names.append(n)
        for n in sorted(pub_uniq.get(oid) or []):
            if n not in names:
                names.append(n)
        aliases = []
        for n in sorted(file_uniq.get(oid) or []):
            if n in names:
                continue
            deny = RISKY_ALIAS_DENY.get(R.normalize_name(n).replace(" ", ""))
            if deny:
                blocked_aliases.append({
                    "organization_id": oid,
                    "display_name": o["display_name"],
                    "rejected_alias": n,
                    "rejected_as_organization": deny[0],
                    "decision": "不合并（不同机构/运营关系）",
                    "reason": deny[1],
                    "status": "needs_review",
                })
                continue
            aliases.append(n)
        entries.append({
            "organization_id": oid,
            "display_name": o["display_name"],
            "display_name_local": o["display_name_local"],
            "canonical_domain": (o["canonical_domain"] or "").strip().lower(),
            "extra_domains": [str(d).lower() for d in json.loads(o["extra_domains"] or "[]")],
            "parent_organization_id": o["parent_organization_id"],
            "country": o["country"],
            "names": names,
            "aliases": aliases,
            "status": "needs_review" if o["soft_deleted"] else "confirmed",
            "evidence": (o["notes"] or "").split(" | ")[0][:300] if o["notes"] else "",
        })

    return {
        "schema": R.RULES_SCHEMA,
        "version": "v1",
        "generated_at": _now(),
        "notes": (
            "唯一、版本化的来源身份规则。任何一端（生产 app/identity_service、研究 se_v06）都只读本文件，"
            "不得在代码里另写平台域名/法律后缀/机构 alias。改动本文件必须提升 version 并重跑 "
            "research/v0.6.2/scripts/identity_migration.py 与空库导入比对。"),
        "platform_domains": sorted(PLATFORM_DOMAINS),
        "legal_form_suffixes": sorted(LEGAL_FORM_SUFFIXES),
        "generic_subdomains": sorted(GENERIC_SUBDOMAINS),
        "publisher_roles": {
            "independent": ["primary"],
            "non_independent": ["index", "aggregator", "mirror", "syndication",
                                "republisher", "manual"],
            "note": "只有 independent 列表里的角色才算独立一手来源；其余角色退回 group 口径，不增数",
        },
        "group_rules": {
            "independence_level_group": "source_group_id",
            "independence_level_signal": "organization_id",
            "same_material_multi_source": 1,
            "mirror_or_reprint_counts_as": 0,
            "group_reason_enum": ["single", "same_org_multi_channel", "mirror",
                                  "syndication", "multi_language", "index_reprint",
                                  "code_repo_and_project_site"],
            "note": "分组是材料流口径；同一组的镜像/转载/多语种只算一次。分组变更须写 review_queue",
        },
        "material_rules": {
            "own_identifier_sources": ["structured_metadata", "canonical_url", "url", "header_metadata"],
            "header_metadata_chars": resolver.HEADER_CHARS,
            "body_citation_relation": "cites",
            "body_citation_is_identity": False,
            "note": ("SIG-04：正文前 450 字符里出现别人的 DOI 不算自身 DOI；只有结构化元数据或"
                     "带标签的文头元数据才算。正文引用改成 cites 关系边，不改变材料身份。"),
        },
        "organizations": entries,
        "name_aliases": NAME_ALIASES,
        "organization_bindings": [],
        "_review_blocked_aliases": blocked_aliases,
        "review": {},
    }


def fill_alias_targets(raw: dict) -> None:
    """把别名表里的占位目标换成本次库里的真实机构 ID（找不到就留空并标注）。"""
    entries = raw["organizations"]
    by_name = {}
    for e in entries:
        for n in e["names"]:
            by_name.setdefault(R.normalize_name(n), e["organization_id"])
    for row in raw["name_aliases"]:
        target = row.get("organization_id") or ""
        if target and not target.startswith("TARGET_"):
            continue
        canonical = row.get("canonical_name") or ""
        # 中英别名互相指向：中文行找英文名的机构，英文行找中文名的机构
        hit = by_name.get(R.normalize_name(canonical))
        if not hit:
            alias_key = R.normalize_name(row.get("alias") or "")
            hit = by_name.get(alias_key)
        if hit:
            row["organization_id"] = hit
        else:
            row["status"] = "needs_review"
            row["evidence"] = (row.get("evidence") or "") + "（本次库内未找到该机构，别名暂不生效）"


def verify(state: dict, raw: dict, *, with_bindings: bool) -> dict:
    """用生成出来的规则**实跑**解析，逐条比对运行库；不一致的行给出 binding 候选。"""
    tmp = json.dumps(raw, ensure_ascii=False)
    rules = R.Rules(json.loads(tmp), path=None, sha256="(in-memory)")
    srcs = state["sources"]
    recs = state["records"]
    ok, bad, uncertain = 0, [], 0
    for s in srcs:
        rec = recs.get(s["source_id"]) or {}
        homepages = [s.get("endpoint") or ""]
        for alt in (rec.get("alt_endpoints") or []):
            if isinstance(alt, str):
                homepages.append(alt)
            elif isinstance(alt, dict) and alt.get("url"):
                homepages.append(alt["url"])
        got = resolver.resolve_organization(
            rec.get("organization_name") or s["publisher_name"] or s["display_name"],
            homepages[0],
            publisher_name=s["publisher_name"] or s["display_name"],
            extra_homepages=homepages[1:],
            rules=rules)
        if got.organization_id == s["organization_id"]:
            ok += 1
            if got.uncertain or got.status == "needs_review":
                uncertain += 1
        else:
            bad.append({
                "source_id": s["source_id"],
                "publisher_name": s["publisher_name"],
                "organization_name": rec.get("organization_name"),
                "endpoint_domain": (R.host_candidates(homepages[0]) or [""])[0],
                "db_organization_id": s["organization_id"],
                "resolved_organization_id": got.organization_id,
                "rule": got.rule,
            })
    return {"ok": ok, "mismatch": bad, "uncertain": uncertain,
            "rules": rules.summary()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成/校验来源身份规则文件")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--fusion", default=str(FUSION))
    ap.add_argument("--out", default=str(OUT))
    ap.add_argument("--check", action="store_true", help="只校验，不写文件")
    ap.add_argument("--max-rounds", type=int, default=6,
                    help="自动补人工绑定的迭代轮数（每轮只为解析不出来的行补一条 binding）")
    args = ap.parse_args(argv)

    state = load_state(Path(args.db), Path(args.fusion))
    raw = build(state)
    fill_alias_targets(raw)

    report = {"db": args.db, "fusion": args.fusion, "rounds": []}
    for rnd in range(max(1, args.max_rounds)):
        res = verify(state, raw, with_bindings=True)
        report["rounds"].append({"round": rnd, "ok": res["ok"],
                                 "mismatch": len(res["mismatch"]),
                                 "uncertain": res["uncertain"]})
        if not res["mismatch"]:
            break
        for row in res["mismatch"]:
            raw["organization_bindings"].append({
                "match": {"publisher_name": row["publisher_name"],
                          "domain": row["endpoint_domain"]},
                "organization_id": row["db_organization_id"],
                "status": "needs_review",
                "evidence": ("自动补录：publisher_name=%s, endpoint 域=%s 无法由域名/名称规则唯一定位"
                             "（解析结果 %s），按运行库审定值绑定，待人工确认"
                             % (row["publisher_name"], row["endpoint_domain"],
                                row["resolved_organization_id"])),
            })
    res = verify(state, raw, with_bindings=True)
    report["final"] = {"ok": res["ok"], "mismatch": len(res["mismatch"]),
                       "uncertain": res["uncertain"], "rules": res["rules"]}
    report["mismatch_detail"] = res["mismatch"]

    # ---- 复核清单：8 个同名 publisher 跨 org + 歧义域名/名称 + 70 条 group 待复核
    byname: dict[str, set] = defaultdict(set)
    for s in state["sources"]:
        byname[s["publisher_name"]].add(s["organization_id"])
    same_name_cross_org = []
    for name, ids in sorted(byname.items()):
        if len(ids) > 1:
            same_name_cross_org.append({
                "publisher_name": name,
                "organization_ids": sorted(ids),
                "domains": sorted({
                    (next(o["canonical_domain"] for o in state["orgs"]
                          if o["organization_id"] == i) or "") for i in ids}),
                "status": "needs_review",
                "decision": "保留为不同机构（各自域名/门户独立）；不因同名合并",
                "evidence": "v0.6.1 审计 02 §独立复算：同名不等于同法律机构，需人工 alias 证据",
            })
    rules_obj = R.Rules(raw, path=None, sha256="")
    blocked = raw.pop("_review_blocked_aliases", [])
    raw["review"] = {
        "same_publisher_name_cross_org": same_name_cross_org,
        "non_merge_decisions": blocked,
        "world_bank_group": {
            "status": "needs_review",
            "policy": ("World Bank 与 World Bank Group（含 'The World Bank Group'）在库内是**三个**"
                       "不同 organization_id；本文件不合并，域名 worldbank.org 因多机构声明被排除出"
                       "域名索引，解析只能靠审定名/publisher_name 或显式 alias"),
            "organization_ids": sorted(o["organization_id"] for o in state["orgs"]
                                       if (o["canonical_domain"] or "") == "worldbank.org"),
        },
        "ambiguity_policy": ("歧义域名/名称一律不进索引：宁可不合并（漏并）也不误合并（错并）；"
                            "真需要合并只能在 name_aliases / organization_bindings 里显式声明"),
        "ambiguous_domains": rules_obj.ambiguous_domains,
        "ambiguous_names": rules_obj.ambiguous_names,
    }
    report["review_counts"] = {
        "same_publisher_name_cross_org": len(same_name_cross_org),
        "non_merge_decisions": len(blocked),
        "ambiguous_domains": len(rules_obj.ambiguous_domains),
        "ambiguous_names": len(rules_obj.ambiguous_names),
        "bindings": len(raw["organization_bindings"]),
    }

    if args.check:
        print(json.dumps(report, ensure_ascii=False, indent=1)[:4000])
        return 0 if not report["final"]["mismatch"] else 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")
    print("[rules] %s" % out)
    print(json.dumps({k: report[k] for k in ("rounds", "final", "review_counts")},
                     ensure_ascii=False, indent=1))
    if res["mismatch"]:
        print("[!] 仍有 %d 行无法复现运行库机构 ID：" % len(res["mismatch"]))
        for row in res["mismatch"][:20]:
            print("   ", row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
