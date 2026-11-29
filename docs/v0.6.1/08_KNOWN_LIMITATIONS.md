# 08 · 已知限制与遗留问题（v0.6.1）

> 本文只写"现在做不到 / 没验证 / 有风险"的事。每条都给出**证据位置**与**建议后续动作**。
> 与 `07_END_TO_END_ACCEPTANCE.md` §8 互为补充：07 说"证明了什么"，本文说"没证明什么"。

---

## A. 外部交付（Gemini 251 条）本身的限制

| 限制 | 事实 | 影响 | 后续动作 |
|---|---|---|---|
| 未做真实 HTTP 验证 | `verification_status` 全为**文档级**核验（`DOCS_VERIFIED` 123 / `CHANNEL_VERIFIED` 98 / `OFFICIAL_PAGE_VERIFIED` 26 / `RESTRICTED` 4），无 `SAMPLE_VALIDATED` | 交付的"已验证"不能当准入依据 | 已用 Stage C 全量重测：**L4 通过 128/251 = 51.0%** |
| 核验证据多为自指 | 101 条的证据 URL 就是被核验 URL 本身；124 条只到首页 | 无法证明"通道可采" | 同上，以程序化探测为准 |
| `source_group_id` 语义是主题关联 | 37 个多记录组中 **24 组跨 publisher、14 组跨国家、12 组语言集不同**；`grp_research_funding` 把 NSF/NIH/CORDIS/UKRI/NSFC/KAKEN 六家合并 | **绝不能**用它做独立性合并 | 已降级为 `provider_group_hint`，独立性按我方机构口径 |
| `organization_id` 过粗 | 214 个 publisher 塌缩到 98 个 org；`org_us_gov` 一个 org 挂 34 个 publisher / 46 条记录 | 直接采用会低估独立性 | 已按我方规则重新派生组织身份 |
| 质量分饱和 | 8 项分量中 7 项触上限；88% 记录 ≥80 分、32.3% S 级，但 `SAMPLE_VALIDATED=0` | 分数不可用于排序准入 | 我方准入**不采用** Gemini 分数，只作参考 |
| `09_IMPLEMENTATION_HANDOFF.md` 是 `00` 的复制件 | 行重合 92%、5-gram Jaccard 0.922，无任何 DDL/字段映射/迁移内容 | 工程交接实体缺失 | 由本轮 `02_SCHEMA_MAPPING_AND_DEDUPLICATION.md` 补齐 |
| 4 条用第三方站冒充官方 | `src_us_nrel_dev_api`、`src_us_smithsonian_openaccess_api`、`src_global_faostat_api`、`src_us_eia_api_v2` 的证据/端点含 `apis.io` | 可信度受损 | 已进人工复核队列（`manual_review`），不进核心 |
| 端点选择错误普遍 | 142 条声明 `REST_API` 中 **62 条实测返回 HTML**（仓库主页/文档页被当 API） | 直接导入会导致大面积采集失败 | Stage C 端点修正 19 条改善；其余进 `needs_endpoint`（49 条） |

---

## B. 覆盖与准入的边界（本轮真实数字）

| 分类 | 数量 | 含义 |
|---|---|---|
| 候选总数 | 251（外部）+ 141（自建）= 392，融合去重后 **390** | — |
| 程序化验证 L4 通过 | **128 / 251 = 51.0%**（自建侧 75/141 = 53.2%） | 单次探测口径 |
| 核心订阅候选 | **50**（Tier1 10 + Tier2 40） | 全部 `status=verified` + primary + 结构化或有日期列表 |
| 实际启用 | **10** | 首批；Tier2 待观察后再放 |
| 需换端点 `needs_endpoint` | 49 | 多为文档页/GitHub 仓库页/单篇文章 |
| 需适配器 `needs_adapter` | 39 | 取到样本但字段/正文不足 |
| 需配置 `needs_config` | 15 | 缺 API key / 需登录 / 需审批 |
| 受限 `restricted` | 36 | robots 禁止 9、403 出口封锁 22、DNS 失效 5 |
| 不可用 `unavailable` | 35 | 入口可达但无条目（空壳/JS 渲染页） |

**未做**：136 条非核心来源没有逐个配置选择器或字段映射——这是下一轮的主要工作量。

---

## C. 适配器与解析的限制

1. **SDMX 3.0（`data.structures[]` 嵌套）未实现**：真实 ECB/Eurostat 响应都是 1.0/2.0 形态，
   写 3.0 只能靠自造样本验证，收益接近 0。
2. **OECD SDMX 未取到样本**：dataflow 版本 404、`format=jsondata` 对 dataflow 端点返回 406。
   因此 OECD 统计源本轮仍为 `needs_config`。
3. **GitHub atom 无法在线验证**：本机到 `github.com` 的 atom 请求持续 ConnectTimeout（REST 正常）。
   `github_releases` 适配器的 atom 分支只有**结构级夹具**测试，不是真样本。
4. **通用 XML 不做猜测解析**：既非 SDMX 又非 feed 的 XML 各有私有约定，一律 `ADAPTER_REQUIRED`。
5. **cursor 有 300 字符物理上限**：`registry_sources.cursor` 是 `String(300)`，大页面的完整行表
   无法整体塞进 cursor，只能存"顶部窗口 + 字符增量"。
6. **正文覆盖只有 52/187**：详情页兜底受每源每轮 ≤6 次上限约束（且与采集共用请求预算）；
   CMA/MHRA 各有 40 条，只有部分条目拿到正文；IETF 20 条为 API 记录，正文即结构化字段摘要。
7. **未做语言检测堆叠**：未声明 charset 的简体中文页存在 cp949/gb18030 歧义，宁可 `partial` 也不猜。

---

## D. 安全与运行边界（已在 05 文档展开）

1. **本机无完整账号权限体系**（v0.5 起如此）。已加"非 GET 请求 Origin 白名单"缓解 CSRF，
   但**不得把服务暴露到公网**——这是架构前提，不是配置项。
2. **JS 渲染默认禁用**：`IW_REGISTRY_JS_RENDER=false`，探测层面硬闸 `JS_RENDER_DISABLED`（零请求）。
   子请求 SSRF 守卫函数与预算测试已就绪，但**未接线到适配器**，因此继续保持禁用。
3. **MIME 不匹配默认不硬失败**：251 个外部源存在正当的声明偏差，硬失败会整体判死；
   现为"留痕 + 不判 `sample_parsed`"，需要更严时设 `IW_REGISTRY_MIME_STRICT=true`。
4. **导入 payload 保留可重放能力**：真实凭据会被阻断并脱敏，但示例 key 会保留——因为抹掉就失去重放价值。
5. **注册表状态恢复需真实调度成功**：`record_outcome` 成功一次只清健康计数与熔断，
   `status` 从 `degraded` 回 `active` 需要一次真实调度（避免"手工记一笔成功"就宣称健康）。
6. **v0.6 遗留缺陷已修**：`registry_sources.enabled` 服务端默认值原为 1（v0.6 导入的 141 条因此"默认开启"）；
   本轮同时改为 **模型 `server_default="0"` + 导入显式 `enabled=False`**，并用 `--reset` 把存量归零（实测 390 → 0）。
   注意：SQLite 的列默认值变更对新库生效；存量库已通过 `--reset` 与导入显式赋值覆盖。

---

## E. 验收本身的限制

| 限制 | 说明 |
|---|---|
| 单轮/少数几轮真实采集 | 所有"能采到"的结论都是单次观测；`lts_stable` 恒 null，未做跨日观察 |
| 只启用 10 个源 | 200+ 源规模的行为来自 v0.6 的**仿真**（`docs/v0.6/source_engineering/05_*`），不是线上实测 |
| Tier2 40 个核心源未启用 | 其可用性只有 Stage C 单次探测证据 |
| 前端只做不退化验收 | 本轮明确不重设计 UI；截图仅供对照 |
| 事件/弱信号只验证"不造假" | 没有验证"信号质量的提升"——那需要多日数据积累 |

---

## F. 明确不做的事（合规红线）

- 不绕过 robots.txt：9 条 robots 禁止的来源标记 `suspended`，不采集。
- 不绕过付费墙/登录/审批：15 条需凭据来源保留在 `needs_config`，未伪造成功。
- 不伪造探测结果：单次 200 不等于"稳定可用"；失败一律如实记录 `failure.stage/reason`。
- 不对第三方站点做压力测试：主机间隔 ≥2 s、每源 ≤3 请求、总量受日预算约束。
- 不为了凑数启用未验证来源：核心 50 个全部有 L4 证据，启用 10 个先跑通全链路。

---

## G. 建议的下一轮（按价值排序）

1. 给 `needs_adapter` 的 39 条填 `json_generic` 字段映射（最高性价比，多数只差"哪个字段是标题/日期"）。
2. 给 15 条 `needs_config` 申请免费 key（FRED / DART / regulations.gov / EIA / ENTSO-E / O*NET 等）。
3. 观察 Tier1 10 个源 72 小时，再放 Tier2 40 个（用 `enable_batch.py --batch core_tier2`）。
4. 把 `assert_signal_safety()` 接到准入流程里做上线前拦截（现在是只读工具）。
5. JS 渲染子请求守卫接线后再评估是否开启（当前禁用是安全的默认）。
