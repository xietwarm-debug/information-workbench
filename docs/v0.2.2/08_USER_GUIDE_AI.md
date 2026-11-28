# 08 使用手册：AI 相关（v0.2.2）

---

## 1. 现在的 AI 在哪几处生效

| 位置 | 用什么 | 什么时候 |
|---|---|---|
| 信息详情：中文标题、一句话摘要、核心事实、内容类型、领域 | L2（`IW_AI_MODEL_CLASSIFY`） | 文章入库后由调度器每 15 分钟自动跑；也可手动 `POST /analysis/run` |
| 信息详情：为什么重要、潜在影响、不确定性、原文引用、七维分数 | L3（`IW_AI_MODEL_SCORE`） | 仅对 S/A/B 级候选自动跑（每轮 3 条），或手动指定 article_id |
| 今日情报页的简报叙事 | L4（`IW_AI_MODEL_BRIEF`） | 每天 08:10 自动，或点"重新生成" |

规则层（去重、时间状态、初判层级、语言、领域回退）**不花钱**，永远先跑。
AI 只在规则层之上做"读懂"和"判断"。

## 2. 配置（只需一次）

```powershell
# 1) 项目根目录 .env（不要提交 Git）
#    IW_AI_ENABLED=true
#    IW_AI_BASE_URL=http://127.0.0.1:7863/v1
#    IW_AI_API_KEY=<你的 key>
#    IW_AI_MODEL_CLASSIFY=cn:deepseek-v4-flash
#    IW_AI_MODEL_SCORE=cn:deepseek-v4-flash
#    IW_AI_MODEL_BRIEF=cn:deepseek-v4-flash
#    IW_AI_MAX_OUTPUT_TOKENS=4096
#    IW_AI_DAILY_CREDIT_LIMIT=1500

python scripts\ai_setup.py --probe      # 看模型清单（凭据只发往本机）
python scripts\ai_setup.py --enable     # 打开数据库里的 AI 开关
```

**两个都必须做**：`.env` 提供密钥与地址，数据库开关（`ai.enabled`）控制"是否真的调用"。
只配 `.env` 不开开关，接口会返回 `AI_DISABLED`。

## 3. 常见操作

```powershell
# 手动分析一篇（L2 + L3）
curl -X POST "http://127.0.0.1:8077/api/v1/analysis/run?article_id=235&level=3"

# 跑一轮队列（L2 6 条 + L3 3 条）
curl -X POST "http://127.0.0.1:8077/api/v1/analysis/run?limit=6&level=0"

# 看队列与阶段状态
curl "http://127.0.0.1:8077/api/v1/analysis/queue"
curl "http://127.0.0.1:8077/api/v1/analysis/stages?stage=3"

# 看今天花了多少
curl "http://127.0.0.1:8077/api/v1/analysis/usage"

# 重新生成某天简报（带 AI 叙事）
curl -X POST "http://127.0.0.1:8077/api/v1/briefs/generate?day=2026-11-26&ai=true"

# 生产批次（L2 40 篇 + L3 10 篇 + 简报）
python scripts\ai_production_run.py --label batch3 --l2 40 --l3 10

# 核查 AI 输出有没有编数字/乱引用
python scripts\ai_audit.py --label batch3
```

## 4. 花多少钱（实测口径）

反代按 **credits** 计费（`usage.credit`），本项目把它记进 `ai_usage_logs.credits`：

| 动作 | credits/篇 | 时延 |
|---|---|---|
| L2（分类+标题+摘要+事实） | 0.191 | 6.0 s |
| L3（评分+影响+不确定性+引用） | 0.370 | 11.8 s |
| 一篇完整（L2+L3） | ≈0.56 | ≈18 s |

按每天 100 篇新文章、其中 30% 进 L3 估算：
`100 × 0.191 + 30 × 0.370 ≈ 30 credits/天`。
日上限由 `IW_AI_DAILY_CREDIT_LIMIT`（默认 1 500）与 `IW_AI_DAILY_TOKEN_LIMIT`（默认 2 000 万）双闸控制，
超限直接报 `已达当日 credit/token 上限`，**不会静默降级**。

> 注意：`IW_AI_DAILY_COST_LIMIT_USD` 里的"美元"是按 token 单价**估算**的，与实际 credit 扣费口径不同，
> 真实成本请看 `credits_today`。

## 5. 看懂 AI 结论的可信度

信息详情页的「判定与来源」折叠区会显示：

- **价值面板**：七维分数 + 置信度 + 打分理由（一句话讲清为什么是 A 不是 B）
- **时间面板**：6 个时间点 + 时间状态（是否是历史补采）
- **领域面板**：内容判定领域（`ai`/`content`/`inherited`）vs 机构领域 vs 渠道领域
- **语言面板**：语言 + 识别方式 + 置信度
- **原文证据**：L3 给出的引用（应当逐字出现在正文里；若找不到说明模型改写了）

## 6. 出问题怎么查

| 现象 | 原因 | 处理 |
|---|---|---|
| 接口返回 `AI_NOT_CONFIGURED` | `.env` 没密钥 | 填 `IW_AI_API_KEY` |
| 接口返回 `AI_DISABLED` | 数据库开关关着 | `python scripts\ai_setup.py --enable` |
| 返回 `已达当日 token/credit 上限` | 预算打满 | 调 `IW_AI_DAILY_TOKEN_LIMIT` / `--budget-credits` |
| 分析结果为 `FAILED`，错误含"空内容" | 推理模型吃光输出预算 | 提高 `IW_AI_MAX_OUTPUT_TOKENS`（默认 4096） |
| 中文标题/摘要有数字对不上 | 模型编造 | 跑 `ai_audit.py` 定位；提示词已要求"数字必须来自原文" |
| 想看某篇到底走了哪层/哪个模型 | `GET /analysis/stages?limit=50` | 每条都有 model/prompt_version/content_hash/credits |

## 7. 安全须知

- 密钥只在 `.env`（已 gitignore）与进程环境变量里；日志、报告、错误信息都做脱敏（`sk-…` → `[REDACTED]`）。
- 探测脚本只会把凭据发往**本机/私网地址**；连远程服务必须显式 `--allow-remote`。
- 交付包里**不含** `.env`，也不含任何真实密钥。
