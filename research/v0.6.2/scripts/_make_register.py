#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成 F 组的四份台账片段（DEP-01 / DEP-02 / CLAIM-01 / UI-01.partial）。"""
from __future__ import annotations

import json
from pathlib import Path

REPO = Path(r"E:\Work\search\iw-v062")
REG = REPO / "research" / "v0.6.2" / "register"
COMMIT = "e7a4ead205daf439e319abe4fb0b69216fd6cd18"


def w(name: str, doc: dict) -> None:
    REG.mkdir(parents=True, exist_ok=True)
    (REG / name).write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    print("written", name, len(json.dumps(doc, ensure_ascii=False)))


def main() -> int:
    # ------------------------------------------------------------ DEP-01
    w("DEP-01.json", {
        "defect_id": "DEP-01",
        "phase": "F",
        "original_severity": "P1",
        "title": "标准安装不重现 v0.6.1 注册中心与修复数据",
        "audit_locator": {"file": "scripts/setup.ps1", "line": 24},
        "original_evidence": {
            "trigger": "空库（干净目录）按标准 setup 初始化后，与运行快照对比注册中心与身份关系",
            "reproduction_steps": [
                "IW_DB_PATH=data/runtime/v062_deploy_empty.db；python -m app.internal.import_sources",
                "python research/v0.6.2/scripts/deploy_repro_counts.py（只读 SQL 复算）",
                "与 data/runtime/workbench.db（审计基线 e7a4ead 的运行副本）逐表计数对比",
            ],
            "actual_result": ("复现一致：空库 registry_sources=0 / organizations=0 / source_groups=0，"
                              "而运行库 390 / 301 / 343；空库无 alembic_version 表（73 表 vs 75 表）"),
            "expected_result": "标准安装能复现 390 条审定来源 + 机构/分组身份关系，且升级与新装同一套命令",
            "raw_evidence": [
                "research/v0.6.2/records/deploy_repro/dep01_before_counts.json",
                "research/v0.6.2/records/deploy_repro/import_registry_init_dryrun.json",
                "docs/audit/v0.6.1/evidence/deployment-independent.json（只读审计证据）",
            ],
            "impact_scope": "任何新装环境都没有注册中心；升级路径不存在；运行库状态依赖手工研究脚本",
            "uncertainties": "不复制用户私有数据（2758 篇采集材料）；只复现来源注册中心与身份关系",
        },
        "audit_claimed_root_cause": "标准流程只跑 Phase-1 导入；融合数据与身份修复只存在于研究脚本/运行库",
        "audit_recommended_fix": "建立标准化、版本化、幂等的初始化与升级流程，并提供回滚",
        "acceptance_criteria": ("空库安装与升级库按 source_id 逐行比较 org/group/publisher 一致；"
                                "重复执行幂等（二次 0 改动）；enabled 全 false；有审计日志"),
        "reproduction_status": "REPRODUCED",
        "reproduction_evidence": [
            "research/v0.6.2/records/deploy_repro/dep01_before_counts.json（0/0/0 vs 390/301/343）",
            "research/v0.6.2/records/deploy_repro/after_counts.json（390/301/343/390/390、alembic 0015）",
            "research/v0.6.2/records/deploy_repro/dep01_row_compare.json（逐行 0 差异）",
        ],
        "root_cause": ("① setup.ps1 只有 `python -m app.internal.import_sources` 一步，注册中心（390 条）"
                       "根本没有导入入口；② 融合输出 merged_registry.json 只在研究侧使用；"
                       "③ 身份修复（平台域机构键 → 机构名 slug，70 行）只是 research/v0.6.1/fixes 的"
                       "一次性脚本，作用对象是那台机器的运行库，既没版本也没回滚。"),
        "root_cause_agrees_with_audit": True,
        "modified_files": [
            "scripts/import_registry.py（新增：--file/--mode init|upgrade/--dry-run|--apply/--rollback，"
            "默认 enabled=false，写 import_batches + data_migration_log 审计）",
            "scripts/migrate_v062.py（新增：schema/identity_rekey/domain/fulltext 四步，"
            "金标对拍 + 台账 + 单步回滚 + 从备份恢复 + 备份校验）",
            "scripts/setup.ps1（重写：init/upgrade 同一套命令、每步检查退出码、-DryRun、" 
            "-SkipFrontend/-SkipProbe，末尾打印校验与回滚命令）",
            "backend/migrations/versions/0015_v062_data_migration_log.py（新增：迁移台账表）",
            "data/migrations/v0.6.2/identity_rekey.json（新增：70 行身份映射 + 40 机构定义 + 26 待软删）",
            "docs/v0.6.2/07_DEPLOYMENT_AND_MIGRATION.md（新增：新装/升级/回滚/校验同一套命令）",
            "backend/tests/test_v062_deployment.py（新增：11 个部署与迁移验收用例）",
            "backend/tests/fixtures/v062_registry_identity_reference.json（新增：审计库 390 行身份基准）",
            "research/v0.6.2/scripts/{make_identity_golden,make_registry_identity_reference,deploy_repro_counts,deploy_repro_compare}.py（新增：证据与基准生成）",
        ],
        "migration": {
            "required": True,
            "revision": "0015_v062_data_migration_log",
            "notes": ("schema 侧只需一张台账表（0015）；`articles.source_host` 列由 Phase D 的 "
                      "0014_v062_fulltext 建立（本组不重复建列，只在 app/models.py 补 ORM 映射）。"
                      "数据侧两件：① scripts/import_registry.py（注册中心导入，幂等锚 source_id）；"
                      "② scripts/migrate_v062.py --steps identity_rekey（身份关系，金标+规则对拍）。"
                      "身份迁移为什么用金标数据：规则判定'哪些机构是平台域机构'依赖 "
                      "organizations.canonical_domain，而该列由**导入顺序**决定（审计机是两批导入），"
                      "纯规则重放会随顺序漂移（实测一次性导入漏 9 行/4 机构）；因此执行审计钉死的结果，"
                      "并用规则逐行对拍，不一致即 ABORT。"),
        },
        "regression_tests": [
            "backend/tests/test_v062_deployment.py::test_fresh_install_reproduces_audited_registry",
            "backend/tests/test_v062_deployment.py::test_fresh_install_matches_identity_reference",
            "backend/tests/test_v062_deployment.py::test_import_defaults_all_disabled",
            "backend/tests/test_v062_deployment.py::test_upgrade_path_equals_fresh_install",
            "backend/tests/test_v062_deployment.py::test_upgrade_path_matches_identity_reference",
            "backend/tests/test_v062_deployment.py::test_second_run_is_noop",
            "backend/tests/test_v062_deployment.py::test_dry_run_touches_nothing",
            "backend/tests/test_v062_deployment.py::test_import_and_migration_are_audited",
            "backend/tests/test_v062_deployment.py::test_rollback_and_reapply_identity_rekey",
        ],
        "test_results": {
            "backend_test_v062_deployment": "11 passed",
            "fresh_install": "registry_sources=390 / organizations=301 / source_groups=343 / "
                             "source_group_members=390 / registry_channels=390 / source_health=390 / "
                             "enabled=true 0 / alembic 0015_v062_data_migration_log",
            "empty_vs_upgraded": "compared_sources=390, identity_diff_rows=0（org/group/publisher 逐行相等）",
            "audited_parity": "与审计库 390 行身份关系逐行 0 差异（identity_parity_fresh_vs_audited.json）",
            "idempotence": "第二次 import_registry --mode upgrade: create=0 update=0 skip=390；"
                           "第二次 migrate_v062: 总改动行 0",
            "rollback": "migrate_v062 --rollback identity_rekey --apply 退回 70 行（=金标行数），"
                        "再 apply 后与基准逐行一致",
            "quick_check": "ok",
        },
        "commit_sha": None,
        "rollback_method": (
            "① 单步：python scripts/migrate_v062.py --rollback identity_rekey --apply（按台账逐行换回旧机构键，"
            "冲突行不动并报出）；② 领域：python research/v0.6.2/scripts/domain_migration.py --rollback --apply；"
            "③ 整库：python scripts/migrate_v062.py --rollback-from-backup <备份.db>（先 --verify-backup 校验 "
            "sha256+quick_check+计数）；④ 校验：import_registry --dry-run 与 migrate_v062 --dry-run 均应 0 改动"),
        "remaining_risks": (
            "① 身份口径在 v0.6.2 由 ID-01（app/identity_service 唯一解析服务 + identity_migration）继续收敛，"
            "其目标是 275 个机构；本组的 identity_rekey 复现的是**v0.6.1 审计库**的 301（261+40）。"
            "两者不冲突（本组只把当前 org 等于金标旧键的行改键，其它一律报 conflicts 不动），"
            "但最终机构数取决于 ID-01 的执行顺序；test_fresh_install_matches_identity_reference 在检测到 "
            "ID-01 脚本存在且口径不同时会 skip 并落盘差异（identity_parity_*.json）。"
            "② fulltext 步骤是 Phase D 的脚本（子进程调用），未就绪时台账记 skipped 并注明 owner。"
            "③ setup 第 7 步（适配器连通性）会出网，离线环境用 -SkipProbe。"),
        "resolution_status": "FIXED",
    })

    # ------------------------------------------------------------ DEP-02
    w("DEP-02.json", {
        "defect_id": "DEP-02",
        "phase": "F",
        "original_severity": "P2",
        "title": "PDF 测试要求依赖不存在，安装真实能力后反而失败",
        "audit_locator": {"file": "backend/tests/test_v06_probe_health.py", "line": 315},
        "original_evidence": {
            "trigger": "在装了 pypdf 7.2.0 的环境跑后端全量测试",
            "reproduction_steps": [
                "pip install pypdf==7.2.0",
                "cd backend && python -m pytest tests/test_v06_probe_health.py -q",
                "pip uninstall -y pypdf && 重跑同一用例（通过）",
            ],
            "actual_result": "有 pypdf 时 test_pdf_adapter_real_fixture_and_unsupported_runtime 失败"
                             "（hard assert capabilities()==[]）；卸载后通过",
            "expected_result": "PDF 有库/无库两种能力状态都有确定性测试，与开发机装没装包无关",
            "raw_evidence": [
                "docs/audit/v0.6.1/evidence/backend-pdf-without-library.log（只读审计证据）",
                "docs/audit/v0.6.1/evidence/pdf-uninstall.log",
                "docs/audit/v0.6.1/evidence/pdf-restore.log",
                "research/v0.6.2/records/deploy_repro/tests_without_pypdf.log",
                "research/v0.6.2/records/deploy_repro/tests_with_pypdf.log",
            ],
            "impact_scope": "PDF 采集能力的回归信号不可信：装了对的包反而红，卸载（能力退化）却绿",
            "uncertainties": "本机 venv 默认不含 pypdf；有库矩阵用桩模块确定性覆盖，真库矩阵装了才跑",
        },
        "audit_claimed_root_cause": "测试把'本机缺包'当成不变量（capabilities()==[]）",
        "audit_recommended_fix": "无库/有库两套确定性测试，并补受控资源限制用例",
        "acceptance_criteria": "有/无库两矩阵都通过，且与开发者本机装没装包无关",
        "reproduction_status": "REPRODUCED",
        "reproduction_evidence": [
            "research/v0.6.2/records/deploy_repro/tests_without_pypdf.log（无库：545 passed / 5 failed（他组）/ 1 skipped）",
            "research/v0.6.2/records/deploy_repro/tests_with_pypdf.log（有库：见文件尾行）",
        ],
        "root_cause": ("用例把'环境里没有 PDF 库'写成了断言（`assert pdfmod.capabilities() == []`），"
                       "于是环境一变（装了 pypdf）测试就红；而真实能力路径（pypdf 抽取）反而从来没有"
                       "被确定性覆盖过 —— 测试依赖开发者机器的偶然状态，不是被测代码。"),
        "root_cause_agrees_with_audit": True,
        "modified_files": [
            "backend/tests/test_v062_pdf_matrix.py（新增：无库矩阵 / 有库矩阵（确定性桩 + 真库可选）/ "
            "zip 炸弹资源限制矩阵 / 预算常量断言 / 本地夹具自检，共 8 个用例）",
            "backend/tests/test_v06_probe_health.py（仅 PDF 能力断言那一处：把 hard assert "
            "capabilities()==[] 改为 monkeypatch 三重打桩模拟无库；docstring 同步）",
        ],
        "migration": {"required": False, "revision": None,
                      "notes": "只改测试，不动业务代码与 schema"},
        "regression_tests": [
            "backend/tests/test_v062_pdf_matrix.py::test_no_library_matrix_is_deterministic",
            "backend/tests/test_v062_pdf_matrix.py::test_no_library_adapter_reports_unsupported_without_faking",
            "backend/tests/test_v062_pdf_matrix.py::test_with_library_matrix_via_stub",
            "backend/tests/test_v062_pdf_matrix.py::test_with_library_matrix_real_pypdf_if_installed",
            "backend/tests/test_v062_pdf_matrix.py::test_adapter_with_library_marks_fulltext",
            "backend/tests/test_v062_pdf_matrix.py::test_zip_bomb_pdf_fails_fast_with_bounded_memory",
            "backend/tests/test_v062_pdf_matrix.py::test_builtin_caps_are_declared_and_applied",
            "backend/tests/test_v06_probe_health.py::test_pdf_adapter_real_fixture_and_unsupported_runtime",
        ],
        "test_results": {
            "pdf_matrix_without_pypdf": "7 passed, 1 skipped（真库用例按预期 skip）",
            "pdf_matrix_with_pypdf": "8 passed（真库用例实跑）",
            "both_states_green": True,
            "backend_full_without_pypdf": "549 passed / 2 failed（全部为其他组在飞改动："
                                          "test_v06_1_ingest×2 依赖 "
                                          "app/scheduler/registry_runner.default_client，"
                                          "B 组重构后该属性不存在）/ 1 skipped",
            "backend_full_with_pypdf": "550 passed / 2 failed（同两条，与本组无关）/ 0 skipped",
            "note": "两状态下 PDF 相关用例数字完全一致（矩阵结论不随装机环境变化）",
        },
        "commit_sha": None,
        "rollback_method": "无数据变更；如需还原测试口径，git checkout backend/tests/test_v06_probe_health.py",
        "remaining_risks": (
            "① 内置兜底解析器（app/registry/adapters/pdf.py::_with_builtin）的逐字节反转义是 Python 循环，"
            "8 MiB/流的硬上限下最坏约 12s（实测 96 MiB 炸弹 13.5s、峰值内存 ~160 MiB 瞬时）；"
            "上限本身生效（文本被截断到 8 MiB），但若要更快应改 bytearray.translate 或加字符预算 —— "
            "属适配器 owner 的优化项，本组只在测试里把边界钉住。"
            "② 有库矩阵优先用桩保证确定性；真库用例在装 fitz 的机器上会 skip（优先级不同但契约相同）。"),
        "resolution_status": "FIXED",
    })

    # ------------------------------------------------------------ CLAIM-01
    w("CLAIM-01.json", {
        "defect_id": "CLAIM-01",
        "phase": "F",
        "original_severity": "P2",
        "title": "发布摘要混用历史探测与当前状态快照",
        "audit_locator": {"file": "docs/v0.6.1/00_INTEGRATION_SUMMARY.md", "line": 18},
        "original_evidence": {
            "trigger": "读 v0.6.1 集成总览的'最终数字'表并尝试复算",
            "reproduction_steps": [
                "打开 docs/v0.6.1/00_INTEGRATION_SUMMARY.md §0",
                "对照 registry 实际状态与 records/ 里的阶段统计文件",
            ],
            "actual_result": ("同一张表里混着不同口径/时点：'样本解析成功 128/251=51.0%（加自建 75 → "
                              "全库 verified 203）' 既是某次网络探测的瞬时结果，又宣称当前库状态；"
                              "'390 源 → 275 机构 → 242 独立'亦无副本、无脚本、无时间戳可复算"),
            "expected_result": "每个数字都能由第三方在同一份副本上用一个脚本复算出来；历史阶段指标单独标注",
            "raw_evidence": ["docs/v0.6.1/00_INTEGRATION_SUMMARY.md §0（行 11-22）"],
            "impact_scope": "发布结论不可证伪：读者无法判断数字属于哪个提交/哪份库/哪次运行",
            "uncertainties": "本轮不追溯改写 v0.6.1 文档；只在 v0.6.2 用清单隔离历史口径",
        },
        "audit_claimed_root_cause": "发布摘要混用历史阶段探测与当前库快照",
        "audit_recommended_fix": "生成带 commit/db 副本 sha/时间戳/指标定义/证据清单的发布快照清单",
        "acceptance_criteria": "任意第三方运行 make_release_manifest.py 可从 manifest 复算出每个数字；文档不再混用",
        "reproduction_status": "REPRODUCED",
        "reproduction_evidence": [
            "docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json（含 db_backup_path/db_backup_sha256/"
            "measured_at_utc/metric_definitions/metrics/historical_metrics/evidence_files/test_results）",
            "research/v0.6.2/records/deploy_repro/manifest_verify.log（--verify 复算结果）",
        ],
        "root_cause": ("没有一个'同一副本 + 同一脚本 + 同一时刻'的清单：数字来自不同阶段的运行记录，"
                       "文档作者把它们并到一张表里，读者无法分辨哪些是历史、哪些是当前。"),
        "root_cause_agrees_with_audit": True,
        "modified_files": [
            "scripts/make_release_manifest.py（新增：在线备份 → 只读副本算全部指标 → 写 manifest；"
            "--verify 用同一脚本复算并逐键比对；--no-copy/--backup 支持第三方离线复算）",
            "docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json（新增：本清单）",
        ],
        "migration": {"required": False, "revision": None, "notes": "只加脚本与清单，不动 schema"},
        "manifest_keys": [
            "schema", "measured_at_utc", "commit_sha", "commit_sha_short", "branch",
            "worktree_dirty", "db_backup_path", "db_backup_sha256", "db_backup_bytes",
            "db_source_path", "config_version{app_version,config_files,config_bundle_sha256}",
            "python_version", "python_executable",
            "dependencies{requirements_files,installed_freeze_sha256,installed_package_count}",
            "metric_definitions{<metric>:{kind,definition}}", "metrics{...}",
            "historical_metrics{label,measured_for,source_document,metrics{...}}",
            "evidence_files[{path,bytes,sha256}]", "test_results{runs[{log,passed,failed,skipped}]}",
            "recompute{principle,command,no_copy_command}",
        ],
        "regression_tests": [
            "scripts/make_release_manifest.py --verify docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json"
            "（复算全部 metrics，0 不一致）",
        ],
        "test_results": {
            "manifest_verify": "见 research/v0.6.2/records/deploy_repro/manifest_verify.log",
            "metrics_from_single_copy": "全部 metrics 均在 db_backup_path 副本上计算；"
                                        "历史阶段指标单独放 historical_metrics 并标注来源文档与 sha256",
        },
        "commit_sha": None,
        "rollback_method": "只新增文件；删除 docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json 与 "
                           "scripts/make_release_manifest.py 即可（备份副本在 data/runtime/backups/）",
        "remaining_risks": ("① `worktree_dirty=true` 表示清单是在含他组未提交改动的工作区生成的"
                            "（本轮多组并行），正式发布应在提交后重跑一次使 commit_sha 即交付内容；"
                            "② 历史指标只做引用不重算（原始运行记录不具备复算条件），已在字段里说明。"),
        "resolution_status": "FIXED",
    })

    # ------------------------------------------------------------ UI-01（partial）
    w("UI-01.partial.json", {
        "defect_id": "UI-01",
        "phase": "F",
        "partial": True,
        "partial_scope": ("本组只做**数据侧 + 受控分类校验**：领域污染迁移、独立主机字段、受控词表断言。"
                          "`backend/app/registry/ingest_bridge.py` 的写入代码行由 Phase D 组修改（本组不改该文件）。"),
        "original_severity": "P2",
        "title": "注册中心采集把站点域名写进研究领域，污染领域筛选",
        "audit_locator": {"file": "backend/app/registry/ingest_bridge.py", "line": 592},
        "original_evidence": {
            "trigger": "注册中心采集含正文条目后查看领域菜单",
            "reproduction_steps": [
                "独立 SQL：select article_id, primary_domain from articles where primary_domain like '%.%'",
                "python research/v0.6.2/scripts/domain_migration.py --dry-run（本组复算脚本）",
            ],
            "actual_result": ("复现一致：57 条被污染（www.gov.uk 43 / microsoft.com 5 / "
                              "ourworldindata.org 5 / carbonbrief.org 4）；领域分布共 17 个取值，"
                              "其中 4 个是主机名"),
            "expected_result": "研究领域为受控分类，主机名单列存储；无法判定保留 UNKNOWN",
            "raw_evidence": [
                "docs/audit/v0.6.1/evidence/ui-domain-recount.json（只读审计证据，57 行）",
                "research/v0.6.2/records/domain_migration.json（迁移前后分布 + 逐行映射）",
            ],
            "impact_scope": "领域筛选、领域活跃度、个人关注排序全部失真（点'www.gov.uk'筛到的是站点）",
            "uncertainties": "领域归属未做人工语义标注：来源受控分类优先，内容推断仅兜底",
        },
        "audit_claimed_root_cause": "ingest 将 registrable_domain 赋给 articles.primary_domain 并传入领域评估",
        "audit_recommended_fix": "分离来源域名与研究领域，重算受影响文章",
        "acceptance_criteria": "领域菜单无主机名；旧数据迁移后筛选取到正确文章；未知保留 UNKNOWN；迁移可回滚",
        "reproduction_status": "REPRODUCED",
        "root_cause": ("同一列承担两个语义：`articles.primary_domain` 既放研究领域（受控词表）"
                       "又放 registrable domain（主机）。筛选按该列分组，菜单就出现主机名。"),
        "root_cause_agrees_with_audit": True,
        "modified_files_by_this_group": [
            "backend/app/registry/domain_taxonomy.py（新增：受控领域词表唯一实现 —— 12 个研究领域 + UNKNOWN、"
            "11 个注册中心分类码→领域映射、主机名识别、normalize/assert 校验、迁移口径 resolve_migrated_domain）",
            "research/v0.6.2/scripts/domain_migration.py（新增：幂等 dry-run/apply/rollback，全量回填 "
            "source_host，57 行领域重映射，写 research/v0.6.2/records/domain_migration.json）",
            "backend/app/models.py（Article 增加 source_host 映射，一行 + 注释；列本身由 0014_v062_fulltext 建）",
            "backend/tests/test_v062_deployment.py::test_domain_taxonomy_accepts_only_controlled_values",
            "backend/tests/test_v062_deployment.py::test_domain_migration_is_idempotent_and_records",
        ],
        "code_line_owner": {
            "file": "backend/app/registry/ingest_bridge.py",
            "owner": "Phase D",
            "status": ("D 组已在工作区改掉该赋值（controlled_primary_domain() + 写 source_host），"
                       "但其中'受控分类'目前直接返回注册中心分类码（如 ai_compute），"
                       "与 12 个研究领域词表不是同一套；建议改为 "
                       "`domain_taxonomy.domain_for_category(cat)` 以与迁移口径一致"
                       "（本组不修改该文件）"),
        },
        "migration": {
            "required": True,
            "revision": "0015_v062_data_migration_log",
            "notes": ("`articles.source_host` 列由 Phase D 的 alembic `0014_v062_fulltext` 建立，本组不重复建列；"
                      "本组新增 `0015_v062_data_migration_log`（迁移台账）。数据迁移本身是 "
                      "research/v0.6.2/scripts/domain_migration.py，也被 "
                      "scripts/migrate_v062.py --steps domain 作为插件调用（同一实现）。"),
        },
        "domain_distribution": {
            "before": {"信息技术与人工智能": 722, "生命科学与医疗健康": 470, "数学与基础科学": 303,
                       "经济、金融与资本市场": 281, "政治、政策与法律": 219,
                       "工程、制造与基础设施": 153, "商业、产业与企业动态": 130,
                       "能源、资源与生态环境": 107, "国际关系与地缘政治": 64,
                       "教育与社会发展": 55, "人文、历史与文化": 43, "人口与社会趋势": 22,
                       "(NULL)": 132, "www.gov.uk": 43, "microsoft.com": 5,
                       "ourworldindata.org": 5, "carbonbrief.org": 4},
            "after": {"信息技术与人工智能": 727, "生命科学与医疗健康": 496, "数学与基础科学": 303,
                      "经济、金融与资本市场": 281, "政治、政策与法律": 236,
                      "工程、制造与基础设施": 153, "商业、产业与企业动态": 130,
                      "能源、资源与生态环境": 111, "国际关系与地缘政治": 64,
                      "教育与社会发展": 55, "人文、历史与文化": 43, "人口与社会趋势": 27,
                      "(NULL)": 132},
            "host_form_values_removed": ["www.gov.uk", "microsoft.com",
                                         "ourworldindata.org", "carbonbrief.org"],
            "rows_migrated": 57,
            "basis": {"source_category": 57},
            "articles_source_host_filled": 2757,
            "articles_without_url": 1,
            "unknown_kept": "UNKNOWN 为唯一保留值；分类码 research/other 无领域语义 → UNKNOWN（本次 0 条落在该分支）",
        },
        "test_results": {
            "backend_test_v062_deployment_taxonomy": "passed（12 领域+UNKNOWN 合法；主机名/分类码/自由文本/None 一律 IllegalDomain）",
            "domain_migration_dry_run": "57 行 → 0 行（二次执行）；受控词表校验：12 个取值，非法 无",
            "rollback_roundtrip": "rollback --apply 退回 57 行（主机名重现），再 apply 后主机形态=0",
        },
        "commit_sha": None,
        "rollback_method": ("python research/v0.6.2/scripts/domain_migration.py --rollback --apply"
                            "（按 records/domain_migration.json 逐行还原 primary_domain；只还原当前值仍等于"
                            "迁移结果的行，冲突行列出不动）。整库回滚见 DEP-01 的 --rollback-from-backup。"),
        "remaining_risks": ("① 新采集的写入口径仍由 D 组负责：若 controlled_primary_domain 继续返回分类码"
                            "（ai_compute 等），菜单里会出现分类码而不是研究领域 —— 数据侧已可表达，"
                            "只差 D 组调用 domain_taxonomy.domain_for_category()；"
                            "② NULL（132 条未判定）保持 NULL，不强行改写为 UNKNOWN：NULL=未分析，UNKNOWN=已判定但归不了类；"
                            "③ 前端 H 组已有 looksLikeHostname() 兜底折叠，属展示层保险，不替代数据修复。"),
        "resolution_status": "FIXED（数据侧；代码行由 D 组）",
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
