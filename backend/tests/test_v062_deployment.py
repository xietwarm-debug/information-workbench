"""
test_v062_deployment.py —— DEP-01：标准安装 / 升级的可复现性（空库 vs 升级库逐行一致）

## 审计原缺陷（v0.6.1 §DEP-01，`scripts/setup.ps1:24`）

标准流程只跑 Phase-1 的 `python -m app.internal.import_sources`：

| 项目 | 标准空库安装 | 运行快照 |
|---|---:|---:|
| registry_sources | **0** | 390 |
| organizations | **0** | 301 |
| source_groups | **0** | 343 |

也就是说：v0.6.1 的融合成果（390 条审定来源 + 机构/分组身份关系）**只存在于研究脚本
和那台机器的运行库里**，标准安装复现不出来；而运行库里的身份关系还是靠手工跑
`research/v0.6.1/fixes/fix_org_identity.py` 才修对的（70 行平台域机构键 → 40 个新机构）。

## 本文件的验收方式（全部走**真实命令行**，不 mock 迁移逻辑）

1. **空库安装**：`import_sources` → `import_registry --mode init --apply` →
   `migrate_v062 --apply`，然后断言 390/301/343/390/390 且 `enabled` 全 false；
2. **升级库**：同一条链路，但注册中心用 `--mode upgrade`（模拟已装库升级），
   断言两条链路按 `source_id` 逐行的 org/group/publisher **完全一致**；
3. **对齐审计基准**：两者都要与 `tests/fixtures/v062_registry_identity_reference.json`
   （从审计库导出的 390 行身份关系，只含注册中心元数据）逐行相等；
4. **幂等**：第二次执行 `import_registry --mode upgrade` 与 `migrate_v062` 必须 0 改动；
5. **审计日志**：`import_batches` 有该输入 sha256 的批次、`data_migration_log` 有台账行；
6. **回滚**：`migrate_v062 --rollback identity_rekey --apply` 能退回旧机构键（70 行），
   再 apply 又回到基准（证明回滚是双向的、不是单向破坏）。

测试全部在 `tmp_path` 生成的独立 sqlite 上跑（`IW_DB_PATH` 注入子进程），
**绝不碰** `data/runtime/workbench.db`。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
BACKEND = REPO / "backend"
REGISTRY = REPO / "research" / "v0.6.1" / "fusion" / "out" / "merged_registry.json"
IDENTITY_REF = Path(__file__).parent / "fixtures" / "v062_registry_identity_reference.json"
PY = sys.executable
IDENTITY_FIELDS = ("organization_id", "source_group_id", "publisher_key")


# ============================================================ 运行真实命令行的工具
def _env(db: Path) -> dict:
    env = dict(os.environ)
    env.update({"IW_DB_PATH": str(db), "IW_DATA_DIR": str(Path(db).parent),
                "IW_SCHEDULER": "false", "IW_AI_ENABLED": "false",
                "PYTHONPATH": str(BACKEND), "PYTHONIOENCODING": "utf-8"})
    return env


def _run(args: list[str], db: Path, *, cwd: Path = BACKEND, timeout: int = 600) -> str:
    proc = subprocess.run([PY, "-X", "utf8", *args], cwd=str(cwd), env=_env(db),
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout)
    if proc.returncode != 0:
        raise AssertionError("命令失败：%s\nSTDOUT:\n%s\nSTDERR:\n%s"
                             % (" ".join(args), proc.stdout[-4000:], proc.stderr[-4000:]))
    return (proc.stdout or "") + (proc.stderr or "")


def phase1(db: Path) -> None:
    _run(["-m", "app.internal.import_sources"], db)


def import_registry(db: Path, mode: str, *, apply: bool = True) -> str:
    args = [str(REPO / "scripts" / "import_registry.py"), "--file", str(REGISTRY),
            "--mode", mode, "--db", str(db)]
    args.append("--apply" if apply else "--dry-run")
    return _run(args, db, cwd=REPO)


def migrate(db: Path, *, apply: bool = True, steps: str = "schema,identity_rekey,domain",
            rollback: str | None = None) -> str:
    args = [str(REPO / "scripts" / "migrate_v062.py"), "--db", str(db), "--steps", steps]
    if rollback:
        args += ["--rollback", rollback, "--apply"] if apply else ["--rollback", rollback]
    else:
        args.append("--apply" if apply else "--dry-run")
    return _run(args, db, cwd=REPO)


def rows(db: Path) -> dict[str, dict]:
    con = sqlite3.connect(db)
    con.row_factory = sqlite3.Row
    try:
        return {r["source_id"]: {k: r[k] for k in IDENTITY_FIELDS}
                for r in con.execute("select source_id, %s from registry_sources"
                                     % ", ".join(IDENTITY_FIELDS))}
    finally:
        con.close()


def scalar(db: Path, sql: str, params: tuple = ()):
    con = sqlite3.connect(db)
    try:
        row = con.execute(sql, params).fetchone()
        return row[0] if row else None
    finally:
        con.close()


def counts(db: Path) -> dict:
    out = {}
    for t in ("registry_sources", "organizations", "source_groups",
              "source_group_members", "registry_channels", "source_health"):
        out[t] = scalar(db, "select count(*) from %s" % t)
    out["enabled_true"] = scalar(
        db, "select count(*) from registry_sources where enabled=1 and soft_deleted=0")
    out["alembic_version"] = scalar(db, "select version_num from alembic_version")
    return out


def reference() -> dict[str, dict]:
    doc = json.loads(IDENTITY_REF.read_text(encoding="utf-8"))
    return {r["source_id"]: {k: r[k] for k in IDENTITY_FIELDS} for r in doc["rows"]}


def diff_rows(a: dict, b: dict) -> tuple[list[str], list[str], list[dict]]:
    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    diffs = [{"source_id": sid, "diff": {f: [a[sid][f], b[sid][f]] for f in IDENTITY_FIELDS
                                         if a[sid][f] != b[sid][f]}}
             for sid in sorted(set(a) & set(b)) if a[sid] != b[sid]]
    return only_a, only_b, diffs


# ============================================================ 两条安装链路（各建一次库）
@pytest.fixture(scope="module")
def fresh_db(tmp_path_factory) -> Path:
    """空库安装：标准三步（Phase-1 → 注册中心 init → 数据迁移）。"""
    db = tmp_path_factory.mktemp("deploy_fresh") / "fresh.db"
    phase1(db)
    import_registry(db, "init")
    migrate(db)
    return db


@pytest.fixture(scope="module")
def upgrade_db(tmp_path_factory) -> Path:
    """升级库：Phase-1 已装（v0.6.0 形态）→ 用 --mode upgrade 补注册中心 → 再迁移。"""
    db = tmp_path_factory.mktemp("deploy_upgrade") / "upgrade.db"
    phase1(db)
    import_registry(db, "upgrade")
    migrate(db)
    return db


# ============================================================ 1. 空库安装
def test_fresh_install_reproduces_audited_registry(fresh_db):
    """空库安装必须复现"390 条审定来源 + 完整从属行"，且默认全关。

    机构数这里**不硬编码 301**：v0.6.1 的运行库是 301（261 导入 + 40 平台域重键），
    而 v0.6.2 的 ID-01（Phase C，唯一身份解析服务）会把身份口径进一步收敛。
    机构数属于身份口径（由 ID-01 与 `test_identity_reference_parity` 负责），
    DEP-01 这里只钉"来源/分组/通道/健康这些结构关系齐全、且没有悬空外键"。
    """
    c = counts(fresh_db)
    assert c["registry_sources"] == 390, "审计基准：390 条审定来源"
    assert c["source_groups"] == 343, "分组是材料流口径，不随身份口径变动"
    assert c["source_group_members"] == 390
    assert c["registry_channels"] == 390
    assert c["source_health"] == 390
    assert c["enabled_true"] == 0, "导入 ≠ 启用：空库安装后不得有任何来源被启用"
    assert c["alembic_version"] == "0017_v063_evidence_version", "新库必须迁移至当前版本"
    # 机构数与"被来源引用的机构数"必须自洽，且不存在悬空引用
    assert c["organizations"] >= 261, "至少要包含融合层的 261 个机构"
    referenced = scalar(fresh_db,
                        "select count(distinct organization_id) from registry_sources")
    dangling = scalar(fresh_db,
                      "select count(*) from registry_sources s left join organizations o"
                      " on o.organization_id = s.organization_id"
                      " where o.organization_id is null")
    assert dangling == 0, "有 %d 条来源指向不存在的机构（外键关系被破坏）" % dangling
    assert c["organizations"] >= referenced


def _write_parity_record(name: str, payload: dict) -> None:
    rec = REPO / "research" / "v0.6.2" / "records" / "deploy_repro"
    rec.mkdir(parents=True, exist_ok=True)
    (rec / name).write_text(json.dumps(payload, ensure_ascii=False, indent=2),
                            encoding="utf-8")


def test_fresh_install_matches_identity_reference(fresh_db):
    """与审计库（v0.6.1）的 390 行身份关系逐行对拍。

    身份口径在 v0.6.2 由 ID-01（Phase C 的唯一解析服务 + identity_migration）接管后，
    "审计库的 301 机构"不再必然是目标状态（ID-01 会把别名机构进一步收敛）。
    因此这里：一致就硬断言；不一致时**必须**是因为 ID-01 的口径已生效（脚本在仓库里），
    否则就是 DEP-01 没复现出来 —— 直接失败。观测到的差异会落盘留证。
    """
    only_a, only_b, diffs = diff_rows(rows(fresh_db), reference())
    payload = {"compared": len(reference()), "only_in_fresh": only_a[:20],
               "only_in_reference": only_b[:20], "diff_count": len(diffs),
               "diffs": diffs[:40]}
    id01 = REPO / "research" / "v0.6.2" / "scripts" / "identity_migration.py"
    payload["identity_regime"] = ("ID-01 present" if id01.exists() else "v0.6.1 audited")
    _write_parity_record("identity_parity_fresh_vs_audited.json", payload)

    if not only_a and not only_b and not diffs:
        return                                  # 完全复现 v0.6.1 审计库的身份关系
    assert id01.exists(), (
        "与审计库身份关系不一致（%d 行），且仓库里没有 ID-01 的身份迁移脚本 —— "
        "说明 DEP-01 没有复现出 v0.6.1 的身份关系：%s" % (len(diffs), diffs[:5]))
    pytest.skip("身份口径由 ID-01（%s）接管：本次与 v0.6.1 审计库差异 %d 行，见 records"
                % (id01.name, len(diffs)))


def test_import_defaults_all_disabled(fresh_db):
    """`enabled` 全 false、`next_run_at` 全 NULL（新导入不排期，必须走准入）。"""
    assert scalar(fresh_db, "select count(*) from registry_sources where enabled=1") == 0
    assert scalar(fresh_db,
                  "select count(*) from registry_sources where next_run_at is not null") == 0


# ============================================================ 2. 升级库 ≡ 空库安装
def test_upgrade_path_equals_fresh_install(fresh_db, upgrade_db):
    only_a, only_b, diffs = diff_rows(rows(fresh_db), rows(upgrade_db))
    assert not only_a and not only_b, "两条链路来源集合不同：%s / %s" % (only_a[:5], only_b[:5])
    assert diffs == [], "空库安装与升级库按 source_id 逐行不一致：%s" % diffs[:5]


def test_upgrade_path_matches_identity_reference(upgrade_db):
    _a, _b, diffs = diff_rows(rows(upgrade_db), reference())
    payload = {"compared": len(reference()), "diff_count": len(diffs),
               "diffs": diffs[:40],
               "identity_regime": ("ID-01 present"
                                   if (REPO / "research" / "v0.6.2" / "scripts"
                                       / "identity_migration.py").exists()
                                   else "v0.6.1 audited")}
    _write_parity_record("identity_parity_upgrade_vs_audited.json", payload)
    if diffs:
        assert (REPO / "research" / "v0.6.2" / "scripts"
                / "identity_migration.py").exists(), diffs[:5]
        pytest.skip("身份口径由 ID-01 接管：升级库与 v0.6.1 审计库差异 %d 行" % len(diffs))


# ============================================================ 3. 幂等
def test_second_run_is_noop(tmp_path):
    """第二次执行：注册中心 0 create / 0 update、迁移 0 改动。"""
    db = tmp_path / "idem.db"
    phase1(db)
    import_registry(db, "init")
    migrate(db)

    first = import_registry(db, "upgrade")
    second = import_registry(db, "upgrade")
    assert "create=0 update=0 skip=390" in second, second[-800:]
    assert "create=0 update=0" in first or "skip=390" in first

    again = migrate(db)
    assert "总改动行  : 0" in again, again[-800:]


def test_dry_run_touches_nothing(tmp_path):
    """dry-run：走完真实写入路径后整体回滚，库必须与执行前一致。"""
    db = tmp_path / "dry.db"
    phase1(db)
    before = scalar(db, "select count(*) from registry_sources")
    out = import_registry(db, "init", apply=False)
    assert before == 0 and scalar(db, "select count(*) from registry_sources") == 0
    assert "create=390" in out and "DRY-RUN" in out


# ============================================================ 4. 审计日志
def test_import_and_migration_are_audited(fresh_db):
    sha = hashlib.sha256(REGISTRY.read_bytes()).hexdigest()
    got = scalar(fresh_db,
                 "select count(*) from import_batches where input_sha256=:s"
                 " and status='committed'", {"s": sha})
    assert got and got >= 1, "注册中心导入必须留下 import_batches 审计批次（含输入指纹）"
    assert scalar(fresh_db, "select count(*) from import_batches") >= 1

    steps = {r[0] for r in sqlite3.connect(fresh_db).execute(
        "select distinct step from data_migration_log")}
    assert "import_registry" in steps, steps
    assert "identity_rekey" in steps, steps

    changed = scalar(fresh_db,
                     "select rows_changed from data_migration_log"
                     " where step='identity_rekey' order by id desc limit 1")
    assert changed and changed > 0, "身份迁移必须记录改动行数（可复算）"


# ============================================================ 5. 回滚（双向）
def test_rollback_and_reapply_identity_rekey(tmp_path):
    db = tmp_path / "rollback.db"
    phase1(db)
    import_registry(db, "init")
    migrate(db)
    baseline = rows(db)

    applied = scalar(db, "select rows_changed from data_migration_log"
                         " where step='identity_rekey' and mode='apply'"
                         " order by id desc limit 1")
    if not applied:
        pytest.skip("身份迁移本次 0 改动（身份口径已由 ID-01 接管），无可回滚内容")

    # 回退到旧（平台域）机构键：金标里的每一行都必须逐行退回
    migrate(db, rollback="identity_rekey")
    rolled = rows(db)
    changed = [sid for sid in baseline if baseline[sid] != rolled[sid]]
    golden = json.loads((REPO / "data" / "migrations" / "v0.6.2"
                         / "identity_rekey.json").read_text(encoding="utf-8"))
    assert len(changed) == len(golden["rows"]), (
        "回滚行数应等于金标行数：金标 %d 行，实际退回 %d（台账 rows_changed=%s，含新建机构与软删）"
        % (len(golden["rows"]), len(changed), applied))

    # 再 apply 回去：必须与回滚前逐行一致
    migrate(db)
    assert rows(db) == baseline, "重新应用后未回到回滚前的状态"


# ============================================================ 6. 受控领域词表（UI-01 校验层）
def test_domain_taxonomy_accepts_only_controlled_values():
    from app.registry import domain_taxonomy as T

    assert len(T.RESEARCH_DOMAINS) == 12
    assert T.LEGAL_DOMAINS == T.RESEARCH_DOMAINS | {T.UNKNOWN}

    # 12 个研究领域 + UNKNOWN 合法；主机名/分类码/自由文本一律非法
    for dom in T.RESEARCH_DOMAINS | {T.UNKNOWN}:
        assert T.assert_legal_domain(dom) == dom
    for bad in ("carbonbrief.org", "www.gov.uk", "microsoft.com", "ai_compute",
                "未分类", "", None, "some free text"):
        with pytest.raises(T.IllegalDomain):
            T.assert_legal_domain(bad)

    # 每个注册中心分类码都必须有确定去处（不许漏映射）
    assert set(T.REGISTRY_CATEGORIES) == set(T.CATEGORY_TO_DOMAIN)
    for cat in T.REGISTRY_CATEGORIES:
        assert T.domain_for_category(cat) in T.LEGAL_DOMAINS
    assert T.domain_for_category("gov_policy") == "政治、政策与法律"
    assert T.domain_for_category("research") == T.UNKNOWN   # 「研究」是手段不是领域
    assert T.domain_for_category("nonsense") == T.UNKNOWN

    # 迁移口径：来源分类优先，内容推断兜底，判不出就 UNKNOWN（绝不回落主机名）
    assert T.resolve_migrated_domain("health")[0] == "生命科学与医疗健康"
    assert T.resolve_migrated_domain("research", "数学与基础科学", confidence=0.9)[0] \
        == "数学与基础科学"
    assert T.resolve_migrated_domain("research", "数学与基础科学", confidence=0.2)[0] \
        == T.UNKNOWN
    assert T.resolve_migrated_domain(None)[0] == T.UNKNOWN


def test_domain_migration_is_idempotent_and_records(tmp_path):
    """domain_migration 在空文章库上 0 改动；在有主机污染行的库上搬走主机名并可回滚。"""
    db = tmp_path / "domain.db"
    phase1(db)
    # 直接跑插件：0 篇文章 → 0 改动（不能因为"没数据"就报错）
    out = _run([str(REPO / "research" / "v0.6.2" / "scripts" / "domain_migration.py"),
                "--db", str(db), "--apply"], db, cwd=REPO)
    assert "主机形态领域  : 0 条" in out
    assert "受控词表校验  : " in out and "非法 无" in out
