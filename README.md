# Information Workbench · 个人全球信息工作台

> v0.2.3 ｜ 2026-11-28 ｜ 单机、本地优先、一手信息优先、可追溯
> **v0.2.3 重点**：**运行稳定性专项** —— 修掉让工作台"跑一会儿就不动"的四个缺陷
> （队列饥饿、缓存失效不全、失败计成功、成本漏记 17%），并用 **592 篇真实文章 / 736 作业 /
> 0 次停滞** 验证了持续调度能力：35.8 作业/分、成功率 98.6%、24h 花费 397.71 credits。
> 详见 `docs/v0.2.3/`；AI 质量评测见 `docs/v0.2.2/`；价值体系见 `docs/v0.2.1/`。

一个**给自己长期用**的信息获取工作台：把 1 170 个机构、2 830 个一手渠道组织成可订阅、可采集、
可分析、可沉淀的知识入口。不是新闻聚合器，不做热搜，不用阅读量做推荐。

---

## 1. 30 秒启动（Windows）

```powershell
cd information-workbench
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1     # 首次：装依赖、导数据、构建前端
powershell -ExecutionPolicy Bypass -File scripts\start.ps1     # 启动
```

打开 **http://127.0.0.1:8077**（API 文档：`/api/docs`）

Docker 方式：

```bash
cp .env.example .env      # 可选：填 AI 密钥
docker compose up -d --build
```

> 默认只监听 `127.0.0.1`，不会暴露到公网。调度器有单实例锁，同目录只会有一个进程在采集。

---

## 2. 它解决什么问题

| 痛点 | 这个工作台的做法 |
|---|---|
| 一手信息散落在各国政府、统计机构、交易所、期刊、企业 newsroom | 导入 Phase 1 的 **1 170 机构 / 2 830 渠道 / 2 983 入口**，按 领域×地区×等级 浏览与订阅 |
| RSS 阅读器只会按时间堆叠 | **价值分层 + 首页准入门槛**：只收 S/A 级、同机构≤2、同领域≤3、同事件一条；不足 10 条就少于 10 条 |
| 论文/数据集把首页刷满 | 论文与数据集**默认封顶 B**，只能进"专业研究"筛选，不进今日情报 |
| 分不清"今天发生"和"今天才采到" | **时间模型**：NEW / UPDATED / BACKFILL / UNKNOWN_DATE / FUTURE_DATE / DATE_CONFLICT；补采不进首页 |
| 分类只是机构领域的复制 | **内容驱动分类**：内容领域 / 机构领域 / 渠道领域 三字段并存，判定方式与置信度可见 |
| 同一事件被十几次转载 | **三层去重**：精确去重拦截重复入库；近似重复折叠；跨信源只做"相关组"，不删任何一方 |
| 不知道某条信息到底可不可信 | 每条都能看到 **原始链接、机构、渠道、等级（L1–L5）及依据、采集时间、AI 分析模型与提示词版本** |
| AI 摘要容易编 | 提示词强制区分「原文事实 / AI 推断 / 尚不确定」，并要求给出原文依据短句；信息不足时直接返回"不足" |

---

## 3. 七个页面（都有真实功能，没有占位页）

| 页面 | 作用 |
|---|---|
| **今日情报** | 今日重要变化（≤10 条）、12 领域动态、值得继续观察、个人关注、每日 AI 简报 |
| **最新信息** | 多维筛选（领域/地区/等级/时间/未读）+ 三种排序 + 分页；右侧阅读区 |
| **关注主题** | 自建主题（包含词/排除词/领域限制），规则匹配并显示**命中原因** |
| **信源库** | 机构 → 渠道 → 入口 三层浏览；订阅、查看历史错误与证据 |
| **收藏与笔记** | 收藏/稍后读/未读/不感兴趣、个人笔记、批量导出 Obsidian |
| **采集管理** | 真实运行数据：订阅状态、任务日志、正文提取成功率、异常入口、手动采集、AI 队列 |
| **系统设置** | AI 模型与预算、评分权重、采集参数、主题、备份恢复 |

---

## 2.9 v0.2.3 的稳定性数字（真实运行）

| 指标 | 数值 |
|---|---|
| 有 AI 结论的文章 | **592**（L2）/ **220**（L3），覆盖 1 704 篇中的 34.7% |
| 持续调度验证 | 736 作业 / 559 篇去重 / **停滞 0 次** |
| 吞吐 | 35.8 作业/分（8 并发） |
| 成功率 | 98.6%（drain）/ 90.0%（含失败重试的 24h 口径） |
| 24h 花费 | 397.71 credits，平均 0.2267 credits/次，失败调用花费 67.67 credits |
| 队列现状 | L2 323 · L3 278（`GET /api/v1/analysis/status` 实时查看） |

一键消化队列（预算内、优先级驱动、带停滞检测）：

```powershell
python scripts\queue_drain.py --label run --max-articles 200 --workers 8 --budget-credits 60
curl "http://127.0.0.1:8077/api/v1/analysis/status"    # 队列/速率/成功率/credits/失败原因
```

## 3.0 v0.2.2 的 AI 实测数字（同一份 200 条冻结评测集）

| 指标 | 纯规则（v0.2.1） | 真实模型（v0.2.2） |
|---|---|---|
| 领域一级准确率 | 53.5% | **78.5%**（157/200，`cn:deepseek-v4-flash`） |
| 内容类型准确率 | 42.0% | **80.0%**（160/200） |
| 价值层级（严格/相邻） | 32.5% / 71.5% | **75.0% / 79.2%**（L3，24 条子集） |
| 中文标题 / 摘要数字保真 | — | **100% / 100%** |
| 关键事实数字保真 | — | **98.0%**（570/582 条事实） |
| 引用逐字可核对 | — | 83.3% → 修提示词后 **100%**（8 篇复验） |
| 单篇成本 | — | L2 0.191 + L3 0.370 credits（反代实测） |

前提：先按 `docs/v0.2.2/01_AI_ACCESS_AND_SECURITY.md` 在 `.env` 配置 `IW_AI_BASE_URL` / `IW_AI_API_KEY`，
再 `python scripts\ai_setup.py --enable`。未配置时一切规则功能照常工作，AI 接口返回 `AI_NOT_CONFIGURED`。

## 3.1 v0.2.1 的几个关键数字（同一口径，实测）

| 指标 | v0.2.0 | v0.2.1 |
|---|---|---|
| 内容驱动分类成功 | 0%（全部继承机构领域） | **60.6%**（930/1 535），其余标注"继承(低置信)" |
| 时间状态可区分 | 无 | 6 类；其中 BACKFILL 1 094 条不再混入"最新" |
| 语言识别 | 单一字段、无方法/置信度；非英语 66 条 | 记录 method+confidence；非英语 **119 条**（fr 57 / ja 51 / es 6 / pt 2 / el 2 / zh 1） |
| 有内容的领域 | 9/12 | **12/12** |
| 启用订阅 | 61 | **67**（新增 10 个实测通过，停用 4 个零产出） |
| 首页前 10 条 | 按采集时间取前 10 | 走准入门槛（实测选出 5 条 S/A，其余进"尚待判断"） |
| 完整正文率 | 44.2% | **53.4%**（专项回测：120 条原 partial/failed 中 72 条补成全文） |
| AI 真实调用 | 未验证 | **仍未验证**（本地反代 127.0.0.1:7863 需有效密钥，环境无凭据；不伪造） |

## 4. 数据从哪来

- `data/imports/` 是从 **Phase 1 成果**复制的只读输入（SQLite + CSV + JSON 三方交叉核对，行数 1 170/2 830/2 983 完全一致）。
- 导入是**幂等**的（按主键 upsert），重复运行不会产生重复机构/渠道/入口。
- Phase 1 的**原始验证状态**保留在 `endpoint.status`；本系统的**运行时采集状态**在
  `endpoint.collection_state`，两者严格分开。
- 默认只启用 **core_sources.json** 中已验证可采集的 P0/P1 入口（rss/api）+ 6 个实测过的网页列表适配器，
  共 60 余个订阅。其余入口的订阅方式分两类：
  - **rss / api 入口**：在「信源库」点「订阅」即可（api 需要有对应适配器）；
  - **网页列表（listing）入口**：必须先在 `config/adapters/` 写选择器，
    接口会返回 `NEEDS_ADAPTER` 并给出操作指引 —— 不会假装能订阅。

---

## 5. AI 是可选的

- 不配置模型时：采集、浏览、搜索、收藏、主题、简报（规则版）全部可用，页面会显示"待分析"。
- 配置模型后（OpenAI 兼容接口）：分类、中文标题、结构化摘要、重要性评分、简报叙事。
- 成本控制：先去重再分析、优先核心信源、输入截断、按日 token/费用上限、失败不落假数据。
- 密钥只从环境变量读取，不出现在前端、日志、导出物中。

```dotenv
IW_AI_ENABLED=true
IW_AI_BASE_URL=https://api.openai.com/v1   # 也可填自建反代
IW_AI_API_KEY=sk-...
IW_AI_DAILY_COST_LIMIT_USD=2
```

---

## 6. 常用命令

```powershell
python scripts\collect_once.py --list          # 看订阅与状态
python scripts\collect_once.py --due --limit 10 # 采集到期入口
python scripts\collect_once.py --api-probe      # 测 6 个 API 适配器是否可用
python scripts\smoke_test.py                    # 端到端冒烟测试（32 项）
python scripts\install_html_adapters.py --test   # 测网页列表适配器选择器
python scripts\backup.py                        # 备份数据库
cd backend; python -m pytest tests -q           # 单元/契约测试
cd backend; python -m alembic -c alembic.ini upgrade head   # 数据库迁移
```

---

## 7. 目录

```
information-workbench/
├── backend/app/            FastAPI 应用（api / collectors / processing / analysis / scheduler / services / exports）
├── backend/migrations/     Alembic 迁移（0001_baseline）
├── backend/tests/          pytest（文本、去重、规则、API 契约）
├── frontend/               React + TS + Vite + Tailwind（7 个页面）
├── config/adapters/        网页列表适配器（YAML 选择器）
├── data/imports/           Phase 1 只读输入（不修改原始研究）
├── data/runtime/           运行时数据库、日志、备份（.gitignore）
├── scripts/                setup/start/stop、采集、冒烟测试、截图、备份
├── docs/                   13 份开发文档（真实实现情况）
└── evidence/               测试报告、采集日志、截图
```

---

## 8. 已知限制（不隐瞒）

见 `docs/11_KNOWN_LIMITATIONS.md` 与 `docs/v0.2.1/10_KNOWN_LIMITATIONS.md`。最重要的三条：

1. **本轮没有配置真实模型密钥**，AI 链路完成了实现与错误处理，但真实调用验收标记为"待验证"（不会用假数据冒充）。
2. **不是所有入口都能自动采**：2 983 个入口中，1 300 余个已验证可用（含 1 000 余个只能网页监控），
   1 100 余个需要适配器，其余被 WAF/登录/网络限制挡住。这是信源的真实形态。
3. **中文全文检索用 FTS5 trigram**：支持 2 字以上子串（如"半导体"），但不做分词与同义词扩展。

---

## 9. 许可

代码 MIT（见 `LICENSE`）。采集到的内容版权归原发布机构，本系统只做个人研究用途的索引与摘要，
默认不复制受版权保护的全文到导出文件。
