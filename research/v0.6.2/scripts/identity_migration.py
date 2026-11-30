#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
identity_migration.py —— 来源身份**版本化数据迁移**（v0.6.2 Phase C / 审计 ID-01）

## 它解决什么

v0.6.1 的机构重键（`research/v0.6.1/fixes/fix_org_identity.py`）只改了**运行库**，
融合交付文件 `research/v0.6.1/fusion/out/merged_registry_with_probes.json` 仍带旧
（平台域名）机构 ID —— 于是"空库导入"与"升级库"逐行对不上（审计实测 70 条）。

本脚本把**审定映射**（`config/source_identity.rules.v1.json` + 唯一解析服务
`app.identity_service.resolver`）落到运行库，并保证：

  1. **幂等**：目标值只由审定规则决定，与当前值无关 → 第二次运行 `changed = 0`；
  2. **可审计**：每次运行写一行 head + 每处改动一行到
     `research/v0.6.2/records/identity_migration_log.jsonl`（含 before/after/规则/依据）；
  3. **可回滚**：`--rollback` 读日志把最后一次 apply 逐行还原；或从 `--backup-dir`
     里的库副本整库恢复（两种方式都在下面用法里写明）；
  4. **不确定不合并**：同名 publisher 跨 org（8 条）、歧义域名/名称、以及 70 条
     "机构重键但分组未并"的行，一律写 `needs_review` 台账 + `review_queue` 条目，
     **不为了干净而硬合并**；
  5. 迁移**不新增表/列**（只改数据 + 复用 `review_queue` 留痕），因此**不需要 alembic revision**。

## 用法（在 backend 目录，PYTHONPATH=.）

    # 1) 演练（默认，不写库）
    python ../research/v0.6.2/scripts/identity_migration.py --db ../data/runtime/v062_ident.db

    # 2) 真正执行（自动先做一份 sqlite 在线备份）
    python ../research/v0.6.2/scripts/identity_migration.py --db ../data/runtime/v062_ident.db --apply

    # 3) 再跑一次验证幂等 → 期望 "changed": 0
    python ../research/v0.6.2/scripts/identity_migration.py --db ../data/runtime/v062_ident.db --apply

    # 4) 回滚最后一次 apply（从 JSONL 逆放）
    python ../research/v0.6.2/scripts/identity_migration.py --db ../data/runtime/v062_ident.db --rollback

    # 整库回滚（不依赖日志）
    copy ../data/runtime/backups/v062_ident_pre_identity_<ts>.db ../data/runtime/v062_ident.db

## 回滚语义

  * `--rollback` 逆放最后一次 `status=applied` 的 run：逐行还原
    `organization_id / publisher_key / independence_key / source_group_id`，并把迁移中
    新建的 organization 行标软删（不物理删，保留追溯）；
  * 逆放本身也写日志（`action=rollback`），因此"回滚的回滚"= 再 apply 一次（幂等）。
"""
from __future__ import annotations

import argparse
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
BACKEND = REPO / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.identity_service import resolver  # noqa: E402
from app.identity_service import rules as R  # noqa: E402

DEFAULT_DB = REPO / "data" / "runtime" / "v062_ident.db"
LOG_PATH = REPO / "research" / "v0.6.2" / "records" / "identity_migration_log.jsonl"
RECORDS_PATH = REPO / "research" / "v0.6.2" / "records" / "identity_migration.json"
REVIEW_PATH = REPO / "research" / "v0.6.2" / "records" / "identity_review.json"
BACKUP_DIR = REPO / "data" / "runtime" / "backups"
FUSION_V1 = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry_with_probes.json"
MIGRATION_VERSION = "v0.6.2/phase-c/identity-migration"
PRIMARY = "primary"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")


def backup_db(db_path: Path, tag: str = "pre_identity") -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dest = BACKUP_DIR / ("%s_%s.db" % (db_path.stem, tag))
    dest = dest.with_name("%s_%s_%s.db" % (db_path.stem, tag, _ts()))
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


# --------------------------------------------------------------------- 读取
def load_db(db_path: Path) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    try:
        orgs = {o["organization_id"]: dict(o) for o in con.execute("SELECT * FROM organizations")}
        sources = [dict(r) for r in con.execute(
            "SELECT source_id, legacy_pub_id, organization_id, publisher_key, publisher_name,"
            " source_group_id, independence_key, publisher_role, role, display_name, endpoint"
            " FROM registry_sources ORDER BY source_id")]
        groups = {g["group_id"]: dict(g) for g in con.execute(
            "SELECT group_id, independence_key, display_name, group_reason, organization_id,"
            " soft_deleted FROM source_groups")}
    finally:
        con.close()
    return {"orgs": orgs, "sources": sources, "groups": groups}


# --------------------------------------------------------------------- 目标身份
def target_identity(state: dict, rules: R.Rules) -> tuple[list[dict], list[dict]]:
    """逐 source 计算审定身份；返回 (rows, problems)。"""
    orgs = state["orgs"]
    rows, problems = [], []
    for src in state["sources"]:
        org = orgs.get(src["organization_id"]) or {}
        publisher_name = (src.get("publisher_name") or "").strip()
        legal = (org.get("display_name") or publisher_name or src.get("display_name") or "").strip()
        homepage = src.get("endpoint") or ""
        res = resolver.resolve_organization(legal, homepage, publisher_name=publisher_name or None,
                                           rules=rules)
        pub = resolver.resolve_publisher(publisher_name or legal, homepage,
                                        organization_id=res.organization_id, rules=rules)
        role = (src.get("publisher_role") or src.get("role") or PRIMARY).strip().lower()
        group_id = src.get("source_group_id") or ""
        independence = (res.organization_id if role == PRIMARY else (group_id or res.organization_id))
        rows.append({
            "source_id": src["source_id"],
            "publisher_name": publisher_name,
            "legal_name": legal,
            "endpoint": homepage,
            "organization_id_before": src["organization_id"],
            "organization_id_after": res.organization_id,
            "publisher_key_before": src["publisher_key"],
            "publisher_key_after": src["publisher_key"] or pub.publisher_key,
            "independence_key_before": src["independence_key"],
            "independence_key_after": independence,
            "source_group_id_before": src["source_group_id"],
            "source_group_id_after": group_id,
            "publisher_role": role,
            "rule": res.rule,
            "status": res.status,
            "uncertain": res.uncertain,
            "platform_host": res.platform_host,
            "evidence": res.evidence,
        })
        if res.uncertain or res.status != "confirmed":
            problems.append({"source_id": src["source_id"], "publisher_name": publisher_name,
                             "rule": res.rule, "status": res.status,
                             "organization_id": res.organization_id,
                             "evidence": res.evidence})
    return rows, problems


def diff_rows(rows: list[dict]) -> list[dict]:
    out = []
    for row in rows:
        changes = {}
        for field in ("organization_id", "publisher_key", "independence_key", "source_group_id"):
            before, after = row[field + "_before"], row[field + "_after"]
            if (before or "") != (after or ""):
                changes[field] = [before, after]
        if changes:
            out.append({"source_id": row["source_id"], "changes": changes,
                        "rule": row["rule"], "status": row["status"],
                        "evidence": row["evidence"]})
    return out


def group_fk_fixes(state: dict, rows: list[dict]) -> list[dict]:
    """分组的 organization_id 仍指向旧（平台域）机构的行 —— 只修 FK，**不并组**。"""
    after = {r["source_id"]: r["organization_id_after"] for r in rows}
    out = []
    for src in state["sources"]:
        gid = src["source_group_id"]
        if not gid:
            continue
        g = state["groups"].get(gid) or {}
        new_org = after.get(src["source_id"])
        if new_org and g.get("organization_id") != new_org:
            out.append({
                "source_id": src["source_id"],
                "group_id": gid,
                "group_reason": g.get("group_reason"),
                "organization_id_before": g.get("organization_id"),
                "organization_id_after": new_org,
                "status": "needs_review",
                "decision": ("只把分组的外键指到当前机构；**不并组**。是否与同机构其他入口"
                             "并成 same_org_multi_channel 由人工裁决（避免把两个独立材料流并成一组）"),
            })
    return out


# --------------------------------------------------------------------- 写库
def apply_changes(db_path: Path, state: dict, rows: list[dict], changes: list[dict],
                  group_fixes: list[dict], problems: list[dict], rules: R.Rules,
                  *, run_id: str, actor: str) -> dict:
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    created_orgs, touched_orgs, review_added = [], set(), 0
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    try:
        by_id = {r["source_id"]: r for r in rows}
        for ch in changes:
            row = by_id[ch["source_id"]]
            new_org = row["organization_id_after"]
            # 1) 机构行必须存在（缺则按审定名建）
            exists = con.execute("SELECT 1 FROM organizations WHERE organization_id=?",
                                 (new_org,)).fetchone()
            if not exists:
                org_rule = rules.org(new_org)
                display = (org_rule.display_name if org_rule else "") or \
                          row["publisher_name"] or row["legal_name"] or new_org
                domain = (org_rule.canonical_domain if org_rule else "") or \
                         (R.host_candidates(row["endpoint"]) or [""])[0]
                con.execute(
                    "INSERT INTO organizations (organization_id, display_name, display_name_local,"
                    " legal_form, country, lang, homepage, canonical_domain, extra_domains,"
                    " parent_organization_id, independence_key, role_summary, authority_base, notes,"
                    " soft_deleted, deleted_at, created_at, updated_at)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,NULL,?,?)",
                    (new_org, display[:300], None, None,
                     (org_rule.country if org_rule else None), None,
                     ("https://" + domain) if domain else None, domain or "",
                     json.dumps(org_rule.extra_domains if org_rule else [], ensure_ascii=False),
                     None, new_org, None, None,
                     "由 %s 建立：审定映射（规则 %s，%s）" % (MIGRATION_VERSION, row["rule"],
                                                            rules.version),
                     now, now))
                created_orgs.append(new_org)
            touched_orgs.add(new_org)
            # 2) registry_sources
            con.execute(
                "UPDATE registry_sources SET organization_id=?, publisher_key=?,"
                " independence_key=?, source_group_id=? , updated_at=? WHERE source_id=?",
                (new_org, row["publisher_key_after"], row["independence_key_after"],
                 row["source_group_id_after"], now, row["source_id"]))
        # 3) 分组 FK（不并组）
        for fix in group_fixes:
            con.execute("UPDATE source_groups SET organization_id=?, updated_at=? WHERE group_id=?",
                        (fix["organization_id_after"], now, fix["group_id"]))
        # 4) 清场：没有任何 source 指向的旧机构 → 软删（保留追溯，绝不物理删）
        live = {r[0] for r in con.execute(
            "SELECT DISTINCT organization_id FROM registry_sources").fetchall()}
        for oid in sorted({c["changes"]["organization_id"][0] for c in changes
                           if "organization_id" in c["changes"]}):
            if not oid or oid in live:
                continue
            con.execute("UPDATE organizations SET soft_deleted=1, deleted_at=?,"
                        " notes = COALESCE(notes,'') || ? WHERE organization_id=? AND soft_deleted=0",
                        (now, " | %s: 机构重键后无源，软删保留追溯" % MIGRATION_VERSION, oid))
        # 5) 复核队列（subject_type=source/group），幂等：同一 (subject, reason) 只留一条 open
        def _review(subject_type: str, subject_id: str, display: str, reason: str,
                    message: str, priority: int = 200) -> None:
            nonlocal review_added
            hit = con.execute("SELECT 1 FROM review_queue WHERE subject_type=? AND subject_id=?"
                              " AND reason_code=? AND status='open'",
                              (subject_type, subject_id, reason)).fetchone()
            if hit:
                return
            rid = "rvw_%s" % R.digest("%s|%s|%s" % (subject_type, subject_id, reason), 10)[:16]
            con.execute(
                "INSERT INTO review_queue (review_id, subject_type, subject_id, display_name,"
                " reason_code, severity, priority, due_at, status, assignee, reviewer,"
                " review_result, review_note, evidence_refs, probe_id, batch_id, created_at,"
                " resolved_at) VALUES (?,?,?,?,?,?,?,NULL,'open',NULL,NULL,NULL,?,?,NULL,NULL,?,NULL)",
                (rid, subject_type, subject_id[:40], display[:200], reason, "warning", priority,
                 message[:2000], json.dumps([MIGRATION_VERSION], ensure_ascii=False), now))
            review_added += 1

        for p in problems:
            _review("source", p["source_id"], p.get("publisher_name") or "",
                    "IDENTITY_UNCERTAIN",
                    "机构身份未审定（规则 %s）：%s" % (p["rule"], p.get("evidence") or ""))
        for fix in group_fixes:
            _review("group", fix["group_id"], fix.get("group_reason") or "",
                    "IDENTITY_GROUP_REVIEW",
                    "机构重键后分组仍为独立 single 组：需人工确认是否与同机构其他入口并组")
        con.commit()
        summary = {
            "run_id": run_id,
            "status": "applied",
            "changed_rows": len(changes),
            "changed_fields": sum(len(c["changes"]) for c in changes),
            "created_organizations": sorted(created_orgs),
            "group_fk_fixed": len(group_fixes),
            "review_items_added": review_added,
            "touched_organizations": len(touched_orgs),
        }
    finally:
        con.close()
    return summary


def rollback(db_path: Path, log_path: Path, *, actor: str) -> dict:
    """逆放最后一次 applied run（逐行还原 organization_id/publisher_key/independence_key/group）。"""
    if not log_path.exists():
        return {"status": "error", "error": "找不到审计日志：%s" % log_path}
    entries = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()
               if line.strip()]
    runs = [e for e in entries if e.get("kind") == "head" and e.get("status") == "applied"]
    if not runs:
        return {"status": "noop", "reason": "日志里没有已执行的迁移，无需回滚"}
    last = runs[-1]
    run_id = last["run_id"]
    change_rows = [e for e in entries if e.get("kind") == "change" and e.get("run_id") == run_id]
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    reverted = 0
    groups_restored = 0
    now = datetime.now(timezone.utc).replace(tzinfo=None).isoformat(sep=" ", timespec="seconds")
    try:
        for e in change_rows:
            fields = {k: v[0] for k, v in (e["changes"] or {}).items()}
            if not fields:
                continue
            sets = ", ".join("%s=?" % k for k in fields)
            con.execute("UPDATE registry_sources SET %s, updated_at=? WHERE source_id=?" % sets,
                        (*fields.values(), now, e["source_id"]))
            reverted += 1
        for gid, old_org in (last.get("group_org_before") or {}).items():
            con.execute("UPDATE source_groups SET organization_id=?, updated_at=? WHERE group_id=?",
                        (old_org, now, gid))
            groups_restored += 1
        for oid in last.get("created_organizations") or []:
            con.execute("UPDATE organizations SET soft_deleted=1, deleted_at=?,"
                        " notes=COALESCE(notes,'') || ? WHERE organization_id=?",
                        (now, " | %s: 已回滚" % MIGRATION_VERSION, oid))
        con.commit()
    finally:
        con.close()
    head = {"kind": "head", "run_id": run_id, "status": "rolled_back", "action": "rollback",
            "at": _now(), "actor": actor, "reverted_rows": reverted,
            "groups_restored": groups_restored,
            "migration": MIGRATION_VERSION, "rules_version": last.get("rules_version")}
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(head, ensure_ascii=False) + "\n")
    return head


# --------------------------------------------------------------------- 主流程
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="来源身份版本化数据迁移（ID-01）")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--rules", default="")
    ap.add_argument("--log", default=str(LOG_PATH))
    ap.add_argument("--records", default=str(RECORDS_PATH))
    ap.add_argument("--review-out", default=str(REVIEW_PATH))
    ap.add_argument("--fusion-v1", default=str(FUSION_V1))
    ap.add_argument("--actor", default="identity_migration")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--dry-run", action="store_true", help="只演练（默认）")
    g.add_argument("--apply", action="store_true", help="写库（先自动备份）")
    g.add_argument("--rollback", action="store_true", help="回滚最后一次 applied run")
    ap.add_argument("--no-backup", action="store_true")
    args = ap.parse_args(argv)

    db_path = Path(args.db)
    log_path = Path(args.log)
    if not db_path.exists():
        print("[!] 数据库不存在：%s" % db_path)
        return 2
    rules = R.load(args.rules or None)

    if args.rollback:
        out = rollback(db_path, log_path, actor=args.actor)
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0 if out.get("status") in ("rolled_back", "noop") else 2

    state = load_db(db_path)
    rows, problems = target_identity(state, rules)
    changes = diff_rows(rows)
    group_fixes = group_fk_fixes(state, rows)
    run_id = "idmig_%s_%s" % (_ts(), R.digest(str(datetime.now()), 6)[:8])

    report = {
        "generated_at": _now(),
        "migration": MIGRATION_VERSION,
        "mode": "apply" if args.apply else "dry-run",
        "db": str(db_path),
        "rules": rules.summary(),
        "run_id": run_id,
        "counts": {
            "sources": len(rows),
            "changed_rows": len(changes),
            "changed_fields": sum(len(c["changes"]) for c in changes),
            "group_fk_fixed": len(group_fixes),
            "needs_review_sources": len(problems),
        },
        "changes": changes,
        "group_fixes": group_fixes,
        "needs_review": problems,
        "idempotent": len(changes) == 0 and len(group_fixes) == 0,
    }

    backup = None
    if args.apply and not args.no_backup:
        backup = backup_db(db_path)
        report["backup"] = str(backup)

    if args.apply:
        summary = apply_changes(db_path, state, rows, changes, group_fixes, problems, rules,
                                run_id=run_id, actor=args.actor)
        summary["backup"] = str(backup) if backup else None
        summary["rules_version"] = rules.version
        summary["rules_sha256"] = rules.sha256
        summary["group_ids_touched"] = sorted({g["group_id"] for g in group_fixes})
        summary["group_org_before"] = {g["group_id"]: g["organization_id_before"]
                                       for g in group_fixes}
        report["applied"] = summary
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({"kind": "head", **summary, "at": _now(),
                                 "actor": args.actor, "db": str(db_path),
                                 "migration": MIGRATION_VERSION}, ensure_ascii=False) + "\n")
            for ch in changes:
                fh.write(json.dumps({"kind": "change", "run_id": run_id,
                                     "source_id": ch["source_id"], "changes": ch["changes"],
                                     "rule": ch["rule"], "status": ch["status"],
                                     "evidence": ch["evidence"], "at": _now()},
                                    ensure_ascii=False) + "\n")
    # ---- 记录：迁移报告 + 复核台账
    records = Path(args.records)
    records.parent.mkdir(parents=True, exist_ok=True)
    records.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    review = build_review(state, rules, rows, group_fixes, problems,
                          fusion_v1=Path(args.fusion_v1))
    Path(args.review_out).write_text(json.dumps(review, ensure_ascii=False, indent=1),
                                     encoding="utf-8")

    # 只打一份机器可读 JSON（演练/执行结论都在里面），避免下游脚本解析到两段输出
    printable = {
        "mode": report["mode"],
        "db": report["db"],
        "counts": report["counts"],
        "rules_version": rules.version,
        "rules_sha256": rules.sha256,
        "idempotent": report["idempotent"],
        "run_id": run_id,
        "applied": report.get("applied"),
        "records": str(records),
        "review_out": str(args.review_out),
    }
    print(json.dumps(printable, ensure_ascii=False, indent=1))
    return 0


def build_review(state: dict, rules: R.Rules, rows: list[dict], group_fixes: list[dict],
                 problems: list[dict], *, fusion_v1: Path) -> dict:
    """复核台账：8 个同名 publisher 跨 org、70 条分组待复核、歧义域名/名称、文件漂移。"""
    from collections import defaultdict

    by_name = defaultdict(set)
    for src in state["sources"]:
        by_name[src.get("publisher_name") or ""].add(src["organization_id"])
    same_name = []
    for name, ids in sorted(by_name.items()):
        if len(ids) > 1:
            same_name.append({
                "publisher_name": name,
                "organization_ids": sorted(ids),
                "display_names": sorted({(state["orgs"].get(i) or {}).get("display_name") or ""
                                         for i in ids}),
                "domains": sorted({(state["orgs"].get(i) or {}).get("canonical_domain") or ""
                                   for i in ids}),
                "status": "needs_review",
                "decision": "保留为不同机构（不因同名合并）；如确认同一机构，须在规则文件里加显式 alias",
            })

    drift = []
    if fusion_v1.exists():
        delivered = {r["source_id"]: r for r in json.loads(fusion_v1.read_text(encoding="utf-8"))}
        after = {r["source_id"]: r["organization_id_after"] for r in rows}
        for sid, rec in delivered.items():
            if sid in after and rec.get("organization_id") != after[sid]:
                drift.append({"source_id": sid, "publisher_name": rec.get("publisher_name"),
                              "delivered_organization_id": rec.get("organization_id"),
                              "canonical_organization_id": after[sid],
                              "status": "delivery_stale",
                              "fix": "重建交付文件（research/v0.6.2/scripts/rebuild_delivery.py）"})

    return {
        "generated_at": _now(),
        "rules_version": rules.version,
        "rules_sha256": rules.sha256,
        "thresholds": {
            "same_publisher_name_cross_org": len(same_name),
            "group_needs_review": len(group_fixes),
            "identity_uncertain": len(problems),
            "delivery_drift_rows": len(drift),
        },
        "policy": ("不确定的保留 needs_review 状态并逐条列出；不为'干净'而硬合并。"
                   "任何合并都必须出现在 config/source_identity.rules.v1.json 的 "
                   "name_aliases / organization_bindings 里，并附证据。"),
        "same_publisher_name_cross_org": same_name,
        "group_needs_review": group_fixes,
        "identity_uncertain": problems,
        "delivery_drift": drift,
        "rules_review": rules.review,
    }


if __name__ == "__main__":
    raise SystemExit(main())
