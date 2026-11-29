# 10 · 生产集成交接（研究 → 生产）

> 面向：v0.6 后端维护者、Antigravity、后续研究者。
> 目的：让接手者知道**研究成果落在哪些文件**、**怎么用**、**哪些还没做**。不需要重读全部源码。
> 状态时间点：2026-11-29；分支 `dev/v0.6`（基线 `dev/v0.5`）。

---

## 1. 一页速览

| 研究成果 | 生产落点 | 状态 |
|---|---|---|
| 六层来源身份模型（`04`） | `backend/app/registry/models.py`（12 张表）+ `identity.py`（ID/规范化/独立性/质量分） | ✅ 已实现 |
| 五级探测判据（`01`） | `backend/app/registry/probe_service.py` + `registry/fetch.py` | ✅ 已实现 |
| 采集适配器矩阵（`09`） | `backend/app/registry/adapters/`（feed/json/sitemap/html/pdf/js_render/api_auth/manual） | ✅ 已实现 |
| 调度 v2（`05`） | `backend/app/scheduler/registry_runner.py`（+ `runner.py` 追加 1 个 job） | ✅ 已实现 |
| 健康/漂移（`05` §6） | `backend/app/registry/health_service.py` | ✅ 已实现 |
| 批量导入 + 人工复核（`01`/`08`） | `registry/import_service.py`、`review_service.py` | ✅ 已实现 |
| Gemini 交付校验（Stage G 工具） | 研究侧 `se_v06.gemini_validate`；生产侧走"导入 dry-run 同一套 issue code" | ✅ 规则已对齐 |
| 登记表数据 | `docs/v0.6/source_engineering/07_*.json`（141 源）已导入运行时库 | ✅ 已导入 |
| Antigravity UI 交接 | `docs/v0.6/ANTIGRAVITY_UI_HANDOFF.md` | ✅ 已交付 |

**验证状态**：`pytest backend/tests -q` → **292 passed**；`pytest research/v0.6/source_engineering/tests -q` → **50 passed**；
浏览器验收 5 个新页面全部 PASS（`records/ui_acceptance.json`）。

---

## 2. 数据库增量

### 2.1 新表（迁移 `0011` + `0012`）

| 表 | 作用 | 关键约束 |
|---|---|---|
| `organizations` | 机构（独立性第一层） | `canonical_domain` 普通索引（**非唯一**：greenhouse.io 同属多家客户公司） |
| `registry_sources` | 采集入口 + 接入方式 + 状态 + 质量分 + `publisher_role` | `source_id` 主键、`endpoint_key` 唯一、`legacy_ep_id` 可选关联 v0.5 `endpoint` |
| `registry_channels` | 入口下的栏目/语种 | `(source_id, slug)` 唯一 |
| `source_groups` / `source_group_members` | 独立性分组（镜像/转载/多语种/多库收录） | 成员唯一 |
| `probe_runs` | 每次探测的客观事实（五级/HTTP/耗时/字节/格式） | 只追加 |
| `probe_issues` | 探测/导入发现的问题（severity+code） | 只追加 |
| `source_health` | 连续失败、退避、熔断、漂移分 | 与 `registry_sources` 1:1 |
| `import_batches` | 批量导入审计（文件指纹/dry-run 结果/提交人） | 幂等指纹 |
| `review_queue` | 人工复核队列 | `state ∈ open/resolved` |
| `status_history` | 状态迁移审计（from/to/by/reason） | 只追加 |
| `material_links` | 材料级跨源去重（同一公告 HTML+PDF、同一论文多库收录） | `material_id + source_id` 唯一 |
| `source_drift_events` | 漂移事件（已由迁移 `0013` 正式建表；`health_service` 仍保留幂等兜底） | 只追加 |

`publishers` 表**只加列不改语义**（8 个 `runtime_*` 列）。`Publisher.pub_id = sha1(domain)` 保持原样，
新分组写在 `organizations.independence_key`。

### 2.2 迁移纪律

- `alembic upgrade head` 已实测：在 v0.5 真库副本上连续执行 2 次，第 2 次 "applied 0"；数据行数不变（2571 文章 / 2985 端点 / 1171 机构 / 2832 渠道）。
- **不要**用 `batch_alter_table` 重建 `publisher`：实测会经 `channel→endpoint` 级联把 2985 条端点删成 0。
- `internal/schema.py::ensure_v06_columns()` 提供幂等补列，覆盖"没跑 alembic 的旧库/测试库"。

---

## 3. API 一览（18 个端点，前缀 `/api/v1/registry`）

| 方法 | 路径 | 作用 |
|---|---|---|
| GET | `/sources` | 列表（筛选/排序/分页/分面） |
| GET | `/sources/{source_id}` | 详情（六层身份、探测历史、状态历史、复核项、漂移） |
| PATCH | `/sources/{source_id}` | 治理动作（状态/接入方式/分组/质量覆盖/适配器配置），写审计 |
| GET | `/sources/{source_id}/probes` | 探测历史（只读） |
| POST | `/sources/{source_id}/probe` | 立即探测（同步；15 分钟去重；导入占位行不命中缓存） |
| GET/POST | `/probe-batch` | 批量探测（后台 job） |
| GET | `/health/overview` | 健康总览（以来源状态优先、健康态其次） |
| GET | `/health/drift` | 漂移事件 |
| GET | `/independence/summary` | 独立性统计（naive / publisher / org / group / primary-only / inflation） |
| GET | `/groups` · `/organizations` | 分组与机构视图 |
| POST | `/import/dry-run` · `/import/{batch_id}/commit` | 批量导入（校验 → 提交，幂等） |
| GET | `/import/batches` | 导入历史 |
| GET | `/review` · `/review/summary` · POST `/review/{item_id}` · `/review/{item_id}/assign` | 人工复核 |
| GET | `/export` | 导出 CSV/JSON |

**错误信封**：`{"error": {"code","message","detail"}}`；`registry_enabled=false` 时统一 503 `REGISTRY_DISABLED`。

---

## 4. 配置项（`backend/app/config.py`）

| 配置 | 默认 | 含义 |
|---|---|---|
| `registry_enabled` | true | 注册中心总开关；关闭即回退 v0.5 订阅采集 |
| `registry_scheduler_enabled` | true | 只关调度、保留注册中心与页面 |
| `registry_max_sources_per_tick` | 40 | 取代 v0.5 的 12/tick |
| `registry_tick_minutes` | 5 | 采集 tick 间隔（与既有 APScheduler 对齐） |
| `registry_tick_deadline_sec` | 50 | 单 tick 硬截止，防长占写锁 |
| `registry_concurrency` | 4 | 全局并发（不同主机并行） |
| `registry_host_min_interval` | 2.0 s | 主机级最小间隔（硬下限 1.0） |
| `registry_probe_max_requests` | 3 | 单源单次探测请求上限 |
| `registry_probe_dedupe_minutes` | 15 | 重复探测去重窗口 |
| `registry_probe_daily_budget` | 5000 | 探测日请求预算 |
| `registry_breaker_threshold` | 5 | 连续失败开熔断 |
| `registry_backoff_base_minutes` / `_max_minutes` | 5 / 720 | 指数退避 |
| `registry_default_poll_minutes` | 60 | 默认轮询间隔（按源类别覆盖） |

---

## 5. 运维操作手册

### 5.1 新增一批来源

```powershell
# 1) 放进 docs/v0.6/source_engineering/ 或任意路径，格式见 06_SOURCE_REGISTRY_SCHEMA.json
# 2) dry-run（不写库）
curl -X POST http://127.0.0.1:8077/api/v1/registry/import/dry-run -F "file=@sources.json"
# 3) 有 error 必须先修（commit 前 errors 必须为 0）
curl -X POST http://127.0.0.1:8077/api/v1/registry/import/<batch_id>/commit
# 4) 批量探测（后台 job，进度看 /api/v1/jobs）
curl -X POST http://127.0.0.1:8077/api/v1/registry/probe-batch -H "Content-Type: application/json" -d '{"limit":50}'
```

### 5.2 判断某源该用什么适配器

1. 看详情页 `observed_format`（实测格式，不是声明）；
2. 对照 `09_ADAPTER_RECOMMENDATIONS.md` §2 矩阵；
3. `PATCH` 写入 `adapter`（`name` + `config`），再 `POST /probe` 验证；
4. 通过标准见 `09` §6 检查表（取到条目 + 正文可用 + 日期正确 + 无漂移 3 天）。

### 5.3 常见故障处置

| 现象 | 判定 | 处置 |
|---|---|---|
| 403/412 持续 | 出口被封/反爬 | `access_mode=blocked` 或 `institutional`，不换 UA 硬撞 |
| robots Disallow | 合规禁止 | `status=suspended`，进 `excluded[]`，人工/授权 |
| feed 条目数塌陷 | 漂移 | `health_service` 记 `item_count_collapse`，看 `health/drift` |
| 格式 rss→html | 改版 | 适配器切 `html` 或等官方新 feed，勿强行解析 |
| 5xx 连击 | 上游故障 | 熔断 + 退避（自动），恢复后自动 half-open |
| 正文长度骤变 ±50% | 模板改版 | 复核选择器；必要时降级 `html→selector` |

### 5.4 回滚

```powershell
# 只关调度（最轻）
$env:IW_REGISTRY_SCHEDULER="false"
# 整个注册中心关闭（页面会显示 REGISTRY_DISABLED，采集回退 v0.5 订阅）
$env:IW_REGISTRY_ENABLED="false"
# 数据库层回滚（先备份）
alembic downgrade 0010
```

---

## 6. 与 v0.5 的兼容承诺

| 承诺 | 实现方式 |
|---|---|
| v0.5 独立性计数不被破坏 | `pub_id` 不重算；旧链路 `PUB:/DOM:/NAME:/AID:` 四级回退保留；新口径只在注册中心链路生效 |
| 既有 API 不改 | 只增 `/registry/*`；`/sources`、`/endpoints`、`/subscriptions`、`/publishers`、`/channels`、`/health`、`/jobs` 原样 |
| 引文核验不受影响 | 未改 `clean_content` 生成/截断路径；新增适配器不改 `articles` 写入 |
| 既有页面不改版 | 前端只新增 5 个路由；既有页面除"版本号显示"外未动 |
| 可整体关闭 | `registry_enabled=false` |

---

## 7. 未完成 / 需要接手的事（按优先级）

| # | 事项 | 原因 | 建议做法 |
|---|---|---|---|
| 1 | ~~把 `source_drift_events` 并入迁移~~ **已解决** | 迁移 `0013_v06_drift_events.py` 已加入（幂等、只在缺表时建，索引 `ix_drift_source_time`/`ix_drift_kind`）。已在真库副本上实测：stamp 0012 → upgrade head 成功，再跑一次 applied 0，数据行数不变（2985 端点/1171 机构/2832 渠道/2571 文章/141 登记源） | 生产升级顺序：备份 → `alembic stamp 0013_v06_drift_events`（老库若已由 create_all 建表）或 `alembic upgrade head`（纯 v0.5 库） |
| 2 | `events.independence_shadow` 影子对照列未加 | 需事件侧 owner 决策，避免并行撞车 | 加列 + 14 天双口径对照，差异 >5% 阻断发布 |
| 3 | 生产库历史事件未按新口径重算 | 新口径只影响新事件 | 先影子观察，再一次性重算并记录 |
| 4 | 20 个 JSON 源的字段映射配置未逐一落地 | 需逐源核对真实字段（`02` §6.2） | 每源写 `adapter.config`，用 `/probe` 验证后置 `verified` |
| 5 | JS 渲染适配器依赖 Playwright，生产 venv 未安装 | 运维决策（体积/内存） | 需要时安装并给 `js_render` 单独并发上限 1 |
| 6 | PDF 生产抽取后端 | v0.5 依赖 pypdf/pdfminer（环境缺失时 4/4 篇 0 分） | v0.6 适配器已改为 PyMuPDF 优先 + 内置 Flate 兜底 + 能力探测 |
| 7 | 跨语言重复（`group_reason=translation`）未实测 | 需双语对照样本 | 采集 20 组双语同稿，验证 `source_group_id` 归并 |
| 8 | 发布日历（calendar）适配未实现解析细节 | 2/2 未解析 | 按"日期 + 指标名"两列做专用解析 |

---

## 8. 复现全部验证的命令

```powershell
# 后端
cd E:\Work\search\information-workbench\backend
$env:PYTHONPATH="."; & "..\.venv\Scripts\python.exe" -m pytest tests -q          # 292 passed

# 研究工具箱
cd ..\research\v0.6\source_engineering
$env:PYTHONPATH="src"; & "E:\Work\search\_work\venvs\v06\Scripts\python.exe" -m pytest tests -q   # 50 passed
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" experiments\validate_registry_schema.py     # PASS
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" experiments\recheck_fix.py                  # 缺陷修复复测

# 前端
cd ..\..\frontend; & $node node_modules\typescript\bin\tsc -b; & $node node_modules\vite\bin\vite.js build

# 浏览器验收（需后端在 8099 运行）
& "E:\Work\search\_work\venvs\v06\Scripts\python.exe" ..\research\v0.6\source_engineering\experiments\ui_acceptance.py
```

---

## 9. 独立审计与更正记录（2026-11-29）

| 审计 | 结论 | 报告 | 处置 |
|---|---|---|---|
| 证据审计（逐数字复算） | PASS WITH FIXES（24 条：严重 4 / 中等 10 / 轻微 10；**未发现伪造**，165 处路径引用全部可解析） | `research/v0.6/source_engineering/_notes/audit_v06_evidence.md` | 已在本文与 `02`/`03`/`05` 就地更正并在文中标注「审计后更正」；`07` 的生成溯源已从 run1 改为 run3 |
| 安全与回归审计 | PASS WITH FIXES（1 个 P0 + 7 个 P1 + 6 个 P2） | `research/v0.6/source_engineering/_notes/audit_v06_security.md` | P0 与 5 个 P1 已修复并加回归测试（`backend/tests/test_v06_security_fixes.py`，8 例）；2 项登记为已知风险（见 `11_KNOWN_LIMITATIONS.md` §G） |

**主要更正（证据审计）**：

1. `03` §3.1 分母由 `n=18` 更正为 **HTML 16 / PDF 4 / 渲染 2**（原 18 含 2 篇按自身规则应排除的 JS 门户），
   并废弃无法复算的"数字保留"旧列；更正后 trafilatura 可用率为 **1.000**（原写 0.944）。
2. `02` §7 详情口径更正为 **发起 58 / 正文可用 46（79.3%）/ 有日期 39（67.2%）**（原写 49/93.9%/79.6%）。
3. `02` §8 请求账目更正为 **端点 171 + 详情 70 = 241 次尝试**（原写 238 次且分解错误），
   下载量 42.6 MB（端点）+ 8.5 MB（详情）= **51.1 MB**（工具计数器 53.3 MB，差异已说明）。
4. `02` §1.5「声明≠实测」由 9 个更正为 **13 个**；§6.2 的 JSON parse 失败由 25 更正为 **20 个**。
5. `05` §1.1 状态分布补回遗漏的 **202×1**；"取 P1 为默认"改为"结构对应 P1、容量介于 P1 与 P2 之间"。
6. `00` §2.1 明确统计基线是 v0.5（18,801 行），当前工作树为 **19,265 行（+464，来自 v0.6 追加）**；
   §2.3 订阅分布区分「全量 75」与「启用 71」。
