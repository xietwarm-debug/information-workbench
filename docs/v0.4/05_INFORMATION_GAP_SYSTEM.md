# 05 信息缺口系统（§08）

## 1. 11 类缺口（规则化识别，确定性可审计）

| 类型 | 触发条件 |
|---|---|
| MISSING_PRIMARY_SOURCE | 事件没有 PRIMARY 关系证据（只有二次转述） |
| MISSING_DATE | `occurred_precision == UNKNOWN` |
| MISSING_INDEPENDENT_EVIDENCE | 独立原始材料 < 2 |
| CONFLICTING_CLAIMS | 存在 `status=DISPUTED` 的主张 |
| MISSING_DETAIL | 存在 `SOURCE_CLAIM / INSUFFICIENT_EVIDENCE` 主张 |
| MISSING_FOLLOWUP | 无实质进展记录 |
| MISSING_ACTOR_RESPONSE | 多参与方但无直接表态 |
| MISSING_IMPACT_EVIDENCE | 无 `NEW_IMPACT` 类进展 |
| UNCERTAIN_STATUS | 状态为 EMERGING/MONITORING |
| MISSING_DOCUMENT | 无 PDF/报告/数据集类材料 |
| COVERAGE_GAP | 预留（主题级覆盖不足，v0.5 用） |

## 2. 缺口记录

每条含：`gap_id`（稳定哈希）、事件、描述、**为什么重要**、已有证据、已尝试搜索（`attempts`）、
优先级（1–4）、建议信源、状态、最近搜索时间、解决证据文章。

## 3. 状态机

`OPEN → SEARCHING → PARTIALLY_RESOLVED / RESOLVED / CONFLICT_REMAINS /
NOT_PUBLICLY_AVAILABLE / ACCESS_RESTRICTED / UNRESOLVABLE_WITHIN_BUDGET`

**不允许把"没搜到"当"不存在"**：搜不到只能进入 `NOT_PUBLICLY_AVAILABLE` 或
`UNRESOLVABLE_WITHIN_BUDGET`，并保留尝试记录；`RESOLVED` 必须绑定具体文章。

## 4. 幂等

同一 `(event_id, gap_type, key)` 只保留一条；重复分析只刷新描述与优先级，
**不覆盖已解决状态与尝试记录**。
