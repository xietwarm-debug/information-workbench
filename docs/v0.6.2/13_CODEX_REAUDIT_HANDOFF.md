# 13 · Codex 复审交接（v0.6.2）

> 基线：`dev/v0.6.1` @ `e7a4ead`（裁决 FAIL，22 项缺陷）
> 本轮：`dev/v0.6.2`｜实现提交：`10426fc`（后续文档提交另计）｜独立工作目录 `E:\Work\search\iw-v062`
> **本轮不做自我认证**：以下是我们改了什么、证据在哪、以及**请你重点怀疑的地方**。

---

## 1. 缺陷对照：请以 `10_DEFECT_REGISTER.json` 为唯一基准逐条复核

22 项（P1 16 / P2 6）全部有修复与回归测试，逐项字段（root_cause / modified_files /
regression_tests / migration / rollback_method / remaining_risks / resolution_status）见
`docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json`。

建议的复核顺序（依赖关系）：`AUD-SEC-01/02/03 → AUD-ADM-01 → AUD-SCH-01/02 →
ID-01/02/03 + SIG-04 → AUD-COL-01/02/03 → SIG-01/02/03 → DEP-01/02 + CLAIM-01 + UI-01 → R2-01/02`。

---

## 2. 你上次的原始反例，我们是怎么转绿的（附"你自己跑"的命令）

| 缺陷 | 你的原始反例 | 我们的修法（file:line 线索） | 你的复跑方式 |
|---|---|---|---|
| AUD-SEC-01 | 302 到 `other.example` 后第二跳仍收到 `Authorization`/`Cookie` | `registry/netguard.py`（origin 三元组 + 认证头名字/值判定）、`fetch.py` 每跳重算 `scoped_headers` | `research/v0.6.2/experiments/sec_redirect.py`；或 Lead 的 `research/v0.6.2/experiments/lead_probe.py` R1 |
| AUD-SEC-02 | `max_bytes=1024` 时 404 存了 32768B | `netguard.read_bounded`（成功/错误/robots 同一读取器）+ `zlib` `max_length` | 同上 R2；另有 gzip/慢流用例在 `test_v062_security.py` |
| AUD-SEC-03 | 全局 `IW_REGISTRY_JS_RENDER=false` 仍 render `127.0.0.1/private` | 门禁下沉到 `adapters/js_render.py` 适配器入口 + 渲染器本身；`page.route` 守卫 fail-closed | 同上 R3；真实浏览器端到端**仍未做**（见 §5） |
| AUD-ADM-01 | PATCH `probed→verified→active` 全 200 并进入调度 | `registry/admission.py::admit()` 13 项检查；API/批量/导入/迁移/调度认领统一调用 | 同上 R4；`test_v062_admission.py` |
| AUD-SCH-01 | 1 次 get 内 3 次请求只扣 1 次预算 | `fetch.py` 每次尝试前 `_charge_attempt`；一份 `RequestBudget` 贯穿 adapter/详情/robots/分页 | `test_v062_budget.py`；outcome 里 `budget_used == http_attempts` |
| AUD-SCH-02 | `enabled=false` 的源仍执行 adapter | 快照带 `enabled/status`；每请求前 `cancel_check`；`PAUSED_AFTER_CLAIM` + 释放认领 | 同上 R5；`adm_repro/` 里并发栅栏用例 |
| ID-01 | 融合文件与运行库 70 条 org 不一致 | `config/source_identity.rules.v1.json` + `identity_service` + 迁移 `identity_rekey` | `research/v0.6.2/scripts/` 与 `records/identity_repro/` |
| ID-02 | 生产/研究两端 `organization_id_for` 不同键 | 两端加载同一 resolver；parity 测试 | 研究侧 `research/v0.6/source_engineering/tests`（parity 用例） |
| ID-03 | 独立性只认 `PUB:<pub_id>` | `events/source_identity.py` + **`signals/detector.py`**（本轮收尾）统一走 `resolve_independence()` | `test_v062_identity.py`；detector 侧见 `telemetry` 与 `independent_source_count` |
| SIG-04 | 两篇独立评议引同一 DOI 被合并成 1 材料 | 仅结构化自身 DOI 算材料身份；正文引用建 `cites` | `records/identity_repro/` |
| AUD-COL-01 | feed 有 `description`/`content:encoded` 但 `CollectedItem` 正文为空 | `adapters/feed.py` 透传实际文本；有全文不抓详情 | `records/col_repro/`；`test_v062_collection.py` |
| AUD-COL-02 | 预算 1、3 条空正文、每轮都打第 1 条 | 先去重再抓详情 + `article_content_queue` 轮转 + 正文版本化回填 | 同上（请求序列 `[1,1,1,0,0]`） |
| AUD-COL-03 | 18 字摘要阻止抓 2342 字原文 | 摘要降为兜底；`content_grade` 六态 | 同上 |
| SIG-01 | 6 篇 2025-01-01 材料在 2026-11-30 产出 1 条 LIVE | `detector`：LIVE=真实 UTC now（可注入），REPLAY 必须显式 cutoff，`data_staleness` | `records/sig_repro/`；实测 `as_of_source=REAL_NOW` |
| SIG-02 | `not abandoned` 被判 `FALSIFIES` | `falsifier`：子句级否定/引述/条件范围 → 降级 `UNVERIFIED`/`PENDING_REVIEW` | `test_v062_signals.py` 成对语料 |
| SIG-03 | `99%` / `$500 million` / `50% guaranteed` 原样通过 | `opportunity`：结构化声明+证据绑定，整句拒绝 | 同上 |
| DEP-01 | 空库 `registry_sources=0` | `scripts/import_registry.py` + `migrate_v062.py` + `setup.ps1`（init/upgrade 同套） | `scripts/setup.ps1 -DryRun`；`deployment_audit.py` 改路径复跑 |
| DEP-02 | 装了 pypdf 后 PDF 断言红 | 三矩阵：无库打桩 / 有库桩 / 真库 | `test_v062_pdf_matrix.py`（两种依赖状态都跑） |
| CLAIM-01 | 203/355 混用历史与当前 | `scripts/make_release_manifest.py`（27 指标 + 9 项历史单列） | `--verify` 复算 |
| UI-01 | 领域菜单出现 `carbonbrief.org` 等 | 受控词表 + `articles.source_host` + 迁移 57 行 | `SELECT COUNT(*) FROM articles WHERE primary_domain LIKE '%.%'` → 0 |
| R2-01 | 19 条 GitHub `/releases` HTML 入口、OCDS 是文档页 | 派生 `releases.atom` 取真实样本；OCDS 用真实 release 包端点 | `research/v0.6.2/round2/` |
| R2-02 | 52 条枚举越界 | 别名映射 + 保留 `discovery_method_raw` | `test_v062_round2.py` |

---

## 3. 环境与复现（避免"环境差异"争论）

- Python：`E:\Work\search\information-workbench\.venv\Scripts\python.exe`（`pip freeze` 哈希见 manifest）。
- 后端测试：`cd backend; $env:PYTHONPATH="."; $env:IW_DB_PATH=<你的副本>; python -m pytest tests -q` → 本轮 **551 passed / 1 skipped**。
- 研究工具：`cd research/v0.6/source_engineering; $env:PYTHONPATH="src"; <research venv> -m pytest tests -q` → **64 passed**。
- 前端：`& $node node_modules\typescript\bin\tsc -b` + `& $node node_modules\vite\bin\vite.js build`（无 npm，node 在 `C:\Users\Administrator\.dsh\dsh-runtimes\...\node.exe`）。
- 库：`data/runtime/workbench.db` 为 v0.6.1 运行库原件（已备份 `backups/workbench_pre_v062_*.db`）；
  `data/runtime/v062_acceptance.db` 是**旧库升级**后的验收副本（alembic `0015`），供你直接对比。

---

## 4. 我们希望你重点怀疑的三件事

1. **"修在包装层而非执行层"**：请确认安全修复落在 `fetch.py`/适配器入口/调度器这些**真实执行路径**，
   而不是只读校验函数（`assert_signal_safety` 现在只被 `admit()` 调用，`guards.py` 本身不写库）。
2. **"为了变绿而放宽"**：请 diff `backend/tests` 与 config 默认值（`git diff e7a4ead..10426fc -- backend/tests`）。
   我们保留了 v0.6.1 的 `default_client` 兼容别名与 `_client_stats` 容错，是为了**不修改既有测试断言的意图**；
   如果在你看来这属于"迁就测试"，请直接判 NOT_FIXED。
3. **"数字口径漂移"**：所有发布指标应能由 `11_RELEASE_SNAPSHOT_MANIFEST.json` 的
   `metric_definitions` + `recompute` 复算；历史阶段指标（203/355/229）只出现在历史章节。

---

## 5. 我们明确没有做完的（请按此扣分，不要按"已通过"理解）

1. **真实模型提示注入测试**：只做了确定性路径（10 条语料、零外连、系统提示未被污染）。
2. **JS 子请求守卫的真实浏览器端到端验证**：没有 Playwright 环境，守卫保持"未验证即禁用"。
3. **200 源规模线上实测**：本地假源三档结果标 `MEASURED_BUT_INCONCLUSIVE`（tick 撞 50s 截止）。
4. **多日长期运行**、**旧库全版本升级矩阵**、**恶意 PDF CPU/内存耗尽**均未做。
5. 8 个同名 publisher 跨 org、70 条 group 关系仍是 `needs_review`（本轮**一个都没有硬合并**）。
6. `probe_service` 的独立 client 尚未纳入统一预算（采集链已纳入）。

---

## 6. 交付索引

| 你想看 | 去哪 |
|---|---|
| 22 项台账（含每项证据/测试/迁移/回滚） | `docs/v0.6.2/01_DEFECT_RESOLUTION_REGISTER.json` |
| 修复总览与门禁自评 | `00_REMEDIATION_SUMMARY.md` §8 |
| 安全与准入 | `02_SECURITY_AND_ADMISSION_FIXES.md` |
| 调度与预算 | `03_SCHEDULER_AND_BUDGET_FIXES.md` |
| 统一身份模型 | `04_UNIFIED_SOURCE_IDENTITY.md` |
| 采集与全文质量 | `05_COLLECTION_AND_FULLTEXT_QUALITY.md` |
| 信号与机会可信度 | `06_SIGNAL_AND_OPPORTUNITY_RELIABILITY.md` |
| 部署与迁移（含回滚） | `07_DEPLOYMENT_AND_MIGRATION.md` |
| 第二轮隔离池 | `08_GEMINI_ROUND2_ISOLATED_INTEGRATION.md` |
| 产品工作流与真实用户任务 | `09_PRODUCT_WORKFLOW_ACCEPTANCE.md` |
| 独立回归判定 | `10_INDEPENDENT_REGRESSION_REPORT.md` |
| 统一快照 | `11_RELEASE_SNAPSHOT_MANIFEST.json` |
| 已知限制 | `12_KNOWN_LIMITATIONS.md` |
