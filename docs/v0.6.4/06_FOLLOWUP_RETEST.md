# 专项复审后的两项修复

业务代码提交为 `c5f984aaf36978a9978d7cdd4c8c53c5b6cf6d4b`，数据库修订为 `0019_review_corrections`。本页更新旧开发快照 `8bc0763` 的验收数据。开发验证使用固定 SQLite 备份及其副本，原始备份 SHA-256 为 `656ad79439191a818a8fca9984de09cbf8f2c4f624690e1109dc1a12c87313ae`。

| 原问题 | 修复后的实际结果 |
| --- | --- |
| 425、426 的网站控件被标“完整原文” | 按标题查“全部材料”仍能找到，两条均退出可读视图，详情显示正文缺失，原链接可用。原来的 218 字符仍在数据库中。另一个重复条目 427 同样校正。补抓到比这些控件更短的有效公告也能更新，并保留原版本。 |
| 材料自报“已核实” | 采集元数据和模型建议无法录入正式复核。具体主张须匹配受控记录里的文章 ID、原 URL、正文哈希、主张和逐字引文。信号反证另核对目标信号及影响。错误的“昨天已生效”在引文仅称“预计明年公布”时不能核实。 |
| 已核实主张还有其他候选材料 | 确认区、研究报告和事件导出只列确实支持这条主张的材料。事件的去重材料数和独立机构数仍使用完整关联集合。研究时间线只接受已有复核配对的具体主张。 |

本版采用随代码提交审阅记录的方式，维护者登记复核后须重启。普通笔记、设置 API 和研究模型都不写这份记录。[人工复核登记](CONTROLLED_REVIEW.md)

## 固定副本影响

2,762 条材料中，192 条原始记录、140 条主体声明、261 条原创研究、6 条专业分析、84 条报道、28 条社区信号、2,051 条角色待核验。原来 146 条标为数据集的 Zenodo 存缴中，32 条满足当前规则，114 条保留原文与出处并转待核验。#134 的存缴说明明确提供数据和代码；#136、#2543 的摘要分别自称文章和书。其余待核验项也可能含有真实数据，需查看存缴文件，不能把这 114 条计为已确认错分。[逐材料依据](evidence/followup/impact/materials.jsonl) · [变更清单](evidence/followup/classification.json)

已有 0018 的固定副本升级后，69 条事件材料关联、82 个事件、10 条弱信号、94 个信号快照、21 个研究任务、2 个机会假设写入增量日志。另有 20 条可定位到自动研究任务、缺少当前复核配对的时间线记录撤下“实质进展”标记，保留原文字段。独立核对了全部 1,453 个事件的材料与证据字段。107 项第二轮来源候选在快照中启用数为零。[快照对账](evidence/followup/snapshot-checks.json) · [0018 升级日志](evidence/followup/migration-from-0018.log)

## 复验与回滚

在固定代码上重跑后端 628 项全部通过，研究工具 64 项全部通过，前端生产构建成功。隔离浏览器完成 20 组检查，包括查看两篇空壳材料时出现正文缺失提示、有效短公告继续可读及历史笔记刷新。短公告的补抓另有后端回归覆盖。

从仓库根目录执行下列命令。两个输入分别是固定的 0017 备份、由旧版本实际生成的 0018 备份；输出路径必须指向尚不存在的测试副本。第一个脚本覆盖空库标准部署和跨版本恢复，第二个逐表对比 0019 降回 0018 的结果，并注入一次失败验证事务回滚和恢复。

```powershell
python docs/v0.6.4/scripts/verify_migration.py --snapshot $fixed0017 --output-copy $newCopy1
python docs/v0.6.4/scripts/verify_review_corrections.py --snapshot $released0018 --output-copy $newCopy2
python docs/v0.6.4/scripts/check_followup_snapshot.py --baseline $fixed0017 --migrated $newCopy2
python docs/v0.6.4/scripts/browser_acceptance.py --snapshot $newCopy2 --output-dir docs/v0.6.4/evidence/followup/browser
```

浏览器在隔离副本上实际操作筛选、分页、详情、笔记保存与刷新、历史报告提示和 AI 设置。AI 禁用期间本机接收端计数为 0，启用的独立模拟正例收到 1 个回环请求。生产数据库和真实模型服务均未参与验收。[浏览器检查](evidence/followup/browser/checks.json) · [AI 实收计数](evidence/followup/ai-loopback.json)

全量回归及构建的输出分别见[后端日志](evidence/followup/backend-final.log)、[研究工具日志](evidence/followup/research.log)、[前端生产构建](evidence/followup/build.log)。早期的增量验证脚本曾因比较 SQLite 行对象与元组失败，改为逐行取值后，两个反例仍严格要求 218 字符、METADATA、failed，比较和回滚均通过。[原始失败](evidence/followup/migration-0019.log) · [从 0017 开始的迁移验证](evidence/followup/migration-from-0017.log)
