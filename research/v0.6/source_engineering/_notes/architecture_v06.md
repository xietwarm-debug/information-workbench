# Information Workbench v0.6 · 信源治理架构设计（实现级）

> 仓库：`E:\Work\search\information-workbench` · 分支：`research/v0.6-source-engineering`（只读审阅）
> 角色：ARCHITECT（只做设计，未修改任何代码文件；本文件是唯一产出）
> 依据：`_notes/audit_A1_collectors_model.md`、`_notes/audit_A2_extraction_quality.md`、`_notes/audit_A3_scheduler_signals_identity.md`；
> `docs/v0.6/source_engineering/01_SOURCE_VALIDATION_METHODOLOGY.md`、`04_SOURCE_IDENTITY_AND_GOVERNANCE.md`、`06_SOURCE_REGISTRY_SCHEMA.json`；
> 可运行参考实现 `research/v0.6/source_engineering/src/se_v06/`。
> 本文所有 `file:line` 均已用 `read`/`grep` 核对存在；新文件路径标注为「新建」。

---

## 0. 结论摘要（先看这六条）

1. **不新建 publishers_v2**：`publisher / channel / endpoint` 是 Phase-1 只读镜像（`backend/app/models.py:5-8`），且被 `articles.pub_id`、`event_articles`、`evidence_discoveries` 以裸字符串引用，**新增平行表会分裂既有外键**。v0.6 在 `publisher` 上以 `runtime_*` 前缀新增运行时列（沿用 `models.py:5-8` 自述的“runtime_* 前缀字段”约定），并新增独立的 `organizations` 表承载机构层。
2. **`registry_sources` 是新表，不与 `endpoint` 合并**：`endpoint` 的唯一键是 `(url, kind)`（`models.py:138`）且 `status` 为不可改写的 Phase-1 事实（`models.py:118-119`）；而 v0.6 需要 8 态状态机、五级探测、质量分、`next_run_at`、退避与熔断。二者以 `legacy_ep_id` 建立 1:1 可选关联，**采集仍然通过 `ep_id` 落到既有 `articles / collection_jobs`**。
3. **独立性计数的唯一改动点是 `backend/app/events/source_identity.py` 的 `publisher_key_of()`（`source_identity.py:220-230`）**，改为优先读 `publisher.runtime_independence_key`，并在 `compute_event_counts()`（`source_identity.py:291-391`）里**影子写**一份新口径，验证期后再切换读者。
4. **调度器不新增 job**：`collect_due` 的 job id / 触发器 / `max_instances=1` 全部保留（`backend/app/scheduler/runner.py:95-108,328-333,361-362`），只把选源实现从 `collector_runner.due_subscriptions()`（`backend/app/services/collector_runner.py:359-376` 的 `sorted(ids)` 饥饿方案）替换为 `registry.health_service.claim_due()` 的**优先级 + `next_run_at` + 原子认领**方案。
5. **不新建第二套正文/日期瀑布**：`processing/extract.py`（L1–L8）与 `research/date_extractor.py`（8 级）是 v0.5 已验证并被打分链路依赖的实现（`extract.py:60-70` 的 `ExtractResult` 语义被 `collector_runner.py:259` 与 `api/workspace.py:192-194` 消费），v0.6 只把 `se_v06` 的**质量指纹、编码判定链、PDF 抽取**补进这两处，不替换门面。
6. **HTTP 层收敛为一套**：新建 `backend/app/registry/fetch.py`，把 `se_v06/safety.py` + `se_v06/fetch.py` 的限速/重试/逐跳 SSRF 与仓内 `collectors/http.py:59-87` 的既有校验合并；旧 `http.py` 保留为薄适配器以免 `rss.py/html_list.py/api_adapters.py` 立刻断链。

---

## 1. 现状约束清单（v0.6 绝对不能破坏的东西）

### 1.1 数据层硬契约

| # | 契约 | 定义位置 | 被谁消费 | 破坏方式 | 守卫 |
|---|---|---|---|---|---|
| C1 | `articles.source_identity` / `source_identity_kind` | `models.py:226-227`；索引 `migrations/versions/0007_research.py:302` | `events/source_identity.py:206-217`、`signals/detector.py:464` | 改名/改语义 → 弱信号的 `mat_key` 退化 | 只允许**追加**取值前缀，不新增列替代 |
| C2 | `articles.duplicate_of`（自关联 id） | `models.py:232` | `collector_runner.py:276-281`；`detector.py:434-437`（G1 门禁） | 改成 UUID 或外键到新表 → G1 静默失效 | v0.6 只通过新表 `material_links` 并存，`duplicate_of` 仍由 `dedup.py:50-74` 写 |
| C3 | `articles.relation_group` | `models.py:233` | `dedup.py:77-98`；前端文章卡片 `api/common.py:62` | 同上 | 不触碰 |
| C4 | `events.independent_source_count`（另有 `primary_material_count` / `verified_evidence_count`） | `event_models.py:52-54` | `cluster.py:488,496,528`（重要性 +2.5/源，上限 8；`>=2` → DEVELOPING）、`events/dossier.py:115-116`（`CORROBORATED`） | 直接改口径而不留影子列 → 无法回归对比、事件等级整体漂移 | 新增 `events.independence_shadow` + `events.independence_mode` 两列做影子计数 |
| C5 | `events.parent_event_id` / `series_key` | `event_models.py:62-63` | 事件系列化 | 冲突 | 不触碰 |
| C6 | 引文核验字段：`evidence_discoveries.raw_quote / quote_match_kind / quote_verified / char_start / char_end` | `research_models.py:220-224` | `research/quote_verifier.py`（红线 `snippet == article_text[char_start:char_end]`）；`events/source_identity.py:313-321`（`verified_evidence_count`） | **任何改动 `articles.clean_content` 的截断/清洗顺序都会让 `char_start/char_end` 失准** | 采集侧禁止改 `clean_content` 生成路径；新适配器必须输出同长度语义的文本 |
| C7 | `evidence_discoveries.independence_group` / `is_independent` | `research_models.py:230-231` | 研究缺口的独立性判定 | 改口径 → 研究链路与事件链路口径分裂 | v0.6 只**读**这两个字段，不写 |
| C8 | 预算台账 `budget_ledger`（`reservation_id / reserved / actual / released / confirmed / settled / ok`） | `research/budget.py:60-77`；模型 `research_models.py:321` | `budget.reserve/settle/reconcile_unsettled`（`budget.py:115-407`） | 新增采集侧计费时复用同名表却换语义 → 台账对账错乱 | 采集侧**不写** `budget_ledger`；v0.6 请求预算只计入 `probe_runs.attempts` 与 `collection_jobs.detail` |
| C9 | 任务断点/恢复：`search_tasks.status`、`claim_next()`（`BEGIN IMMEDIATE`）、`recover_after_restart()` | `research_models.py:73`；`research/tasks.py:169,186,259` | 研究 worker（`runner.py:241-253`） | 抢同一把 SQLite 写锁或用不同认领协议 → 双跑 | v0.6 的 `claim_due()` **复制**同一 `BEGIN IMMEDIATE` + 认领列模式 |
| C10 | `endpoint.etag / last_modified / cursor` | `models.py:132-134` | `collector_runner.py:214-219` 写、`:177-180` 读 | 迁到新表却不回写 → 增量采集退化（每次都全量） | 新表字段为**镜像**，写回时**双写** `endpoint` 同名列 |
| C11 | `endpoint_status_history`（每次运行一行） | `models.py:345-352` | `collector_runner.py:80-81` | 停写 → 面板历史断档 | v0.6 新增 `source_status_history` 只记录**状态迁移**，旧表继续写 |
| C12 | `collection_jobs`（`error_type` 为自由字符串） | `models.py:323-342` | `api/workspace.py:122-142`（`/jobs`）、`pages/Collect.tsx` | 把 `error_type` 改成枚举列 → 旧行不合法 | 保持 `String(40)`；枚举只在应用层新增校验 |

### 1.2 前端已消费的 API 契约（不得改路径、不得删字段）

| 路径 | 定义 | 前端引用 | v0.6 处置 |
|---|---|---|---|
| `GET /api/v1/publishers`、`/publishers/{pub_id}` | `api/sources.py:33,82` | `frontend/src/api.ts:60-61` | 保留；**只允许新增** `runtime_org_id / runtime_role / runtime_quality_*` 等字段 |
| `GET /api/v1/channels` | `api/sources.py:146` | `api.ts:62` | 保留；v0.6 渠道从 `/registry/sources/{id}` 返回，不复用此端点 |
| `GET /api/v1/endpoints` | `api/sources.py:183` | `api.ts:63` | 保留；`collection_state` 枚举不变（`api/sources.py:16-17`），值域也不扩充 |
| `GET/POST/PATCH/DELETE /subscriptions`、`POST /subscriptions/{id}/collect`、`POST /endpoints/{ep_id}/collect` | `api/sources.py:220-320` | `api.ts:65-75` | 全部保留。`Subscription` 仍是“是否采集”的开关与频率来源，v0.6 的 `registry_sources` 只加不替 |
| `GET /api/v1/sources/facets` | `api/sources.py:323` | `api.ts:64` | 保留；新增 `registry` 分面走新端点 |
| `GET /api/v1/health` | `api/system.py:29-69`（含 `counts`、`scheduler` 完整 job 列表） | `api.ts:149` | **job id 列表必须不变**，这是“不新增 APScheduler job”的直接理由 |
| `GET /api/v1/jobs` | `api/workspace.py:122-142` | `api.ts:79` | 保留字段名 `fetched/new_articles/duplicates/extracted/error_type` |
| `GET /api/v1/collections/status`、`/health/endpoints`、`POST /collections/run` | `api/workspace.py:145,232,212` | `api.ts:76-78` | 保留（v0.6 的等价物在 `/registry/health/*`，旧端点降级为视图层转调） |
| `POST /api/v1/registry/import`（新） | 本文 §7 | — | 前端新增页 `Registry.tsx / ImportWizard.tsx` |

前端对状态字段的具体依赖：`pages/Sources.tsx:99` 读 `e.collection_state`、`:457` 走 `endpointStatusMeta(e.collection_state)` —— 说明 `COLLECTION_STATES`（`api/sources.py:16-17`）是**封闭枚举**，v0.6 的健康状态**不得**塞进 `collection_state`，必须落在新字段/新端点。

### 1.3 `create_all()` + ALTER 兼容模式（必须延续）

- `internal/schema.py:99-103`：`Base.metadata.create_all(engine)` → 建 FTS5 → `ensure_v042_columns()`。
- `internal/schema.py:46-96`：`ensure_v042_columns()` 用 `sqlite_master` + `PRAGMA table_info` 做**幂等** `ALTER TABLE ... ADD COLUMN`，并跳过不存在的表。
- 启动调用链：`main.py:71-78`（`create_all()` → `ensure_defaults()` → `start_scheduler()`）。
- 结论：**新表靠 `create_all()` 自动出现在新库与测试库；老库靠 Alembic 0011；两者之间由 `ensure_v06_columns()` 兜底**。三处都必须“只增不改”。测试库里 `conftest.py` 走 `create_all()`，所以新模型必须在 `models.py` 末尾以 `from . import registry.models` 方式注册到 `Base.metadata`（照 `models.py:504-510` 的既有写法）。

---

## 2. v0.6 数据模型增量

### 2.1 复用还是新增：逐项决策

| 实体 | 决策 | 理由（含 file:line） |
|---|---|---|
| 机构（organization） | **新增表 `organizations`** | `Publisher` 无 parent 字段（`models.py:32-66` 全字段已读），`PublisherAlias`（`models.py:423-430`）只能记别名不能建层级；而 04 文档 §1 要求 org 层参与信号级独立性计数 |
| 发布主体（publisher） | **扩展既有 `publisher` 表（ALTER 加列）**，不建 `publishers_v2` | `channel.pub_id` 是 FK（`models.py:72-73`），`subscription.pub_id`/`articles.pub_id` 是裸列 —— 建平行表会逼出双写与历史行回填，风险大于收益 |
| 采集入口（source） | **新增 `registry_sources`**，与 `endpoint` 1:1 可选关联 | `endpoint.status` 是 Phase-1 不可改写事实（`models.py:118-119`）；`uq_endpoint_url_kind`（`models.py:138`）无法表达“同 URL 两种接入方式”，也没有 `next_run_at`/熔断/质量分 |
| 通道（channel） | **新增 `registry_channels`** | `Channel.tier` 为 `NOT NULL`（`models.py:79`），`registry` 的渠道可以是“探测期派生、无 tier”的 |
| 分组（source group） | **新增 `source_groups` + `source_group_members`** | 04 文档 §5 的 R1–R5 需要“候选→人工确认→留痕”，仓内无任何分组实体（A1 §2.2） |
| 材料（material） | **新增 `material_links`（跨源去重边），不建 `materials_v2`** | 材料本体已经是 `articles`；`source_identity`（`models.py:226`）+ `duplicate_of`（`models.py:232`）已承载材料身份，另建 `materials_v2` 会切断 `quote_verified/char_start/char_end`（`research_models.py:220-224`）对 `articles.clean_content` 的引用 |
| 状态历史 | **新增 `source_status_history`** | `endpoint_status_history`（`models.py:345-352`）只记 `state`，无 `from→to`、无 actor、无迁移原因 |
| 订阅/调度 | **复用 `Subscription`**（采集开关）+ 新增 `registry_sources.next_run_at` | 前端 `PATCH /subscriptions/{id}`（`api/sources.py:283-295`）是手动恢复唯一入口（`collector_runner.py:84-91` 的自动停用只能这样解除） |

### 2.2 `pub_id = sha1(domain)` 的兼容处理（关键）

**事实**：`backend/app/research/sources.py:557` `pid = (pub_id or _sid("P", dom or pubname))[:16]`，其中 `_sid()` 为 `prefix + sha1("|".join(parts))[:10]`（`sources.py:517-518`）。即 **`pub_id` 的语义是“域名”，不是“机构”**（A3 §4.2）。实测后果：同一机构多域名 → 多个 `pub_id` → `independent_source_count` 虚高 1.58×（04 文档 §11）。

**v0.6 处理（三步，全部可回滚）**：

1. **绝不重算 `pub_id`**。v0.6 不修改 `sources.py:557` 的生成式；新建源仍写 legacy `pub_id`。原因：`articles.pub_id` 已有 2571 行历史值（A1 实测），改算法等于让新旧文章落在不同键上。
2. **在 `pub_id` 之上加一层**：`organizations.organization_id`（`org_` + base32）为权威机构键；`publisher.runtime_org_id` 指向它；`publisher.runtime_independence_key` = `organizations.independence_key`（默认 = `organization_id`）。一个 org 可覆盖多个 legacy domain（`organizations.extra_domains JSON`）。
3. **计数改读新键**：`events/source_identity.py:220-230` 的 `publisher_key_of()` 前置一个新分支（详见 §2.6）。当 `runtime_independence_key` 为空时**逐字退回** v0.5 的 `PUB:/DOM:/NAME:/AID:` 四级回退，保证“未回填的老库 = 今天的 v0.5 行为”。

不变量（写进 `service.reconcile_independence()`）：同一 `pub_id` 的所有 `registry_sources` 行，`independence_key` 必须与 `publisher.runtime_independence_key` 相等；不等即报 `IDENTITY_CONFLICT` 进复核队列，**绝不自动修**。

### 2.3 SQLAlchemy 表定义草案

> 约定：主键统一 `String`；时间统一 `DateTime`（UTC naive，与 `models.py:27-28` 的 `utcnow()` 一致）；枚举用 `String(n)` + 应用层白名单（**不建 SQL 枚举**，因为 SQLite 改枚举要重建表，违背 §1.3 的“只增不改”）；软删除统一 `soft_deleted BOOLEAN DEFAULT 0` + `deleted_at DateTime`。

```python
# backend/app/registry/models.py  （新建）
from sqlalchemy import (Boolean, DateTime, Float, ForeignKey, Index, Integer, JSON,
                        String, Text, UniqueConstraint, text)
from sqlalchemy.orm import Mapped, mapped_column
from ..db import Base
from ..models import utcnow


class Organization(Base):
    """机构层（六层身份最上层）。独立性计数的信号级口径 = 本表主键。"""
    __tablename__ = "organizations"
    organization_id: Mapped[str] = mapped_column(String(24), primary_key=True)   # org_<b32[16]>
    display_name: Mapped[str] = mapped_column(String(300), nullable=False)
    display_name_local: Mapped[str | None] = mapped_column(String(300))
    legal_form: Mapped[str | None] = mapped_column(String(40))
    country: Mapped[str | None] = mapped_column(String(2))
    lang: Mapped[str | None] = mapped_column(String(40))
    canonical_domain: Mapped[str] = mapped_column(String(120), nullable=False)
    extra_domains: Mapped[list | None] = mapped_column(JSON)      # 同机构其他域名（含 legacy domain）
    parent_organization_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="SET NULL"))
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)  # 默认 = organization_id
    role_summary: Mapped[dict | None] = mapped_column(JSON)        # {primary: 3, index: 1, ...}
    authority_base: Mapped[float | None] = mapped_column(Float)
    notes: Mapped[str | None] = mapped_column(Text)
    soft_deleted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("independence_key", name="uq_org_independence_key"),
        UniqueConstraint("canonical_domain", name="uq_org_canonical_domain"),
        Index("ix_org_parent", "parent_organization_id"),
        Index("ix_org_domain", "canonical_domain"),
    )
```

```python
class RegistrySource(Base):
    """采集入口（唯一可被调度的对象）。src_<b32[16]> 为 v0.6 主键。"""
    __tablename__ = "registry_sources"
    source_id: Mapped[str] = mapped_column(String(28), primary_key=True)
    # ---- legacy 锚点（与 v0.5 数据的唯一连接点）
    legacy_ep_id: Mapped[str | None] = mapped_column(
        ForeignKey("endpoint.ep_id", ondelete="SET NULL"))
    legacy_ch_id: Mapped[str | None] = mapped_column(String(16))
    legacy_pub_id: Mapped[str | None] = mapped_column(
        ForeignKey("publisher.pub_id", ondelete="SET NULL"))
    # ---- 身份六层
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="RESTRICT"), nullable=False)
    publisher_key: Mapped[str] = mapped_column(String(24), nullable=False)   # pub_<b32[16]>（非 FK）
    source_group_id: Mapped[str | None] = mapped_column(
        ForeignKey("source_groups.group_id", ondelete="SET NULL"))
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)  # 反范式，供计数
    role: Mapped[str] = mapped_column(String(12), nullable=False, server_default="primary")
    # primary / index / republisher / mirror / manual
    # ---- 接入描述
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(1000), nullable=False)
    endpoint_url_key: Mapped[str] = mapped_column(String(1000), nullable=False)  # service.url_key()
    endpoint_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    # rss/atom/json_api/xml_api/open_data/html_list/html_detail/pdf_doc/sitemap/js_render/calendar/email/manual_only
    adapter: Mapped[str] = mapped_column(String(40), nullable=False, server_default="feed_default")
    adapter_config: Mapped[dict | None] = mapped_column(JSON)
    alt_endpoints: Mapped[list | None] = mapped_column(JSON)
    observed_format: Mapped[str | None] = mapped_column(String(16))    # se_v06 detect 的 11 类
    access_mode: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unknown")
    # open/free_key/institutional/manual/blocked/unknown
    auth_ref: Mapped[str | None] = mapped_column(String(120))          # 只存环境变量名，不存明文
    languages: Mapped[list | None] = mapped_column(JSON)
    country: Mapped[str | None] = mapped_column(String(2))
    domain_category: Mapped[str | None] = mapped_column(String(24))
    # ---- 状态机 / 质量
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="candidate")
    # candidate/probed/verified/active/degraded/suspended/dead/retired
    status_changed_at: Mapped[datetime | None] = mapped_column(DateTime)
    quality_score: Mapped[float | None] = mapped_column(Float)
    quality_tier: Mapped[str | None] = mapped_column(String(1))         # A/B/C/D/E
    quality_dims: Mapped[dict | None] = mapped_column(JSON)
    legal: Mapped[dict | None] = mapped_column(JSON)                   # robots_status/terms_url/license
    rate_policy: Mapped[dict | None] = mapped_column(JSON)             # min_interval_s/recommended_poll
    # ---- 调度
    priority_class: Mapped[int] = mapped_column(Integer, nullable=False, server_default="100")
    poll_interval_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="360")
    schedule_rule: Mapped[dict | None] = mapped_column(JSON)           # {kind:interval|calendar,...}
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    claimed_at: Mapped[datetime | None] = mapped_column(DateTime)      # 原子认领标记
    claimed_by: Mapped[str | None] = mapped_column(String(40))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime)
    # ---- 增量头镜像（写回时双写 endpoint 同名列，见 C10）
    etag: Mapped[str | None] = mapped_column(String(300))
    last_modified: Mapped[str | None] = mapped_column(String(120))
    cursor: Mapped[str | None] = mapped_column(String(300))
    # ---- 运行参数
    request_budget_per_run: Mapped[int] = mapped_column(Integer, nullable=False, server_default="6")
    max_items: Mapped[int] = mapped_column(Integer, nullable=False, server_default="60")
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="1")
    soft_deleted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    created_by: Mapped[str | None] = mapped_column(String(40))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    __table_args__ = (
        UniqueConstraint("legacy_ep_id", name="uq_regsrc_legacy_ep"),          # SQLite 允许多个 NULL
        UniqueConstraint("endpoint_url_key", "endpoint_kind", name="uq_regsrc_url_kind"),
        Index("ix_regsrc_due", "enabled", "soft_deleted", "next_run_at", "priority_class"),
        Index("ix_regsrc_independence", "independence_key"),
        Index("ix_regsrc_org", "organization_id"),
        Index("ix_regsrc_pub", "legacy_pub_id"),
        Index("ix_regsrc_status", "status"),
        Index("ix_regsrc_group", "source_group_id"),
    )
```

其余表（字段/约束/索引完整，省略重复的 `created_at/updated_at/soft_deleted` 说明）：

```python
class RegistryChannel(Base):
    __tablename__ = "registry_channels"
    channel_id: Mapped[str]  = mapped_column(String(24), primary_key=True)     # chn_<b32[16]>
    source_id: Mapped[str]   = mapped_column(ForeignKey("registry_sources.source_id",
                                                       ondelete="CASCADE"), nullable=False)
    legacy_ch_id: Mapped[str | None] = mapped_column(String(16))
    slug: Mapped[str]        = mapped_column(String(120), nullable=False)
    display_name: Mapped[str | None] = mapped_column(String(300))
    language: Mapped[str | None] = mapped_column(String(20))
    content_type: Mapped[str | None] = mapped_column(String(40))
    endpoint: Mapped[str | None] = mapped_column(String(1000))
    status: Mapped[str]      = mapped_column(String(16), server_default="derived")
    enabled: Mapped[bool]    = mapped_column(Boolean, server_default="1")
    item_count_30d: Mapped[int] = mapped_column(Integer, server_default="0")
    last_item_at: Mapped[datetime | None] = mapped_column(DateTime)
    soft_deleted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("source_id", "slug", name="uq_chn_source_slug"),
                      Index("ix_chn_source", "source_id"))


class SourceGroup(Base):
    __tablename__ = "source_groups"
    group_id: Mapped[str]    = mapped_column(String(24), primary_key=True)     # grp_<b32[16]>
    independence_key: Mapped[str] = mapped_column(String(32), nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    group_reason: Mapped[str] = mapped_column(String(48), nullable=False)
    # single / same_org_multi_channel / same_research_multiple_indexes / mirror_site /
    # syndication / translation / parent_subsidiary / html_and_pdf_same_notice /
    # code_repo_and_project_site
    organization_id: Mapped[str | None] = mapped_column(
        ForeignKey("organizations.organization_id", ondelete="SET NULL"))
    material_stream_kind: Mapped[str | None] = mapped_column(String(24))       # feed/wire/translation/mirror
    evidence_refs: Mapped[list | None] = mapped_column(JSON)
    review_id: Mapped[str | None] = mapped_column(String(32))                  # 人工确认留痕
    soft_deleted: Mapped[bool] = mapped_column(Boolean, server_default="0")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("independence_key", name="uq_grp_independence_key"),
                      Index("ix_grp_org", "organization_id"))


class SourceGroupMember(Base):
    __tablename__ = "source_group_members"
    id: Mapped[int]          = mapped_column(Integer, primary_key=True, autoincrement=True)
    group_id: Mapped[str]    = mapped_column(ForeignKey("source_groups.group_id",
                                                       ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str]   = mapped_column(ForeignKey("registry_sources.source_id",
                                                       ondelete="CASCADE"), nullable=False)
    member_role: Mapped[str] = mapped_column(String(16), server_default="member")  # member/anchor/mirror
    confidence: Mapped[float] = mapped_column(Float, server_default="1.0")
    added_by: Mapped[str]    = mapped_column(String(40), nullable=False)   # rule_R1/review/import
    added_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("group_id", "source_id", name="uq_grp_member"),
                      Index("ix_grpmem_source", "source_id"))


class ProbeRun(Base):
    __tablename__ = "probe_runs"
    id: Mapped[int]          = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[str]    = mapped_column(String(32), nullable=False)      # prb_<b32[16]>
    source_id: Mapped[str]   = mapped_column(ForeignKey("registry_sources.source_id",
                                                       ondelete="CASCADE"), nullable=False)
    run_kind: Mapped[str]    = mapped_column(String(16), nullable=False, server_default="manual")
    triggered_by: Mapped[str | None] = mapped_column(String(40))
    tested_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # ---- 五级判定（01 文档 §2.1，lts_stable 单次必须 NULL）
    official_entry_reachable: Mapped[bool] = mapped_column(Boolean, server_default="0")
    endpoint_reachable: Mapped[bool]       = mapped_column(Boolean, server_default="0")
    sample_obtained: Mapped[bool]          = mapped_column(Boolean, server_default="0")
    sample_parsed: Mapped[bool]            = mapped_column(Boolean, server_default="0")
    lts_stable: Mapped[bool | None]        = mapped_column(Boolean, nullable=True, default=None)
    capability_score: Mapped[int | None]   = mapped_column(Integer)
    capability_class: Mapped[str | None]   = mapped_column(String(16))   # direct/adapter_needed/limited/manual_only
    # ---- HTTP 事实
    http_status: Mapped[int | None] = mapped_column(Integer)
    final_url: Mapped[str | None]   = mapped_column(String(1000))
    redirect_count: Mapped[int | None] = mapped_column(Integer)
    content_type: Mapped[str | None] = mapped_column(String(120))
    observed_format: Mapped[str | None] = mapped_column(String(16))
    encoding: Mapped[str | None]    = mapped_column(String(32))
    robots_status: Mapped[str | None] = mapped_column(String(16))
    attempts: Mapped[int]           = mapped_column(Integer, server_default="1")
    # ---- 耗时 / 字节
    elapsed_ms: Mapped[int | None]  = mapped_column(Integer)
    bytes_received: Mapped[int | None] = mapped_column(Integer)
    truncated: Mapped[bool]         = mapped_column(Boolean, server_default="0")
    # ---- 样本质量
    sample_count: Mapped[int | None] = mapped_column(Integer)
    text_chars: Mapped[int | None]   = mapped_column(Integer)
    date_available: Mapped[bool]     = mapped_column(Boolean, server_default="0")
    date_source: Mapped[str | None]  = mapped_column(String(24))
    # ---- 失败
    failure_stage: Mapped[str | None]   = mapped_column(String(20))   # dns/policy/transport/http/parse/detail
    failure_reason: Mapped[str | None]  = mapped_column(String(40))   # ErrorType 之一
    failure_detail: Mapped[str | None]  = mapped_column(Text)
    record: Mapped[dict | None]         = mapped_column(JSON)         # se_v06.probe/1 全量记录
    schema_version: Mapped[str]         = mapped_column(String(16), server_default="se_v06.probe/1")
    __table_args__ = (UniqueConstraint("probe_id", name="uq_prb_id"),
                      Index("ix_prb_source_time", "source_id", "tested_at"),
                      Index("ix_prb_failure", "failure_stage", "failure_reason"))


class ProbeIssue(Base):
    __tablename__ = "probe_issues"
    id: Mapped[int]        = mapped_column(Integer, primary_key=True, autoincrement=True)
    probe_id: Mapped[str]  = mapped_column(ForeignKey("probe_runs.probe_id",
                                                     ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str] = mapped_column(String(28), nullable=False)
    severity: Mapped[str]  = mapped_column(String(8), nullable=False, server_default="warn")
    code: Mapped[str]      = mapped_column(String(48), nullable=False)
    # LTS_OVERCLAIM / KIND_FORMAT_MISMATCH / ENCODING_WARNING / EMPTY_SHELL /
    # ROBOTS_DISALLOW / DUPLICATE_ENDPOINT / IDENTITY_CONFLICT / GROUP_REASON_MISSING
    field: Mapped[str | None] = mapped_column(String(60))
    message: Mapped[str | None] = mapped_column(String(600))
    evidence_ref: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("probe_id", "code", "field", name="uq_prbissue"),
                      Index("ix_prbissue_source", "source_id"))


class SourceHealth(Base):
    """1:1 于 registry_sources。断点 / 退避 / 熔断 / 漂移分。"""
    __tablename__ = "source_health"
    source_id: Mapped[str] = mapped_column(ForeignKey("registry_sources.source_id",
                                                     ondelete="CASCADE"), primary_key=True)
    consecutive_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    consecutive_successes: Mapped[int] = mapped_column(Integer, server_default="0")
    total_runs: Mapped[int] = mapped_column(Integer, server_default="0")
    total_failures: Mapped[int] = mapped_column(Integer, server_default="0")
    last_error_type: Mapped[str | None] = mapped_column(String(40))
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime)
    backoff_level: Mapped[int] = mapped_column(Integer, server_default="0")
    backoff_until: Mapped[datetime | None] = mapped_column(DateTime)
    breaker_state: Mapped[str] = mapped_column(String(12), server_default="closed")  # closed/open/half_open
    breaker_level: Mapped[int] = mapped_column(Integer, server_default="0")
    breaker_opened_at: Mapped[datetime | None] = mapped_column(DateTime)
    next_half_open_at: Mapped[datetime | None] = mapped_column(DateTime)
    drift_score: Mapped[float] = mapped_column(Float, server_default="0")
    drift_flags: Mapped[list | None] = mapped_column(JSON)
    last_drift_at: Mapped[datetime | None] = mapped_column(DateTime)
    item_count_median: Mapped[float | None] = mapped_column(Float)
    text_chars_median: Mapped[float | None] = mapped_column(Float)
    date_coverage_median: Mapped[float | None] = mapped_column(Float)
    baseline_samples: Mapped[int] = mapped_column(Integer, server_default="0")
    observed_format_prev: Mapped[str | None] = mapped_column(String(16))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    __table_args__ = (Index("ix_health_breaker", "breaker_state", "next_half_open_at"),
                      Index("ix_health_drift", "drift_score"),
                      Index("ix_health_backoff", "backoff_until"))


class MaterialLink(Base):
    """跨源材料去重边。材料本体仍是 articles。"""
    __tablename__ = "material_links"
    id: Mapped[int]        = mapped_column(Integer, primary_key=True, autoincrement=True)
    material_key: Mapped[str] = mapped_column(String(80), nullable=False)
    # 与 events/source_identity.py:134-203 同构：DOI:/ARXIV:/REPRINT:/URL:/TITLE:/MAT:
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.article_id",
                                                      ondelete="CASCADE"), nullable=False)
    source_id: Mapped[str | None] = mapped_column(String(28))
    link_kind: Mapped[str] = mapped_column(String(16), nullable=False)  # exact/near_dup/reprint/translation
    confidence: Mapped[float] = mapped_column(Float, server_default="1.0")
    simhash: Mapped[int | None] = mapped_column(Integer)      # 64-bit，SQLite INTEGER 可容纳（<2^63 时用有符号）
    jaccard: Mapped[float | None] = mapped_column(Float)
    is_primary_material: Mapped[bool] = mapped_column(Boolean, server_default="0")
    created_by: Mapped[str] = mapped_column(String(24), server_default="collector")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (UniqueConstraint("material_key", "article_id", name="uq_mat_article"),
                      Index("ix_mat_key", "material_key"),
                      Index("ix_mat_article", "article_id"))


class ImportBatch(Base):
    __tablename__ = "import_batches"
    id: Mapped[int]        = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str]  = mapped_column(String(32), nullable=False)     # imp_<b32[16]>
    mode: Mapped[str]      = mapped_column(String(12), nullable=False)     # dry_run/commit/rollback
    source_kind: Mapped[str] = mapped_column(String(24), nullable=False)   # json/csv/gemini_delivery/legacy_backfill
    input_ref: Mapped[str] = mapped_column(String(400), nullable=False)    # 路径或上传摘要
    input_sha256: Mapped[str | None] = mapped_column(String(64))
    schema_version: Mapped[str | None] = mapped_column(String(16))
    total_records: Mapped[int] = mapped_column(Integer, server_default="0")
    accepted: Mapped[int]  = mapped_column(Integer, server_default="0")
    rejected: Mapped[int]  = mapped_column(Integer, server_default="0")
    warnings: Mapped[int]  = mapped_column(Integer, server_default="0")
    diff_summary: Mapped[dict | None] = mapped_column(JSON)     # {create:[], update:[], conflict:[]}
    validator_report: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str]    = mapped_column(String(16), server_default="pending")
    # pending/running/passed/failed/committed/rolled_back
    rollback_of: Mapped[str | None] = mapped_column(String(32))         # 指向被回滚的 batch
    error: Mapped[str | None] = mapped_column(Text)
    started_by: Mapped[str | None] = mapped_column(String(40))
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("batch_id", name="uq_imp_batch"),
                      Index("ix_imp_status", "status", "started_at"),
                      Index("ix_imp_sha", "input_sha256"))


class ReviewQueueItem(Base):
    __tablename__ = "review_queue"
    id: Mapped[int]        = mapped_column(Integer, primary_key=True, autoincrement=True)
    review_id: Mapped[str] = mapped_column(String(32), nullable=False)      # rvw_<b32[16]>
    subject_type: Mapped[str] = mapped_column(String(20), nullable=False)   # source/group/organization/batch/channel
    subject_id: Mapped[str]   = mapped_column(String(40), nullable=False)
    reason_code: Mapped[str]  = mapped_column(String(48), nullable=False)
    severity: Mapped[str]     = mapped_column(String(8), server_default="warn")
    priority: Mapped[int]     = mapped_column(Integer, server_default="100")
    due_at: Mapped[datetime | None] = mapped_column(DateTime)
    status: Mapped[str]       = mapped_column(String(16), server_default="open")
    # open/in_progress/resolved/rejected/expired
    assignee: Mapped[str | None] = mapped_column(String(40))
    reviewer: Mapped[str | None] = mapped_column(String(40))
    review_result: Mapped[str | None] = mapped_column(String(24))
    review_note: Mapped[str | None] = mapped_column(Text)
    evidence_refs: Mapped[list | None] = mapped_column(JSON)
    probe_id: Mapped[str | None] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("review_id", name="uq_rvw_id"),
                      Index("uq_rvw_open", "subject_type", "subject_id", "reason_code",
                            unique=True, sqlite_where=text("status='open'")),
                      Index("ix_rvw_status", "status", "due_at"),
                      Index("ix_rvw_subject", "subject_type", "subject_id"))


class SourceStatusHistory(Base):
    __tablename__ = "source_status_history"
    id: Mapped[int]        = mapped_column(Integer, primary_key=True, autoincrement=True)
    source_id: Mapped[str] = mapped_column(String(28), nullable=False)
    from_status: Mapped[str | None] = mapped_column(String(16))
    to_status: Mapped[str]  = mapped_column(String(16), nullable=False)
    reason_code: Mapped[str | None] = mapped_column(String(48))
    reason: Mapped[str | None] = mapped_column(Text)
    actor: Mapped[str]     = mapped_column(String(40), nullable=False)   # scheduler/probe/import/user/health
    probe_id: Mapped[str | None] = mapped_column(String(32))
    changed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    __table_args__ = (Index("ix_ssh_source_time", "source_id", "changed_at"),
                      Index("ix_ssh_to", "to_status"))
```

**软删除策略（全表统一）**：

| 表 | 软删 | 理由 / 硬删条件 |
|---|---|---|
| `organizations` / `source_groups` / `registry_sources` / `registry_channels` | 有 | 独立性、证据、历史引用必须可解析；硬删仅 `purge` 且要求“无 `articles` 引用、无 `probe_runs`、无 `material_links`” |
| `source_group_members` | 无（物理删） | 成员关系是可重建的边，删除即“移出分组”；留痕在 `review_queue` 与 `source_status_history` 的 reason 里 |
| `probe_runs` / `probe_issues` | 无（只追加） | 探测证据不可变；按 `tested_at` 做保留策略（默认保留 180 天，`registry` 设置可调） |
| `source_health` | 无（1:1，随 source 级联） | — |
| `material_links` | 无（物理删） | 由 `article_id` 级联删除；重算即可重建 |
| `import_batches` | 无（只追加） | 审计要求；`rollback_of` 形成链 |
| `review_queue` | 无（状态机 `expired/rejected`） | 删除会毁掉“谁、何时、依据什么”的留痕 |
| `source_status_history` | 无（只追加） | 同上 |

### 2.4 `publisher` 表的加法（Alembic 0011 / `ensure_v06_columns()`）

```python
# 只增列，不改任何 Phase-1 原始字段（models.py:5-8 的镜像承诺）
publisher_specs = [
    ("runtime_org_id",            "VARCHAR(24)"),
    ("runtime_publisher_key",     "VARCHAR(24)"),
    ("runtime_role",              "VARCHAR(12)"),
    ("runtime_independence_key",  "VARCHAR(32)"),
    ("runtime_status_v06",        "VARCHAR(16)"),
    ("runtime_quality_score",     "FLOAT"),
    ("runtime_quality_tier",      "VARCHAR(1)"),
    ("runtime_updated_at",        "DATETIME"),
]
# 索引：ix_publisher_independence(runtime_independence_key)、ix_publisher_org(runtime_org_id)
# events 影子列：("independence_shadow","INTEGER")、("independence_mode","VARCHAR(12)")
```

`publisher.runtime_independence_key` 是**文章侧身份解析的唯一权威列**（因为 `articles.pub_id` 指向 `publisher`，无需 join 新表）。

### 2.5 `independence_key` 如何落到表上

| 落点 | 列 | 语义 |
|---|---|---|
| `organizations.independence_key` | UK | 权威值；信号级口径（“同一机构只算一次”） |
| `publisher.runtime_independence_key` | IDX | 供文章侧 O(1) 解析（`publisher_key_of` 用） |
| `registry_sources.independence_key` | IDX | 反范式，供“按分组聚合/调度亲和”查询，避免 join |
| `source_groups.independence_key` | UK | 事件级口径（“同一材料流只算一次”） |

三档计数口径（对齐 04 文档 §2）：

```
org 级（信号，最保守）：len({s.independence_key for s in sources if s.role == "primary"})
group 级（事件，默认） ：len({s.source_group_id or s.source_id for s in sources
                              if s.role in ("primary", "republisher")})
discovery（诊断）      ：len({s.source_id for s in sources if s.role == "index"})
```

### 2.6 `independent_source_count` 要改哪里（逐处）

| 位置 | 现状 | v0.6 改法 |
|---|---|---|
| `events/source_identity.py:220-230` `publisher_key_of()` | `pub_id → DOM:root_domain → NAME: → AID:` | **前置分支**：`pub_id` 存在时查进程级缓存 `pub_id → publisher.runtime_independence_key`，命中返回 `ORG:<key>`；未命中逐字走原四级回退（= v0.5 行为） |
| `events/source_identity.py:206-217` `material_key_of()` | `source_identity` 或现算 | 前置查 `material_links.is_primary_material=True` 的 `material_key`；无则原逻辑 |
| `events/source_identity.py:291-391` `compute_event_counts()` | 只写 `independent_source_count` | 同时写 `events.independence_shadow = ind_sources_org`、`events.independence_mode = settings.independence_mode`；`independent_source_count` 仍写**当前生效口径**的值 |
| `signals/detector.py:465` `pub_key` | `pub_id or pub_name or PUB:<aid>` | 改为 `rec["independence_key"] or rec["pub_id"] or ...`，修掉 A3 §5.2 指出的“熵门禁与二分图两套机构口径” |
| `signals/detector.py:464` `mat_key` | `source_identity or AID:<id>` | 查询期 left join `material_links`（`article_id → material_key`），避免 `AID:` 退化（A3 §4.5 的系统性高估） |
| `services/collector_runner.py:248-265` | 构造 `Article` 时**不写** `source_identity` | 入库时即调 `compute_identity()` 写入（A3 §4.5 的接线缺口）。这是 `backend-collect` 的必做项 |
| `events/cluster.py:488,496,528` | 读 `e.independent_source_count` | **不改**；切换只通过 `independence_mode` 影响写入口径 |

`independence_mode` 取值 `pub_id`（v0.5 行为）/ `org`（默认上线）/ `group`（更保守），放在 `DEFAULT_SETTINGS`（`internal/schema.py:33-43`）新增的 `registry` 段里，读写走 `services/settings_service.get("registry")`。

---

## 3. 模块布局（新包 `backend/app/registry/`）

```
backend/app/registry/                       ← 新建包
├── __init__.py          注册 models 到 Base.metadata；导出公共函数
├── models.py            §2.3 的全部表
├── service.py           身份/URL/质量/状态机/分组/独立性/导出（纯函数 + 轻 DB）
├── import_service.py    批量导入（dry-run/commit/rollback）+ Phase-1 回填映射
├── probe_service.py     五级探测流水线（移植 se_v06/probe.py）
├── health_service.py    到期认领/退避/熔断/漂移评分/状态迁移/复核入队
├── adapter_registry.py  Adapter ABC + 注册表 + RequestBudget + ErrorType
├── fetch.py             受控 HTTP 客户端（合并 se_v06/safety.py + fetch.py + collectors/http.py）
└── adapters/            ← 新建子包
    ├── __init__.py      导入即注册全部适配器
    ├── feed.py          RSS2.0/Atom/RDF（组合 se_v06/feeds.py）
    ├── json_api.py      声明式 JSON/XML API + 结构扫描（se_v06/probe.py::_structural_json_scan）
    ├── sitemap.py       urlset/sitemapindex + robots 内 Sitemap（se_v06/sitemap.py）
    ├── html_list.py     列表页 + 选择器 + 分页
    ├── html_detail.py   详情页正文（委托 processing/extract.py）
    ├── pdf.py           PyMuPDF/pdfminer/pdftotext（se_v06/pdf_extract.py + text.py:625-690）
    ├── js_render.py     Playwright（默认禁用，需显式开启）
    └── api_auth.py      带 Key/Token 的 API（密钥只从环境变量取）
```

新 API 文件：`backend/app/api/registry.py`（新建，§7 全部端点），在 `backend/app/main.py:53-55` 的路由元组里追加 `registry_api.router`。

### 3.1 逐文件职责与公开签名

**`registry/service.py`** —— 纯逻辑优先，便于单测（v0.6 必须补 pytest，见 A2 §8 的“零覆盖”教训）

```python
# --- 可复算 ID（对齐 04 文档 §3：prefix + base32(sha256)[:16]）
def make_id(kind: str, *parts: str) -> str                     # kind ∈ org/pub/src/chn/grp/mat/rvw/prb/imp
def organization_id_for(legal_name: str, homepage: str = "") -> str
def publisher_key_for(name: str, homepage: str = "") -> str
def source_id_for(endpoint: str) -> str
def channel_id_for(source_id: str, channel_slug: str) -> str
def group_id_for(*keys: str) -> str

# --- URL 规范化（对齐 04 文档 §4；比 processing/text.py:32-46 的 canonical_url 严格）
def normalize_url(url: str, keep_query: bool = True) -> str
def url_key(url: str) -> str                                    # 抹掉 scheme，用于 R4 查重
def registrable_domain(host: str) -> str

# --- 身份解析（文章侧 O(1)，进程级缓存 + 版本号失效）
def resolve_independence_key(pub_id: str | None, domain: str | None = None) -> str
def independence_cache_version() -> int
def invalidate_independence_cache() -> None

# --- 计数与诊断
def independence_count(source_ids: list[str], level: str = "group") -> int
def inflation_report() -> dict          # 对齐 04 文档 §11 的六行表
def find_duplicate_endpoints() -> list[dict]                    # R4
def find_mirror_candidates(min_title_similarity: float = 0.85) -> list[dict]  # R2/R3/R5（只出候选）

# --- 质量与状态机
def quality_score(dims: dict[str, float]) -> tuple[float, str]  # 六维加权 → (score, tier)
def can_transition(from_status: str, to_status: str) -> bool
def transition(source_id: str, to_status: str, *, reason_code: str, reason: str,
               actor: str, probe_id: str | None = None) -> dict

# --- 一致性
def reconcile_independence(publisher_ids: list[str] | None = None) -> dict

# --- 序列化 / 导出（对齐 06_SOURCE_REGISTRY_SCHEMA.json）
def source_card(row, *, with_health: bool = True) -> dict
def export_registry(fmt: str = "json", *, filters: dict | None = None) -> dict | str
```

常量（与 `se_v06/registry.py:220-243,394-424` 同值，**必须逐值对齐**，否则 07/08 交付物与库内不一致）：
`SOURCE_KINDS`、`ACCESS_MODES`、`STATUSES`、`STATUS_TRANSITIONS`、`QUALITY_WEIGHTS`、`GROUP_REASONS`、`ORGANIZATION_OVERRIDES`（从 `se_v06/registry_build.py:41-315` 的人共表落到 `backend/config/registry/organization_overrides.yaml`，新建）。

**`registry/import_service.py`**

```python
def validate_payload(payload: dict, *, schema_path: Path | None = None) -> dict
    # → {"ok": bool, "errors": [...], "warnings": [...], "records": [...]}
    # 复用 se_v06/gemini_validate.py::validate_records（schema + 语义 + 重复 + 冲突 + 排序）
def plan_import(records: list[dict], *, source_kind: str) -> dict
    # 纯计算：{"create": [...], "update": [...], "conflict": [...], "unchanged": n}
def run_import(payload: dict, *, mode: str = "dry_run", source_kind: str = "json",
               actor: str = "user") -> dict
def commit_import(batch_id: str) -> dict
def rollback_import(batch_id: str, *, actor: str) -> dict
def backfill_from_phase1(*, dry_run: bool = True, limit: int = 0) -> dict
def map_phase1_row(kind: str, row: dict) -> dict      # kind ∈ publisher/channel/endpoint/subscription
```

**`registry/probe_service.py`**

```python
def probe_source(source_id: str, *, detail: bool = True, force: bool = False,
                 run_kind: str = "manual", actor: str = "user",
                 requests_budget: int = 3, store_record: bool = True) -> dict
def probe_many(source_ids: list[str], *, concurrency: int = 4, detail: bool = True,
               run_kind: str = "scheduled", global_budget: dict | None = None) -> dict
def evaluate_levels(record: dict) -> dict            # 01 文档 §2.1 的五级判定
def capability_class(levels: dict) -> tuple[int, str]  # L1 20 / L2 25 / L3 20 / L4 35 → 四档
def persist_probe(source_id: str, record: dict, issues: list[dict]) -> str
def latest_probe(source_id: str) -> dict | None
```

**`registry/health_service.py`**

```python
def claim_due(limit: int = 24, *, now: datetime | None = None,
              global_budget: dict | None = None) -> list[str]
def release_claim(source_ids: list[str]) -> int
def reclaim_stale(older_than_minutes: int = 15) -> int
def record_outcome(source_id: str, *, ok: bool, error_type: str | None,
                   http_status: int | None, items: int,
                   text_chars: float | None = None, date_coverage: float | None = None,
                   observed_format: str | None = None,
                   elapsed_ms: int = 0, bytes_received: int = 0) -> dict
def compute_backoff(level: int) -> int                 # 60 * 2**(level-1)，上限 21600
def breaker_transition(source_id: str, event: str) -> str   # event ∈ success/failure/half_open/expire
def drift_score(sample: dict, baseline: dict) -> tuple[float, list[str]]
def evaluate_health(source_id: str, *, now: datetime | None = None) -> dict
def next_slot(rule: dict, now: datetime) -> datetime       # 发布日历
def enqueue_review(subject_type: str, subject_id: str, reason_code: str, *,
                   severity: str = "warn", due_in_days: int = 5,
                   evidence: dict | None = None) -> str
def health_overview() -> dict
def drift_events(*, since: datetime | None = None, flag: str | None = None,
                 source_id: str | None = None, limit: int = 200) -> dict
```

**`registry/adapter_registry.py`**：见 §4。

**`registry/fetch.py`**

```python
MAX_BODY_BYTES = 16 * 1024 * 1024
DEFAULT_TIMEOUT = (10, 30)
class HostRateLimiter:  def wait(self, host: str, *, min_interval: float | None = None) -> float
class HttpClient:
    def __init__(self, *, user_agent, min_interval=2.0, timeout=DEFAULT_TIMEOUT,
                 max_bytes=MAX_BODY_BYTES, max_redirects=5, retries=2,
                 total_deadline_s: float = 40.0, verify_tls=True)
    def get(self, url, *, etag=None, last_modified=None,
            extra_headers=None, accept=None) -> FetchOutcome
    def head(self, url) -> FetchOutcome
    def get_text_probe(self, url, timeout: float = 10.0) -> tuple[int | None, str | None]
# 复用 se_v06/safety.py 原样：assert_safe_url / is_public_ip / resolve_host / check_robots
```

---

## 4. 采集适配器接口

### 4.1 统一接口

```python
# backend/app/registry/adapter_registry.py （新建）
from __future__ import annotations
import abc
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import ClassVar

from ..collectors.base import CollectedItem        # 复用既有契约（collectors/base.py:13-30）


class ErrorType(str, Enum):
    """与既有 error_type 的 16 个取值一一对应（A1 §3.1 的完整枚举，不得增删）。"""
    DNS = "DNS"; BLOCKED = "BLOCKED"; TIMEOUT = "TIMEOUT"; NETWORK = "NETWORK"
    TOO_LARGE = "TOO_LARGE"; HTTP = "HTTP"; PARSE = "PARSE"; CONFIG = "CONFIG"
    AUTH = "AUTH"; ACCESS_RESTRICTED = "ACCESS_RESTRICTED"
    AUTH_REQUIRED = "AUTH_REQUIRED"; PAID_REQUIRED = "PAID_REQUIRED"
    ADAPTER = "ADAPTER"; PAUSED = "PAUSED"; INTERNAL = "INTERNAL"; UNKNOWN = "UNKNOWN"


# se_v06/fetch.py 的更细错误码 → 16 类 的唯一映射表（禁止旁路）
TRANSPORT_MAP = {
    "SSRF_BLOCKED": ErrorType.BLOCKED,
    "SSRF_BLOCKED_REDIRECT": ErrorType.BLOCKED,
    "TLS": ErrorType.NETWORK,
    "CONNECT": ErrorType.NETWORK,
    "HTTP_CLIENT": ErrorType.NETWORK,
    "TOO_MANY_REDIRECTS": ErrorType.NETWORK,
    "TIMEOUT_CONNECT": ErrorType.TIMEOUT,
    "TIMEOUT_READ": ErrorType.TIMEOUT,
    "TIMEOUT_READ_BODY": ErrorType.TIMEOUT,
    "BODY_READ": ErrorType.NETWORK,
}


@dataclass
class RequestBudget:
    """每源每轮最多 N 次 HTTP 请求（01 文档 §3 的“每源最多 2 次”在生产侧放宽为可配）。"""
    max_requests: int = 3
    used: int = 0
    def take(self, n: int = 1) -> None:
        if self.used + n > self.max_requests:
            raise BudgetExhausted(self.max_requests)
        self.used += n
    @property
    def remaining(self) -> int:
        return max(0, self.max_requests - self.used)


class BudgetExhausted(RuntimeError):
    """不是采集失败：调用方必须记 job.status=SKIPPED + detail.reason=REQUEST_BUDGET。"""


@dataclass(frozen=True)
class AdapterContext:
    source_id: str
    endpoint_url: str
    config: dict
    http: "HttpClient"
    budget: RequestBudget
    etag: str | None = None
    last_modified: str | None = None
    cursor: str | None = None
    max_items: int = 60
    now: datetime | None = None


@dataclass
class AdapterResult:
    ok: bool
    items: list[CollectedItem] = field(default_factory=list)
    http_status: int | None = None
    error_type: str | None = None            # ErrorType 的值，不是自由字符串
    error_message: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    cursor: str | None = None
    not_modified: bool = False               # 304
    requests_used: int = 0
    elapsed_ms: int = 0
    bytes_received: int = 0
    observed_format: str | None = None       # rss/atom/rdf/json/html/pdf/sitemap/...
    note: str | None = None
    raw: dict = field(default_factory=dict)  # 落 source_metadata 的溯源壳


class Adapter(abc.ABC):
    kind: ClassVar[str] = "base"
    default_config: ClassVar[dict] = {}

    def validate_config(self, config: dict) -> list[str]:
        """返回配置错误列表；非空即由调用方映射 ErrorType.CONFIG。"""
        return []

    @abc.abstractmethod
    def probe(self, ctx: AdapterContext) -> AdapterResult: ...

    @abc.abstractmethod
    def collect(self, ctx: AdapterContext) -> AdapterResult: ...


def register(adapter: Adapter) -> None: ...
def get_adapter(kind: str, *, url: str = "", hint: str | None = None) -> Adapter | None: ...
def resolve_kind(url: str, *, declared: str | None = None,
                 observed_format: str | None = None) -> str: ...
def list_adapters() -> list[dict]: ...
```

八种 `kind` 与语义：

| kind | 实现 | `sample_obtained` / `sample_parsed` 判据（01 文档 §6） |
|---|---|---|
| `feed` | `adapters/feed.py`（feedparser，组合 `se_v06/feeds.py`） | entry≥1 / 至少 1 条有 link 且有日期或正文>300 |
| `json` | `adapters/json_api.py` | 找到元素全为 dict 的数组且 ≥1 / title 覆盖>0.5 且 (date>0.3 或 url>0.5) |
| `sitemap` | `adapters/sitemap.py` | url 或 child ≥1 / url ≥1 |
| `html`（列表） | `adapters/html_list.py` | 同域内容链接 ≥1 / 链接≥3 且 ≥1 带日期，或最佳正文≥300 |
| `html_detail` | `adapters/html_detail.py` | 最佳正文 >0 / 最佳正文 ≥300 |
| `pdf` | `adapters/pdf.py` | 打开成功 / 文本 ≥300 |
| `js_render` | `adapters/js_render.py`（Playwright，默认 `enabled=False`） | 渲染后正文 ≥300 |
| `api_auth` | `adapters/api_auth.py` | 请求成功 / 记录数组可解析 |

### 4.2 ETag / Last-Modified / 304 语义

1. **发送**：`ctx.etag` / `ctx.last_modified` 非空时，`HttpClient.get` 自动加 `If-None-Match` / `If-Modified-Since`（照 `se_v06/fetch.py:181-184` 与既有 `collectors/http.py:126-129`）。**所有适配器自动获得该能力**，废掉今天“`api_adapters.py:82-117` 收了 etag 却不用”的死参数。
2. **304**：`FetchOutcome.not_modified=True` → `AdapterResult(ok=True, items=[], not_modified=True, http_status=304)`。
3. **落库**：`health_service.record_outcome(ok=True, items=0, ...)` 且调用方明确传 `cache_hit=True` 语义 → `collection_state="OK"`、`collection_jobs.status="SUCCESS"`、`detail.cache_hit=True`。
   **行为变更声明**：v0.5 把 304 记成 `EMPTY`（`collector_runner.py:310-312`），本设计改为 `OK`。前端不受影响（`COLLECTION_STATES` 未变，`api/sources.py:16-17`），但 `collections/status` 的 `endpoint_states` 计数分布会变，需在验收记录里说明。
4. **回写**：`result.etag/last_modified/cursor` 同时写 `registry_sources` 与 `endpoint`（`models.py:132-134` 的同名列），保证 v0.5 采集器与 v0.6 采集器混跑期间不丢增量能力（不变量 C10）。

### 4.3 限速 / robots / 请求预算的落点

| 关注点 | 落点 | 实现 |
|---|---|---|
| 主机最小间隔 | `registry/fetch.py::HostRateLimiter` | 移植 `se_v06/fetch.py:33-52`：`_next_allowed[host]` + 锁 + ±15% 抖动，**替换** `collectors/http.py:112-118` 的“先 sleep 后记账、无锁”实现（A3 §7.2） |
| 单主机并发 | `HttpClient` 内 `per_host_semaphore=1` | 新增（`se_v06` 只用时间隔开，未真正串行） |
| robots | `registry/fetch.py::check_robots`（原样移植 `se_v06/safety.py:133-173`） | 结果写 `registry_sources.legal.robots_status` + `probe_runs.robots_status`；`disallowed` → `ErrorType.ACCESS_RESTRICTED` + `status=suspended` + `review_queue(reason_code="ROBOTS_DISALLOW")` |
| crawl-delay | `check_robots` 返回的 `crawl_delay` | 大于默认间隔时**覆盖**该 host 的 `min_interval`（`se_v06/probe.py:201-203` 同做法） |
| 每源请求数上限 | `RequestBudget` | `probe` 默认 3（端点 1 + 详情 1 + robots 1）；`collect` 默认 6（可在 `registry_sources.request_budget_per_run` 调）；`half_open` 探测强制 1 |
| 全局预算 | `health_service.claim_due(global_budget=...)` | `max_sources_per_tick=24`、`max_requests_per_tick=120`、`max_bytes_per_tick=200MB`；超出即本轮不认领，`_state["last_result"]["budget_limited"]=True` |

### 4.4 与 `research/v0.6/source_engineering/src/se_v06/` 的对接清单

| se_v06 模块 | 迁移方式 | 移植时必须改什么 |
|---|---|---|
| `safety.py`（`is_public_ip`/`resolve_host`/`assert_safe_url`/`check_robots`/`_BLOCKED_NETS`） | **可直接移植**（纯标准库） | ① 与 `collectors/http.py:59-87` 合并为单一实现，保留 se_v06 的 18 段表（含 `100.64.0.0/10`、`fc00::/7`、IPv4-mapped 归一）；② 补上 `research/providers.py:1816-1869` 更强规则里的**域名后缀黑名单**（`.local/.internal/.test`）与单标签主机拒绝，消除 A3 §4.1“两套 SSRF 实现规则漂移” |
| `fetch.py`（`HostRateLimiter`/`FetchOutcome`/`HttpClient.get`） | 移植为主干 | ① `requests` → 仓内统一用 `httpx`（`collectors/http.py:90-107` 已是 httpx），异常映射改 `httpx.TimeoutException`/`HTTPError`；② `get_text_probe` 的 512KB 截断保留；③ **必须补 `total_deadline_s`**（se_v06 §4.1 自认的缺口：只有单次 read 超时，没有整体 wall-clock） |
| `detect.py`（`sniff_format`/`decode_bytes`） | **可直接移植** | 落点 `registry/fetch.py` 同目录的 `detect` 部分；返回值 `observed_format` 直接进 `probe_runs.observed_format` 与 `registry_sources.observed_format`。这是 A2 §4.3 指出的“仓内只看 header charset”缺口的唯一修法 |
| `probe.py`（`probe_candidate`/`_structural_json_scan`/`_collect_links`/`_pick_detail_target`/`_finalize`） | 移植为 `probe_service.run_probe()` | ① 入参从 `Candidate` dataclass 改为 `registry_sources` 行 + `AdapterContext`；② 输出 dict 直接列映射到 `probe_runs`（§2.3 的 24 个列就是 01 文档 §8 记录格式的投影）；③ `store_snapshots` 改为 `probe_issues` 行；④ `lts_stable` 恒 `None`（01 文档 §2.1 硬性克制点），并在 `probe_issues` 里对任何非空值报 `LTS_OVERCLAIM` |
| `feeds.py`（`parse_feed`/`detect_feed_in_html`） | **可直接移植** | 让 `collectors/rss.py:71` 的裸 `feedparser.parse` 复用此实现，顺带产出 `date_field_coverage` / `content_field_coverage`（漂移检测的基线来源） |
| `sitemap.py` | **可直接移植** | 仓内 `sitemap` 当前 0 命中（A1 §1.4），这是净新增能力 |
| `dates.py` | **不移植整条瀑布** | 仓内 `research/date_extractor.py:539-676` 已有 8 级且被测试锁定（A2 §8.1）。只移植两处：`URL_DATE_RE`（`dates.py:41`）与 `_plausible()` 的 `2026+24h/1995` 边界，作为 `date_extractor._plausible`（`date_extractor.py:103-110`）的补充断言 |
| `html_extract.py`（`extract_bs4_heuristic`/`_text_metrics`/`run_all`） | 局部移植 | ① `extract_bs4_heuristic` 作为 `processing/extract.py` L4（`extract.py:325-334`）的**并列候选**，不替换；② `_text_metrics`（段落数、导航词命中率、重复行率、链接密度、表格数）写进 `probe_runs.record.quality_metrics` 与漂移基线 |
| `pdf_extract.py`（`extract_pdf`） | 移植到 `adapters/pdf.py` | 同时**接线** A2 §9.3 指出的上游缺口：`collector_runner._prepare_item()`（`collector_runner.py:94-117`）当前丢弃 `content_type` 与字节流，必须把 `pdf_bytes`/`content_type` 透传进 `extract.extract_article()`（`extract.py:232-240` 已收该参数） |
| `fingerprint.py`（`simhash64`/`shingle_jaccard`/`exact_hash`） | 移植到 `material_links` 写入路径 | 用 simhash+Jaccard 替代 `dedup.py:50-74` 里 `SequenceMatcher` 的 200×N 热点（A1 §10.3）；**不改** `duplicate_of` 语义，只加 `material_links` 边 |
| `registry.py`（`normalize_url`/`url_key`/`make_id`/`STATUS_TRANSITIONS`/`independence_count`/`quality_score`/`find_*`） | 移植为 `service.py` | ① `make_id` 的 base32 与既有 `_sid()`（`research/sources.py:517-518`）**并存**：`src_` 系列做 v0.6 主键，`ep_id/pub_id` 存 legacy 列；② `independence_count` 的输入从 dict 列表改为 DB 查询；③ `QUALITY_WEIGHTS` 逐值照抄（04 文档 §8） |
| `registry_build.py`（`ORGANIZATION_DOMAINS`/`PUBLISHER_ROLES`/`GROUP_ASSIGNMENTS`/`AUTHORITY_*`） | 落数据文件 | 新建 `backend/config/registry/organization_overrides.yaml`；`backfill_from_phase1()` 读它建 `organizations` |
| `gemini_validate.py`（`validate_records`/`CSV_COLUMNS`） | 移植为 `import_service.validate_payload` | schema 路径改为 `docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json`（已存在），并新增“与库内既有行冲突”检查 |
| `report.py`（`summarize`/`write_csv`/`markdown_table`） | 移植为 `export_registry` | 指标口径逐条照抄 01 文档 §9，避免再造第二套“成功率”口径（A2 §2.2 的教训） |
| `cli.py` | **不移植** | 生产入口是 HTTP + 调度器；`se_v06.cli` 保留为离线复现工具 |

---

## 5. 调度器 v0.6

### 5.1 要替换的三行代码与它的病情

| 现状 | 位置 | 后果 |
|---|---|---|
| `limit = 12` + `run_many(due[:limit])` | `scheduler/runner.py:103-104` | 每 tick 最多 12 源 |
| `return sorted(ids)` | `services/collector_runner.py:376` | **按 `ep_id` 字典序**取前 12 → 尾部队列永久饥饿（A1 §10.1、A3 §1.4） |
| `Subscription.priority` 零引用 | `models.py:175` vs `collector_runner.py:359-376` | 优先级字段形同虚设 |

### 5.2 新方案：per-source `next_run_at` + 优先级队列 + 原子认领

```sql
-- 选源（单条 SQL，走 ix_regsrc_due）
SELECT s.source_id
FROM registry_sources s
JOIN source_health h ON h.source_id = s.source_id
WHERE s.soft_deleted = 0
  AND s.enabled = 1
  AND s.status IN ('verified','active','degraded')      -- 只有这三态可采
  AND s.claimed_at IS NULL
  AND (s.next_run_at IS NULL OR s.next_run_at <= :now)
  AND (h.backoff_until IS NULL OR h.backoff_until <= :now)
  AND (h.breaker_state IN ('closed','half_open'))
ORDER BY s.priority_class ASC, s.next_run_at ASC, s.source_id ASC
LIMIT :limit;
```

认领用与 `research/tasks.py:186` 完全相同的协议（**这是 C9 的复用点，不是新发明**）：

```python
con.execute("BEGIN IMMEDIATE")
con.execute("UPDATE registry_sources SET claimed_at=?, claimed_by=? "
            "WHERE source_id IN (...) AND claimed_at IS NULL", (now, worker_id, *ids))
con.commit()
```

- **幂等**：认领是 `UPDATE ... WHERE claimed_at IS NULL`，重复调用只成功一次；`run_one` 完成后 `claimed_at=NULL`，`next_run_at` 推进。
- **断点恢复**：job 入口先 `reclaim_stale(older_than_minutes=15)`（等价 `research/tasks.py:259 recover_after_restart()` 的角色），把进程崩溃遗留的认领释放，并把对应 `source_health.backoff_level += 1`（崩溃也算一次失败尝试）。
- **两种陈旧认领的区别**：`claimed_at` 超过 15 分钟且 `last_run_at` 未更新 → 视为“崩溃吞掉的一轮”，只加退避、不写 `collection_jobs`（避免污染成功率分母，A2 §2.2 的口径教训）。

### 5.3 退避与熔断（与 AI 侧同构，便于运维理解）

```python
def compute_backoff(level: int) -> int:
    base = int(cfg.get("retry_backoff_seconds", 60))     # 终于用上 internal/schema.py:38 的死配置
    return min(int(cfg.get("backoff_cap_seconds", 21600)), base * (2 ** max(0, level - 1)))
```

- `backoff_level` 在**同错误类型连续失败**时 +1，任何成功清零（A3 §2 指出今天“不同错误类型同样计入”）。
- 熔断三态照 `analysis/governor.py:103-148,139-140` 的形态：`breaker_level = min(4, level+1)`，`cooldown = 15min * 2**(level-1)`；`open` 期间该源 `next_run_at = now + cooldown`，`half_open` 时 `RequestBudget(max_requests=1)`。
- **关键差异（必须不同于 v0.5）**：`collector_runner._maybe_autopause()`（`collector_runner.py:84-91`）今天会把 `sub.enabled=False` **永久停用**。v0.6 改为：**不自动停用**，只 `status='degraded'` + `breaker_state='open'`；只有 `dead`（404/410 连击 3 次）与 `suspended`（robots 禁止/人工）才停采，且都可自动回到 `verified`（状态机允许 `dead → verified`）。这样 200 源规模下不会因一次 WAF 波动批量掉源（A1 §10.6）。

### 5.4 发布日历

`registry_sources.schedule_rule`：

```jsonc
{"kind": "interval", "minutes": 360}
{"kind": "calendar", "timezone": "America/New_York",
 "slots": [{"cron": "30 6 * * 1-5"}, {"cron": "5 16 * * 1-5"}],
 "lookahead_minutes": 30}
```

`next_slot(rule, now)` 返回下一个槽位；调度器在槽位前 `lookahead_minutes` 才把 `next_run_at` 置为到期。用途：SEC/Fed 型“公告定时发布”源不必 24×7 轮询（A1 §1.4 确认仓内**完全没有**发布日期日历能力，而 `Article.scheduled_publish_at`（`models.py:252`）只被规则引擎用）。日历只影响 `next_run_at` 的推进方式，不新增 job。

### 5.5 最小侵入改法（新增 job vs 改现 job 的取舍）

**决策：改现 job，不新增 job。**

| 项 | 决策 | 理由 |
|---|---|---|
| job id `collect_due` | **保留** | `GET /api/v1/health` 返回完整 `scheduler.jobs`（`api/system.py:68` → `scheduler/runner.py:399-405`），前端 `api.ts:149` 消费；新增 job 会改变该列表 |
| 触发器 | **改**：`IntervalTrigger(minutes=every)` → `IntervalTrigger(seconds=60)`，`every` 只用于“全局节奏提示” | 12/tick 的硬顶必须解除，但解除后单 tick 变长会撞 `misfire_grace_time` |
| `max_instances=1` / `coalesce=True` / `misfire_grace_time` | **保留**（`runner.py:328-329,361-362`） | `WRITE_LOCK`（`collector_runner.py:41`）已把写串行化，多实例只会重复下载 |
| 单 tick 时长 | 新增硬截止 `run_tick(deadline_seconds=50)` | tick=60s 且截止 50s ⇒ 永不重叠；剩余到期源留到下一 tick（`next_run_at` 未推进，天然排队） |
| job 体 | `_job_collect`（`runner.py:95-108`）内部替换为 `registry.health_service.claim_due()` + `collector_runner.run_many()` | **采集落地仍然走 `run_one/run_many`**，`collection_jobs` 契约（C12）与前端面板不变 |
| 顺手修的缺陷 | `runner.py:251,267,282,300` 的 `log.exception` 未定义（该文件无 logger） | v0.6 改动这四个异常路径时必须先 `log = logging.getLogger("iw.scheduler")`，否则熔断/告警路径会抛 `NameError`（A3 §0-6 已定位） |

**锁与 `max_instances` 的具体风险与对冲**：

- 风险 A：`run_many` 内 `ThreadPoolExecutor(max_workers=4)`（`collector_runner.py:341-356`）在 tick 变密后叠加 → 同域并发超限。对冲：`HttpClient` 的 `per_host_semaphore=1` + 全局 `max_concurrency` 只从 DB 读（顺带修 A1 §5“DB 的 `per_domain_interval_sec` 被无视”的 bug：v0.6 的限速参数**只从 DB 设置读**）。
- 风险 B：`misfire_grace_time` 超时被丢弃 → 看起来“调度器不干活”。对冲：`_state["last_result"]["deadline_hit"]` 计数 + `/registry/health/overview` 暴露 `tick_overrun_count`；连续 3 次超限自动把 `max_sources_per_tick` 降半并写 `review_queue(reason_code="SCHEDULER_OVERLOAD")`。
- 风险 C：多进程（`uvicorn --reload`）双调度器。现有锁文件机制（`runner.py:68-92`）已覆盖，v0.6 不动它；但**认领写入必须走独立 sqlite 连接 + `BEGIN IMMEDIATE`**，不能依赖进程内锁。

---

## 6. 健康与漂移检测

### 6.1 判定规则与阈值（全部可配，落在 `DEFAULT_SETTINGS["registry"]`）

| # | 规则 | 阈值 | 需要的基线 | 触发结果 |
|---|---|---|---|---|
| H1 | 鉴权墙连击 | 401/403/451 连续 **2** 次 | — | `status=suspended`，`error_type=AUTH_REQUIRED`/`ACCESS_RESTRICTED`，`review_queue(ROBOTS/TOS)` |
| H2 | 下线连击 | 404/410 连续 **3** 次 | — | `status=dead`（可 `dead → verified` 复活） |
| H3 | 服务端错误连击 | 5xx 连续 **3** 次 | — | `status=degraded`，`backoff_level=2` |
| H4 | 熔断 | 5xx/超时 连续 **5** 次，或 24h 内 `breaker_open` 次数 ≥3 | — | `breaker_state=open`，`cooldown=15min*2**(level-1)`（上限 4h） |
| H5 | 429 / `Retry-After` | 不算失败 | — | 只设 `backoff_until`（尊重 header，缺省 30min），`consecutive_failures` 不变 |
| H6 | 条目数塌陷 | `items < max(1, 0.4 * median(last 5 ok runs))` 且 median ≥3，连续 **2** 次 | 近 5 次成功运行的 `items` 中位数 | `drift_flags += ITEM_COLLAPSE` |
| H7 | 日期字段消失 | `date_field_coverage.with_any_date` 从 ≥0.8 掉到 ≤0.2，连续 **2** 次 | feed 覆盖统计（`feeds.parse_feed` 产出） | `drift_flags += DATE_FIELD_LOST` |
| H8 | 正文长度漂移 | `median(text_chars)` 下降 >**55%**，连续 2 次；或 `p90 < 300` | 近 5 次 `probe_runs.text_chars` | `drift_flags += TEXT_SHORTER` |
| H9 | 格式变更 | `observed_format` 从 `rss/atom/rdf/json` 变为 `html/csv/binary`，连续 **2** 次 | `source_health.observed_format_prev` | `drift_flags += FORMAT_CHANGED`；建议 `adapter` 走 `degradation_path=feed_to_sitemap` |
| H10 | 选择器腐烂 | `html_list` 返回 0 条，且此前 3 次均 ≥1 | 近 3 次成功 | `drift_flags += SELECTOR_ROT`，`adapter` 建议改 `html_detail` |
| H11 | 编码告警 | `U+FFFD` 比例 >**0.02** 或 `cjk_chars==0` 且声明语言为 zh/ja | 单次即可 | `probe_issues(ENCODING_WARNING)` + `drift_flags += ENCODING_BROKEN` |
| H12 | 长期降级 | `status=degraded` 持续 **7** 天 | `source_status_history` | `review_queue(DRIFT_DEGRADED_7D, due_in_days=5)` |

**漂移分** `drift_score ∈ [0,100]`（加权和，封顶 100）：

```
drift_score = min(100, 22*FORMAT_CHANGED + 20*ITEM_COLLAPSE + 16*DATE_FIELD_LOST
                       + 16*TEXT_SHORTER + 14*SELECTOR_ROT + 12*ENCODING_BROKEN)
```

`drift_score >= 60` ⇒ `status=degraded` + 复核入队；`>= 85` 连续 3 次 ⇒ 建议 `status=suspended`（仍需人工确认，**不自动**）。

**硬性克制（对齐 01 文档 §2）**：`stability` 维度单次探测封顶 0.5；`lts_stable` 单次探测恒 `None`；任何“长期稳定”结论必须来自 ≥2 次跨日探测且 `probe_issues` 无 `LTS_OVERCLAIM`。

### 6.2 状态迁移

白名单与 04 文档 §7 逐条一致（`service.STATUS_TRANSITIONS`）：

```
candidate  → probed | retired
probed     → verified | dead | retired | candidate
verified   → active | degraded | suspended | dead | retired
active     → degraded | suspended | dead | retired
degraded   → active | suspended | dead | retired
suspended  → active | dead | retired
dead       → retired | verified
retired    → （终态）
```

- 不在白名单 → `409 INVALID_STATUS_TRANSITION`，并**自动**入 `review_queue(reason_code="MANUAL_STATUS_OVERRIDE")`。
- `verified → active` 是唯一进入生产采集的边，**只能**由 `POST /registry/review-queue/{id}` 的 `review_result="approve_active"` 触发（人工），或由 `settings.registry.auto_activate_verified=true` 时由 `import_service.commit_import()` 触发——**默认 false**，保持 04 文档 §7 的“验证工具不得自行置 active”。
- 每次迁移写 `source_status_history`（`from/to/reason_code/actor/probe_id`），永不清除。

### 6.3 告警落点

| 层 | 落点 | 内容 |
|---|---|---|
| 表 | `probe_runs` | 单次事实（HTTP/耗时/字节/五级判定） |
| 表 | `probe_issues` | 问题行（code/severity/evidence_ref） |
| 表 | `source_health` | 连续失败/退避/熔断/漂移分与 flags |
| 表 | `source_status_history` | 状态迁移留痕 |
| 表 | `review_queue` | 需要人工决策的事项 + 时限 `due_at` |
| API | `GET /registry/health/overview`、`/registry/health/sources`、`/registry/drift`、`/registry/review-queue` | 见 §7 |
| 前端 | `pages/Sources.tsx` 端点表新增列 `health.drift_score / health.breaker_state / next_run_at`；新页 `pages/Registry.tsx` 的“健康”页签 | 复用现有 `endpointStatusMeta` 风格的徽章组件 |

---

## 7. API 契约草案

公共约定：全部挂在 `/api/v1/registry`；错误体沿用 `api/common.py:11-17` 的 `{"error": {"code","message","detail"}}`；分页沿用 `api/common.py:20-29` 的 `Page`（`items/total/page/size/pages`）。
**权限模型**（当前仓无鉴权，`main.py` 无 auth 中间件，故必须显式定义）：

- `local_only`（全部端点默认）：`request.client.host ∈ {"127.0.0.1","::1"}`，否则 `403 LOCAL_ONLY`。依据：默认只监听本地（`config.py:55`）。
- `admin`（改状态/删除/提交导入）：在上者基础上要求请求头 `X-IW-Confirm: <batch_id|source_id>` 与目标一致，防误触发；不匹配 → `428 CONFIRM_REQUIRED`。

| # | 方法/路径 | 参数 / 请求体 | 响应 | 错误码 | 权限 |
|---|---|---|---|---|---|
| 1 | `GET /registry/meta` | — | `{statuses[], adapters[], error_types[], group_reasons[], access_modes[], registry_version, cache_version}` | — | local_only |
| 2 | `GET /registry/sources` | `q, status[], role[], organization_id, publisher_id, group_id, domain_category, access_mode, observed_format, has_probe, min_quality, drift_min, sort=next_run\|quality\|drift, page, size` | `Page<SourceCard>`（`SourceCard` = 06 schema 的 `source` 子集 + `health{drift_score,breaker_state,next_run_at}`） | 400 `BAD_FILTER` | local_only |
| 3 | `GET /registry/sources/{source_id}` | `include=channels,group,probe,health,history` | `{source, channels[], group, probes[], health, history[], material_stats}` | 404 `REGISTRY_SOURCE_NOT_FOUND` | local_only |
| 4 | `POST /registry/sources` | body: schema `source`（除 `source_id` 外必填项）+ `dry_run:bool=false` | `201 {source_id, created}` / `200 {dry_run, conflict[]}` | 409 `DUPLICATE_ENDPOINT`、422 `IMPORT_SCHEMA_INVALID`、422 `GROUP_REASON_MISSING` | admin |
| 5 | `PATCH /registry/sources/{source_id}` | 白名单字段：`display_name, adapter, adapter_config, poll_interval_minutes, priority_class, schedule_rule, enabled, legal.notes, access_mode, role, independence_key`（后者需 `reason`） | `{source_id, changed[]}` | 404；422 `PROBE_REQUIRED`（改 `endpoint`/`adapter` 后必须先探测）；409 `IDENTITY_CONFLICT` | admin |
| 6 | `DELETE /registry/sources/{source_id}` | `?purge=false` | `{source_id, soft_deleted:true}` | 409 `HAS_REFERENCES`（purge 且被引用） | admin |
| 7 | `POST /registry/sources/{source_id}/probe` | `{detail:true, force:false, requests_budget:3}` | `201 ProbeRecord`（= `probe_runs` + `issues[]`） | 404；429 `PROBE_BUDGET_EXCEEDED`（15 分钟内重复且非 force）；409 `ROBOTS_DISALLOW` | local_only |
| 8 | `POST /registry/probe` | `{source_ids[]\|filters, concurrency:4, detail:true, dry_run:false}` | `202 {batch_id, queued, skipped[]}` | 422 `EMPTY_SELECTION`；429 `BATCH_BUSY` | admin |
| 9 | `GET /registry/probes` | `source_id, since, failure_only, min_level, page, size` | `Page<ProbeRow>` | — | local_only |
| 10 | `GET /registry/probes/{probe_id}` | — | `{probe, issues[], record}` | 404 `PROBE_NOT_FOUND` | local_only |
| 11 | `POST /registry/import` | `{mode:"dry_run"\|"commit", source_kind:"json"\|"csv"\|"gemini_delivery", payload\|input_ref, schema_version:"v0.6", on_conflict:"report"\|"update"\|"skip"}` | dry_run → `200 ImportReport`；commit → `202 {batch_id, status}` | 422 `IMPORT_SCHEMA_INVALID`、409 `IMPORT_CONFLICT`、429 `BATCH_BUSY` | admin（commit 需 confirm） |
| 12 | `GET /registry/imports` / `GET /registry/imports/{batch_id}` | `status, page` | `Page<BatchRow>` / `ImportReport`（含 `diff_summary`、`validator_report`） | 404 `BATCH_NOT_FOUND` | local_only |
| 13 | `POST /registry/imports/{batch_id}/rollback` | `{reason}` | `202 {batch_id: new_rollback_batch}` | 409 `NOT_ROLLBACKABLE`（已 rolled_back 或有后续依赖） | admin |
| 14 | `GET /registry/health/overview` | `window_days=7` | `{by_status{}, by_breaker{}, by_quality_tier{}, drift_buckets{}, due_backlog, tick_overrun_count, top_failing[], stale_claims}` | — | local_only |
| 15 | `GET /registry/health/sources` | `status, breaker_state, drift_min, backoff_active, limit` | `{items:[{source_id,display_name,status,breaker_state,consecutive_failures,backoff_until,drift_score,drift_flags,next_run_at,last_error_type}]}` | — | local_only |
| 16 | `GET /registry/drift` | `since, flag, source_id, limit` | `{items:[{source_id, flag, from, to, detected_at, probe_id, evidence}]}` | — | local_only |
| 17 | `GET /registry/review-queue` | `status=open, reason_code, subject_type, due_before, page` | `Page<ReviewItem>` | — | local_only |
| 18 | `POST /registry/review-queue/{review_id}` | `{review_result:"approve_active"\|"keep"\|"merge_group"\|"retire"\|"reject", review_note, group_id?}` | `{review_id, status, applied:[{subject_id, from, to}]}` | 404；409 `REVIEW_STALE`（已非 open）；409 `INVALID_STATUS_TRANSITION` | admin |
| 19 | `POST /registry/review-queue/{review_id}/assign` | `{assignee}` | `{review_id, status:"in_progress"}` | 404 | admin |
| 20 | `GET /registry/groups` | `organization_id, reason, page` | `Page<{group_id, display_name, group_reason, member_count, independence_key, primary_only}>` | — | local_only |
| 21 | `POST /registry/groups` | `{display_name, group_reason, organization_id, member_source_ids[], evidence_refs[]}` | `201 {group_id}` | 422 `GROUP_REASON_MISSING`；409 `GROUP_ALREADY_BOUND`（source 已属其他 group） | admin |
| 22 | `POST /registry/groups/{group_id}/members` | `{source_id, member_role, confidence}` | `{group_id, member_count}` | 404；409 `GROUP_ALREADY_BOUND` | admin |
| 23 | `DELETE /registry/groups/{group_id}/members/{source_id}` | — | `{group_id, member_count}` | 404 | admin |
| 24 | `GET /registry/independence/summary` | `domain_category, window_days` | `{sources, publishers, organizations, groups, primary_only_orgs, index_role_sources, inflation_ratio}`（对齐 04 文档 §11 六行表） | — | local_only |
| 25 | `GET /registry/independence/compute` | `event_id` 或 `article_ids=1,2,3`；`level=group\|org` | `{level, independent_count, materials, publishers, pairs[]}` | 422 `EMPTY_SELECTION` | local_only |
| 26 | `GET /registry/export` | `format=csv\|json, status, organization_id, include=probe,quality,legal` | `text/csv` 或 schema-conformant JSON（文件流） | 422 `BAD_FORMAT` | local_only |
| 27 | `POST /registry/export` | `{filters, format, include[]}` | `{path, records}`（写入 `data/runtime/exports/`） | 422 | admin |
| 28 | `GET /registry/organizations` | `q, parent_missing, publishers_gt=3` | `Page<{organization_id, display_name, canonical_domain, publishers, sources, roles}>` | — | local_only |
| 29 | `POST /registry/organizations/{organization_id}/merge-preview` | `{candidate_organization_ids[]}` | `{impact:{sources, publishers, independence_delta}, blockers[], r_rules[]}`（**只预览，不执行**） | 409 `MERGE_BLOCKED` | admin |
| 30 | `GET /registry/adapters` | — | `{items:[{kind, config_schema, sources_count, healthy_count}]}` | — | local_only |

响应示例（`SourceCard`）：

```jsonc
{
  "source_id": "src_k3m7q2xvbn4p7tza",
  "display_name": "SEC EDGAR 8-K Atom",
  "organization_id": "org_7hq2m4vbn8ptksxz",
  "publisher_key": "pub_9dfa2k3m5n7p1q4r",
  "source_group_id": "grp_2ab4cd6ef8gh0ijk",
  "independence_key": "org_7hq2m4vbn8ptksxz",
  "role": "primary",
  "endpoint": "https://www.sec.gov/cgi-bin/browse-edgar?...",
  "endpoint_kind": "atom",
  "adapter": "feed_default",
  "access_mode": "open",
  "status": "active",
  "quality": {"score": 88.5, "tier": "A", "access": 1.0, "metadata": 0.9,
               "freshness": 0.9, "authority": 0.9, "stability": 0.5, "legal": 1.0},
  "legal": {"robots_status": "allowed", "license": "gov_open_data"},
  "health": {"consecutive_failures": 0, "breaker_state": "closed",
              "drift_score": 0.0, "drift_flags": [], "next_run_at": "2026-11-29T20:00:00"},
  "legacy": {"ep_id": "E1a2b3c4d5e", "pub_id": "P9f8e7d6c5b"}
}
```

---

## 8. 迁移与兼容计划

### 8.1 Alembic `0011_v06_registry.py`（新建）

```python
revision = "0011_v06_registry"
down_revision = "0010_v05_weak_signals"     # backend/migrations/versions/0010_v05_weak_signals.py:6
```

`upgrade()` 的**唯一允许的四类操作**（全部带 `if_not_exists` / 存在性判断）：

1. `op.create_table(...)` × 12：`organizations, registry_sources, registry_channels, source_groups, source_group_members, probe_runs, probe_issues, source_health, material_links, import_batches, review_queue, source_status_history`。
2. `op.create_index(..., if_not_exists=True)` × 约 26（见 §2.3 每张表的 `__table_args__`）。
3. `op.add_column("publisher", ...)` × 8（`runtime_*`，全部 `nullable=True`）+ `op.add_column("events", "independence_shadow"/"independence_mode")`。
4. `op.create_index("ix_publisher_independence", "publisher", ["runtime_independence_key"], if_not_exists=True)`。

**严禁**：`drop_column` / `rename` / 改既有列类型 / 改既有唯一约束 —— 因为 SQLite 这些操作都要重建表，会撞 §1.3 的兼容模式与 C1–C12 契约。

`downgrade()`：仅删 0011 新建的表与索引，并用 `op.batch_alter_table("publisher")` 去掉 `runtime_*` 列（batch 模式会重建表，故 downgrade 必须在**备份后**执行，见 8.4）。

### 8.2 `ensure_v06_columns()`（幂等补丁，新建于 `internal/schema.py`）

照 `ensure_v042_columns()`（`internal/schema.py:46-96`）的结构写一个新函数，并在 `create_all()`（`internal/schema.py:99-103`）末尾追加调用：

```python
def ensure_v06_columns() -> None:
    specs = {
        "publisher": [("runtime_org_id", "VARCHAR(24)"), ...],
        "events":    [("independence_shadow", "INTEGER"), ("independence_mode", "VARCHAR(12)")],
    }
    # 与 ensure_v042_columns 同构：sqlite_master 查表存在 → PRAGMA table_info 查列 → ALTER ADD COLUMN
    # 追加：CREATE INDEX IF NOT EXISTS ix_publisher_independence ...
    # 追加：对 registry_sources 若不存在则整表 CREATE（create_all 已建，此处仅兜底裸 sqlite 测试库）
```

要求：
- **只加不删**；重复调用无副作用（用 `PRAGMA table_info` 判存在）。
- 不执行任何 `UPDATE`/回填（回填是显式脚本，见 8.3），避免启动变慢与隐式数据修改。
- 同时在 `DEFAULT_SETTINGS`（`internal/schema.py:33-43`）新增 `registry` 段：

```python
"registry": {"enabled": True, "independence_mode": "org",
             "max_sources_per_tick": 24, "max_requests_per_tick": 120,
             "max_bytes_per_tick": 209715200, "retry_backoff_seconds": 60,
             "backoff_cap_seconds": 21600, "breaker_threshold": 5,
             "breaker_cooldown_minutes": 15, "drift_degrade_threshold": 60,
             "probe_retention_days": 180, "auto_activate_verified": False,
             "per_host_interval_sec": 2.0, "robots_cache_hours": 24}
```

（`ensure_defaults()`（`internal/schema.py:106-123`）只写缺失 key，所以老库会自动补上这 15 个键。）

### 8.3 旧数据回填映射规则

`backend/scripts/backfill_v06_registry.py`（新建）→ 调 `import_service.backfill_from_phase1()`；**幂等**，可反复跑，`dry_run=True` 先出报告。

| Phase-1 来源 | 目标 | 映射规则 |
|---|---|---|
| `publisher` 行 | `organizations` | `canonical_domain = publisher.domain`；先查 `organization_overrides.yaml`（`ORGANIZATION_DOMAINS`，来自 `se_v06/registry_build.py:41-223`），命中则归并到同一 `organization_id`；`extra_domains` 收集该 org 下所有 `publisher.domain`。**保证 `pub_id` 原有行数不变** |
| `publisher` 行 | `publisher.runtime_*` | `runtime_org_id`；`runtime_independence_key = organizations.independence_key`；`runtime_role` 由 TLD/名单推断（`gov/edu/int` 与 `se_v06/registry_build.py:315` 的 `AUTHORITY_BY_TLD` 同源）→ `primary`，`API_HOST_MAP`（`collectors/api_adapters.py:447-455`）命中的聚合库 → `index` |
| `channel` 行 | `registry_channels` | 仅对“已有对应 source”的 channel 建行（`ch_id` → `legacy_ch_id`，`slug = slugify(channel_name)`） |
| `endpoint` 行 | `registry_sources` | `legacy_ep_id = ep_id`；`endpoint_url_key = url_key(url)`；`endpoint_kind`：`rss→rss/atom`、`api→json_api`、`listing→html_list`、`homepage→html_detail`；**状态映射**见下表；`enabled = (存在 enabled 的 subscription)`；`next_run_at = COALESCE(endpoint.last_run_at, now)` |
| `subscription` 行 | `registry_sources` 调度字段 | `poll_interval_minutes = max(5, frequency_minutes)`（同 `collector_runner.py:374`）；`priority_class = priority`（同 `models.py:175` 语义）；`adapter` 由 `Subscription.collector/adapter` 推定 |
| `endpoint.etag/last_modified/cursor` | `registry_sources` 同名列 | 原值复制（不重置，否则下次全量抓） |
| `endpoint.consecutive_failures` | `source_health` | 原值；`breaker_state='closed'`（不追溯，避免上线即批量熔断） |

`endpoint.status`（Phase-1 枚举，`internal/import_sources.py:150-152`）→ v0.6 `registry_sources.status`：

| Phase-1 status | v0.6 status | 说明 |
|---|---|---|
| `VERIFIED_ACTIVE` / `VERIFIED_LOW_FREQUENCY` | `active`（有订阅）/ `verified`（无订阅） | 唯一允许直接进 active 的回填路径（历史已被人工订阅过） |
| `VERIFIED_MANUAL` | `verified` + `access_mode='manual'` | 需人工复核才 active |
| `AUTH_REQUIRED` / `PAID_REQUIRED` / `ACCESS_RESTRICTED` | `suspended` + `access_mode='institutional'/'blocked'` | 进 `review_queue` |
| `ADAPTER_REQUIRED` | `probed` + `endpoint_kind='html_list'` | 待配选择器 |
| `UNVERIFIED` | `candidate` | 未探测 |
| `INACTIVE` / `INVALID` | `retired` | 终态，保留历史 |

实测基数量级（A1 §1.1）：`endpoint` 2985 行、其中 `NOT_VERIFIED` 2908 行、`subscription` 75/71 启用 —— 回填后 `registry_sources` 约 2985 行、`active` 约 71 行，其余 2900+ 行为 `candidate/probed`，**不会**进入调度队列（`claim_due` 只选 `verified/active/degraded`，§5.2）。

### 8.4 回滚方案与备份时机

| 阶段 | 动作 | 回滚手段 |
|---|---|---|
| T-1（部署前） | `POST /api/v1/backup`（`api/system.py:135`）→ `data/runtime/backups/`，并复制 `scheduler.lock` | 直接覆盖回退 |
| T0（迁移） | `alembic upgrade head`；若失败 → `ensure_v06_columns()` 仍能让应用在“只有新表、无新列”状态下启动（幂等补丁会补齐列） | `alembic downgrade 0010_v05_weak_signals`（先停调度器：`POST /api/v1/system/pause`） |
| T1（回填 dry-run） | `backfill_from_phase1(dry_run=True)` 出报告 | 无副作用 |
| T2（回填 commit） | 只写 v0.6 新表 + `publisher.runtime_*`/`events.*` 影子列 | 删新表行即可；`publisher` 的 `runtime_*` 全部 `NULL` 时 **≤ v0.5 行为逐字等价** |
| T3（切换采集） | `settings.registry.enabled=true` 后 `claim_due` 生效 | `enabled=false` 一键回退到 `collector_runner.due_subscriptions()`（`collector_runner.py:359-376` 保留不删） |
| T4（切换独立性口径） | `independence_mode` 从 `pub_id` → `org` | 改回 `pub_id` 即刻恢复；影子列保留可比对数据 |

**双写窗口（建议 ≥14 天）**：T3/T4 期间，`collector_runner` 与 `registry` 都能采集；`events` 的 `independent_source_count` 与 `independence_shadow` 同时写；`endpoint_status_history` 与 `source_status_history` 同时写（C11）。窗口结束的判据写进验收：`|canonical - shadow| / canonical` 在全部事件上的分布与 `04` 文档 §11 的 1.58× 区间一致，且无 `IDENTITY_CONFLICT` 未决项。

---

## 9. 风险清单（13 条）

| # | 风险 | 触发条件 | 影响 | 缓解 |
|---|---|---|---|---|
| R1 | **改坏 v0.5 独立性计数** | `publisher_key_of()` 前置分支写错，或 `runtime_independence_key` 回填把两个真独立机构并到一个 org | 弱信号门禁 `>=2` 被系统性击穿或反向全灭（`detector.py:587`），事件 `+2.5/源`（`cluster.py:496`）整体漂移 | ①影子列 `events.independence_shadow` 保留旧口径；②`independence_mode` 可一键回退；③`reconcile_independence()` 只报 `IDENTITY_CONFLICT` 不自动改；④上线前用当前 2571 篇文章做双口径对照，差异 >5% 阻断发布 |
| R2 | **调度器抢占写锁** | tick 从 5min 改 1min，`WRITE_LOCK`（`collector_runner.py:41`）+ 认领事务与 `ai_batch`/`event_cluster` 撞车 | `database is locked`（`db.py:38` 只给 30s busy_timeout）、任务丢轮 | ①认领事务只做 1 条 `UPDATE`（毫秒级）；②tick 硬截止 50s；③写阶段仍串行化在 `WRITE_LOCK`；④`/health` 暴露 `tick_overrun_count`，连续 3 次自动降半 `max_sources_per_tick` |
| R3 | **探针打爆外部站点** | 批量探测 `POST /registry/probe` 并发 6（照 `research/sources.py:281-285` 的旧行为）或 141 源同时 probe | 被封 IP、违反 01 文档 §4.3 的“明令禁止” | ①并发上限硬编码 4，同主机信号量 1；②`RequestBudget` 每源 ≤3 请求；③`RATE_LIMIT` 下限 1.0s（沿用 se_v06 `max(1.0, …)`）；④robots `disallow` 立即终止；⑤`PROBE_BUDGET_EXCEEDED`（同源 15min 内不可重复探测） |
| R4 | **前端契约破坏** | 改 `collection_state` 枚举、改 job id、删 `/publishers` 字段 | `pages/Sources.tsx`、`Collect.tsx`、`System.tsx` 白屏或徽章空白 | ①`COLLECTION_STATES`（`api/sources.py:16-17`）与 job id 列表（`runner.py:331-359`）列入“只增不改”清单；②所有 v0.6 字段以**新键**返回；③CI 加 `frontend/src/api.ts` 的端点快照测试 |
| R5 | **`quote_verified` 的字符偏移失准** | 新适配器改变 `clean_content` 的清洗/截断顺序（如先截 200k 再清洗） | `quote_verifier` 的 `snippet == article_text[char_start:char_end]`（`research/quote_verifier.py:7,99-121`）全线失败，`verified_evidence_count` 归零 | 采集侧**禁止**改 `clean_content` 生成路径（不变量 C6）；`collector_runner.py:260` 的 `[:200000]` 截断点保持；新增 pytest 断言“截断后偏移仍精确”（A2 §8.2 第 8 条空白） |
| R6 | **`create_all()` 与 Alembic 双轨漂移** | 新模型只在 models.py 定义，忘了写 0011；或 0011 加了列但没加进 `ensure_v06_columns()` | 老库缺表/缺列，`OperationalError: no such table` | ①三处一致性测试：`create_all()` 建的库与 `alembic upgrade head` 建的库做 `sqlite_master` + `PRAGMA table_info` 全量 diff；②新表清单写进 0011 的 `EXPECTED_TABLES` 常量并在测试里断言 |
| R7 | **回填把 2985 行 endpoint 一次性搬进调度** | `next_run_at` 全填 `now` | 上线瞬间 2985 个候选争抢，tick 过载 | ①只回填 `active/verified`；②其余 `next_run_at=NULL`（`claim_due` 的 `next_run_at <= now` 对 NULL 恒假，天然排队）；③`max_sources_per_tick=24` |
| R8 | **robots/crawl-delay 改变既有行为** | 新 `HttpClient` 严格执行 `Crawl-delay` | 原本能采的源变慢甚至被暂停 | ①robots 结果只做**记录 + suspended**，不静默降低频率；②`robots_cache_hours=24` 避免每轮抓 robots；③首次上线只对 `probe` 强制 robots，`collect` 走“已记录 verdict” |
| R9 | **`simhash` 溢出 SQLite INTEGER** | `simhash64` 返回无符号 64 位（`fingerprint.py:41`） | 写入负值或 `OverflowError` | `material_links.simhash` 存**有符号** `((h + 2**63) % 2**64) - 2**63`，比较时同域转换；加单测覆盖 `0xFFFFFFFFFFFFFFFF` |
| R10 | **`upsert` 语义冲突：导入覆盖人工修订** | `import` 的 `on_conflict="update"` 覆盖人工改过的 `adapter_config`/`priority_class` | 人工配置丢失，且无法追溯 | ①`import_batches.diff_summary` 必须列出每个被改字段的旧值；②`on_conflict` 默认 `report`（不写库）；③人工修订过的行打 `manual_locked` 标记（`registry_sources.legal` JSON 里 `manual_fields[]`），导入跳过并报 `IMPORT_CONFLICT` |
| R11 | **状态机被自动化绕过** | 有人在 `health_service` 里直接 `row.status = "active"` | 违反 04 文档 §7 的 I5，未验证源进生产 | ①`status` 的写入口**只允许** `service.transition()`；②加一个 `@event.listens_for(RegistrySource, "before_update")` 断言 status 变更必经 `transition`（用 `_transition_token` 上下文变量）；③`probe_issues` 对 `active` 而无 `probe_runs.sample_parsed=true` 的行报错 |
| R12 | **`lts_stable` / `stability` 被单次探测抬高** | 移植时误把 `capability_score` 或 `sample_parsed` 映射到 `stability` | 04 文档 I6 被破坏，Stage G 的 `LTS_OVERCLAIM` 失去意义 | ①`probe_runs.lts_stable` 恒 `None`（代码层 `default=None` 且 `persist_probe` 强制覆盖）；②`quality_score` 的 `stability` 传入值 `min(0.5, x)`；③单测断言 |
| R13 | **`probe_runs`/`collection_jobs` 无限增长** | 每 tick 每源一行 | 半年后百万行、面板变慢 | ①`probe_retention_days=180` 的清理任务挂在 `fts_sync` job 内（不新增 job）；②`collection_jobs` 保留 90 天（同样挂现有 job）；③清理必须“先归档到 JSON 再删” |

---

## 10. 文件所有权表（并行开发的写冲突边界）

> 规则：**一个文件只有一个 owner**；跨 owner 的改动通过“先改签名 → owner 实现”两步走，禁止两人同时编辑同一文件。
> `lead` = 本文作者（架构），负责契约/常量/状态机表，不改业务实现。

| 文件 | 状态 | 唯一 owner | 说明 |
|---|---|---|---|
| `research/v0.6/source_engineering/_notes/architecture_v06.md` | 新建 | **lead** | 本文件 |
| `backend/app/registry/__init__.py` | 新建 | **lead** | 只做注册与导出 |
| `backend/app/registry/models.py` | 新建 | **lead** | 表结构 = §2.3，改动需 lead 批准 |
| `backend/app/registry/service.py` | 新建 | backend-registry | 常量表由 lead 维护，函数由 registry 实现 |
| `backend/app/registry/import_service.py` | 新建 | backend-registry | |
| `backend/app/registry/adapter_registry.py` | 新建 | **lead** | `Adapter` 接口与 `ErrorType` 是契约 |
| `backend/app/registry/fetch.py` | 新建 | backend-collect | 移植 se_v06 的 HTTP 层 |
| `backend/app/registry/probe_service.py` | 新建 | backend-registry | |
| `backend/app/registry/health_service.py` | 新建 | backend-registry | 阈值来自 lead 的 `DEFAULT_SETTINGS` |
| `backend/app/registry/adapters/*.py` | 新建 | backend-collect | 8 个适配器 |
| `backend/app/api/registry.py` | 新建 | backend-registry | 契约以 §7 为准 |
| `backend/app/internal/schema.py` | 改 | backend-registry | 只加 `ensure_v06_columns()` + `DEFAULT_SETTINGS["registry"]` |
| `backend/migrations/versions/0011_v06_registry.py` | 新建 | backend-registry | |
| `backend/app/models.py` | 改 | **lead** | 仅追加末尾 `from . import registry.models` 一行 |
| `backend/app/events/source_identity.py` | 改 | backend-registry | `publisher_key_of` / `material_key_of` / 影子写 |
| `backend/app/signals/detector.py` | 改 | backend-registry | 仅 `pub_key`/`mat_key` 两行（第 464-465 行） |
| `backend/app/services/collector_runner.py` | 改 | backend-collect | ①入库写 `source_identity`；②`_prepare_item` 透传 `pdf_bytes/content_type`；③`_maybe_autopause` 改为不自动停用 |
| `backend/app/collectors/http.py` | 改 | backend-collect | 内部委托 `registry/fetch.py`，保持对外函数签名 |
| `backend/app/collectors/rss.py` | 改 | backend-collect | 复用 `feeds.py` 的解析器 |
| `backend/app/collectors/api_adapters.py` | 改 | backend-collect | 接上 `etag/last_modified`（当前收了不用） |
| `backend/app/scheduler/runner.py` | 改 | backend-collect | ①`_job_collect` 体替换；②`IntervalTrigger(seconds=60)`；③补 `log = logging.getLogger(...)` |
| `backend/app/main.py` | 改 | **lead** | 仅在 `main.py:53-55` 的路由元组加 `registry_api.router` |
| `backend/scripts/backfill_v06_registry.py` | 新建 | backend-registry | |
| `backend/config/registry/organization_overrides.yaml` | 新建 | **lead** | 数据源自 `se_v06/registry_build.py:41-315` |
| `backend/tests/test_v06_registry.py` | 新建 | backend-registry | 身份/URL/状态机/独立性 |
| `backend/tests/test_v06_adapters.py` | 新建 | backend-collect | 适配器 + `HttpClient`（含 304/退避/预算） |
| `backend/tests/test_v06_scheduler.py` | 新建 | backend-collect | `claim_due` 幂等 / 饥饿回归 / 认领回收 |
| `backend/tests/test_v06_compat.py` | 新建 | **lead** | 契约守护：`COLLECTION_STATES`、job id 列表、`create_all()` vs alembic diff、`quote` 偏移 |
| `frontend/src/pages/Registry.tsx` | 新建 | frontend | registry 列表/筛选/详情抽屉 |
| `frontend/src/pages/RegistryImport.tsx` | 新建 | frontend | 导入向导（dry-run 对比 → commit） |
| `frontend/src/pages/ReviewQueue.tsx` | 新建 | frontend | 复核队列 |
| `frontend/src/api.ts` | 改 | frontend | 仅**追加** `registry*` 方法，不动既有 227 行 |
| `frontend/src/pages/Sources.tsx` | 改 | frontend | 加 `health` 列；不改既有状态徽章逻辑（`Sources.tsx:99,457`） |
| `frontend/src/components/HealthBadge.tsx` | 新建 | frontend | 漂移/熔断徽章 |

写冲突防线：`registry/*` 归 registry，`collectors/* + services/* + scheduler/*` 归 collect，`frontend/*` 归 frontend，`models.py`/`main.py`/契约文件归 lead。四组唯一交叉点是 `internal/schema.py` 与 `events/source_identity.py`——前者已指定 registry owner，后者 registry owner 必须提前 24h 通知 collect（因为 `collector_runner` 要写 `source_identity`）。

---

## 附录 A · 决策速查（无“待定项”）

| 问题 | 结论 |
|---|---|
| 复用还是新建 `publishers_v2`？ | **扩展既有 `publisher`（ALTER 加 `runtime_*` 列）**，另建 `organizations` |
| `materials_v2` 还是 material_link？ | **`material_links`**（材料本体仍是 `articles`） |
| 调度器新增 job 还是改现 job？ | **改现 job**（job id 与触发器列表不变） |
| 采集单位是 `endpoint` 还是 `registry_sources`？ | **`registry_sources`**（`endpoint` 保持 Phase-1 镜像语义） |
| 正文提取/日期瀑布替换还是扩展？ | **扩展**（`processing/extract.py` L1–L8 与 `research/date_extractor.py` 保留为门面） |
| 独立性计数默认口径？ | **`org`**（`independence_mode="org"`），影子列保留 `pub_id` 口径 |
| `verified → active` 谁触发？ | **人工复核**（`auto_activate_verified` 默认 `false`） |
| 自动停用订阅（`_maybe_autopause`）保留吗？ | **不保留**：改为 `degraded + breaker_open`，只有 `dead/suspended` 停采且可自动复活 |
| `lts_stable` | 单次探测恒 `null` |
| 304 的记录状态 | `OK` + `detail.cache_hit=true`（不再记 `EMPTY`） |
| 权限 | `local_only`（loopback）+ `admin`（confirm header），无账号体系 |

## 附录 B · 移植时必须保持逐值一致的常量

`service.SOURCE_KINDS`、`ACCESS_MODES`、`STATUSES`、`STATUS_TRANSITIONS`、`GROUP_REASONS`、`QUALITY_WEIGHTS`（0.25/0.20/0.15/0.20/0.10/0.10）、质量分档（A≥80/B≥65/C≥50/D≥30/E<30）、`capability_class` 权重（L1 20/L2 25/L3 20/L4 35）、`MIN_USABLE_TEXT=300`。
来源：`se_v06/registry.py:220-243,394-424`、`se_v06/probe.py:35`、`06_SOURCE_REGISTRY_SCHEMA.json` 的 enum 列表。任何偏离都会让 `07/08` 交付物与库内数据不可比。
