# Information Workbench v0.6 — 第二轮工程交接文档 (Implementation Handoff)

**面向角色**：信息源注册中心开发代理、采集适配器工程师、数据验证流水线维护者  
**交付批次**：`round2_2026_11`（2026-11-29）  
**仓库说明**：`https://github.com/xietwarm-debug/information-workbench` 在本研究环境中不可公开访问，本文档严格依据第一轮 44 字段契约与本轮 7 个增量扩展字段制定导入、迁移与程序化验收标准。

## 1. 数据文件结构

压缩包 `information_workbench_source_registry_round2.zip` 包含 11 个文件，工程导入直接消费以下 3 个机器可读文件：

1. `02_NEW_SOURCE_REGISTRY.json`：UTF-8 JSON 数组，共 **107** 条新增记录，每条固定 51 个键（44 个第一轮基础键 + 7 个第二轮扩展键），**全部 `default_enabled: false`**。
2. `03_NEW_SOURCE_REGISTRY.csv`：UTF-8 CSV，表头与 JSON 51 个键逐字一致，行序与 `source_id` 与 JSON 100% 严格对齐；数组与对象字段序列化为紧凑 JSON 字符串。
3. `04_PREVIOUS_REGISTRY_CORRECTIONS.json`：针对第一轮 `02_SOURCE_REGISTRY.json`（251 条）的结构化非破坏性修订建议，共 **25** 项（18 项跨组织同源分组冲突 + 7 项 URL 粒度/稳定性修复）。

## 2. 新旧字段差异（44 字段 → 51 字段，完全向后兼容）

第二轮未修改、未重命名、未改变任何第一轮原有 44 个字段的语义；仅在末尾追加 7 个扩展字段：

| 新增字段名 | 类型 | 必填 | 含义与取值说明 |
|---|---|---|---|
| `discovery_batch` | `string` | 是 | 发现批次标识，本轮统一为 `"round2_2026_11"`（第一轮历史数据回填建议为 `"round1_2026_11"`） |
| `discovery_method` | `string` | 是 | 发现路径枚举：`A_CITATION_CHAIN` / `B_SUPPLY_CHAIN` / `C_INSTITUTIONAL_NETWORK` / `D_EVENT_BACKTRACK` / `E_MULTILINGUAL` / `F_INTERFACE_DISCOVERY` / `G_REVERSE_VERIFICATION` |
| `original_reference_url` | `string` | 是 | 触发发现或最直接证明该渠道官方身份的原始参考链接 |
| `knowledge_value` | `string` | 是 | 独立于弱信号与商业机会的「长期知识学习与基准参考价值」定性说明 |
| `identity_confidence` | `string` | 是 | 组织/发布主体/同源分组识别置信度：`HIGH` / `MEDIUM` / `NEEDS_REVIEW` |
| `grouping_evidence_urls` | `array[string]` | 是 | 支撑 `source_group_id` 归属关系的公开证据 URL 列表（至少 1 条） |
| `previous_source_id` | `string \| null` | 否 | 若本条记录替代或细化了第一轮某条记录，填写旧 `source_id`；全新发现填 `null` |

## 3. 注册中心字段映射与入库建议

- **向后兼容导入**：若线上数据库 Schema 尚未加列，可将 7 个新字段暂存至 `metadata_ext` JSONB 列，或通过 DB Migration 新增 7 个可空列（为第一轮 251 条回填 `discovery_batch = "round1_2026_11"`）。
- **订阅状态隔离（硬要求）**：导入脚本必须强制校验 `rec["default_enabled"] is False`；严禁导入过程自动触发调度器开启抓取，必须与 `verification_status` 解耦。
- **质量评分与优先级解耦**：`quality_score` / `quality_tier` 表示内容证据与可用性评分；采集调度优先级请参考 `07_PRIORITY_COLLECTION_CANDIDATES.md` 的 P0/P1/P2/P3，同时对 `recommended_poll_interval_minutes >= 10080` 的来源标记 `schedule_mode = "ON_DEMAND_OR_LOW_FREQ"`，避免浪费轮询配额。

## 4. 来源身份冲突清单（需先清理第一轮历史债）

- **第二轮新增 107 条**：跨组织 `source_group_id` 冲突数 = **0**（编译阶段已通过 `len(set(org_ids_per_group)) == 1` 硬断言，且与第一轮无跨轮次组织冲突）。
- **第一轮历史 251 条**：存在 **18 组跨组织同主题合并冲突**（波及 51 条记录，如 `grp_clinical_trials` 混入 5 个组织、`grp_research_funding` 混入 5 个组织、`grp_global_cve` 混入 3 个组织等）及 **7 条单篇文章/动态 `sessionid` URL 缺陷**。
- **处理动作**：请开发代理读取 `04_PREVIOUS_REGISTRY_CORRECTIONS.json`，在测试环境先执行 `source_group_id` 拆分迁移并核验 7 条修正 URL 的 HTTP 200 响应，再同步合并第二轮 107 条记录。

## 5. 优先验证顺序（4 阶段批处理）

1. **Wave 1（P0 免认证结构化 30 源）**：GitHub Releases Atom/API（AI 推理与机器人栈）、OpenDOSM、UK Find a Tender OCDS、CanadaBuys OCDS、GLEIF LEI、Indeed Hiring Lab、UN DESA WPP、NOAA GML、Dryad v2、DataCite、AIC/Open Library 等。
2. **Wave 2（P1 免费 API Key 14 源）**：批量申请并注入凭据池——马来西亚 BNM、印尼 BPS、泰国 BOT、印度 `data.gov.in`、墨西哥 INEGI & Banxico、土耳其 CBRT EVDS3、美国 FBI CDE、NASA ADS SciX、NLA Trove v3、Harvard Art Museums、GFW API、Cloudflare Radar。
3. **Wave 3（P1 定制 HTML/PDF/SDMX 适配器）**：越南 NSO/VNSW/VNTR/VBPL/SBV、新加坡 GeBIZ/MPA、印度 CEA NPP、日本 OCCTO/METI IIP、智利 Cochilco、南非 Stats SA、TSMC/ASML IR。
4. **Wave 4（P2 低频专题库 & P3 发现线索）**：按需查询工具注册（COD、BnF Gallica、国家图书馆古籍、OECD TiVA、UNCTADstat 等），不进高频 Cron。

## 6. 特殊适配器需求

| 适配器类型 | 适用代表来源 | 关键工程要求 |
|---|---|---|
| **GitHub Releases 统一适配器** | llama.cpp / Ollama / SGLang / Ray / DeepSpeed / LangGraph / CrewAI / ROS 2 / Isaac Lab / PX4 / Autoware / OpenCV / FreeCAD / KiCad / ROCm 等约 20 源 | 优先走 `api.github.com/repos/{owner}/{repo}/releases` + `GITHUB_TOKEN` + `ETag`/`If-None-Match` 条件请求，退回 `.atom` 备援 |
| **OCDS 公共采购适配器** | UK Find a Tender、CanadaBuys（衔接第一轮 EU TED） | 按 OCDS 1.1 标准解析 `tender.value`、`buyer`、`awards`、`classification`（CPV/UNSPSC）并去重修订版次 |
| **SDMX-JSON / 统计开放接口适配器** | OECD TiVA、UNCTADstat、ASEANstats、UN CEPALSTAT、SingStat、Chile BCCh | 支持维度白名单过滤与增量时间游标（`startPeriod`），防止全量拉取 OOM |
| **多语言表格/PDF 抽取适配器** | 越南 NSO/SBV/VBPL、印尼 BI SEKI、阿联酋 CBUAE、日本 OCCTO/METI、南非 Stats SA | 保留原语言 UTF-8（含越南语声调、阿拉伯语 RTL），输出原表 + 结构化 CSV |
| **电力网格高密度流适配器** | US CAISO OASIS、Japan OCCTO、India NPP | 支持 ZIP/XML/CSV 分片解压与按日期窗口回补 |

## 7. 不可自动采集或需人工前置审批的来源

以下 3 条来源存在登录墙或仅支持人工检索，**禁止直接挂载无人值守高频抓取**：

| source_id | 名称 | 认证/方式 | 替代与处置建议 |
| --- | --- | --- | --- |
| `src_r2_vn_vbpl_laws` | 越南司法部国家法律法规数据库 (VBPL) | NONE / MANUAL_SEARCH,HTML_MONITOR | 人工配置账号/按需导出或使用 UNCTADstat/WITS 替代 |
| `src_r2_cl_bcch_bde_api` | 智利央行 (BCCh) 统计数据库 BDE API | LOGIN_REQUIRED / REST_API | 人工配置账号/按需导出或使用 UNCTADstat/WITS 替代 |
| `src_r2_cn_nlc_guji` | 中国国家图书馆中华古籍资源库 | NONE / MANUAL_SEARCH | 人工配置账号/按需导出或使用 UNCTADstat/WITS 替代 |

## 8. 工程执行前置条件

1. 具备可访问全球公网（含东盟/拉美/中东/非洲政务站点）的验证节点，并配置合理超时（建议 20–30s）与礼貌重试策略。
2. 建立统一的 Secret Vault，用于存放 14 个免费 API Key 及 `GITHUB_TOKEN`。
3. 在注册中心数据库开启 `source_group_id -> organization_id` 一致性校验钩子（除显式标注 `relationship_type in ('MIRROR', 'REDISTRIBUTION', 'MULTILINGUAL')` 外，禁止跨组织共享 `source_group_id`）。

## 9. 质量门禁（导入 CI 必检）

导入脚本须强制通过以下自动化断言，任一失败即阻断合入：
- `source_id` 在 R1+R2 合并集中全局唯一（358/358）。
- 规范化 `publication_url` 在 R1+R2 合并集中无重复。
- 所有 `discovery_batch == "round2_2026_11"` 记录满足 `default_enabled is False`。
- 所有记录的 `verification_status` 均不得在未跑实网测试前预设为 `SAMPLE_VALIDATED`。
- JSON 与 CSV 行数、键序、`source_id` 列表完全一致。

## 10. 程序化验证验收要求（状态机跃迁标准）

开发代理对每条新增渠道执行实网探活后，按以下标准推进 `verification_status`：
1. **`ENDPOINT_REACHABLE`**：`collection_endpoints` 至少 1 个主端点返回 HTTP `200`/`304`，TLS 证书有效，无拦截页/验证码墙。
2. **`SAMPLE_VALIDATED`**：成功解析至少 1 条真实最新条目，校验关键字段（发布时间、标题/指标值、原文/数据链接）非空且编码无乱码，同时记录实际响应耗时与限流响应头（`X-RateLimit-*` / `Retry-After`）。
3. **`RESTRICTED` / `DEPRECATED` 降级**：若连续 3 次探活出现 403/451 地理封锁、强制商业付费或 404/410 下线，自动降级状态并记录实测证据，不得静默删除历史记录。
