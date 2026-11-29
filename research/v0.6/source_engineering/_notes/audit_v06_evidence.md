# v0.6 信源工程交付物 · 证据链独立审计（audit_v06_evidence）

> 审计对象：`docs/v0.6/source_engineering/{00,01,02,03,04,05,09,10,11}_*.md` + 其引用的机器工件
> 审计方式：只读复核。全部数字由审计脚本从原始工件（`records/*.jsonl`、`records/*.json`、`experiments/stage_f/out/*`、`07/08`、`corpus/manifest.json`、运行时 SQLite 只读视图）独立重算后与文档逐格比对。
> 审计时间：2026-11-29 · 分支 `dev/v0.6`（HEAD `b16773d`，工作区仅 10 号文档有 1 行未提交修改）
> 审计脚本（仓库外）：`E:\Work\search\_work\audit_v06\c1_*.py … c26_*.py`，解释器 `_work\venvs\v06`。

---

## §1 结论

**PASS WITH FIXES（结论方向成立，但 4 处口径错误必须修）**

一句话：141 源五级判定、Stage D 分层矩阵、Stage F 容量矩阵、身份六层计数、07/08 登记表与"55.56% 溯源"这些**主干数字全部可复算通过**（逐格核对约 210 个数，187 个完全一致），未发现任何伪造的路径/URL/报告引用，也没有把单次探测写成长期稳定、把 loopback 仿真说成真实压测；但 **03 §3.1 的"数字保留"整列（8/8）在其自称的出处里找不到**、**03 的"内容层 n=22/18"把已被自己排除的 2 篇算进准确率分母**、**02 §8 的请求总数/下载量与工具自身记账不符（robots 探测未计入、44.7 MB vs 日志 53.3 MB）**、**02 §7 的详情样本分母 49 实为 58 次取样**，这四处会实质影响对外可引用性。

---

## §2 逐项复核表

约定：期望值＝文档所述；实测值＝审计脚本从工件重算。✓＝一致；✗＝不一致（见 §3）。

### 2.1 02 · 采集基准（`records/bench_run{1,2,3}.jsonl|_summary.json|.csv`）

| 断言 | 文档位置 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| 记录数 | 02 §2 | 141 | 141 | ✓ |
| L1 官方入口可达 | 02 §3 | 133 / 94.33% | 133 / 94.33% | ✓ |
| L2 端点可达 | 02 §3 | 105 / 74.47% | 105 / 74.47% | ✓ |
| L3 样本获取 | 02 §3 | 96 / 68.09% | 96 / 68.09% | ✓ |
| L4 样本可解析 | 02 §1.1/§3 | 75 / 53.19% | 75 / 53.19% | ✓ |
| L5 长期稳定 | 02 §1.6/§12.1 | 全 null | 141/141 null | ✓ |
| 国家分布 | 02 §2 | US69 CN28 UK16 CH8 DE5 FR4 BE2 HK2 + 7×1 | 完全一致（合计 141） | ✓ |
| 语言分布 | 02 §2 | en113 zh30 de2 fr1 | en113 zh30 de2 fr1（146 标签） | ✓ |
| 领域分布 | 02 §2 | 29/19/18/17/14/12/10/8/8/6 | 完全一致 | ✓ |
| 设计接入方式 | 02 §2 | json_api47 rss41 html_list34 atom4 js_render4 manual_only3 calendar2 email2 pdf_doc2 sitemap1 xml_api1 | 完全一致 | ✓ |
| 按接入方式 L4 | 02 §4 | rss30/41=73.17%、atom3/4=75%、json_api18/47=38.30%、html_list17/34=50%、js_render2/4=50%、pdf_doc1/2=50%、calendar0/2、email0/2、xml_api1/1、sitemap1/1、manual_only2/3 | 11 行逐格一致 | ✓（ratio 列 manual_only 写"—"，工件为 66.67%，见 m6） |
| 按领域 L3/L4 | 02 §5 | 10 行（AI12/17、政府13/19、能源9/14、科研17/29、工程4/8、招聘4/8、宏观7/18、医疗4/12、社会2/6、披露3/10） | 逐格一致 | ✓ |
| capability_class | 02 §3 | direct71 / adapter_needed25 / limited37 / manual_only8 | 71/25/37/8 | ✓ |
| 失败阶段分布 | 02 §6.1 | parse25 / 403×14 / discovery9 / 404×8 / policy4 / 412×4 / (500,406,401,999,TLS)=6 | parse25、http403=14、discovery9、http404=8、policy4、http412=4、500=2+406=1+401=1+999=1+TLS=1 | ✓（合计 70 事件 vs 未通过 66 源，见 m6） |
| 403 名单（14 个） | 02 §6.4 | 14 个具体 id | 与记录逐一相同 | ✓ |
| 412（4 个） | 02 §6.3 | 卫健委/药监局/海关/信通院 | nhc_html/nmpa_html/customs_cn_html/caict_html | ✓ |
| robots 禁止（4 个） | 02 §6.5 | pbc/mofcom/usajobs/hn_topstories | 一致（另有 who_gho_api=`unavailable`，TLS） | ✓ |
| policy_blocked | 汇总字段 | 4 | 4 | ✓ |
| 详情取样源数 | 02 §7、11 A4 | 49 | **58 条 detail 记录（其中 49 条有 text_chars，9 条取回失败）** | ✗ S4 |
| 详情 ≥300 字符 | 02 §7 | 46/49=93.9% | 46/49（按 58 次取样为 46/58=79.3%） | ✗ S4 |
| 详情 ≥1000 字符 | 02 §7 | 42/49 | 42 | ✓ |
| 正文中位数 | 02 §7 | 3,366 | 3,366 | ✓ |
| 取得发布时间 | 02 §7 | 39/49=79.6% | 39/49（按 58 次取样 67.2%） | ✗ S4 |
| 请求总数 | 02 §8 | 238（141 端点+49 详情+robots） | 日志 `requests=238`，但成分＝137 端点记录+25 跳+58 详情+13 跳=233；robots 走 `get_text_probe()`，**不计入 stats**（141 次未计入） | ✗ S3 |
| 墙钟耗时 | 02 §8 | 333.9 s | 日志 333.9 s | ✓ |
| 单请求中位/P90/最大 | 02 §8 | 514 / 2,078 / 21,686 ms | 514 / 2,041（分位法差异）/ 21,686 | ✓（P90 见 §3 m10 备注） |
| 响应体中位数 | 02 §8 | 15.4 KB | 15,393.5 B（非零 134 条） | ✓ |
| 响应体最大 | 02 §8 | 16 MiB（Greenhouse） | 16,777,216 B（greenhouse_anthropic，truncated） | ✓ |
| 总下载量 | 02 §8 | 44.7 MB | 端点侧合计 44,711,498 B，但**同一轮日志 `bytes=53,311,736`（53.3 MB）** | ✗ S3 |
| 重定向源数 | 02 §8 | 18 | 18（最大 4 跳） | ✓ |
| 重试次数 | 02 §8 | 9 | 9（5 个源、9 次额外 attempt；其余 attempts>1 来自 25 次重定向跳） | ✓ |
| 声明≠实测格式 | 02 §1.5 | 9 个 | **7 个**（json_api→html 5、rss→html 2） | ✗ M1 |
| run1/run2/run3 L4 | 02 §9 | 72/51.06%、76/53.90%、75/53.19% | 72、76、75 | ✓ |
| run2→run3 变化解释 | 02 §9 | "把 1 个自引用源从通过改为不通过" | 2 降（jiqizhixin_rss、nasa_apod_api）+ 1 升（govuk_sitemap） | ✗ M3 |
| "JSON API 的 25 个 parse 失败" | 02 §6.2 | 25 | parse 失败 25 条，其中 **json_api 仅 20 条**，另 5 条为 rss/html/js | ✗ M2 |
| §10.1 direct 清单 | 02 §10.1 | 71 个（节选 65） | 列出的 65 个全部 `direct` | ✓ |
| §10.2 adapter_needed 清单 | 02 §10.2 | 25 个 | 列出 25 个，其中 `imf_datamapper_api` 实为 `limited`(45) | ✗ M5 |
| §10.3 只能人工 8 个 | 02 §10.3 | pbc,mofcom,usajobs,hn,linkedin,cnki,wind,who/nasa | 工件 `manual_only`＝pbc,mofcom,usajobs,hn,linkedin,who_gho,nasa_apod,**cninfo_disclosure**；cnki/wind 实为 `direct`(100) | ✗ M4 |
| 测试日=周日（UTC） | 02 §12.3、11 A3 | 周日 | 2026-11-29 = Sunday | ✓ |
| 头部"测试时间 09:12–09:18" | 02 头部 | 09:12–09:18 | 记录 `tested_at` 09:20:18–09:24:44 | ✗ m9 |

### 2.2 03 · 提取对比（`stage_d_*`、`corpus/manifest.json`）

| 断言 | 文档位置 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| 语料 35 篇（31 HTML+4 PDF） | 03 §0.1/§2 | 35（31+4） | manifest `docs_with_bytes=35`；formats html31/pdf4 | ✓ |
| 语料体积 | 03 §0.1/§2 | 12.73 MB | 13,349,911 B = **12.73 MiB = 13.35 MB** | ✗ m2（单位） |
| 语言 | 03 §2 | en17/zh11/ja3/fr3/de1 | 完全一致 | ✓ |
| 分层篇数 | 03 §1.3/§2 | 2/1/3/3/2/4/4/3/13 | 完全一致 | ✓ |
| gold 置信 | 03 §1.3 | high9/medium11/low15 | 9/11/15 | ✓ |
| 排除准确率分母 | 03 §1.3 | 15（含 2 篇 JS 门户 + 13 篇 S9） | `excluded_ids` 15 条，id 完全一致 | ✓ |
| 抓取账目 | 03 §1.2 | 39 正文请求 / 35 落盘 / 21 robots / 20 主机 / 合计 60 | 39/35/21/20/60 | ✓（注记"已用满 40 次"见 m9 备注） |
| 171 行 = 文档×适配器 | 03 附 | 171 | 171 | ✓ |
| S1–S8 行数标签 | 03 §0.2、§3.1 | "内容层 n=22，准确率分母内" | 实际每适配器 n=18（含 2 篇被排除文档）/production 22（含 2 篇排除+4 PDF）；按 §1.3 口径应为 16（HTML）/20（全） | ✗ S2 |
| trafilatura 可用率/完整度/精确度 | 03 §3.1 | 0.944 / 0.775 / 0.843 | 0.9444 / 0.7751 / 0.8428（n=18 含 2 篇排除；n=16 为 1.000/0.8627/0.8232） | ✓数值 / ✗分母 S2 |
| bs4 | 03 §3.1 | 0.833 / 0.683 / 0.816 | 0.8333 / 0.6826 / 0.8163 | ✓ |
| production_layered | 03 §3.1 | 0.682 / 0.485 / 0.966 | 0.6818 / 0.4854 / 0.9662（n=22） | ✓ |
| readability | 03 §3.1 | 0.667 / 0.583 / 1.000 | 0.6667 / 0.5832 / 1.0000 | ✓ |
| selector_oracle | 03 §3.1 | 1.000 / 1.000 / 0.988 | 1.000 / 1.000 / 0.9875 | ✓ |
| playwright_render | 03 §3.1 | 1.000 / 0.338 / 1.000 | 1.000 / 0.3375 / 1.000 | ✓ |
| pdf_pymupdf8 / full | 03 §3.1 | 1.000、0.539 / 1.000、0.990 | 1.000/0.5388、1.000/0.9899 | ✓ |
| 数字保留（整列） | 03 §3.1 | selector1.000 trafilatura0.985 bs4 1.000 production0.949 readability0.921 playwright0.356 pdf8 0.999 pdf-full 1.000 | `numeric_recovery_mean`＝1.0000 / **0.6583** / **0.6290** / **0.4183** / **0.6036** / **0.2792** / **0.4794** / **0.9884** | ✗ S1（8/8 不符） |
| 中位耗时（列） | 03 §3.1 | selector17 traf37 bs4 18 prod46 read21 playwright133 pdf8 6.4s full12.7s | summary(内容层)：15/40/14/35/19/135/6507ms/14063ms；runtime(全量)：13/47/16/59/20/135/6507/14063 | ✗ M6 |
| 全量 35 篇表 | 03 §3.2 | 0.742/1.000/0.991；0.774/0.640/0.833；0.710/0.633/0.892；0.629/0.388/0.979；0.419/0.429/1.000 | 逐格一致 | ✓ |
| "usable 但完整度<0.15" | 03 §3.2 | traf 3/18、prod 2/22、pdf8 1/4 | 3/18（cninfo 0.149、apple 0.084/0.093）、2/22、1/4 | ✓（govinfo 完整度 0.86%，文档写 1.4%，见 m3） |
| 分层矩阵（9 层×5 适配器） | 03 §4 | 45 个"可用率/完整度"格 | 45 格逐格一致（含 S1 bs4 精确度 0.361、S4 traf 0.526、S5 bs4 0.319） | ✓ |
| S7 渲染表 | 03 §5 | 0→6896/6266/5123，cninfo 1825→4668；47.1/47.1/8.1/5.1 s；RSS 3759/4932/4506/4013 MB | 6896/6266/5123/4668；47.09/47.09/8.12/5.12 s；3758.8/4931.6/4505.9/4012.6 MB | ✓ |
| 渲染后 0.082→0.338、数字 0.021→0.356 | 03 §5 | 0.082 / 0.338 / 0.021 / 0.356 | 0.082 / 0.3375 / 0.020 / 0.2792（playwright 行） | 部分✓（0.356 与 §3.1 同列问题，见 S1） |
| 失败分类计数 | 03 §6 | 7 适配器×7 类 | 逐格一致（traf 8/9/7/3/2/2/0；bs4 10/6/6/5/3/1/0；read 12/1/0/12/4/2/0；prod 11/9/2/3/0/2/8 …） | ✓ |
| S9 误报 | 03 §0.3/§4 | traf/bs4/prod 各 7/13、selector 5/13、read 1/13 | 7/13、7/13、7/13、5/13、1/13 | ✓ |
| 修复后复测 | 03 §11.2 | 可用 0.9444→0.8333、完整 0.7751→0.6888、精确 0.8428→0.9292、YAML 17→0、长度 4952.1→4094.2、YAML 块 857.8 | 逐格一致 | ✓ |
| NHK/Apple 案例 | 03 §11.2 | 1414（YAML 545）/869/0.697；589/610→218 | 1414/545/869/0.6969；589/610→218 | ✓ |
| 引文 3 出处 | 03 §6 | 出自 `stage_d_failure_quotes.json` | 该文件 8 条**不含** NHK readability 条目（数字可在 `stage_d_extraction_results.jsonl` 复核：103 字 / 0.0826） | ✗ m4 |
| "29/31 篇 HTML 有 YAML 头" | 03 §0.6/§6 | 29/31 | 唯一记录该事实的工件 `stage_d_trafilatura_fix.json` 只覆盖 18 篇（17 篇有头）；无工件支持 29/31 | ✗ m5 |
| 55.56% 口径 | 03 §8、00 §2.2、11 B6 | `scripts/v05_search_bench.py:186-218` 的 `fetch_probe`，18 条、`chars>=200`、`providers.fetch_page()`（trafilatura + jina 兜底） | 代码核对：`for it in all_items[:18]`，取每查询首个 ACCEPT/is_primary URL，`text_ok = chars>=200`，`valid_body_rate = text_ok/attempted`；`evidence/v0.5/search_benchmark_36q_after.json` → attempted18 / ok11 / text_ge_200 **10** / 0.5556；`fetch_page` 确有 jina 兜底 | ✓（分子分母与出处均正确） |

### 2.3 05 · 调度与容量（`experiments/stage_f/out/*`）

| 断言 | 文档位置 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| 200 源 P0 | 05 §0/§2.1 | 730 req/d、125.8 MB、util 0.19%、peak4、均值189.2、p95 361.4、饥饿0、漏采11.2%、迟到0.35%、$0.04 | 729.5 / 125.78 / 0.19 / 4 / 189.17 / 361.35 / 0 / 0.1121 / 0.0035 / 0.04 | ✓ |
| 200 源 P1 | 05 §0/§2.1 | 2,491、317.7、0.33%、peak10、61.2、115.5、2.6%、0.12%、$0.12 | 2491 / 317.73 / 0.33 / 10 / 61.21 / 115.52 / 0.0257 / 0.0012 / 0.12 | ✓ |
| 200 源 P2 | 05 §0/§2.1 | 5,449、586.7、0.34%、peak16、20.3、52.8、0.58%、$0.27 | 5448.5 / 586.69 / 0.34 / 16 / 20.27 / 52.76 / 0.0058 / 0.27 | ✓ |
| 50/100/500 全表 | 05 §2.1 | 其余 9 行 | 逐格一致（含 500 P2 12,408/1324.0/86.2/2.1%） | ✓ |
| P0@60min 敏感性 | 05 §2.2 | 786/65.0/0/3.3%；1716/62.3/3.1%；3378/62.7/0.9%；3456/458.5/**273 of 500**/35.7% | 786/64.96/0/0.0333；1716/62.27/0.0309；3378.5/62.68/0.0093；3456/458.49/273(54.6%)/0.3574 | ✓ |
| 失败检测/永久停用/恢复 | 05 §2.3 | 200：5/47/47/115.5/265.0/0；3/51/0/567.0/13.0/55.5；2/55/0/1122.5/1.1/150.0；500：5/141/141/349.0/275.0/0 … | 24 格逐格一致 | ✓ |
| 304 占比 | 05 §4.3 | 200：23.9/26.8/34.6；500：20.9/23.0/32.0 | 0.2385/0.2676/0.3463；0.2086/0.2296/0.3196 | ✓ |
| ETag 覆盖 | 05 §4.1 | 40/102=39.2%、37/102=36.3%、任一 51.0% | 40 / 0.3922、37 / 0.3627、0.5098 | ✓ |
| 本地 304 节省 | 05 §4.2 | 50：0.69s/72.7、0.98s/50.8、1,730,892→0、42.3MB；200：1.25/160.0、1.81/110.4、6,947,699、55.1；500：3.69/135.6、3.61/138.5、17,655,044、80.6 | 逐格一致 | ✓ |
| 退避实测 | 05 §5.1 | 2.06/3.38、1.99/3.38、1.97/3.69；attempts 3/3/3 | 完全一致（503×5 三次全失败） | ✓ |
| per-host 间隔线性增长 | 05 §0.1/§7.1 | 1.625→3.407→4.734→6.453，3.97×；72.7→1.5 req/s | 一致（contended pass1 16.66s/1.5rps、pass2 234.95s） | ✓ |
| 漂移检测 | 05 §6.2 | 8/8、延迟 0/0/0/1/1/1/1/2 tick、均值 0.75、误报 0/40 | 完全一致 | ✓ |
| 节奏证据 | 05 §1.3/§3 | feed 25 源 72h/条、gov 2 源 15.3h、api 1 源 125s、其余 0 | 25/259200s(72h)、2/55105.9s(15.31h)、1/125.25s、html_list/calendar/pdf=0 | ✓ |
| run1 输入普查 | 05 §1.1 | 141/136/102、硬失败33、限流2、延迟 p50 453/p95 2750/max 6969、体积 p50 33KB/p95 1.49MB、ETag 40/37、跳转 17、items 29 | 逐项一致 | ✓ |
| 状态分布 | 05 §1.1 | 200×101,403×14,404×11,412×4,401×1,406×1,429×1,500×1,999×1,None×5 | 同上**再加 202×1**（文档列表合计 140） | ✗ M7 |
| 注册表 kind 分布 | 05 §1.1 | rss 42 / html_list 33 | `candidates_v06.json`：**rss 41 / html_list 34**（42/33 是 run1 记录值） | ✗ M7 |
| 生产配置映射 | 05 §9、10 §4 | 14 项默认值 | `backend/app/config.py:76-90` 逐项一致（40/5/50/4/2.0/3/15/5000/5/5-720/60） | ✓ |
| "v0.6 取 P1 为默认" | 05 §0 | P1 | 生产实际：tick 5min、并发 4、熔断 5、backoff 5/720（＝P0 侧参数；P1 仿真为 60s tick、并发 8、熔断 3） | ✗ M8 |
| 仿真/实测分离 | 05 §7 | 明确分离并列出 9 条未证明项 | 声明清晰；本次审计未发现"仿真当实测"表述 | ✓ |

### 2.4 04 / 10 · 身份与交接

| 断言 | 文档位置 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| 入口 141 | 04 §11 | 141 | 141 | ✓ |
| publisher 122 / org 109 / group 127 | 04 §11 | 122 / 109 / 127 | 07 JSON 去重：122 / 109 / 127 | ✓ |
| primary 115 / index 20 / republisher 3 / manual 3 | 04 §2 | 115/20/3/3 | 115/20/3/3（合计 141） | ✓ |
| 仅 primary 机构 89 | 04 §11 | 89 | 89 | ✓ |
| 非 primary 入口 26 | 04 §11 | 26 | 20+3+3=26 | ✓ |
| 膨胀比 1.58 | 04 §11 | 141/89≈1.58 | 1.5843 | ✓ |
| R1 同域多入口 | 04 §5 | arxiv 4、sec.gov 4、gov.uk 3 | arxiv_cs_ai/cs_lg/api/pdf=4；sec 4；govuk_*=3 | ✓ |
| R4 重复登记 | 04 §5 | 0 | `url_key` 重复 0 | ✓ |
| 状态机白名单 | 04 §7 | 8 状态 + 迁移表 | `registry.STATUS_TRANSITIONS` 一致（另含 `likely_dead`，文档状态表未定义该状态） | ✓ / m6 |
| 质量权重 | 04 §8 | 0.25/0.20/0.15/0.20/0.10/0.10 | 完全一致 | ✓ |
| active=0 | 04 §7、11 E1 | 0 | 07 状态：verified75/degraded41/probed13/dead8/suspended4（无 active） | ✓ |
| 生产已实现 | 10 §1 | registry/{models,identity,probe_service,fetch,adapters,health,import,review}、scheduler/registry_runner | 文件全部存在 | ✓ |
| 迁移 0011/0012/0013 | 10 §2.1/§7 | 存在 | `backend/migrations/versions/0013_v06_drift_events.py` 存在 | ✓（§7#1 仍写"待做"，见 m8） |
| 测试 | 10 §1/§8 | backend 292 passed；research 50 passed | **292 passed**（18.07s）、**50 passed**（4.68s） | ✓ |
| 登记表已导入 | 10 §1 | 141 源 | 运行时库 `registry_sources` 已存在；07/08 共 141 源 + 7 excluded | ✓ |
| 浏览器验收 | 10 §1 | 5 页面 PASS | `ui_acceptance.json` 5/5 passed，`all_passed=true` | ✓ |
| 截图索引 | — | `docs/v0.6/ui_screenshots/INDEX.md` + 图片 | INDEX.md 1,433 B；7 张 PNG 54 KB–246 KB | ✓ |

### 2.5 07 / 08 · 登记表

| 断言 | 期望值 | 实测值 | 结论 |
|---|---|---|---|
| rows | 141 | 141 | ✓ |
| excluded | 7（4 robots + 3 ToS） | 7（robots_disallow 4、tos_prohibits 3） | ✓ |
| role 分布 | primary115/index20/republisher3/manual3 | 一致 | ✓ |
| status 分布 | （文档未系统列表） | verified75/degraded41/probed13/dead8/suspended4 | ✓ 与 L4=75 自洽 |
| tier 分布 | （文档未列表） | A51/B27/C27/D32/E4 | — |
| probe 块 ↔ bench_run3 | 10 随机源逐字段（status/http_status/sample_parsed/text_chars/date_available/failure_stage） | **10/10 全部一致**；全量 141 源比对 **0 处不符** | ✓ |
| 生成来源标注 | `generator: bench_run1.jsonl`、`verified_by: benchmark run1` | 数据与 run3 完全一致（与 run1 有 19 处不符） | ✗ M10 |

### 2.6 00 / 01

| 断言 | 文档位置 | 期望值 | 实测值 | 结论 |
|---|---|---|---|---|
| subscription 75 / 启用 71 | 00 §2.3 | 75 / 71 | 75 / 71 | ✓ |
| collector 组成 | 00 §2.3 | rss 64 / html 6 / api 5 | **rss 60** / html 6 / api 5 | ✗ M9 |
| endpoint 2,985（NOT_VERIFIED 2,908） | 00 §2.3 | 2,985 / 2,908 | 2,985 / 2,908 | ✓ |
| articles 2,571（published_at NULL 361＝14.0%） | 00 §2.3 | 2,571 / 361 | 2,571 / 361（14.04%） | ✓ |
| extraction ok/partial/failed＝56.28% | 00 §2.3 | 1447/777/347 | 1447/777/347；1447/2571=56.28% | ✓ |
| collection_state / published_* / language | 00 §2.3 | 见文档 | 逐项一致 | ✓ |
| 42 文件行数合计 18,801 | 00 §2.1 | 18,801 | 现值合计 **19,265**；42 个文件中 **28 个**与文档值不符（如 `internal/schema.py` 173→231、`scheduler/runner.py` 405→457、`research/pipeline.py` 1444→1485） | ✗ M9（v0.6 加代码后未重测） |
| MAX_BODY_BYTES | 01 §4.1 | 8 MiB | **16 MiB**（`fetch.py:29`，冻结副本同样 16 MiB）；03 §1.1 亦写 8 MiB | ✗ m7 |
| 超时 (10,30) | 01 §4.1 | 10s/30s | `DEFAULT_TIMEOUT=(10,30)` | ✓ |
| 18 条保留网段 | 01 §4.1 | 18 | 18 | ✓ |
| 55.56% 复算 | 00 §2.2 | 10/18 | 10/18（见 §2.2 末行） | ✓ |

---

## §3 发现的错误

### 严重（影响对外可引用性，必须修）

**S1｜03 §3.1 表格"数字保留"整列与它自己指定的出处不符（8/8）**
- 位置：`03_EXTRACTION_COMPARISON.md` §3.1 表（第 176–186 行），脚注"数字出处：`records/stage_d_summary.json` 的 `overview_content_strata_S1_S8`"。
- 文档值 vs 工件 `numeric_recovery_mean`：selector 1.000 vs 1.000（唯一相符）；trafilatura **0.985 vs 0.6583**；bs4 **1.000 vs 0.6290**；production **0.949 vs 0.4183**；readability **0.921 vs 0.6036**；playwright **0.356 vs 0.2792**；pdf8 **0.999 vs 0.4794**；pdf-full **1.000 vs 0.9884**。
- 附加事实：`stage_d_summary.json` 与 03 文档同属一个提交（`a172136`），仓库内不存在能产出这些数值的另一版本工件，因此**这 8 个数在当前仓库中无法溯源**（不构成伪造证据，但属于不可复算的和数）。
- 修复建议：整列改为 `numeric_recovery_mean` 实测值，并在表头写明"数字保留＝numeric_recovery（min(1, 抽取数字 token/gold 数字 token)）"；同时删除 §3.2 下方对"数字保留"的隐含引用（§5 的 0.021→0.356 需同步改为 0.020→0.279）。

**S2｜03 的"内容层 n=22/18＝准确率分母内"与 §1.3 的 15 篇排除规则冲突，头部结论基于含被排除文档的集合**
- 位置：`03` 第 34 行（§0 第 2 条 "S1–S8，n=22"）、第 174 行（§3.1 标题 "n=22，准确率分母内的文档"）、第 471 行（§11.2 "n=18"）。
- 实测：`overview_content_strata_S1_S8` 的 n=18（HTML 适配器）＝16 篇分母内 + **2 篇 §1.3 明确排除的 `s2-cninfo-home`、`s7-eu-data-portal`**；production 的 n=22 亦含这 2 篇 + 4 篇 PDF。按 §1.3 口径（15 篇排除 → 分母 20，其中 HTML 16），trafilatura 应为 **可用率 1.000 / 完整度 0.8627 / 精确度 0.8232**，而非 0.944/0.775/0.843。
- 影响：§0 第 2 条、§3.1、§8 末段、§11.3 的"trafilatura 0.944 高于生产 0.682"这一核心对照的量纲不一致（前者含 2 篇 JS 空壳、后者 22 篇含 PDF）。
- 修复建议：把 n 标签改成真实集合（"16 篇分母内 HTML / 20 篇分母内全部 / 18 篇含 2 篇排除样本"），或按 §1.3 规则重算并同时给出两套数值；`03` §8 与 `09` §1/§2 的引用同步更新。

**S3｜02 §8 "请求总数 238（141 端点 + 49 详情 + robots）"与"总下载量 44.7 MB"与本轮工具自身记账不符**
- 位置：`02_COLLECTION_BENCHMARK.md` §8 表（第 159、166 行）。
- 实测：`bench_run3.log` 末行 `requests=238 retries=9 bytes=53311736`。逐项拆解：端点记录 137 次 GET + 25 次重定向跳 = 162；详情 58 次 GET + 13 次跳 = 71；合计 233（与 238 差 5，另有不计入的 HEAD/其它路径）；**robots.txt 探测走 `fetch.py:get_text_probe()`，既不累加 `stats["requests"]` 也不累加 `stats["bytes"]`，141 个源的 robots 请求完全没进这两个数字**。
- 因此："141 端点 + 49 详情 + robots"这个括号分解是错的（既漏了重定向跳，也把未计入的 robots 算进去了）；"总下载量 44.7 MB"是 `summarize()` 的端点侧合计（44,711,498 B），与同一轮日志的 53.3 MB 相差 8.6 MB（详情页流量）。
- 修复建议：改为"工具记账口径：端点 GET 162 次 + 详情 GET 71 次 = 233 次（另 robots.txt 141 次未计入 `http.stats`）；端点侧响应体合计 44.7 MB，含详情页共 53.3 MB"，或在 `report.summarize` 里补 `requests_total`/`bytes_total` 字段后重述。

**S4｜02 §7 与 11 §A4 的详情样本分母 49 实为 58 次取样，93.9% / 79.6% 被高估**
- 位置：`02` §7（第 145–149 行）、§12.2（第 245 行）、`11` A4（第 16 行）。
- 实测：141 条记录中 **58 条发起了详情取样**（58 个不同 URL），其中 50 次 HTTP ok、**49 条拿到正文**；9 条无正文的原因是 7×403（Science/PNAS/Cell/NEJM/Lancet/IPCC）、1×404（US Census key 页）、1×`SSRF_BLOCKED`（`eia_press_rss` 的详情目标被解析成相对路径 `/pressroom/releases/press594.php`，属工具缺陷）、1×202（NHS）。
- 正确比率：正文≥300 = 46/58 = **79.3%**（不是 93.9%）；取得日期 = 39/58 = **67.2%**（不是 79.6%）。文档把"取样尝试"与"取样成功"混为一谈。
- 修复建议：分母改 58 并在表中拆成两列（尝试 58 / 取回 49 / ≥300 46 / 有日期 39）；同时把 `eia_press_rss` 的相对 URL 缺陷登记进 `11_D`（目前未登记）。

### 中等

**M1｜02 §1.5 "声明接入方式与实测格式不符的有 9 个" → 实为 7 个**
- 位置：`02` §1.5 第 16 行。实测：`rss→html` 2（jiqizhixin_rss、federalregister_rss）+ `json_api→html` 5（dblp、paperswithcode、openreview、us_census、copernicus_cds）。修：改 9→7，或说明统计口径（若把 `xml_api→atom`、`sitemap→xml_other`、`js_render→html` 计入则应为 10，仍不是 9）。

**M2｜02 §6.2 "JSON API 的 25 个 parse 失败" → json_api 仅 20 个**
- 位置：`02` §6.2 标题与第 107、115 行；外溢到 `09` §2（第 25 行 "映射后 20/25"）与 `10` §7#4（"25 个 JSON 源"）。实测：parse 阶段失败 25 条，构成 json_api 20、rss 2、html_list 2、js_render 1。修：写成"parse 失败 25 条，其中 20 条为 JSON API（另 5 条为 RSS/HTML/JS）"。

**M3｜02 §9 对 run2→run3 变化的解释错误**
- 位置：`02` §9 第 182 行 "下降来自把 1 个自引用源从通过改为不通过"。实测逐源 diff：**2 个源由通过变不通过**（`jiqizhixin_rss`、`nasa_apod_api`）、**1 个源由不通过变通过**（`govuk_sitemap`，sitemapindex 计入可解析）。净 −1 成立，机制描述不成立。修：如实写 2 降 1 升并点名。

**M4｜02 §10.3 "只能人工（8 个）"名单与 `capability_class=manual_only` 集合不符**
- 位置：`02` §10.3 表。实测集合：pbc_html、mofcom_html、usajobs_api、hn_topstories_api、linkedin_jobs_manual、**cninfo_disclosure**、who_gho_api、nasa_apod_api。文档把 `cnki_manual`、`wind_manual` 列为"只能人工"，但二者的 `capability_class` 是 **direct（100 分，本轮解析成功）**，且漏掉 `cninfo_disclosure`。修：名单按工件改写；若坚持"合同层面只能人工"，则需与 §3 的能力分表脱钩并标注这是人工判定。

**M5｜02 §10.2 把 `imf_datamapper_api` 列为 `adapter_needed`，工件为 `limited`(45)**
- 位置：`02` §10.2 第 204 行。修：移出该清单或注明"能力分 45，归 limited，但需字段映射"。

**M6｜03 §3.1 "中位耗时"列与两个候选出处都不一致；§4 "485.7 秒"亦不符**
- 实测：summary 内容层 median_ms＝15/40/14/35/19/135/6507/14063；runtime 全量 per_adapter＝13/47/16/59/20/135/6507/14063。文档值 17/37/18/46/21/133/6.4s/12.7s 与两者均不同（pdf-full 12.7s vs 14.06s 差异最大）。§4 "269 页公法单篇耗时 485.7 秒（`stage_d_runtime.json:p90_ms`）"实测 p90＝484,046 ms＝**484.0 s**。修：统一取 `runtime.json:per_adapter.median_ms`（并注明 n=31/35），p90 改 484.0 s。

**M7｜05 §1.1 两处与 `candidates_v06.json` / run1 记录不符**
- 位置：`05` 第 93 行（状态分布）与第 102 行（kind 分布）。状态分布漏了 `202×1`（文档列表合计 140，实际 141）；kind 分布写 rss 42 / html_list 33，实为 **41 / 34**（42/33 是 run1 记录里的值，`stage_f_inputs_digest.json` 的原样输出；05 把它标成"候选注册表"）。修：状态分布补 202×1；kind 分布改为 41/34，或注明"取自 run1 记录快照"。

**M8｜05 §0 "v0.6 生产实现取 P1 为默认"与 §9/10 §4 的实际默认值矛盾**
- 实测默认：`registry_tick_minutes=5`、`registry_concurrency=4`、`registry_breaker_threshold=5`（＝P0 侧参数）；P1 仿真定义是 60 s tick、并发 8、熔断 3。真正取到 P1 的只有"EDF 排序 + 退避 + 熔断非永久停用 + 40/tick"。修：改为"v0.6 采用 P1 的调度语义（EDF/退避/限时熔断），但沿用 P0 的 5 分钟 tick 与并发 4；容量数字需按 5 min tick 重算后再引用"。

**M9｜00 的两类基线失真：collector 组成与逐文件行数**
- `00` §2.3 "collector：rss 64、html 6、api 5" → 只读实测 **rss 60**/html 6/api 5（合计 71 一致，rss 差 4）。
- `00` §2.1 "42 个文件 18,801 行" → 现值合计 **19,265 行**，28/42 个文件已与文档值不同（v0.6 在 `config.py`、`scheduler/runner.py`、`internal/schema.py` 等文件里加了代码）。修：重跑一次 `Get-Content .Count` 并标注"行数以审计时点为准；v0.6 改动后 +464 行"。这是**可复现性衰减**，不是伪造。

**M10｜07/08 的 provenance 标注错误（写 run1，数据实为 run3）**
- 位置：`07` 顶层 `generator: "se_v06.registry_build from records/bench_run1.jsonl"`、每条 `verification.verified_by: "se_v06.cli benchmark run1 (single-shot)"`、`evidence_refs: bench_run1.jsonl`；`04` §11 又写"基于 `records/bench_run2.jsonl`"。
- 实测：07 的 141 条 `probe` 与 **run3 完全一致（0/141 不符）**，与 run1 有 19 处不符。也就是说三处引用了三个不同轮次。修：统一为 run3（或注明"身份字段来自 registry_build，探测字段来自 run3"），并让 `registry_build.py` 记录的输入路径与实际读取一致。

### 轻微

- **m1**｜`05` §3 与 `09` §5 的轮询建议互相矛盾：政府政策 1 h（05）vs 4 h（09）；招聘板 2 h（05，未证实）vs 12 h（09）；公告类 feed 2 h（05）vs 6 h（09）。两份都是"建议"，读者无法判断以哪份为准。修：09 §5 直接引用 05 §3 的表，不另立一套。
- **m2**｜`03` §0.1/§2 "12.73 MB" 实为 12.73 MiB（13,349,911 B＝13.35 MB）。修：改单位或改数值。
- **m3**｜`03` §3.2 "govinfo 269 页公法只读前 8 页（完整度 1.4%）" → 实测 `completeness=0.0086`（0.86%）。修：改 0.9%。
- **m4**｜`03` §6 引文 3（readability@NHK 版权行）标注"出自 `records/stage_d_failure_quotes.json`"，但该文件 8 条中没有这一条（数字可在 `stage_d_extraction_results.jsonl` 复核：103 字/0.0826）。修：补 1 条到 quotes 工件，或改标注为"出自 extraction_results"。
- **m5**｜`03` §0.6/§6 "29/31 篇 HTML 都有 YAML 头"无工件支持（唯一记录该事实的 `stage_d_trafilatura_fix.json` 只覆盖 18 篇、17 篇有头）。修：要么补跑一次 31 篇统计并落盘，要么改为"内容层 17/18（§11.1）"。
- **m6**｜两处口径未说明：`02` §6.1 失败阶段合计 70 事件 > 未通过 66 源（4 条属"已通过但详情失败"的记录：paperswithcode/openreview/federalregister_rss/copernicus_cds）；`02` §4 manual_only 解析率写"—"，工件为 66.67%(2/3)；`04` §7 状态表未定义 `likely_dead`，但迁移白名单里用到它。
- **m7**｜`01` §4.1 "MAX_BODY_BYTES = 8 MiB" 实为 **16 MiB**（`src/se_v06/fetch.py:29`，且 Stage D 冻结副本也是 16 MiB，`03` §1.1 重复了 8 MiB）；`01` §7.2 正文称"八级瀑布"，表格只列 6 级 + feed 1 行。
- **m8**｜`10` §2.1 表：`status_history` 实际表名 `source_status_history`；"12 张表"里列了 `source_drift_events`，但 `registry/models.py` 的 12 个 `__tablename__` 不含它（由迁移 0013 建表）；§7#1 仍写"把 source_drift_events 并入 models + 迁移 0013"为待办，与 0013 已存在矛盾（工作区有一行未提交修改只修了 §2.1，未修 §7）。
- **m9**｜`02` 头部"测试时间 2026-11-29（UTC 09:12–09:18）"与记录 `tested_at` 09:20:18–09:24:44 不符；`03` §1.2 注记"本实验 document_requests 已用满 40 次"而字段值是 39。
- **m10**｜`02` §8 单请求 P90 写 2,078 ms：`summarize()` 的 P90 为 2078，但按线性插值重算 137 条 `elapsed_ms` 得 2,041 ms。差异来自分位法，建议在 01 §9 指标定义里写明分位算法。

---

## §4 文档内部矛盾

1. **03 §0/§3.1 vs §1.3/§9.1**：§0 与 §3.1 用"内容层 n=22/18、准确率分母内"，§1.3 与 §9.1 明确"15 篇排除出准确率分母"（→20 篇分母），两套口径不可能同时成立（见 S2）。
2. **03 §0 修订说明 vs §3/§4 表**：顶部横幅要求"读数时必须以 §11 为准"，但 §3.1/§4/§7（推荐矩阵）仍以缺陷版 trafilatura 数字（0.944/0.775）为结论基础；§11.3 的结论（"与 bs4 基本持平"）与 §4"trafilatura 明显最优"、§7"中文政府首选 trafilatura（1.000/1.000 vs bs4 精度 0.361）"并存，未逐条回改。
3. **03 §6 引文 1 说"29/31 篇 HTML 都有 YAML 头"，§11.1 说"17/18"**：两个分母都在讲同一批 HTML 文档，读者无法判断整语料真实患病率（且 29/31 无工件）。
4. **05 §0 "取 P1 为默认" vs §9 参数表**：§9 自己列出的默认值（tick 5、并发 4、熔断 5）正是 P0 的参数（见 M8）。
5. **05 §3 建议轮询 vs 09 §5 建议轮询**：政府政策 1h/4h、招聘板 2h/12h 直接冲突（见 m1）。
6. **02 §4 表 manual_only"L4 通过 2 / 解析率 —" vs `bench_run3_summary.json` 的 66.67%**：文档刻意回避了一个正数比率。
7. **02 §10.3 "只能人工 8 个" vs §3 capability 表 `manual_only=8`**：名字集合不同（见 M4）。
8. **07 `generator`/`verified_by`（run1）vs 07 实际数据（run3）vs 04 §11（run2）**：同一份登记表在三处被标注为三个不同轮次（见 M10）。
9. **10 §2.1（source_drift_events 已由 0013 建表，仅工作区未提交）vs §7#1（仍列为待办）**：同一文档内自相矛盾，且 §7 所述的"懒建表"与 `registry/models.py` 现状不一致。
10. **02 §1.2 说"atom 3/4=75.00%"作为"feed 路线"证据，而 §2 把 atom 单列**：§1.2 的"feed 路线（RSS/Atom）"合并口径与 §4 分行口径不同，读者易把 73.17% 误当合并值（合并应为 33/45=73.33%）。属表述层面，建议注明。

---

## §5 未找到证据的断言清单

| # | 断言 | 位置 | 状态 |
|---|---|---|---|
| 1 | "数字保留"整列 8 个数值 | 03 §3.1 | 工件内不存在可产出这些值的字段/版本（S1） |
| 2 | "29/31 篇 HTML 都有 YAML 元数据头" | 03 §0.6、§6 引文 1 | 无工件覆盖 31 篇（仅有 18 篇的 17/18） |
| 3 | 引文 3 的逐字文本 | 03 §6（声称出自 failure_quotes.json） | 该文件无此条目（数字可在 results 复核） |
| 4 | "存在 5 个已确认的工具缺陷"（run1）与 run2 的 6 项修法清单 | 02 §9 | 无逐条缺陷台账工件；仅能从三轮 jsonl 反推 L4 差异（72→76→75） |
| 5 | 单请求 P90=2,078 ms 的分位算法 | 02 §8 | `summarize()` 未文档化，线性插值得 2,041 ms |
| 6 | "预计 20 个可在一轮映射后转为 direct" | 02 §6.2、09 §2 | 明示为预测（文档已自我标注"不做预测性断言"，但 09 §2 把它当"实测依据"引用），无工件 |
| 7 | "8 个 runtime_* 列"（publishers 表） | 10 §2.1 | `backend/app/models.py` 内 grep `runtime_` 仅命中 1 处注释，未能确认 8 个列（可能定义在迁移 0012 内，未逐列核到） |
| 8 | 每源"≤3 请求"与"日预算 5000"的实测效果 | 10 §4、11 E3 | 配置项存在，但无"刹车生效"的实测工件（属设计声明，文档未声称实测，可接受） |

---

## §6 复跑命令与输出摘要

```powershell
# 1) 研究工具箱单测（文档 10 §1/§8 声称 50 passed）
cd E:\Work\search\information-workbench\research\v0.6\source_engineering
$env:PYTHONPATH="src"
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" -m pytest tests -q -p no:cacheprovider
# → 50 passed, 4 warnings in 4.68s        （✓ 与文档一致）

# 2) 后端单测（文档声称 292 passed）
cd E:\Work\search\information-workbench\backend
$env:PYTHONPATH="."; & "..\.venv\Scripts\python.exe" -m pytest tests -q -p no:cacheprovider
# → 292 passed, 133 warnings in 18.07s     （✓ 与文档一致）

# 3) 登记表 schema + Stage G 校验（文档声称 PASS）
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" experiments\validate_registry_schema.py
# → [schema] records=141 failing=0 excluded=7
#   [stageG] errors=0 warnings=2 probe_tasks=138 duplicates=0 conflicts=27
#   WARN KIND_UNVERIFIED（2 条：pdf_doc 与 rss 端点实测为 empty，无法验证声明）
#   [result] PASS                            （✓ 与文档一致；2 条 warning 文档未提及）

# 4) 截图索引（文档声称非空）
Get-ChildItem docs\v0.6\ui_screenshots -File
# → INDEX.md 1,433 B + 7 张 PNG（54,235–245,579 B）  （✓）

# 5) 复核脚本（本次审计自建，仓库外；只读）
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" -X utf8 E:\Work\search\_work\audit_v06\c1_bench.py    # 五级判定/分布/失败归因
& ...\c2_bench2.py   # bytes 口径(134 非零/137 非 None)、attempts vs retries、capability 分档
& ...\c3_detail.py   # 详情 58 次取样 / 49 有正文 / 39 有日期；retries=9 证明
& ...\c5_runs.py     # run1/2/3 对比 + run2→run3 逐源 diff（2 降 1 升）
& ...\c10_staged2.py # Stage D 全部指标块（含 numeric_recovery 真值）
& ...\c14_manifest2.py / c15_misc.py / c16_stagef.py / c17_lists.py / c18_spot.py
& ...\c19_doc00.py / c21_db2.py  # 00 §2.1 行数、§2.3 运行时基线（DB 只读）
```

关键复算输出（摘录）：

```
L1 133 94.33% | L2 105 74.47% | L3 96 68.09% | L4 75 53.19% | lts_stable 141×null
capability_class: direct 71 / adapter_needed 25 / limited 37 / manual_only 8
failure events 70（parse25 http403=14 discovery9 http404=8 policy4 http412=4 500=2 406/401/999/TLS 各1）vs 未通过 66
detail blocks 58 / text_chars 49 / ≥300=46 / ≥1000=42 / median 3366 / date_source 39
bytes: non-None 137, 非零 134 median 15393.5, total 44,711,498；日志 bytes=53,311,736 requests=238 retries=9
run1 72(51.06%) run2 76(53.90%) run3 75(53.19%)；run2→run3: +govuk_sitemap, -jiqizhixin_rss, -nasa_apod_api
declared→observed mismatch = 7（json_api→html 5、rss→html 2）
07: roles 115/20/3/3；org 109 pub 122 group 127 primary-org 89；inflation 1.5843；status verified75 degraded41 probed13 dead8 suspended4
07.probe ↔ run3: 141/141 一致（vs run1 有 19 处不符）；随机 10 源逐字段 10/10 一致
Stage D content layer: trafilatura n=18(gold_include 16) numeric 0.6583 / 16 篇口径 usable 1.000 comp 0.8627
Stage F 200 源: P0 729.5req 125.78MB p95 361.35 missed 0.1121；P1 2491/317.73/115.52/0.0257；P2 5448.5/586.69/52.76/0.0058
漂移 8/8 检出，延迟 [0,0,0,1,1,1,1,2]，0/40 误报
55.56%: fetch_probe attempted 18 / ok 11 / text_ge_200 10 / valid_body_rate 0.5556（scripts/v05_search_bench.py:189-201）
00 §2.1 行数：claim 18,801 vs 现值 19,265（28/42 文件不符）；00 §2.3 collector rss 64 vs 实测 60
01 §4.1 MAX_BODY_BYTES: claim 8 MiB vs 实际 16 MiB
```

---

### 附：审计未覆盖范围

- 未重跑 `benchmark`（会向 141 个真实站点发请求，超出"只读且不打扰上游"的审计边界）；三轮 jsonl 的内部一致性已用逐源 diff 核对。
- 未重跑 Stage D 抓取与 Playwright 渲染（需外网 + 浏览器）；以 `manifest.sha256`、`stage_d_toolkit_hashes.json` 与逐篇 per_doc 明细为准。
- 未重跑 Stage F 仿真（`simulate_scheduler.py`）；以 `out/stage_f_results.json|csv` 与 `stage_f_inputs_digest.json` 为准，并核对了输入 digest 与 run1 记录的一致性。
- `10 §2.1` 的"8 个 runtime_* 列"未逐列核到（见 §5 第 7 条）。
