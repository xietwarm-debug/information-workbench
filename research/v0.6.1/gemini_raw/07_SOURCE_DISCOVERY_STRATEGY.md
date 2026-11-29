# 信息源持续发现、治理与动态维护机制（07_SOURCE_DISCOVERY_STRATEGY）

**适用平台**：Information Workbench v0.6  
**版本日期**：2026-11-29  
**核心目标**：将一次性人工调研转化为可持续自我扩张、自动体检、动态淘汰与去重治理的“活体信息源基础设施”。

---

## 一、八路径持续发现引擎设计

信息源资产库不应静态固化，建议在 Information Workbench v0.6 中建立周期性（月度/季度）的**多路径自动+半自动发现管线**：

### 1. 引用链扩展（Citation-Chain Expansion）
- **触发机制**：从已入库的 S/A 级来源（如 IMF 报告、BIS 论文、央行金融稳定报告、arXiv 综述、政府白皮书、法院判例）中，定期自动抽取正文与脚注中的外部域名与机构名称。
- **过滤规则**：剔除已知域名、通用媒体域名及社交媒体主站；对在 3 份以上不同 `publisher_id` 的高质量文档中高频出现的新域名，自动生成 `DISCOVERED` 状态候选记录进入人工初审队列。

### 2. 关联组织图谱发现（Linked-Organization Discovery）
- **触发机制**：基于现有 `organization_id` 与 `publisher_id`，沿四类关系横向扩展：
  - **监管与被监管关系**：行业监管机构名录 -> 持牌核心基础设施/交易所/清算所。
  - **资助与受资助关系**：科研基金（NSF/CORDIS/NSFC）大额立项 -> 新兴顶尖实验室与开放数据仓库。
  - **标准联盟关系**：ISO/IEEE/W3C/CNCF 工作组成员 -> 关键技术提案主导机构与开源项目。
  - **产业链上下游关系**：核心上市公司年报（10-K/年报）中披露的关键供应商、大客户与行业协会。

### 3. 新栏目与子站发现（Channel & Sub-Portal Discovery）
- **触发机制**：针对已入库的高价值 `publisher_id`，每季度扫描其官网 `sitemap.xml`、`robots.txt` 公开路径、新闻中心目录、开发者门户（`developers.*`、`data.*`、`docs.*`、`status.*`）以及官方 GitHub Organization 的新建高星仓库。
- **价值点**：许多核心机构的 API、定价页、System Card 或新专题统计栏目往往在原有域名下悄悄上线，定期目录差分比对可第一时间捕获。

### 4. 新数据接口与 Feed 自动探测（Endpoint & Feed Auto-Discovery）
- **探测顺序（仅限合法公开元信息）**：
  1. 解析已核验栏目页 HTML `<head>` 中的 `<link rel="alternate" type="application/rss+xml|application/atom+xml">`。
  2. 检查官方根路径下的 `/sitemap.xml`、`/openapi.json`、`/swagger.json`、`/api/v*` 文档链接。
  3. 检索机构在开源数据平台（GitHub、Hugging Face、Zenodo、CKAN/Socrata 政府开放数据门户）的官方认证账号。
- **硬约束**：自动探测出的端点仅标记为 `DISCOVERED`，必须经过真实请求验证与格式解析测试后，才可晋升为 `ENDPOINT_REACHABLE` 或 `SAMPLE_VALIDATED`。

### 5. 多语言平行渠道发现（Multilingual Primary Discovery）
- **策略**：针对非英语核心经济体（中国大陆、日本、韩国、欧盟主要成员国、巴西、印度、中东），使用当地官方语言（中/日/韩/德/法/西/阿）定向检索对应部委、统计局、央行、专利局、法院与行业协会的原生发布页，避免仅依赖其滞后且删减的英文新闻稿。

### 6. 先行信号回溯法（Retrospective Leading-Indicator Tracing）
- **季度复盘流程**：每季度选取 5–10 个已发生的重大技术突破、产业拐点或黑天鹅事件，向时间轴上游回溯“公开互联网上最早出现的可验证原始证据”来自哪个栏目/仓库/数据库。若该渠道尚未入库，立即作为高优先级弱信号源补充。

---

## 二、生命周期健康检查与失效检测（Health & Staleness Monitoring）

信息源的“腐烂”是情报系统最隐蔽的故障（表现为静默漏采而非报错）。建议建立四级自动化体检机制：

| 检测维度 | 检测指标 | 告警阈值（示例） | 自动处置策略 |
| :--- | :--- | :--- | :--- |
| **连通性健康** | HTTP 状态码（404/410/403/5xx）、DNS 失效、TLS 证书过期 | 连续 3 次采集失败或持续 72 小时不可达 | 标记 `HEALTH_DEGRADED`；连续 14 天 404/410 降级为 `DEPRECATED` 并触发替代入口检索 |
| **结构漂移检测** | RSS/Atom XML 解析失败、JSON Schema 关键字段缺失、HTML 选择器命中数为 0 | 连续 2 次解析空结果 | 暂停自动入库，向维护队列发送 `SCHEMA_DRIFT` 工单 |
| **更新停滞检测** | 距上次观测到新内容的时间 vs. `publication_schedule` 预期周期 | 超过预期周期 3 倍仍无更新（如周更栏目停更 3 周） | 标记 `STALE_WARNING`，人工核查是否发生栏目迁移或机构合并 |
| **访问策略变更** | 新出现登录墙、付费墙、Cloudflare 强拦截或 ToS 禁止条款变更 | 首次检测到 `401/402/403` 伴随反爬挑战页 | 立即停止高频重试，状态转为 `RESTRICTED`，切换至 `fallback` 合法替代路径 |

---

## 三、重复来源治理与独立性去偏置机制

### 1. 入库前去重（Pre-Ingestion Deduplication）
- **规范化 URL 比对**：去除 UTM 追踪参数、统一 HTTPS/尾部斜杠，检测 `publication_url` 与 `collection_endpoints` 是否已存在。
- **发布主体对齐**：所有新来源入库前必须绑定已有 `publisher_id` 或新建规范化的 `publisher_id`（使用 ISO 国家码 + 机构缩写，如 `pub_us_sec`、`pub_cn_nbs`）。
- **同源栏目防拆分**：若同一机构的 A、B 两个栏目内容重叠率 > 70%（通过连续 30 天采样标题/URL 指纹计算），合并为单一 `source_id` 或通过 `parent_source_id` 折叠，严禁作为两个独立源计分。

### 2. 内容级传播去重与独立性计算（Runtime Independence Engine）
- **索引源归因还原**：从 `INDEX_OR_AGGREGATOR`（如 OpenAlex、OSV、WHO ICTRP）采集的每条记录，提取其 `origin_publisher` / DOI 前缀 / 原始注册号，将信源独立性归属至底层原始发布者。
- **多语/多格式归并**：同一 `source_group_id` 下在 48 小时内发布的同主题内容（如欧盟法规英/德/法文版、企业财报 HTML 与 PDF 版），在事件聚类层合并为单一原始证据节点。
- **独立交叉验证计数规则**：仅当支持同一事实或弱信号的证据来自 **≥ 2 个不同的 `organization_id`**，且至少包含 1 个 `PRIMARY_RECORD` 或物理世界观测源时，才触发高置信度信号升级。

---

## 四、来源质量动态评分与升降级机制

静态评分会在 6–12 个月后失真，建议采用 **“基础结构分（70%）+ 运行表现动态分（30%）”** 的双轨制，每季度自动重算一次：

1. **动态加分项**：
   - 过去 90 天内多次早于主流媒体贡献可验证的先行信号（Leading-Indicator Hit Rate）。
   - 接口稳定性 ≥ 99% 且持续输出结构化全文/原始数据。
   - 被平台内反向证伪模块高频引用为关键证据锚点。
2. **动态扣分与淘汰项**：
   - 长期停更或长期重复搬运其他已入库信源内容。
   - 出现严重数据撤回、口径频繁不可追溯变更或明显营销软文混杂。
   - 综合得分连续两个季度低于 60 分的 `C` 级来源自动进入休眠池；低于 45 分降为 `R` 级（停用归档）。

---

## 五、人工审核与治理闭环（Human-in-the-Loop）

为兼顾效率与严谨性，人工审核应聚焦于自动化无法替代的**高价值决策节点**：

1. **新源入库双核机制**：
   - 机器完成：URL 可达性测试、Feed/API 样例抓取、重复度检测、初始元数据填充。
   - 人工裁决：确认 `source_type` 归类、核验 `license` 与版权合规边界、评估 `weak_signal_value` 与 `known_biases`、审批是否纳入 `S/A` 级或 `default_enabled` 核心订阅。
2. **季度资产库审计（Quarterly Audit）**：
   - 抽检 10% 的 `S/A` 级核心源，核实是否出现官方接口升级（如 v1 -> v2）或替代性更好的新官方数据门户。
   - 复核覆盖率看板（按 12 大领域 × 15 大区域矩阵），针对低覆盖象限定向派发下一轮深度调研任务。
3. **变更日志留痕**：所有 `verification_status`、`quality_tier`、`collection_endpoints` 和 `usage_restrictions` 的修改均记录 `verification_date` 与 `verification_evidence_urls`，确保资产库本身满足与情报证据同等的可追溯标准。
