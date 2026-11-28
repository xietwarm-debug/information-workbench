# 01 v0.3 遗留缺陷修复（任务书 §04）

## 4.1 事件自动调度 —— 已接通

`backend/app/scheduler/runner.py` 新增三个 job，全部走配置、可暂停、幂等：

| job | 默认间隔 | 作用 |
|---|---|---|
| `event_cluster` | 20 分钟 | `cluster_batch(limit=event_cluster_batch)`：事件识别 → 候选召回 → 匹配 → 落地 |
| `event_facts` | 30 分钟 | `facts_job.run_batch(limit, budget)`：高价值事件的事实主张 + 档案摘要 |
| `fts_sync` | 60 分钟 | `fts_service.sync_pending()`：中文标题/摘要写回后补索引 |

保护机制：
- **幂等**：`ALREADY_CLUSTERED` 跳过；`uq_event_article` 唯一约束；缺口/计划/查询都有稳定 ID。
- **防饥饿**：文章分析队列积压 >300 时，事件批次自动减半（让路给 L2）。
- **预算与熔断**：复用 `governor`（日 credits 上限 + 熔断暂停）；`event_facts` 另有单轮预算。
- **暂停/恢复**：`runner.pause()/resume()` 对所有 job 生效；研究任务另有 `PAUSED/QUEUED`。
- **模型不可用不影响采集**：事件 job 内部捕获异常，失败只记录，不影响 `collect_due`。
- **失败重试**：`client.chat_json` 内置重试；单篇文章失败不影响其它文章。

> 之前事件系统只能靠手动脚本（`scripts/v3_cluster_run.py` 等），现在全部在调度里。

## 4.2 事实提取自动化 —— 已接通

`backend/app/events/facts_job.py`：
- 选事件优先级：**用户关注 > 有实质进展 > 多独立来源 > 高重要性**（不是按文章数量）；
- 已有 ≥3 条主张且未被关注 → 跳过（不重复花钱）；
- 有单轮 credits 上限（默认 3.0），预算不足优雅退出；
- 每次调用写 `clustering_jobs(job_type='claims')` 以便审计与去重。

## 4.3 中文全文检索索引 —— 已修（真实可搜）

**问题根因**：`articles_fts.title_zh` 与 `summary` 列**全空**（1 823 行 0 行有中文），
虽然 `articles` 里已有 677 篇中文标题。原因是建索引时（v0.1）只写了原文标题，
L2 分析后来写回中文标题/摘要却从未回写索引。

修复（三层保障）：
1. **数据库触发器**（迁移 `0007_research`）：`articles` 的 INSERT / UPDATE(标题/摘要/正文) / DELETE
   自动同步 FTS，覆盖所有写入路径；
2. **应用层显式同步** `fts_service.sync_article()`：在需要时立即同步；
3. **批量重建/补齐** `rebuild()` / `sync_pending()`：修复历史数据，并由 `fts_sync` job 定期执行。

**真实检索验证**（不是只看表是否存在）：

| 查询 | 修复前 | 修复后 |
|---|---|---|
| `欧盟` | 0 条 | 3 条 |
| `数据中心` | 0 条（中文列全空） | 2 条 |
| `芯片` | 0 条 | 2 条 |
| `semiconductor`（英文） | 3 条 | 3 条 |

同时发现 trigram 分词器对 <3 字的词（`欧盟`、`AI`）无索引能力，因此检索改为
**FTS5(≥3 字) ∪ LIKE(短词/兜底)** 合并，中文 2 字词与英文缩写都能命中。

## 4.4 聚类评测口径 —— 已修（重算 v0.3 基线）

v0.3 评测脚本有 5 处口径缺陷，本次全部修复并重算（详见 `17_CLUSTERING_BENCHMARK.md`）：

| 缺陷 | 修复 |
|---|---|
| B-cubed 只统计 41 篇有 gold 组的文章，294 个单例被排除 → 精确率虚高为 1.0 | 全 335 篇逐篇计算（单例也进分母） |
| 单例×单例的错误合并未统计（`(ga or gb) and ga != gb` 判据漏掉两侧皆单例） | 拆成三类分别计数 |
| "同事件判断"与"实质进展判断"混淆（SAME_EVENT 被算作进展识别成功） | `update_detection` 只认 `EVENT_UPDATE/DUPLICATE`，另给 `same_event_or_update` |
| 多篇文章 vs 多独立证据混为一谈 | 分别统计 `article_count>=2` 与 `independent_source_count>=2` |
| 分母不完整 / 不同轮次样本不可比 | 每项指标带 `numerator/denominator/coverage` + 快照 sha1 |

**重算后的 v0.3 基线（同一快照，不重跑聚类）**：
- B-cubed P **0.9582** / R **0.9139** / F1 **0.9355**（旧口径报 1.0 / 0.2967 / 0.4577）
- pairwise P 0.2222 / R 0.0247（与旧一致，说明口径改造保真）
- 错误合并：组×组 0、组×单例 0、**单例×单例 14**（旧判据报 0）
- `update_detection` **0.0185**（3/162），`same_event_or_update` 0.0432（7/162）= 旧口径数值

> 冻结标注 `evidence/v0.3/reference_events.json` **未改动**（sha1 前后一致）。

## 4.5 证据独立性 —— 已修

**问题**：v0.3 的 `independent_source_count` 按 `pub_id` 计数，导致
"Zenodo + DataCite 双登记同一数据集"、"同一 DOI 的多站点镜像"被算成 2 个独立来源。

修复：新增 `articles.source_identity` + `source_identity_kind`，
按 **DOI / arXiv ID / 新闻稿指纹 / URL(完整路径哈希) / 标题指纹** 归组；
`recompute_event_stats` 改为按 identity 组数计独立来源。

实测效果：
- 事件 `EV83b8b76a2b71278348`：2 篇文章 / 2 个发布机构 → **1 个原始材料**（正确的降级）；
- 全库重算后：多篇文章事件 13 个，其中 **11 个** 有 ≥2 个独立原始材料，**2 个** 是同一材料的多份记录。

## 4.6 混合候选召回 —— 已接入主流程

- `cluster._semantic_event_hits()`：多语言向量（MiniLM 384 维）检索相似文章 → 映射到事件，
  与 FTS 命中取并集后进入打分（`recall_hits = fts_hits | sem_hits`）；
- `matching.semantic_rescore()`：对候选前 3 名做余弦重排（≥0.90 抬到 0.82；0.78–0.90 抬进判定带）；
- **安全降级**：`semantic_recall_enabled()` 检查依赖/索引/开关，任一不满足即返回 False，
  语义通道异常永不影响主流程；`HF_HUB_OFFLINE=1` 避免离线时的长重试。

**对照实验结论**：见 `15_REAL_EVENT_EXPERIMENTS.md` —— 语义召回在这套语料上
**没有带来可测量的召回提升**（瓶颈不在召回通道，而在"发布系列算不算一个事件"的口径）。
