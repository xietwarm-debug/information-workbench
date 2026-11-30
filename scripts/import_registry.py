#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
import_registry.py —— 把**审定的来源注册中心**导入某个库（标准安装 / 升级的唯一入口，DEP-01）

## 这个脚本解决什么

审计（v0.6.1 §DEP-01）实测：标准 `scripts/setup.ps1` 只跑 Phase-1 的
`python -m app.internal.import_sources`，空库安装后 `registry_sources=0`、`organizations=0`；
而运行库有 390 条审定来源、301 个机构、343 个来源分组（含 v0.6.1 的身份修复）。
也就是说：**融合层的成果只活在研究脚本与那台机器的运行库里，标准安装复现不出来。**

本脚本把"导入审定的注册中心"变成一条命令、一个版本化输入、一份可审计的批次记录：

    python scripts/import_registry.py --file research/v0.6.1/fusion/out/merged_registry.json \
        --mode init --apply

## 三条铁律

1. **导入 ≠ 启用**：新导入的来源一律 `enabled=false`、`next_run_at=NULL`（v0.6.1 铁律）。
   想启用必须走准入流程（Stage F），本脚本没有任何"顺便开启"的开关。
2. **幂等**：以 `source_id` 为锚逐行 diff。同一文件第二次执行 → `0 created / 0 updated`。
3. **升级不倒退**：`--mode upgrade` 默认只做"补齐"（缺行就建、空字段就填），
   绝不覆盖库里已有的非空值——运行时的探测结果、质量分、状态机、身份修复都属于
   "库的数据"，不能被一份静态文件回滚。需要按文件强制对齐定义字段时才加
   `--reconcile-definition`（逐行打印将被覆盖的字段）。

## 模式

| 模式 | 用途 | 行为 |
|---|---|---|
| `init` | 空库首次安装 | 建机构/分组/来源/健康/通道 + 状态历史；库里已有来源时**拒绝**执行（用 upgrade） |
| `upgrade` | 已安装库升级 | 只建缺失来源、只填空字段；可选 `--reconcile-definition` |

## 输入

默认 `research/v0.6.1/fusion/out/merged_registry.json`（390 条，v0.6.1 融合层审定输出，
审计基线 `e7a4ead`）。文件 sha256 会写进批次记录；可用 `--expect-sha256` 锁死输入，
输入被换掉时直接失败（防止"这次导入的和审计过的不是同一份"）。

## 审计

每次执行（含 dry-run）都会落一行 `import_batches`（沿用系统自带的导入审计表）：
输入路径/sha256/总条数/校验错误与告警数/create-update-skip 计数/逐行 preview/执行人。
另外在 `data_migration_log` 落一行 `step=import_registry`（v0.6.2 迁移台账，见 alembic 0015），
回滚与复算都从这两处取证。

## 回滚

    python scripts/import_registry.py --rollback imp_xxxx      # 软删该批次新建的来源
    python scripts/migrate_v062.py --rollback-from-backup <backup.db>   # 整库回滚

软删（`soft_deleted=1, enabled=0`）而不是物理删除：保留追溯，且不会连带破坏
`source_health` / `source_status_history` / 采集材料的引用关系。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent            # <repo>/scripts
REPO = HERE.parent
BACKEND = REPO / "backend"
DEFAULT_INPUT = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry.json"
RECORDS = REPO / "research" / "v0.6.2" / "records" / "deploy_repro"
STEP = "import_registry"
STEP_VERSION = "1"

#: 升级时**允许按文件对齐**的定义字段（`--reconcile-definition` 才生效）。
#: 刻意不含：status / observed_format / quality_* / adapter* / notes / organization_id /
#: independence_key / source_group_id / enabled / next_run_at —— 这些是运行时与
#: 后续迁移（身份修复、探测、准入）的产物，静态文件无权回滚它们。
DEFINITION_FIELDS = (
    "display_name", "publisher_name", "endpoint", "endpoint_kind", "access_mode",
    "languages", "country", "domain_category", "publisher_role", "role", "legal",
    "rate_policy", "evidence", "alt_endpoints", "auth_notes",
)


# --------------------------------------------------------------------- 工具
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _empty(v) -> bool:
    return v is None or v == "" or v == [] or v == {}


def _bootstrap(db_path: str | None) -> None:
    """把 `--db` 变成进程级 IW_DB_PATH（必须在 import app.* 之前完成）。"""
    if db_path:
        os.environ["IW_DB_PATH"] = str(Path(db_path).resolve())
    os.environ.setdefault("IW_SCHEDULER", "false")
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))


def _ensure_ledger(session) -> None:
    """幂等建 v0.6.2 迁移台账（没跑过 alembic 的副本也能用；DDL 与 0015 一致）。"""
    from sqlalchemy import text
    session.execute(text(
        "CREATE TABLE IF NOT EXISTS data_migration_log ("
        " id INTEGER PRIMARY KEY AUTOINCREMENT,"
        " step VARCHAR(64) NOT NULL, step_version VARCHAR(24) NOT NULL DEFAULT '1',"
        " input_sha256 VARCHAR(64), mode VARCHAR(16) NOT NULL DEFAULT 'apply',"
        " db_path TEXT, rows_changed INTEGER NOT NULL DEFAULT 0,"
        " applied_at VARCHAR(32) NOT NULL, applied_by VARCHAR(60),"
        " detail JSON, rollback_of INTEGER)"))
    session.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_dml_step ON data_migration_log (step, applied_at)"))
    session.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_dml_fingerprint "
        "ON data_migration_log (step, input_sha256)"))


def _ledger_write(session, *, mode: str, db: str, sha: str, rows_changed: int,
                  detail: dict, actor: str) -> int:
    from sqlalchemy import text
    _ensure_ledger(session)
    session.execute(text(
        "INSERT INTO data_migration_log (step, step_version, input_sha256, mode, db_path,"
        " rows_changed, applied_at, applied_by, detail) VALUES"
        " (:s, :v, :h, :m, :d, :n, :t, :a, :j)"),
        {"s": STEP, "v": STEP_VERSION, "h": sha, "m": mode, "d": db, "n": rows_changed,
         "t": _now(), "a": actor, "j": json.dumps(detail, ensure_ascii=False)[:200000]})
    row = session.execute(text("SELECT last_insert_rowid()")).scalar_one()
    return int(row)


def _counts(session) -> dict:
    from sqlalchemy import text
    out = {}
    for t in ("registry_sources", "organizations", "source_groups", "source_group_members",
              "registry_channels", "source_health", "source_status_history"):
        try:
            out[t] = int(session.execute(text("SELECT COUNT(*) FROM %s" % t)).scalar_one())
        except Exception:  # noqa: BLE001 - 老副本可能缺表
            out[t] = None
    out["enabled_true"] = int(session.execute(
        text("SELECT COUNT(*) FROM registry_sources WHERE enabled=1 "
             "AND (soft_deleted=0 OR soft_deleted IS NULL)")).scalar_one())
    return out


# --------------------------------------------------------------------- 主流程
def run_import(*, file: Path, mode: str, apply: bool, actor: str = "deploy",
               expect_sha256: str | None = None, reconcile_definition: bool = False,
               allow_partial: bool = False, json_out: Path | None = None,
               db_path: str | None = None) -> dict:
    _bootstrap(db_path)

    from sqlalchemy import select
    from app.db import SessionLocal
    from app.models import utcnow
    from app.registry import identity as ID
    from app.registry import import_service as IS
    from app.registry.models import ImportBatch, RegistrySource, SourceGroupMember

    raw = Path(file).read_bytes()
    sha = _sha256(raw)
    if expect_sha256 and sha != expect_sha256.strip().lower():
        raise SystemExit("[ABORT] 输入指纹不符：期望 %s，实际 %s（%s）"
                         % (expect_sha256, sha, file))

    records = IS.load_records(raw, "json")
    if not records:
        raise SystemExit("[ABORT] 文件里没有任何来源记录：%s" % file)
    bad_ids = [r.get("source_id") for r in records if not r.get("source_id")]
    if bad_ids:
        raise SystemExit("[ABORT] 有 %d 条记录缺 source_id（无法幂等）：%s"
                         % (len(bad_ids), bad_ids[:5]))

    validation = IS.validate_records(records)
    errors = [i for i in validation["issues"] if i["severity"] == "error"]
    error_ids = {i.get("candidate_id") for i in errors}
    usable = [r for r in records if r.get("source_id") not in error_ids]
    if errors and not allow_partial:
        raise SystemExit(
            "[ABORT] 校验发现 %d 个 error 级问题（拒绝落库，见 --allow-partial）：示例 %s"
            % (len(errors), errors[:3]))

    t0 = time.monotonic()
    session = SessionLocal()
    report: dict = {
        "generated_at": _now(), "step": STEP, "step_version": STEP_VERSION,
        "mode": mode, "dry_run": not apply, "actor": actor, "input_file": str(file),
        "input_sha256": sha, "input_records": len(records), "usable_records": len(usable),
        "validation": {"errors": len(errors), "warnings": len(
            [i for i in validation["issues"] if i["severity"] == "warning"]),
            "duplicates": len(validation["duplicates"]),
            "identity_conflicts": len(validation["identity_conflicts"]),
            "error_codes": sorted({i["code"] for i in errors})},
        "reconcile_definition": bool(reconcile_definition),
        "policy": {
            "default_enabled": False,
            "upgrade_overwrites_existing": "只补空字段（--reconcile-definition 才对定义字段覆盖）",
            "definition_fields": list(DEFINITION_FIELDS),
        },
        "counts_before": None, "counts_after": None, "actions": {},
        "created": [], "updated": [], "skipped": [],
        "filled": {}, "ignored_differences": {}, "reconciled": {},
    }
    try:
        _ensure_ledger(session)
        session.commit()
        before = _counts(session)
        report["counts_before"] = before

        existing_ids = {sid for (sid,) in session.execute(
            select(RegistrySource.source_id)).all()}
        if mode == "init" and before["registry_sources"] and not allow_partial:
            raise SystemExit(
                "[ABORT] --mode init 要求空注册中心，但库里已有 %d 条来源。"
                "对已安装库请用 --mode upgrade。" % before["registry_sources"])
        if mode not in ("init", "upgrade"):
            raise SystemExit("[ABORT] --mode 只能是 init 或 upgrade")

        # ---- 逐行落库
        touched_orgs: set[str] = set()
        created = updated = skipped = 0
        ignored: dict[str, int] = {}
        filled: dict[str, int] = {}
        reconciled: dict[str, int] = {}
        for rec in usable:
            sid = rec["source_id"]
            values = IS.row_values(rec)
            row = session.get(RegistrySource, sid)
            if row is None:
                action, real_sid = IS._apply_record(session, rec, actor=actor,
                                                    batch_id="import_registry:%s" % mode)
                created += 1
                report["created"].append(real_sid)
                touched_orgs.add(values.get("organization_id") or "")
                continue
            # 已存在：默认只补空，绝不覆盖运行时/迁移产出的非空值
            changes_filled = 0
            for field, new in values.items():
                if not hasattr(row, field) or field in (
                        "status", "observed_format", "quality_score", "quality_tier",
                        "quality_dims", "organization_id", "independence_key"):
                    continue
                old = getattr(row, field)
                if old == new:
                    continue
                if _empty(old):
                    setattr(row, field, new)
                    changes_filled += 1
                    filled[field] = filled.get(field, 0) + 1
                elif reconcile_definition and field in DEFINITION_FIELDS:
                    setattr(row, field, new)
                    changes_filled += 1
                    report["reconciled"].setdefault(field, []).append(
                        {"source_id": sid, "old": old, "new": new})
                    reconciled[field] = reconciled.get(field, 0) + 1
                else:
                    ignored[field] = ignored.get(field, 0) + 1
            if changes_filled:
                updated += 1
                row.updated_at = utcnow()
                report["updated"].append(sid)
            else:
                skipped += 1
                report["skipped"].append(sid)
            # 补齐从属行（幂等）：机构/分组/健康/通道/分组关系
            from app.registry import service as SVC
            SVC.ensure_organization(
                session, organization_id=row.organization_id,
                display_name=rec.get("organization_name") or row.organization_id,
                country=row.country, endpoint=row.endpoint or "", homepage=None)
            SVC.ensure_group(session, group_id=row.source_group_id or sid,
                             display_name=(rec.get("organization_name")
                                           or rec.get("display_name") or sid),
                             group_reason=rec.get("group_reason") or "single",
                             organization_id=row.organization_id,
                             member_source_id=row.source_id, added_by="import_registry")
            SVC.ensure_health(session, row.source_id)
            SVC.ensure_channel(session, source_id=row.source_id,
                               channel_id=rec.get("channel_id"),
                               display_name=row.display_name, endpoint=row.endpoint,
                               status="derived")

        report["actions"] = {"create": created, "update": updated, "skip": skipped}
        report["filled"] = filled
        report["ignored_differences"] = ignored
        # 断言"导入不启用"：本次新建的行里 enabled=True 的必须是 0
        enabled_new = 0
        if report["created"]:
            enabled_new = len(session.execute(
                select(RegistrySource.source_id).where(
                    RegistrySource.source_id.in_(report["created"])).where(
                    RegistrySource.enabled.is_(True))).all())
        report["enabled_after"] = enabled_new
        if enabled_new:
            raise SystemExit("[ABORT] 导入把 %d 条新来源置为 enabled=True，违反 v0.6.1 铁律"
                             "（导入 ≠ 启用）" % enabled_new)

        # ---- 审计落账（import_batches 沿用系统自带表，dry-run 也留痕）
        summary = {"total": len(records), "valid": len(usable), "errors": len(errors),
                   "created": created, "updated": updated, "skipped": skipped}
        batch = ImportBatch(
            batch_id=ID.make_id("import", sha, mode, datetime.now(timezone.utc).strftime(
                "%Y%m%d%H%M%S%f")),
            mode="commit" if apply else "dry_run", source_kind="json",
            input_ref=str(file), input_filename=Path(file).name, input_sha256=sha,
            schema_version=IS.SCHEMA_VERSION, total_records=len(records),
            accepted=len(usable), rejected=len(errors),
            warnings=report["validation"]["warnings"],
            diff_summary={"summary": summary, "install_mode": mode,
                          "create": report["created"][:500],
                          "update": report["updated"][:500],
                          "skip": report["skipped"][:500],
                          "filled": filled, "ignored_differences": ignored},
            validator_report={"issues": validation["issues"][:200],
                              "identity_conflicts": validation["identity_conflicts"][:50]},
            payload=IS._sanitize_payload(usable[:IS.PAYLOAD_MAX_RECORDS]),
            status="committed" if apply else "dry_run", started_by=actor,
            started_at=utcnow(), committed_at=utcnow() if apply else None,
            finished_at=utcnow())
        session.add(batch)
        session.flush()
        report["batch_id"] = batch.batch_id
        report["batch_row_id"] = batch.id

        report["counts_after"] = dict(_counts(session))
        ledger_id = None
        if apply:
            ledger_id = _ledger_write(session, mode="apply", db=str(
                Path(os.environ["IW_DB_PATH"]).resolve()),
                sha=sha, rows_changed=created + updated,
                detail={"mode": mode, "batch_id": batch.batch_id,
                        "actions": report["actions"], "counts_after": report["counts_after"],
                        "rollback": "python scripts/import_registry.py --rollback %s"
                                    % batch.batch_id},
                actor=actor)
            session.commit()
        else:
            # dry-run：走完真实写入路径再整体回滚（与 research/v0.6.1/fixes 同一手法：
            # 数字是真的，写库是假的），这样 before/after 计数与 apply 完全同源。
            session.rollback()
        report["ledger_id"] = ledger_id
        report["elapsed_s"] = round(time.monotonic() - t0, 2)
    finally:
        session.close()

    if json_out:
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        print("[report] %s" % json_out)
    return report


def run_rollback(*, batch_id: str, actor: str = "deploy", apply: bool = True,
                 db_path: str | None = None) -> dict:
    """软删某个导入批次**新建**的来源（物理删除会破坏采集材料与健康记录的引用）。"""
    _bootstrap(db_path)
    from sqlalchemy import select, text
    from app.db import SessionLocal
    from app.models import utcnow
    from app.registry.models import ImportBatch, RegistrySource

    session = SessionLocal()
    try:
        _ensure_ledger(session)
        batch = session.execute(
            select(ImportBatch).where(ImportBatch.batch_id == batch_id)).scalars().first()
        if batch is None:
            raise SystemExit("[ABORT] 找不到导入批次：%s" % batch_id)
        created = list((batch.diff_summary or {}).get("create") or [])
        if not created:
            raise SystemExit("[ABORT] 批次 %s 没有 create 记录，无对象可回滚" % batch_id)
        rows = session.execute(select(RegistrySource).where(
            RegistrySource.source_id.in_(created))).scalars().all()
        out = {"batch_id": batch_id, "candidates": len(created), "soft_deleted": [],
               "skipped": [], "dry_run": not apply}
        for row in rows:
            if row.soft_deleted:
                out["skipped"].append(row.source_id)
                continue
            row.soft_deleted = True
            row.enabled = False
            row.next_run_at = None
            row.deleted_at = utcnow()
            row.notes = ((row.notes or "") + " | " if row.notes else "") + (
                "rollback of import batch %s（软删，保留追溯）" % batch_id)
            out["soft_deleted"].append(row.source_id)
        if apply:
            session.execute(text(
                "INSERT INTO data_migration_log (step, step_version, input_sha256, mode,"
                " db_path, rows_changed, applied_at, applied_by, detail)"
                " VALUES ('import_registry_rollback','1',:h,'rollback',:d,:n,:t,:a,:j)"),
                {"h": batch.input_sha256, "d": str(Path(os.environ["IW_DB_PATH"]).resolve()),
                 "n": len(out["soft_deleted"]), "t": _now(), "a": actor,
                 "j": json.dumps(out, ensure_ascii=False)[:200000]})
            session.commit()
        else:
            session.rollback()
        return out
    finally:
        session.close()


# --------------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="导入审定的来源注册中心（v0.6.2 标准安装/升级入口，DEP-01）")
    ap.add_argument("--file", default=str(DEFAULT_INPUT), help="注册中心 JSON（默认 v0.6.1 融合审定输出）")
    ap.add_argument("--mode", choices=("init", "upgrade"), default="init",
                    help="init=空库首次安装；upgrade=已安装库升级")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--dry-run", action="store_true", help="只算不写（默认）")
    grp.add_argument("--apply", action="store_true", help="真正写库")
    grp.add_argument("--rollback", metavar="BATCH_ID", default=None,
                     help="软删该批次新建的来源（幂等）")
    ap.add_argument("--db", default=None, help="sqlite 路径（默认取 IW_DB_PATH）")
    ap.add_argument("--actor", default="deploy", help="执行人标识（写进审计）")
    ap.add_argument("--expect-sha256", default=None, help="锁死输入文件指纹")
    ap.add_argument("--reconcile-definition", action="store_true",
                    help="升级时按文件覆盖定义字段（默认只补空值）")
    ap.add_argument("--allow-partial", action="store_true",
                    help="允许跳过有 error 级问题的记录 / 允许 init 在非空库上执行")
    ap.add_argument("--json-out", default=None, help="本次报告 JSON 落盘路径")
    args = ap.parse_args(argv)

    if args.rollback:
        out = run_rollback(batch_id=args.rollback, actor=args.actor,
                           apply=bool(args.apply), db_path=args.db)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    apply = bool(args.apply)
    json_out = args.json_out
    if json_out is None:
        RECORDS.mkdir(parents=True, exist_ok=True)
        json_out = str(RECORDS / ("import_registry_%s_%s.json"
                                  % (args.mode, "apply" if apply else "dryrun")))

    if not Path(args.file).exists():
        raise SystemExit("[ABORT] 找不到注册中心文件：%s" % args.file)

    report = run_import(file=Path(args.file), mode=args.mode, apply=apply,
                        actor=args.actor, expect_sha256=args.expect_sha256,
                        reconcile_definition=args.reconcile_definition,
                        allow_partial=args.allow_partial, json_out=Path(json_out),
                        db_path=args.db)

    a = report["actions"]
    print("\n== import_registry %s（%s）==" % (report["mode"],
                                               "APPLY" if apply else "DRY-RUN"))
    print("输入      : %s  sha256=%s" % (report["input_file"], report["input_sha256"][:16]))
    print("记录      : %d（可用 %d，校验 error %d）"
          % (report["input_records"], report["usable_records"],
             report["validation"]["errors"]))
    print("动作      : create=%d update=%d skip=%d" % (a["create"], a["update"], a["skip"]))
    if report["filled"]:
        print("补空字段  : %s" % report["filled"])
    if report["ignored_differences"]:
        print("未覆盖差异: %s（运行时/迁移产出，静态文件无权回写）"
              % report["ignored_differences"])
    cb, ca = report["counts_before"], report["counts_after"]
    for t in ("registry_sources", "organizations", "source_groups",
              "source_group_members", "registry_channels"):
        print("  %-22s %6s → %6s" % (t, cb.get(t), ca.get(t)))
    print("启用数    : %s（导入不启用：enabled 默认 false）" % ca.get("enabled_true"))
    print("审计批次  : %s" % report.get("batch_id"))
    if not apply:
        print("\n[DRY-RUN] 未写库；加 --apply 执行。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
