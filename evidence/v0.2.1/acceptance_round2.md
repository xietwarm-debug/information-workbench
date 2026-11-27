# v0.2.1 独立验收（第二轮）

- 评审人：独立验收评审子代理（未参与开发，未阅读开发者自评，仅按任务书逐条核对代码/数据库/接口/证据）
- 评审时间：2026-11-28 00:00–00:30（Asia/Shanghai）
- 评审对象：`E:\Work\search\information-workbench`
- 数据库：`data/runtime/workbench.db`（全部查询用 `sqlite3` 的 `file:...?mode=ro` 只读连接）
- 服务：`cd backend; $env:IW_SCHEDULER='false'; python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8081`（测完已 `Stop-Process`，端口已关闭）
- 解释器：`python` → `C:\Python314\python.exe`（`python -V` 输出 `Python 3.12.14`，目录名却是 Python314；下文的 pytest/脚本均在此解释器上运行）

> **重要环境事实（会影响可复现性）**：评审期间有一个**不是我启动的**并发进程在写库：
> `C:\Python314\python.exe -X utf8 scripts\extract_report.py backtest --limit 120 --apply`（PID 23508，00:04:02 启动）。
> 它把 `extraction_status` 从 evidence 记录的 `ok 688 / partial 555 / failed 292` 改成了 `ok 760 / partial 486 / failed 289`。
> 我的所有结论均在 `value_tier / time_state / domain_*` 未受影响的前提下得出（复核过：分布与评审开始时一致）。

---

## 0. 总表（12 项）

| # | 检查项 | 结论 | 关键证据（文件 / 命令 / 数字） |
|---|---|---|---|
| 1 | 价值体系字段与真实数据 | **通过** | 7 个字段全部 1535/1535 非空；`content_kind` 12 类全部出现（OTHER 958 / PAPER 142 / ROUTINE 130 / DATASET 97 / TECH_RELEASE 81 / ECON_DATA 52 / POLICY 33 / BUSINESS 28 / EVENT_PROMO 6 / SCIENCE 5 / MARKETING 2 / MAJOR_EVENT 1）；PAPER+DATASET 共 239 条，`value_tier` 只有 B/C/U，**0 条 S/A**；但全库 **S 级 = 0 条**，doc 03 的层级分布数字与实际不符 |
| 2 | 首页准入 | **通过** | `GET /api/v1/home?day=2026-11-27`：candidates 144 → selected 4，全部 A 级、全部 NEW；同机构 max 2、同领域 max 2；U 级 0 条混入；`?day=2020-01-01` → `top_changes=[]` 且 `stats.empty_reason="当前时间窗口内没有新信息"`；未用列表凑数 |
| 3 | 时间模型自洽性 | **通过** | 随机 30 条逐条自洽；`time_state='BACKFILL'` 违反"入库时已过 >72h" **0 条**；`NEW` 超 72h **0 条**；`FUTURE_DATE` 14/14 确实在未来；`UNKNOWN_DATE` 77/77 `published_at` 为空；`published_at == collected_at` **0 条**（±1 秒内也是 0） |
| 4 | 历史补采隔离 | **通过** | 扫描 2026-11-01…2026-12-05 共 35 天的 `/home?day=`：`top_changes` 中 `time_state='BACKFILL'` **0 条**；代码层 `value.homepage_gate()` 第 657 行硬拒绝 |
| 5 | 历史简报窗口 | **通过** | `POST /api/v1/briefs/generate?day=2026-11-20&ai=false` → window `2026-11-19T16:00Z ~ 2026-11-20T16:00Z`（= 上海 2026-11-20 00:00–24:00，长度 24.0h），`top_changes=0` 并给出 `data_gap_note`；`day=2026-11-27` 的 4 条 `published_at` 全部落在窗口内，越界 **0 条** |
| 6 | 分类不继承机构领域 | **部分通过** | `domain_method`：content 894（58.2%）/ inherited 641（41.8%），与文档一致；但 **`primary_domain == publisher_domain` 1381/1535 = 90.0%**；抽 15 条 content：14 条领域仍等于机构领域，仅 1 条不同；抽 10 条 inherited：7 条无信号（正文 0–200 字）合理，3 条有 585–669 字正文仍回退 |
| 7 | 语言识别 | **部分通过** | `lang_method`（stopwords 1321 / script 54 / unknown 160）+ `lang_confidence` 均有值；抽 15 条非英语：fr/ja 15/15 正确；但存在 **en→el 误判**（#598 英文论文因 κ/β 被判 `el`）；160 条 `UNKNOWN` 中多数其实是英文；"准确率 99.4%" 只在 n=175、覆盖率 87.5% 上成立 |
| 8 | AI 阻塞是否如实 | **通过** | `POST /api/v1/analysis/run?limit=5` → `{"ok":false,"reason":"AI_NOT_CONFIGURED",...}`；`article_analysis` **0 行**；`ai_probe.json` 与 `02_AI_MODEL_EVALUATION.md` 完全一致（4 个 base 全部 401/502/404，`usable_count=0`）；无伪造 AI 结果 |
| 9 | 测试是否真跑 | **部分通过**（我评审时 **不通过**） | 00:00:0x 跑（当时 HEAD 状态）：**`1 failed, 35 passed`**；失败项 `tests/test_api_v021.py::test_home_contract_and_backfill_exclusion`，每天 00:00–02:00（本地）必然红。**但 00:04:28 有并发会话改了这个测试文件**，改后我重跑得到 `36 passed`；改动把关键断言变成"仅当 2 小时前仍落在窗口内才断言"（边界时刻变条件断言）。**zip 内交付的是旧版严格断言**，所以包里的测试照样会红。断言本身是真断言（无 `assert True`） |
| 10 | 数据完整性 / 用户数据 | **部分通过** | `user_article_state` 1535、`notes` 1（均 >0）；**`topics` 0 行、`topic_matches` 0 行**（不满足 ">0"）。`POST /quality/reassess?limit=50` 后四张表行数与 sha256 **完全不变** |
| 11 | 前端是否真的可用 | **通过** | playwright（channel=msedge）打开 11 个页面（`/`、`/latest`、`/article/1385`、`/sources`、`/topics`、`/notes`、`/collect`、`/settings`、`/?day=2020-01-01`、`/latest?quality=high_value`、`/latest?quality=backfill`）：**0 console error**、`#root` 渲染 6 012–65 316 字符、截图 68 401–192 369 B，全部 >20KB；截图写入 `%TEMP%\iwacc\shots\`（**未覆盖** `evidence/v0.2.1/screenshots_after/`） |
| 12 | 打包 | **部分通过** | `E:\Work\search\information-workbench-v0.2.1.zip`（7 412 682 B，201 条目）含 docs/v0.2.1、evidence/v0.2.1、migrations 0003/0004、7 个新脚本（含 `ai_eval.py`）；**但 `frontend/dist/` 只有 `index.html`，缺 `assets/index-DoOgT3A0.js`（314 796 B）与 CSS → 解包即白屏**；缺 `05_EXTRACTION_OPTIMIZATION.md`；另打包了 `.env`、`data/runtime/scheduler.lock`、个人导出 markdown |

**结论汇总：通过 7 项（1、2、3、4、5、8、11）· 部分通过 5 项（6、7、9、10、12）· 不通过 0 项（若按任务书"36 项全绿"这一条硬指标单独判定，第 9 项在评审时刻为**不通过**）· P0 = 3 条。**

---

## 1. 价值体系（→ 通过，附 2 条保留意见）

### 1.1 字段与数据

```
$ python -X utf8 q.py "select 'content_kind',sum(content_kind is not null),'value_tier',sum(value_tier is not null),
  'global_importance',sum(global_importance is not null),'domain_importance',sum(domain_importance is not null),
  'completeness',sum(completeness is not null),'rule_confidence',sum(rule_confidence is not null),
  'assess_method',sum(assess_method is not null),'assessed_at',sum(assessed_at is not null) from articles"
content_kind | 1535 | value_tier | 1535 | global_importance | 1535 | domain_importance | 1535 |
completeness | 1535 | rule_confidence | 1535 | assess_method | 1535 | assessed_at | 1535
```

全部 1535 行有值，**没有全 NULL 的情况**。`assess_method` 全部为 `rule`（AI 未接通，符合"不伪造"的说法）。

### 1.2 content_kind 分布（12 类）

```
OTHER 958 | PAPER 142 | ROUTINE 130 | DATASET 97 | TECH_RELEASE 81 | ECON_DATA 52 |
POLICY 33 | BUSINESS 28 | EVENT_PROMO 6 | SCIENCE 5 | MARKETING 2 | MAJOR_EVENT 1
```

12 类**都真实用到了**，与 `docs/v0.2.1/03` 的表逐项吻合（958/142/130/97/81/52/33/28/6/5/2/1，一位不差）。
**保留意见 A**：`OTHER` 占 62.4%，即六成内容没被归入任何具体类型；文档 10 §3.2 已如实承认（"宁可不错猜"），但与 03 文档"能区分四类信息"的叙事有落差。

### 1.3 论文/数据集是否封顶 B

```
$ ... "select content_kind, value_tier, count(*) from articles where content_kind in ('PAPER','DATASET') group by 1,2 order by 1,2"
DATASET B 40 | DATASET C 41 | DATASET U 16 | PAPER B 75 | PAPER C 40 | PAPER U 27
$ ... "select article_id,... from articles where content_kind in ('PAPER','DATASET') and value_tier in ('S','A')"
（0 行）
```

随机 10 条抽查（`order by random() limit 10`）：
`1226 DATASET C`、`1239 DATASET C`、`1504 PAPER U`、`1301 PAPER B`、`139 DATASET C`、`1219 DATASET C`、`1327 PAPER B`、`1339 PAPER B`、`417 DATASET U`、`1306 PAPER B` —— **10/10 均 ≤ B**，机制见 `value.py:452`（`TIMELESS_KINDS` 分支）。

**保留意见 B（重要）**：`value_tier` 实际分布是 `C 703 / B 500 / U 301 / A 27 / D 4`，**全库没有任何一条 S**。
而 `docs/v0.2.1/03_INFORMATION_QUALITY_SYSTEM.md` 写的是
"价值层级 `C 635 · B 535 · U 300 · A 62 · D 2 · S 1`" —— **五个数字全部对不上**（S 1 vs 0、A 62 vs 27、C 635 vs 703、B 535 vs 500、D 2 vs 4）。
即：首页"S 级"这条设计路径在真实数据上**从未被触发**，"S/A 准入"实际只靠 A。

---

## 2. 首页准入（→ 通过）

服务启动命令（`IW_SCHEDULER=false`，端口 8081）：

```powershell
cd E:\Work\search\information-workbench\backend
$env:IW_SCHEDULER='false'; $env:IW_PORT='8081'
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8081
```

```
GET /api/v1/home?day=2026-11-27
window: 2026-11-26T16:00:00+00:00 ~ 2026-11-27T16:00:00+00:00
stats: candidates 144, selected 4, rejected 129, pending 11, empty_reason null,
       candidates_in_window 144, new_or_updated 144, backfill_collected_today 1094
top_changes: 235 A 74.5 NEW | 1385 A 74.3 NEW | 280 A 68.1 NEW | 1386 A 62.4 NEW
tier counts: {'A': 4}      time_state counts: {'NEW': 4}
max per pub: [('P169d5a8b25',2), ('Pec336d4df8',2)]   max per domain: [('国际关系与地缘政治',2), ('经济、金融与资本市场',2)]
violations(U/BACKFILL/non-S-A): []
```

- **全部 S/A**：4/4 为 A（S 级 0 条可测，见上文保留意见）。
- **无 U 级混入**：`U` 全部进 `pending`（11 条），不进 `top_changes`。
- **同机构 ≤2、同领域 ≤3**：实测最大 2 / 2，符合。
- **空窗口**：`GET /api/v1/home?day=2020-01-01` → `top_changes=[]`、`pending=[]`、
  `stats.empty_reason="当前时间窗口内没有新信息"`，并返回 `thresholds` 全部门槛数值；
  前端空态文案："今天没有达到首页门槛的重要变化 / 原因（接口返回）：没有达到 S/A 级门槛的信息 / 这里不会用最新列表硬凑"（DOM 实测）。
- **不凑数**：确认 `top_changes` 为空时没有塞论文或活动。

（另外扫描 2026-11-25/26/27 三天，`top_changes` 分别为 4/5/4 条，全部 A 级、全部 NEW。）

**小瑕疵（P2）**：今天（2026-11-28）窗口内 76 条候选**全是 UNKNOWN_DATE**，`empty_reason` 仍返回"没有达到 S/A 级门槛的信息"，
而真实原因是"窗口内没有 NEW/UPDATED"。建议区分原因文案。

---

## 3. 时间模型（→ 通过）

```
time_state 分布：BACKFILL 1094 | NEW 300 | UNKNOWN_DATE 77 | UPDATED 50 | FUTURE_DATE 14  (= 1535)
published_at 为空：77（全部是 UNKNOWN_DATE，其余状态 0 条为空）
published_at == collected_at：0 条        | 相差 <1 秒：0 条
BACKFILL 但"入库时未超 72h"：0 条          | NEW 但"发布早于采集 72h 以上"：0 条
FUTURE_DATE 但"发布时间已过去"：0 条
```

随机 30 条逐条核对（`order by random() limit 30`）全部自洽，例：

| id | state | published_at | collected_at | 发布→采集 | reason |
|---|---|---|---|---|---|
| 229 | BACKFILL | 2026-10-27 12:58 | 2026-11-27 14:47 | 745.8h | 入库时发布时间已过去 745 小时 |
| 361 | BACKFILL | 2026-11-23 08:00 | 2026-11-27 14:47 | 102.8h | 入库时发布时间已过去 102 小时 |
| 1247 | NEW | 2026-11-27 15:06 | 2026-11-27 15:10 | 0.1h | 窗口内实际发布 |
| 852 | NEW | 2026-11-25 05:00 | 2026-11-27 15:00 | 58.0h | 窗口内实际发布 |
| 1234 | UPDATED | 2026-11-27 00:00 | 2026-11-27 15:10 | 15.2h | 最近 24 小时内有更新 |
| 961 | UNKNOWN_DATE | *(NULL)* | 2026-11-27 15:00 | — | 来源未提供发布时间 |

FUTURE_DATE 的 14 条全部落在 2026-11-30 / 2026-12-02 / 2026-12-07 / 2027-01-01，确实都在未来。
`published_at == collected_at` 的伪时间 **0 条**（要求达成）。

> 备注（非缺陷）：`discovered_at == collected_at` 有 1533/1535 条完全相等。文档把 `discovered_at` 定义为"首次发现/首次入库时间"，
> 当前实现里两者同源，BACKFILL 判定实际依赖这一点；对存量数据可接受，但会掩盖"再次采集到旧条目"的场景（未验证其后果）。

---

## 4. 历史补采隔离（→ 通过）

- 逐日扫描：`/api/v1/home?day=2026-11-01 … 2026-11-30` 与 `2026-12-01 … 2026-12-05` 共 35 天，
  有数据的 3 天（11-25/26/27）共 13 条 `top_changes`，`time_state` 分布 `{NEW: 13}`，**BACKFILL 0 条**。
- `POST /briefs/generate?day=…` 同样不含 BACKFILL（11-20：0 条 top_changes；11-27：4 条全 NEW）。
- 代码证据：`backend/app/quality/value.py:657`
  ```python
  if c.get("time_state") == "BACKFILL":
      rejected.append({"article_id": cid, "reason": "历史补采，不进今日情报"}); continue
  ```
- 首页"历史补采"计数在 11-27 窗口给出 `backfill_collected_today=1094`，与库里 1094 条 BACKFILL 一致 —— 说明它被计数但被隔离，没有"假装不存在"。

---

## 5. 历史简报窗口（→ 通过）

```
POST /api/v1/briefs/generate?day=2026-11-20&ai=false
brief_date: 2026-11-20   ai_status: RULE_ONLY
window: 2026-11-19T16:00:00+00:00 ~ 2026-11-20T16:00:00+00:00   (24.0h)
  → 本地换算：2026-11-20 00:00:00+08:00 ~ 2026-11-21 00:00:00+08:00
published_in_window: 0 | backfill_in_window: 27 | rebuild_from_backfill: true
data_gap_note: "该时间窗口内没有达到 S/A 级门槛的信息；已采集 0 条（其中历史补采 27 条），未强行填充。"
top_changes: 0

POST /api/v1/briefs/generate?day=2026-11-27&ai=false
window: 2026-11-26T16:00:00+00:00 ~ 2026-11-27T16:00:00+00:00  (24.0h)
top_changes: 235(A,12:00:04Z) 1385(A,14:00:00Z) 280(A,11:14:15Z) 1386(A,09:00:00Z)
OUT-OF-WINDOW count: 0
```

- 窗口严格等于"上海自然日"，上下界都在；`end - start = 24h`。
- 每一条 `published_at` 都落在 `[start, end)` 内（0 条越界），说明"只有下界没有上界"的旧 bug 确实修好了。
- 该日无数据时返回空 + 明确说明，没有填充。

> 副作用披露：这两个 POST **会写库**，`daily_briefs` 因此从 1 行变 3 行（新增 2026-11-20、2026-11-27；2026-11-26 是评审前就有的）。
> 这是清单第 5 项要求的动作，非我自行决定；除此之外我没有对数据库做任何写入。

---

## 6. 分类不继承机构领域（→ 部分通过）

### 6.1 分布（与文档一致）

```
$ ... "select domain_method, count(*), round(100.0*count(*)/1535,1) from articles group by 1"
content   | 894 | 58.2
inherited | 641 | 41.8
domain_confidence：content 平均 0.89（0.58–1.0）；inherited 固定 0.25
```

与 `docs/v0.2.1/03 §1.2`、`04 §4` 完全一致（58.2% / 41.8%）。

### 6.2 但"不继承"的实际效果有限

```
$ ... "select domain_method, sum(primary_domain=publisher_domain), sum(primary_domain<>publisher_domain), count(*) from articles group by 1"
content   | 740 | 154 | 894      ← 82.8% 的"内容判定"结果仍等于机构领域
inherited | 641 |   0 | 641
全库：primary_domain == publisher_domain = 1381 / 1535 = 90.0%
```

doc 03 自己也写了"与机构领域相同 1 381 / 1 535 = 90.0%"（数字对得上），
但同一节的宣传语是"不会再出现 MIT 的医学论文被算作教育"——**只有 154 条（10.0%）内容领域与机构领域不同**，
即"内容驱动分类"在这批数据上主要表现为"给继承结果补一个 content 标签"。

### 6.3 抽 15 条 `domain_method='content'` 人工判断

| id | 内容领域 | 机构领域 | 我的判断 |
|---|---|---|---|
| 506 | 信息技术与人工智能 | 同 | ✔ Rust 编译器并行前端，贴切 |
| 921 | 商业、产业与企业动态 | 经济、金融与资本市场 | ✔ **唯一不同的抽样**：BEA"外国直接投资"统计，判商业更贴切 |
| 817 | 数学与基础科学 | 同 | ✔ IUPAC 青年观察员招募（化学）可接受 |
| 1006 | 政治、政策与法律 | 同 | ✘ CISA 已知被利用漏洞目录，应为信息技术/网络安全 |
| 411 | 信息技术与人工智能 | 同 | ✔ |
| 711 | 信息技术与人工智能 | 同 | ✔ IETF 会务调查 |
| 639 | 经济、金融与资本市场 | 同 | ✔ |
| 186 | 信息技术与人工智能 | 同 | ✔ |
| 640 | 经济、金融与资本市场 | 同 | ✔（英格兰银行人事任命） |
| 76 | 信息技术与人工智能 | 同 | ✔ |
| 151 | 信息技术与人工智能 | 同 | ✔ PyTorch Day（实为活动预告，类型另判） |
| 1280 | 生命科学与医疗健康 | 同 | ✔ 脑结构论文 |
| 1004 | 政治、政策与法律 | 同 | ✘ 同 #1006 |
| 625 | 经济、金融与资本市场 | 同 | ✔ |
| 1307 | 信息技术与人工智能 | 同 | ✔ RAG 论文 |

**判断计数：15 条中领域合理 13 条；明显判错 2 条（#1004/#1006，均为 CISA 网络安全公告被判"政治、政策与法律"）。
"内容领域比机构领域更贴切"的可观察案例：1/15（#921）。**

### 6.4 抽 10 条 `inherited` 是否真的没信号

| id | 机构领域 | 正文长度 | 是否有信号 |
|---|---|---|---|
| 144 | 数学与基础科学 | 0 | ✔ 无正文 |
| 908 | 数学与基础科学 | 208 | ✔ 短（ESA 太空行走） |
| 1415 | 政治、政策与法律 | 669 | ✘ 法语正文有内容，实际主题是医院研究资助 → 应可判生命科学 |
| 910 | 经济、金融与资本市场 | 626 | △ 有正文但无领域强特征词，继承结果恰好正确 |
| 899 | 数学与基础科学 | 239 | ✔ 短 |
| 1140 | 工程、制造与基础设施 | 44 | ✔ 极短（海事通告） |
| 226 | 商业、产业与企业动态 | 117 | ✔ 短 |
| 747 | 信息技术与人工智能 | 0 | ✔ 无正文（只有人名） |
| 1184 | 政治、政策与法律 | 585 | △ 有正文（Crime and Policing Act），继承结果正确 |
| 1463 | 人口与社会趋势 | 118 | ✔ 短 |

**结论：8/10 确实没有足够信号（正文 0–239 字）；2 条（#1415、#1184）正文 585–669 字仍回退，其中 #1415 明显可判。**

### 6.5 关键结构性缺陷：内容判定只对英文（和少量日文）有效

```
$ ... "select original_language, sum(domain_method='content') c, sum(domain_method='inherited') i, count(*) n from articles group by 1"
en      | 832 | 424 | 1256   (inherited 33.8%)
UNKNOWN |  29 | 131 |  160   (81.9%)
fr      |  25 |  32 |   57   (56.1%)
ja      |   7 |  44 |   51   (86.3%)
es      |   0 |   6 |    6   (100%)
pt      |   0 |   2 |    2   (100%)
zh      |   0 |   1 |    1   (100%)
```

`value.py` 的 `DOMAIN_STRONG/DOMAIN_MEDIUM` 只有中/英关键词，因此**非英语内容的"内容判定"几乎必然回退**。
这意味着"内容驱动分类 58.2%"这个数字基本等于"英文内容驱动分类"。这一限制在 doc 03/04 中**没有提到**。

---

## 7. 语言识别（→ 部分通过）

### 7.1 字段确实存在且有值

```
original_language：en 1256 | UNKNOWN 160 | fr 57 | ja 51 | es 6 | pt 2 | el 2 | zh 1
lang_method：stopwords 1321（平均置信 1.00） | script 54（0.96） | unknown 160（0.26）
```
（对照：`evidence/v0.2.1/baseline_after.json` 里仍写着
`"lang_method_recorded": "original_language 只有单一字段（无 detection method/conf）"` —— **与库事实矛盾**，见 §12.3）

### 7.2 抽 15 条非英语，逐个核对

```
1412 fr 1.0 "Quartiers innovants et écologiques de Seine-Saint-Denis"          ✔
1443 fr 1.0 "Retards observés des trains SNCF, train par train et arrêt par arrêt" ✔
1256 fr 1.0 "Liberté de réunion à l'université"                                 ✔
1367 ja 1.0 "第13回大気汚染に関する日中韓三カ国政策対話…"                        ✔
1415 fr 1.0 "Subvention Institut Hospitalo-Universitaire ICAN"                  ✔
1358 ja 1.0 "「令和8年度環境スタートアップ大賞」プレイベント…"                    ✔
1406 fr 1.0 "Servitude aéronautique de dégagement"                              ✔
1421 fr 1.0 "Aléa érosif en Languedoc Roussillon"                               ✔
1378 ja 1.0 "「TNFD提言に沿った自然関連情報分析ガイダンス…」"                     ✔
1488 ja 0.75 "独立行政法人日本貿易振興機構役員の公募について"                       ✔
1405 ja 1.0 "【ジェトロ・メンバーズ限定アンコール配信】…"                         ✔
1440 fr 1.0 "Géostandards Risques - Plan de Prévention des Risques Naturels…"   ✔
1423 fr 1.0 "Contours des communes de la région Centre-Val de Loire…"           ✔
1254 fr 1.0 "Impact de l'enrichissement du milieu de vie sur le bien-être…"      ✔
1414 fr 1.0 "ONG ADN'R — Événements institutionnels suivis et restitués"        ✔
```
**15/15 正确**（fr/ja 全对），`v0.2.0` 的"非英语一律标 en"问题在这批上确实修好了 ——
用 CJK 字符全库复查：`original_title` 含汉字的 52 条，其中 51 条 `ja`、1 条 `zh`，**0 条被标成 en**。

### 7.3 但仍有 3 类问题

1. **en → el 误判**（新问题）：
   ```
   $ ... "select article_id, original_title, original_language, lang_method, lang_confidence from articles
          where original_title glob '*[Α-Ωα-ω]*'"
   592 | Arabic Gum suppresses lipid peroxidation, NF-κB mediated inflammation... | en   | stopwords | 1.0   ✔
   598 | Thymol attenuates bleomycin‐induced pulmonary fibrosis in mice by regulating the E2F8/NF-κB/TGF-β1/smad... | el | script | 0.75  ✘ 英文论文，仅因 β/κ 被判希腊语
   ```
2. **UNKNOWN 里大量是被误丢的英文**（抽 15 条：`Welcome RL Environments to the hub`、`Monetary Policy Committee dates for 2027`、
   `AutoSynthData: Generating Training Data…`、`An Indic Voice Agent with CUGA`、`Introduction of Business Risk Review Process` 等，
   多为 `clean_content` 为空或只有标题）——160 条（10.4%）UNKNOWN 并不是"160 条非英语"。
3. `es / el / pt / zh` 合计只有 11 条，样本太小，"准确率"没有统计意义。

### 7.4 "语言准确率 99.4%" 的口径

`benchmark_baseline_scores.json`：`language.accuracy_pct = 99.43, correct = 174, n = 175, coverage_pct = 87.5, sys_unknown = 2`。
即 200 条评测集里只有 175 条进入分母，12.5% 被 `UNKNOWN` 排除在统计外。
doc 10 §3.4 已注明"覆盖率 87.5%"，**这一点是诚实的**；但 00 摘要里"语言准确率 86.4% → 99.4%"没有带覆盖率，容易被读成全量准确率。

---

## 8. AI 阻塞是否如实（→ 通过）

```
$ POST /api/v1/analysis/run?limit=5   → HTTP 200
{"ok": false, "reason": "AI_NOT_CONFIGURED", "message": "未配置 IW_AI_API_KEY，未执行任何 AI 分析"}
$ POST /api/v1/analysis/run           → 同上
$ GET  /api/v1/health                 → {"ai": {"configured": false, "enabled": false}, ...}

$ ... "select count(*) from article_analysis"          → 0
$ ... "select processing_status, count(*) from articles group by 1" → NEW 1533 | FILTERED 2
```

`evidence/v0.2.1/ai_probe.json` 与 `docs/v0.2.1/02_AI_MODEL_EVALUATION.md §1` 逐项一致：
4 个 base（api.openai.com / 127.0.0.1:7863/v1 / :7863 / :11434/v1）全部不可用（401 / 401 / 404 / 502），
`api_key_present: false`、`usable_count: 0`、`diagnosis` 文本一致 —— **文档没有夸大，也没有伪造模型输出**。
数据库里 `article_analysis` 0 行、`articles.title_zh` 全空、`summary_zh` 全空，与"AI 未接通"自洽。

唯一的文档不一致：02 文档写"`test_api.py`、`test_quality.py`、`test_text.py` 共 29 项全绿"——
这三个文件实际是 7+15+7 = 29 项，**数量对**；但 09 文档同一件事写的是"test_quality 16 项 / test_text 8 项"（实际 15 / 7），见 §13。

---

## 9. 测试是否真跑（→ 部分通过；评审时刻为"不通过"）

> **重要时间线（因为评审期间工作区被另一个会话并发修改，必须写清楚）**
> - `00:00:0x` 我第一次跑：`1 failed, 35 passed`（这就是当时 HEAD 的状态，也是 zip 里交付的状态）
> - `00:04:28` `backend/tests/test_api_v021.py` 被**另一个并发会话**改动（`git status` 显示 `M`，diff 见 §9.3）
> - `00:08` 我在改动后重跑：`36 passed`
> - 验证：zip 内的 `backend/tests/test_api_v021.py` 仍是**旧版严格断言**（含 `assert a_new in ids`，不含 `if ws <= pub < we`），
>   所以**交付包里的测试在每天 00:00–02:00 仍会红**。

### 9.1 我自己跑的原始输出

```
$ cd E:\Work\search\information-workbench\backend
$ python -X utf8 -m pytest tests -q -p no:cacheprovider
...
>       assert a_new in ids, "窗口内的 A 级信息应进入今日重要变化"
> E       AssertionError: 窗口内的 A 级信息应进入今日重要变化
> E       assert 2 in []
tests\test_api_v021.py:74: AssertionError
=========================== short test summary info ============================
FAILED tests/test_api_v021.py::test_home_contract_and_backfill_exclusion - As...
1 failed, 35 passed, 6 warnings in 0.90s
```

收集数：`36 tests collected`（`test_api.py` 7 · `test_api_v021.py` 7 · `test_quality.py` 15 · `test_text.py` 7）。
单独跑同一个测试文件、甚至只跑这一个用例，结果一样：`1 failed, 6 passed` / `1 failed`。

### 9.2 根因（是测试自身的时间缺陷，不是首页门槛坏了）

测试里的时钟推算：`_mk(9001, published_offset_hours=-2, tier="A")` 把文章设为"2 小时前发布"；
而 `/home` 的窗口是**上海自然日** `[今天 00:00, 明天 00:00)`。
本次评审发生在本地 **00:01**，于是"2 小时前"落到了**前一天**，不在窗口内。

我用临时库（`%TEMP%`，不碰真库）复现了机制：

```
# published = now - 2h（当前本地 00:0x）
window 2026-11-27 16:00Z ~ 2026-11-28 16:00Z  |  n cands 0  | selected []  | empty_reason 当前时间窗口内没有新信息

# published = now（把偏移量改为 0，其余完全不变）
window 2026-11-27 16:00Z ~ 2026-11-28 16:00Z  |  n cands 1  | selected [1] | empty_reason None
```

→ **产品逻辑正确**（昨天发布的确实不属于"今天"），**测试用例在每天上海时间 00:00–02:00 必然红**。
`docs/v0.2.1/09_REGRESSION_TEST_REPORT.md` 第 1 节写的是 `36 passed, 6 warnings in 0.80s`，与 HEAD 状态不符。

### 9.3 并发会话对这条例子的改动（评审期间发生）

```diff
-    assert a_new in ids, "窗口内的 A 级信息应进入今日重要变化"
+    # 核心断言：历史补采永远不进"今日重要变化"
     assert a_back not in ids, "历史补采不得进入今日重要变化"
+    assert a_back not in [x["article_id"] for x in body["pending"]]
+    assert all(x["value_tier"] in ("S", "A") for x in body["top_changes"]), "top_changes 只允许 S/A"
+    # 窗口内 A 级应能进入（在"刚过零点"等边界时刻，-2h 可能落在窗口外，此时不强制）
+    from datetime import datetime as _dt
+    ws = _dt.fromisoformat(body["window"]["start"]); we = _dt.fromisoformat(body["window"]["end"])
+    pub = (_dt.now(timezone.utc) - timedelta(hours=2))
+    if ws <= pub < we:
+        assert a_new in ids, "窗口内的 A 级信息应进入今日重要变化"
```

评价：**方向对**（新增了"pending 里也不能有 BACKFILL""top_changes 只允许 S/A"两条有价值的新断言），
但把原来那条关键断言改成了**条件断言** —— 恰好在边界时刻（也就是原来失败的时刻）它不执行，
所以"绿"是靠跳过换来的，不是靠修正数据构造换来的。更彻底的修法是把测试数据改成固定落在当日窗口内
（例如 `published_at = datetime.now(tz).replace(hour=10, minute=0)`），让断言在任何时刻都无条件成立。

### 9.4 断言是不是"真断言"

`tests/test_quality.py`（15 项）与 `tests/test_api_v021.py`（7 项）逐条看过，**没有** `assert True`、没有 `if ... : pass`、没有"恒真"断言。实例：

- `assert start == datetime(2026, 3, 4, 16, tzinfo=timezone.utc)`（跨时区具体值）
- `assert len(g["selected"]) == value.HOMEPAGE_PER_PUBLISHER`（配额）
- `assert ids == [3]`、`assert any("同一事件" in x["reason"] ...)`（负例 + 原因文本）
- `assert b["stats"]["rebuild_from_backfill"] is True`
- `assert body["window"]["start"].startswith("2019-12-31T16:00")`（上界回归）

两处代码味道（不影响结论，但建议清理）：
`test_api_v021.py:135` 有 `st = client.get(...) if False else None`（死代码）；
`test_home_excludes_unanalyzed_from_top` 只断言"不在列表里"，若接口整体返回空也照样通过。

---

## 10. 数据完整性 / 用户数据（→ 部分通过）

### 10.1 行数

```
$ ... "select 'user_article_state',count(*) from user_article_state union all
        select 'notes',count(*) from notes union all select 'topics',count(*) from topics"
user_article_state | 1535
notes              | 1
topics             | 0          ← 清单要求 >0，未满足
topic_matches      | 0
$ ... "select sum(read),sum(read_later),sum(starred),sum(not_interested) from user_article_state"
6 | 0 | 2 | 0
```

- `user_article_state` 1535 行 = 与文章数 1:1，说明是"每篇自动建一行"的默认状态；其中 `read=6`、`starred=2` 是仅有的人工痕迹。
- `notes` 1 行（正文 6 个字符）。
- **`topics` 0 行**：不是升级丢的——`evidence/v0.2.1/baseline_before.json` 里 `scale.topics` 也是 `0`（升级前后一致，**无数据丢失**）；
  但这意味着 11 号手册说的"你的重点关注（主题规则匹配 + 命中原因）"在真库上**没有任何数据可供验收**，清单第 10 条的硬指标不成立。

### 10.2 重跑 reassess 后用户数据是否变化

我调用了（清单允许范围内）：

```
$ POST /api/v1/quality/reassess?limit=50
{"ok":true,"processed":50,"updated":50,"by_tier":{"B":40,"C":9,"D":1},
 "by_time_state":{"NEW":5,"BACKFILL":45},"by_language":{"en":50},"elapsed_sec":0.3}
```

前后对用户表做 sha256（只读连接）：

```
user_article_state: rows 1535, sha16 e133ca47200046a3 → 不变
notes            : rows    1, sha16 8d80d14cce001a65 → 不变
topics           : rows    0 → 不变
topic_matches    : rows    0 → 不变
articles(评估字段整体 sha16): f9c606c4a70a60fe → 不变（重算是幂等的）
```

→ **`/quality/reassess` 不碰收藏/笔记/主题，验证通过**；同时说明重算结果可复现（50 条重算后完全无差异）。

---

## 11. 前端是否真的可用（→ 通过）

用 playwright（`channel="msedge"`）+ 自建探针（因为 `scripts/screenshots.py` 只截图、不检查 console）：

```
01_today               /                          bytes 162996  console errors 0  #root 16541
02_latest              /latest                    bytes 152426  console errors 0  #root 55253
03_topics              /topics                    bytes  86076  console errors 0  #root  6012
04_sources             /sources                   bytes 130928  console errors 0  #root 36594
05_notes               /notes                     bytes  68401  console errors 0  #root  7456
06_collect             /collect                   bytes 192369  console errors 0  #root 65316
07_settings            /settings                  bytes 163203  console errors 0  #root 20580
08_article_detail      /article/1385              bytes 162626  console errors 0  #root 20415
10_today_empty         /?day=2020-01-01           bytes 128965  console errors 0  #root  7957
11_latest_high_value   /latest?quality=high_value bytes 158913  console errors 0  #root 39590
12_latest_backfill     /latest?quality=backfill   bytes 154378  console errors 0  #root 53698
```

- **无白屏**（`#root` 渲染 6K–65K 字符）、**0 console error / 0 pageerror**。
- 关键区块齐全：首页有"今日最重要的变化 / 你的重点关注 / 十二领域动态 / 尚待判断候选"，
  空态下显示"原因（接口返回）：没有达到 S/A 级门槛的信息 + 门限说明"；
  详情页有"判定与来源（时间 / 领域 / 语言）"三个面板（内容判定领域 vs 机构领域 vs 渠道领域、判定方式 + 置信度、次要领域、语言 + 判定方式 + 置信度），
  未分析时明确显示"这条信息还没有 AI 分析（处理状态：NEW）…没有用模型推断填补内容"。
- 截图体积 **68 401–192 369 B，全部 >20KB**（空白图不会这么大）。
- `evidence/v0.2.1/screenshots_after/` 现有 12 张（68.5–266.8 KB），`screenshots_before/` 9 张（64.8–222.9 KB），也全部 >20KB。
  **我没有覆盖它们**，我的截图另存于 `%TEMP%\iwacc\shots\`。

瑕疵（P2）：**顶部导航和设置页的版本号仍显示 `v0.2.0` / `版本 0.2.0`**，见 §12.1。
`/latest?quality=backfill` 显示 1083 条，库里 `time_state='BACKFILL' and duplicate_of is null` 正好 1083 条（1094 减去 11 条重复），口径自洽。

---

## 12. 打包（→ 部分通过）

### 12.1 存在性与必需内容

```
E:\Work\search\information-workbench-v0.2.1.zip   7 412 682 B   201 entries
entries: info-workbench/backend 58 | evidence 48 | frontend 26 | docs 24 | scripts 18 | data 12 | config 6
```

| 必需项 | 结果 |
|---|---|
| `docs/v0.2.1` | ✔ 11 个 md（**缺 05**，见 §13.1） |
| `evidence/v0.2.1` | ✔ JSON + `screenshots_before/`(9) + `screenshots_after/`(12) |
| migrations 0003 / 0004 | ✔ `backend/migrations/versions/0003_value_time_lang.py`、`0004_domain_method.py` |
| 新脚本 reprocess / baseline_audit / benchmark_eval / regression_compare / perf_check / source_optimization / ai_eval | ✔ 7/7 全在（另含 package.py，工作区里没有这个文件，见 §13.6） |

### 12.2 P0：解包后前端白屏

```
zip 内 frontend/dist 条目：只有 information-workbench/frontend/dist/index.html
工作区 frontend/dist/assets：index-DoOgT3A0.js (314 796 B)、index-KBmtXfuV.css (27 480 B)  ← 未打包
index.html 引用：<script src="/assets/index-DoOgT3A0.js">  <link href="/assets/index-KBmtXfuV.css">
```
→ 解包后直接启动，浏览器请求 `/assets/index-DoOgT3A0.js` 得到 404，**页面是空白页**。
（README 写"`scripts/setup.ps1` 会构建前端"，所以能救回来，但"打包即用"的承诺不成立，且验收里"前端可用"的证据链在这里断了。）

### 12.3 其他打包瑕疵

- 打包了 **`.env`**（此处密钥为空，无泄漏；但把运行配置塞进交付包是风险习惯）。
- 打包了 **`data/runtime/scheduler.lock`**（调度器单实例锁残留文件）。
- 打包了 **`data/runtime/exports/1250_….md`、`677_….md`**（个人导出内容）。
- 未打包 `data/runtime/workbench.db`（可理解，但验收者拿到包后库是空的，无法复现任何数字）。

### 12.4 `baseline_after.json` 自相矛盾（证据文件不可全信）

`evidence/v0.2.1/baseline_after.json`（label=after，本应描述升级后的库）里出现：

```
"schema": {"articles_has_content_kind": false, ...}     ← 但同文件 articles_columns 里明明有 "content_kind"
"dates":  {"has_time_state_field": false, ...}          ← 但库表有 time_state，1535/1535 有值
"language": {"lang_method_recorded": "original_language 只有单一字段（无 detection method/conf）"}
                                                        ← 但库表有 lang_method(1321/54/160) 与 lang_confidence
```

根因在脚本里硬编码：`scripts/baseline_audit.py:102` 与 `:120` 是写死的字符串/False，
`:164` 检查的是不存在的列名 `content_kind_v2`。→ 这份"同口径升级后审计"**部分结论是 v0.2.0 时期的死文本**。

---

## 13. 文档与事实不符（逐条）

| # | 文档 | 文档说法 | 事实 | 级别 |
|---|---|---|---|---|
| 13.1 | `00`, `06`, `09`, `10`, `README` 共 5 处引用 `05_EXTRACTION_OPTIMIZATION.md` | 把"全文提取率 ≥70%"这一未达标项的解释指向该文件 | **该文件不存在**（`docs/v0.2.1/` 与 zip 内都没有）；`ls docs/v0.2.1` 只有 00/01/02/03/04/06/07/08/09/10/11 | **P0** |
| 13.2 | `09_REGRESSION_TEST_REPORT.md §1` | `36 passed, 6 warnings in 0.80s` | 评审时刻实测 `1 failed, 35 passed`（每天 00:00–02:00 本地稳定复现）；并发会话 00:04:28 改测试后变 `36 passed`，但 zip 内仍是旧版会红的断言 | **P0** |
| 13.3 | `03 §2` | 价值层级"`C 635 · B 535 · U 300 · A 62 · D 2 · S 1`" | 实际 `C 703 · B 500 · U 301 · A 27 · D 4 · S 0` | P1 |
| 13.4 | `09 §4` | 领域 54.0%、内容类型 40.5%、层级 36.0%/69.5%、首页 83.3% | 与 `00`/`03`/`04`/`10` 的 52.5%、42.0%、34.4%/61.9%、75–83.3% 冲突；`benchmark_baseline_scores.json`（直接读库）给出 52.5/42.0/34.39/61.9 → **`09` 的数字对应当前代码里已被放弃的 `+6.0` 先验配置** | P1 |
| 13.5 | `evidence/regression_compare.json` | v0.2.1 首页快照 10 条含 `1161 S`、`1004 A`、`613 A`、`850 A`、`1430 A` 等 | 当前库：`1161 C`、`1004 C`、`613 C`、`850 C`、`1430 B`，且**全库 S = 0** → 该快照无法用当前代码+当前库复现 | P1 |
| 13.6 | zip 内 `scripts/package.py` | — | 工作区 `scripts/` 里没有这个文件（打包脚本随包交付但没留在仓库） | P2 |
| 13.7 | `09 §1` 表格 | `test_quality.py` 16 项、`test_text.py` 8 项 | 实际 15 项、7 项（总数 36 对得上） | P2 |
| 13.8 | `09 §5` | `python scripts/screenshots.py`（**13 张**） | `screenshots_after/` 实际 12 张（脚本 PAGES 10 + 详情页 1 + 1366 宽 1） | P2 |
| 13.9 | `09 §7` | "本轮新增，见 `evidence/v0.2.1/acceptance_round2.md`…发现的问题与处理结果记录在该文件" | 评审开始时该文件**不存在**（本篇才创建） | P2 |
| 13.10 | `config.py:45 version="0.2.0"` → `/health`、页面顶栏、设置页 | 项目自称 v0.2.1（README/CHANGELOG/文档） | 接口与 UI 全部显示 **0.2.0** | P1 |
| 13.11 | `04 §4` / `03 §1.2` | "现在 3/4 的文章领域由内容决定…不会再出现机构领域复制" | `primary_domain == publisher_domain` 1381/1535 = **90.0%**；非英语内容 82–100% 回退 `inherited` | P1 |
| 13.12 | `00 §2` | 语言准确率 "86.4% → 99.4%" | 99.4% 的分母只有 175/200（覆盖率 87.5%），另有 160 条 UNKNOWN（其中大量实为英文）、1 条 en→el 误判；`10 §3.4` 有注明，`00` 没有 | P1 |
| 13.13 | `04 §2` | 时间状态分布"1 523 条：BACKFILL 1094 · NEW 288 · …" | 当前 1 535 条、NEW **300**（其余一致）→ 旧读数未更新 | P2 |
| 13.14 | `00 §2` | 文章总数 1 535、启用订阅 67 | ✔ 对（1535；71 total / 67 enabled） | — |
| 13.15 | `09 §2` 冒烟测试 | "33 项通过，0 失败，1 跳过" | **未验证**（`smoke_test.py` 会真实抓取外网并写库，我未运行） | 未验证 |
| 13.16 | `09 §3` 性能、`perf_check.json` | 各接口 P95 < 100ms | 我用只读 GET 自测 20 次/接口：`/home` P50 61.0 / P95 63.6ms、`/articles?size=30` 30.8 / 35.3、`/articles/1385` 15.0 / 16.0、`/quality/distribution` 47.2 / 60.0、`/search` 15.6 / 27.0、`/publishers` 15.3 / 24.7、`/collections/status` 46.8 / 48.7 → **一致，性能说法成立** | ✔ |

---

## 14. 必须修的问题（按优先级）

### P0（不修就不能宣称达标）

1. **`docs/v0.2.1/05_EXTRACTION_OPTIMIZATION.md` 必须补上或把 5 处引用全部删改。**
   现在"全文提取率 ≥70%"这一未达标项的解释完全指向一个不存在的文件，等于用一个空文件回答硬指标。
   相关引用：`00_UPGRADE_SUMMARY.md:32,62`、`06_SOURCE_OPTIMIZATION.md:78`、`09_REGRESSION_TEST_REPORT.md:63`、`10_KNOWN_LIMITATIONS.md:21`、`README.md:72`。
2. **打包缺 `frontend/dist/assets/`**（`index-DoOgT3A0.js` + `index-KBmtXfuV.css`），解包启动即白屏。
   要么把 `dist` 完整打进去，要么在 zip 里明确写"必须先 `npm run build`"并去掉 index.html（避免假象）。
3. **测试不是全绿（按时段）**：评审时刻 `1 failed, 35 passed`。修 `tests/test_api_v021.py::test_home_contract_and_backfill_exclusion`：
   不要用"now - 2h"，改成"当天本地 10:00"之类与自然日窗口无关的固定时刻（如 `datetime.now(tz).replace(hour=10)`），
   或直接调用 `brief_window` 拿窗口再取窗口内的中点。否则每天 00:00–02:00 必红，`09` 的"36 全绿"也无法复现。
   并发会话在 00:04:28 已改过这个用例，但改法是**加 `if ws <= pub < we` 条件跳过**，等于"边界时刻不判"；
   建议改成无条件的强断言。**同时必须重新打包**——zip 里仍是会红的旧版。

### P1（对外说法与实际不符，或功能缺口明显）

4. **`topics` = 0 行**：手册里"你的重点关注 / 关注主题命中原因"这条产品线在真库上无任何数据可验收（清单第 10 条要求 >0）。
   至少给一份可复跑的主题样例（或说明"用户从未创建主题"并调整验收口径）。
5. **版本号未升**：`backend/app/config.py:45 version="0.2.0"` → `/health`、`/api/docs`、页面顶栏、设置页全显示 0.2.0。
6. **`09_REGRESSION_TEST_REPORT.md §4` 与 `00/03/04/10` 数字打架**，且 `evidence/regression_compare.json` 的 v0.2.1 快照
   （含 `1161=S` 等）用当前代码+当前库**复现不出来**（现在全库 S=0）。必须重跑 `regression_compare.py` 覆盖该 JSON，
   并把 `09 §4` 改成交付配置（`+3.0` 先验）的读数。
7. **`03 §2` 的层级分布数字**（`C 635/B 535/U 300/A 62/D 2/S 1`）改成实测值（`C 703/B 500/U 301/A 27/D 4/S 0`），
   并说明"当前数据没有 S 级，S 通路只有单元测试覆盖"。
8. **语言识别**：修 `en → el` 误判（希腊字母 `β/κ` 出现在英文生物医学论文标题里）；对 `lang_method='unknown'` 的 160 条
   做一次英文兜底（正文为空时用标题 + 词表判 en），否则 10.4% 的内容没有语言。`00 §2` 的 99.4% 要带"覆盖率 87.5%"。
9. **`baseline_audit.py` 的硬编码**（`:102` 的字符串、`:120` 的 `has_time_state_field=False`、`:164` 的 `content_kind_v2`）必须按真实 schema 计算，
   否则 `baseline_after.json` 会继续产出与库矛盾的"审计结论"。
10. **领域判定要说明真实覆盖面**：`primary_domain == publisher_domain` 占 90.0%、非英语内容 82–100% 回退 `inherited`。
    `03/04` 里"3/4 由内容决定、不再复制机构领域"的说法需要降调，并把"关键词表只有中英文"写成已知限制。

### P2（体验/一致性）

11. 首页 `empty_reason` 区分"没有新发布（全是 UNKNOWN_DATE）"与"没有达到 S/A 门槛"两种原因（今天 76 条全是时间未知，却报后者）。
12. `09 §1` 的每文件测试数（16/8）、`09 §5` 的截张数（13）与实际（15/7、12）对齐。
13. zip 里去掉 `.env`、`data/runtime/scheduler.lock`、`data/runtime/exports/*.md`；把 `scripts/package.py` 提交回仓库。
14. `test_api_v021.py:135` 的 `if False else None` 死代码清掉；`test_home_excludes_unanalyzed_from_top` 增加"至少有一条其它内容"的正向断言，避免"接口整体返回空"也通过。

---

## 15. 本次评审的动作披露（可复现性 + 副作用）

**我对数据库做过的写入，只有以下两次调用（清单明确允许/要求）：**

1. `POST /api/v1/quality/reassess?limit=50` → 只更新 `articles` 评估字段；`user_article_state` / `notes` / `topics` / `topic_matches` 行数与 sha256 前后完全一致；
   评估字段整体 sha256 也未变（幂等）。重算前分布 `C703/B500/U301/A27/D4`，重算后相同。
2. `POST /api/v1/briefs/generate?day=2026-11-20&ai=false` 与 `?day=2026-11-27&ai=false` → 新增 2 行 `daily_briefs`（`RULE_ONLY`，`narrative_zh` 空）。
   `daily_briefs` 现在 3 行（2026-11-20 / 11-26 / 11-27）。

**我没有做的事**：没有 UPDATE/INSERT/DELETE 其它表；没有改 `backend/app/**`、`frontend/**`、`docs/**`；
没有覆盖 `evidence/v0.2.1/screenshots_after/`（我的截图在 `%TEMP%\iwacc\shots\`）；
没有运行 `smoke_test.py` / `extract_report.py --apply`（会真实抓网/写库）。

**我启动并已关闭的进程**：`uvicorn --port 8081`（PID 16604 已 `Stop-Process`，`Get-NetTCPConnection -LocalPort 8081` 已无监听）。

**不是我启动、但评审期间在跑并写库的进程 / 并发改动**（供交付方注意，会让读数漂移）：

1. `python -X utf8 scripts\extract_report.py backtest --limit 120 --apply`（PID 23508，00:04:02 启动）——
   把 `extraction_status` 从 `ok 688 / partial 555 / failed 292` 改成了 `ok 760 / partial 486 / failed 289`
   （因此"正文提取率 44.8%"这个数字在我评审过程中是变化的，我未能稳定复核）。
2. `uvicorn --port 8077`（PID 35816，23:59:21 启动）—— 非我所起，我未触碰。
3. `git status` 显示评审期间工作区被并发修改（都不是我改的）：
   `M backend/app/processing/extract.py`、`M backend/tests/test_api_v021.py`（00:04:28）、
   `M docs/v0.2.1/01_BASELINE_AUDIT.md`、`M evidence/v0.2.1/baseline_after.json`、
   `M evidence/v0.2.1/extraction_layer_selftest.json`、`M scripts/extract_report.py`，
   新增 `?? scripts/package.py`、`?? evidence/v0.2.1/extraction_improvement.json`、`?? ..._round2.json`。
   → **本篇的所有结论对"评审时刻（00:00–00:10）的文件状态"负责**；之后的改动（例如 `test_api_v021.py` 的断言放宽）
   会让第 9 项的结论变成"改了之后 36 passed，但改法是条件跳过"。

**复现用确切命令**

```powershell
# 只读数据库
python -X utf8 -c "import sqlite3;c=sqlite3.connect(r'file:data/runtime/workbench.db?mode=ro',uri=True);print(c.execute('select value_tier,count(*) from articles group by 1').fetchall())"

# 起服务 / 关服务
cd backend; $env:IW_SCHEDULER='false'
python -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8081
Stop-Process -Id (Get-NetTCPConnection -LocalPort 8081 -State Listen).OwningProcess -Force

# 测试
cd backend; python -X utf8 -m pytest tests -q -p no:cacheprovider

# 接口
Invoke-WebRequest "http://127.0.0.1:8081/api/v1/home" -UseBasicParsing
Invoke-WebRequest "http://127.0.0.1:8081/api/v1/home?day=2020-01-01" -UseBasicParsing
Invoke-WebRequest "http://127.0.0.1:8081/api/v1/briefs/generate?day=2026-11-20&ai=false" -Method POST -UseBasicParsing
Invoke-WebRequest "http://127.0.0.1:8081/api/v1/analysis/run?limit=5" -Method POST -UseBasicParsing
```

---

## 16. 未验证项（不猜）

- `smoke_test.py` 的"33 项通过 / 1 跳过"（需真实抓取外网 + 写库，未运行）。
- `perf_check.json` 里的"批量重算 200 条 873 ms"、"并发混合读写 20 次无 database is locked"（写事务，未复跑；只复测了只读接口延迟）。
- Docker 镜像（本机无 Docker，与我无关，仅确认文档已如实列入未完成）。
- 领域准确率 52.5% / 内容类型 42.0% / 层级 34.4% 等**与 200 条人工参考答案**相关的数字：我只能核对"evidence 文件里怎么写的"与"两者是否互相矛盾"，
  **无法独立复核参考答案本身的标注质量**（`benchmark_set.json` 是开发者建的 200 条集，我未逐条重标）。
- AI 相关全部指标（无密钥，任何数字都无从验证；数据库里确认没有伪造产物）。
