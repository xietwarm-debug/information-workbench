#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
fix_org_identity.py —— v0.6.1 审计 P0-1 数据修正（平台域名不再当机构键）

## 修什么（问题陈述）

`se_v06.registry.organization_id_for()` 在 v0.6 里把 **registrable domain 当机构唯一键**：

    def organization_id_for(legal_name, homepage=""):
        dom = registrable_domain(host_of(homepage)) if homepage else ""
        return make_id("organization", dom or re.sub(r"\s+", "", legal_name))

于是平台域（github.com / www.gov.uk / ec.europa.eu …）成了"机构身份"：
  * 方向一（不同机构被并成一家）：库内 21 个 org 以平台域为键。
    `org_hlvqajdahaog6jmo`=github.com 一个 org 装了 9 个 publisher
    （Alibaba Cloud/Baidu/DeepSeek/GitHub/Hugging Face/MCP/PyTorch-Meta/MITRE/Ecma）；
    `www.gov.uk` 把 CMA/MHRA/GDS 并成一家；`ec.europa.eu` 把 EC/Eurostat/DG COMP 并成一家。
  * 方向二（同一机构被拆开）：`dom or name` 的二选一回退，同 publisher 落到多个 org。

本脚本只做审计 P0-1 授权范围内的那一半：**把"平台域 org"里的行按新规则（机构名 slug）
重新计算机构键**。方向二里「同一 publisher 落在两个**真实**域名下」（如 Library of Congress
的 loc.gov 与 api.congress.gov、Publications Office 的 cordis / op / ted.europa.eu）属于
P0-2 的 `dom or name` 收敛问题，**本次不动**——两域名都是机构自有主机，改名归并需要逐个
人工确认，硬猜等于把两家机构合并且无法自动回滚。

## 新键规则（与 org 代码同源，绝不在本脚本另写一份）

    se_v06.registry.organization_id_for(publisher_name, "https://" + org.canonical_domain)

  * 域名非平台域 → 域名键（不变，本脚本跳过这些行）；
  * 域名是平台域 → `organization_slug(publisher_name)`（小写、去标点、折叠空白、
    去结尾通用法律形式 inc/ltd/gmbh/co/corp/llc/plc/ag/sa…）。

## independence_key / source_group_id 的处置（说明为什么这么定）

* `independence_key`：本项目约定（`se_v06.registry.SourceRecord` 注释、
  `fusion/fuse.py:1042` 的 `indep_key = org_id if role == "primary" else group_id`、
  `app/registry/service.py::_independence_breakdown` 只按 primary 行的
  `organization_id` 计独立机构）是：**primary 行 `independence_key == organization_id`；
  非 primary 行 `independence_key == source_group_id`**。库内自证：390 行中 49 行
  `independence_key != organization_id`，且全部是非 primary 角色。因此本脚本：
    - primary 行 → `independence_key = 新 organization_id`；
    - 非 primary 行 → `independence_key` 保持等于 `source_group_id`（通常不变）。
* `source_group_id`：**不改**。理由（宁可少改不要错改）：
    1. 分组是"事件级独立性"口径（镜像/转载/多语种归组），它的语义是"材料流"，不是机构；
    2. 库内 group id 是 `grp_<b32>`（`make_id("group", …)`），**不含可反推旧 org 的编码**，
       无法判定"这一组原本属于旧 org 派生的组"。凡平台域 org 的 group 一律保持原样，
       并在输出里逐行列出（`source_group_id_unchanged`），交人工复核；
    3. 强行改 group id 要连带重建 `source_groups` 行与 `source_group_members`，
       一旦判错会把两个独立材料流并成一组 —— 直接把"事件级独立数"改错。

## 用法

    cd backend
    PYTHONPATH=. ../.venv/Scripts/python.exe ../research/v0.6.1/fixes/fix_org_identity.py --dry-run
    PYTHONPATH=. ../.venv/Scripts/python.exe ../research/v0.6.1/fixes/fix_org_identity.py --apply

幂等：新键只由 `publisher_name` 决定（与旧键无关），第二次跑算出的键与第一次相同 →
`changed = 0`。重复运行不会新建 org，也不会改动任何已经正确的行。
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent            # research/v0.6.1/fixes
REPO = HERE.parents[2]                            # information-workbench
BACKEND = REPO / "backend"
SE_SRC = REPO / "research" / "v0.6" / "source_engineering" / "src"
for p in (str(BACKEND), str(SE_SRC)):
    if p not in sys.path:
        sys.path.insert(0, p)

from se_v06 import registry as R  # noqa: E402

DB_PATH = REPO / "data" / "runtime" / "workbench.db"
BACKUP_DIR = REPO / "data" / "runtime" / "backups"
RECORDS = REPO / "research" / "v0.6.1" / "records" / "independence_after_fix.json"
FIX_TAG = "v0.6.1/P0-1/fix_org_identity"

PRIMARY = "primary"


# --------------------------------------------------------------------- 工具
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def backup_db(db_path: Path) -> Path:
    """用 sqlite3 在线备份 API（WAL 下也一致），文件名带时间戳。"""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = BACKUP_DIR / ("workbench_pre_orgfix_%s.db" % ts)
    src = sqlite3.connect(str(db_path))
    try:
        dst = sqlite3.connect(str(dest))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dest


def _role(row) -> str:
    return (getattr(row, "publisher_role", None) or getattr(row, "role", None) or PRIMARY)


def snapshot(session) -> dict:
    """权威口径：只调 app.registry.service.independence_summary()，不自己算第二套。"""
    from app.registry import service
    summary = service.independence_summary(session)
    return {
        "naive_source_count": summary["naive_source_count"],
        "publisher_count": summary["publisher_count"],
        "organization_count": summary["organization_count"],
        "group_count": summary["group_count"],
        "primary_source_count": summary["primary_source_count"],
        "primary_only_organization_count": summary["primary_only_organization_count"],
        "inflation_ratio": summary["inflation_ratio"],
        "naive_inflation_ratio": summary["naive_inflation_ratio"],
        "by_role": summary["by_role"],
        "index_as_publisher_suspect_count": summary["index_as_publisher_suspect_count"],
        "crowded_independence_key_count": summary["crowded_independence_key_count"],
    }


# --------------------------------------------------------------------- 主流程
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="P0-1: 平台域名不再当机构键（org 重算）")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只打印，不写库（默认）")
    g.add_argument("--apply", action="store_true", help="真正写库")
    ap.add_argument("--db", default=str(DB_PATH), help="sqlite 文件路径")
    ap.add_argument("--no-backup", action="store_true", help="跳过备份（不建议）")
    ap.add_argument("--no-records", action="store_true", help="不写 independence_after_fix.json")
    ap.add_argument("--json-out", default="", help="把本次报告另存一份 JSON")
    args = ap.parse_args(argv)
    apply_changes = bool(args.apply)
    db_path = Path(args.db)

    # 用裸 Session 而不是 `session_scope()`：dry-run 也要算出真实的 after 数字，
    # 做法是"照样改内存对象 → 取 after 口径 → rollback"，而不是在 dry-run 里打印假数字。
    from app.db import SessionLocal
    from app.registry.models import Organization, RegistrySource

    if apply_changes and not args.no_backup:
        dest = backup_db(db_path)
        print("[backup] %s" % dest)

    report: dict = {
        "generated_at": _now(),
        "mode": "apply" if apply_changes else "dry-run",
        "db": str(db_path),
        "fix": FIX_TAG,
        "rule": {
            "platform_key_forbidden": True,
            "platform_domain_count": len(R.PLATFORM_DOMAINS),
            "org_key_when_platform": "organization_slug(publisher_name)",
            "org_key_when_real_domain": "registrable_domain(homepage)",
            "slug_rule": "NFKC+lower → 非[0-9a-z一-龥]→'-' → 丢结尾通用法律形式(inc/ltd/gmbh/co/corp/llc/plc/ag/sa…) → 去'-' 拼接",
            "independence_key_rule": "primary → organization_id；非 primary → source_group_id（本项目约定，见文件头）",
            "source_group_id": "未改（group id 不含可反推旧 org 的编码，无法安全判定；逐行列出待人工复核）",
        },
        "before": None,
        "after": None,
        "orgs": [],
        "moved_sources": [],
        "source_group_id_unchanged": [],
        "skipped": [],
        "orphaned_platform_orgs": [],
    }

    session = SessionLocal()
    try:
        report["before"] = snapshot(session)
        orgs = {o.organization_id: o for o in session.query(Organization).all()}

        # ---- 1. 找出"平台域 org"：机构键来自平台域的行（判据 = org.canonical_domain）
        platform_orgs: dict[str, str] = {}
        for oid, org in orgs.items():
            dom = (org.canonical_domain or "").strip().lower()
            if R.is_platform_domain(dom):
                platform_orgs[oid] = dom

        print("[scan] orgs=%d  平台域 org=%d" % (len(orgs), len(platform_orgs)))

        # ---- 2. 逐行重算机构键
        plan: list[tuple[RegistrySource, str, str, str]] = []   # (src, old_org, new_org, pub_name)
        new_orgs: dict[str, dict] = {}
        for src in session.query(RegistrySource).all():
            old = src.organization_id
            if old not in platform_orgs:
                continue
            pub_name = (src.publisher_name or "").strip()
            if not pub_name:
                report["skipped"].append({"source_id": src.source_id, "reason": "publisher_name 为空，无法用名 slug 定键"})
                continue
            dom = platform_orgs[old]
            new_id = R.organization_id_for(pub_name, "https://" + dom)   # 平台域 → slug 键
            plan.append((src, old, new_id, pub_name))
            if new_id not in new_orgs:
                new_orgs[new_id] = {
                    "organization_id": new_id,
                    "display_name": pub_name,
                    "canonical_domain": dom,
                    "homepage": "https://" + dom,
                    "country": (src.country or None),
                    "sources": 0,
                }
            new_orgs[new_id]["sources"] += 1

        # ---- 3. 报告 org 级映射
        by_new: dict[str, set] = {}
        for _src, old, new, _name in plan:
            by_new.setdefault(new, set()).add(old)
        for new_id, info in sorted(new_orgs.items()):
            report["orgs"].append({
                "new_organization_id": new_id,
                "display_name": info["display_name"],
                "platform_domain": info["canonical_domain"],
                "rekeyed_from": sorted(by_new.get(new_id, ())),
                "sources": info["sources"],
                "exists": new_id in orgs,
            })
        for old in sorted(platform_orgs):
            report["orphaned_platform_orgs"].append({
                "organization_id": old,
                "canonical_domain": platform_orgs[old],
                "display_name": orgs[old].display_name,
            })

        # ---- 4. 落库
        created, moved = 0, 0
        for src, old, new, pub_name in plan:
            indep_rule = "primary→organization_id"
            new_indep = new if _role(src) == PRIMARY else (src.source_group_id or new)
            if _role(src) != PRIMARY:
                indep_rule = "非primary→source_group_id"
            report["moved_sources"].append({
                "source_id": src.source_id,
                "publisher_name": pub_name,
                "old_organization_id": old,
                "new_organization_id": new,
                "old_independence_key": src.independence_key,
                "new_independence_key": new_indep,
                "independence_key_rule": indep_rule,
                "source_group_id_unchanged": src.source_group_id,
            })
            report["source_group_id_unchanged"].append({
                "source_id": src.source_id, "source_group_id": src.source_group_id})
            if src.organization_id == new and src.independence_key == new_indep:
                continue                                     # 幂等：已经是新键
            src.organization_id = new
            src.independence_key = new_indep
            moved += 1

        for new_id, info in sorted(new_orgs.items()):
            if new_id in orgs:
                continue
            session.add(Organization(
                organization_id=new_id,
                display_name=info["display_name"][:300],
                country=info["country"],
                homepage=info["homepage"],
                canonical_domain=info["canonical_domain"],
                extra_domains=[],
                independence_key=new_id,
                notes=("由 %s 重建：P0-1 平台域名（%s）不得作为机构键，按机构名 slug 归一化。"
                       "rekeyed_from=%s" % (FIX_TAG, info["canonical_domain"],
                                            ",".join(sorted(by_new.get(new_id, ()))))),
            ))
            created += 1
        session.flush()

        # ---- 5. 清场：旧平台 org 若无任何源，标软删 + 备注（不物理删除，保留追溯）
        live = {sid for (sid,) in session.query(RegistrySource.organization_id).distinct()}
        for old in sorted(platform_orgs):
            if old in live:
                continue
            row = orgs[old]
            row.soft_deleted = True
            row.deleted_at = datetime.now(timezone.utc).replace(tzinfo=None)
            row.notes = ((row.notes or "") + " | " if row.notes else "") + (
                "%s: 机构键原为平台域 %s，已按 P0-1 拆分为按名 slug 的 org；本行 0 源，软删保留追溯"
                % (FIX_TAG, platform_orgs[old]))
        session.flush()

        report["after"] = snapshot(session)
        report["created_orgs"] = created
        report["moved_source_rows"] = moved
        if apply_changes:
            session.commit()
        else:
            session.rollback()          # dry-run：数字是真的，写库是假的
    finally:
        session.close()

    # ----------------------------------------------------------------- 输出
    b, a = report["before"], report["after"]
    print("\n=== before/after（口径：app.registry.service.independence_summary）===")
    fmt = "%-34s %10s %10s %10s"
    print(fmt % ("指标", "before", "after", "delta"))
    for k in ("naive_source_count", "publisher_count", "organization_count", "group_count",
              "primary_only_organization_count", "inflation_ratio", "naive_inflation_ratio"):
        bv, av = b[k], a[k]
        if isinstance(bv, float) or isinstance(av, float):
            print(fmt % (k, "%.2f" % bv, "%.2f" % av, "%+.2f" % (av - bv)))
        else:
            print(fmt % (k, bv, av, "%+d" % (av - bv)))
    print(fmt % ("distinct organization_id",
                 len({s['old_organization_id'] for s in report['moved_sources']}),
                 len({s['new_organization_id'] for s in report['moved_sources']}), ""))
    print("\n平台域 org：%d → 按名 slug 新建/复用 org %d 个；计划改动 source 行 %d；"
          "新建 org %d；实际改动行 %d；未改 source_group_id %d 行（见 JSON）"
          % (len(platform_orgs), len(new_orgs), len(plan), created, moved,
             len(report["source_group_id_unchanged"])))
    if report["skipped"]:
        print("跳过 %d 行：%s" % (len(report["skipped"]), report["skipped"][:5]))

    if not args.no_records:
        RECORDS.parent.mkdir(parents=True, exist_ok=True)
        if apply_changes:
            RECORDS.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            print("\n[records] %s" % RECORDS)
        else:
            print("\n[dry-run] 未写 %s（apply 时写入）" % RECORDS.name)
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
        print("[json] %s" % args.json_out)

    if not apply_changes:
        print("\n[dry-run] 未写库。确认无误后加 --apply 重跑。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
