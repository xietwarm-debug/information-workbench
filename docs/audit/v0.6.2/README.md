# 独立复审证据包

先读 `00_REAUDIT_VERDICT.md`。本包审计固定代码 `f3d34c646bf8a27228acab6445b8a117c672a6ea`；提交本包的Git提交只新增审计产物，不能与被审计代码SHA混淆。

七项指定交付物均在本目录。`evidence/`保存实际输出及浏览器DOM/截图；`scripts/`保存独立反例。`artifact_manifest.json`按字节绑定所有文件，`.gitattributes`避免Git换行转换改变哈希。大数据库留在本机隔离目录，不提交个人数据库；发布备份路径/哈希见release-snapshot.json。

## 重跑

使用backend requirements及evidence/pip-freeze.txt标注的环境。脚本从自身路径推导仓库。**不要将IW_DB_PATH指向生产库。**

```powershell
$py = 'E:\Work\Knowledge-OS\information-workbench-audit\.audit-venv\Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'
& $py docs/audit/v0.6.2/scripts/security_retest.py
& $py docs/audit/v0.6.2/scripts/original_identity_retest.py
& $py docs/audit/v0.6.2/scripts/identity_collection_advanced.py
```

安全/身份脚本使用受控合成数据库和网络替身，不代表真实模型测试。original_identity_retest的runtime部分需要只读副本`.audit-runtime/readonly_copy_workbench.db`；snapshot_verify还需要`.audit-runtime/manifest_snapshot.db`。副本均由SQLite只读连接的backup取得，不能只复制正在写入的WAL主文件。

部署脚本deploy_independent.py在`.audit-runtime/empty.db`和`upgrade.db`工作；第一次运行前应分别准备空库和旧版本备份副本。它保留标准命令的失败并停止，不自动从开发机补迁移数据。offline_verify.py单独复制副本、清空分级、运行两次离线分级；sitecustomize只在IW_AUDIT_NETBLOCK_LOG显式设置时拦截网络。`deployment-generated/`保留脚本产生的迁移记录，仓库既有research报告已恢复，避免测试输出混进被审计代码。

UI脚本依赖隔离服务127.0.0.1:8099及ui.db，不会自动启动生产服务。live_network.py、live_tick.py、round2_independent.py会真实联网，不应无预算循环执行；本轮调用次数和边界见03报告。live_tick通过直接调用正式调度tick入口验收，不证明周期运行持续稳定。

完整检查的命令口径：

```powershell
$env:PYTHONPATH = 'backend'
$env:IW_DB_PATH = '<隔离测试数据库>'
& $py -m pytest backend/tests -q
# research/v0.6/source_engineering 目录，PYTHONPATH=src
& $py -m pytest tests -q
# frontend 目录
npm ci --no-audit --no-fund
npm run build
```

最终测试数字直接来自原始日志。后端尚未通过，因此本包不会提供“全部通过”的安装脚本或放行建议。3个研究操作的完整时间没有全部保存；记录中的片段时间不是完整用户任务耗时，详见04报告。
