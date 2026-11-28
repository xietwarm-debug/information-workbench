# 02 调度修复与 L2/L3 阶段分离（v0.2.2）

> 对应任务 3、4、5：让高价值候选**自动**进入深度分析；基础分析与深度分析的
> 缓存 / 版本 / 状态彻底分开；规则重评估不得覆盖已核实的 AI 结论。

---

## 1. 修掉的"L3 永远选不到"（真实缺陷）

**v0.2.1 的代码**（`analysis/pipeline.py`）：

```python
def _candidates(limit, level):
    rows = ... .where(Article.processing_status.in_(("NEW","FILTERED","FAILED"))) ...

def analyze_batch(limit=5, level=2):
    ids = _candidates(limit, level)        # 永远只取 NEW
```

而 `_persist_basic()` 在 L2 成功后会把 `processing_status` 改成 `ANALYZED`。
于是：

- L2 跑过的文章 **不再是** `NEW` → 下一轮 `_candidates` 拿不到它；
- L3 的唯一入口 `_candidates` 用的也是 `NEW` → **深度分析实际上从来没有被自动执行过**；
- 调度器 `ai_batch` 每 15 分钟只调用 `analyze_batch(limit=3)`（默认 level=2），
  连"该做 L3"这件事都没表达出来。

结论：v0.2.1 的"分层流水线"只写了代码，**运行时不成立**。

### v0.2.2 的修法

```python
def pick_l2_queue(limit):   # 未完成 L2 的（按 S>A>B>C>U + 采集时间）
def pick_l3_queue(limit):   # L2 已完成 且 层级 ∈ {S,A,B} 且 L3 未完成
def auto_run(limit_l2=6, limit_l3=3):   # 调度器入口：先补 L2，再做 L3
```

- 选择条件**不再依赖 `processing_status`**，而是看 `article_analysis_stage` 的 `(stage, status)`；
- 正在运行（`RUNNING` 且 10 分钟内更新过）的不会被重复领取，避免并发重复扣费；
- C/D/U 级不占 L3 预算（`DEEP_TIERS = (S,A,B)`），但会写一条 `SKIPPED` 记录，
  说明"为什么不做"，不再静默跳过；
- 调度器 `ai_batch` 改为 `auto_run(limit_l2=6, limit_l3=3)`，每 15 分钟一轮。

**实测**（`evidence/v0.2.2/` 与 `production_run_*.json`）：

```
before: stage2 {"DONE": 1}  stage3 {"DONE": 1}  l3_queue 0
auto_run: {"l2": {"analyzed": 6, "credits": 1.17}, "l3": {"analyzed": 2, "credits": 3.02}}
after : stage2 {"DONE": 7}  stage3 {"DONE": 3}  l3_queue 4  ai_level3 3
```

## 2. 阶段状态、缓存、版本彻底分开

新增表 `article_analysis_stage`（迁移 `0005_ai_stages`），每个 `(article_id, stage)` 一行：

| 列 | 含义 |
|---|---|
| `stage` | 2 = 基础（L2）/ 3 = 深度（L3） |
| `status` | PENDING / RUNNING / DONE / FAILED / SKIPPED |
| `model` | 该阶段实际使用的模型 id |
| `prompt_version` | 该阶段使用的提示词版本（`2026-11-28.2`） |
| `content_hash` | 该阶段分析时的正文指纹 |
| `tokens_in/out`、`credits`、`cost_usd`、`latency_ms` | 该阶段的真实花费 |
| `attempts`、`error` | 重试次数与最近一次失败原因 |

**缓存判定**（`stage_cache_valid`）：`status=DONE` 且 `content_hash`、`prompt_version`、
`model` 三者都与当前一致才复用。因此：

- 换 L3 模型 → **只有 L3 失效**，L2 结果仍然复用（省一次调用）；
- 正文更新（`content_hash` 变化）→ 两个阶段都失效；
- 升级提示词版本 → 两个阶段都失效，但各自重新记录新版本号。

`article_analysis` 仍是"合并视图"（给 UI 用），另加 `articles.ai_level`（0/2/3）便于列表筛选。

**实测**：同一篇先跑 L2 再跑 L3 时，第二次进入 L3 会打印
`"basic": {"skipped": true, "reason": "缓存命中（content_hash+prompt_version+model 均未变）"}`。

## 3. 规则重评估不再覆盖 AI 结论

问题：`reprocess.py --all` 与 `POST /quality/reassess` 会用规则重算
`content_kind / value_tier / primary_domain / global_importance` 等字段，
一旦 AI 已经给出更好的判断，就会被规则结果**覆盖回去**。

v0.2.2 引入字段锁：

| 列 | 说明 |
|---|---|
| `articles.ai_verified` | 是否已有 AI 结论（布尔） |
| `articles.ai_verified_at` | 首次核实时间 |
| `articles.ai_fields_locked` | 逗号分隔的被锁字段名 |

`assess_service._ai_locked()` 返回"已锁且属于保护集合"的字段，
`assess_article_id()` 与 `reprocess()` 在写回时**逐字段跳过**（并在返回值里报告
`ai_locked_skipped`）。

受保护字段：`content_kind, value_tier, primary_domain, secondary_domains, topic_tags,
global_importance, domain_importance, title_zh, summary_zh`。
不受保护（规则仍应更新）：`completeness, rule_confidence, time_state, time_state_reason,
lang_*, publisher_domain, channel_domain` 等。

**测试**：
- `test_rule_reassess_cannot_overwrite_ai_verified`
- `test_reprocess_skips_locked_fields`

## 4. 状态可观测

新增 `GET /api/v1/analysis/stages?stage=2|3&limit=30`：返回阶段汇总
（每个 stage 的 status 分布、队列长度、`ai_level2`/`ai_level3` 计数、当前模型分工）
与逐条明细（model / prompt_version / content_hash / tokens / credits / latency / error）。

`GET /api/v1/analysis/queue` 现在也带 `stages` 字段，前端"系统状态"面板可直接显示
"L2 队列 12 条 / L3 队列 4 条"。

## 5. 命令

```powershell
# 手动跑一轮（L2 6 条 + L3 3 条）
curl -X POST "http://127.0.0.1:8077/api/v1/analysis/run?limit=6&level=0"
# 只跑 L3（会先确保 L2）
curl -X POST "http://127.0.0.1:8077/api/v1/analysis/run?limit=3&level=3"
# 看阶段状态
curl "http://127.0.0.1:8077/api/v1/analysis/stages"
# 生产批次（L2 40 + L3 10 + 生成 AI 日报）
python scripts\ai_production_run.py --label batch1 --l2 40 --l3 10
```
