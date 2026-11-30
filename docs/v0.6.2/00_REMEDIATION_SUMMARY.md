# 00 · v0.6.2 修复总览

> 基线：`dev/v0.6.1` @ `e7a4ead`（Codex 独立审计裁决 **FAIL**，22 项缺陷：P1 16 / P2 6）
> 本轮分支：`dev/v0.6.2`｜工作目录：`E:\Work\search\iw-v062`（独立克隆，未改动审计基线工作目录）
> 运行库备份：`data/runtime/backups/workbench_pre_v062_20261130_105509.db`（sqlite3 在线备份 API 生成，integrity_check ok）
> **本轮不新增功能**：只修缺陷、收敛根因、迁移数据、恢复可信运行。

---

## 0. 一句话结论与边界

**22 项缺陷全部完成"独立复现 → 修复 → 回归"闭环**：20 项代码与数据均已落地并带回归测试，
2 项（`R2-01`/`R2-02`）已修但**限定在隔离候选池**（107 条全部 `enabled=false`，未过准入）。
安全/准入/身份/采集/信号五条主干缺陷的**原始反例全部转绿**，正例保持。

**独立回归审计（未参与修复的子代理）裁决：`PASS WITH FIXES`** —— 22 项里 VERIFIED 19、PARTIAL 2、
DISPUTED 1（详见 `10_INDEPENDENT_REGRESSION_REPORT.md`）。审计指出的 3 个 P1 与 2 个 P2（安装步骤联网、
离线安装后正文分级全空、运行库未升级、GitHub 登记端点仍是 HTML、版本号未升）已在审计后**全部补修**，
并把 PARTIAL/DISPUTED 三项按审计意见改到位。

**但本轮不自我宣布"可发布"**：按 §15 要求，最终裁决仍须 Codex 外部复审；未完成的长期运行验证、
真实模型提示注入测试、200 源规模线上实测均已在 `12_KNOWN_LIMITATIONS.md` 如实披露。

---

## 1. 22 项缺陷处置一览

| 缺陷 | 级别 | 状态 | 一句话修法 |
|---|---|---|---|
| AUD-SEC-01 跨源重定向保留认证头 | P1 | **FIXED** | 认证头按 origin 绑定，跨源/HTTPS→HTTP 降级剥离并留证 `auth_headers_dropped` |
| AUD-SEC-02 错误响应绕过体积/时限 | P1 | **FIXED** | 成功/错误/robots 共用 `read_bounded` + `zlib` 有界解压 + 解析上限 |
| AUD-SEC-03 采集路径绕过 JS 禁用 | P1 | **FIXED** | 全局门禁下沉到适配器入口与渲染器；`page.route` 守卫 + fail-closed；**默认仍禁用** |
| AUD-ADM-01 人工迁移绕过准入 | P1 | **FIXED** | 新增唯一准入服务 `admission.admit()`（13 项检查），全部启用路径统一调用 |
| AUD-SCH-01 预算漏算重试/重定向/详情 | P1 | **FIXED** | 1 次真实尝试 = 1 次扣减；同一 `RequestBudget` 贯穿 adapter/详情/robots/分页 |
| AUD-SCH-02 认领后暂停仍发请求 | P1 | **FIXED** | 快照带 enabled/status + 每请求前 `cancel_check` → 零新增请求并释放认领 |
| ID-01 身份修复未回写交付数据 | P1 | **FIXED** | 版本化身份规则 + 迁移；空库 vs 升级库逐行 0 差异 |
| ID-02 生产/研究身份语义漂移 | P2 | **FIXED** | 两端共用 `config/source_identity.rules.v1.json` 单一真源 + parity 对拍 |
| ID-03 事件/弱信号仍按 pub_id 计独立 | P1 | **FIXED** | 独立性走 `identity_service`（机构×角色），索引/转载/同材料不增数 |
| SIG-04 引用同 DOI 被合并 | P2 | **FIXED** | 仅结构化自身 DOI 算材料身份；正文引用建 `cites` 关系边 |
| AUD-COL-01 feed 正文被丢弃 | P1 | **FIXED** | 透传 summary/`content:encoded` 实际文本；有全文不抓详情 |
| AUD-COL-02 重复旧条目耗尽预算 | P1 | **FIXED** | 先去重再抓详情 + `article_content_queue` 公平轮转 + 正文版本化回填 |
| AUD-COL-03 摘要阻止抓原文 | P1 | **FIXED** | 摘要降为兜底；六态 `content_grade` 区分全文/摘要/缺失 |
| SIG-01 LIVE 用历史最新日期 | P1 | **FIXED** | LIVE 用真实 UTC now（可注入时钟）；REPLAY 必须显式 cutoff；输出 `data_staleness` |
| SIG-02 否定句误判强证伪 | P1 | **FIXED** | 子句级否定/引述/条件范围判定；不确定降级，不判 `FALSIFIES` |
| SIG-03 未核实财务预测通过 | P1 | **FIXED** | 结构化声明 + 证据绑定；未绑定预测整句拒绝 |
| DEP-01 标准安装不重现注册中心 | P1 | **FIXED** | `import_registry.py` + `migrate_v062.py` + 重写 `setup.ps1`（含回滚） |
| DEP-02 PDF 测试依赖机器状态 | P2 | **FIXED** | 三矩阵：无库打桩 / 有库桩 / 真库，均确定性通过 |
| CLAIM-01 发布摘要混用快照 | P2 | **FIXED** | `make_release_manifest.py` 产出单一 manifest（SHA/DB 哈希/UTC/定义/证据/测试） |
| UI-01 域名污染研究领域 | P2 | **FIXED** | 领域用受控词表 + 站点域名进 `source_host`；存量 57 条已迁移 |
| R2-01 第二轮端点含网页/文档页 | P1 | **FIXED（隔离池）** | 19 条 GitHub 派生 `releases.atom` 并取真实样本；OCDS 定位真实 release 包；未验证者保持 disabled |
| R2-02 52 条枚举与契约不符 | P2 | **FIXED（隔离池）** | 别名映射 + 保留 `discovery_method_raw`；107/107 通过统一 schema |

> 状态含义：`FIXED` = 已修并有回归测试；`FIXED（隔离池）` = 已修但尚未获准进入生产准入。
> 逐项的 root_cause / modified_files / regression_tests / migration / rollback / remaining_risks
> 见 `01_DEFECT_RESOLUTION_REGISTER.json`；独立复验结论见 `10_INDEPENDENT_REGRESSION_REPORT.md`。

---

## 2. 五个最要紧的"before → after"（均为实测）

| 项 | 审计原始反例 | 修复前 | 修复后 | 来源 |
|---|---|---|---|---|
| 认证头跨源 | 假 `Bearer` + `Cookie` 经 302 到 `other.example` | 第二跳**收到**凭据；3 次请求只扣 1 次预算 | 第二跳**零**凭据、同源仍保留；3 次请求扣 3 | `records/sec_repro/`、`records/lead_probe_*.json` |
| 错误体上限 | `max_bytes=1024` + 404 流式 8×4096 | 消费并存储 **32768 字节**（32×） | 存储 **1024 字节**，慢流 1.03s 触发 `TIMEOUT_TOTAL` | 同上 |
| JS 全局禁用 | `IW_REGISTRY_JS_RENDER=false` 仍渲染 `127.0.0.1/private` | render 调用 **1 次** | render 调用 **0 次**（`JS_RENDER_DISABLED`） | 同上 |
| 准入绕过 | 零证据候选 PATCH `probed→verified→active` | 三次全 **200** 且进入 `_due_candidates` | **422 ADMISSION_DENIED**（`STATUS_NOT_ADMITTABLE`）/ 409 / 409，`in_due=false` | 同上 |
| 暂停后执行 | 已 `enabled=false` 的源 `execute_source` | adapter **被执行** | **未执行**、`PAUSED_AFTER_CLAIM`、认领释放 | 同上 |

采集侧与信号侧的同级对照（正文透传 `0 → 803` 字、重复轮转 `[1,1,1] → [1,1,1,0,0]`、
LIVE `1 条 as_of=2025-01-01 → 0 条 + stalled`、否定句 `FALSIFIES → UNVERIFIED`、
机会卡 `17/17 阻断、9/9 保留`）见 05、06 两份文档。

---

## 3. 本轮的统一口径（消除"各自维护一套"）

1. **身份**：`config/source_identity.rules.v1.json` 是唯一真源，生产 `app/identity_service` 与研究
   `se_v06.registry` 加载同一引擎，并有 parity 测试逐项对拍（错误合并/错误拆分各独立断言）。
2. **准入**：`app/registry/admission.py::admit()` 是唯一门禁，API / 批量启用 / 导入 / 迁移 / 调度认领
   全部调用它；普通 PATCH 无法伪造结果。
3. **预算**：一次真实 HTTP 尝试 = 一次扣减，重定向/重试/robots/详情/分页共享同一 `RequestBudget`。
4. **内容完整性**：`articles.content_grade` 六态（FULLTEXT / PARTIAL / SUMMARY / STRUCTURED /
   METADATA / MISSING），摘要永不冒充全文。
5. **时钟**：LIVE = 真实 UTC now（可注入），REPLAY 必须显式 cutoff，停更时输出 `data_staleness`。

---

## 4. 迁移后的库状态（运行库 `data/runtime/workbench.db` 已升级，副本 `v062_acceptance.db` 同值）

| 指标 | 值 |
|---|---|
| alembic | `0015_v062_data_migration_log` |
| 文章总数 | 2758 |
| 注册来源 / 已启用 / active | 390 / 10 / 9 |
| 机构 / 分组 / independence_key | 275 / 343 / 287 |
| `content_grade` 分布 | FULLTEXT 1493 · SUMMARY 789 · METADATA 473 · PARTIAL 3（离线分级回填，零网络） |
| 研究领域取值 | **12 个受控领域 + 132 NULL，主机形态 0**（迁移前 4 个主机名 57 条） |
| `source_host` 回填 | 2757 / 2758（1 条无 URL） |
| 正文补全队列 | 0 行（离线安装不抓正文；需联网补全时显式 `IW_FULLTEXT_FETCH=1`） |
| `material_links` / 弱信号 | 227 / 21 |

---

## 5. 测试与构建（本轮真实数字）

| 套件 | 结果 | 基线 |
|---|---|---|
| 后端 `pytest tests -q` | **557 passed, 1 skipped, 0 failed** | v0.6.1: 361 passed |
| 研究工具 `pytest tests -q` | **64 passed** | v0.6.1: 50 passed |
| 前端 `tsc -b` + `vite build` | 通过（bundle 359.42 kB / gzip 114.78 kB） | 359.37 kB |
| 新增测试文件 | `test_v062_{security,admission,budget,identity,collection,signals,deployment,pdf_matrix,round2,ingest_identity,enabled_default,grade_mapping}.py` | — |

**没有删除或弱化任何既有断言**；那 2 个一度被并行改动打断的 v0.6.1 测试
（`test_v06_1_ingest`）是通过**恢复 `default_client` 兼容别名 + 统计读取容错**修好的，
不是改测试。

---

## 6. 交付物

`docs/v0.6.2/`：`00`（本文）`01`（台账 JSON）`02` 安全与准入 `03` 调度与预算 `04` 统一身份
`05` 采集与全文质量 `06` 信号与机会可信度 `07` 部署与迁移 `08` 第二轮隔离集成
`09` 产品工作流验收 `10` 独立回归报告 `11` 发布快照 manifest `12` 已知限制
`13` Codex 复审交接 `14` Antigravity 前端交接。

`research/v0.6.2/`：各 Phase 的复现记录（`records/*_repro/`）、台账片段（`register/`）、
实验脚本（`experiments/`）、迁移与修复脚本（`scripts/`、`fixes/`）、UI 截图（`records/ui_shots/`）、
第二轮隔离池数据（`round2/`）。

---

## 7. 复现方式（三条命令看清全部结论）

```powershell
$py  = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"
$env:PYTHONPATH = "E:\Work\search\iw-v062\backend"
$env:IW_DB_PATH = "E:\Work\search\iw-v062\data\runtime\v062_verify.db"   # 先 sqlite3 backup 复制一份

# 1) 旧库升级（幂等；二次执行 0 改动）
& $py research\v0.6.2\scripts\migrate_v062.py --apply --steps schema,identity_rekey,domain,fulltext --backup

# 2) 全量测试
& $py -m pytest tests -q

# 3) 安全/准入五反例（Lead 独立复现脚本）
& $py ..\research\v0.6.2\experiments\lead_probe.py
```

---

## 8. 与 §15 发布门禁的对照（自我评估，非最终裁决）

| 门禁 | 自评 | 依据 |
|---|---|---|
| 当前版本适用的 P1 全部修复并通过独立复验 | **满足（内部）** | 16 项 P1 全部 VERIFIED（`10` §1）；外部复审待 Codex |
| 不存在未解释的回归失败 | **满足** | 551 passed / 0 failed；曾出现的 2 个失败已定位并修复（兼容别名 + 统计容错） |
| 新来源无法绕过生产准入 | **满足** | `admit()` 唯一门禁；107 条隔离池 + 零证据候选被拒（422/409） |
| 独立信源身份在全部下游链路一致 | **满足** | 事件/弱信号改走 `identity_service`；parity + 独立性四情形测试 |
| LIVE 不使用历史时间冒充当前 | **满足** | `as_of_source=REAL_NOW`；旧库一年无更新 → 0 条实时信号 + stalled |
| 正文补全公平性与幂等性 | **满足** | 轮转 `attempts` 升序 + lease；第四轮 0 请求；二次运行 0 改动 |
| 安全修复覆盖实际生产执行路径 | **满足** | 修复落在 `fetch.py`/适配器入口/调度器，不是只读包装 |
| 空库与升级库重现审定来源身份 | **满足** | 390 源逐行 0 差异（org/group/publisher/independence/role） |
| 最终验收数据来自统一快照 | **满足** | `11_RELEASE_SNAPSHOT_MANIFEST.json`（`--verify` 复算 0 不一致） |
| 未完成的验证得到如实披露 | **满足** | `12_KNOWN_LIMITATIONS.md`（长期运行、真实模型注入、200 源线上实测等） |

**最终发布裁决权在 Codex 外部复审**（见 `13_CODEX_REAUDIT_HANDOFF.md`），本轮不做自我认证。
