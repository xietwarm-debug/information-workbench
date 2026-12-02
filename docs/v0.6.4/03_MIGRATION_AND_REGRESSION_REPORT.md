# v0.6.4 迁移与回归

## 升级与恢复

在工作树外准备备份。以下命令从仓库根目录执行，数据库路径均指向独立副本。验证脚本检查固定输入哈希，使用 SQLite online backup 创建新的输出文件。请选择尚不存在的输出路径。

```powershell
python docs/v0.6.4/scripts/verify_migration.py --snapshot PATH_TO_AUDITED_BACKUP --output-copy PATH_TO_NEW_COPY
python docs/v0.6.4/scripts/migrate_material_roles.py --db PATH_TO_VERSIONED_COPY --apply
python docs/v0.6.4/scripts/migrate_material_roles.py --db PATH_TO_VERSIONED_COPY --rollback
```

版本化数据库使用 Alembic 0017 → 0018；空库使用仓库部署入口 `python scripts/migrate_v062.py --db PATH_TO_NEW_COPY --steps schema --apply`。直接对空文件执行裸 Alembic upgrade 从 0001 重放，会遇到历史基线重复建列的问题。复验保留了这次失败记录。应用启动时的兼容建表路径与 0018 共用数据迁移实现。事务中先取得写锁，再检查完成标记。每个变动记录行键、字段前后值与时间。回滚会核对迁移后的值，遇到后续编辑冲突会中止，保留用户改动；备份提供完整恢复路径。

实测空库、固定旧库升级、再次升级逐表一致、降级后原有字段逐值相等、备份恢复后再升级、故意在事件更新中断事务及恢复重跑。完整性与外键检查通过，来源准入、原文、原 URL、笔记、引文、正文版本等非迁移字段均进行对比。107 个第二轮候选 ID 与固定库交叉比对，库中命中 0、启用 0；独立导入夹具另测候选禁用、重复候选隔离和不进入调度。详细结果见 [实测清单](evidence/impact/summary.json) 与 [运行日志](evidence/migration-release.log)。

## 历史派生结果

1,453 个事件重算，1,430 个事件的至少一个旧统计发生变化。另有 1,044 条事件材料关联、472 条搜索结果、37 条研究证据发现和 347 条具体主张发生变更。21 条弱信号重算材料统计并标记复核；32 条反证的历史影响判断转为待复核。

4 条简报、1 份研究报告、129 个研究任务、192 条信号快照与 4 个机会假设保留历史内容并标记旧分类。机会假设撤下当前证据状态。迁移检查一手来源缺口，并将旧规则下不充分的已解决状态重新开放。人工笔记与原引文完整保留。重新生成历史简报、报告和机会假设时，覆盖前的版本存入同事务内的审计表。[逐项变更](evidence/impact/derived.jsonl)

## 验收命令

```powershell
python -m pytest -q backend/tests
python -m pytest -q research/v0.6/source_engineering/tests
npm --prefix frontend run build
python docs/v0.6.4/scripts/browser_acceptance.py --snapshot PATH_TO_MIGRATED_COPY
```

工作树复用既有虚拟环境和前端依赖。浏览器脚本使用临时在线备份、Chromium 隔离上下文、本机 8099 端口和显式关闭的调度、真实 AI、JS 采集及机会开关。原文链接按实际 href 校验，未对外部站点可用性作判断。Windows 可将 TMP 和 TEMP 指向可写的隔离目录。

原交接全量为 615 通过、1 失败。通稿夹具现在明确断言去重数为 1、一手数为 0、核实事实为 0。后续实验室复核正例分别验证独立信源增加及一条具体核实证据。接续中还发现固定日期越出生产 72 小时时窗、测试错误使用旧迁移 CLI、报告测试缺少导入及反向证伪旧正例没有主张级依据。修正了夹具与正式门禁；反证正例在同一场景中先证明未复核时证伪数为零，再加入两项独立复核，证明受支持的证伪仍生效。原失败日志与最终运行并列保留。

[原始后端失败](evidence/backend-full.log) · [接管整合失败](evidence/backend-integration-first.log) · [两项剩余失败](evidence/backend-final.log) · [最终后端](evidence/backend-release.log) · [研究工具](evidence/research-complete.log) · [生产构建](evidence/frontend-final.log) · [实际浏览器](evidence/browser/checks.json)

最终后端 624 passed、237 warnings（190.42 秒），研究工具 64 passed、3 warnings，生产构建退出 0。最终隔离浏览器 15 组通过。
