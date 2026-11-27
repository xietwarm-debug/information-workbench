# 00 升级总结（v0.2.0 → v0.2.1）

> 一句话：**这一版把"按时间堆最新"改成了"按价值准入 + 时间口径分清"**，
> 首页从"评测集里 0% 值得读"变成"75–83% 值得读"；
> 同时如实留下两个缺口：**AI 未接通（缺密钥）** 与 **纯规则分类达不到 90%**。

---

## 1. 最重要的五个变化

| # | 变化 | 实测效果 |
|---|---|---|
| 1 | **价值分层 S/A/B/C/D/U + 首页准入门槛** | 首页从"按采集时间取前 10"改为过门槛 + 配额（同机构≤2、同领域≤3、同事件一条）；同一批 200 篇评测里，"值得读(≥B)"比例 **0% → 75%~100%**（多次读数，命中条数 2–6 条，样本小已在 08 说明） |
| 2 | **时间模型 6 状态**（NEW/UPDATED/BACKFILL/UNKNOWN_DATE/FUTURE_DATE/DATE_CONFLICT） | 1 535 条里 **1 094 条历史补采**被隔离出"今日情报"；未知日期 77、未来日期 14 单列"尚待判断" |
| 3 | **修复历史简报窗口 bug** | 之前 `build_brief(day=...)` 内部仍用 now-24h；现在按本地自然日窗口（默认 Asia/Shanghai），并修复了"只有下界没有上界"导致历史日期串味的问题 |
| 4 | **内容驱动分类**（内容/机构/渠道三字段并存 + 判定方式与置信度） | 内容判定占 **58.2%**（894/1535），其余标 `inherited` + 置信度 0.25；12 个领域都有实际内容（v0.2.0 只有 9 个） |
| 5 | **语言识别 v2 + 分层 AI 流水线** | 语言准确率 **86.4% → 99.4%**；非英语 66 → **119 条**；AI 从"每篇 4 次调用"改为"L2 一次合并 + L3 仅候选"（约降 70%） |

## 2. 关键数字（全部真实、可复跑）

> **统计时点说明**：本文数字取自 2026-11-27 23:5x ~ 2026-11-28 00:15 的数据库快照。
> 期间又跑了一轮真实采集（+40 条），因此最新全库为 **1 575 条**：
> 层级 `A 58 · B 539 · C 667 · D 4 · U 307 · S 0`；内容类型
> `OTHER 952 · PAPER 166 · ROUTINE 130 · DATASET 115 · TECH_RELEASE 81 · ECON_DATA 54 ·
> POLICY 35 · BUSINESS 28 · EVENT_PROMO 6 · SCIENCE 5 · MARKETING 2 · MAJOR_EVENT 1`；
> 时间状态 `BACKFILL 1 106 · NEW 320 · UPDATED 54 · UNKNOWN_DATE 81 · FUTURE_DATE 14`。
> 比例类指标（准确率/提取率）不随这 40 条显著变化；**引用时以各文档标注的 n 为准**。


| 指标 | v0.2.0 | v0.2.1 | 出处 |
|---|---|---|---|
| 文章总数 | 1 449 | **1 535** | `baseline_after.json` |
| 启用订阅 | 61 | **67** | `source_optimization.json` |
| 有内容的领域 | 9/12 | **12/12** | 同上 |
| 领域一级准确率（200 条独立标注） | 52.3% | **53.5%** | `regression_compare.json` |
| 内容类型准确率 | 0%（无此字段） | **42.0%** | 同上 |
| 时间状态准确率 | 无此概念 | **76.0%**（NEW/UPDATED 合并口径 84%） | 同上 |
| 语言准确率 | 86.4% | **99.4%** | 同上 |
| 价值层级严格 / 相邻 | 无此概念 | **32.5% / 71.5%** | 同上 |
| 首页前 10「值得读(≥B)」 | **0.0%** | **75%–100%**（多次读数，命中数少） | 同上 + `benchmark_baseline_scores.json` |
| 完整正文率 | 44.2% | **53.4%**（专项回测：原 120 条部分/失败样本中 72 条补成全文） | `05_EXTRACTION_OPTIMIZATION.md` |
| 测试 | 14 项 | **36 项全绿** | `09_REGRESSION_TEST_REPORT.md` |
| 接口 P95 | — | 全部 **< 100 ms** | `perf_check.json` |

## 3. 没做到的（必须先说清楚）

| # | 目标 | 实际 | 原因 |
|---|---|---|---|
| 1 | 一级领域准确率 ≥90% | **53.5%** | 纯关键词规则的上限；语义相近领域（生命科学 vs 基础科学、工程 vs 能源）无法靠词表区分。评测集里 25.5% 条目连人工都需要复核 |
| 2 | AI 相关全部指标 | **未验证** | 本地反代 `127.0.0.1:7863/v1` 可达但返回 401 `invalid_api_key`，本机无凭据；**没有任何伪造的模型输出** |
| 3 | 全文提取率 ≥70% | **53.4%**（专项优化后；原为 44.2%） | 约四成为 feed 只给摘要，另有 JS 渲染/付费墙 |
| 4 | 优质入口 80–120 个 | **67** | 补齐必须逐条实测通过，宁可少而真 |
| 5 | Docker 镜像 | 未构建 | 本机无 Docker |

## 4. 一个必须说明的工程取舍（领域判定）

独立评测给出一条关键反馈：**当把"机构领域"作为强先验（+6.0）时，全库 98.5% 的文章领域等于机构领域**
—— 准确率升到 54.0%，但等于把"内容判定"退化回"继承"，违背任务书 §07 的要求。
最终选择 **先验 +3.0**：内容判定占 60.6%（930/1535），准确率 53.5%，**牺牲 1.5 个百分点换取"分类真的看内容"**。
这个取舍、以及三轮读数，都写在 `08_QUALITY_BENCHMARK.md §5`。

## 5. 文件与命令

```
docs/v0.2.1/
  00_UPGRADE_SUMMARY.md          本文件
  01_BASELINE_AUDIT.md           升级前后同口径审计（真实数字）
  02_AI_MODEL_EVALUATION.md      AI 探测/阻塞说明/接通步骤/分层成本
  03_INFORMATION_QUALITY_SYSTEM.md  价值体系与首页准入
  04_TIME_AND_CLASSIFICATION_FIXES.md 时间模型与分类修复
  05_EXTRACTION_OPTIMIZATION.md 正文提取专项（真实回测）
  06_SOURCE_OPTIMIZATION.md     信源组合优化
  07_UI_UX_UPGRADE.md           界面改造
  08_QUALITY_BENCHMARK.md       200 条独立评测集与指标
  09_REGRESSION_TEST_REPORT.md  回归测试与 v0.2.0 对比
  10_KNOWN_LIMITATIONS.md       未达标项与限制
  11_USER_GUIDE.md              用户手册（增量）
evidence/v0.2.1/                所有原始证据（JSON + 截图 before/after）
```

常用命令：
```powershell
python scripts\reprocess.py --all                 # 重算价值/时间/语言/领域（1535 条约 0.9s）
python scripts\baseline_audit.py --label after    # 同口径审计
python scripts\benchmark_eval.py                  # 用参考答案重算指标
python scripts\regression_compare.py              # v0.2.0 vs v0.2.1 同批对比
python scripts\perf_check.py                      # 性能
python scripts\ai_eval.py --probe                 # AI 是否接通
```

## 6. 升级方式

```powershell
python -m alembic -c alembic.ini upgrade head   # 0002 → 0004
python scripts\reprocess.py --all                # 回填新字段（不动收藏/笔记/阅读状态）
```
数据完全兼容：新增列全部 nullable，`downgrade()` 可用，用户数据零丢失（回归测试覆盖）。
