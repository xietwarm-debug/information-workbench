# v0.6.3 最终独立发布裁决

审计对象：`6eed3480d838bed70c4c6a5455a25e5e266f90b8`；业务固定 `40b3b9fd23ca9160f368f693abe75bd3f05a8ef1`。本地隔离工作树 `audit/v0.6.3-final`。未修改业务代码或生产数据库，未合并 main。

**A：FAIL。现阶段不能批准用户按交接说明开始受控个人试用。**实际可复现的数据可信度缺陷将独立政策分析放进“一手材料”视图，与本轮禁止把二手分析升级为一手证据的硬要求冲突。另有 AI 禁用配置不可靠：验收快照数据库内 AI 已启用，仅设置指南中的环境开关不能保证禁止模型调用。这不是因为缺少 200 个来源、JS 或真实模型验证而阻断。

**B：FAIL / 不批准数百来源长期无人值守。**长期容量、稳定性及无人值守没有验收，不能从 A 的结果外推。

## 阻断项与最小通过标准

1. **F-01 一手材料证据失真。** `GET /api/v1/articles/2762` 返回 `publisher_role=primary, is_primary_material=true`；`GET /api/v1/articles?q=right-wing%20victory%20in%20Spain&material_view=readable` 包含 2762；实际浏览器“可读一手材料”视图显示该 Carbon Brief 文章。该文是独立专业分析/新闻，对未来政策的预测不是已实施政策或官方法令；来源自己发布文章不等于它是一手政策原件。2760 同样属于 Our World in Data 的专业分析，不能把文章引用的底层统计直接视为已核验一手数据。详见 `evidence/primary-classification.json` 和 `evidence/secondary-in-primary-view.png`。`backend/app/api/common.py::material_fields` 将已知独立身份直接赋值为 `is_primary_material`，列表按该字段筛选。最小修复：明确区分发布者身份、材料角色和具体主张的证据层级，未知或二手分析不能默认归入一手原件；保留可读的专业分析与可追溯原文。通过标准：2762 与同类分析不再被标记或筛为政策一手原件；原始法规、官方公告及原论文正例仍可进入一手视图；分页、计数和证据消费者口径一致，逐项覆盖正反例。
2. **F-02 AI 禁用开关与交接不符。** 验收快照 `app_settings.ai.enabled=true`；隔离副本设置 `IW_AI_ENABLED=false` 并注入无效合成密钥，`ai_runtime_config()` 返回 `enabled=true`（`evidence/ai-gate-check.json`）。生产 `analysis/client.py` 依赖此结果；没有发送真实模型请求。`settings_service.py` 允许数据库值覆盖环境默认，指南仅要求 `IW_AI_ENABLED=false`，并未保证清除已有密钥。空密钥时有效配置关闭（`evidence/disabled-gates.json`），可作为额外防线，但不能把环境开关当硬门禁。最小修复：使明确的禁用开关在实际调用路径优先且不可被数据库启用覆盖，或交付并验证同等强度的受控启动隔离方案；通过标准是在数据库 enabled=true 且存在测试密钥时，正式模型调用路径拒绝并保持网络请求数为零，同时启用场景须另行安全验收。

其他结果：后端 593 项和研究工具 64 项通过、前端构建通过；干净部署、旧结构升级、回滚恢复通过；浏览器阅读与保存刷新通过。152 哈希、快照哈希、27 指标、12 领域及 132 未分类复算一致。细节和限制见其他交付文件。原台账的 `PENDING_FINAL_RETEST` 为滞后字段；最终开发记录 `15_FINAL_ORIGINAL_DEFECT_RETEST.json` 报 21 VERIFIED / R2-01 PARTIAL，本审计并未把这 21 个状态自动当作独立通过。R2-01 和 107 候选继续隔离，单独不阻断 A。
