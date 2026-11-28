# 00 v0.2.2 升级总结：AI 接通与质量验收

> 一句话：**这一版把 AI 真的接通了，并用 200 条冻结评测集量化了它的真实水平**。
> 分类准确率从纯规则的 53.5% 提到 **78.5%**，内容类型从 42.0% 提到 **80.0%**；
> 顺手修掉了 4 个真实缺陷（凭据外发、L3 永远调度不到、规则覆盖 AI 结果、推理模型空输出）。

---

## 1. 十个任务逐条对照

| # | 任务 | 状态 | 关键证据 |
|---|---|---|---|
| 1 | 修复 `ai_eval.py` 凭据安全 | **已完成** | 本机白名单 + 远程需 `--allow-remote`；测试 `test_probe_never_sends_key_to_remote` 断言公网地址收不到 `Authorization` 头 |
| 2 | 接通本地反代、确认可用模型 | **已完成** | `127.0.0.1:7863/v1` 返回 **20 个模型**；凭据只在 `.env`；`evidence/v0.2.2/ai_setup.json` |
| 3 | 修复 L2/L3 自动调度 | **已完成** | 新增 `pick_l2_queue/pick_l3_queue/auto_run`；实测 `l2 analyzed 6 / l3 analyzed 2`，`l3_queue` 从 0 → 46 |
| 4 | 分离 L2/L3 缓存、版本、状态 | **已完成** | 新表 `article_analysis_stage`（迁移 0005），每个 (article, stage) 独立 status/model/prompt_version/content_hash/tokens/credits/error |
| 5 | 防规则覆盖 AI 结果 | **已完成** | `ai_verified` + `ai_fields_locked`；`assess_article_id/reprocess` 逐字段跳过；2 个测试覆盖 |
| 6 | 200 条冻结集真实评测（报告分母） | **已完成** | 579 次 L2 调用；每项指标都标 `分子/分母`；正文缺失与失效样本如实计入/记录 |
| 7 | ≥2 模型比较并选型 | **已完成** | 4 个模型参评（deepseek-v4-flash / mimo-v2.6-pro / glm-5.3-flash / deepseek-v4-pro），选 flash 作为四个任务的主力 |
| 8 | 真实摘要/重要性/日报 + 逐条核查 | **已完成** | 64 篇真实文章有 AI 结论（24 篇到 L3），2 天 AI 简报；`ai_audit` 逐条核查：**0 篇数字编造**、引用逐字 95.8% |
| 9 | 回归测试 + 真实成本/失败记录 | **已完成** | 45 项测试全绿；累计 **175.1 credits / 886 次调用**（90 次失败明细可查）；7 类失败逐条记录 |
| 10 | 交付源码/报告/截图/已知问题 | **已完成** | `information-workbench-v0.2.2.zip`、`docs/v0.2.2/` 8 份文档、`evidence/v0.2.2/` 原始数据与 6 张截图 |

## 2. 最重要的数字（全部真实、可复跑）

| 指标 | v0.2.1（纯规则） | v0.2.2（真实模型） | 说明 |
|---|---|---|---|
| 领域一级准确率 | 53.5% | **78.5%**（157/200） | deepseek-v4-flash；mimo 80.3% 但类型更差 |
| 内容类型准确率 | 42.0% | **80.0%**（160/200） | 12 类内容类型 |
| 价值层级（严格/相邻） | 32.5% / 71.5% | **75.0% / 79.2%**（24 条子集） | L3 七维评分 |
| 中文标题产出 | — | **100%**（200/200），全部含中文 | |
| 标题/摘要数字保真 | — | **100% / 100%** | 每个数字都能由原文解释 |
| 关键事实数字保真 | — | **98.0%**（570/582 条事实） | 12 条含无法追溯数字 |
| 引用逐字可核对 | — | 95.8%（69/72）；修提示词后 8 篇复验 **100%** | 审计发现并修复 |
| 单篇成本 | — | L2 **0.191** + L3 **0.370** credits | 反代 `usage.credit` 实测 |
| 单篇时延 | — | L2 6.0 s / L3 11.8 s（P50） | |
| 累计消耗 | — | **175.1 credits / 886 次调用**（含 90 次失败重试） | 预算 1 500 credits/日 |

## 3. 修掉的四个真实缺陷

1. **凭据外发**：`ai_eval.py` 的候选地址含 `https://api.openai.com/v1`，配置密钥后探测会把
   Bearer 令牌发给第三方。→ 本机白名单 + 远程显式开关 + 审计字段。
2. **L3 永远调度不到**：L2 成功后 `processing_status=ANALYZED`，而 L3 的候选选择条件也只认 `NEW`
   → 深度分析在 v0.2.1 里**从未自动执行**。→ 改为按 `(stage,status)` 选队列。
3. **规则覆盖 AI**：`reprocess --all` 会把 AI 判定改回规则判定。→ 字段锁 + 2 个回归测试。
4. **推理模型空输出**：`max_tokens=700` 时 `content` 为空、`finish_reason=length`
   （reasoning 吃掉全部预算）。→ 自动放大预算 + 去掉 `response_format` 重试 + 记录 `reasoning_tokens`。

## 4. 选型结论（任务 7）

| 任务 | 选定模型 | 依据 |
|---|---|---|
| 分类（领域+类型） | `cn:deepseek-v4-flash` | 两项均值最高（79.25%），且 200/200 全部合法 JSON |
| 翻译（中文标题） | `cn:deepseek-v4-flash` | 三者都是 100% 产出、数字保真 100%；无需另设模型 |
| 摘要（一句话+事实） | `cn:deepseek-v4-flash` | 事实数字保真 98.0%，摘要 100% |
| 重要性判断（L3） | `cn:deepseek-v4-flash` | 严格 75.0%/相邻 79.2%，引用落地 83.3%，成本仅为 pro 的 1/3.2 |

弃用理由：`deepseek-v4-pro` 贵 3.2 倍、慢 2.5 倍，严格准确率相同但引用更差；
`glm-5.3-flash` 便宜 7 倍但领域只有 57.7%（与规则同档）；
`mimo-v2.6-pro` 领域最强（80.3%）但类型只有 68.6%、L3 只有 58.3%。

## 5. 交付物

```
docs/v0.2.2/
  00_UPGRADE_SUMMARY.md                本文件
  01_AI_ACCESS_AND_SECURITY.md         凭据安全修复 + 接入步骤 + 20 个模型清单
  02_SCHEDULING_AND_STAGE_SEPARATION.md L3 饥饿修复 + 阶段表 + 字段锁
  03_MODEL_EVALUATION_200.md           200 条真实评测（含分母与失败分析）
  04_MODEL_COMPARISON.md               4 模型横向比较与选型
  05_REAL_OUTPUT_AND_GROUNDING_AUDIT.md 真实产出样例 + 逐条原文依据核查
  06_REGRESSION_AND_COST.md            回归测试 + 真实成本 + 失败记录
  07_KNOWN_ISSUES.md                   未达标项与下一步
  08_USER_GUIDE_AI.md                  怎么用/怎么配/花多少钱
evidence/v0.2.2/
  ai_setup.json                        接通探测记录（不含密钥）
  ai_benchmark_summary.json            652 条记录的汇总指标
  ai_benchmark_raw_*.jsonl             逐条原始记录（tokens/credits/latency/错误）
  ai_audit_production.json             64 篇的原文依据核查明细
  production_run_batch1|batch2.json    生产批次与覆盖率
  ai_briefs.json                       两天的 AI 简报（含窗口与叙事）
  screenshots/*.png                    6 张真实界面截图
```

## 6. 怎么复跑（三条命令）

```powershell
python scripts\ai_setup.py --probe                    # 确认模型可用（只发往本机）
python scripts\ai_benchmark.py --report               # 复现 200 条评测全部指标
python scripts\ai_audit.py --label production         # 复现原文依据核查
```

## 7. 仍然没有做到的

- 领域 78.5%（目标 90%）；内容类型 80.0%（目标 90%）；
- L3 只覆盖 24/64 篇，队列还有 40 条未消化；
- 引用逐字只在 8 篇上复验过（全量 24 篇待复验）；
- 前端没有新增 AI 专属页面（沿用 v0.2.1 界面）；
- Docker 镜像仍未构建。

这些都在 `07_KNOWN_ISSUES.md` 里给出了原因与下一步。
