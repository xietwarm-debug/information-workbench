# 独立验收证据

## 固定快照与自动测试

上轮独立复算 152 个证据哈希无差异，数据库备份 SHA-256 `656ad79439191a818a8fca9984de09cbf8f2c4f624690e1109dc1a12c87313ae`，27 项指标一致，12 主领域、132 条未分类同处该快照；业务 SHA 到最终 SHA 仅文档、证据、验收脚本变化。上轮独立运行研究工具 64 passed，前端生产构建成功。本轮 `python -m pytest backend/tests -q` 退出 0：593 passed、237 warnings、271.74 秒，见 `evidence/backend-independent.log`；警告包括弃用提示和可选 SOCKS 依赖提示。

`evidence/deployment-clean/result.json`：301 个源码及公共输入复制到隔离目录；390 来源均默认关闭；空库初始化、重复迁移零变更、70 行身份回滚重施、0013 降级构造的旧结构升级、备份恢复和再升级均通过，外键错误 0；24 个进程网络守卫、网络尝试 0。复用本机虚拟环境，不能将其解释为全新依赖离线安装。

## 核心阻断项

逐项见 `01_BLOCKING_DEFECT_RETEST.json`；原始安全脚本旧接口失败保存在 `docs/v0.6.3/evidence/original-retest/security_retest.log`，适配新版准入指纹及共享传输的脚本重跑输出在本审计 `evidence/original-retest/`。执行时仅改隔离路径及输出路径；额外 legacy 暂停实验将每日预算从 0 提至 5、单源从 1 提至 3，以便首跳后真正触发暂停，安全断言未降低：真实 execute_source → collector_runner 首跳 1 次、扣费 1、第二跳 0。适配脚本的旧无治理身份“正例”不会通过，改用另有治理身份的两机构正例，其独立数 2、熵 0.6931。原 22 项最终记录共 21 VERIFIED、1 PARTIAL；该数字是开发方报告而非对 22 项逐条重新认证。原台账 `01` 中 PENDING 为陈旧记录，`15` 是较新的交接。R2-01 仍 PARTIAL，107 候选隔离。

## 三项真实研究工作流

采集日志 `docs/v0.6.3/evidence/personal-trial-2-collection.json`、`personal-trial-3-collection.json` 和 `closeout-collection.json` 与快照逐项比对，不要求同一批次。2759 的 Microsoft Research 来源较早逐条 probe、准入和采集，2026-11-30 发布，2026-12-01 03:25:48 UTC 入库；feed 全文；是微软研究人员对其实验的原始发布文章，但不代表论文底层实验已另行验证。2760 由 OWID 于 2026-11-30 发布，12-01 09:50:22 UTC 入库；详情提取全文，是专业分析和估计，引用的底层统计未逐一独立核对。2762 是 Carbon Brief 2026-11-30 发布的独立专业分析及新闻，12-01 09:50:32 UTC 入库，feed 全文；未来政策影响是预测，不能当作已实施法规。最终批次记录预算 24、请求 16；三个来源的 probe 样本解析与 admission 成功，MHRA 未新增如实保留。

本轮以快照副本在 127.0.0.1:5173 使用 Playwright：22 项页面、筛选、分页及三项研究操作，三篇原始发布文章均实际打开，笔记保存及刷新一致，`evidence/browser-closeout/results.json`。浏览文章不等于独立核验引用的所有底层数据、论文或政策附件。对 2762 的一手误分类现场截图见 `evidence/secondary-in-primary-view.png`。

## 执行门禁

显式关闭调度和 registry 调度、JS、机会生成且清空 AI 密钥时，生产函数返回不运行、禁用或零导航；见 `evidence/disabled-gates.json`。但快照 AI 数据库开关为 true，带合成密钥且 IW_AI_ENABLED=false 时有效 enabled=true，见 F-02；未发实际模型请求。`IW_SCHEDULER` 默认 true，故启动时必须显式关闭。真实模型安全、JS 启用后的网络安全、长期容量均未验证。
