#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
make_release_manifest.py —— 生成**发布快照清单**（CLAIM-01）

## 审计原缺陷（v0.6.1 §CLAIM-01，`docs/v0.6.1/00_INTEGRATION_SUMMARY.md:18`）

那份总览把**不同口径、不同时间点**的数字放进同一张表：既有"某个历史阶段探测得到的
128/251 = 51.0%"（一次网络验证的瞬时结果），也有"加自建 75 → 全库 verified 203"
（另一次阶段统计），还有"390 源 / 275 机构 / 242 独立"。读者无法判断哪个数字对应
哪个库、哪个提交、哪次运行；换个环境复算不出来，也就无法证伪。

## 本脚本的口径（唯一口径）

**所有当前指标都从同一份数据库副本、用同一个脚本、在同一时刻算出。**

1. 先用 sqlite 在线备份 API 把目标库复制成 `data/runtime/backups/release_snapshot_<sha8>.db`，
   并记录该副本的 sha256 —— 之后**只读这份副本**（不读活库，避免边算边变）；
2. 每个指标在 `metric_definitions` 里给出**可执行的定义**（一句 SQL，或明确的代码路径）；
3. 历史阶段指标单独放在 `historical_metrics`，标注出自哪份文档、属于哪个阶段，
   **绝不与当前指标混在一张表里**；
4. `--verify <manifest.json>` 用同一脚本重算并逐键比对：第三方拿到清单与副本就能复算。

## 用法

    # 生成（会先做备份副本，再只从副本算）
    python scripts/make_release_manifest.py \
        --db data/runtime/v062_deploy.db \
        --out docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json \
        --test-log research/v0.6.2/records/deploy_repro/tests_without_pypdf.log \
        --test-log research/v0.6.2/records/deploy_repro/tests_with_pypdf.log

    # 复算校验（第三方：拿到 manifest 与 db_backup_path 即可）
    python scripts/make_release_manifest.py --verify docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json

`--no-copy` 直接用 `db_backup_path` 里已有的副本重算（不新建备份），用于 `--verify`。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BACKEND = REPO / "backend"
MANIFEST_SCHEMA = "iw.release_snapshot_manifest/1"
BACKUP_DIR = REPO / "data" / "runtime" / "backups"
DEFAULT_HISTORICAL = REPO / "docs" / "v0.6.1" / "00_INTEGRATION_SUMMARY.md"


# ============================================================ 小工具
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _git(*args: str) -> str:
    try:
        out = subprocess.run(["git", *args], cwd=str(REPO), capture_output=True,
                             text=True, encoding="utf-8", errors="replace")
        return (out.stdout or "").strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001 - 极简环境里可能没有 git
        return ""


def _freeze() -> tuple[str, list[str]]:
    """已安装依赖清单（只取 pip freeze 的名字+版本，不含路径/密钥）。"""
    try:
        out = subprocess.run([sys.executable, "-m", "pip", "freeze"],
                             capture_output=True, text=True, encoding="utf-8",
                             errors="replace")
        lines = sorted(ln.strip() for ln in (out.stdout or "").splitlines()
                       if ln.strip() and not ln.startswith("#"))
    except Exception:  # noqa: BLE001
        lines = []
    return _sha256_bytes("\n".join(lines).encode("utf-8")), lines


def _copy_db(src: Path) -> Path:
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    src_sha = _sha256(src)[:8]
    dest = BACKUP_DIR / ("release_snapshot_%s_%s.db" % (
        src_sha, datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")))
    con = sqlite3.connect(str(src), timeout=30)
    try:
        dst = sqlite3.connect(str(dest))
        try:
            con.backup(dst)                 # 在线备份：WAL 下也一致
        finally:
            dst.close()
    finally:
        con.close()
    return dest


# ============================================================ 指标定义（单一来源）
#: 每个指标 = (一句 SQL | 代码路径)。所有 SQL 都在**副本**上执行。
SQL_METRICS: dict[str, str] = {
    "registry_sources": "SELECT COUNT(*) FROM registry_sources",
    "registry_sources_enabled": "SELECT COUNT(*) FROM registry_sources WHERE enabled=1",
    "registry_sources_pending_review": (
        "SELECT COUNT(*) FROM registry_sources WHERE enabled=0 AND status='candidate'"),
    "organizations": "SELECT COUNT(*) FROM organizations",
    "organizations_soft_deleted": "SELECT COUNT(*) FROM organizations WHERE soft_deleted=1",
    "source_groups": "SELECT COUNT(*) FROM source_groups",
    "source_group_members": "SELECT COUNT(*) FROM source_group_members",
    "registry_channels": "SELECT COUNT(*) FROM registry_channels",
    "source_health_rows": "SELECT COUNT(*) FROM source_health",
    "import_batches": "SELECT COUNT(*) FROM import_batches",
    "data_migration_log_rows": "SELECT COUNT(*) FROM data_migration_log",
    "phase1_publishers": "SELECT COUNT(*) FROM publisher",
    "phase1_channels": "SELECT COUNT(*) FROM channel",
    "phase1_endpoints": "SELECT COUNT(*) FROM endpoint",
    "articles": "SELECT COUNT(*) FROM articles",
    "articles_with_source_host": (
        "SELECT COUNT(*) FROM articles WHERE source_host IS NOT NULL AND source_host<>''"),
    "articles_host_form_primary_domain": (
        # 领域被污染成主机名的条数（UI-01 的验收指标；必须为 0）
        "SELECT COUNT(*) FROM articles WHERE primary_domain IS NOT NULL"
        " AND primary_domain LIKE '%.%'"),
    "distinct_primary_domain": (
        "SELECT COUNT(DISTINCT primary_domain) FROM articles WHERE primary_domain IS NOT NULL"),
    "subscriptions": "SELECT COUNT(*) FROM subscriptions",
    "events": "SELECT COUNT(*) FROM events",
}
CODE_METRICS = {
    "primary_only_organization_count": (
        "app.registry.service.independence_summary(session)['primary_only_organization_count']"),
    "inflation_ratio": "app.registry.service.independence_summary(session)['inflation_ratio']",
    "distinct_primary_domain_values": (
        "sqlite: SELECT DISTINCT primary_domain FROM articles（逐值列出，供人工核对菜单）"),
    "alembic_version": "SELECT version_num FROM alembic_version（单行）",
    "sqlite_quick_check": "PRAGMA quick_check",
}


def _metrics(db: Path) -> dict:
    """在副本上算全部当前指标（同一副本、同一脚本、同一时刻）。"""
    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    out: dict = {}
    try:
        for name, sql in SQL_METRICS.items():
            try:
                out[name] = int(con.execute(sql).fetchone()[0])
            except sqlite3.Error as exc:      # 表可能不存在（老副本）
                out[name] = None
                out.setdefault("errors", {})[name] = str(exc)[:160]
        try:
            out["distinct_primary_domain_values"] = sorted(
                r[0] for r in con.execute(
                    "SELECT DISTINCT primary_domain FROM articles"
                    " WHERE primary_domain IS NOT NULL"))
        except sqlite3.Error:
            out["distinct_primary_domain_values"] = None
        try:
            out["alembic_version"] = con.execute(
                "SELECT version_num FROM alembic_version").fetchone()[0]
        except sqlite3.Error:
            out["alembic_version"] = None
        out["sqlite_quick_check"] = con.execute("PRAGMA quick_check").fetchone()[0]
    finally:
        con.close()

    # 独立性口径走**代码路径**（不许在这里另写一套算法）：临时把进程指向副本再调服务层
    saved = os.environ.get("IW_DB_PATH")
    os.environ["IW_DB_PATH"] = str(db)
    sys.path.insert(0, str(BACKEND))
    try:
        for mod in [m for m in list(sys.modules) if m.startswith("app.")]:
            if not mod.startswith("app.registry.domain_taxonomy"):
                sys.modules.pop(mod, None)
        from app.db import SessionLocal
        from app.registry import service
        session = SessionLocal()
        try:
            summary = service.independence_summary(session)
            out["primary_only_organization_count"] = \
                summary.get("primary_only_organization_count")
            out["inflation_ratio"] = summary.get("inflation_ratio")
            out["publisher_count"] = summary.get("publisher_count")
            out["naive_source_count"] = summary.get("naive_source_count")
        finally:
            session.close()
    except Exception as exc:  # noqa: BLE001 - 服务层不可用时如实留空并记录原因
        out["primary_only_organization_count"] = None
        out["inflation_ratio"] = None
        out.setdefault("errors", {})["independence_summary"] = \
            "%s: %s" % (type(exc).__name__, str(exc)[:200])
    finally:
        if saved is None:
            os.environ.pop("IW_DB_PATH", None)
        else:
            os.environ["IW_DB_PATH"] = saved
    return out


def _config_version() -> dict:
    files = {}
    for pattern in ("config/*.yaml", "config/*.yml", "config/*.json"):
        for p in sorted(REPO.glob(pattern)):
            files[str(p.relative_to(REPO)).replace("\\", "/")] = _sha256(p)
    doc = {"app_version": None, "config_files": files,
           "config_bundle_sha256": _sha256_bytes(
               json.dumps(files, sort_keys=True).encode("utf-8"))}
    try:
        sys.path.insert(0, str(BACKEND))
        from app.config import settings
        doc["app_version"] = getattr(settings, "version", None)
    except Exception:  # noqa: BLE001
        pass
    return doc


def _rel(p: Path) -> str:
    """相对仓库根的 posix 路径（入参可能是相对路径，先 resolve 再算相对）。"""
    try:
        return str(p.resolve().relative_to(REPO)).replace("\\", "/")
    except ValueError:
        return str(p.resolve()).replace("\\", "/")


def _read_text_any(path: Path) -> str:
    """读文本：兼容 pytest 直接写出的 UTF-8 与 PowerShell Tee-Object 的 UTF-16LE。"""
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-16", "utf-8"):
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, UnicodeError):
            continue
    return raw.decode("utf-8", "replace")


def _parse_test_log(path: Path) -> dict:
    path = path.resolve()
    text = _read_text_any(path)
    summary = re.findall(r"(\d+) passed", text)
    failed = re.findall(r"(\d+) failed", text)
    skipped = re.findall(r"(\d+) skipped", text)
    errors = re.findall(r"(\d+) error", text)
    return {"log": _rel(path),
            "log_sha256": _sha256(path),
            "passed": int(summary[-1]) if summary else None,
            "failed": int(failed[-1]) if failed else 0,
            "skipped": int(skipped[-1]) if skipped else 0,
            "errors": int(errors[-1]) if errors else 0,
            "tail": [ln for ln in text.strip().splitlines()[-3:]]}


def _evidence(paths: list[Path]) -> list[dict]:
    out = []
    for p in paths:
        p = p.resolve()
        if p.exists() and p.is_file():
            out.append({"path": _rel(p),
                        "bytes": p.stat().st_size, "sha256": _sha256(p)})
    return sorted(out, key=lambda x: x["path"])


# ============================================================ 历史指标（单独标注）
def _historical(path: Path) -> dict:
    """v0.6.1 阶段指标：只作历史引用，**不与本轮指标混用**。"""
    return {
        "label": "HISTORICAL — v0.6.1 阶段指标（不可用于本轮发布结论）",
        "measured_for": "v0.6.1 Stage A–G（2026-11-29，分支 dev/v0.6.1）",
        "source_document": str(path.relative_to(REPO)).replace("\\", "/") if path.exists()
        else None,
        "source_document_sha256": _sha256(path) if path.exists() else None,
        "why_separate": (
            "这些数字来自**当时的网络探测与阶段统计**（候选 392 / 去重 390 / 实测 251 / "
            "样本解析 128=51.0% / 全库 verified 203 / 独立机构 242 / 首批启用 10 / 新采材料 187）。"
            "它们对应的是那份运行库与那次探测，本轮无法从当前副本复算，"
            "因此只作历史记录；本轮结论一律用上面 metrics 里的键。"),
        "metrics": {
            "candidate_sources_total": 392,
            "deduplicated_sources": 390,
            "live_validated_sources": 251,
            "sample_parse_success": {"numerator": 128, "denominator": 251,
                                     "ratio": 0.51, "note": "加自建 75 → 全库 verified 203"},
            "registry_verified_total": 203,
            "primary_independent_organizations": 242,
            "inflation_ratio_upper_bound": 1.61,
            "first_batch_enabled": 10,
            "new_materials_collected": 187,
        },
    }


# ============================================================ 生成 / 校验
DEFAULT_EVIDENCE = [
    "research/v0.6.2/records/deploy_repro/dep01_before_counts.json",
    "research/v0.6.2/records/deploy_repro/registry_identity_audited.json",
    "research/v0.6.2/records/deploy_repro/import_registry_init_apply.json",
    "research/v0.6.2/records/deploy_repro/migrate_v062_apply_20261130T031022Z.json",
    "research/v0.6.2/records/domain_migration.json",
    "data/migrations/v0.6.2/identity_rekey.json",
    "docs/v0.6.2/07_DEPLOYMENT_AND_MIGRATION.md",
    "docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json",
]


def build(*, db: Path, out: Path, test_logs: list[Path], evidence: list[Path],
          no_copy: bool = False, backup: Path | None = None,
          historical: Path = DEFAULT_HISTORICAL) -> dict:
    if no_copy:
        if backup is None:
            raise SystemExit("[ABORT] --no-copy 需要 --backup <副本路径>")
        snap = backup
    elif backup is not None:
        snap = backup
    else:
        snap = _copy_db(db)

    freeze_sha, freeze_lines = _freeze()
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "measured_at_utc": _now(),
        "commit_sha": _git("rev-parse", "HEAD"),
        "commit_sha_short": _git("rev-parse", "--short", "HEAD"),
        "branch": _git("rev-parse", "--abbrev-ref", "HEAD"),
        "worktree_dirty": bool(_git("status", "--porcelain")),
        "db_backup_path": str(snap.resolve().relative_to(REPO)).replace("\\", "/"),
        "db_backup_sha256": _sha256(snap),
        "db_backup_bytes": snap.stat().st_size,
        "db_source_path": str(db.resolve().relative_to(REPO)).replace("\\", "/"),
        "config_version": _config_version(),
        "python_version": sys.version.split()[0],
        "python_executable": sys.executable,
        "dependencies": {
            "requirements_files": {
                str(p.relative_to(REPO)).replace("\\", "/"): _sha256(p)
                for p in sorted((REPO / "backend").glob("requirements*.txt"))},
            "installed_freeze_sha256": freeze_sha,
            "installed_package_count": len(freeze_lines),
            "installed_freeze_note": "pip freeze 的包名+版本清单的 sha256（不含路径/密钥）",
        },
        "metric_definitions": {**{k: {"kind": "sql", "definition": v}
                                  for k, v in SQL_METRICS.items()},
                               **{k: {"kind": "code_or_sql", "definition": v}
                                  for k, v in CODE_METRICS.items()}},
        "metrics": _metrics(snap),
        "historical_metrics": _historical(historical),
        "evidence_files": _evidence(evidence),
        "test_results": {},
        "recompute": {
            "principle": ("所有当前指标都从 db_backup_path 这一份副本、由本脚本在同一时刻算出；"
                          "历史阶段指标单独放在 historical_metrics，不与本轮混用"),
            "command": ("python scripts/make_release_manifest.py --verify "
                        "docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json"),
            "no_copy_command": ("python scripts/make_release_manifest.py --no-copy "
                                "--backup <db_backup_path> --out /tmp/recomputed.json"),
        },
    }
    if test_logs:
        manifest["test_results"] = {
            "runs": [_parse_test_log(p) for p in test_logs if p.exists()],
            "note": ("每一条都是同一提交上完整 `pytest -q backend/tests` 的输出摘要；"
                     "文件名带依赖状态（有/无 pypdf），用于证明 PDF 矩阵与装机环境无关"),
        }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def verify(path: Path) -> int:
    """第三方复算：用同一脚本、同一副本重算 metrics 并逐键比对。"""
    doc = json.loads(path.read_text(encoding="utf-8"))
    snap = REPO / doc["db_backup_path"]
    if not snap.exists():
        print("[FAIL] 副本不存在：%s" % snap)
        return 2
    if _sha256(snap) != doc["db_backup_sha256"]:
        print("[FAIL] 副本 sha256 与清单不符（副本已被替换）")
        return 2
    now = _metrics(snap)
    bad = []
    for key, expected in doc["metrics"].items():
        got = now.get(key)
        if key in ("distinct_primary_domain_values", "sqlite_quick_check", "alembic_version"):
            ok = got == expected
        elif isinstance(expected, float):
            ok = got is not None and abs(float(got) - expected) < 1e-9
        else:
            ok = got == expected
        if not ok:
            bad.append({"metric": key, "manifest": expected, "recomputed": got})
    print("[verify] 副本 %s（sha256 校验通过）" % snap.name)
    print("[verify] 复算 %d 个指标，不一致 %d 个" % (len(doc["metrics"]), len(bad)))
    if bad:
        for b in bad[:20]:
            print("   MISMATCH %-42s manifest=%s recomputed=%s"
                  % (b["metric"], b["manifest"], b["recomputed"]))
        return 1
    print("[verify] 全部一致：第三方可从 manifest + 副本复算出每个数字")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="生成/校验 v0.6.2 发布快照清单（CLAIM-01）")
    ap.add_argument("--db", default=str(REPO / "data" / "runtime" / "v062_deploy.db"))
    ap.add_argument("--out", default=str(REPO / "docs" / "v0.6.2"
                                        / "11_RELEASE_SNAPSHOT_MANIFEST.json"))
    ap.add_argument("--backup", default=None, help="使用已有副本（不新建）")
    ap.add_argument("--no-copy", action="store_true", help="不新建副本（配合 --backup）")
    ap.add_argument("--test-log", action="append", default=[],
                    help="pytest 输出文件（可多次；文件名建议带依赖状态）")
    ap.add_argument("--evidence", action="append", default=None,
                    help="证据文件（可多次；默认用内置清单）")
    ap.add_argument("--verify", metavar="MANIFEST", default=None,
                    help="复算校验已生成的清单")
    args = ap.parse_args(argv)

    if args.verify:
        return verify(Path(args.verify))

    evidence = ([Path(p) for p in args.evidence] if args.evidence
                else [REPO / p for p in DEFAULT_EVIDENCE])
    doc = build(db=Path(args.db), out=Path(args.out),
                test_logs=[Path(p) for p in args.test_log],
                evidence=evidence, no_copy=args.no_copy,
                backup=Path(args.backup) if args.backup else None)
    m = doc["metrics"]
    print("[manifest] %s" % args.out)
    print("  commit      : %s（%s，dirty=%s）"
          % (doc["commit_sha_short"], doc["branch"], doc["worktree_dirty"]))
    print("  db 副本     : %s" % doc["db_backup_path"])
    print("  db sha256   : %s" % doc["db_backup_sha256"][:16])
    print("  依赖指纹    : %s（%d 个包）"
          % (doc["dependencies"]["installed_freeze_sha256"][:16],
             doc["dependencies"]["installed_package_count"]))
    for k in ("registry_sources", "organizations", "source_groups", "registry_sources_enabled",
              "primary_only_organization_count", "inflation_ratio",
              "articles_host_form_primary_domain", "distinct_primary_domain",
              "alembic_version", "sqlite_quick_check"):
        print("  %-38s %s" % (k, m.get(k)))
    if doc["test_results"]:
        for r in doc["test_results"]["runs"]:
            print("  tests %-40s passed=%s failed=%s skipped=%s"
                  % (Path(r["log"]).name, r["passed"], r["failed"], r["skipped"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
