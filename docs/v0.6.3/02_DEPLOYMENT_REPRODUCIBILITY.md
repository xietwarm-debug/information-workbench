# 部署复现与回滚

本轮部署验收通过。运行记录为 `evidence/deployment-clean/result.json`、`commands.json` 和各命令日志；复现入口为 `scripts/deployment_acceptance.py`。此结论只覆盖下述部署链路，不替代全部发布验收。

## 输入和环境

`data/migrations/v0.6.2/identity_rekey.json` 已纳入版本控制；部署脚本先核对 SHA-256，缺失或被修改即中止。固定输入哈希为 `46b175b1b751ecf6d99547db60b8cf4a06790ca1bd4585fc591fcfafe68522ab`。`.gitattributes` 保持该 JSON 的原始字节，避免 Windows 换行转换改变摘要。

验收复制了 295 个公共输入及源码文件到独立空目录。只选取 Git 已跟踪文件，并显式补入本轮尚待提交的三个新实现/迁移文件；没有复制 `.env`、运行数据库、缓存或开发机遗留输入。逐文件摘要在 `evidence/deployment-clean/source-files.json`。最终发布提交后可用同一脚本重新复算。

本次数据部署复用了准备完成的虚拟环境，**不是重新联网安装依赖的记录**。依赖安装记录见 `evidence/phase0/`；HTML 提取另有真实 readability 正例、模拟失败回退、可选模块缺失三个确定性测试。未通过卸载可用依赖来制造通过。

## 实际结果

| 检查 | 结果 |
|---|---|
| 空目录 Phase-1 → Registry init → schema/identity/domain/fulltext | 390 个来源，启用数 0，schema `0017_v063_evidence_version` |
| 身份迁移回滚 | 70 条来源身份恢复旧值 |
| 身份重新应用 | 390 行来源/机构/分组/发布者关系与回滚前逐行一致 |
| 旧 schema 升级 | 真实执行 downgrade 到 `0013_v06_drift_events`，确认无 `content_grade` 列，再运行标准迁移到 0017 |
| 旧库文章 | 注入的长摘要迁移后为 `SUMMARY`，不为空且不冒充全文 |
| 重复迁移 | 空库安装后与旧库升级后均报告 0 额外变更 |
| 一致性备份恢复 | SQLite backup API 生成备份；正式恢复命令恢复 schema 0013、文章及完整身份关系；再次升级通过 |
| 外键检查 | 0 条违规 |
| 离线初始化 | 24 个 Python 进程安装网络审计钩子；DNS/connect 尝试数 0 |

0013 样本是受控旧结构样本，由迁移 downgrade 构造，包含公开注册表与合成摘要；不是用户生产数据库。全过程没有写生产库。

网络钩子遇到 DNS 或连接调用会记日志并抛错，所有子进程继承该钩子（包括正文分级子进程）。因此 0 次尝试并非仅依据程序正常退出推断。标准迁移使用 `IW_FULLTEXT_FETCH=0`，正文步骤只做离线分级。

备份 SHA-256：`05dc938925daafe5b7a83489b3ea13f624763f40ce95a24873bf551428e1c925`。路径与完整执行参数见原始日志；备份自身留在忽略的 `.audit-runtime`，不提交数据库到 Git。

## 回归测试与边界

`test_v063_admission.py`、`test_v06_registry.py`、`test_v062_deployment.py` 联合运行：**56 passed，6 warnings，40.62 秒**，见 `evidence/deployment-registry-regression.log`。这些 warnings 为既有 FastAPI 生命周期接口弃用提示。

注册中心原测试要求空注册表，但原先复用全局测试库，新增合法来源夹具导致 144 与 141 的计数冲突。现为该模块使用独立临时 SQLite；141 条、109 机构、127 分组等原断言保持不变。部署版本断言从旧 0015 更新到当前 0017。

`setup.ps1` 安装依赖及可选连通性探测可能联网；“离线”结论特指已装依赖后的数据初始化/升级，不能解释为该安装器所有默认步骤均离线。数据初始化不应设置 `IW_FULLTEXT_FETCH=1`；真实补采由受控运行验收单独记录。
