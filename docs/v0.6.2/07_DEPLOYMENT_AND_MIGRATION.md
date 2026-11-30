# 07 · 部署与迁移（v0.6.2）

> 对应缺陷：**DEP-01**（标准安装不重现 v0.6.1 注册中心与身份修复）
> 与 **UI-01** 的数据侧（领域污染迁移）
> 基线：`e7a4ead205daf439e319abe4fb0b69216fd6cd18`（branch `dev/v0.6.2`）

## 0. 一页结论

| 项目 | v0.6.1（审计判 FAIL） | v0.6.2 |
|---|---|---|
| 空库安装后 `registry_sources` | **0** | **390** |
| 空库安装后 `organizations` | **0** | **301**（261 导入 + 40 身份修复） |
| 空库安装后 `source_groups` | **0** | **343** |
| 身份修复（平台域机构键） | 只能手工跑 `research/v0.6.1/fixes/fix_org_identity.py` | 版本化迁移 `scripts/migrate_v062.py`，幂等、可回滚、有台账 |
| 新装与升级的命令 | 不同（升级没有路径） | **同一套**：只差 `-Mode init|upgrade` |
| Alembic 版本 | 空库没有 `alembic_version` 表 | 必到 `0015_v062_data_migration_log` |
| 回滚 | 无 | 单步 `--rollback` + 整库 `--rollback-from-backup` + 校验命令 |
| 领域污染（UI-01） | 57 条主机名当领域 | 0 条；主机搬去 `articles.source_host`，领域回到受控词表 |

## 1. 同一套命令：新装 = 升级

```powershell
# 全新安装（空库）
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1

# 升级已安装的库（同一个脚本，只换 -Mode）
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Mode upgrade

# 只看计划，不写库
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1 -Mode upgrade -DryRun
```

`setup.ps1` 依次做 8 步（每一步都检查退出码，任一步失败立即停，**不再打印"安装完成"**）：

| 步骤 | 命令 | 幂等 |
|---|---|---|
| 1 | 检查 Python ≥ 3.11 | — |
| 2 | `pip install -r backend\requirements.txt` | 是 |
| 3 | 生成 `.env`（如不存在） | 是 |
| 4 | `python -X utf8 -m app.internal.import_sources`（Phase-1 镜像库：publisher/channel/endpoint/adapter/evidence + 订阅） | 是 |
| 5 | `python scripts\import_registry.py --mode <init\|upgrade> --apply`（**390 条审定来源**，默认 `enabled=false`） | 是（二次 0 改动） |
| 6 | `python scripts\migrate_v062.py --steps schema,identity_rekey,domain,fulltext --apply` | 是（二次 0 改动） |
| 7 | `python scripts\install_html_adapters.py --test` | 是 |
| 8 | `npm install`（如缺）+ `npm run build` | 是 |

也可以只跑数据部分（CI / 无前端的服务器）：

```powershell
$env:IW_DB_PATH = "D:\iw\data\runtime\workbench.db"
cd backend ; python -X utf8 -m app.internal.import_sources
cd ..      ; python scripts\import_registry.py --mode init --apply
             python scripts\migrate_v062.py --apply
```

## 2. `import_registry.py`：注册中心导入

```powershell
python scripts\import_registry.py --file research\v0.6.1\fusion\out\merged_registry.json `
    --mode init|upgrade [--dry-run|--apply] [--db PATH] [--expect-sha256 HEX] `
    [--reconcile-definition] [--allow-partial] [--json-out PATH]
```

* **输入**：`merged_registry.json`（390 条，v0.6.1 融合层审定输出）。默认输入指纹
  `sha256=33c2206b290028f5…`，可用 `--expect-sha256` 锁死，文件被换掉时直接失败。
* **`--mode init`**：空库首次安装。库里已有来源时**拒绝执行**（提示改用 upgrade），
  防止把已经验收过的库当空库覆盖。
* **`--mode upgrade`**：已安装库升级。**只补不覆盖**——缺行就建、空字段就填；
  运行时探测结果（`status` / `observed_format` / `quality_*` / `adapter*`）、
  已有 `enabled`、身份迁移产出的 `organization_id` 一律不动。确实要按文件对齐定义字段时
  才加 `--reconcile-definition`（逐行记录被覆盖的字段）。
* **导入 ≠ 启用**：所有新建行 `enabled=0`、`next_run_at=NULL`；脚本内还有硬断言，
  一旦发现自己把新行置成 `enabled=1` 立即 `[ABORT]`（v0.6.1 铁律）。
* **审计**：每次执行（含 dry-run）落一行 `import_batches`（输入路径 / sha256 / 校验 error /
  告警 / create-update-skip / 逐行 preview / 执行人），并在 `data_migration_log` 落台账。
* **dry-run 是真的**：走完真实写入路径再整体回滚（与 `research/v0.6.1/fixes` 同一手法），
  所以 before/after 计数与 apply 完全同源。

## 3. `migrate_v062.py`：数据迁移

```powershell
python scripts\migrate_v062.py --dry-run
python scripts\migrate_v062.py --apply
python scripts\migrate_v062.py --steps schema,identity_rekey,domain,fulltext --apply
python scripts\migrate_v062.py --rollback identity_rekey --apply
python scripts\migrate_v062.py --rollback-from-backup data\runtime\backups\xxx.db
python scripts\migrate_v062.py --verify-backup data\runtime\backups\xxx.db
```

| step | 作用 | 幂等判据 | 回滚 |
|---|---|---|---|
| `schema` | 建表 / 补列 / alembic 版本对齐到 head（`0015`） | 已是 head → 0 改动 | `alembic downgrade`（有版本表时） |
| `identity_rekey` | 平台域机构键 → 机构名 slug 键（v0.6.1 P0-1 修复，70 行 / 40 新机构 / 26 旧机构软删） | 新键由金标数据 + 规则对拍决定 → 第二遍 0 行 | `--rollback identity_rekey`（按台账逐行换回旧键） |
| `domain` | UI-01：`primary_domain` 里的主机名搬去 `source_host`，领域按受控词表重映射 | 只处理主机形态的值 → 第二遍 0 行 | `domain_migration.py --rollback --apply` |
| `fulltext` | Phase D 的正文回填（可插拔，子进程调用） | 由该脚本自身保证 | 见 `research/v0.6.2/scripts/fulltext_repair.py` |

**身份迁移为什么是"金标数据 + 规则对拍"**：规则判断"哪些机构是平台域机构"看的是
`organizations.canonical_domain`，而这一列取决于**导入顺序**（第一条引用该机构的来源
决定它）；审计机当年是"先导 141 条再导 390 条"，一次性导入会漏掉 9 行 / 4 个机构。
所以迁移执行的是审计钉死的结果（`data/migrations/v0.6.2/identity_rekey.json`，70 行映射 +
40 个机构定义 + 26 个待软删机构），并用规则对每一行做对拍（不一致直接 `[ABORT]`）。

**台账**：每次 apply 往 `data_migration_log`（alembic `0015`）写一行：
`step / step_version / input_sha256 / mode / db_path / rows_changed / applied_at / applied_by /
detail / rollback_of`。判重靠 `(step, input_sha256)`，所以"我跑过了"不是证据，表里的行才是。

## 4. 回滚

### 4.1 单步回滚（推荐，最细粒度）

```powershell
# 身份关系：把 70 行换回旧机构键（新机构行保留，可能已被其它来源复用）
python scripts\migrate_v062.py --rollback identity_rekey --apply

# 领域：按迁移记录把 primary_domain 还原成迁移前的值（记录文件是回滚依据）
python research\v0.6.2\scripts\domain_migration.py --rollback --apply

# Phase D 正文回填：见 research/v0.6.2/scripts/fulltext_repair.py 的版本表（article_content_versions）
```

回滚是**幂等且不破坏**的：只还原"当前值仍等于迁移结果"的行；若某行之后又被别的迁移或
人工改过，会进 `conflicts` 列表不动它，交人工判断（绝不硬覆盖）。

### 4.2 整库回滚（从备份恢复）

```powershell
# 1) 迁移前先备份（--backup 会在线备份到 data\runtime\backups\）
python scripts\migrate_v062.py --apply --backup

# 2) 恢复前先校验备份（sha256 + PRAGMA quick_check + 关键表计数）
python scripts\migrate_v062.py --verify-backup data\runtime\backups\v062_pre_migrate_<ts>.db

# 3) 覆盖恢复（用 sqlite 在线备份 API，WAL 下也一致），恢复后自动再 quick_check 一次
python scripts\migrate_v062.py --rollback-from-backup data\runtime\backups\v062_pre_migrate_<ts>.db
```

### 4.3 回滚后的校验（应全部为 0 / 无非法值）

```powershell
python scripts\import_registry.py --mode upgrade --dry-run --db $env:IW_DB_PATH     # 期望 create=0 update=0
python scripts\migrate_v062.py --steps schema,identity_rekey,domain --dry-run      # 期望 总改动行 0
python research\v0.6.2\scripts\domain_state.py                                      # 期望 host-form primary_domain = 0
```

## 5. 验收（可复算，不是"看起来对"）

```powershell
# 后端全量测试（含部署/PDF 矩阵/领域词表）
cd backend ; python -m pytest -q

# 空库 vs 升级库按 source_id 逐行比较 org/group/publisher（三份基准）
python research\v0.6.2\scripts\deploy_repro_compare.py `
    data\runtime\v062_deploy_empty.db data\runtime\v062_deploy.db

# 领域污染前后分布 + 逐行映射（回滚依据）
python research\v0.6.2\scripts\domain_migration.py --dry-run --db data\runtime\v062_deploy.db

# 发布快照清单（所有指标从同一份副本 + 同一脚本算出）
python scripts\make_release_manifest.py --db data\runtime\v062_deploy.db
python scripts\make_release_manifest.py --verify docs\v0.6.2\11_RELEASE_SNAPSHOT_MANIFEST.json
```

实测（v0.6.2，见 `research/v0.6.2/records/deploy_repro/`）：

| 检查 | 结果 |
|---|---|
| 空库安装 registry_sources / organizations / source_groups | 390 / 301 / 343 |
| 空库安装 vs 升级库（按 `source_id` 逐行 org/group/publisher） | **0 差异**（390/390） |
| 与审计库身份关系基准（390 行） | **0 差异** |
| `enabled=true` 来源数（新装） | **0** |
| 二次执行 import_registry / migrate_v062 | **0 改动** |
| `domain_migration` 前 → 后（主机形态领域） | **57 → 0**（www.gov.uk 43 / microsoft.com 5 / ourworldindata.org 5 / carbonbrief.org 4） |
| Alembic 版本 | `0015_v062_data_migration_log` |
| `PRAGMA quick_check` | `ok` |

## 6. 边界与遗留

* `scripts/setup.ps1` 的第 7 步（网页适配器连通性测试）会真的出网；离线环境请加
  `-SkipProbe`，它只影响"能不能立刻采到东西"，不影响数据迁移结论。
* `fulltext` 步骤是 Phase D 的脚本（`research/v0.6.2/scripts/fulltext_repair.py`），
  本脚本以子进程方式调用；它未就绪时台账写 `status=skipped` 并指明 owner，**不假装成功**。
* 空库安装刻意**不**复制用户私有数据（2758 篇采集材料、简报、笔记）。DEP-01 要求复现的是
  "来源注册中心与身份关系"，不是个人资料库。
* 本仓库的 venv 默认**不装** PDF 库；PDF 能力的"有库/无库"两个矩阵都在测试里模拟，
  与开发机装没装 pypdf 无关（见 `backend/tests/test_v062_pdf_matrix.py`）。
