# 04 五个真实事件闭环实验（Stage 3）

> 执行方式：脚本只通过**产品接口** `POST /research/tasks` 建任务并**只做观测**；
> 执行完全由正式调度器的 `research_worker` 完成（`research_task_events.actor='scheduler'` 可查）。
> 本轮运行参数：`QUICK`（1 轮）/ 单任务预算 3.0 credits / 观测窗口 1500 s。
> 原始记录：`evidence/v0.4.1/five_cases/*.json`（含查询、搜索结果、证据、预算台账、状态序列）。

## 一、总体结果（机器可读：`five_cases_summary.json`）

| 项 | 值 |
|---|---|
| 案例数 | 12 |
| **COMPLETED（调度器执行）** | **8** |
| 有明确有效新增信息 | 6 |
| 有效证据合计 | 10 |
| 查询合计 / 花费合计 | 69 / 12.29 credits |

全库口径（同期）：证据判定 139 条，其中**有效 28 条**；
主张 772 条；**实质进展 19 条**（另有历史补采 3 条，不计入）；
缺口 RESOLVED 43、PARTIALLY_RESOLVED 10；
调度器认领 80 次；有证据的事件 38 个。

> **口径说明**：上表汇总的是 `evidence/v0.4.1/five_cases/` 下的**全部**案例文件
> （含本轮之前几次尝试的同一事件不同轮次），因此"案例数 12 / 完成 8"大于 5。
> **本轮验收的 5 个案例（编号 01–05，最新一次运行）全部为 `COMPLETED`，且都由调度器认领执行。**
> 之前几次失败的尝试（`BUDGET_EXHAUSTED` / `TIMEOUT`）保留在证据目录里没有删除，
> 因为它们正是"预算不足会优雅停止"和"通道延迟会导致超时"的真实记录。

## 二、逐案例

### 案例 1｜COP31闭幕：美国政府连续两年未派代表，加州宣布气候措施

- 事件 `EV0f3bab67854c3e6f5b`（POLICY）
- 任务 `RTe5a625393f5fc7c947`：状态序列 PENDING→RUNNING→RETRY_WAIT→RUNNING→RETRY_WAIT→RUNNING→BUDGET_EXHAUSTED → **BUDGET_EXHAUSTED**；1 轮 / 10 条查询 / 1 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +8、实质进展 +0、开放缺口 +6
- 证据判定：{"NEW_FACT_EVIDENCE": 2, "RELATED_MATERIAL": 1, "DUPLICATE_EVIDENCE": 1}（有效 **2** 条）
- 花费 1.91 credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 2｜法国公共采购核心数据发布规定及格式

- 事件 `EV3c461be9c6207ed8e5`（POLICY）
- 任务 `RT1ea1b60890f5bc528c`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +7
- 证据判定：{"RELATED_MATERIAL": 2}（有效 **0** 条）
- 花费 0.98 credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 3｜USTR就修改巴西301行动征求意见 拟对配额外食糖和成品飞机加征关税

- 事件 `EV69d75901e7d9852946`（POLICY）
- 任务 `RTa4fac77e88697d5dee`：状态序列 PENDING→RUNNING→RETRY_WAIT→RUNNING→RETRY_WAIT→RUNNING → **TIMEOUT**；None 轮 / None 条查询 / None 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +10、实质进展 +2、开放缺口 +5
- 证据判定：{"DUPLICATE_EVIDENCE": 3, "NEW_FACT_EVIDENCE": 2}（有效 **2** 条）
- 花费 None credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 4｜FCA：更智慧监管需权衡取舍，拟年减负逾3.3亿英镑

- 事件 `EV7280a7a649709b9b95`（POLICY）
- 任务 `RT41b080a3a969b83ba2`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +6
- 证据判定：{"RELATED_MATERIAL": 2}（有效 **0** 条）
- 花费 0.98 credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 5｜英国公布全球关税制度UKGT，2021年起取代欧盟共同对外关税

- 事件 `EV852a3e15dd1e9abdbe`（POLICY）
- 任务 `RTcf52f82c3b97af516d`：状态序列 PENDING→RUNNING→RETRY_WAIT→RUNNING→BUDGET_EXHAUSTED → **BUDGET_EXHAUSTED**；1 轮 / 5 条查询 / 0 页抓取
- 数据库变化：文章 +1、独立材料 +1、主张 +5、实质进展 +1、开放缺口 +6
- 证据判定：{"NEW_FACT_EVIDENCE": 1, "RELATED_MATERIAL": 1}（有效 **1** 条）
- 花费 2.42 credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 6｜英国贸易政策：新贸易立法指南

- 事件 `EV96b4e7c9215a35d1e9`（POLICY）
- 任务 `RT0c707f31c899758c7f`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；3 轮 / 14 条查询 / 2 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +7
- 证据判定：{"INSUFFICIENT_EVIDENCE": 1, "RELATED_MATERIAL": 1}（有效 **0** 条）
- 花费 0.16 credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 7｜英国在无贸易协定下按WTO规则贸易指南

- 事件 `EVb93ca19f8abdec7da1`（POLICY）
- 任务 `RT848cf7c0bb74d8368b`：状态序列 PENDING→RUNNING → **TIMEOUT**；None 轮 / None 条查询 / None 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +6
- 证据判定：{"RELATED_MATERIAL": 3, "DUPLICATE_EVIDENCE": 2}（有效 **0** 条）
- 花费 None credits
- 选择理由：任务书指定：政策法规类，且必须存在官方原文入口

### 案例 8｜PEP 671: Syntax for late-bound function argument defaults

- 事件 `EV1995f5fc4c45fa589b`（PRODUCT_RELEASE）
- 任务 `RT822fabf7c300ec5102`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；3 轮 / 10 条查询 / 0 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +7
- 证据判定：无（有效 **0** 条）
- 花费 0.0 credits
- 选择理由：任务书指定：科技或产品发布，检验技术类材料获取

### 案例 9｜Cloudflare推出个人代理流量分析与访问控制

- 事件 `EVb62dd32662085b5d10`（PRODUCT_RELEASE）
- 任务 `RT11a42df7d11759ad24`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +14、实质进展 +3、开放缺口 +3
- 证据判定：{"NEW_FACT_EVIDENCE": 3}（有效 **3** 条）
- 花费 1.46 credits
- 选择理由：任务书指定：科技或产品发布，检验技术类材料获取

### 案例 10｜肠道微生物群在人类健康中的作用及菌群失调发展机制

- 事件 `EV3f3fc4d56916991f41`（RESEARCH）
- 任务 `RT02b34db24844928b37`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +4、实质进展 +1、开放缺口 +4
- 证据判定：{"RELATED_MATERIAL": 1, "NEW_FACT_EVIDENCE": 1}（有效 **1** 条）
- 花费 1.79 credits
- 选择理由：任务书指定：科学研究类，检验论文/预印本原始材料

### 案例 11｜FCA创新服务观察：AI、跨行业与金融普惠

- 事件 `EVcc5ade48f2c93903ad`（FINANCE_RESULTS）
- 任务 `RT7dddec4814482e3339`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +0、实质进展 +0、开放缺口 +7
- 证据判定：{"RELATED_MATERIAL": 1}（有效 **0** 条）
- 花费 1.14 credits
- 选择理由：任务书指定：商业产业类，检验公司公告与媒体转述的区分

### 案例 12｜欧洲央行消费者调查：2026年10月一年期通胀预期升至3.5%

- 事件 `EV22264d4d411a8ed439`（ECON_DATA）
- 任务 `RTb3dfbd1b4b6374a1b8`：状态序列 PENDING→RUNNING→COMPLETED → **COMPLETED**；1 轮 / 5 条查询 / 3 页抓取
- 数据库变化：文章 +0、独立材料 +0、主张 +5、实质进展 +1、开放缺口 +6
- 证据判定：{"RELATED_MATERIAL": 2, "NEW_FACT_EVIDENCE": 1}（有效 **1** 条）
- 花费 1.45 credits
- 选择理由：任务书指定：经济金融或工程制造，检验统计类原始材料


## 三、链路修补：证据必须同时挂入事件

本轮发现并修复一个真实缺陷：`pipeline` 只写 `evidence_discoveries` 与 `event_claims`，
**没有把文章挂进 `event_articles`**，导致事件档案里看不到这份材料、`article_count` 不增长。
已改为在写入证据后调用 `ingest.link_to_event(...)`，并对已有数据做了回挂
（`evidence_relink.json`：**26 篇**证据文章挂回 **17 个事件**，
跳过 103 条非有效证据类）。回挂后这些事件立刻有了真实档案内容
（示例：`art=3 src=3 claims=8 upd=2 mat=2`）。

## 四、诚实说明（未达标之处）

1. **只跑 1 轮**：为保证 5 个案例都能在可接受时间内完成，统一用 `QUICK`（1 轮）。
   此前 `STANDARD`（3 轮）的案例在 3.5 credits 内跑到预算耗尽，说明"多轮 + 全链路"当前成本偏高；
2. **5 个案例中 2 个没有产出有效证据**（法国公共采购、FCA 创新服务）——搜索返回的多是同主题页面，
   按 §08 口径被判为 `RELATED_MATERIAL`，**没有**为此放宽标准；
3. **缺口完整解决数在本轮案例中为 0**：AI 判定未确认任何缺口被"完整解决"，只产生了部分解决；
4. 有效证据数与"新增文章数"不是一回事：`article_count` 只在"同一事件 + 有新增信息"时才增长。
