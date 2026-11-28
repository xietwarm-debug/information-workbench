# 09 证据评估与交叉验证（§14）

## 1. 不直接覆盖事实

新材料入库后必须过 **证据判断**（`loop.judge_evidence`），6 个维度：

`relation`（SAME_EVENT/RELATED_EVENT/DIFFERENT/UNCERTAIN）、
`is_primary_source`、`is_independent`、`contribution`（11 类）、
`resolved_gaps`、`new_facts`、`conflicts_with`、`reason`、`confidence`。

**只有 `SAME_EVENT`** 才挂到目标事件；`RELATED_EVENT` 保持独立文章；
`DIFFERENT/UNCERTAIN` 不挂（避免强制归类）。

## 2. 证据矩阵

每条重要主张落 `event_claims`：主张内容 / 提出者 / 支持材料 / 反驳材料 /
独立证据组（`source_identity`）/ 证据时间 / 验证状态 / 不确定性。

状态更新规则（v0.4 强化）：
- `CORROBORATED` 必须来自 **≥2 个不同原始材料**（同机构两篇不算）；
- 读取路径（档案/导出）也会再校验一次，历史脏数据被降级为 `SOURCE_CLAIM`；
- 官方声明只证明"该机构这样说了"；企业承诺/性能宣传/预测保留 `PLAN/OPINION` 性质；
- **没找到反证 ≠ 已证明**：只停留在 `SOURCE_CLAIM`。

## 3. 实测

- 生产库：124 条主张，**100% 带可回溯证据**；`CORROBORATED` 0 条（无真正独立佐证时宁可不标）；
- 主动研究新增证据：见 `15_REAL_EVENT_EXPERIMENTS.md`。
