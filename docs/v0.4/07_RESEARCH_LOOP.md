# 07 有界研究循环（§10/§14）

## 1. 一轮做什么

`research/loop.py::run_round(task_id)`：
1. 读事件档案与开放缺口（不足则先 `ensure_gaps_for_event`）
2. 取最高优先级缺口集合（≤8）
3. 生成计划（AI，失败自动退回规则计划）
4. 物化查询（规范化 + 与历史去重，相似度 ≥0.65 丢弃）
5. 逐个 provider 检索（结果写 `search_results`，含质量分与处置理由）
6. 按分数排序抓取正文（受 `max_pages` 限制；SSRF 防护；超时/大小限制）
7. 证据判断（AI：SAME_EVENT/RELATED/DIFFERENT/UNCERTAIN + 是否原始来源 + 是否独立 + 贡献类型）
8. 只有 `SAME_EVENT` 才挂到事件；缺口相应转 `PARTIALLY_RESOLVED`
9. 更新任务计数（queries/pages/articles/evidence/credits），必要时转 `COMPLETED`

## 2. 终止条件（任一命中即停）

- 轮次达 `max_iterations`
- 任务 credits 达 `budget_limit` → `BUDGET_EXHAUSTED`
- 本计划没有新查询（已覆盖）
- 本轮 0 结果且已跑过一轮
- 用户暂停/取消

## 3. 关键防护

- **禁止无限循环**：所有上限来自 `MODE_LIMITS` 与配置；
- **禁止绕过预算**：`run_round` 入口即检查 `actual_cost >= budget_limit`，取消/完成的任务直接 `TASK_CLOSED`；
- **不因目标而强制归类**：见实验 C（`evidence/v0.4/experiment_C.json`）；
- **摘要只是线索**：只有抓取到正文（≥200 字）才进入判断。

## 4. 实测（真实网络 + 真实模型）

见 `15_REAL_EVENT_EXPERIMENTS.md` 与 `evidence/v0.4/real_research_batch.json`。
