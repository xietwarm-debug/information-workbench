# 22 使用指南（v0.4）

## 1. 升级

```powershell
cd information-workbench
python -m alembic -c alembic.ini upgrade head    # 0006 → 0007（纯新增表 + 文章溯源列 + FTS 触发器）
cd backend
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8077
```

升级前建议备份 `data/runtime/workbench.db`（迁移只新增，不改旧列）。

## 2. 配置搜索服务（可选，不配也能用）

```powershell
# 无需凭据即可用：bing_html / official_site / crossref / so360 / jina_reader
# 想要更好效果再配：
$env:IW_SEARXNG_URL="http://127.0.0.1:8888"
$env:IW_BRAVE_API_KEY="..."
$env:IW_TAVILY_API_KEY="..."
$env:IW_EXA_API_KEY="..."
$env:IW_SERPER_API_KEY="..."
```

`GET /api/v1/research/providers` 可看到每个服务的可用状态与今日用量。

## 3. 给一个事件做主动研究

1. 打开事件详情 → 右栏「证据完整性」看当前缺口数
2. 点「分析证据缺口」→ 生成 11 类缺口（按优先级）
3. 点「查找原始来源 / 补全证据 / 独立验证 / 最新进展 / 深入研究」之一
4. 进入「主动研究」→ 任务详情 → 「执行一轮」或「跑到底」
5. 看结果：查询、结果（含被拒绝原因）、已发现证据、缺口状态变化、花费
6. 「生成报告」→ 可在 Obsidian 里持续更新（不覆盖你的手写笔记）

## 4. 审核新发现的信源

「主动研究」→ 候选信源（或 `/sources/candidates`）→ 看机构背景/发现原因/渠道验证 →
**批准**（写入信源库，但不会自动订阅，需要你确认）或 **拒绝**。

## 5. 常见问题

**Q：搜索会不会无限跑？**
不会。每任务有最大轮数（1/3/5）、最大查询（3–5）、最大抓取页（3–10）、credits 预算；
超预算直接停并标记 `BUDGET_EXHAUSTED`。

**Q：没搜到是不是说明信息不存在？**
不是。缺口只会被标成 `NOT_PUBLICLY_AVAILABLE`（当前未公开）或 `UNRESOLVABLE_WITHIN_BUDGET`，
并保留搜索尝试记录。

**Q：搜索到的东西会不会被强行归到这个事件？**
不会。只有证据判断为 `SAME_EVENT` 才挂到事件；否则只入库或建为关联事件。

**Q：中文能搜吗？**
能（`欧盟`、`芯片`、`数据中心` 实测有结果），但中文通道结果质量弱于英文。
