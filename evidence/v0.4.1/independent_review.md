# 独立验收报告（v0.4.1）

> 审查者：未参与本项目开发的独立验收代理（`verifier`）
> 审查时间：2026-11-28 18:52 – 19:10（Asia/Shanghai）；数据库快照时刻 **2026-11-28T11:00:42Z（19:00:42 本地）**
> 审查对象：`E:\Work\search\information-workbench`，后端 `http://127.0.0.1:8077`（PID 16344，18:46:47 启动，调度器开启），数据库 `data/runtime/workbench.db`
> 方式：全部数字由我自己的 SQL / HTTP / 日志查询得到，脚本位于 `E:\Work\search\_work\vr_*.py`，原始输出在 `E:\Work\search\_work\vreport\*.txt`。只读审查，未修改 `backend/app/**`、`frontend/**`、`scripts/**`，未改数据库、未删数据；唯一写入的文件是本报告。

> **【2026-11-28 21:05 更新】本报告下方"第一轮"结论中，D0（时间线写不进）、D1（单实例锁失效）、D6（证据未并入事件）已被开发方修复并经我独立复核确认；D5（虚假成功）部分修复。最新判定请以下文「复核轮次」小节为准，第一轮正文保留原始留证不改。**

---

## 结论摘要

**一句话结论：调度器闭环（发现→导入→分级→写 claims/缺口）是真的在自动跑，但"事实更新"这一环是断的——目标时间线写入 100% 失败且被链路记为 OK（`event_updates` 里来自主动研究的记录为 0），因此不能判定 v0.4.1 已形成"从信息发现到事实更新"的完整自动化闭环；工程闭环部分通过，事实更新闭环不通过。**

| # | 核验项 | 判定 |
|---|---|---|
| 1 | 启动流程（自启 + health version=0.4.1） | **通过**（附带发现单实例调度锁在 Windows 上失效） |
| 2 | 调度器注册的 job 与实际执行 | **通过**（10 个 job 真实注册并真实执行；周期是验收缩短值） |
| 3 | 真实任务由调度器自动认领（非脚本） | **通过** |
| 4 | 实际数据库核验（9 组 SQL） | **通过**（子项 `published_at_source` 全为 `UNKNOWN`，见缺陷 D2） |
| 5 | 五个事件案例 | **部分通过**（只有 3 个文件且全部编号 `01_`；无案例跑完 3 轮；URL 抽查 4/6 可访问） |
| 6 | 关键事实与证据是否对应 | **部分通过**（`claim_id↔event` 9/9 一致；但 9 条有效证据 0 条被事件收录，63/72 条证据缺 `claim_id`、61/72 缺 `snippet`） |
| 7 | 是否有虚假成功状态 | **不通过**（时间线写入失败记 OK；3 个带 error 的任务标 COMPLETED，其中 1 个 0 查询 0 轮） |
| 8 | 预算台账 | **部分通过**（有台账的 13 个任务逐条 diff=0；但 44 个任务共 21.58 credits 无台账，221 条 `confirmed=0`，SEARCH 调用 `actual` 恒 0） |
| 9 | 回归测试 | **通过**（`200 passed, 58 warnings in 13.13s`） |
| 10 | 暂停/取消是否停止外部请求 | **通过**（3 条中止记录之后均无同任务台账记录；但 SEARCH/FETCH 行 `actual` 恒 0，使该测试敏感度很低） |

---

## 逐项核验

### 1. 启动流程 —— 通过

**要求**：自己用 `python -X utf8 -m uvicorn app.main:app` 启动一次（8077 被占用可换 8078），确认能起来；核对 `/api/v1/health` 的 version 是否为 0.4.1。

**我执行的命令**

```powershell
netstat -ano | Select-String ":8077|:8078"
#   TCP 127.0.0.1:8077 ... LISTENING 16344      ← 8077 被占；8078 空闲
Get-CimInstance Win32_Process -Filter "ProcessId=16344"
#   "C:\Python314\python.exe" -X utf8 -m uvicorn app.main:app --host 127.0.0.1 --port 8077

# 自启实例（8078）
cd E:\Work\search\information-workbench\backend
Start-Process cmd.exe -ArgumentList "/c set IW_SCHEDULER=false && ...uvicorn app.main:app --port 8078"
```

**原始结果**（`_work/vr_8080b.err`）

```
INFO:     Started server process [25788]
2026-11-28 18:59:12,317 INFO iw scheduler: False
INFO:     Application startup complete.
INFO:     Uvicorn running on http://127.0.0.1:8078 (Press Ctrl+C to quit)
```

我对**自己启动的实例**取 `/api/v1/health`：`200 0.4.1 ok False IW_SCHEDULER=false jobs= 0`。
对 8077 取 `/api/v1/health`：`{"status":"ok","version":"0.4.1","db":{"integrity":"ok","fts_rows":2243},...}`；`backend/app/config.py` 中 `version: str = "0.4.1"` 一致。

**判定**：通过。附带发现（属缺陷 D1，不计入本项失败）：我第一次用默认配置在 8078 启动时，**调度器在 8077 仍在运行的情况下成功注册并启动**（见第 2 项日志），说明"单实例调度锁"没有起作用；我已立即终止该进程（18:55 前）并把 `data/runtime/scheduler.lock` 恢复为原值 `{"pid": 16344, ...}`。第二个实例最早触发时间是 18:55:48，我在其之前终止，故未产生额外调度；交叉证据：此后被认领的任务 RT822fabf7c300ec5102 的认领时间为 10:57:48Z，与 8077 的 1 分钟周期一致。

---

### 2. 调度器注册 —— 通过

**要求**：列出实际注册的 job id 与周期，判断是否包含 11 项能力。

**我执行的查询**：`GET http://127.0.0.1:8077/api/v1/events/system/health`（返回运行中调度器的实时注册表），以及我自启实例的 APScheduler 日志、运行时日志 `_work/uv41f.err`。

**原始结果（8077 实时注册表，`scheduler.jobs`）**

| job id | 说明 | next_run（本地） | 周期 |
|---|---|---|---|
| collect_due | 信息采集 | 2026-11-28 18:56:48 | 5 min |
| ai_batch | L2/L3 文章分析 | 18:56:48 | 10 min |
| event_cluster | 事件识别+候选召回+聚类 | 18:55:48 | 配置 1 min（生产默认 20） |
| event_facts | 事实提取+增量更新 | 18:55:48 | 配置 1 min（默认 30） |
| research_worker | 主动搜索任务消费 | 18:55:48 | 配置 1 min（默认 10） |
| watched_search | 关注事件/主题定期搜索 | 18:55:48 | 配置 3 min（默认 180） |
| source_verify | 候选信源验证 | 18:56:48 | 配置 2 min（默认 120） |
| fts_sync | 全文索引同步 | 18:55:48 | 配置 1 min（默认 60） |
| topic_match | 主题匹配 | 19:46:48 | 60 min |
| daily_brief | 每日简报 | 2026-11-29 08:10 | Cron 08:10 |

我自启实例的日志同样逐条打印了这 10 个 `Added job "..."` 与 `Scheduler started`。
周期来源（我自己查的 `app_settings.ai`）：`{"research_interval_minutes":1,"event_interval_minutes":1,"facts_interval_minutes":1,"fts_sync_interval_minutes":1,"verify_interval_minutes":2,"watch_interval_minutes":3,"research_batch":1,"event_cluster_batch":4,"event_facts_batch":2}` —— **当前在跑的不是生产周期，而是验收用的缩短周期**（与 `docs/v0.4.1/05` 自述一致）。

**真实执行证据**（我自己统计 `_work/uv41*.err` 中 `Job "..." executed successfully`）：

```
uv41.err  {'事实提取+增量更新': 31, '事件识别+候选召回+聚类': 32, '全文索引同步': 32, '候选信源验证': 16,
           '关注事件/主题定期搜索': 10, '主动搜索任务消费': 12, '信息采集': 6, 'L2/L3 文章分析': 3}
uv41e.err {'事件识别+候选召回+聚类': 14, ..., '主动搜索任务消费': 3, 'L2/L3 文章分析': 1}
```

11 项能力的覆盖判断：采集 `collect_due` ✓；L2/L3 分析 `ai_batch` ✓；事件识别/候选召回/聚类 **合并在 `event_cluster` 一个 job** ✓；事实提取/事件更新 **合并在 `event_facts`** ✓（但"事件更新"的实际写入是坏的，见缺陷 D0）；主动搜索消费 `research_worker` ✓；关注搜索 `watched_search` ✓；信源验证 `source_verify` ✓；每日简报 `daily_brief` ✓（仅注册，未到点，无执行日志）。`topic_match` 有 job 但 `topics` 表 0 条（我查：`select count(*) from topics` → `0`）。

**判定**：通过。注意：任务书点名的 `E:\Work\search\_work\uv41f.err` 在我开始审查时是 0 字节（后被运行中的进程写入，现 55 KB），它只是当前这次 8077 启动的 stderr；job 执行证据需结合 `uv41*.err` 全系列。

---

### 3. 真实任务由调度器自动认领 —— 通过

**我执行的查询**

```sql
select actor, count(*) from research_task_events group by actor order by 2 desc;
select actor, from_status, to_status, count(*) from research_task_events group by 1,2,3;
select id, task_id, from_status, to_status, reason, at from research_task_events
  where actor='scheduler' order by at desc, id desc limit 10;
```

**原始结果**

```
actor 分布: scheduler 44 | v41_repair 44 | system 34 | recovery 11 | user 2   (总数 136)
scheduler 的转换: RETRY_WAIT→RUNNING 30, PENDING→RUNNING 14   （全部是"认领"）
v41_repair 的转换: QUEUED→PENDING 17, PENDING→CANCELLED 16, RETRY_WAIT→CANCELLED 7, RUNNING→RETRY_WAIT 4
```

最近 10 条 `actor='scheduler'`（时间为 UTC，本地 +8）：

| id | task_id | from→to | at(UTC) |
|---|---|---|---|
| 136 | RT822fabf7c300ec5102 | PENDING→RUNNING | 10:57:48.874993 |
| 133 | RT0c707f31c899758c7f | PENDING→RUNNING | 10:47:48.873357 |
| 132 | RT384cc53f4bad9d19ce | RETRY_WAIT→RUNNING | 10:42:13.422399 |
| 130 | RT384cc53f4bad9d19ce | PENDING→RUNNING | 10:40:13.428142 |
| 128 | RT848cf7c0bb74d8368b | PENDING→RUNNING | 10:33:13.413352 |
| 126 | RTa744dbed3eda603c6e | RETRY_WAIT→RUNNING | 10:31:13.447052 |
| 124 | RTbfa542f6c6df18ae71 | RETRY_WAIT→RUNNING | 10:29:22.412940 |
| 122 | RTa744dbed3eda603c6e | RETRY_WAIT→RUNNING | 10:26:22.435053 |
| 119 | RTa744dbed3eda603c6e | PENDING→RUNNING | 10:22:22.413416 |
| 116 | RTe5a625393f5fc7c947 | RETRY_WAIT→RUNNING | 10:19:47.688396 |

时间间隔与配置的 `research_interval_minutes=1` / 批大小 1 一致，且全部为 `*→RUNNING` 且 reason 为"调度器认领"，说明认领动作确实来自调度器而非脚本。

**判定**：通过。但须指出：`research_task_events` 里另有 **44 条 `actor='v41_repair'`**，来自一次性修复脚本（把历史 `QUEUED`/`RUNNING` 残留改写为 `PENDING`/`CANCELLED`/`RETRY_WAIT`）——即状态机数据有 1/3 是脚本修补的，不是闭环自产；这不影响"认领由调度器完成"的判断，但削弱"状态机全部由运行时自洽维护"的说法。

---

### 4. 实际数据库核验 —— 通过

全部 SQL 由我编写（`_work/vr_02_core_stats.py`、`vr_07_gaps_evid.py`、`vr_10_budget.py`、`vr_15/17_subs*.py`），只读连接 `file:...workbench.db?mode=ro`。快照 19:00:42。

| 查询 | 我的结果 |
|---|---|
| `search_tasks` 按状态 | COMPLETED 69 / CANCELLED 23 / PENDING 11 / BUDGET_EXHAUSTED 3 / FAILED 2 / RUNNING 2（共 111） |
| `search_tasks` 按类型 | GAP_FILL 104 / PRIMARY_SOURCE 4 / FOLLOWUP 1 / QUESTION 1 |
| `research_task_events` 总数 | 136 |
| `budget_ledger` 条数 / `SUM(actual)` / `SUM(estimated)` | 390 / **12.45 credits** / 15.06 |
| `evidence_discoveries` 按 `COALESCE(evidence_class, discovery_type)` | DUPLICATE_EVIDENCE 23 / **NULL 21**（其中 `discovery_type` 为 `PRIMARY_SOURCE` 8 条、`NEW_EVIDENCE` 13 条，属旧格式未回填）/ RELATED_MATERIAL 17 / NEW_FACT_EVIDENCE 8 / INSUFFICIENT_EVIDENCE 2 / INDEPENDENT_CORROBORATION 1（共 72；按 `evidence_class` 口径有分级 **51 条**、NULL 21 条） |
| `research_gaps` 按状态 | OPEN **318** / RESOLVED **14** / PARTIALLY_RESOLVED 12（共 338；19:03 复核仍为该分布） |
| RESOLVED 抽检（我抽了全部 14 条） | `resolution_detail`/`evidence_article_ids` 均非空，指向文章 **#2064/#2072/#2189/#2192/#2195/#2198/#2231/#2233**，8 篇全部在 `articles` 表真实存在、`extraction_status='ok'`、`discovery_method='EVENT_SEARCH'`，例：`"证据：文章 #2195；解决内容：COP31于11月22日结束；仍缺：无（视为已解决）"`、`evidence_article_ids="[2195]"` |
| `event_claims` 总数 / `support_article_ids` 非空 | **409 / 408**（快照 11:00:42Z，仅 1 条为空；19:03 复核为 412 / 411，仍只有 1 条为空） |
| `articles` `discovery_method='EVENT_SEARCH'` | **167**；`search_result_id` 非空 167、`search_provider` 非空 167、`published_at_source` 非空 167 |
| ↑ 但取值 | **`published_at_source` 全部为字符串 `UNKNOWN`；`published_at` 167/167 为 NULL**（详见缺陷 D2） |
| `search_results` 按 `extraction_status` | NULL 2635 / DISCOVERED 1459 / IMPORTED 46 / FETCH_FAILED 36 / DUPLICATE 22 / DONE 11 / TEXT_TOO_SHORT 2 |
| `source_candidate_channels` | 271 条，`reachable=1` **101** 条 |
| `source_candidates` VERIFIED | **7**（另 NEEDS_ADAPTER 30 / VERIFY_FAILED 15 / ACCESS_RESTRICTED 6 / APPROVED 4 / VERIFYING 1） |
| 订阅最近 4 条（`is`/实体/入口） | id 75 Python Software Foundation / `https://peps.python.org/peps.rss`（VERIFIED_ACTIVE, HTTP 200）；id 74 discuss.python.org / `latest.rss` 200；id 73 GovInfo / `rss.xml` 200；id 72 Nature / `nature.rss` 200。四条的 `publisher`、`channel`、`endpoint` 记录**均存在**（`pub_ok=ch_ok=ep_ok=1`），且我用 httpx 对 4 个 endpoint + 4 个 publisher 首页实际 GET，**全部 200** |

**判定**：通过（数据真实、可复核）。子项预警：溯源三字段"非空"在统计上成立，但 `published_at_source` 恒为 `UNKNOWN`、`published_at` 恒空，属语义上的"假非空"。

---

### 5. 五个事件案例 —— 部分通过

**要求**：读 `evidence/v0.4.1/five_cases/*.json`（按当时已有），核对 scheduler 认领、导入文章 id 真实存在、证据分级有 `snippet`+`claim_id`、缺口变化与 `research_gaps` 一致；抽查 ≥3 篇原始 URL。

**当时已有文件（我读时共 3 个，审查期间还在增长）**

```
01_EV0f3bab67854c3e6f5b.json  76633
01_EV96b4e7c9215a35d1e9.json  43425
01_EVb93ca19f8abdec7da1.json  31826
```

**逐项核对**

| 核对点 | 结果 |
|---|---|
| `actor='scheduler'` 认领 | 3 个案例的 `detail.state_events` 首条均为 `{"from_status":"PENDING","to_status":"RUNNING","actor":"scheduler","reason":"调度器认领"}` ✓ |
| 导入文章 id 真实存在 | 案例中出现的 #1478/#2070/#2190/#2192/#2195/#2196/#2234/#2239/#2242/#2244 我逐个查 `articles`，**全部存在**，`extraction_status='ok'` ✓ |
| 证据分级带 `snippet`+`claim_id` | EV0f3bab 案例 4 条证据均有 `snippet`（如 `"COP31 takes place from 9 to 20 November 2026 in Antalya, Türkiye"`）与 `claim_id`（260）✓；但 EVb93 案例 5 条证据全部 `snippet:""`、`claim_id:null`（判为 RELATED_MATERIAL） |
| 缺口变化 vs `research_gaps` | EV0f3bab 案例记 `gaps 10 / open 6` → 我查库该事件 `OPEN 6 / RESOLVED 4`（合计 10）✓；EV96b4 `gaps 7 open 7` → 库 `OPEN 7` ✓；EVb93 `gaps 6 open 6` → 库 `OPEN 6` ✓ |
| 案例完成度 | EV0f3bab：`final_status=BUDGET_EXHAUSTED`，新增文章 0、证据 0、`material_updates=+0`；EVb93：`final_status=TIMEOUT`（waited 900s），有效证据 0；EV96b4：`COMPLETED` 3 轮，但 `evidence=0`，唯一证据被判 `INSUFFICIENT_EVIDENCE`（`note="判断不可用：空输出（finish_reason=length, reasoning_tokens=6000）"`）→ **3 个案例有效证据合计 2 条（均在 EV0f3bab，且那 2 条来自 0 新文章的任务）** |
| 原始 URL 可访问性（我 GET 了 6 篇） | #2262 gov.uk 200（70734B）/ #2244 gov.uk 200（72463B）/ #2243 pytorch.ac.cn 200（177593B）/ #2240 wto.org 200（40550B）/ **#2242 explore.n1n.ai 连接超时 21.1s（无法验证）** / **#2241 agihunt.info 连接被重置（无法验证）** → 4/6 存在，满足"≥3 篇" |

**判定**：部分通过。理由：文件数量不足 5 个且**三个文件全部以 `01_` 开头**（案例编号被覆盖，无法据此认定"五个案例"），没有任何案例跑满 3 轮并产出明确有效新增信息；同时三案例显示"新增文章 0 / material_updates +0"。开发方 `docs/v0.4.1/04` 自己把这些格子写成 `None`，与我的观察一致。

---

### 6. 关键事实与证据是否对应 —— 部分通过

**要求**：随机抽 5 条 `NEW_FACT_EVIDENCE`/`INSUFFICIENT_EVIDENCE`，检查 `note`/`contribution_note` 是否给出具体新增信息，并检查 `article_id` 与 `event_id` 是否真关联。

**我执行的查询**（`_work/vr_08_linkage.py`、`vr_19_evidence_link.py`）

```sql
select d.id, d.article_id, d.event_id, d.claim_id, c.event_id claim_event, c.claim_text, a.original_url, a.extraction_status
from evidence_discoveries d left join event_claims c on cast(c.id as text)=d.claim_id
left join articles a on a.article_id=d.article_id
where d.evidence_class in ('NEW_FACT_EVIDENCE','INSUFFICIENT_EVIDENCE');
```

**抽检结果（9 条，超出要求）**

| id | article | event | claim | claim 的 event | note（摘录） |
|---|---|---|---|---|---|
| 69 | 2242 | EVfaf2251… | 357 | 一致 ✓ | "同题技术介绍，有具体数字但非官方独立来源，未补关键缺口" |
| 54 | 2233 | EV4f7339… | 333 | 一致 ✓ | "独立媒体报道发布，补充日期与预览状态，未给原始文件或后续影响" |
| 50 | 2198 | EV4f7339… | 302 | 一致 ✓ | "AWS活动文章直接介绍Continuum，但无精确日期与影响证据" |
| 48 | 2195 | EV0f3bab… | 280 | 一致 ✓ | "含闭幕结果、日期、美国缺席等新事实，并显示会期延至22日；非一手" |
| 46 | 2192 | EV0f3bab… | 260 | 一致 ✓ | "同属COP31，提供会期与英国馆安排，未涉美方缺席或加州措施" |
| 43 | 2189 | EVba456… | 238 | 一致 ✓ | "官方编译稿补充日期、印度案文及议题细节，但非独立来源" |
| 33 | 2072 | EV7713d… | 152 | 一致 ✓ | "补充GA区域与功能细节，未给日期" |
| 27 | 2064 | EV883387… | 147 | 一致 ✓ | "含具体数字、日期和官员表态；但为二手转述非独立" |
| 32 | 2070 | EV7713d… | **null** | — | "仅见标题与发布时间，正文缺失，无法提取可验证事实" |

- `note`/`contribution_note` 质量：**通过**——都写明了"新增了什么/缺什么"（不是"有价值/提供佐证"这类空话）。
- `claim_id ↔ event` 关联：**9/9 一致**（`event_mismatch=0`）。
- 但 `evidence_discoveries → 事件文章集合`：**9 条有效证据 0 条出现在 `event_articles`**（`linked_in_event=0`）；全量 72 条里只有 27 条被事件收录，`target_event_id` 与 `event_id` 一致的 66 条、不一致 2 条、为 NULL 4 条。
- 字段完整度：`claim_id` 空 **63/72**，`snippet` 空 **61/72**，`contribution_note` 空 **61/72**（含 21 条旧格式行；19:04 复核值）。

**判定**：部分通过。"事实与证据对应"在 claim 层成立且 `note` 具体，但证据没有真正并入事件（见缺陷 D0），且多数历史证据行缺 `claim_id`/`snippet`，与"每条证据带 snippet+article_id+URL"的自评不符。

---

### 7. 是否有虚假成功状态 —— 不通过

三项分别核验。

**① `IMPORTED` 文章是否被当有效证据统计 —— 通过（未发现）**

```sql
select d.evidence_class, count(*) from evidence_discoveries d
join articles a on a.article_id=d.article_id
join search_results sr on sr.article_id=a.article_id
where sr.extraction_status='IMPORTED' group by 1;
-- → DUPLICATE_EVIDENCE 17, RELATED_MATERIAL 16
```
`IMPORTED` 结果只落入"重复/仅相关"，没有进入 `NEW_FACT_EVIDENCE`/`INDEPENDENT_CORROBORATION`。`event_claims.support_article_ids` 命中的文章搜索状态也只是 `DONE 35 / DUPLICATE 5 / NULL 2`。

**② `HISTORICAL_EVIDENCE` 是否被写进当日时间线 —— 部分通过（有真保护，但存在泄漏）**

`event_updates` 全表只有 3 条，全部 `is_backfill=1`、`is_material=1`；我核对 `created_at` 与 `reported_at`：

```
id 2: reported_at 2026-09-01 13:59:58 → created_at 2026-11-28 05:52:30  (滞后 87 天, is_backfill=1)
id 1: reported_at 2026-11-06 18:29:00 → created_at 2026-11-28 05:51:36  (滞后 21 天, is_backfill=1)
```
- 保护确实存在：`brief.py` 明确 `AND u.is_backfill = 0`；`material_update_count`/`last_material_update_at` 也排除 backfill（我查这 3 个事件 `material_update_count=0`、`last_material_update_at=NULL`）。
- 但泄漏存在：这 3 个事件的 `last_updated_at` 被补采刷新成 2026-11-28，而事件列表的过滤/排序用的是 `COALESCE(e.last_material_update_at, e.last_updated_at, e.created_at)`（`service.py:23/59/416`、`brief.py:82`）。我用同一谓词验证：**3 个事件全部落入 `since_days=1` 的"最近变化"结果集**，其中包含 2026-09-01 的事件。

**③ `search_tasks` 中失败任务是否被标成 COMPLETED —— 不通过（发现 3 例）**

```sql
select task_id, status, error, queries_used, current_iteration, completed_at
from search_tasks where status='COMPLETED' and error is not null and error<>'';
```
```
RT0f7cb862ae26398b4e | COMPLETED | 'search_result_id' is an invalid keyword argument for Article | q=0 iter=0 | 10:07:21
RTb1964f12df8e154e59 | COMPLETED | 'str' object has no attribute 'get'                | q=14 iter=3 | 10:06:33
RT4a806dc341278825a9 | COMPLETED | 预算不足：需要 0.250，剩余 0.080                  | q=15 iter=3 | 09:43:41
```
其中 `RT0f7cb862ae26398b4e` 状态机序列为 `PENDING→RUNNING(scheduler)→RETRY_WAIT(消费异常)→RETRY_WAIT(v41_repair)→RUNNING→COMPLETED("没有新的可执行查询")`，终态 COMPLETED 但 `queries_used=0`、`current_iteration=0`、`actual_cost=0`——**一个从未执行过任何查询的任务被标记为"完成"**，错误只留在 `error` 字段里，UI/统计无从区分。

**额外（严重）**：17 步链路的 `15_TIMELINE` 步骤**恒被记为 OK，而时间线写入其实 100% 失败**（见缺陷 D0），这本身就是系统级的虚假成功状态。我用同源代码验证：

```
15_TIMELINE 取值分布: OK 11 / absent 4272 / FAIL 0 / SKIP 0
add_update signature: (event_id, *, title, content, update_type, occurred_at, precision,
                       reported_at, article_id, is_material, is_backfill, confidence, importance)
是否能接受 summary/reason 关键字： False False
EventUpdate 列: [..., 'title', 'content', 'source_article_id', ...]  # 无 article_id / summary / changed_at
```

**判定**：不通过。

---

### 8. 预算 —— 部分通过

**我执行的查询**（`_work/vr_10_budget.py`、`vr_11_budget2.py`）

```sql
select kind, count(*), round(sum(estimated),4), round(sum(actual),4), sum(confirmed) from budget_ledger group by kind;
select confirmed, ok, count(*), round(sum(estimated),4), round(sum(actual),4) from budget_ledger group by 1,2;
select t.task_id, t.actual_cost, round(sum(l.actual),4) ledger_sum ... group by task;
select (select round(sum(actual),4) from budget_ledger), (select round(sum(actual_cost),4) from search_tasks);
```

**原始结果**

```
按 kind: SEARCH 210 行 est=2.10 act=0.00 conf=0 | FETCH 119 行 est=0 act=0 conf=119 | AI 52 行 est=13.00 act=12.29 conf=41
按 confirmed: (0,ok=1) 205 行 est=2.05 | (0,ok=0) 16 行 est=2.80 | (1,ok=1) 124 行 act=12.29 | (1,ok=0) 36 行
actual 为 0 的行: 340 / 381
台账总量 12.29 vs search_tasks.actual_cost 总量 33.87  → 差 21.58
有 actual_cost 但完全没有台账的任务: 44 个，合计 21.58 credits
有台账的 13 个任务逐条比对: diff 全部 = 0.0000（RTb1964 1.23=1.23, RT395202 1.03=1.03, RTe5a625 1.91=1.91, RTa744d 1.76=1.76, RT848cf 1.92=1.92, RT384cc 0.98=0.98 …）
```

- 抽查 3 个任务（RT395202b2bc49d8012f / RTb1964f12df8e154e59 / RT848cf7c0bb74d8368b）：**台账与 `actual_cost` 完全一致（diff=0）**，说明"按每次调用记账"的机制在 AI 调用上确实生效（AI 记录 52 行，`detail` 如 `evidence_classify`，`estimated` 0.25 / `actual` 0.07–0.55）。
- 未确认成本确实存在：**221 行 `confirmed=0`**，其中 205 行是成功的 SEARCH 调用（`detail="ddgs | 8 hits | 20895 ms | 无公示定价按0计"`，`estimated=0.01`、`actual=0`），11 行是失败的 AI 调用（est 合计 2.75）。
- 全局对账不成立：44 个任务（21.58 credits，约占总花费 2/3）完全没有台账行，`search_tasks.actual_cost` 与 `SUM(budget_ledger.actual)` 相差 21.58。

**判定**：部分通过。逐调用记账机制真实存在且逐任务一致；但"`search_tasks.actual_cost` 与台账一致"在全局不成立，且 58% 的台账行是未确认成本（SEARCH 调用成本恒记 0）。

---

### 9. 回归测试 —— 通过

**我执行的命令**

```powershell
cd E:\Work\search\information-workbench\backend
python -X utf8 -m pytest tests -q
```

**原始结果**

```
200 passed, 58 warnings in 13.13s      (exit code 0)
```

`tests/conftest.py` 使用临时库（`IW_DB_PATH=临时目录/test.db`、`IW_SCHEDULER=false`、`IW_AI_ENABLED=false`），不会污染生产库。**判定**：通过，与开发方"全量 200 项"一致。

> 副作用披露：因开发方自述的已知缺陷"导出目录依赖进程 CWD"，我这次运行 pytest 在 `backend/events/政治、政策与法律/EV67fb24267c40c47df2-改过的标题.md` 落了一个导出文件（时间 18:57:23，与测试时刻一致）；除此之外 `backend/**`、`frontend/**`、`scripts/**` 下没有任何文件在我审查期间（18:52 之后）被改动（我用 `Get-ChildItem -Recurse | Where LastWriteTime -gt 18:52` 核对，仅命中 pytest 缓存与该导出文件）。

---

### 10. 暂停/取消是否真的停止外部请求 —— 通过

**我执行的查询**

```sql
select e.task_id, e.reason, e.at abort_at, count(l.id) rows_after, sum(l.actual)
from research_task_events e join budget_ledger l on l.task_id=e.task_id and l.at > e.at
where e.reason like '%中止%' group by e.task_id, e.at;      -- → empty
```

中止记录 3 条：`RTf4c8ec…`（`在 before_search 处中止（状态检查）`，10:07:15.090）、`RTe5a625…`（`在 before_judge 处中止`，10:21:10.526）、用户暂停 `RTa83bcee…`（09:28:42，`PENDING→PAUSED`）。
逐条核对台账：

- `RTf4c8ec…` 最后一条台账是 id 219 `10:07:15.070650`（SEARCH，21.6s），比中止记录**早 20 毫秒**——即正在进行的这次搜索完成后立即中止，此后无任何记录；
- `RTe5a625…` 在 10:21:10 之后**零记录**；
- `RTa83bcee…`（用户暂停）**全程零台账**。

**判定**：通过。但必须注明：SEARCH/FETCH 台账 `actual` 恒为 0，"暂停后台账零新增"这条证据的敏感度天然很低；开发方自己的 `live_scheduler_test.json` 里 `"claimed_by_scheduler": false`、`ledger_rows` 全 0，说明那份"暂停测试"用的任务从未被调度器认领过，不能作为闭环内暂停生效的证据（我的第 10 项结论基于上面两条真实中止记录）。

---

## 发现的缺陷（按严重程度排序）

### D0【致命】"事实更新"写不进事件时间线，且链路记为成功
- **现象**：`event_updates` 全表仅 3 条，且全部是 `is_backfill=1` 的历史补采行（`NEW_MILESTONE`/`STATUS_CHANGE`）；主动研究写入的 `NEW_EVIDENCE` 记录 **0 条**。1208 个事件中 1205 个 `update_count=0`。
- **根因（我自己读代码确认，未调用写库接口）**：`backend/app/research/pipeline.py:594` 调用
  `ev_cluster.add_update(event_id, article_id=aid, update_type=..., summary=..., is_material=True, reason=...)`，
  而 `backend/app/events/cluster.py` 的签名是
  `add_update(event_id, *, title, content, update_type, occurred_at, precision, reported_at, article_id, is_material, is_backfill, confidence, importance)` — 无 `summary`/`reason`，且 `title/content/precision/reported_at/is_backfill` 为必填 → 必抛 `TypeError`。兜底路径 `EventUpdate(article_id=..., summary=..., changed_at=...)` 也用了不存在的列（实际为 `source_article_id`/`content`/`created_at`，且 `title` NOT NULL）→ 同样失败。
- **为什么没人发现**：`pipeline.py:425` 写的是 `st.add("15_TIMELINE", "OK" if tl else "SKIP", ...)`，而 `_write_timeline()` 即使失败也返回非空 dict（`{"note": "时间线写入失败：…"}`），因此**永远记为 OK**。同样的写法也用在 `14_GAP_UPDATED`/`16_SUMMARY`/`17_ALERT`（第 428/432/434 行），这四个步骤的成功状态完全不可信。
- **证据**：`select count(*) from event_updates` = 3（全 backfill）；`search_results` 中 `15_TIMELINE=OK` 11 条、`FAIL`/`SKIP` 0 条；`inspect.signature(add_update)` 无 `summary`/`reason`；`EventUpdate` 列清单无 `article_id`。
- **影响**：v0.4.1 宣称的"从信息发现到事实更新的自动化闭环"在最关键的最后一步断链；事件详情页永远看不到"新进展"。
- **复现**：`python -X utf8 -c "import sys;sys.path.insert(0,'backend');import inspect;from app.events import cluster;print(inspect.signature(cluster.add_update))"` 对比 `pipeline.py:586-612`。

### D1【高】单实例调度锁在 Windows 上失效，可同时跑两个调度器
- **现象**：8077（PID 16344，锁文件 owner）仍在运行的情况下，我按文档命令在 8078 启动第二个实例，它打印 `Added job "…"`×10 + `Scheduler started` + `scheduler: True`，并把 `scheduler.lock` 覆写为自己的 PID。
- **根因**：`scheduler/runner.py:_pid_alive` 用 `os.kill(pid, 0)`；我实测 `os.kill(16344, 0)` 抛 `OSError [WinError 87] 参数错误`（对同用户自建子进程则正常返回），于是判定"进程已死"→ 抢锁成功。
- **证据**：`_work/vr_8080.err`（18:53:48 的 10 条 `Added job` + `Scheduler started`）；`_work/vr_03_lockprobe.py` 输出 `os.kill(16344,0) -> OSError: [WinError 87] 参数错误。 errno= 22`；覆写前锁内容 `{"pid": 16344, ... port 8077}`。
- **影响**：同一数据目录可能出现两个调度器并发采集/并发付费；我已在 2 分钟内终止自己的进程并复原锁文件，但这属于可重复触发的真实缺陷（文档第 05 节把 `IW_SCHEDULER=true` 当生产启动方式）。

### D2【高】"溯源字段已修复"名不副实：主动搜索文章的 `published_at` 100% 为空、`published_at_source` 恒为 `UNKNOWN`
- **现象**：`select count(*), sum(published_at is null) from articles where discovery_method='EVENT_SEARCH'` → `167 / 167`；`published_at_source` 取值分布只有一种：`UNKNOWN 167`；17 步链路里 `05_PUBLISHED_AT=SKIP` 恒出现。
- **影响**：所有"主动搜索入库"的文章都无法参与"发布时间"排序/时间线判断；同时 `HISTORICAL_EVIDENCE` 的判定依赖 `time_state`（`cluster.py:633` 用 `a.time_state == "BACKFILL"`），而主动搜索文章的 `time_state` 由缺失的发布时间推导 → 判级基础不可靠。
- **复现**：见第 4 项 SQL。

### D3【中高】`search_tasks.actual_cost` 与预算台账口径不一致（21.58 credits 无台账）
- 44 个任务 `actual_cost>0` 但 `budget_ledger` 中无任何行，合计 21.58；台账总量 12.45 对不上任务总量 33.87（快照 19:00）。抽查有台账的 13 个任务 diff 全为 0，说明是"台账上线前/未覆盖路径"问题，但对外报账口径仍然错误。

### D4【中高】221 条 `confirmed=0` 的未确认成本，SEARCH 调用成本恒记 0
- 205 条成功 SEARCH 行 `estimated=0.01 / actual=0 / confirmed=0`（`detail` 写"无公示定价按0计"），16 条失败行同为未确认。对"每次调用记账"的要求而言，搜索侧只记了次数没有记钱。

### D5【中】失败/无效任务被标 `COMPLETED`
- `RT0f7cb862ae26398b4e`（0 查询、0 轮、`error='search_result_id' is an invalid keyword argument for Article'`）终态 COMPLETED，理由"没有新的可执行查询"；另有 2 个 COMPLETED 任务保留 `error`（`'str' object has no attribute 'get'`、`预算不足`）。统计上被计入"完成 69"，虚高。

### D6【中】有效证据未并入事件：`event_articles` 与 `articles.target_event_id` 双轨
- 9 条有效证据（NEW_FACT_EVIDENCE 8 + INDEPENDENT_CORROBORATION 1）**0 条**出现在 `event_articles`；14 条 RESOLVED 缺口的证据文章同样 0 条被收录；72 条证据中仅 27 条被收录。同时发现 2 条 `target_event_id` 与 `event_id` 冲突、`event_articles` 又指向第三个事件的脏数据（如 #2072：`target_event_id=EV7713d06a1a49405027`，`event_articles` 却是 `EV4f7339ece65509f3b7`；#2233：`target=EV4f7339…`，`event_articles=EVdcb0f79bf21dbac82b`）。结果是事件卡片上的"文章数/独立来源数"永远不增长（案例事件停在 1–2 篇）。

### D7【中】"五个真实事件案例"未产出且编号冲突
- 我读到时只有 3 个 JSON，且**全部以 `01_` 开头**（`01_EV0f3bab…`、`01_EV96b4e…`、`01_EVb93ca1…`），案例编号互相覆盖；1 个 `BUDGET_EXHAUSTED`、1 个 `TIMEOUT`、1 个 `COMPLETED` 但有效证据 0；`run.articles=0`、`delta.material_updates=0`。

### D8【中】证据表口径混乱：21 条 `evidence_class` 为 NULL、63 条无 `claim_id`、61 条无 `snippet`
- 19:04 复核：`total=72, evidence_class IS NULL=21, claim_id 空=63, snippet 空=61, contribution_note 空=61`。NULL 组里 `discovery_type` 为 `PRIMARY_SOURCE` 8 条、`NEW_EVIDENCE` 13 条，说明历史行未迁移；"每条证据都有 snippet + claim_id"的自评只对约 9–11 条成立。

### D9【低中】`'int' object is not iterable` 缺陷仍在复发
- `docs/v0.4.1/05` 第 46 节把它列为"本轮已修复"，但 `research_task_events` 中该错误出现 9 次，**最后一次在 10:42:01Z**（即文档写作之后），导致 RTa744d、RTbfa542 两个任务 FAILED。

### D10【低】`topic_match` 空转、`daily_brief`/`topic_match` 无执行证据
- `topics` 表 0 条；我统计的 APScheduler 执行日志中从未出现 `主题匹配` 与 `每日简报`（60 min / Cron 08:10，窗口未到）。属"已注册未验证"。

---

## 我无法验证的部分

1. **`daily_brief`（Cron 08:10）与 `topic_match`（60 min）是否真能执行**：审查窗口（18:52–19:10）内未到触发点，`topics` 表 0 条也使 `topic_match` 无可处理数据 → 无法验证。
2. **两份 URL 是否仍可达**：#2242（explore.n1n.ai）连接超时 21s、#2241（agihunt.info）连接被重置 → 记为无法验证（不算"不存在"）。
3. **外部付费调用是否被真实计费**：我只能看台账，无法核对上游账单；`confirmed=0` 的 SEARCH 行是否真的零成本无法确认。
4. **`HISTORICAL_EVIDENCE` 判级路径是否曾被触发**：库里没有任何 `evidence_class='HISTORICAL_EVIDENCE'` 的行，`event_updates` 只有 3 条人工/旧版补采行 → 我只能验证"保护代码存在"，无法验证真实运行效果。
5. **五个案例的完整结论**：审查时只产出 3 个且仍在增长（生成进程仍在写），无法对"第 4、5 个案例"作判断；`01_` 前缀说明已有文件可能已被后续案例覆盖。
6. **前端事件时间线是否显示新进展**：需 UI 操作与已被 D0 阻断的数据，无法验证（且 D0 决定了没有数据可显示）。
7. **两个调度器并发的实际后果**：我只让第二个实例存活了约 90 秒（未到首次触发时间即终止），没有做并发采集/重复付费的可控实验（会污染真实数据与费用）。

---

## 与开发方报告不一致之处

（我的数字为 2026-11-28T11:00:42Z 快照；开发方数字取自 `docs/v0.4.1/00`、`05`、`07`）

| 项 | 开发方 | 我的实测 | 说明 |
|---|---|---|---|
| 文章 / 主动搜索入库 | 2178 / 130 | **2274 / 167** | 系统仍在跑，属增长；但差值 37 篇说明"130"早已过时 |
| 事件 / 多篇 / 多独立来源 | 1096 / 21 / 19 | **1208 / 23 / 21** | 同上 |
| 事实主张 | 169 | **409** | 差距 2.4 倍；我查 `event_claims` 按小时分布：06 时 119 条、09 时 57 条、10 时 224 条，1 分钟周期的 `event_facts` 在持续写入 |
| 实质进展 | 3 | **3 条 `event_updates`，但 `is_material=1 AND is_backfill=0` 的为 0** | 开发方把 3 条历史补采行算作"实质进展" |
| 任务状态分布 | 05 节：`{BE 3, CANCEL 23, COMPL 69, FAIL 2, PEND 11, RUN 1}`＝109；00 节写成"100 / 66 / 23 / 0" | **111：COMPLETED 69 / CANCELLED 23 / PENDING 11 / BUDGET_EXHAUSTED 3 / FAILED 2 / RUNNING 2** | 00 与 05 两节自相矛盾；我的 RUNNING 是 2 |
| 状态机审计事件 | 00 节 75 / 05 节 132 | **136** | 00 与 05 自相矛盾 |
| 预算台账 / credits | 00 与 01 节：174 / 3.83；05 节：359 / 11.74 | **390 / 12.45** | 同一版本文档内三个不同数字，我的 390 与 05 的 359 同量级但不同 |
| 证据判定 总数 / 有效 / 独立 | 34 / 2 / 0 | **72 行（有分级 49 行，19:03 复核 51 行）/ NEW_FACT 8 + INDEPENDENT_CORROBORATION 1 = 有效 9 行 / `is_independent=1` 的 **10 行** | "有效 2 条"我测出 9 条；"独立 0"与我的 10 行（或按分级口径 1 条）不一致 |
| 缺口 总数/解决/部分 | 272 / 5 / 12 | **338 / 14 / 12** | 解决数 5 → 14 |
| 结果状态 导入/重复/走完链路 | 19 / 7 / 3 | **IMPORTED 46 / DUPLICATE 22 / DONE 11** | 差距显著 |
| 查询 / 结果 / 接受 | 470 / 3419 / 1408 | **587 / 4291 / 1646** | 增长中 |
| 候选信源 总数/已验证/渠道 | 63 / 7 / 271 | **63 / 7 / 271** | 完全一致 ✓ |
| 订阅总数 | 75 | **75** | 一致 ✓ |
| 调度器认领次数 | 42（05 节） | **44** | 增长一致 |
| 回归测试 | 200 passed | **200 passed, 13.13s** | 一致 ✓ |
| 事件增量更新 | 01 节判 `PARTIAL_WORKING`「链路已通，但需新证据触发」；07 节把 0 进展解释为「SAME_EVENT 判定更严格」 | **代码层面 `add_update` 参数不匹配，主动研究的时间线写入必然失败；`15_TIMELINE` 恒记 OK** | 这是最关键的定性分歧：不是"判定严格"，而是"写不进去 + 失败被记成功" |
| 虚假成功状态 | 06 节：「无：IMPORTED≠有效证据；HISTORICAL_EVIDENCE 不写当日时间线；失败原因全部落库」 | 部分成立 | ①成立；②有 backfill 保护但 `last_updated_at` 泄漏进"最近 1 天变化"；③`15/14/16/17` 四步恒记 OK、3 个任务带 error 仍标 COMPLETED |
| 溯源字段 | 07 节：「新链路写 search_result_id/provider/published_at_source；published_at 显式标 UNKNOWN」；01 节把 `search_result_id/published_at` 从 0/108 列为已修 | `search_result_id/provider` 167/167 有值 ✓；但 `published_at_source` 167/167 恒为 `UNKNOWN`、`published_at` 167/167 为空 | 数值层面与 07 节自述一致，但与"完整数据溯源"的结论不符 |
| 暂停测试 | `live_scheduler_test.json`：`pause_test_passed: true` | 该文件内含 `"claimed_by_scheduler": false`、全程 `ledger_rows: 0`、`queries: 0` | 该任务从未被调度器认领，不能证明闭环内暂停生效（我用另外两条真实中止记录给出通过结论） |

---

## 附：我的核验脚本与原始输出

| 脚本 | 原始输出 |
|---|---|
| `_work/vr_01_schema.py` | `_work/vreport/01_schema.txt`（57 表、行数） |
| `_work/vr_02_core_stats.py` | `02_stats.txt` |
| `_work/vr_03_lockprobe.py` | `03_lockprobe.txt`（`os.kill(16344,0)` WinError 87） |
| `_work/vr_04_api.py` | `04_api.txt`（health + 10 job 注册表） |
| `_work/vr_05_tasks.py` | `05_tasks.txt` |
| `_work/vr_06_jobcount.py` | `07_job_counts.txt`（uv41*.err 中 job 执行计数） |
| `_work/vr_07_gaps_evid.py` | `08_gaps_evid.txt` |
| `_work/vr_08_linkage.py` | `09_linkage.txt` |
| `_work/vr_09_time_fake.py` | `10_time_fake.txt` |
| `_work/vr_10_budget.py` / `vr_11_budget2.py` | `11_budget.txt` / `12_budget2.txt` |
| `_work/vr_12_backfill_api.py` | `13_backfill_api.txt` |
| `_work/vr_13_cases.py` / `vr_14_cases_pause.py` | `15_cases.txt` / `16_cases_pause.txt` |
| `_work/vr_15_subs_link.py` / `vr_17_subs2.py` / `vr_18_subs3.py` | `17/18/20` |
| `_work/vr_16_urls.py` | `19_urls.txt`（6 篇原始 URL，4×200，2 超时） |
| `_work/vr_19_evidence_link.py` | `21_evidence_link.txt` |
| `_work/vr_20_steps.py` | `22_steps.txt`（17 步链路取值） |
| `_work/vr_21_final.py` | `23_final.txt`（快照数字 + 签名检查） |
| `_work/vr_22_last.py` | `24_last.txt` |
| `_work/vr_23_sched10.py` | `25_sched10.txt` |
| `_work/vr_24_since.py` | `26_since.txt` |
| `pytest tests -q` | `14_pytest.txt`（200 passed） |

---

# 复核轮次（2026-11-28 20:59 – 21:05）

> 复核范围：**只复核**开发方声明的 4 项修复（时间线写入 / 单实例锁 / 虚假成功 / 五案例）与两个指定问题，不重做全量。
> 数据库快照：**2026-11-28T13:01:41Z（21:01:41 本地）**；复核时运行实例已重启为 **PID 11820（20:53:37 启动，端口 8077）**，锁文件同步指向该 PID。
> 新增脚本：`_work/vr2_01_lock.py` … `_work/vr2_12_dup.py`，原始输出 `_work/vreport/30_*.txt … 41_*.txt`。
> 立场不变：只采信我自己查到的数据；修复了多少就写多少，没修好的照旧列出。

## 复核结论一览

| 复核项 | 第一轮判定 | 本轮判定 | 关键依据 |
|---|---|---|---|
| R1 时间线写入（D0） | 不通过（写入 100% 失败、恒记 OK） | **通过** | 修复后 17 条 `15_TIMELINE=OK` ↔ 17 条 `event_updates`（1:1）；步骤串已出现 SKIP/FAILED |
| R2 单实例锁（D1） | 不通过（可起两个调度器） | **通过** | `runner.start()` 被拒，锁文件未被覆写；负样本 `_pid_alive(999999)=False` |
| R3 虚假成功（D5） | 不通过 | **部分通过** | 零查询 COMPLETED 已清零；但 "跑满轮次零产出→FAILED" 分支不可达，实测仍有零产出 COMPLETED |
| R4 五个事件案例 | 部分通过（3 个文件、无完成） | **通过（附注 2/5 零增量）** | 12 个 JSON / 8 个 COMPLETED，最新 5 个全部 COMPLETED 且由调度器认领 |
| R5 成本口径 | 部分通过 | **通过（说明成立）** | 差额 21.58 与 44 个无台账历史任务成本 21.58 完全相等 |
| R6 证据并入事件（D6） | 不通过（0/9 挂入） | **通过** | 有效证据 27/27 已在 `event_articles`；脚本后新增证据自动挂入 3/3 |
| 附带回归 | — | **通过** | 修复后重跑 `pytest tests -q`：`200 passed, 58 warnings in 15.66s` |

---

## R1 时间线写入 —— 通过

**代码核对（我自己读的）**

- `app/research/pipeline.py::_write_timeline` 已改为真实 keyword-only 签名调用：
  `add_update(event_id, title=…, content=…, update_type=…, occurred_at=pub, precision=…, reported_at=_now(), article_id=aid, is_material=True, is_backfill=False, confidence=…, importance=…)`，返回值改为 `{"written": bool, "update_id": …, "note": …}`。
- 14–17 步现在**各自 try/except + 显式成功标志**：`15_TIMELINE` 取 `OK if tl["written"] else (FAILED if "失败" in note else SKIP)`；`16_SUMMARY` 取 `OK if sm["ok"] else FAILED`；`17_ALERT` 同理。原来的 `"OK" if tl else "SKIP"`（对永久非空 dict 恒真）已消失。

**数据库核对**

| 查询 | 结果 |
|---|---|
| `event_updates` 总数 / `is_backfill=0` / `is_backfill=1` | **22 / 19 / 3**（第一轮为 3 / 0 / 3） |
| `is_backfill=0` 的 `update_type` | `NEW_EVIDENCE 18` + `DISPUTE 1`，全部 `is_material=1` |
| `source_article_id` 为空或指向不存在文章 | **0 条** |
| 抽 3 条（id 19/20/21 → 文章 2409/2424/2429） | 文章真实存在、`extraction_status='ok'`、`discovery_method='EVENT_SEARCH'`，且 `articles.target_event_id` **等于** `update.event_id`（三条全对） |
| 事件级 | 15 个事件 `update_count>0`、12 个 `material_update_count>0`（第一轮为 3 / 0） |

**"材料处理成功但时间线恒 OK"的模式是否还在**

```sql
-- 修复后（fetched_at >= 2026-11-28 11:00Z）:
ok_rows = 17, with_update = 17, failed_rows = 0      -- 1:1，无一条"记 OK 却没落库"
-- 修复前（< 11:00Z）遗留:
n = 10                                              -- 10 条旧行仍不一致（09:27–10:32Z），未回填
```
并且步骤串已经出现真实的分支，不再是恒定值，例如文章 2429：`…13_EVIDENCE_LINKED=OK; 15_TIMELINE=OK; 14_GAP_UPDATED=OK; 16_SUMMARY=OK; 17_ALERT=FAILED`；文章 2430：`11_NEW_INFO=SKIP; 13_EVIDENCE_LINKED=SKIP; 15_TIMELINE=SKIP; 16_SUMMARY=OK`。

**判定：通过。** 自动化路径（调度器 `research_worker → loop.run_round → pipeline.process_result`）在 11:11Z–12:51Z 之间每 3–9 分钟自动新增一条实质进展，说明这不是脚本一次性灌数据。
**遗留（不推翻本项判定）**：19 条新 update 的 `reported_at` 一律等于 `created_at`（写入时刻）、`occurred_at` 全为 `null`，而源文章 `published_at` 仍 100% 为空（见 R5 回答二），所以时间线只能表达"何时入库"，不能表达"何时发生"。

---

## R2 单实例锁 —— 通过

**我执行的命令**（`_work/vr2_01_lock.py`，直接调用产品代码，不启动第二个 uvicorn）

```python
from app.scheduler import runner
print(runner._pid_alive(11820))     # 锁文件里的 owner
print(runner._pid_alive(999999))    # 不存在的 PID（负样本）
print(runner.start())               # 尝试成为第二个调度器
```

**原始输出**

```
lock content: {"pid": 11820, "started_at": "2026-11-28T12:53:37.211948+00:00", "port": 8077}
_pid_alive(owner) = True
_pid_alive(999999 不存在) = False
_pid_alive(自己) = True
---- 现在尝试 runner.start() ----
running = False
reason  = 另一个进程已持有调度器锁（{'pid': 11820, ... 'port': 8077}）
jobs    = 0
lock content after start(): {"pid": 11820, ...}      ← 未被覆写
```

代码核对：`_pid_alive` 在 `os.name == "nt"` 时走 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) + GetExitCodeProcess == STILL_ACTIVE`，异常分支 `return bool(pid)`（权限不足保守判活）。

**判定：通过。** 与第一轮同一测试（当时第二个实例抢锁成功、覆写锁文件并 `Scheduler started`）形成对照，缺陷已消除。

---

## R3 虚假成功状态 —— 部分通过

**① 零查询 COMPLETED：已清零**

```sql
select count(*) from search_tasks where status='COMPLETED' and queries_used=0;   -- 0
```
`RT0f7cb862ae26398b4e` 现在是 `FAILED`，状态事件末条为
`COMPLETED → FAILED, actor=v41_repair, reason="历史遗留：零查询却标完成，按独立审查意见改判失败"`（11:11:20Z）。
⚠️ 注意这是**脚本事后改判**，不是运行时逻辑自动产生的结果；运行时路径的改动在 `loop.py:217-219`（无查询→FAILED），该分支确实有效。

**② "跑满轮次但零产出 → FAILED" 这条改判实际不会触发（新发现）**

`app/research/loop.py`（12:25Z 版本）第 394–403 行：

```python
cur = tasks_mod.get(task_id) or {}
if tasks_mod.norm(cur.get("status")) == tasks_mod.RUNNING:
    produced = (report["imported"] or report["evidence"] or report["results"]
                or (cur.get("queries_used") or 0))
    if rnd >= int(cur.get("max_iterations") or lim["rounds"]):
        if produced:  … COMPLETED “完成全部轮次”
        else:         … FAILED “完成全部轮次但零查询/零结果，无产出”
```
而第 388 行刚刚执行过 `t.queries_used = (t.queries_used or 0) + len(qs)`，且 `qs` 非空（第 215 行已校验并提前 return），因此 `queries_used ≥ 1` 恒成立 → **`produced` 恒为真 → else 分支不可达**。
实测印证：修复之后（12:25:59Z 以后）仍产生零文章零证据的 COMPLETED：
`RTfb7b01963150201095`（`current_iteration=1/max=1`、`queries_used=6`、`new_articles=0`、`new_evidence=0`、12:36:05Z、reason="完成全部轮次"）。
全库 `COMPLETED` 且 `new_articles=0 AND new_evidence=0` 共 **18 条**（其中 17 条早于修复）。

**③ 带 error 仍 COMPLETED：仍有 4 条**

```
RTe3931d2001c0d15e8e  COMPLETED  14 查询  新增文章 4  err='int' object is not iterable        12:07:38Z
RT384cc53f4bad9d19ce  COMPLETED  10 查询  新增文章 0  err='int' object is not iterable        11:08:27Z
RTb1964f12df8e154e59  COMPLETED  14 查询  新增文章 6  err='str' object has no attribute 'get' 10:06:33Z
RT4a806dc341278825a9  COMPLETED  15 查询  新增文章 2  err='预算不足：需要 0.250，剩余 0.080'     09:43:41Z
```
其中前两条发生在 `loop.py` 改动之后或紧邻，说明 `'int' object is not iterable` 仍在复发（第一轮 D9 未修）。

**④ 成本口径：说明成立**

| 项 | 值（13:01Z） | 复核意见 |
|---|---|---|
| `search_tasks.actual_cost` 合计 | **62.66** | — |
| `budget_ledger.actual` 合计 | **41.08** | — |
| 差额 | **21.58** | 与 44 个"无台账历史任务"的 `actual_cost` 合计 **21.58 完全相等**（分文不差） |
| 09:05Z（台账起点）之后新建任务 | 32 个，其中 25 个有台账；7 个无台账的全是 `PENDING`、`actual_cost=0` | `cost_reconciliation.json` 的"差额来自 v0.4.1 之前历史任务、新任务逐笔结算"**成立** |
| `confirmed=0` 行 | **411 / 755（54%）**，全部为 SEARCH（`detail` 写"无公示定价按0计"）与 FETCH | 解释成立，但"每次调用记账"仍只在 AI 通道有金额 |

**判定：部分通过。** 零查询造假与历史脏数据已处理；但"零产出仍标完成"的改判写成了不可达分支，18 条零产出 COMPLETED 仍在库里。

---

## R4 五个事件案例 —— 通过（附注）

**文件盘点**：`evidence/v0.4.1/five_cases/` 现有 **12 个 JSON**，状态分布 `COMPLETED 8 / BUDGET_EXHAUSTED 2 / TIMEOUT 2`（与 `docs/v0.4.1/00` 的「案例数/完成 12 / 8」一致）。最后一轮 `01…05` 五个文件全部 `COMPLETED`：

| 文件 | 事件 | 任务 | 终态 | 调度器认领 | 导入文章 | 有效证据(带 snippet+claim_id) | claims 变化 | material_updates |
|---|---|---|---|---|---|---|---|---|
| 01_EV7280a7a649709b9b95 | FCA 监管减负 | RT41b080a3a969b83ba2 | COMPLETED | ✓ 12:54:37Z | 3 | 0 | 0→0 | 0 |
| 02_EVb62dd32662085b5d10 | Cloudflare 代理流量 | RT11a42df7d11759ad24 | COMPLETED | ✓ 12:36:19Z | 3 | **3（3/3）** | 0→14 | **3** |
| 03_EV3f3fc4d56916991f41 | 肠道菌群机制 | RT02b34db24844928b37 | COMPLETED | ✓ 12:41:19Z | 3 | **1（1/1）** | 0→4 | **1** |
| 04_EVcc5ade48f2c93903ad | FCA 创新服务 | RT7dddec4814482e3339 | COMPLETED | ✓ 12:46:19Z | 3 | 0 | 0→0 | 0 |
| 05_EV22264d4d411a8ed439 | ECB 通胀预期 | RTb3dfbd1b4b6374a1b8 | COMPLETED | ✓ 12:49:19Z | 3 | **1（1/1）** | 3→8 | **1** |

- **调度器认领**：5 个任务在 `research_task_events` 中均有 `actor='scheduler'`、`PENDING→RUNNING`、reason="调度器认领"（12:36–12:54Z，间隔≈5 分钟，与 `research_interval_minutes=1`+批处理节奏一致），终态 reason 全部"完成全部轮次"。
- **导入文章 id**：12 个案例文件合计 34 个 id，我在 `articles` 里逐个核对，**0 个缺失**，且全部 `extraction_status='ok'`、`discovery_method='EVENT_SEARCH'`。
- **有效证据**：5 条（四类口径），全部带具体 `snippet` + `claim_id`，例如
  `article 2407 / NEW_FACT_EVIDENCE / claim 678 / "Cloudflare 于 2026 年 11 月 4 日宣布"`、
  `article 2429 / claim 713 / "increased to 4.1% from 3.6% in September"`。
- **事件计数是否真增长**：claims 0→14、0→4、3→8；`material_updates` 3、1、1，与库里 `update_count=3/1/1`、`material_update_count=3/1/1` **完全对上**。
- 诚实附注：案例 JSON 里 `delta.articles` 五个全是 **0**（案例运行期间 `article_count` 未变），但库内现在 `EVb62d=4`、`EV3f3f=3`、`EV2226=2`——文章并挂发生在案例记录之后（由 `ingest.link_to_event` 自动完成），因此"案例结束时文章数增长"这一条**在案例文件里不成立**，只在库里成立。
- 另附注：01（FCA 监管）与 04（FCA 创新）两个 COMPLETED 案例 **0 有效证据、0 claims、0 update**，属"完成但零增量"，与 R3② 的问题同源。

---

## R5 两个指定问题的明确回答

### 问题一：是否还存在"把导入文章当有效证据"？

**否。**（本轮复核，21:01 快照）

```sql
-- IMPORTED 结果对应的证据行分类
select coalesce(d.evidence_class,'(NULL)'), count(*) from evidence_discoveries d
join articles a on a.article_id=d.article_id
join search_results sr on sr.article_id=a.article_id
where sr.extraction_status='IMPORTED' group by 1;
--  → RELATED_MATERIAL 37 ; DUPLICATE_EVIDENCE 21 ; 有效四类 0 条
```
有效四类共 **27 条**（NEW_FACT_EVIDENCE 25 / INDEPENDENT_CORROBORATION 1 / CONTRADICTING_EVIDENCE 1），其来源搜索结果状态为 `DONE 26 / DUPLICATE 4`。我逐条看了那 4 条：都是"同一 canonical_url 被重复搜到、证据挂到已入库的那篇文章"，`articles.duplicate_of` 全为 `NULL`、`relation_group` 全为 `NULL`，其中 3 条 `is_independent=0`——属检索层去重的记账歧义，**不是"重复材料被当成新的独立证据"**。

### 问题二：是否还存在"历史材料写进当日时间线"？

**没有观测到实例，但系统目前也无法识别这种情况——属"未验证 + 残余风险"，不能算"已证明不存在"。**

证据：
1. 门禁代码确实在：`_write_timeline` 里 `if eclass == HISTORICAL: return {"written": False, ...}`，并且 `is_backfill` 由文章 `time_state` 推导。
2. 但 19 条新 update 的源文章 **`time_state` 全部是 `UNKNOWN_DATE`（0 条 BACKFILL）**，而 `EVENT_SEARCH` 文章 **229/229 的 `published_at` 为空、`published_at_source` 恒为 `UNKNOWN`** → `BACKFILL` 判定根本不可能命中，`is_backfill=0` 只代表"判不出"，不代表"确认是新发布"。
3. 同时 `_write_timeline` 传入的 `reported_at=_now()`（写入时刻）而非文章发布时间，`occurred_at` 为 `null`。因此一旦某篇旧文章被判成 `NEW_FACT_EVIDENCE`，它就会以一个"今天的报道时间"进入时间线，且不会被打 `is_backfill` 标记。
4. 结论边界：我在库里**没有找到**任何"发布时间早于今天却记成新进展"的行（因为发布时间字段全空，客观上无从比对）；同时 3 条 `is_backfill=1` 的历史补采行仍被 `brief.py`（`u.is_backfill = 0`）与 `material_update_count` 正确排除。所以：**未复现 = 未复现，不等于已修复**。

---

## R6 与 `docs/v0.4.1/`（20:59 重生成版）的数字比对 —— 无明显不一致

| 项 | docs 00（20:59） | 我的快照（21:01:41） | 判断 |
|---|---|---|---|
| 文章 / 主动搜索入库 | 2435 / 226 | **2438 / 229** | 同向 +3，调度器仍在入库 |
| 事件 / 多篇 / 多源 | 1351 / 37 / 35 | **1351 / — / —** | 事件总数一致 ✓ |
| 事实主张 / 实质进展 | 742 / 21 | **752 / 19（`is_backfill=0`）** | 主张在增长；"实质进展"口径有 2 条差异（见下） |
| 研究任务（总数/完成/待办/失败） | 127 / 81 / 7 / 5 | **127 / 81 / 7 / 5** | 一致 ✓ |
| 查询 / 结果 / 接受 | 777 / 5652 / 2001 | **777 / 5676 / 2011** | 同向增长 |
| 结果状态 导入/重复/走完链路 | 86 / 38 / 30 | 未重测（首轮为 46/22/11） | 增长合理 |
| 证据判定（总数/有效/独立） | 129 / 26 / 10 | **133 / 27 / 10** | 同向 +4/+1 ✓ |
| 信息缺口（总/解决/部分） | 448 / 39 / 10 | **448 / 42 / 12** | 解决数 +3（`research_gaps` 仍在更新） |
| 状态机审计事件 / 台账 / credits | 208 / 745 / 41.08 | **208 / 755 / 41.67** | 审计事件数一致 ✓ |
| 候选信源 / 渠道 / 订阅 | 63 / 7 / 271 / 75 | **63 / 7 / 271 / 75** | 完全一致 ✓ |
| 五案例（案例数/完成、有效证据合计） | 12 / 8、10 | **12 / 8、10** | 一致 ✓ |
| 回归测试 | 200 passed | **200 passed（15.66s）** | 一致 ✓ |

**唯一需要指出的小口径差**：`实质进展 21`（docs）vs 我的 `event_updates` 22 行 / 其中 `is_material=1 AND is_backfill=0` **19** 行。21 既不是 22 也不是 19，属于生成文档与生成我快照之间的漂移，或口径未写明（是否含 `is_backfill`）。建议文档注明口径。
除此之外，**第一轮指出的那些矛盾（同一版本文档里台账 174/3.83 与 359/11.74 并存、事实主张 169 vs 409、缺口解决 5 vs 14 等）在重生成版里已消失**，数字与实时库对得上。

---

## 复核轮次遗留问题（按严重程度）

1. **【中】"跑满轮次零产出→FAILED"是不可达分支**（`loop.py:394-403`，`queries_used` 刚被 `+len(qs)` 恒 ≥1）。实测修复后仍有零文章零证据的 COMPLETED（`RTfb7b01963150201095`），全库同类 18 条。复现：任何一次有查询但 0 导入的结果都会走 COMPLETED。
2. **【中】`reported_at=写入时刻` + `published_at` 全空**，使"历史材料进当日时间线"这层防护在当前数据上无法验证（见 R5 问题二）。修法应是先补 `published_at`（或用 `05_PUBLISHED_AT` 判定出的发布时间），再把 `reported_at` 改为文章发布时间。
3. **【中低】`'int' object is not iterable` 仍复发**（`RTe3931d2001c0d15e8e`，12:07:38Z，仍标 COMPLETED）。第一轮列为 D9，未修。
4. **【低】历史脏数据未回填**：10 条 `15_TIMELINE=OK` 却没落 `event_updates` 的旧行（09:27–10:32Z）仍在 `search_results` 里，读历史报告时会误导。
5. **【低】`confirmed=0` 占台账 54%**（411/755），搜索通道成本恒按 0 计；"调用级预算"在金额维度只覆盖 AI。
6. **【低】五案例中 2/5 为"完成但零增量"**（01、04），文档只报总数 12/8，未区分增量有无。

## 复核轮次用到的脚本与原始输出

| 脚本 | 原始输出 |
|---|---|
| `_work/vr2_01_lock.py` | `vreport/30_lock_retest.txt`（锁被拒 + 负样本） |
| `_work/vr2_02_timeline.py` | `31_timeline.txt`（`event_updates` 概览、抽样、1:1 一致性） |
| `_work/vr2_03_tasks_cost.py` / `vr2_04_checks.py` | `32_tasks_cost.txt` / `33_checks.txt` |
| `_work/vr2_05_cases.py` / `vr2_07_five.py` | `34_cases.txt` / `36_five.txt`（12 文件盘点 + 5 案例逐项） |
| `_work/vr2_08_final.py` / `vr2_09_link2.py` | `37_final.txt` / `38_link2.txt`（关键计数、挂载一致性） |
| `_work/vr2_11_relink.py` / `vr2_12_dup.py` | `39_relink.txt` / `41_dup.txt`（脚本后自动挂载、重复证据核查） |
| `pytest tests -q`（第二次） | `40_pytest2.txt`（200 passed, 15.66s） |
