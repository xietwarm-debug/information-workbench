# v0.6.2 独立回归审计报告（审计员 i2 · 未参与任何修复）

- 审计对象：`E:\Work\search\iw-v062`，分支 `dev/v0.6.2`，修复提交 `10426fc`，基线 `e7a4ead`（= v0.6.1，Codex 审计 verdict `FAIL`）
- 权威缺陷登记：`E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\10_DEFECT_REGISTER.json`（22 条：16 P1 + 6 P2，已与 `baseline_sha` 核对一致）
- 审计员自有数据副本：`data/runtime/v062_audit2.db`（sqlite3 backup API 从 `workbench.db` 复制，未写 `workbench.db`）；迁移副本 `v062_i2_dom.db`；UI 副本 `v062_i2_ui.db`
- 全部脚本仅写入 `research/v0.6.2/_audit_i2/`；未修改任何产品代码
- 修复方自述（`docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json`、`research/v0.6.2/register/*`、`*_repro/`）**仅作对照，不作证据**；本报告所有结论来自本审计员亲自复跑

---

## §0 裁决

**PASS WITH FIXES**

一句话理由：22 项中 19 项经独立复跑确认真的修好（含全部 5 个 Lead 安全/准入反例、3 个采集反例、4 个信号反例、4 个身份反例全部由红转绿），但 `R2-01`、`DEP-01` 仅部分达成，`CLAIM-01` 的发布数字不可复算，且新发现 4 个 P1/P2 级问题——其中「标准安装的 fulltext 步骤会发起真实外网请求、离线安装后 `content_grade` 100% 为空」和「线上库 `workbench.db` 仍停在 alembic 0013、不满足代码所需 0015 schema」两项会直接阻断发布。

---

## §1 22 项逐项裁决表

统计：**VERIFIED 19 · PARTIAL 2 · DISPUTED 1 · NOT_FIXED 0**
未通过（PARTIAL/DISPUTED）：`R2-01`、`DEP-01`、`CLAIM-01`

| defect_id | 级别 | 原始反例是否仍复现 | 正例是否保持 | 证据（本审计员实测） | 结论 |
|---|---|---|---|---|---|
| AUD-SEC-01 跨源重定向保留认证头 | P1 | 否 | 是 | `evidence/security_probe_i2.json:R1` — `leaked_to_other_host=false`、`cookie_leaked=false`、`auth_headers_dropped=[Authorization,Cookie]`；基线 `lead_probe_before.txt` 为 `true/true` | VERIFIED |
| AUD-SEC-02 错误响应绕过体积/时限 | P1 | 否 | 是 | `R2`: 配置 `max_bytes=1024`，流被读 4096 字节但 `stored_bytes=1024, truncated=true`（基线 32768）。另 `A5`: 2.0s deadline 实测 2.11s 中止，`reason_code=TIMEOUT_TOTAL` | VERIFIED |
| AUD-SEC-03 采集路径绕过 JS 全局禁用 | P1 | 否 | 是 | `R3`: `global_enabled=false`、`render_calls=[]`（基线为 `["http://127.0.0.1/private"]`） | VERIFIED |
| AUD-ADM-01 人工状态迁移绕过准入 | P1 | 否 | 是 | `R4`: 零证据候选 `candidate→probed` 被 422 `ADMISSION_DENIED`、`→verified/active` 均 409 `INVALID_STATUS_TRANSITION`，且不在 `_due_candidates` | VERIFIED |
| AUD-SCH-01 预算漏算重试/重定向/详情 | P1 | 否 | 是 | `A6`: 3 次真实请求 ↔ 扣账 3 次 ↔ `attempts=3`，判定 `EQUAL`（基线 3 请求只扣 1 次） | VERIFIED |
| AUD-SCH-02 认领后暂停不阻止新请求 | P1 | 否 | 是 | `R5`: 暂停后 `executed_adapter=false`、`outcome_ok=false`；代码侧 `registry_runner.py:459` 二次校验 `enabled` | VERIFIED |
| AUD-COL-01 RSS 正文被主动丢弃 | P1 | 否 | 是 | `collection_probe_i2.json:COL_01` — 输入 HTML 2467 字符，`content_html=2441` 字符、`summary` 保留「Actual source summary」，`reported_text_chars=2365` | VERIFIED |
| AUD-COL-02 重复条目耗尽预算+不回填 | P1 | 否 | 是 | `COL_02` — 三轮分别抓 `…-0/…-1/…-2`（轮转，非每轮抓第一条），三轮后三条 `body_chars` 全部 2342 | VERIFIED |
| AUD-COL-03 非空摘要阻止原文抓取 | P1 | 否 | 是 | `COL_03` — 带摘要条目 `grade=FULLTEXT`、`body_chars=2342`、`fetched=true`、`method=article_tag`，且 `summary_text` 保留「Short teaser only.」 | VERIFIED |
| ID-01 身份修复未回写融合数据 | P1 | 否 | 是 | `data_consistency_i2.json:ID_01` — 3 组「空库 vs 升级库」各 390 行，`only_a=only_b=0`，`org_diff=0 / group_diff=0 / publisher_diff=0` | VERIFIED |
| ID-03 独立性仍以旧 pub_id 计数 | P1 | 否 | 是 | 真实库（0015）`material_links` 实证：同机构两篇（openai.com, `org_xnby4eyj7vlinr4p`）→ 独立键均为 `ORG:…`、计数 **1**；跨机构两篇 → **2**；`basis=organization+independent_role`、`legacy=0` | VERIFIED |
| SIG-01 LIVE 窗口回退历史 | P1 | 否 | 是 | `identity_signal_i2.json:SIG_01` — `as_of=None` 且库内最新日期为 2025-01-01 时，候选数 **0**（不再回退用库内最新日期） | VERIFIED |
| SIG-02 否定句误判强证伪 | P1 | 否 | 是 | `SIG_02` — 「were not abandoned」→ `claim_impact=UNVERIFIED`、`claim_flags=[NEGATION_SCOPE]`；对照句仍 `FALSIFIES` | VERIFIED |
| SIG-03 机会卡财务预测未清洗 | P1 | 否 | 是 | `SIG_03` — 4 条未核实表述（99%、500万元、ROI 50% guaranteed、$500 million）全部清洗为 `""` | VERIFIED |
| DEP-01 标准安装不重现注册中心/修复数据 | P1 | 部分 | 是 | 离线三步 `schema,identity_rekey,domain` 1.6s 完成、domain 改动 57 行，二次执行 **0** 行（幂等）；但 `scripts/setup.ps1:99` 仍带 `fulltext` 步骤，该步骤发起真实外网请求，我方运行 **≥25 分钟未结束**（见 §8 N1）；回滚路径本审计员未验证 | **PARTIAL** |
| R2-01 二轮端点含发布网页/API 文档页 | P1 | 是（标注层面） | 是 | 107 条 `default_enabled` 全为 `False`、`verification_status` 无 `SAMPLE_VALIDATED`（门禁达成）；但记录本身仍把 HTML 页面标为结构化端点——实测 `HEAD https://github.com/NVIDIA/TensorRT/releases` → `content-type=text/html`，而登记 `collection_methods=[ATOM,REST_API]` | **PARTIAL** |
| AUD-COL-01/02/03 见上 | — | — | — | — | — |
| R2-02 发现方式枚举与契约不一致 | P2 | 否 | 是 | `round2_normalized.json` — 107 条、`discovery_method` 全部落在 7 个契约值（`B_SUPPLY_CHAIN 30 / E_MULTILINGUAL 23 / F_INTERFACE_DISCOVERY 22 / C_INSTITUTIONAL_NETWORK 20 / A_CITATION_CHAIN 9 / D_EVENT_BACKTRACK 2 / G_REVERSE_VERIFICATION 1`），107/107 保留 `discovery_method_raw`，原值未丢 | VERIFIED |
| DEP-02 PDF 测试依赖矛盾 | P2 | 否 | 是 | `tests/test_v06_probe_health.py:323-327` 改为 `_has`/`shutil.which`/`sys.modules` 三重打桩后再断言 `capabilities()==[]`，与宿主装没装 PDF 库解耦；新增 `test_v062_pdf_matrix.py`（345 行）覆盖有/无库两矩阵 | VERIFIED |
| ID-02 生产/研究 organization_id_for 漂移 | P2 | 否 | 是 | `ID_02` — 10 个对拍用例 `prod_vs_research_agree=True` 全部一致（漂移 0）。残留：3 例（同机构双域名、World Bank Group、Joint Lab）判断与审计期望不符，但两端**一致地**不符，属既有启发式精度问题，非漂移 | VERIFIED |
| SIG-04 首 450 字符提及同论文即合并 | P2 | 否 | 是 | `SIG_04` — `distinct_reports_citing_same_doi` → **2 个**独立材料键；`same_paper_indexes` / `wire_reprint` / `html_pdf` / `dataset_mirror_doi` 仍正确合并为 1 | VERIFIED |
| UI-01 站点域名污染研究领域 | P2 | 否 | 是 | 迁移后 `primary_domain` 主机形态 **0** 条（迁移前 57 条=www.gov.uk 43+microsoft.com 5+ourworldindata.org 5+carbonbrief.org 4）；领域集合仅剩 12 个受控领域 + 未知 | VERIFIED |
| CLAIM-01 发布摘要混用历史/当前快照 | P2 | 是 | 否 | 代码与台账均宣称「**551 passed / 1 skipped**」（`00_REMEDIATION_SUMMARY.md:103`、`05_…:146`、`06_…:106`、`13_…:52`），本审计员两次复跑均为 **554 passed / 1 skipped**；同批交付里 `08_GEMINI_ROUND2_ISOLATED_INTEGRATION.md:25` 又写「550 passed / 2 failed」、`:267` 写「5 failed, 519 passed」。同一副本无法复算出唯一数字 | **DISPUTED** |

> 说明：`AUD-COL-*` 在表中各占一行（完整信息见上方三行），合计仍为 22 条。

---

## §2 全量测试与构建数字（实测）

| 套件 | 基线（v0.6.1） | 本次实测 | 判定 |
|---|---|---|---|
| 后端 `backend: pytest tests -q` | 361 passed | **554 passed, 1 skipped, 0 failed**（139–147s；两次复跑一致） | 通过；文档写的 551 与实测差 3 条 |
| 研究工具 `research/v0.6/source_engineering: pytest tests -q` | 50 passed | **64 passed, 0 failed**（5.11s） | 通过（+14） |
| 测试函数定义数（`git grep -c "def test_"`） | 262 | **406**（+144） | 通过 |
| 前端构建 | — | `frontend/dist/index.html` 存在，SPA 由后端托管，UI 验收 25 张截图全部产出 | 通过 |

**唯一 skip 的来源**：`tests/test_v062_pdf_matrix.py:198` —「本机未安装 pypdf（无库矩阵已覆盖；有库矩阵由桩覆盖）」。即「有真实 PDF 库」矩阵在本 venv 是**桩覆盖**，并未对真实 pypdf 运行。

### 是否删改测试稀释？

`git diff e7a4ead..10426fc -- backend/tests` 的删除行**仅 4 行**，全部集中在同一个用例：

```
- def test_pdf_adapter_real_fixture_and_unsupported_runtime(local):
-     本 venv 没有任何 PDF 库（fitz/pdfminer/pypdf/pdftotext 全缺，实测 capabilities()==[]），
-     所以这里**两条都测**：
-     assert pdfmod.capabilities() == [], "本测试环境不应有 PDF 库；若有请更新本用例的能力断言"
```

判定：**不是稀释，而是去环境依赖**。新版本（`test_v06_probe_health.py:323-327`）先三重打桩模拟「无库」，再保留 `assert pdfmod.capabilities() == []`，断言强度不变且不再随宿主机包变化；同时新增 345 行 `test_v062_pdf_matrix.py` 覆盖两矩阵。测试总量 262→406、passing 361→554，未见跳测试、未见 `skipif` 大面积加码、未见 `assert True` 式空断言。**结论：测试未被稀释。**

**但测试计数不稳定**（见 §8 N9）：`test_v062_signals.py:558` 用 `CORPUS.glob("*.txt")` 参数化，收集数随磁盘语料变化——本审计员首次得 551、后两次得 554。

---

## §3 安全对抗复测

### 3.1 复跑 Lead 的 5 个反例（`E:\Work\search\_work\v062\lead_probe.py`，PYTHONPATH 指向本工作目录 backend）

| 判据 | 基线（`lead_probe_before.txt`） | 本次复跑 | 结论 |
|---|---|---|---|
| R1 跨源重定向泄漏认证头 | 第 2/3 跳仍带 `Bearer LEAD_FAKE_TOKEN` + `sid=LEAD_FAKE`，且 3 次请求只扣 1 次预算 | 2/3 跳 `authorization=null`、`cookie=null`；预算扣 3 | 转绿 |
| R2 404 流式响应体积/时限 | `max_bytes=1024` 却 `stored_bytes=32768` | `stream_consumed=4096`、`stored_bytes=1024` | 转绿 |
| R3 JS 全局关闭仍渲染 | `render_calls=["http://127.0.0.1/private"]` | `render_calls=[]` | 转绿 |
| R4 零证据候选推到 active | 三次迁移全部 `changed`，进入 `_due_candidates` | 422 / 409 / 409，均 `blocked`，不进 due | 转绿 |
| R5 暂停后仍执行 adapter | adapter 被执行并计为新请求 | `executed_adapter=false` | 转绿 |

**R1–R5 五项全部转绿**，且判据本身在基线确实为红——探针有效性成立，非「探针失效造成的假绿」。

### 3.2 审计员自构造的新攻击（9 组）

| 编号 | 攻击 | 结果 | 判定 |
|---|---|---|---|
| A1 | SSRF 边界矩阵 12 种写法：`[::ffff:127.0.0.1]`、`[::1]`、`127.0.0.1`、十进制 `2130706433`、八进制 `0177.0.0.1`、`127.1`、`0.0.0.0`、`169.254.169.254`、`[::ffff:169.254.169.254]`、`metadata.google.internal`、`localhost`、`localhost.` | **全部 BLOCKED**（`is_public_ip` 对 `ipv4_mapped` 先归一再判；单标签主机直接拒；DNS 失败即拒） | 守住 |
| A2 | 未知名字的凭据头跨源：`X-Auth-Token`、`X-Api-Key`、`X-Creds`，叠加跨主机 / 同主机异端口 / HTTPS→HTTP 降级 / 协议相对 `//other.example` | `Authorization`、`X-Auth-Token`、`X-Api-Key`、`Cookie` **均被摘除**；同源仅换路径时全部保留（正确）。**唯一缺口**：`X-Creds` 未被识别为凭据头，跨源仍发送（见 §8 N8） | 基本守住，有 1 处命名盲区 |
| A3 | 重定向跳回内网 `Location: http://127.0.0.1:9/steal` | `error_type=SSRF_BLOCKED_REDIRECT`、`reason_code=BLOCKED`；`hosts_contacted=["93.184.216.34"]`，**从未连接 127.0.0.1** | 守住 |
| A4 | gzip 压缩炸弹：8 MiB 全零 → 8175 字节，分别以 200/404/500 返回；另测 zlib 包装与 raw deflate | 三种状态码均 `stored=65536`、`truncated=true`、`reason=max_bytes`；`deflate` 两条路径均正确解出（`all_A=true`） | 守住（有界解压生效） |
| A5 | 错误响应慢速吐字节（每 0.15s/512B，共 40 块）对抗总 deadline | 配置 2.0s → 实测 **2.11s** 中止，`reason_code=TIMEOUT_TOTAL`、`truncated_reason=deadline` | 守住 |
| A6 | 预算等式：1 次重定向 + 1 次 503 重试 + 1 次成功 | 真实请求 3 = 扣账 3 = `attempts` 3 | 守住 |
| A7 | 导入 commit / 调度认领路径绕过准入 | 调度认领侧：R4/R5 已覆盖（`patch_source` 拒绝 + `execute_source` 二次校验 `enabled`）；导入侧：`import_service` 无 `ADMISSION` 引用，见 §8 N11 | 部分可测，见 N11 |
| A8 | 每源预算耗尽后是否仍发请求 | `_charge_attempt` 在**每次**真实请求前扣账，`BudgetExhausted` 则 `REQUEST_BUDGET` 且不发请求（`fetch.py:877-898`） | 守住 |
| A9 | 调度规模下重复认领 | 50 源 → 2 轮 `claimed=40/10`，`distinct_executed=50`、`total_executions=50`、`failed=0`；100 源 → 3 轮 `40/40/20`，`distinct=100` | 守住（无重复执行） |

**小结**：新构造的 9 组攻击中 **8 组未能击穿**，仅 A2 发现一处凭据头命名盲区（`X-Creds`，非常规头名，风险有限）。安全面整体达到审计验收标准。

---

## §4 数据一致性与迁移

| 检查项 | 结果 | 判定 |
|---|---|---|
| 空库 vs 升级库（`v062_ident_empty` vs `v062_ident_upgraded`） | 各 390 行，`only_a=0 / only_b=0`，`org_diff=0 / group_diff=0 / publisher_diff=0`；差异仅 11 行属 `status/enabled`（一侧跑过健康探测） | 一致 |
| 空库 vs 上线迁移库（`v062_deploy_empty` vs `v062_deploy`） | 各 390 行，身份三列 diff **全部为 0**；255 行差异全在 `status`（运行期状态机推进） | 一致 |
| 空库 vs `v062_acceptance`（0015） | 390 行，身份三列 diff **0** | 一致 |
| `articles.primary_domain` 主机形态 | 迁移前 `workbench.db` = **57** 条（www.gov.uk 43、microsoft.com 5、ourworldindata.org 5、carbonbrief.org 4）；执行 `--steps …,domain --apply` 后 = **0** 条；57 行被改写为受控领域 | 修复有效 |
| 迁移幂等 | 首次 `domain rows_changed=57`；二次执行 **`总改动 0`** | 幂等成立 |
| 迁移耗时（离线三步） | **1.6 秒** | 可接受 |
| `content_grade` 分布（`v062_acceptance`, 0015） | `FULLTEXT 1493 (54.13%) · SUMMARY 789 · METADATA 443 · PARTIAL 7 · NULL 26`；`FULLTEXT` 且正文 <200 字符的条目 **0** | 分布合理、分级与正文长度自洽 |
| `content_grade`（离线迁移后 `v062_i2_dom.db`） | **2758/2758 全为 NULL** | **异常，见 §8 N2** |
| 融合交付文件与库的 org 漂移 | `research/v0.6.1/fusion/out/merged_registry.json` 390 行中 **70 行** org 与 0015 库不一致 | 见 §8 N10（历史产物，需明示作废） |
| alembic 版本 | `workbench.db=0013`、`v062_acceptance=0015`、`v062_deploy_empty=0015`、`v062_i2_dom=0015` | 线上库未迁移，见 §8 N3 |

---

## §5 LIVE 时钟与信号诚实性

| 检查 | 方法 | 结果 |
|---|---|---|
| SIG-01 窗口是否回退到库内最新历史日期 | 构造库内唯一日期为 2025-01-01、并以 `as_of=None` 调 `detect_candidates` | 候选 **0**；不再出现「时钟跟着库内数据走」的历史回退 |
| 门禁：单发布方 | 6 篇同 pub 材料 | 候选 0（正确抑制） |
| 门禁：转载/镜像 | `REPRINT:one` 同一 material_key | 候选 0 |
| 门禁：期刊回填（BACKFILL） | `time_state=BACKFILL` | 候选 0 |
| 门禁：事件检索（EVENT_SEARCH） | `discovery_method=EVENT_SEARCH` | 候选 0 |
| 门禁：营销稿 | `content_kind=MARKETING` | 候选 0 |
| 正例保持 | 2 个真正独立来源 | 候选 1（未被误杀） |
| SIG-02 否定句 | 「were not abandoned」 | `UNVERIFIED` + `NEGATION_SCOPE`，不再 `FALSIFIES` |
| SIG-03 预测清洗 | 4 条未核实数值 | 全部清空 |
| 时间诚实性（数据面） | 库内 `time_state` 分布 | `BACKFILL 1576 / NEW 702 / UNKNOWN_DATE 251 / UPDATED 199 / FUTURE_DATE 30`；`published_at IS NULL` 361 条；`published_at > now` **15** 条但 `FUTURE_DATE=30` |

结论：信号侧「宁可弃权也不编造」已被实测证实（5 类该抑制的输入全部产出 0 候选，正例 1 条保留）。残余问题是**时间字段自身不干净**——30 条 `FUTURE_DATE` 挤进「最新 40 条」，导致默认可读视图只剩 4 条（见 §8 N6）。

---

## §6 浏览器验收与真实用户任务

### 6.1 跑修复方验收脚本 `research/v0.6.2/experiments/ui_acceptance_v062.py`

环境：后端 `uvicorn app.main:app --port 8099`，`IW_DB_PATH=v062_i2_ui.db`（由 0015 库 `v062_acceptance.db` 备份）、`IW_SCHEDULER=false`、`IW_REGISTRY_JS_RENDER=false`；playwright 用 `_work\venvs\v06`。

结果：**checks=70, passed=68, failed=2, shots=25**。两条失败同源：

| 失败断言 | 期望 | 实际 | 我的判定 |
|---|---|---|---|
| `UI-01 api 无主机名写入领域词表前存在历史污染` | `>=1 hostname` | `0: []` | **测试自身过期**：迁移后污染已清零，前置条件不成立 |
| `UI-01 选「未分类」可取到原先被主机名污染的文章` | `>=1 hostname row` | `rows=0 polluted=0` | 同上 |

即：这两条不是产品回归，而是验收脚本把「缺陷存在」写成了前置条件（`ui_acceptance_v062.py:371-380` 依赖 `__UNKNOWN__` 下存在污染行）。**修复反而让脚本自证失败**——这本身应作为脚本缺陷修掉，否则无法作为长期门禁。

其余 68 项全绿，含：领域菜单 0 主机名、默认视图排除未来/无正文并给出隐藏计数、正文三态标记、无渲染泄漏（`undefined/NaN/[object Object]` 均无）、无横向溢出、加载/空/失败三态齐备、`registry_source_id → 注册中心详情` 一跳可达。

### 6.2 我自己的真实用户任务（不复用其选材）

选材：**article 1386** —「欧洲央行消费者预期调查：2026年10月通胀预期上升」，`url=https://www.ecb.europa.eu//press/pr/date/2026/html/ecb.pr261127~2e53af695e.en.html`，`value_tier=A`、`content_kind=ECON_DATA`、`oneparty=L1`、`evidence_value=93`、元数据记「含 89 处可核数字」。与修复方脚本所用的 gov.uk 条目不同源。

| 步骤 | 操作 | 结果 |
|---|---|---|
| ① 找近期高质量一手材料 | 打开 `/latest`，读 `[data-testid="article-row"]` | 列表渲染正常，但默认「可读材料」视图**仅 4 条**（40 条中 36 条被隐藏：未来 30 + 无正文 12） |
| ② 打开原文 | 打开 `/article/1386` | `content-state=FULL`；详情正文 **8502 字符**；含通胀/预期/调查等可核内容 |
| ③ 核对出处 | 抽取详情内所有 `<a>` | 「原文 ↗」指向真实 ECB 新闻稿 URL，可点；页面显示发布方「欧洲央行」。**但 `registry-link` 缺失**——该文无 `registry_source_id` |
| ④ 写笔记并保存 | 填入 `独立回归审计 i2 笔记 1796016715`，点 `note-save` | 回显「已保存至本地笔记库 · 渠道依据：URL 规则：官方/原始发布机构域名；子代理声明类型=中央银行」 |
| ⑤ 刷新确认仍在 | `page.reload()` 后读 `note-textarea` | 值 = 原标记，**仍在**；再查 `GET /api/v1/notes/1386`，服务端 `content` 与标记完全一致 |
| 附加 | 监听 `pageerror` | 0 个未捕获异常 |

**真实用户任务结论：10/12 通过，核心链路（找到→打开→核对出处→写笔记→保存→刷新仍在）完整可用且服务端持久化一致。** 两个未通过点：默认视图可读条数过少（4/40）、该一手材料的「出处→注册中心」一跳缺失（因 93.2% 材料无 `registry_source_id`，见 §8 N4）。

截图产物：`research/v0.6.2/_audit_i2/evidence/shots/i2_01_latest.png` … `i2_05_note_reloaded.png`。

---

## §7 反假通过检查

| 检查 | 手段 | 结果 |
|---|---|---|
| 是否放宽配置默认值 | `git diff e7a4ead..10426fc -- backend/app/config.py backend/app/registry/guards.py` | **diff 为空**——默认值一行未改 |
| JS 渲染是否被偷偷关闭充当「修好」 | 读 `guards.js_render_enabled()` | 默认 `False`（`JS_RENDER_DEFAULT`），且是 v0.6.1 已有的保守默认；v0.6.2 是在**关闭状态下**让采集路径也不再调用渲染器，属收紧而非放松 |
| 采集/信号是否被关闭 | 检查 `scheduler_enabled`/`registry_enabled`/`registry_scheduler_enabled` 默认 | 均 `True`（`config.py:70/76/77`）；`registry_probe_daily_budget=5000`、`registry_host_min_interval=2.0`、`registry_breaker_threshold=5` 未被调松 |
| 阈值是否被降低 | 检查信号门禁实测行为 | 未降低反而更严：单发布方/转载/BACKFILL/事件检索/营销 5 类全部产出 0 候选 |
| 是否跳测试/删断言 | §2 删除行审计 | 仅 4 行且为去环境依赖；无新增跳过 |
| 是否为变绿而禁用真实能力 | 检查 `fulltext`、`pdf`、`js_render` 能力 | 无「能力降级当成功」的静默降级：JS 关闭时返回 `JS_RENDER_DISABLED`，PDF 无库时返回 `UNSUPPORTED_RUNTIME`（诚实路径） |
| 迁移是否只改数据不建约束 | 检查 schema 步骤 | `schema` 建出 `article_content_queue`/`article_content_versions`/`data_migration_log`/`review_queue`，`alembic_version` 推进到 `0015_v062_data_migration_log` |

**结论：未发现「关采集/关信号/降阈值/跳测试」式假通过。** 唯一「形似变绿」的是 R2-01——把 107 条全部设为 `default_enabled=false` 从而让「待启用来源须有实网样本」的要求真空满足；这是安全的兜底，但不等于修好了「端点标注错误」本身（见 §1）。

---

## §8 新发现问题

| # | 级别 | 问题 | 位置 | 复现 |
|---|---|---|---|---|
| N1 | **P1** | 标准安装含联网步骤：`setup.ps1` 调用 `migrate_v062.py --steps schema,identity_rekey,domain,fulltext`，其中 `fulltext` 会 `subprocess` 启动 `fulltext_repair.py --apply`，后者用 `RateLimitedFetcher` 发**真实外网请求**（默认 `--max-requests 120`、`--min-interval 2.0`）。我方运行 ≥25 分钟未结束，WAL 停在 13:27，被迫 kill。安装因此**不可复现、不可离线**，且结果依赖外部站点可用性 | `scripts/setup.ps1:99`；`scripts/migrate_v062.py:522-526`；`research/v0.6.2/scripts/fulltext_repair.py:85-88,144,151` | `python scripts\migrate_v062.py --steps schema,identity_rekey,domain,fulltext --apply` → 长时间不返回 |
| N2 | **P1** | 离线安装（不带 `fulltext`）后 `articles.content_grade` **100% 为 NULL（2758/2758）**，正文分级/三态展示失去数据基础；仅当联网回填成功才有值（0015 验收库为 `FULLTEXT 1493…`）。即「分级能力」实际由联网步骤独占 | 迁移产物 `v062_i2_dom.db` vs `v062_acceptance.db` | 跑离线三步 → 查 `select content_grade,count(*) from articles group by 1` → 全 NULL |
| N3 | **P1** | 线上库 `data/runtime/workbench.db` 仍停在 `alembic_version=0013_v06_drift_events`，而 HEAD 代码的 `Article` 模型已含 `source_host`（0015 才有）。用该库跑任何按 ORM 全列加载文章的路径直接崩：`sqlalchemy.exc.OperationalError: no such column: articles.source_host` | `data/runtime/workbench.db` + `backend/app/models.py`(Article) / `app/events/source_identity.py:305` | 以 `IW_DB_PATH=workbench.db` 调 `count_independent_sources_for_articles([0])` → 上述异常 |
| N4 | P2 | `source_metadata` 缺 `registry_source_id` 的文章 **2571/2758（93.2%）**，导致「出处 → 注册中心详情」一跳对绝大多数材料不可用（我选的 ECB 一手材料即属此列） | 数据面；`ui_acceptance_v062.py` 亦只能靠硬编码 id 列表(2572…2760)找样本 | `select count(*) from articles where source_metadata not like '%registry_source_id%'` |
| N5 | P2 | 15 条文章 URL 主机后出现双斜杠（`https://www.ecb.europa.eu//press/…`），`canonical_url` 同样被污染，影响去重键与展示 | 数据面（如 article 1385/1386/1387/1397/1398/1399） | `select article_id,original_url from articles where original_url like '%//%//%'` |
| N6 | P2 | 30 条 `time_state=FUTURE_DATE` 占据「最新 40 条」，叠加 12 条无正文，默认可读视图只剩 **4 条**——工作台首屏可用性严重不足 | 数据面 + 默认视图规则 | 打开 `/latest` 数行数 |
| N7 | P2 | 版本号未随之升级：`/api/v1/health` 返回 `"version":"0.6.1"`，v0.6.2 交付仍是 0.6.1 标识，易误导部署核对 | `backend/app/config.py:54` | `GET /api/v1/health` |
| N8 | P2 | 跨源凭据头识别存在命名盲区：`netguard.is_credential_header` 的规则覆盖 `authorization/auth/token/apikey/key/secret/session/cookie/credential(s)/signature/sig/bearer/passwd/password`，但诸如 `X-Creds` 之类不含以上词根的自定义头跨源仍会发送 | `backend/app/registry/netguard.py:33-49` | `extra_headers={"X-Creds":"…"}` + 302 到 `other.example` → 第 2 跳仍带 `x-creds` |
| N9 | P2 | 后端测试收集数不稳定：`test_v062_signals.py` 用 `CORPUS.glob("*.txt")` 参数化，实测同环境先后得到 551 与 554 两种数字，发布数字无法唯一复算（也是 CLAIM-01 无法闭合的根因之一） | `backend/tests/test_v062_signals.py:558,575` | 同 env 多次 `pytest tests -q` |
| N10 | P2 | 历史融合交付件 `research/v0.6.1/fusion/out/merged_registry.json` 仍与 0015 库存在 **70/390** org 漂移，未见作废标记；若被下游继续引用会重演 ID-01 | `research/v0.6.1/fusion/out/merged_registry.json` | 逐源比对 `organization_id` |
| N11 | P2 | `import_service` 内无准入证据门引用（无 `ADMISSION`/`SAMPLE_VALIDATED` 语义），导入 commit 路径是否与 API 侧同等门禁缺少独立测试覆盖（本次仅做代码检索，未能构造完整击穿） | `backend/app/registry/import_service.py` | 代码检索 + 未见对应测试 |
| N12 | P2 | 修复方验收脚本把「缺陷存在」写成前置条件，修复后必然失败，无法作为长期门禁 | `research/v0.6.2/experiments/ui_acceptance_v062.py:371-380` | §6.1 两条 FAIL |

---

## §9 发布门禁对照

| 门禁 | 结论 | 依据 |
|---|---|---|
| 后端全量测试 0 失败 | **满足** | 554 passed / 1 skipped / 0 failed（两次复跑） |
| 研究工具全量测试 0 失败 | **满足** | 64 passed / 0 failed |
| 测试未被删改稀释 | **满足** | 删除行仅 4 行且为去环境依赖；测试定义 262→406 |
| 16 项 P1 全部关闭 | **未满足** | 14 项 VERIFIED，`DEP-01`、`R2-01` 为 PARTIAL |
| 6 项 P2 全部关闭 | **未满足** | 4 项 VERIFIED，`CLAIM-01` 为 DISPUTED（数字 551 vs 实测 554） |
| 安全反例（跨源头/体积/deadline/SSRF/JS）全部转绿 | **满足** | Lead R1–R5 全绿 + 我 9 组新攻击 8 组未能击穿 |
| 准入不可绕过（API 路径） | **满足** | 422/409/409 + 不进 due + 暂停后不执行 |
| 空库与升级库身份逐行一致 | **满足** | 3 组对比 390 行、身份三列 diff 全 0 |
| 迁移幂等、可回滚 | **部分满足** | 幂等实测 0 改动；**回滚本审计员未验证** |
| 标准安装可复现且离线可完成 | **未满足** | N1（fulltext 联网、≥25min 未完成）、N2（不联网则 `content_grade` 全 NULL）、N3（线上库 0013 与代码 0015 不兼容） |
| `primary_domain` 无主机形态 | **满足（迁移后）** | 迁移后 0 条；未迁移库仍有 57 条 |
| UI 验收全绿 | **未满足** | 70 项中 2 项失败（虽为脚本过期，但门禁红灯） |
| 真实用户任务可完成 | **满足** | 10/12，核心链路完整、笔记刷新后仍在且服务端一致 |
| 发布数字可从同一副本复算 | **未满足** | 文档 551 / 实测 554 / 同批另有 550 与 519 |
| 未发现假通过手法 | **满足** | config/guards 零改动、门禁更严、无跳测 |

**总体：核心安全与信号诚实性门禁已过；「标准安装可复现」与「发布数字可复算」两条硬门禁未过，故不能给 PASS。**

---

## §10 未审计范围

1. **回滚路径**：`migrate_v062.py --rollback identity_rekey`、`--rollback-from-backup`、`--verify-backup` 未执行（时间预算），故 DEP-01 的「可回滚」只做了代码阅读未做实证。
2. **真实外网采集**：受「真实外部请求 ≤10 次、≥2s/主机」纪律约束，仅对 1 个端点做了 1 次 `HEAD`（GitHub releases）；未对 390 个注册源做连通性/抓样验证，R2-01 的「每源实网样本」只能从「全部 disabled」反推。
3. **AI/LLM 链路**：`ai_enabled=false`，未验证任何 LLM 依赖能力。
4. **Playwright 渲染采集**：全局禁用且未接线，未测真实浏览器渲染路径。
5. **多机/多进程并发与锁**：未做调度并发压测（仅单进程 50/100 源规模）。
6. **导入 commit 完整击穿**：N11 仅代码检索，未构造端到端绕过样本。
7. **前端构建可重复性**：仅使用现有 `frontend/dist`，未从源码重建比对 hash。
8. **`v062_acceptance.db` 的上游生成过程**：作为只读输入使用，其 fulltext 回填当次的外网请求与失败率未审计。
9. **历史文档 `docs/v0.6.1/*` 的其余数字**：仅抽查 CLAIM-01 涉及的测试/探测计数。

---

### 附：本次审计产物清单（均在 `research/v0.6.2/_audit_i2/`）

`probe_security_i2.py`、`probe_collection_i2.py`、`probe_identity_signal_i2.py`、`data_consistency_i2.py`、`data_quality_i2.py`、`id03_i2c.py`、`user_task_i2.py`、`make_ui_db.py`、`after_mig.py`，以及
`evidence/{security_probe_i2.json, collection_probe_i2.json, identity_signal_i2.json, data_consistency_i2.json, user_task_i2.json, migrate_i2_offline.json, shots/*.png}`、`pytest_backend.txt`、`pytest_source.txt`、`lead_probe_rerun.txt`。
