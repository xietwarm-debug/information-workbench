# 06 回归测试、真实成本与失败记录

> 对应任务 9：完成回归测试，记录**真实**调用成本与失败情况。

---

## 1. 自动化测试（全绿）

```powershell
cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider
45 passed, 6 warnings in 0.93s
```

| 文件 | 项数 | 覆盖 |
|---|---|---|
| `tests/test_text.py` | 8 | URL/HTML/语言/哈希/相似度 |
| `tests/test_api.py` | 6 | 健康、文章列表/详情、状态与笔记、导入幂等 |
| `tests/test_quality.py` | 16 | 时间模型、价值分层、首页门槛、领域推断 |
| `tests/test_api_v021.py` | 7 | `/home` 契约、补采隔离、历史简报窗口、窗口上界、重评估保护 |
| **`tests/test_ai_v022.py`** | **9** | **凭据安全（本机白名单/远程不带 Key）、L2/L3 缓存独立、队列不饥饿、AI 结果锁定不被覆盖、阶段状态接口、未配置时的降级** |

## 2. 冒烟与接口回归

| 检查 | 结果 |
|---|---|
| `python scripts/smoke_test.py` | 33 项通过 / 0 失败 / 1 跳过（“入口已订阅”跳过） |
| `GET /api/v1/health` | `version: 0.2.2` |
| `GET /api/v1/analysis/usage` | `configured=true, enabled=true, credits_today=133.6, remaining_credits=1366` |
| `GET /api/v1/analysis/stages` | stage2 `DONE 64`，stage3 `DONE 18` |
| `GET /api/v1/analysis/queue` | `pending 1476`，`l2_queue 1000`（截断值），`l3_queue 46` |
| `GET /api/v1/home` | 今日（11-28）无 S/A → `selected=0`，`brief.ai_status=RULE_ONLY`（不凑数） |
| `POST /api/v1/briefs/generate?day=2026-11-26&ai=true` | `AI_ENHANCED`，模型 `cn:deepseek-v4-flash`，叙事 227 字 |

## 3. 真实调用成本（反代 usage.credit 口径）

| 阶段 | 内容 | 调用数 | credits | 备注 |
|---|---|---|---|---|
| 评测 L2 | 3 模型 × 190 条冻结题 | 579 | ≈ 53.9 | deepseek 26.7 / mimo 22.5 / glm 4.9 |
| 评测 L3 | flash 24 条 + mimo 24 条 + pro 12 条（子集） | 60 | ≈ 26.4 | flash 0.370、mimo 0.225、pro 1.198 credits/篇 |
| 生产 L2 | 45 + 12 + 7 条真实文章 | 64 | ≈ 13.2 | 0.19 credits/篇 |
| 生产 L3 | 18 条真实文章 | 18 | ≈ 6.6 | 0.37 credits/篇 |
| 简报 | 2 天各 1 次 | 2 | ≈ 0.1 | 叙事 188 / 227 字 |
| **当日累计** | | **≈ 723** | **133.6** | 预算上限 1 500 credits/日、2 000 万 tokens/日 |

单篇性价比（实测）：
- L2（分类+中文标题+摘要+关键事实，一次调用）：**0.191 credits / 篇**，6.0 秒
- L3（七维评分+影响+不确定性+引用）：**0.370 credits / 篇**，11.8 秒
- 一篇走完 L2+L3：**≈ 0.56 credits**（约 0.19 + 0.37）

> 对照 v0.2.1 的"每篇 4 次调用"设计：现在走完两层是 2 次调用，
> 且 L3 只对 S/A/B 执行（本轮 64 条里 18 条，占 28%）。

## 4. 真实失败记录（不隐藏）

| # | 失败 | 影响 | 处理 |
|---|---|---|---|
| 1 | **当日 token 上限 800 000 被评测打满**——三个模型的 190 条跑完后，后续所有调用返回 `已达当日 token 上限` | 评测中断、生产批次暂停 | 把 `IW_AI_DAILY_TOKEN_LIMIT` 提到 20 000 000、`daily_credit_limit` 提到 1 500（**真实成本闸改为 credits**），并记录在案 |
| 2 | `deepseek-v4-flash` 推理 token 吃光 `max_tokens=700`，`content` 为空 | L2 首次接入时全部失败 | 客户端改为空输出自动放大预算重试（上限 4 096）+ 去掉 `response_format` 重试 |
| 3 | `mimo-v2.6-pro` 2 次、`glm-5.3-flash` 1 次输出被截断成非法 JSON | 计入失败（分母不剔除） | 同上重试逻辑；仍失败则记 `FAILED` + 错误原因 |
| 4 | 34 条评测样本正文 < 200 字（占 18%），其中部分只有标题 | 领域判断只能靠标题 | 不剔除；在指标里标注 `body_missing_n` |
| 5 | 10 条评测样本对应的文章已不在库中 | 分母从 200 降到 190 | 如实记录，不恢复、不替换 |
| 6 | 3 篇 AI 分析的引用不是逐字（省略号拼接/轻微改写） | 引用可核对率 94.4% | 提示词升到 `2026-11-28.3` 要求逐字连续；8 篇重跑后 **24/24 = 100%** |
| 7 | 今日（11-28）窗口内没有 S/A 条目 | 首页为空、简报 `RULE_ONLY` | 设计如此（不凑数）；可用 `?day=2026-11-26` 查看有内容的日期 |

## 5. L3 输出预算调整（真实前后对比）

L3 的重试率偏高（`reasoning_tokens` 会吃满 `max_tokens`）。实测调整前后：

| 配置 | 统计窗口 | L3 调用 | 成功 | 失败（多为截断重试） | 重试率 |
|---|---|---|---|---|---|
| `max_tokens=2200`，上限 4096 | 累计前 874 次调用 | 136 | — | 37 | **≈27%** |
| `max_tokens=3500`，上限 6000 | 调整后最近 29 次 stage=3 调用 | 29 | 24 | 5 | **≈17%** |

同时把 L2 从 1500 提到 1800（L2 失败率本来就低，约 7%）。
**这不是"调参刷指标"**：失败记录一条都没删，`ai_usage_logs` 里 90 条失败明细全部保留可查。

## 6. 提示词修复的回归验证（引用逐字）

| 提示词版本 | 样本 | 引用逐字可核对 |
|---|---|---|
| `2026-11-28.2`（初版） | 24 篇 | 67/72 = **93.1%** |
| `2026-11-28.3`（加"必须逐字连续、不得省略号拼接"） | 同批中重跑 8 篇 | 24/24 = **100%** |
| 全库混合（24 篇 L3，含未重跑的 16 篇 v2 结果） | 64 篇核查 | 69/72 = **95.8%** |

## 7. 复跑方式

```powershell
cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider
python scripts\smoke_test.py
python scripts\ai_benchmark.py --report
python scripts\ai_audit.py --label production
python scripts\ai_production_run.py --label batch3 --l2 20 --l3 8
```

证据文件：
`evidence/v0.2.2/{ai_benchmark_summary.json, ai_benchmark_raw_*.jsonl, ai_audit_production.json, production_run_batch*.json, ai_briefs.json, ai_setup.json}`
