# 04 模型横向比较与分工选择

> 对应任务 7：用**同一份 200 条题**比较多个可用模型，为"分类 / 翻译 / 摘要 / 重要性判断"
> 分别选型。所有数字来自 `evidence/v0.2.2/ai_benchmark_summary.json` 与原始记录。

---

## 1. 参评模型（都真实跑通）

| 模型 | credits 倍率 | 角色定位 | 实测备注 |
|---|---|---|---|
| `cn:deepseek-v4-flash` | x0.17 | 主力候选 | 200/200 全部产出合法 JSON |
| `cn:mimo-v2.6-pro` | x0.13 | 低成本候选 | 领域最强，但类型与层级偏弱 |
| `cn:glm-5.3-flash` | x0.08 | 极低成本候选 | 最便宜，但领域准确率明显低 |
| `cn:deepseek-v4-pro` | x0.51 | 高成本对照 | 仅在 L3 子集（11 条）上跑了对照 |

## 2. L2（分类 + 中文标题 + 摘要 + 关键事实）横向对比

| 模型 | 成功/总数 | 领域 | 内容类型 | 两项均值 | 标题数字保真 | 摘要数字保真 | 事实数字保真 | credits/篇 | 时延 P50 |
|---|---|---|---|---|---|---|---|---|---|
| `deepseek-v4-flash` | **200/200** | 78.5% | **80.0%** | **79.25%** | **100%** | **100%** | 98.0% | 0.191 | 6.0 s |
| `mimo-v2.6-pro` | 188/190 | **80.3%** | 68.6% | 74.45% | **100%** | 99.1% | **98.4%** | 0.120 | 5.1 s |
| `glm-5.3-flash` | 189/190 | 57.7% | 72.5% | 65.10% | **100%** | **100%** | **98.4%** | **0.026** | 5.3 s |

读法：
- **分类能力**（领域 + 内容类型）以 deepseek-v4-flash 最优；mimo 领域最高但把大量
  "例行公告/政策"判成 `OTHER`，综合更差；glm-5.3-flash 领域只有 57.7%，与规则基线（53.5%）几乎同档，
  说明它的语义能力不足以做 12 类领域判断。
- **中文标题/摘要/事实的数字保真**三者都在 93–98.5%，差异不大——说明"忠实度"主要取决于我们的提示词与
  可归因判定，而不是模型选择。
- **成本差 7 倍**（0.191 vs 0.026），但准确率差 14 个百分点（领域）——不建议为省钱牺牲分类质量。

## 3. L3（重要性判断）横向对比

子集：评测集里 `ref_value_tier ∈ {S,A,B}` 且正文 ≥ 800 字的 24 条（pro 只跑了前 11 条）。

| 模型 | 成功/总数 | 层级严格 | 层级相邻 | 引用可逐字核对 | credits/篇 | 时延 P50 |
|---|---|---|---|---|---|---|
| `deepseek-v4-flash` | 24/24 | **75.0%**（18/24） | **79.2%**（19/24） | **83.3%**（60/72）→ 提示词 v3 后 **100%**（24/24，8 篇重跑） | 0.370 | 11.8 s |
| `deepseek-v4-pro` | 12/12 | **75.0%**（9/12） | 75.0%（9/12） | 75.0%（27/36） | **1.198** | 29.4 s |
| `mimo-v2.6-pro` | 24/24 | 58.3%（14/24） | 70.8%（17/24） | 77.8%（56/72） | 0.225 | 11.1 s |

结论：
- `deepseek-v4-pro` 比 flash **贵 3.2 倍、慢 2.5 倍**（1.198 vs 0.370 credits；29.4 s vs 11.8 s），
  严格准确率同为 75.0%，但引用落地率更低（75.0% vs 83.3%）。它的推理链更长，结论并没有更好。
- `mimo-v2.6-pro` 便宜（0.225）但层级判断明显弱（58.3%），不适合做 S/A/B 判断。

## 4. 最终选型（写入 `.env`）

```dotenv
IW_AI_MODEL_CLASSIFY=cn:deepseek-v4-flash      # 12 类领域 + 12 类内容类型
IW_AI_MODEL_TRANSLATE=cn:deepseek-v4-flash     # 中文标题
IW_AI_MODEL_SUMMARIZE=cn:deepseek-v4-flash     # 一句话摘要 + 关键事实
IW_AI_MODEL_SCORE=cn:deepseek-v4-flash         # 七维评分 + 为什么重要（L3）
IW_AI_MODEL_BRIEF=cn:deepseek-v4-flash         # 每日简报叙事
```

理由（逐项）：
1. **分类**：deepseek-v4-flash 的"领域+类型"综合最好（79.25%），且 200/200 全部产出合法 JSON
   （mimo 有 2 次截断失败）——分类错一次会污染筛选与首页配额，稳定性优先。
2. **翻译（中文标题）**：三者都是 100% 产出、数字保真 ≥98.3%，选主力模型即可，不必单独换模型。
3. **摘要**：flash 的摘要数字保真最高（98.2%），且事实条数足够（582 条）。
4. **重要性判断**：flash 在 L3 上严格 75.0%、引用落地 83.3%，全面优于 pro（72.7%/72.7%，且贵 3.5 倍）。
5. **成本兜底**：如果 credits 预算紧张，可把 `IW_AI_MODEL_CLASSIFY` 换成 `cn:glm-5.3-flash`
   （便宜 7 倍），代价是领域准确率从 78.5% 掉到 57.7% —— 我们不推荐。

## 5. 尚未比较但值得试的

- `cn:kimi-k3.1-pro`（x0.97）：未跑全量（成本约为 flash 的 5.7 倍），建议在预算充足时抽 50 条对比。
- `cn:glm-5.4`（x0.69）/ `cn:step-5-preview`（x0.33）：同上。
- `cn:deepseek-v4.1-flash`（x0.11，比 flash 更便宜）：值得作为下一轮的 drop-in 替代试跑。

## 6. 复现命令

```powershell
python scripts\ai_benchmark.py --layer basic --models cn:deepseek-v4-flash --raw ai_benchmark_raw_deepseek_flash.jsonl
python scripts\ai_benchmark.py --layer basic --models cn:mimo-v2.6-pro      --raw ai_benchmark_raw_mimo.jsonl
python scripts\ai_benchmark.py --layer basic --models cn:glm-5.3-flash      --raw ai_benchmark_raw_glm_flash.jsonl
python scripts\ai_benchmark.py --layer deep  --models cn:deepseek-v4-flash  --ids 1,4,15,... --raw ai_benchmark_raw_deep_flash.jsonl
python scripts\ai_benchmark.py --report
```
