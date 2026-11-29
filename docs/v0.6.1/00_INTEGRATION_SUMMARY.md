# 00 · v0.6.1 集成总览：把外部研究成果变成可运行、可追溯、可回滚的采集能力

> 分支：`dev/v0.6.1`（基于 `dev/v0.5` → `dev/v0.6`）
> 时间：2026-11-29
> 一句话结论：**外部 251 条候选 → 真实验证 51% 可用 → 融合去重成 390 条统一登记表 →
> 首批启用 10 个已证实的来源 → 真实采到 187 条新材料并走完事件与弱信号链路。**
> 过程中修掉 1 个"入库但不可用"的隐蔽缺陷与 1 个"默认全开"的安全缺陷，全部留痕。

---

## 0. 最终数字（本轮报告的六个数）

| 指标 | 数字 | 出处 |
|---|---|---|
| **候选来源总数** | **392**（Gemini 251 + 自建 141） | `02_SCHEMA_MAPPING_AND_DEDUPLICATION.md` §8 |
| **去重后来源数** | **390**（跨库端点完全相同的仅 1 对，另 1 组 provider 内部同页合并） | `fusion/out/fusion_stats.json` |
| **实际验证数** | **251 / 251 全部发起真实请求**（自建 141 沿用 v0.6 两轮实测） | `records/gemini_live_probe.jsonl` |
| **样本解析成功数** | **128 / 251 = 51.0%**（加自建 75 → 全库 verified 203） | `records/stage_c_final.json`、`stage_g_final_numbers.json` |
| **独立机构数（primary）** | **242**（390 源 → 275 机构 → 242 独立；膨胀比 1.61，为上界，保守读法 240） |
| **实际启用数** | **10**（首批核心，全部有 L4 证据） | `records/admission_log.jsonl` |
| **实际采集入库材料数** | **187 条新材料**（v0.6 基线之后新增） | `records/stage_g_final_numbers.json` |
| **失败及受限** | 需换端点 80 / 需适配器 39 / 需配置 15 / 受限 36 / 不可用 35（按 251 条外部来源口径，见 06 §1） | `records/admission_batches.json` |

---

## 1. 这一轮到底做了什么（按 Stage）

| Stage | 动作 | 关键产出 | 对应文档 |
|---|---|---|---|
| **A** | 审计 Gemini 交付的 10 份文件、251 条记录、44 个字段 | 659 条问题；**未发现伪造，但发现系统性缺陷**（`09` 是 `00` 的复制件、`source_group_id` 语义错误、评分饱和、4 条第三方站冒充官方） | `01_GEMINI_DELIVERY_AUDIT.md` |
| **B** | 建立字段映射与身份融合（不拼接） | 390 条统一登记表；**0 字段静默丢失**；424 条身份冲突进人工队列（95 行） | `02_SCHEMA_MAPPING_AND_DEDUPLICATION.md` |
| **C** | 用 v0.6 工具对 251 条做真实网络验证 | L1 89.6% / L2 77.3% / L3 66.5% / **L4 51.0%**；端点修正额外救回 19 个源 | `03_LIVE_SOURCE_VALIDATION.md` |
| **D** | 补齐高价值适配器 | 新增 SDMX（真实 ECB/Eurostat 样本）、GitHub Releases、更新日志差分；`json_generic` 补 7 处缺口 | `04_ADAPTER_IMPROVEMENTS.md` |
| **E** | 生产安全与质量门禁 | IP 钉扎消除 DNS TOCTOU、总 deadline、MIME 校验、密钥脱敏、分批提交、独立性守卫、**导入默认关闭** | `05_SECURITY_AND_QUALITY_GATES.md` |
| **F** | 分批准入 | 核心 50（Tier1 10 + Tier2 40）、需配置 25、受限 36；**默认全关**，首批只开 10 个 | `06_CORE_SUBSCRIPTION_CATALOG.md` |
| **G** | 真实端到端验收 | 采集 187 条新材料 → 事件 38 → 弱信号"新增 0、更新 20" → 前端 5/5 PASS | `07_END_TO_END_ACCEPTANCE.md` |

---

## 2. 五个必须说清楚的判断

### 2.1 为什么"验了 251 条只有 51% 可用"不是坏消息
Gemini 的交付里有 **62 条把仓库主页/文档页当成了 API 端点**、**27 条声称 RSS/ATOM 但实测不是 feed**、
**9 条 robots 明确禁止**、**22 条 403（需要 key 或出口被封）**。
这些不是"我们采不到"，而是"清单本身需要被验证"——**验证的价值就在于把 390 条里哪些能真的跑起来算清楚**。

### 2.2 为什么不用 Gemini 的 `source_group_id` 做独立性合并
审计实测：37 个多记录组里 **24 组跨 publisher、14 组跨国家**；`grp_research_funding` 甚至把
NSF/NIH/CORDIS/UKRI/NSFC/KAKEN 六家不同机构合并成一个"组"。
照它的口径去重，会**把 24 组独立来源错误合并**，直接摧毁弱信号所需的独立信源计数。
因此它被降级为 `provider_group_hint`，独立性一律按我方"primary 机构"口径重算。

### 2.3 为什么核心只有 50 个、首批只开 10 个
- 核心的硬条件：`status=verified`（有程序化 L4 证据）+ `publisher_role=primary` +
  端点是结构化通道或带日期的栏目页 + 非索引/聚合 + 免认证；
- **文档页、GitHub 仓库页、单篇文章一律不进核心**（它们"能抓一次"，但不是"可持续轮询的发布流"）；
- 首批 10 个里 **4 个来自 Gemini**（PostgreSQL RSS / UK CMA Atom / IETF JSON / UK MHRA Atom），
  用于证明"外部交付的源确实能进生产线"，而不是只采自建源。

### 2.4 本轮修掉的两个真实缺陷（不掩盖）
1. **入库但不可用**：第一轮采集落了 167 条材料，`clean_content` 全为 0（Atom 无 `<content>`、RSS 无摘要）。
   下游聚类因"正文不足"直接跳过它们。修复：`ingest_bridge._prepare_body` 增加**受预算约束的详情页兜底**，
   重采后 167 条中 47 条带正文（随后 IETF 映射补 20 条，共 187/52）（Carbon Brief 均值 18,554 字符）。
2. **默认全开**：`registry_sources.enabled` 的服务端默认值是 1，导致导入后 **390/390 全是 enabled=1**，
   与"全部候选默认关闭"的要求直接冲突。修复：导入时显式 `enabled=False` + `enable_batch.py --reset`（实测归零）。

### 2.5 没证明的事
单次探测 ≠ 长期稳定（`lts_stable` 恒 null）；只启用 10 个源，200+ 规模的行为仍来自 v0.6 仿真；
Tier2 40 个只有单次探测证据；正文覆盖 47/167 受预算上限约束。详见 `08_KNOWN_LIMITATIONS.md`。

---

## 3. 交付物清单

**文档（`docs/v0.6.1/`）**

| 文件 | 内容 |
|---|---|
| `00_INTEGRATION_SUMMARY.md` | 本文 |
| `01_GEMINI_DELIVERY_AUDIT.md` | Stage A：外部交付质量审计（43 KB） |
| `02_SCHEMA_MAPPING_AND_DEDUPLICATION.md` | Stage B：字段映射全表 + 身份解析 + 去重（39 KB） |
| `03_LIVE_SOURCE_VALIDATION.md` | Stage C：251 条真实网络验证 |
| `04_ADAPTER_IMPROVEMENTS.md` | Stage D：适配器补齐（SDMX / GitHub Releases / changelog diff） |
| `05_SECURITY_AND_QUALITY_GATES.md` | Stage E：安全加固与门禁 |
| `06_CORE_SUBSCRIPTION_CATALOG.md` | Stage F：核心订阅目录 + 分批准入手册 |
| `07_END_TO_END_ACCEPTANCE.md` | Stage G：真实端到端验收 |
| `08_KNOWN_LIMITATIONS.md` | 已知限制与遗留 |
| `09_CODEX_AUDIT_HANDOFF.md` | 独立审计裁决与修复清单 |

**数据与记录（`research/v0.6.1/`）**

| 路径 | 内容 |
|---|---|
| `gemini_raw/` | 原始交付 10 份 + `HASHES.sha256`（逐文件 SHA-256） |
| `gemini_audit/` | `audit_report.json`、`issues.jsonl`(659)、`duplicates.json`、`core45_analysis.json` |
| `fusion/` | `fuse.py`、`mapping_spec.json`、`out/merged_registry.json`、`with_probes.json`、`review_queue.csv` |
| `records/` | 全部真实探测记录、准入分批、核心目录、E2E 运行记录、最终数字 |
| `adapter_samples/` | SDMX/atom 真实样本 + `requests.jsonl`（请求台账） |
| `*.py` | 14 个可复现脚本（验证/融合/准入/启用/E2E/清理） |

**代码（`backend/`）**

- 新增：`adapters/{sdmx,github_releases,changelog_diff}.py`、`registry/{guards,ingest_bridge}.py`
- 强化：`adapters/{json_generic,html,map}.py`、`registry/{fetch,probe_service,import_service,service}.py`、
  `scheduler/registry_runner.py`
- 测试：`tests/test_v06_1_{adapters,security,ingest}.py`（**+55 例**，全量 **355 passed**）

---

## 4. 数据库迁移与回滚

**迁移**：本轮**没有新增表结构**。唯一的结构性变更是 schema 描述扩展：

- `docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json` 增加 4 个溯源字段
  （`provenance` / `provider_group_hint` / `provider_payload` / `provider_identity`），全部**可选**，
  向后兼容 v0.6 的 141 条记录。
- 数据变更（全部可逆）：
  1. 导入 390 条登记表（新增 249、更新 2）；
  2. `registry_sources.enabled` 全部置 0（`enable_batch.py --reset`），再启 10 个；
  3. 167 条新材料 + 207 条 `material_links`；
  4. `registry_sources.notes` 追加 `provenance={...}`（390 条，纯追加，不改历史字段）。

**回滚**（三步，均为幂等）：

```powershell
# 1) 关闭全部来源（停止产生新的采集请求）
& $py research/v0.6.1/enable_batch.py --reset

# 2) 数据库整体回退到 v0.6 末态（备份在执行前已生成）
Copy-Item data/runtime/backups/workbench_pre_v061_20261129_200448.db data/runtime/workbench.db

# 3) 代码回退（v0.6.1 的提交都在 dev/v0.6.1，不合并 main）
git checkout dev/v0.6
```

> 注意：回滚 DB 会丢弃 167 条新材料与 10 个源的启用状态；`gemini_raw/`、`records/`、`docs/v0.6.1/`
> 是纯文件产物，回滚代码不会删除它们，审计线索保留。

---

## 5. 运维手册（三条命令）

```powershell
$py = "E:\Work\search\information-workbench\.venv\Scripts\python.exe"

# 看状态：哪些源开着、多少材料
& $py research/v0.6.1/enable_batch.py --status

# 放第二批（Tier2 40 个核心源）
& $py research/v0.6.1/enable_batch.py --batch core_tier2

# 随时回到安全态
& $py research/v0.6.1/enable_batch.py --reset
```

**红线**：本服务无账号体系，仅限可信本机使用；不得暴露公网；不得为凑数启用未验证来源。

---

## 6. 与前序版本的关系

| 版本 | 内容 | 关系 |
|---|---|---|
| v0.5 | 采集/事件/弱信号/前端全套基线 | **未改动其数据模型与前端设计**；355 个测试全绿 |
| v0.6 | 信源注册中心（390→当时 141 条）、五级探测、健康/漂移、调度 v2 | 本轮在其上加"外部来源融合 + 真实准入 + 材料入库" |
| v0.6.1 | 外部 251 条接入、融合去重、真实验证、适配器补齐、安全加固、分批准入、端到端 | 本文 |

**未合并 main，未强推**；`dev/v0.6.1` 独立分支。
