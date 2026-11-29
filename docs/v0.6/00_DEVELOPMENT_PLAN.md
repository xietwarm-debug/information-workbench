# Information Workbench v0.6 · 开发总计划

> 基线：`dev/v0.5`（提交 e3001c6） → 开发分支：`dev/v0.6`；研究分支：`research/v0.6-source-engineering`
> 角色调整：由原「信息源数据工程研究」扩展为 **v0.6 主要开发负责人**（研究 + 后端 + 基础前端 + 集成 + 验收 + Antigravity 交接）。
> 原则：保留研究任务的证据纪律；优先复用 v0.5 架构；不重设计既有页面；不为功能数量牺牲信息质量。

---

## 1. 两个任务说明的整合结论

| 来源 | 核心要求 | 在 v0.6 的落点 |
|---|---|---|
| 任务 A（信息源数据工程研究） | 现有系统审计、80–150 个真实渠道样本、程序化验证、正文提取对比、身份治理、调度仿真、Gemini 校验工具、12 份报告 | `research/v0.6/source_engineering/` + `docs/v0.6/source_engineering/` |
| 任务 B（v0.6 生产开发，原 Antigravity） | 信息源注册中心、批量导入、来源验证、采集适配器、健康监测、任务调度、数据治理、前端源管理页、Gemini 接入、全量回归与验收、UI 交接文档 | `backend/app/registry/` + 新 API + `frontend/src/pages/` 新页面 + `docs/v0.6/ANTIGRAVITY_UI_HANDOFF.md` |

**整合后的判断**：任务 A 的研究成果恰好是任务 B 的设计输入。因此 v0.6 的技术路线是"研究先行、研究结论直接落库"：
- 六层来源身份 → 生产数据库新表 + `independence_key`；
- 五级探测判据 → 生产"来源验证服务"；
- 提取适配器对比 → 生产适配器注册表 + 降级路径；
- 调度仿真 → 生产调度器 v2 参数；
- Gemini 校验工具 → 生产"批量导入 + 人工复核"流程。

---

## 2. 阶段与交付

### Phase 1 · 架构与采集研究（进行中）
- 现有系统审计（`00_EXISTING_SOURCE_SYSTEM_AUDIT.md`）
- 141 个官方渠道的程序化验证（`02_COLLECTION_BENCHMARK.md`、`07/08` 登记表）
- 正文提取适配器冻结语料对比（`03_EXTRACTION_COMPARISON.md`、`09_ADAPTER_RECOMMENDATIONS.md`）
- 身份治理与调度仿真（`04`、`05`）
- 架构设计：`research/v0.6/source_engineering/_notes/architecture_v06.md`、`architecture_frontend_v06.md`

### Phase 2 · 生产后端
1. **数据模型**（Alembic 0011 + `create_all` 幂等补丁）：`organizations` / `publishers_v2` / `registry_sources` / `registry_channels` / `source_groups` / `source_group_members` / `probe_runs` / `probe_issues` / `source_health` / `import_batches` / `review_queue` / `status_history` / `material_links`
2. **注册中心服务**：CRUD、身份生成、状态机、质量评分、独立性统计
3. **批量导入**：JSON/CSV → dry-run 校验 → 冲突/重复/缺失高亮 → 提交（幂等、可回滚、留审计）
4. **验证与探测服务**：五级判定、SSRF/robots、限速、ETag、单源/批量探测、探测历史
5. **采集适配器**：feed / json / sitemap / html(list|detail) / pdf / js_render / api_auth，统一接口 + 降级路径
6. **健康与漂移**：失败连击、退避、熔断、条目数塌陷、日期消失、正文长度漂移、格式变更
7. **调度器 v2**：per-source `next_run_at` 优先级队列、并发与预算上限、发布日历、断点恢复（替换 `12/tick + sorted(ep_id)`）
8. **API**：registry/health/import/review/export + 与既有 `/sources`、`/health`、`/jobs` 兼容

### Phase 3 · 基础前端（沿用 v0.5 设计系统）
- `/sources/registry`（列表 + 机构/分组/状态/质量筛选 + 批量操作）
- `/sources/registry/:source_id`（六层身份、探测历史、质量维度、状态迁移、漂移告警）
- `/sources/import`（上传 → dry-run 结果 → 冲突高亮 → 提交）
- `/sources/health`（熔断/退避/失效/漂移四象限 + 机构聚合）
- `/sources/review`（人工复核队列）
- 全中文、可操作、1366×768 可读

### Phase 4 · 外部研究集成
- Gemini 交付 JSON/CSV 的导入适配器（复用 `se_v06.gemini_validate` 规则集）
- 未交付也可以完成：先用自建登记表跑通全链路

### Phase 5 · 测试与独立验收
- 历史回归（`backend/tests/` 全量）+ 新增功能测试 + 真实网络采集（小规模、限速）+ 浏览器验收 + 安全审计（SSRF/注入/权限/凭据）

### Phase 6 · Antigravity 交接
- `docs/v0.6/ANTIGRAVITY_UI_HANDOFF.md`：路由清单、组件结构、设计系统、页面流程、截图、已知问题、优先优化项、**不可改动的后端业务逻辑**、UI 验收要求

---

## 3. 并行与文件所有权（避免写冲突）

| 工作流 | 唯一负责人 | 独占文件 |
|---|---|---|
| 架构设计 | arch-v06 / arch-frontend（只读） | `_notes/*.md` |
| 注册中心模型 + 导入 | backend-registry | `backend/app/registry/models.py`、`registry/service.py`、`registry/import_service.py`、`migrations/versions/0011_*`、`api/registry_import.py` |
| 适配器 + 探测 + 健康 | backend-collect | `backend/app/registry/adapters/*`、`probe_service.py`、`health_service.py`、`collectors/*` 增量、`api/registry_probe.py`、`scheduler/runner.py`（仅此一人） |
| 前端 | frontend-dev | `frontend/src/pages/Registry*.tsx`、`Import*.tsx`、`Health*.tsx`、`Review*.tsx` |
| 共享文件（串行改） | lead 协调 | `backend/app/models.py`、`internal/schema.py`、`api/__init__.py`、`main.py`、`frontend/src/App.tsx`、`api.ts`、`types.ts`、`lib/labels.ts` |
| 测试与验收 | qa-accept | `backend/tests/v06/*`、`scripts/v06_*` |
| 独立审计 | auditor | 只读 + `docs/v0.6/source_engineering/11_*` |

---

## 4. 质量门（每个 Phase 结束必须全绿）

1. `pytest backend/tests -q` 全通过（含历史 144+ 用例）；
2. 新增功能单测；真实网络测试仅限限速小样本；
3. 数据库迁移可前滚可回滚，且有备份；
4. 前端 `npm run build` 无 TS 错误，页面可操作；
5. 每阶段独立提交，不 force push，不合并 main；
6. 任何"能力声明"必须有对应记录/截图/测试支撑。

---

## 5. 风险与应对

| 风险 | 应对 |
|---|---|
| 破坏 v0.5 独立性计数与弱信号门禁 | 新表不动旧表；`independence_key` 只在新链路生效；回归用例锁定 `independent_source_count` |
| 调度器改造引入写锁争用/任务重叠 | 单实例锁保留；新调度 job 用 `max_instances=1` + 幂等键；压测用本地服务器 |
| 探测服务被误用为压测 | 硬编码每源 ≤N 请求、主机 ≥2s、全局预算上限、robots 强制 |
| 前端契约破坏既有页面 | 新端点只增不改；`App.tsx`/`api.ts` 变更串行评审 |
| 迁移失败污染生产库 | 迁移前自动备份；`ensure_v06_columns()` 幂等；迁移脚本 dry-run |
