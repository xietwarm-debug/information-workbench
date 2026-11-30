# 运行与部署证据

## 固定环境与快照

- 代码：f3d34c646bf8a27228acab6445b8a117c672a6ea。原基线e7a4ead205daf439e319abe4fb0b69216fd6cd18；上一轮报告位于同级information-workbench-audit/docs/audit/v0.6.1。
- 所有写操作在本审计克隆的`.audit-runtime`或临时测试目录。运行库/发布库通过SQLite只读连接备份，浏览器服务仅绑定127.0.0.1:8099，IW_SCHEDULER=false、AI=false、JS=false。
- Python及完整依赖：[release-snapshot.json](evidence/release-snapshot.json)、[pip-freeze.txt](evidence/pip-freeze.txt)。Node25.2.1、npm11.6.2。没有将凭据或.env纳入证据。
- 发布快照SHA256：33403bc099876ef288f1a83daf932ccac971b6280b99f21d866a1737b7d3f368。27项指标独立复算全部一致；原始快照与浏览器笔记副本分开，不拿修改后的副本冒充发布快照。
- `scripts/snapshot_verify.py`重算27指标并绑定本轮测试日志。首轮独立复算见manifest_independent.json；最终统一记录见release-snapshot.json。两项定义未在旧manifest明列，但可从make_release_manifest/service代码追踪，未因此否定所有指标。

## 完整检查

| 检查 | 实测 | 证据 |
|---|---|---|
| 后端完整pytest | 549通过、3失败、6错误，138.57秒 | backend-tests.log |
| 研究工具pytest | 64通过 | research-tests.log |
| npm ci / frontend build | 成功 | npm-install.log / frontend-build.log |
| 空库导入 | 390来源，0启用 | deploy_empty_0/1.log |
| 空库标准迁移 | 缺失identity_rekey.json，退出1 | deploy_empty_2.log |
| 旧库升级 | 同一缺失文件阻断 | deploy_upgrade_2.log |
| 标准重复迁移、identity回滚重施 | 未通过，完整测试显示失败 | backend-tests.log |
| 单独离线分级及重复 | 2758条NULL全部回填，重复分布不变，socket连接尝试0 | offline-diagnostic.json |
| 当前运行/发布库schema | 0015 | manifest_independent.json |

离线诊断故意跳过缺失的identity_rekey，只验证schema/domain/fulltext；不能替代完整标准安装。setup的pip/npm属于预期依赖安装网络；默认适配器--test是明确联网步骤，离线环境应有已缓存依赖并SkipProbe。当前缺失迁移输入必须首先解决，不能靠开发机隐藏数据通过。

## 安全、准入、调度

`security_retest.py`使用真实生产服务和MockTransport。认证头同源保留、跨源/降级移除；200/404/gzip错误响应存储均不超过1024B；JS两层禁用0导航。原生预算1允许1次、预算3允许3次请求；原生暂停后不发下一跳。

反例：普通PATCH同请求启用并改变角色/robots状态，audit_mutate被实际claim_due认领且执行器进入适配器。legacy真实run_one路径在daily=0仍请求两次且暂停后继续跳转。probe声明2却发生4次，见security_raw.json。

升级表物理enabled默认1仍存在。直接SQL插入启用属于越过支持接口的管理风险，本身不作为新本机试用阻断；支持PATCH反例与其严格区分。空库导入明确0启用。批量脚本调用admit，原反例的直接候选启用被拒；但最终调度仍缺完整准入校验，因此不能据此宣称全部入口闭环。

DNS/HTTPS及认证/资源约束的确定性回归包含在完整后端测试中；没有开展外网攻击或真实凭据泄漏测试。真实JS浏览器安全与恶意PDF进程资源耗尽仍NOT_TESTED。

## 身份、正文与信号

identity_signal_results.json保留旧失败反例与正例；identity_collection_advanced.json覆盖版本化、FTS、重复引文、短引文、失效信号链接、熵接线、未知身份和伪造出处。唯一引文正确重定位，FTS更新，旧正文/时间/身份快照保留；短引文和SignalEvidenceLink未降级构成阻断。

当前8个同名跨org主体没有启用来源（release-snapshot.json）。70处旧融合与运行库org差异是历史修复差异，不能直接当成信号污染实证；待复核关系的语义没有全部人工闭环。真正已复现的风险是未知legacy身份仍计独立，以及detector一对多JOIN错归；因此不得宣称身份全链安全。

LIVE默认真实时钟屏蔽历史，正常近期候选仍产生。as_of用于受控测试，历史/实时生产模式不得混报。字符串注入只证明确定性管线行为；health显示审计服务模型未配置，真实LLM测试NOT_TESTED，模型调用/费用0。

## 真实网络与规模边界

live-network.json逐源记录UTC、URL、状态、条目日期、请求计数与耗时。10个启用来源均取得200，3个候选中Hugging Face失败，另2个200；这些是适配器采样，不等于准入或全链验收。日期明显陈旧的条目只作采集结果，不称近期情报。

round2-independent.json：107行、严格52字段、19个GitHub Atom记录；TensorRT取10条。OCDS原样模板请求400不判端点错误，替换真实时间参数后200并取2条、含next游标；未继续翻页。脚本曾执行两轮，累计GitHub2次、OCDS3次，均为受控低量。

live-tick.json为真实调度入口、准入通过、并发1/认领1、单源预算3、max_items3，MS Research取3条、约1.422秒，文章总数2758不变。注入daily对象只用于claim，执行器另取默认daily，故输出注入对象used=0不能当真实请求0；真实http_attempts=1。此证据不支持全局预算已经彻底证明。

50/100/200不做真实源压测。本轮没有重跑容量测试；此前受控结果仍MEASURED_BUT_INCONCLUSIVE，不批准生产容量或无人值守。多日稳定性NOT_TESTED。
