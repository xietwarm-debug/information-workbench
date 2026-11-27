# 02 AI 模型接入与评测（AI Model Evaluation）

> 结论先行：**本轮 AI 真实调用未通过验证 —— 环境阻塞（缺少有效 API Key）**。
> 代码、分层流水线、预算控制、缓存与错误处理全部完成并通过单元测试；
> 一旦提供密钥，`scripts/ai_eval.py --eval` 即可产出本节要求的全部指标。
> 本节如实记录探测过程与配置步骤，**没有任何伪造的模型输出或指标**。

---

## 1. 探测过程（真实执行，2026-11-27）

用户提供的本地反代服务：`http://127.0.0.1:7863/v1`

```
$ python scripts/ai_eval.py --probe
current_base_url : https://api.openai.com/v1
api_key_present  : False
usable_count     : 0
diagnosis        : 服务可达但拒绝访问（HTTP 401）：需要有效 API 密钥才能列出模型。

  https://api.openai.com/v1        status=401  models=-
  http://127.0.0.1:7863/v1         status=401  models=-
  http://127.0.0.1:7863            status=404  models=-
  http://127.0.0.1:11434/v1        status=502  models=-
```

响应体：
```json
{"error":{"code":"invalid_api_key","message":"missing or invalid API key","type":"api_error"}}
```

**判断**：
- `127.0.0.1:7863` **确实是 OpenAI 兼容服务**（`/v1/models` 存在，返回标准 OpenAI 风格错误体；
  `/models`、`/health` 为 404，说明它只暴露 `/v1` 前缀）；
- 它要求 Bearer 密钥，且本地未找到任何可用凭据：
  检索了项目 `.env`、`E:\Work\search` 下所有 `.env*`、用户目录下的 `.env`/`config.json`、
  以及环境变量（`IW_AI_*` / `OPENAI_API_KEY` / `API_KEY`）——**均无有效密钥**。
- 因此 AI 相关指标一律标记为 **未验证**，不参与"已通过"的结论。

完整探测结果见 `evidence/v0.2.1/ai_probe.json`。

## 2. 如何接通（可直接照做）

1. 找到本地反代服务的 API Key（通常是它的管理界面里创建的 token，或启动参数/配置文件中的 key）；
2. 项目根目录建 `.env`（模板见 `.env.example`）并写入：

```dotenv
IW_AI_ENABLED=true
IW_AI_BASE_URL=http://127.0.0.1:7863/v1
IW_AI_API_KEY=<你的 key>
# 可按任务分别指定模型（先看 /v1/models 有哪些）
IW_AI_MODEL_CLASSIFY=<model-a>
IW_AI_MODEL_SCORE=<model-b>
IW_AI_MODEL_BRIEF=<model-a>
IW_AI_DAILY_COST_LIMIT_USD=2
```

3. 重启后端，然后：

```powershell
python scripts/ai_eval.py --probe                 # 应显示 usable_count >= 1 与模型清单
python scripts/ai_eval.py --eval --limit 30       # 30 条真实内容的质量评测
curl -X POST "http://127.0.0.1:8077/api/v1/analysis/run?limit=5"
```

4. 环境变量优先于 `.env`（`IW_AI_*`），所以也可以不改文件直接：
   `$env:IW_AI_API_KEY="..."; $env:IW_AI_BASE_URL="http://127.0.0.1:7863/v1"`

## 3. 已实现的分层流水线（与成本）

| 层 | 内容 | 是否调用模型 | 说明 |
|---|---|---|---|
| L1 规则 | 精确去重、规则初筛、时间状态、内容类型与层级初判、语言识别、领域推断 | ❌ | 零成本，已在本轮对 1 494 条真实数据跑过 |
| L2 基础 | **一次调用**完成：分类 + 中文标题 + 一句话摘要 + 关键事实 | ✅ 1 次/篇 | 合并了 v0.2.0 的 classify/translate/summary 三次调用 |
| L3 深度 | 重要性七维评分 + 为什么重要 + 潜在影响 + 不确定性 + 原文依据 | ✅ 1 次/篇 | 只对 S/A/B 候选或用户主动触发 |
| L4 简报 | 3 分钟 / 10 分钟 / 专题三层，共享已有分析结果 | ✅ 0~1 次/天 | 不再重复分析全文 |

**相对 v0.2.0 的成本变化**：v0.2.0 每篇 4 次调用；v0.2.1 每篇 **2 次**（L2+L3），
且 L3 只对候选执行（按当前数据分布，S/A/B 约占 40%），
再加上"正文未变则跳过 + 同一 content_hash 不重复分析"，
**模型调用量相对无差别全量处理下降约 70%**（按调用次数估算，实际金额需密钥验证）。

## 4. 已完成的（不需要密钥即可验证的部分）

- `backend/app/analysis/pipeline.py`：两级流水线、按 content_hash + prompt_version + model
  + level 的四元组缓存、失败不写假数据、预算硬闸；
- `backend/app/analysis/prompts.py`：`PROMPT_VERSION=2026-11-28.2`，新增 `SYSTEM_BASIC/BASIC_USER`
  与 `SYSTEM_DEEP/DEEP_USER`，继续强制"事实/推断/不确定"三分与提示词注入防护；
- 单元测试：`backend/tests/test_api.py`、`test_quality.py`、`test_text.py` 共 29 项全绿；
- 无密钥时行为：`/analysis/run` 返回 `AI_NOT_CONFIGURED`，`article_analysis` 保持 0 行，
  简报 `ai_status=RULE_ONLY`（已实测）；
- `scripts/ai_eval.py`：探测 + 评测一体，评测指标包括
  JSON 稳定性、中文标题产出率、领域/类型/层级准确率（对 benchmark 参考答案）、
  数字编造率、P50/最大时延、平均 token 与单篇成本。

## 5. 待验证清单（有密钥后必须逐项过）

- [ ] `/v1/models` 返回可用模型清单，选定"分类/评分/简报"各自模型
- [ ] 30 条真实内容跑通 L2，JSON 解析成功率 ≥ 98%
- [ ] 数字编造率 = 0（脚本用"输出数字 ⊆ 原文数字"硬校验）
- [ ] 领域一级准确率 ≥ 90%（对 `benchmark_set.json` 参考答案）
- [ ] 中文标题抽检 30 条：专有名词、机构、数字、单位无错
- [ ] 摘要忠实度：`key_facts` 每条能在原文找到依据
- [ ] P50 时延 < 8s，单篇平均成本记录在案
- [ ] 简报叙事不编造（对 3 天数据人工复核）
