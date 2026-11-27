# 09 回归测试报告（Regression Test Report · v0.2.1）

> 全部为**真实执行**结果。执行时间：2026-11-28（Asia/Shanghai），数据库 1 523 条真实文章。

---

## 1. 单元与接口测试（pytest）

```
cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider
36 passed, 6 warnings in 0.80s
```

| 文件 | 项数 | 覆盖 |
|---|---|---|
| `tests/test_text.py` | 8 | URL 规范化、HTML 清洗、语言识别、content_hash、相似度 |
| `tests/test_api.py` | 6 | 健康检查、文章列表/详情、状态与笔记、导入幂等 |
| `tests/test_quality.py` | 16 | **时间模型**（未知/未来/补采/更新/跨日跨月跨年/UTC/东京时区）、**语言识别**（不默认 en、script 方法）、**领域判定**（内容 vs 机构、继承标记）、**内容类型**、**价值分层**（论文封顶 B、政策可 S/A）、**首页门槛**（U 不进、补采不进、阈值、同机构/同领域配额、同事件合并） |
| `tests/test_api_v021.py` | 7 | `/home` 契约、补采隔离、未分析不进 top、**历史简报窗口**、**首页窗口上界**、重评估保护用户状态、质量分布契约、质量快捷筛选 |

## 2. 冒烟测试（真实 HTTP，端到端）

```
python scripts/smoke_test.py
== 结果：33 项通过，0 项失败，1 项跳过
```

覆盖：健康检查、导入幂等、采集真实抓取、去重、提取率、AI 未配置时的降级、订阅需要适配器的 409 指引、
主题创建与匹配（1 455 条命中）、简报生成（`RULE_ONLY`）、采集健康度（提取率 44.8%）、任务日志（199 条）、密钥不外泄。

## 3. 性能（`scripts/perf_check.py`，真实 HTTP + 真实库）

| 接口 | P50 | P95 |
|---|---|---|
| `/home`（首页准入门槛计算） | 85.4 ms | 95.2 ms |
| `/articles`（首页 30 条） | 30.1 ms | 33.4 ms |
| `/articles`（第 8 页深翻） | 44.2 ms | 48.1 ms |
| `/articles?quality=high_value&sort=global` | 25.6 ms | 39.1 ms |
| `/articles/{id}` 详情 | 28.6 ms | 31.0 ms |
| `/quality/distribution` | 41.0 ms | 59.4 ms |
| `/search`（英文 / 中文） | 14.7 / 41.5 ms | 30.7 / 45.9 ms |
| `/publishers` `/channels` `/endpoints` `/subscriptions` | 12–16 ms | 25–31 ms |
| `/collections/status` | 47.0 ms | 52.8 ms |

- **批量重算 200 条**（写事务）：873 ms
- **并发混合读写 20 次**（8 线程，5:1 读写）：20/20 成功，无 `database is locked`
- **P95 > 800 ms 的接口：无**
- 调度器：`running=True`，4 个任务（collect_due / ai_batch / topic_match / daily_brief）

## 4. 与 v0.2.0 的同口径对比（`scripts/regression_compare.py`）

同一批 **200 篇**文章、**同一份独立参考答案**（`benchmark_set.json`），
v0.2.0 数据来自升级前备份 `data/runtime/backups/workbench_20261127_233738.db`：

| 指标 | v0.2.0 | v0.2.1 | 说明 |
|---|---|---|---|
| 领域一级准确率 | 52.3% | **53.5%** | v0.2.0 靠"继承机构领域"蒙对了一半；v0.2.1 内容判定（占 60.6%）+ 机构先验（+3.0）小幅超过它 |
| 内容类型准确率 | 0.0% | **42.0%** | v0.2.0 没有内容类型字段（只有渠道内容类型），无从命中 |
| 时间状态准确率 | 无此概念 | **76.0%** | 差异主要在 NEW↔BACKFILL 口径（见 `10_KNOWN_LIMITATIONS.md §3.3`） |
| 语言准确率 | 86.4% | **99.4%** | 不再被 feed 元数据/机构国家覆盖，且不默认 en |
| 价值层级严格 / 相邻 | 无此概念 | **32.5% / 71.5%** | 相邻容忍指 S↔A、B↔C、C↔D 互认 |
| **首页前 10 中"有阅读价值(≥B)"比例** | **0.0%** | **75%–100%**（各次读数命中 2–6 条，样本小） | v0.2.0 首页按采集时间取前 10，评测集里没有一条 ≥B |
| 全文提取率 | 44.2% | **53.4%** | 提取专项见 `05_EXTRACTION_OPTIMIZATION.md` |

> 这张表是本轮最重要的证据：**首页可用性从 0% 提到 75% 以上**，而领域准确率只提升 1.7 个百分点 ——
> 说明"价值分层 + 准入门槛"是这一版真正的价值所在，纯关键词分类的收益有限（需要 AI 才能上 90%）。

## 5. 界面回归（真实浏览器，msedge 无头）

`python scripts/screenshots.py`（13 张，`evidence/v0.2.1/screenshots_after/`）+
DOM 文本校验（每页关键区块存在、无控制台错误、文本长度正常）：

| 页面 | 文本长度 | 关键区块 | 控制台错误 |
|---|---|---|---|
| `/` 今日情报 | 3 095 | 今日最重要变化 / 尚待判断 / 领域动态 | 0 |
| `/latest` 最新信息 | 6 002 | 高价值 / 历史补采 / 尚待分析 tabs | 0 |
| `/sources` 信源库 | 2 951 | 机构详情 + 近期高价值产出 | 0 |
| `/settings` 系统状态 | 2 322 | 数据库 / AI / 简报 / 质量分布 | 0 |
| `/collect` 采集管理 | 8 521 | 采集/AI 卡片 | 0 |
| `/?day=2020-01-01` 空态 | 748 | "没有达到…门槛" + 门限说明 | 0 |

## 6. 迁移回归

```
python -m alembic -c alembic.ini upgrade head
→ 0004_domain_method (head)
```
- 连续两次 upgrade 幂等（第二次无操作）
- 从 v0.2.0 备份库升级到 head 后，1 523 条历史数据零丢失（行数、用户状态、笔记逐项核对）
- 新增列全部 nullable，回滚安全（`downgrade()` 已实现）

## 7. 独立验收（本轮新增，见 `evidence/v0.2.1/acceptance_round2.md`）

由独立评审子代理在**不看我实现说明**的前提下，按任务书逐条核对，发现的问题与处理结果记录在该文件。
