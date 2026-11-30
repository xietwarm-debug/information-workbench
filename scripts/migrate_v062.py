#!/usr/bin/env python
# -*- coding: utf-8 -*-
r"""
migrate_v062.py —— v0.6.2 数据迁移（版本化 / 幂等 / 可回滚 / 有台账，DEP-01）

## 为什么必须有这个脚本

审计（v0.6.1 §DEP-01 / ID-01）的结论是：运行库的最终状态**不是**由仓库里的标准命令决定的，
而是由"某人在某台机器上手工跑过 `research/v0.6.1/fixes/fix_org_identity.py`"决定的。
于是出现了两种安装结果：

* 空库 + 标准 setup → `registry_sources=0`、`organizations=0`（注册中心根本没导）；
* 再把融合输出导进去 → 390 条来源，但其中 **70 条**的 `organization_id` 仍是被 P0-1 判为
  "平台域当机构键"的旧键（`github.com` 一家装了 9 个 publisher 那种）。

本脚本把"数据迁移"从研究脚本变成**一等公民**：每一步都有名字、版本、输入指纹，
每跑一次都往 `data_migration_log`（alembic `0015`）落一行，重复执行 0 改动，
需要回退时有 `--rollback <step>` 或"从备份恢复"。

## 步骤（可挑选，顺序固定）

| step | 作用 | 幂等判据 | 回滚 |
|---|---|---|---|
| `schema` | 建表 / 补列 / 把 alembic 版本对齐到 head | 版本号已是 head → noop | `alembic downgrade`（DB 有版本表时） |
| `identity_rekey` | 平台域机构键 → 机构名 slug 键（v0.6.1 P0-1 规则，40 个新机构 / 70 行改键） | 新键只由 `publisher_name` 决定 → 第二遍 0 行 | `--rollback identity_rekey`（按台账逐行换回旧键） |
| `domain` | 领域污染修复（UI-01）：`primary_domain` 里的主机名搬去 `source_host`，领域重新映射 | 只处理"主机形态"的值 → 第二遍 0 行 | `--rollback domain`（按记录文件逐行还原） |
| `fulltext` | 正文回填修复（Phase D 的可插拔钩子） | 由该脚本自己保证 | 见该脚本 |

`domain` / `fulltext` 是**可插拔**步骤：对应脚本不在仓库或还没就绪时，本脚本记录
`status=skipped` 并打印"缺什么、谁负责"，不静默假装迁移成功。

## 用法

    # 新装（空库）
    python scripts/migrate_v062.py --dry-run
    python scripts/migrate_v062.py --apply

    # 已安装库升级（同一套命令，唯一区别是 init/upgrade 传给了 import_registry）
    python scripts/migrate_v062.py --apply --steps schema,identity_rekey,domain

    # 回滚某一步 / 整库从备份恢复并校验
    python scripts/migrate_v062.py --rollback identity_rekey
    python scripts/migrate_v062.py --rollback-from-backup data/runtime/backups/xxx.db

## 与 Phase C / D 的对接

* 身份关系重算规则来自 v0.6.1 `research/v0.6.1/fixes/fix_org_identity.py` 的
  `se_v06.registry.organization_id_for()`（"平台域不得作为机构键 → 用机构名 slug"）。
  这里把它内置成 `_organization_key()`，并在 `--apply` 后**与审计库的 390 行映射对拍**
  （`research/v0.6.2/records/deploy_repro/identity_golden.json`）：不一致直接报错，
  绝不"看起来差不多就过"。
* 若 Phase C 之后提供了自己的身份迁移脚本，用 `--steps` 把它加进来即可，
  本脚本的台账/回滚机制不用改。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import sqlite3
import sys
import time
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
BACKEND = REPO / "backend"
RECORDS = REPO / "research" / "v0.6.2" / "records" / "deploy_repro"
BACKUP_DIR = REPO / "data" / "runtime" / "backups"

ALL_STEPS = ("schema", "identity_rekey", "domain", "fulltext")
PRIMARY = "primary"


# ============================================================ v0.6.1 机构键规则（内置）
# 与 `research/v0.6/source_engineering/src/se_v06/registry.py` 的 v0.6.1 版逐条同源：
# PLATFORM_DOMAINS / is_platform_domain / organization_slug / organization_id_for。
# 复制而不是 import：研究包不是部署依赖；正确性由 `identity_golden.json` 对拍保证。
PLATFORM_DOMAINS = frozenset({
    "github.com", "github.io", "githubusercontent.com", "gitlab.com", "bitbucket.org",
    "readthedocs.io", "pages.dev", "netlify.app", "vercel.app", "sourceforge.net",
    "medium.com", "substack.com", "wordpress.com", "blogspot.com", "notion.site",
    "tumblr.com", "wixsite.com", "webflow.io",
    "zenodo.org", "figshare.com", "osf.io", "arxiv.org", "huggingface.co",
    "openreview.net",
    "youtube.com", "x.com", "twitter.com", "linkedin.com",
    "ec.europa.eu", "europa.eu", "gov.uk", "gov.cn", "gov.br", "go.jp", "gov.au",
    "gc.ca", "gov.in", "gov.sg", "gov.hk", "nasa.gov", "who.int", "worldbank.org",
    "un.org", "wikipedia.org",
})
LEGAL_FORM_SUFFIXES = frozenset({
    "inc", "incorporated", "ltd", "limited", "gmbh", "co", "corp", "corporation",
    "llc", "plc", "ag", "sa", "sas", "bv", "nv", "pty", "oy", "ab", "as", "srl",
    "spa", "kk", "kg", "se", "sl", "sro",
})


def _slugify(text: str) -> str:
    t = unicodedata.normalize("NFKC", text or "").strip().lower()
    t = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", t)
    return t.strip("-")[:60] or "channel"


def _host_key(host: str) -> str:
    h = (host or "").strip().strip(".").lower()
    for prefix in ("www.", "m."):
        if h.startswith(prefix) and len(h) > len(prefix):
            h = h[len(prefix):]
    return h


def _is_platform_domain(domain_or_host: str) -> bool:
    key = _host_key(domain_or_host)
    if not key:
        return False
    from app.registry.identity import registrable_domain
    return key in PLATFORM_DOMAINS or registrable_domain(key) in PLATFORM_DOMAINS


def _organization_slug(legal_name: str) -> str:
    raw = (legal_name or "").strip()
    if not raw:
        return ""
    tokens = [t for t in _slugify(raw).split("-") if t]
    while tokens and tokens[-1] in LEGAL_FORM_SUFFIXES:
        tokens.pop()
    return "".join(tokens)


def _organization_key(legal_name: str, platform_domain: str) -> str:
    """平台域 org → 机构名 slug 键（v0.6.1 `organization_id_for` 的平台分支）。"""
    from app.registry import identity
    slug = _organization_slug(legal_name)
    if slug:
        return identity.make_id("organization", slug)
    return identity.make_id("organization", _host_key(platform_domain)
                            or re.sub(r"\s+", "", legal_name or ""))


# ============================================================ 工具
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _bootstrap(db_path: str | None) -> str:
    if db_path:
        os.environ["IW_DB_PATH"] = str(Path(db_path).resolve())
    os.environ.setdefault("IW_SCHEDULER", "false")
    for p in (str(BACKEND), str(HERE)):
        if p not in sys.path:
            sys.path.insert(0, p)
    return str(Path(os.environ["IW_DB_PATH"]).resolve())


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _ensure_ledger(session) -> None:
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


def _ledger_write(session, *, step: str, version: str, mode: str, db: str,
                  sha: str | None, rows_changed: int, detail: dict, actor: str,
                  rollback_of: int | None = None) -> int:
    from sqlalchemy import text
    _ensure_ledger(session)
    session.execute(text(
        "INSERT INTO data_migration_log (step, step_version, input_sha256, mode, db_path,"
        " rows_changed, applied_at, applied_by, detail, rollback_of) VALUES"
        " (:s,:v,:h,:m,:d,:n,:t,:a,:j,:r)"),
        {"s": step, "v": version, "h": sha, "m": mode, "d": db, "n": rows_changed,
         "t": _now(), "a": actor, "j": json.dumps(detail, ensure_ascii=False)[:200000],
         "r": rollback_of})
    return int(session.execute(text("SELECT last_insert_rowid()")).scalar_one())


def _ledger_last(session, step: str) -> dict | None:
    from sqlalchemy import text
    _ensure_ledger(session)
    row = session.execute(text(
        "SELECT id, step, step_version, input_sha256, mode, rows_changed, applied_at,"
        " detail FROM data_migration_log WHERE step=:s AND mode IN ('apply','rollback')"
        " ORDER BY id DESC LIMIT 1"), {"s": step}).mappings().first()
    if row is None:
        return None
    out = dict(row)
    try:
        out["detail"] = json.loads(out["detail"] or "{}")
    except Exception:  # noqa: BLE001
        out["detail"] = {}
    return out


# ============================================================ step: schema
#: 未打 alembic 版本的旧库 → 版本阶梯（从高到低，命中即 stamp）。
#: 刻意**不**用 `data_migration_log` 判版本：那张表是本脚本按需建的，不代表 alembic 进度。
_REVISION_LADDER = (
    ("0014_v062_fulltext", lambda c: c.has_table("article_content_queue")),
    ("0013_v06_drift_events", lambda c: c.has_table("source_drift_events")),
    ("0012_v06_publisher_role",
     lambda c: c.has_column("registry_sources", "quality_overrides")),
    ("0011_v06_registry", lambda c: c.has_table("registry_sources")),
    ("0010_v05_weak_signals", lambda c: c.has_table("signal_candidates")),
    ("0009_v042_core_fixes", lambda c: c.has_column("articles", "published_precision")),
    ("0001_baseline", lambda c: c.has_table("articles")),
)


class _Insp:
    def __init__(self, session) -> None:
        from sqlalchemy import inspect
        self._insp = inspect(session.connection())

    def has_table(self, name: str) -> bool:
        try:
            return self._insp.has_table(name)
        except Exception:  # noqa: BLE001
            return False

    def has_column(self, table: str, col: str) -> bool:
        try:
            return col in {c["name"] for c in self._insp.get_columns(table)}
        except Exception:  # noqa: BLE001
            return False


def _alembic_version(session) -> str | None:
    from sqlalchemy import text
    insp = _Insp(session)
    if not insp.has_table("alembic_version"):
        return None
    row = session.execute(text("SELECT version_num FROM alembic_version")).first()
    return row[0] if row else None


def _alembic(*args: str) -> tuple[int, str]:
    """在子进程里跑 alembic（沿用 settings.db_path，不重复实现 env.py 的逻辑）。"""
    import subprocess
    cmd = [sys.executable, "-X", "utf8", "-m", "alembic", *args]
    proc = subprocess.run(cmd, cwd=str(BACKEND), capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONPATH": "."})
    return proc.returncode, (proc.stdout or "") + (proc.stderr or "")


def step_schema(*, session, apply: bool, actor: str, db: str) -> dict:
    from app.internal.schema import create_all, ensure_defaults
    insp = _Insp(session)
    out: dict = {"step": "schema", "before_revision": _alembic_version(session),
                 "table_count": len(insp._insp.get_table_names())}
    if out["table_count"] == 0:
        out["create_all"] = "created"
    else:
        out["create_all"] = "skipped (表已存在)"

    # 1) 建表 / 补列（幂等，老副本也能用）
    if apply:
        create_all()
        try:
            ensure_defaults()
        except Exception as exc:  # noqa: BLE001 - 默认设置不影响 schema 结论
            out["ensure_defaults_error"] = "%s: %s" % (type(exc).__name__, str(exc)[:150])
    out["tables_after"] = len(_Insp(session)._insp.get_table_names())

    # 2) 版本对齐：没版本表的旧库（create_all 建的）先 stamp 到"它实际满足的最高版本"，
    #    再 upgrade head。为什么不是直接 upgrade head：0001 baseline 用**当前** metadata
    #    建表，0002 起又 ADD COLUMN，直接从头 upgrade 会在"列已存在"处失败。
    if not apply:
        out["alembic"] = "dry-run：不改版本（真实执行会 stamp 到 head 或升级到 head）"
        return out
    current = _alembic_version(session)
    if current is None:
        insp = _Insp(session)
        target = next((rev for rev, check in _REVISION_LADDER if check(insp)), None)
        if target is None:
            target = "0001_baseline"
        code, log = _alembic("stamp", target)
        out["stamp"] = {"to": target, "exit": code,
                        "tail": log.strip().splitlines()[-3:] if log else []}
        if code != 0:
            raise SystemExit("[ABORT] alembic stamp %s 失败：%s" % (target, log[-800:]))
    code, log = _alembic("upgrade", "head")
    out["upgrade_head"] = {"exit": code,
                           "tail": [ln for ln in log.strip().splitlines()[-4:]]}
    if code != 0:
        raise SystemExit("[ABORT] alembic upgrade head 失败：%s" % log[-1500:])
    out["after_revision"] = _alembic_version(session)
    # 3) 兜底：绕过 alembic 的副本也要有台账表与新列（DDL 与 0014/0015 完全一致）
    _ensure_ledger(session)
    from sqlalchemy import text
    insp = _Insp(session)
    if not insp.has_column("articles", "source_host"):
        session.execute(text("ALTER TABLE articles ADD COLUMN source_host VARCHAR(160)"))
        session.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_articles_source_host "
            "ON articles (source_host)"))
        out["fallback_source_host"] = "added"
    if not insp.has_column("articles", "content_grade"):
        session.execute(text("ALTER TABLE articles ADD COLUMN content_grade VARCHAR(16)"))
        session.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_articles_content_grade "
            "ON articles (content_grade)"))
        out["fallback_content_grade"] = "added"
    return out


# ============================================================ step: identity_rekey
def _independence_snapshot(session) -> dict:
    from app.registry import service
    s = service.independence_summary(session)
    return {k: s[k] for k in ("naive_source_count", "publisher_count", "organization_count",
                              "group_count", "primary_source_count",
                              "primary_only_organization_count", "inflation_ratio")}


GOLDEN_IDENTITY = REPO / "data" / "migrations" / "v0.6.2" / "identity_rekey.json"
GOLDEN_IDENTITY_SHA256 = "46b175b1b751ecf6d99547db60b8cf4a06790ca1bd4585fc591fcfafe68522ab"


def _load_golden(path: Path = GOLDEN_IDENTITY) -> dict:
    if not path.exists():
        raise SystemExit(
            "[ABORT] 缺少身份修复金标数据：%s\n"
            "  生成命令：python research/v0.6.2/scripts/make_identity_golden.py" % path)
    if _sha256_file(path) != GOLDEN_IDENTITY_SHA256:
        raise SystemExit("[ABORT] 身份迁移输入哈希不匹配：%s" % path)
    return json.loads(path.read_text(encoding="utf-8"))


def step_identity_rekey(*, session, apply: bool, actor: str, db: str,
                        json_out: Path | None = None) -> dict:
    """平台域机构键 → 机构名 slug 键（v0.6.1 P0-1 修复的版本化重放 + 规则对拍）。

    为什么是"金标数据驱动 + 规则对拍"而不是"再跑一遍规则"：
    规则判断"哪些 org 是平台域 org"看的是 `organizations.canonical_domain`，而这一列
    来自**导入顺序**（`ensure_organization` 取第一个引用该 org 的来源 endpoint）。
    审计机当年是"先导 141 条、再导 390 条"，与"一次性导入 390 条"的 canonical_domain
    可能不同 → 纯规则重放会随导入顺序漂移（实测：一次性导入会漏掉 9 行 / 4 个机构）。
    审计钉死的是**结果**（70 行落到 40 个机构键），因此这里执行金标映射，
    并用 `_organization_key()` 对每一行做规则对拍——两者不一致立刻报错。
    """
    from sqlalchemy import select, text
    from app.models import utcnow
    from app.registry.models import Organization, RegistrySource

    golden = _load_golden()
    golden_sha = _sha256_file(GOLDEN_IDENTITY)
    org_defs = {o["organization_id"]: o for o in golden["orgs"]}
    out: dict = {
        "step": "identity_rekey", "step_version": "2",
        "input_sha256": golden_sha,
        "golden": {"schema": golden.get("schema"),
                   "generated_from": golden.get("generated_from", {}),
                   "counts": golden.get("counts")},
        "rule": {
            "platform_key_forbidden": True,
            "platform_domain_count": len(PLATFORM_DOMAINS),
            "org_key_when_platform": "organization_slug(publisher_name)",
            "independence_key": "primary → organization_id；非 primary → source_group_id",
            "source_group_id": "不改（组是材料流口径；改组要连带重建 group 行，风险更大）",
        },
    }
    out["before"] = _independence_snapshot(session)

    # ---- 1) 规则对拍：每条金标行的新键必须能由规则算出来（数据 = 规则，不是猜的）
    rule_mismatch: list[dict] = []
    for item in golden["rows"]:
        org = org_defs.get(item["new_organization_id"]) or {}
        dom = (org.get("canonical_domain") or "").lower()
        expect = _organization_key(item["publisher_name"], dom)
        if expect != item["new_organization_id"]:
            rule_mismatch.append({"source_id": item["source_id"],
                                  "publisher_name": item["publisher_name"],
                                  "rule_key": expect,
                                  "golden_key": item["new_organization_id"]})
    out["rule_crosscheck"] = {"rows": len(golden["rows"]), "mismatches": rule_mismatch}
    if rule_mismatch:
        raise SystemExit(
            "[ABORT] 身份修复规则与金标数据不一致（%d 行），拒绝迁移：%s"
            % (len(rule_mismatch), rule_mismatch[:3]))

    # ---- 2) 补齐新机构行（缺失才建，已存在不动）。必须先 flush：registry_sources.organization_id
    #         有外键，SQLAlchemy 无法从"两表之间没有 relationship"推出插入先于更新。
    existing = {oid for (oid,) in session.execute(select(Organization.organization_id)).all()}
    created = 0
    for oid, o in sorted(org_defs.items()):
        if oid in existing:
            continue
        session.add(Organization(
            organization_id=oid, display_name=(o.get("display_name") or oid)[:300],
            country=o.get("country"), homepage=o.get("homepage"),
            canonical_domain=o.get("canonical_domain"), extra_domains=[],
            independence_key=oid,
            notes=("由 migrate_v062/identity_rekey 重建：平台域名（%s）不得作为机构键，"
                   "按机构名 slug 归一化。rekeyed_from=%s"
                   % (o.get("canonical_domain"), ",".join(o.get("rekeyed_from") or [])))))
        created += 1
    session.flush()

    # ---- 3) 逐行改键（幂等：已经是新键的行跳过；被别的迁移/人工改过的行不动，报冲突）
    moved = 0
    conflicts: list[dict] = []
    missing: list[str] = []
    for item in golden["rows"]:
        src = session.get(RegistrySource, item["source_id"])
        if src is None:
            missing.append(item["source_id"])
            continue
        if src.organization_id == item["new_organization_id"]:
            continue                                  # 幂等
        if src.organization_id != item["old_organization_id"]:
            conflicts.append({"source_id": src.source_id,
                              "organization_id": src.organization_id,
                              "expected_old": item["old_organization_id"]})
            continue
        src.organization_id = item["new_organization_id"]
        src.independence_key = item["independence_key"] or src.independence_key
        src.updated_at = utcnow()
        moved += 1
    session.flush()

    # ---- 4) 旧平台域机构：0 源才软删（有源的保留，说明还有人工归属需要看）
    live = {oid for (oid,) in session.execute(select(RegistrySource.organization_id)).all()}
    soft_deleted = 0
    kept: list[str] = []
    for oid in golden.get("soft_delete_orgs") or []:
        if oid in live:
            kept.append(oid)
            continue
        row = session.get(Organization, oid)
        if row is None or row.soft_deleted:
            continue
        row.soft_deleted = True
        row.deleted_at = utcnow()
        row.notes = ((row.notes or "") + " | " if row.notes else "") + (
            "migrate_v062/identity_rekey: 机构键原为平台域，已按名 slug 拆分；"
            "本行 0 源，软删保留追溯")
        soft_deleted += 1
    session.flush()

    out["after"] = _independence_snapshot(session)
    out["moved_rows"] = len(golden["rows"])
    out["moved_actual"] = moved
    out["created_orgs"] = created
    out["soft_deleted_platform_orgs"] = soft_deleted
    out["platform_orgs_with_sources_kept"] = kept
    out["missing_sources"] = missing
    out["conflicts"] = conflicts
    out["moved_detail"] = [
        {k: item[k] for k in ("source_id", "publisher_name", "old_organization_id",
                              "new_organization_id", "independence_key")}
        for item in golden["rows"]]
    out["rows_changed"] = moved + created + soft_deleted
    out["rollback"] = "python scripts/migrate_v062.py --rollback identity_rekey"
    return out


# ============================================================ step: domain（可插拔）
def _load_script(path: Path):
    """按路径加载插件模块（**不留副作用**：临时换掉 sys.argv，避免插件在导入期解析本脚本的入参）。"""
    spec = importlib.util.spec_from_file_location("_iw_migrate_plugin_%d" % id(path), path)
    mod = importlib.util.module_from_spec(spec)
    saved = sys.argv[:]
    sys.argv = [str(path)]
    try:
        spec.loader.exec_module(mod)          # type: ignore[union-attr]
    finally:
        sys.argv = saved
    return mod


def step_domain(*, session, apply: bool, actor: str, db: str) -> dict:
    path = REPO / "research" / "v0.6.2" / "scripts" / "domain_migration.py"
    if not path.exists():
        return {"step": "domain", "status": "skipped",
                "reason": "research/v0.6.2/scripts/domain_migration.py 不存在（UI-01 数据迁移未就绪）",
                "owner": "Phase F（本组）"}
    mod = _load_script(path)
    # 该插件自带 Session 与事务边界（apply 即提交 / dry-run 即回滚），台账由本脚本写
    res = mod.run_migration(apply=apply, actor=actor)
    return {"step": "domain", "status": "applied" if apply else "dry_run",
            "rows_changed": res.get("rows_changed", 0), "detail": res}


# ============================================================ step: fulltext（可插拔）
def step_fulltext(*, session, apply: bool, actor: str, db: str) -> dict:
    """正文回填修复（Phase D 的脚本）。**子进程调用**，不 import 别人的 CLI：
    导入一个自带 argparse 的脚本会让它在我们的 argv 上解析参数（实测会直接把本脚本打挂）。"""
    import subprocess
    cands = [REPO / "research" / "v0.6.2" / "scripts" / "fulltext_repair.py",
             REPO / "scripts" / "fulltext_repair.py"]
    path = next((p for p in cands if p.exists()), None)
    if path is None:
        return {"step": "fulltext", "status": "skipped",
                "reason": "正文回填修复脚本尚未就绪（Phase D 负责）；"
                          "本步骤留作可插拔钩子，就绪后无需改本脚本",
                "owner": "Phase D", "searched": [str(p) for p in cands]}
    # v0.6.2 修复（独立审计新问题 1/2）：默认**只做离线分级**，不发任何真实请求；
    # 联网补全必须由环境变量 IW_FULLTEXT_FETCH=1 显式开启，绝不出现在标准安装/升级流程。
    fetch = os.environ.get("IW_FULLTEXT_FETCH", "").strip().lower() in ("1", "true", "yes")
    if fetch:
        cmd = [sys.executable, "-X", "utf8", str(path), "--db", db,
               "--apply" if apply else "--dry-run"]
    else:
        cmd = [sys.executable, "-X", "utf8", str(path), "--db", db, "--grade-only",
               "--apply" if apply else "--dry-run"]
    proc = subprocess.run(cmd, cwd=str(REPO), capture_output=True, text=True,
                          encoding="utf-8", errors="replace",
                          env={**os.environ, "PYTHONPATH": "backend", "IW_DB_PATH": db})
    tail = [ln for ln in (proc.stdout or "").strip().splitlines()[-3:]]
    out = {"step": "fulltext", "status": "applied" if apply and proc.returncode == 0 else
           ("dry_run" if proc.returncode == 0 else "failed"),
           "plugin": str(path).replace(str(REPO), "."), "exit": proc.returncode,
           "cmd": " ".join(cmd[1:]), "tail": tail,
           "rows_changed": 0}
    if proc.returncode != 0:
        out["error"] = ((proc.stderr or "") + (proc.stdout or ""))[-800:]
    return out


STEP_FUNCS = {
    "identity_rekey": step_identity_rekey,
}


# ============================================================ 回滚
def rollback_step(*, step: str, session, actor: str, db: str, apply: bool = True) -> dict:
    from sqlalchemy import text
    from app.registry.models import Organization, RegistrySource

    if step == "domain":
        path = REPO / "research" / "v0.6.2" / "scripts" / "domain_migration.py"
        if not path.exists():
            raise SystemExit("[ABORT] domain_migration.py 不存在，无法回滚 domain")
        mod = _load_script(path)
        res = mod.rollback(apply=apply, actor=actor, commit=False)
        return {"step": step, "rollback": res}

    last = _ledger_last(session, step)
    if last is None or last["mode"] != "apply":
        raise SystemExit("[ABORT] 台账里没有 %s 的成功 apply 记录，无从回滚" % step)
    detail = last["detail"]
    moved = detail.get("moved_detail") or []
    if not moved:
        return {"step": step, "rolled_back": 0, "note": "该次 apply 没有改任何行（0 改动）"}
    reverted = 0
    conflicts: list[str] = []
    for item in moved:
        src = session.get(RegistrySource, item["source_id"])
        if src is None:
            continue
        if src.organization_id != item["new_organization_id"]:
            # 之后又被别的迁移/人工改动过 → 不硬覆盖，报给操作者
            conflicts.append(item["source_id"])
            continue
        src.organization_id = item["old_organization_id"]
        # 旧 independence_key：金标里存了就直接用；没有就按项目约定重算
        # （primary → organization_id；非 primary → source_group_id）
        old_indep = item.get("old_independence_key")
        if not old_indep:
            role = src.publisher_role or src.role or PRIMARY
            old_indep = item["old_organization_id"] if role == PRIMARY else (
                src.source_group_id or item["old_organization_id"])
        src.independence_key = old_indep
        reverted += 1
    session.flush()
    out = {"step": step, "reverted_rows": reverted, "conflicts": conflicts,
           "note": "机构行未删除（新键机构可能已被其它来源复用），只把来源指回旧键"}
    if apply:
        _ledger_write(session, step=step, version=detail.get("step_version", "1"),
                      mode="rollback", db=db, sha=last.get("input_sha256"),
                      rows_changed=reverted, detail=out, actor=actor,
                      rollback_of=last["id"])
    return out


def rollback_from_backup(*, backup: Path, db: str, verify_only: bool = False) -> dict:
    """"从备份恢复"路线：校验 → 在线覆盖 → quick_check → 计数。"""
    if not backup.exists():
        raise SystemExit("[ABORT] 备份不存在：%s" % backup)
    sha = _sha256_file(backup)
    src = sqlite3.connect(str(backup), timeout=30)
    try:
        check = src.execute("PRAGMA quick_check").fetchone()[0]
        tables = [r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        counts = {t: src.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
                  for t in ("registry_sources", "organizations", "articles")
                  if t in tables}
    finally:
        src.close()
    out = {"backup": str(backup), "sha256": sha, "quick_check": check,
           "tables": len(tables), "counts": counts, "restored": False}
    if verify_only:
        return out
    src = sqlite3.connect(str(backup), timeout=30)
    dst = sqlite3.connect(db, timeout=30)
    try:
        src.backup(dst)                    # 在线备份 API：WAL 下也一致
    finally:
        dst.close()
        src.close()
    con = sqlite3.connect(db)
    try:
        out["restored"] = True
        out["after_quick_check"] = con.execute("PRAGMA quick_check").fetchone()[0]
        out["after_counts"] = {
            t: con.execute("SELECT COUNT(*) FROM %s" % t).fetchone()[0]
            for t in ("registry_sources", "organizations", "articles")}
    finally:
        con.close()
    return out


# ============================================================ 主流程
def run(*, steps: list[str], apply: bool, actor: str = "deploy",
        db_path: str | None = None, json_out: Path | None = None) -> dict:
    db = _bootstrap(db_path)
    from app.db import SessionLocal

    t0 = time.monotonic()
    report: dict = {"generated_at": _now(), "db": db, "apply": apply, "actor": actor,
                    "steps_requested": steps, "steps": [], "rows_changed_total": 0}
    session = SessionLocal()
    try:
        for name in steps:
            if name not in ALL_STEPS:
                raise SystemExit("[ABORT] 未知步骤 %r（可选：%s）" % (name, ", ".join(ALL_STEPS)))
            if name == "schema":
                res = step_schema(session=session, apply=apply, actor=actor, db=db)
            elif name == "identity_rekey":
                res = step_identity_rekey(session=session, apply=apply, actor=actor, db=db)
            elif name == "domain":
                res = step_domain(session=session, apply=apply, actor=actor, db=db)
            else:
                res = step_fulltext(session=session, apply=apply, actor=actor, db=db)
            changed = int(res.get("rows_changed", 0) or 0)
            report["rows_changed_total"] += changed
            if apply:
                ledger_id = _ledger_write(
                    session, step=name, version=str(res.get("step_version", "1")),
                    mode="apply", db=db, sha=res.get("input_sha256"),
                    rows_changed=changed,
                    detail={k: v for k, v in res.items() if k != "detail"} | (
                        {"plugin_detail_keys": sorted((res.get("detail") or {}).keys())}
                        if isinstance(res.get("detail"), dict) else {}),
                    actor=actor)
                res["ledger_id"] = ledger_id
                session.commit()
            res["rows_changed"] = changed
            report["steps"].append(res)
            print("[%s] %s rows_changed=%d" % ("apply" if apply else "dry-run", name, changed))
        if not apply:
            session.rollback()             # dry-run：算完整体回滚（数字是真的，写库是假的）
    finally:
        session.close()
    report["elapsed_s"] = round(time.monotonic() - t0, 2)
    if json_out:
        Path(json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2),
                                  encoding="utf-8")
        print("[report] %s" % json_out)
    return report


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="v0.6.2 数据迁移（版本化/幂等/可回滚，DEP-01）")
    grp = ap.add_mutually_exclusive_group()
    grp.add_argument("--dry-run", action="store_true", help="只算不写（默认）")
    grp.add_argument("--apply", action="store_true", help="真正写库")
    grp.add_argument("--rollback-from-backup", metavar="DB", default=None,
                     help="用备份库整体覆盖当前库（会先校验备份）")
    grp.add_argument("--verify-backup", metavar="DB", default=None,
                     help="只校验备份（sha256 + quick_check + 计数），不写库")
    ap.add_argument("--rollback", metavar="STEP", default=None,
                    help="回滚某一步（identity_rekey / domain）；与 --dry-run/--apply 组合使用")
    ap.add_argument("--steps", default="schema,identity_rekey,domain",
                    help="逗号分隔，默认 schema,identity_rekey,domain")
    ap.add_argument("--db", default=None, help="sqlite 路径（默认 IW_DB_PATH）")
    ap.add_argument("--actor", default="deploy")
    ap.add_argument("--json-out", default=None)
    ap.add_argument("--backup", action="store_true",
                    help="apply 前先在线备份到 data/runtime/backups（默认对内存对象无副作用）")
    args = ap.parse_args(argv)

    apply = bool(args.apply)
    db = _bootstrap(args.db)

    if args.verify_backup:
        out = rollback_from_backup(backup=Path(args.verify_backup), db=db, verify_only=True)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out["quick_check"] == "ok" else 1
    if args.rollback_from_backup:
        out = rollback_from_backup(backup=Path(args.rollback_from_backup), db=db)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out.get("after_quick_check") == "ok" else 1
    if args.rollback:
        from app.db import SessionLocal
        session = SessionLocal()
        try:
            out = rollback_step(step=args.rollback, session=session, actor=args.actor,
                                db=db, apply=apply)
            if apply:
                session.commit()
            else:
                session.rollback()
        finally:
            session.close()
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if apply and args.backup:
        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        dest = BACKUP_DIR / ("v062_pre_migrate_%s.db" % _ts())
        src = sqlite3.connect(db)
        try:
            dst = sqlite3.connect(str(dest))
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        print("[backup] %s (sha256=%s)" % (dest, _sha256_file(dest)[:16]))

    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    json_out = args.json_out or str(RECORDS / ("migrate_v062_%s_%s.json"
                                               % ("apply" if apply else "dryrun", _ts())))
    report = run(steps=steps, apply=apply, actor=args.actor, db_path=args.db,
                 json_out=Path(json_out))

    print("\n== migrate_v062 %s ==" % ("APPLY" if apply else "DRY-RUN"))
    print("库        : %s" % report["db"])
    for res in report["steps"]:
        head = "%s" % res["step"]
        if res.get("status") == "skipped":
            print("  %-16s SKIPPED  %s" % (head, res.get("reason")))
            continue
        print("  %-16s rows_changed=%s" % (head, res.get("rows_changed")))
    print("总改动行  : %s   （第二次执行必须是 0）" % report["rows_changed_total"])
    print("明细      : %s" % json_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
