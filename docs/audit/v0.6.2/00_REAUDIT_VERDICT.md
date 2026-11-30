# v0.6.2 独立复审裁决

日期：2026-11-30（Asia/Shanghai）。固定代码：`f3d34c646bf8a27228acab6445b8a117c672a6ea`，复核远端仍相同。审计分支：`audit/v0.6.2-codex`。

**A：FAIL，当前版本不批准作为具有可靠采集、证据与信号能力的受控本机个人试用版本。B：FAIL，不批准数百来源长期无人值守。**

A的阻断不是视觉体验、JS未开启或规模未证明，而是支持的PATCH可绕过准入、legacy预算/暂停失守、未知身份计入独立证据、正文更新后保留已核实失效引文，以及干净部署失败。隔离副本的阅读和笔记诊断可以继续，但它不是发布试用批准。修复必要边界后可先复裁A，不要求为了A完成JS渲染或数百来源证明。

原22项：{'PARTIAL': 9, 'VERIFIED': 13}。逐项详见 [复验登记](01_ORIGINAL_DEFECT_RETEST.json)。新增路径及残留见 [问题登记](02_NEW_DEFECTS.json)，其中与原项有重叠，不把两张表简单相加。

| 原缺陷 | 本轮裁决 |
|---|---|
| CLAIM-01 | PARTIAL |
| R2-01 | PARTIAL |
| R2-02 | VERIFIED |
| AUD-COL-01 | VERIFIED |
| AUD-COL-02 | VERIFIED |
| AUD-COL-03 | VERIFIED |
| DEP-01 | PARTIAL |
| DEP-02 | VERIFIED |
| ID-01 | PARTIAL |
| ID-02 | VERIFIED |
| ID-03 | PARTIAL |
| SIG-01 | VERIFIED |
| SIG-02 | VERIFIED |
| SIG-03 | PARTIAL |
| SIG-04 | VERIFIED |
| AUD-SEC-01 | VERIFIED |
| AUD-SEC-02 | VERIFIED |
| AUD-SEC-03 | VERIFIED |
| AUD-ADM-01 | PARTIAL |
| AUD-SCH-01 | PARTIAL |
| AUD-SCH-02 | PARTIAL |
| UI-01 | VERIFIED |

积极结果：跨源认证头、有限响应体、JS禁用、RSS正文透传、历史补全公平性、短摘要补全、历史LIVE、否定句证伪、独立评议去重、研究/生产身份规则一致性均有复验依据；正常正例仍然可用，没有全关采集或全拒信号造绿。

完整后端 **549 passed / 3 failed / 6 errors**；研究工具 **64 passed**；前端构建成功。后端失败包含缺失身份迁移文件以及readability环境假设，不能沿用Harness的557通过。发布备份SHA256与27指标均一致；`1f4ee45→f3d34c6`仅manifest变更，不判SHA缺陷。

实际浏览器完成3条近期资料研究及笔记保存，另完成10个启用源+3个候选有限外网采样。一次正式调度入口取回3条，全部已有记录，不能声称完成3个新采集全链路任务。详细边界见 [个人试用验收](04_PERSONAL_TRIAL_ACCEPTANCE.md)。真实模型注入、启用JS后的浏览器安全、长期稳定性、生产规模容量均未证明。

本轮仅生成审计文件和隔离实验；未修改业务代码、未写生产数据库、未合并main。最小修复要求见 [Harness交接](05_HARNESS_FINAL_FIX_HANDOFF.md)。
