# research/v0.6.1/fusion — 融合层（我方 141 × Gemini 251）

融合层把 v0.6 的 141 条实验性验证来源与 Gemini 交付的 251 条（44 字段）来源合并成一份**可溯源、冲突可见**的登记表，而非简单拼接。

## 文件

| 文件 | 说明 |
|---|---|
| `mapping_spec.json` | 44 个 Gemini 字段的逐字段映射规格（目标字段 / 变换 / lossy / 未知值表示 / 设计理由）。由 `fuse.py::MAPPING` 生成，是机器权威版 |
| `fuse.py` | 全流程实现：规范化 → 字段映射 → 身份解析 → 去重 → 装配 → 冲突 → 统计 → 队列 |
| `verify.py` | 独立复核脚本：我方 141 条是否原样保留、251 条上游是否全部被吸收、`provider_payload` 是否与 `gemini_raw` 逐字一致 |
| `out/merged_registry.json` | 融合结果 390 条（v0.6 schema 核心字段 + 融合扩展：`provenance` / `provider_payload` / `provider_identity` / `provider_group_hint`） |
| `out/merged_registry.csv` | 扁平视图（provenance 摘要列；**不含** `provider_payload`，以 JSON 为准） |
| `out/fusion_stats.json` | 全部统计（前后计数、分域、分 provider、去重、冲突、独立性口径对比、校验结果、输入哈希） |
| `out/review_queue.csv` | 人工审核队列（kind / records / evidence / suggested_action / reviewer / decision） |
| `out/dropped_or_unmapped.json` | 无法映射清单（目标为空）+ 每个字段的处置结论 + 枚举降级明细 |
| `out/input_hashes.json` | 输入文件 SHA256 |
| `docs/v0.6.1/02_SCHEMA_MAPPING_AND_DEDUPLICATION.md` | 中文规范文档（§0–§10，含 44 行映射全表与全部实测数字） |

## 复现

```powershell
$env:PYTHONPATH = "research/v0.6/source_engineering/src"
E:\Work\search\_work\venvs\v06\Scripts\python.exe -X utf8 research\v0.6.1\fusion\fuse.py
# 重新生成映射规格 / 文档用 Markdown 表格
... fuse.py --emit-spec
... fuse.py --emit-doc-table
```

输入只读；输出确定性（同输入连续两次运行 `merged_registry.json` 哈希一致，仅在 `fusion_stats.generated_at` 上有时间戳差异）。

## 关键约定

- **ID 一律我方重算**：`source_id_for` / `organization_id_for` / `publisher_id_for` / `source_group_id_for` 全部复用 `se_v06.registry`，Gemini 的 `source_id` 仅作为 `provenance.provider_record_id` 与 payload。
- **`source_group_id` 不采用上游值**：Gemini 的 group 是主题分组（18 个横跨多 org），已降级为 `provider_group_hint`。
- **低置信不合并**：`conf ≥ 0.90` 且有独立佐证才自动采纳我方身份，其余进 `review_queue.csv`；`0.70` 以下不成立候选。
- **不静默丢字段**：25 个 lossy 字段的原始值都在 `provider_payload`（完整 44 字段），逐个在 `dropped_or_unmapped.json` 说明原因。
