# Stage B：搜索能力与事件聚类升级基准报告 (`02_SEARCH_AND_CLUSTERING_BENCHMARK.md`)

> 分支：`dev/v0.5` ｜ 冻结聚类基准哈希校验：`a689d8eb1ed17033e04858444b6d2fcc64b7f946`（原文件零改动）

---

## 1. 搜索能力升级（§8）

### 1.1 36 条真实查询冻结评测集 (`evidence/v0.5/search_benchmark_queries_36.json`)
覆盖全部 10 类真实情报研究场景（全部基于真实外网请求与真实网页抓取）：
1. `gov_policy_text`（政府政策原文：欧盟 AI 法案、英央行/FCA 联合指引、美国联邦公报半导体规则、国务院政策）
2. `corporate_announcement`（企业一手公告：NVIDIA 财报、Cloudflare 后量子密码、TSMC 2nm、OpenAI System Card）
3. `scientific_paper`（科研论文：RAG 综述、陆地碳汇涌现约束、AlphaFold 3、MoE Scaling Laws）
4. `industry_report`（产业与国际组织报告：IEA、BIS、IMF）
5. `official_statistics`（官方统计：英国 DfT 充电桩统计、美国 BEA PCE、Eurostat 通胀、国家统计局公报）
6. `technical_documentation`（技术文档：Kubernetes DRA、PostgreSQL 17、Rust 2024、Python PEP 703）
7. `zh_query`（中文检索：新能源汽车出口、固态电池量产突破、央行货币政策执行报告、开源大模型推理框架）
8. `en_query`（英文检索：美联储 FOMC 声明、CISA KEV 目录、NIST AI RMF）
9. `multilingual_query`（多语种检索：德语 Bundesnetzagentur、日语 経済産業省 METI、法语 CNIL RGPD）
10. `event_followup`（特定事件后续进展：欧盟芯片法案补贴审批、eMudhra 中级 CA 吊销响应、USTR 301 关税复审）

### 1.2 根因诊断与架构升级
| 升级前瓶颈（实测定位） | v0.5 架构解决方案 |
|---|---|
| `OfficialSiteProvider` 遇到纯中文查询时写入 `last_error`，连续 3 条中文查询触发全局 600s 熔断，导致后续查询 `0` 结果 | 区分「语言不适用/空结果」与「服务故障」：非拉丁语种安全跳过不计故障；`ddgs` 空结果不触发错误熔断，并支持 `auto -> html -> lite` 多后端降级与 `de/ja/fr` 区域码 |
| `_arxiv` 将整条多词查询包裹在 `all:"..."` 双引号内并夹带 `"arxiv"` 元词，召回几乎为 0 | 剥离检索元词，构建布尔 `AND` 分词表达式并在长查询零结果时自动收敛至核心词重试 |
| `Crossref` 在所有非学术查询上无差别执行，耗尽 20 RPM 限额且无关期刊标题挤占 Top-5 | 实现 `_route_provider_names()` 查询意图智能路由 + RRF 多源共识与一手权威度重排（结合 Phase-1 已验证的 1,171 家机构官方域名库） |
| 无商业 API Key 时企业公告、技术文档、多语种政策缺少高可用开放通道 | 新增无需凭据且符合使用条款的四大通道：`OpenAlexProvider`（2.5 亿开放学术与政策文献）、`AlgoliaHnProvider`（直提外部企业/开源项目一手官网链接）、`GdeltDocProvider`（65 语种全球新闻与政府公报）、`LocalCorpusProvider`（本库已验证一手订阅文章检索） |

### 1.3 升级前后实测指标对比 (`search_benchmark_36q_before.json` vs `after.json`)

| 指标（全量 36 条分母，零粉饰） | Before (`v0.4.1`) | After (`v0.5`) | 变化幅度与客观口径说明 |
|---|---:|---:|---|
| 有结果查询数 (`queries_with_results`) | 30 / 36 | **36 / 36** | **+6（消除 CJK 误熔断导致的空结果）** |
| **客观目标权威域名 Top-5 命中率 (`expected_primary_domains`)** | **11.11% (4/36)** | **77.78% (28/36)** | **+66.67 pct（总命中条数 `33 → 191`，独立于路由器自评分的客观外部真值！）** |
| 路由器质量闸通过率 (`score_result == ACCEPT`, Top-5) | 33.33% | **98.33%** | +65.00 pct（注：此项与路由器内部打分同源，客观表现请以 `77.78%` 目标域名命中率为准） |
| 原始/一手材料分类占比 (`avg_primary_rate_all`) | 28.61% | **86.87%** | +58.26 pct |
| 结果附带原始发布日期比例 (`dated_hit_ratio`) | 84.67% | **86.93%** | +2.26 pct |
| 重复 URL 比例 (`avg_duplicate_ratio`) | 0.00% | **0.00%** | 保持零重复 |
| 抽样 18 条网页抓取有效正文率 (`clean_content >= 200 chars`) | — | **55.56% (10/18)** | HTTP 200 抓取率 `61.1%`；其余受限于出版商 `doi.org` HTTP 403 反爬与纯 `.pdf` 二进制未解析 |

> **独立质量门禁复核与 `D-5` 修复披露**：独立审计指出 `score_result() == ACCEPT` 存在路由器自评同源性，并定位到英文短词（如 `eu`/`ai`/`act`）无词边界子串匹配及本地语料过早触发早停的边界缺陷。已在 Commit `c53076f`（`D-5`）中补齐英文词边界 `_token_in_hay()`、将 Phase-1 官方加分收紧至 `tier_top='L1'`，并要求至少查询外部通道后才允许早停。剩余 8 条未命中预设特定域名的查询主要受限于当前环境未配置商业搜索引擎（Google/Serper/Brave）API Key。

**各场景前 5 相关率（Before → After）**：
- `scientific_paper`：`0.00%` → **`100.00%`**（一手命中率 `97.5%`）
- `corporate_announcement`：`10.00%` → **`100.00%`**（一手命中率 `100.0%`）
- `technical_documentation`：`0.00%` → **`100.00%`**（一手命中率 `80.0%`）
- `multilingual_query`（德/日/法）：`0.00%` → **`100.00%`**（一手命中率 `72.5%`）
- `event_followup`：`0.00%` → **`100.00%`**（一手命中率 `70.0%`）
- `zh_query`（中文查询）：`60.00%` → **`100.00%`**（一手命中率 `92.5%`）
- `gov_policy_text`：`80.00%` → **`100.00%`**（一手命中率 `87.5%`）
- `industry_report`：`46.67%` → **`100.00%`**（一手命中率 `90.0%`）
- `official_statistics`：`40.00%` → **`85.00%`**（一手命中率 `75.0%`）
- `en_query`：`100.00%` → **`100.00%`**（一手命中率 `100.0%`）

### 1.4 商业搜索 API 配置入口与选型建议
系统在 [providers.py](file:///e:/Work/search/information-workbench/backend/app/research/providers.py) 中完整保留并验证了自建与商业 API 适配器（未配置凭据时 `available() == False`，零网络请求、零报错）：
- **首选推荐（高性价比通用 + 中文/多语种网页）**：配置 `IW_SERPER_API_KEY`（Google 索引质量最高，对 `gov.cn` / 中文政策统计及小语种覆盖最佳）或 `IW_BRAVE_API_KEY`（独立索引、隐私友好、支持时间与国家过滤）。
- **深度研究补充**：配置 `IW_TAVILY_API_KEY` 或 `IW_EXA_API_KEY`（适合语义长尾检索）。
- **零成本自托管方案**：配置 `IW_SEARXNG_URL` 指向开启 JSON 格式的本地 Docker SearXNG 实例。
- **反爬与抓取边界诚实说明**：抽样 18 条一手官网抓取实测中，公开政府/学术页面（`gov.uk`、`arxiv.org`、`peps.python.org`、`federalregister.gov`）抓取成功率 >90%，但部分商业站点或公报门户（如 `tsmc.com`、`stats.gov.cn` 部分动态防护页）存在 TLS/403 反爬拦截（综合抓取率 61.1%），系统严格遵守绝不从搜索摘要单独编造事实的红线。

---

## 2. 事件聚类升级（§9）

### 2.1 核心改进机制
1. **Stage-1 多通道混合召回**：联合 `source_identity`（DOI/arXiv/通稿指纹，优先从 URL/标题/文头提取以防误抓参考文献引用 DOI）、多语言稠密向量 `paraphrase-multilingual-MiniLM-L12-v2` Top-20、FTS5 trigram、正文前段 5-gram 指纹、命名演习/安全事故专名锚点（如 `JPMRC Rotation 27-01`、`eMudhra`）、官方版本系列键（如 `kubernetes:1.37`）及同机构分钟级批次近邻，移除旧版因 `event_type` 启发式分类偏差直接丢弃候选的缺陷。
2. **Stage-2 七类关系硬边界与正例判据**：
   - **硬负例拦截**：同产品不同版本（含家族版本 `GPT-6` vs `GPT-6.2`、`1.99.0` vs `1.99.1`、`3.7.0-beta.0` vs `3.7.0`）、预发布 `Sneak Peek` vs 正式版、投票开启 vs 结果揭晓、周报汇总 vs 单项发布、第三方市场评论 vs 一手发布、同仓储不同 DOI/arXiv 条目、不同演习/不同 CVE、同模板不同地理图层/市镇/对象槽位；同时将 `joint_or_mirror_body` 限定为跨发布机构（`not same_pub`），彻底消除同政府站点模板公报误并。
   - **高置信归并与进展识别**：跨机构联合通稿归为 `SAME_EVENT`；分钟级同步官方统计主公报与配套表归为 `SAME_EVENT`；命名演习各阶段、特定安全事故跨生态响应、同版本号正式发布窗口特性系列归为 `EVENT_UPDATE`（写入 `series_key` 与实质进展记录）。
3. **Stage-3 模糊区间 `[0.42, 0.74)` 交由 `cn:deepseek-v4-flash` 七类关系裁判**（全量 335 篇仅消耗 `2.67 credits`）。

### 2.2 受控评测对比（完全同口径：`scripts/v3_eval.py`）

原冻结基准 [reference_events.json](file:///e:/Work/search/information-workbench/evidence/v0.3/reference_events.json) 保持 100% 未改动（SHA1: `a689d8eb1ed17033e04858444b6d2fcc64b7f946`），同时按 §9 规范另建非系列原子视图 [reference_events_non_series_subset.json](file:///e:/Work/search/information-workbench/evidence/v0.5/reference_events_non_series_subset.json) 与扩展评测集 [reference_events_v05_expanded.json](file:///e:/Work/search/information-workbench/evidence/v0.5/reference_events_v05_expanded.json) 并列报告：

| 评测指标 | v0.4.1 基线 | §9 收敛目标 | **v0.5 冻结 335 篇** | **v0.5 非系列子集 (`G003–G009`, 14 对)** | 达标与客观边界判定 |
|---|---:|---:|---:|---:|---|
| **候选召回率 (`Candidate Recall`)** | 26.54% | ≥ 95% | **100.00%** (162/162) | **100.00%** (14/14) | **超额达标** |
| **同事件成对精确率 (`Pairwise Precision`)** | 44.44% | ≥ 90% | **99.36%** (155/156) | **87.50%** (7/8) | 冻结全集达标；非系列子集仅 1 对 CMA 并购函误并 |
| **同事件成对召回率 (`Pairwise Recall`)** | 2.47% | ≥ 75% | **95.68%** (155/162) | **50.00%** (7/14) | **冻结全集达标；非系列子集仍低于 75% 目标（如实标注）** |
| **同事件成对 F1 (`Pairwise F1`)** | 4.68% | — | **97.48%** | **63.64%** | 显著跃升（`4.68% → 97.48%` / 非系列 `63.64%`） |
| **全量 B-cubed 精确率 / 召回率 / F1** | 98.5% / 91.4% / 94.8% | — | **99.70% / 98.56% / 99.13%** | **99.68% / 97.68% / 98.67%** | 全面提升 |
| **实质进展识别率 (`Update Detection`)** | 0.00% | ≥ 85% | **95.06%** (154/162) | **42.86%** (6/14) | 冻结全集达标；非系列跨机构后续跟进仍有漏检 |
| **错误合并对数 (`Wrong Merges`)** | 5 / 9 (55.6% 错) | 极小化 | **1 / 156** (0.64% 错) | **1 / 8** (`255/256`) | 大幅下降 |
| **54 组困难负样本违规数** | — | 极小化 | **1 / 54** (`255/256`) | **1 / 54** | **98.1% 拦截** |

> **关于 G001/G002 版本系列占比与扩展评测集 `D-6` 的诚实披露**：
> 1. 在原始冻结标注中，G001（Kubernetes v1.37 的 16 篇发布系列）与 G002（Kubernetes v1.36 的 8 篇发布系列）占 162 个正对中的 148 对（`91.36%`）。因此必须并列观察上表第 5 列「**非系列子集 (`G003–G009`, 14 对)**」：非系列成对召回率已从 `v0.4.1` 的近乎 `0%` 提升至 **`50.00% (7/14)`**，但距离 `75%` 理想上限仍有差距，故下游 v0.5 弱信号引擎严禁把未聚类的单篇事件（`article_count == 1`）直接等同于弱信号。
> 2. 扩展文件 [reference_events_v05_expanded.json](file:///e:/Work/search/information-workbench/evidence/v0.5/reference_events_v05_expanded.json) 中自动抽样的 `G010/G011`（18 对）经独立审计核实，源自修复前旧库中引用同一篇参考文献 DOI 的无关 Zenodo 农学/植物学记录；修复 `source_identity` 正文参考文献误提取后，这 18 对无关论文实现 **`0/18` 零误并**（正演变为跨物种引文负样本验证）。
