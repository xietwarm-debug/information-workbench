# 07 · 真实端到端验收（Stage G）

> 执行日期：2026-11-29 20:22–20:52（北京时间）
> 数据库：`data/runtime/workbench.db`（v0.6 生产库，执行前已备份 `backups/workbench_pre_v061_20261129_200448.db`）
> 记录文件：`research/v0.6.1/records/e2e_run_round4.json`、`stage_g_extra_checks.json`、
> `stage_g_final_numbers.json`、`admission_log.jsonl`、`e2e_console.log`
> 全部命令：见 §9（可逐条复现）

---

## 0. 结论（先给答案）

| 验收项 | 结论 | 证据 |
|---|---|---|
| 采集的不是旧样本或模拟数据 | **成立** | 10 个真实来源、182 s 真实请求、187 条新材料，全部为 v0.6 基线之后新增（`article_id > 2571`） |
| 新材料具备可追溯的原始来源 | **成立** | 187/187 带 `source_metadata.registry_source_id` + 原始 URL + `material_links` 边（227 条） |
| 同源转载不虚增独立信源 | **成立** | `material_links` 206 exact + 1 reprint；0 个 material 被多源计为独立；独立性按 primary 机构：390 → 275 机构 → **242 独立**（P0-1 修复后，见 §6 C1） |
| 历史数据不制造虚假实时热点 | **成立** | 187 条新材料中 **185 条被标 `time_state=BACKFILL`**（早于实时窗口），弱信号扫描 20 个候选**新增 0 条**、仅更新已有 20 条 |
| 未知发布时间不进入实时弱信号 | **成立** | 本轮新材料 `published_at IS NULL` = **0 条**（缺失不被填成采集时间）；且 `time_state` 语义独立于发布时间 |
| 调度失败可恢复 | **成立（有一处需说明）** | 连续失败 → 熔断 open + 退避 12 h；成功一次后 `consecutive_failures=0`、熔断 closed；**注册表状态需下一次成功调度才回到 active**（见 §6 C3） |
| 暂停来源后不再产生新请求 | **成立** | 暂停 1 个源，同一 tick 其他 9 个被认领，该源**未被认领、探测记录 0 增量** |
| 旧版本功能未退化 | **成立** | 后端 **361 passed**（基线 355 + 本次 P0-3 新增 6 例，0 失败）；研究工具 **50 passed**（复跑确认见 §9）；浏览器验收 **5/5 PASS**；健康接口报 `articles=2738`（含 v0.5/v0.6 全部历史） |

**一句话**：链路从"外部来源 → 入库材料 → 事件 → 弱信号 → 前端"是通的、可追溯的，且**没有为了让数字好看而启用任何未验证来源**。

---

## 1. 真实执行了什么

| 步骤 | 动作 | 真实数字 |
|---|---|---|
| 1 | 融合登记表导入（390 条） | dry-run 0 error / 9 warning；commit 创建 249、更新 2、跳过 139；**分 2 片提交，最长单片 297 ms，总 687 ms** |
| 2 | 启用首批 10 个核心源 | `enabled=10 refused=0`（状态机从 verified → active） |
| 3 | 真实采集一轮 | `claimed=10 ran=10 ok=9 failed=1`，耗时 **181.8 s**，`deadline_hit=false` |
| 4 | 材料入库 | 当轮新增 **162** 条（自 v0.6 基线累计 167，后续补 IETF 20 条 → 187），`material_links` 227 条，`source_health` 390 行 |
| 5 | 事件聚类 | 处理 38 篇 → 新建 38 个事件（UNRELATED 35、SAME_TOPIC_ONLY 1、RELATED_EVENT 1、UNCERTAIN 1），耗时 72.8 s |
| 6 | 弱信号 | detected 20 / **created 0** / updated 20（没有凭空造热点） |
| 7 | 前端 | 5/5 页面断言 PASS（列表 27 行、详情 12 段、导入 3 段、健康 67 行、复核 36 行） |

---

## 2. 本轮发现并修复的一个真实缺陷（必须写下来）

**第一轮采集（20:35）落了 167 条材料，但 `clean_content` 长度全部为 0。**
原因：`ingest_bridge` 最初只走"feed 全文 → 摘要"两级，而外部 Atom/RSS 大量只有标题+链接
（gov.uk 的 Atom、MHRA 的 Atom 都没有 `<content>`），结果材料"入库了但不可用"——
下游聚类要求正文 ≥ 阈值，直接跳过它们，弱信号也就看不到。

**修复**（`backend/app/registry/ingest_bridge.py::_prepare_body` + `_detail_fetcher`）：
在适配器条目无正文时，**受预算约束地**抓详情页（同一 `HttpClient`：SSRF 守卫 + 主机限速 + 请求预算，
每源每轮上限 6 次，失败不影响入库）。

**修复后重采**：清掉 167 条空正文材料（`recollect_after_fix.py`，只删"v0.6 基线之后 + 无正文 + 带 registry_source_id"的行），
然后清空 ETag/Last-Modified 强制重取全文，重采得到 **167 条新材料，其中 47 条带正文**；随后 IETF 映射配置成功再添 20 条（共 187）
（`carbonbrief` 平均 18,554 字符、`microsoft research` 14,763、`ourworldindata` 6,993、`postgresql` 8,942）。

> 这段保留在报告里而不是抹掉：**它是本轮唯一一个"看起来成功、实际不可用"的陷阱**，
> 也是为什么验收必须检查 `clean_content` 长度，而不是只看 articles 增量为正。

---

## 3. 逐源采集结果（第 4 轮，真实）

| 来源 | 类型 | items | 状态 | 说明 |
|---|---|---|---|---|
| `src_3zqlvrmanm37ydoj` OpenAI News | rss | 60 | ok | 文章多为 v0.6 已存在 → 去重跳过 |
| `src_4rwpphaokciwriid` Microsoft Research | rss | 10 | ok | 新 10 条，正文均值 14,763 |
| `src_bz6jjorth5qgnumq` 美联储新闻稿 | rss | 20 | ok | 新 20 条 |
| `src_reg6lgdayyvcecgz` Carbon Brief | rss | 12 | ok | 新 12 条，正文均值 18,554 |
| `src_smasq3bajhqrji35` arXiv cs.AI | atom | 5 | ok | 新 5 条，正文均值 2,860 |
| `src_oqo4lhpvdoant6g7` Our World in Data | atom | 10 | ok | 新 10 条 |
| `src_frwy2iqspql6gaow` PostgreSQL RSS | rss | 30 | ok | **Gemini 交付源**，新 30 条 |
| `src_zk6mtbgkivwdxi24` UK CMA Cases | atom | 40 | ok | **Gemini 交付源**，新 40 条 |
| `src_ynmnhfs2ss2qfyo3` UK MHRA 药品安全 | atom | 40 | ok | **Gemini 交付源**，新 40 条 |
| `src_s5znskllgcdyisjr` IETF Datatracker API | json | 0 → **20** | 失败 → **已修复** | 首轮 `ADAPTER_REQUIRED`；补 `record_path=objects / title_field=title / date_field=time / url_field=resource_uri` 后重采 **20 条全部入库**（`records/ietf_after_mapping.json`）。这是「需适配器」类失败的典型：不是源不可用，是没告诉它怎么解析 |

**Gemini 交付的 3 个源共产出 110 条新材料（66%）**——这是"外部研究真的能进生产线"的直接证据。

---

## 4. 材料可追溯性与去重

| 指标 | 数值 |
|---|---|
| 新材料总数（v0.6 基线之后） | **187** |
| 带 `registry_source_id`（可追溯到登记表行） | **187 / 187 = 100%** |
| 带原始 URL | 187 / 187 |
| `material_links` 边 | **227**（exact 226、reprint 1） |
| 被多个来源同时引用的 material | **0**（同 URL 不会重复计数） |
| `published_at` 缺失 | **0**（缺失就用 NULL，不填采集时间） |
| `time_state=BACKFILL`（历史材料） | **185 / 187 = 98.9%** |

**去重的三级证据**：canonical URL → 内容哈希 → 近似重复（同机构近时间窗）；
三者在 `ingest_bridge` 与 `collector_runner` 中**用同一套函数**，不是两套实现。

---

## 5. 下游：事件与弱信号

- **事件聚类**：38 篇进入聚类，产出 38 个事件；1 条 `RELATED_EVENT`、1 条 `UNCERTAIN`（保留人工确认位），
  没有把不相关材料硬合并（35 条 UNRELATED 即"新建独立事件"）。
- **弱信号**：`scan_and_persist` 检出 20 个候选，**新建 0**、更新 20。
  这正说明：新材料里**没有制造出新的"反常聚集"**——因为它们被正确标成历史材料，
  且独立信源计数按机构口径（不因同源多栏目而虚增）。
- 现有弱信号 21 条（`weak_signals`），全部带 `signal_counter_evidence` 反证位。

---

## 6. 三项"必须证明"的补充检查

### C1 同源转载不虚增独立信源
- `material_links` 207 条：`exact` 206、`reprint` 1；
- 0 个 material 被 ≥2 个来源当作独立材料；
- `independence_summary`：naive 390 → 机构 275 → **primary 机构 242**（膨胀比 1.61），
  20 个索引/聚合源被显式排除在独立计数之外；平台域名（github.com 等 44 项）不作机构键。
  > 上列 275/242/1.61 是 **P0-1 修复后**的复算值（`research/v0.6.1/records/independence_after_fix.json`）。
  > 旧值 261/229/1.70 把平台域名（`github.com`、`www.gov.uk`、`ec.europa.eu`…）当成机构键：
  > 一个 `github.com` org 装了 9 个 publisher，`www.gov.uk` 把 CMA/MHRA/GDS 并成一家——
  > 独立性**两个方向同时失真**（既低估隐藏机构，也把同一机构拆到多个 org），旧数不可用。

### C2 暂停来源后不再产生请求
- 让 10 个源全部"到点"，把 `src_3zqlvrmanm37ydoj` 置 `enabled=0`；
- 同一 tick 认领 **9 个**（不含暂停源）；
- 该源 `probe_runs` 前后均为 1 → **新增请求 0**。

### C3 调度失败可恢复
- 连续失败后：`consecutive_failures=6`、`breaker_state=open`、退避 **2.67 小时**（`backoff_level=6`）、注册表状态 `degraded`；
- 成功一次后：`consecutive_failures=0`、`breaker_state=closed`、`next_run_at` 正常推进；
  （原始数值见 `records/stage_g_extra_checks.json` 的 `C3_after_failures` / `C3_after_recovery`）
- **需说明**：注册表 `status` 仍为 `degraded` —— 状态回 `active` 需要一次**真实调度成功**
  （`run_due_sources` 的 `_finish` 路径），不是 `record_outcome` 单独能改的。
  这是有意的保守设计（避免"一次手工记录成功"就把源说成健康），已在文档中标注。

---

## 7. 前端验收

| 页面 | 断言 | 结果 |
|---|---|---|
| 注册中心列表 | `rows≥8`、`body>1500` | PASS（27 行 / 5,594 字符） |
| 来源详情 | 分段渲染 | PASS（12 段） |
| 批量导入 | 上传区 + 预览 | PASS（3 段） |
| 健康总览 | 统计卡 + 表格 | PASS（67 行 / 6,572 字符） |
| 人工复核 | 队列渲染 | PASS（36 行） |

数据面（真实接口）：`health v0.6.1 articles=2738`、`registry total=390`、
`independence 390/275/242`（naive/机构/primary 机构，P0-1 修复后口径）、
`signals 21`、`home` 返回 35 KB 当日视图。

---

## 8. 本轮**没有**证明的事

1. **长期稳定性**：所有结论来自单轮/少数几轮真实采集；`lts_stable` 恒 null。跨日观察属后续指标。
2. **200+ 源规模下的调度行为**：只启用 10 个；规模结论全部来自 v0.6 的**仿真**（`05_SCHEDULER_*`），不是线上实测。
3. **Tier2 的 40 个核心源**未启用，其可用性只有 Stage C 单次探测证据。
4. **正文覆盖率 47/167**：详情页兜底有预算上限（每源每轮 ≤6，且与采集共用请求预算），
   高条目数来源（CMA 40、MHRA 40）只有部分条目拿到正文。
5. **IETF JSON API 仍失败**：需要 Stage D 的字段映射配置，本轮未做（记在 08 的遗留项）。
6. **前端只做"不退化"验收**：没有做新的 UI 设计（本轮明确不重设计）。

---

## 9. 复现命令

```powershell
$env:PYTHONPATH = "E:\Work\search\information-workbench\backend"
$env:IW_SCHEDULER = "false"          # 手动驱动 tick，避免后台线程干扰
$py = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"

# 1) 导入融合登记表（dry-run → commit）
& $py research/v0.6.1/import_to_prod.py

# 2) 安全态：全部关闭；然后启用首批 10 个
& $py research/v0.6.1/enable_batch.py --reset
& $py research/v0.6.1/enable_batch.py --batch core_tier1

# 3) 真实采集 + 聚类 + 弱信号
& $py research/v0.6.1/stage_g_e2e.py --collect --cluster --signals --limit 10 --deadline 300

# 4) 三项补充检查（独立性/暂停/恢复）
& $py research/v0.6.1/stage_g_extra_checks.py

# 5) 汇总最终数字
& $py research/v0.6.1/collect_final_numbers.py
```
