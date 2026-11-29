# 覆盖缺口、局限性与下一轮调研清单（08_COVERAGE_GAPS_AND_LIMITATIONS）

**适用平台**：Information Workbench v0.6  
**版本日期**：2026-11-29  
**透明性原则**：如实披露本次调研在规模、区域、领域、核验深度与技术环境上的客观边界，不虚构数据、不掩盖限制。

---

## 一、规模与领域覆盖缺口

本次调研共完成 **251 个**高保真渠道级一手信息源的实证核验（含 **182 个**非受限程序化采集渠道和 **45 个**默认核心订阅）。对照最终蓝图（1000 候选 / 500 核验 / 200 程序化），以下领域的覆盖密度仍存在明显缺口，需在下一轮定向补齐：

| 一级领域 | 本次核验数 | 蓝图目标 | 缺口重点细分方向 |
| :--- | :---: | :---: | :--- |
| **社会与人口** | 7 | 60 | 各国住房与租金官方统计、地方公共服务缺口、犯罪与公共安全统计、联合国人口司（UN DESA WPP）新 API 端点核验、拉美 CEPALSTAT 与非洲 AfDB 人口数据 |
| **能源与环境** | 12 | 70 | 中国国家能源局/生态环境部细分公开栏目、日本 OCCTO 电网、印度 Grid-India、美国 CAISO/ERCOT、EU ETS 碳配额注册库、JODI 油气数据库、Global Carbon Budget |
| **农业与食品** | 11 | 40 | 日本农林水产省（MAFF）统计、印度农业部（DES）、Eurostat 农业子库、AMIS 农产品市场信息系统、WFP HungerMap、渔业与全球森林砍伐卫星监测（Global Forest Watch） |
| **历史与文化** | 12 | 40 | 中国国家档案局与国家图书馆中华古籍资源库、台湾中研院开放资料、DPLA 美国数字公共图书馆、全球图书 ISBN 与文化旅游产业统计 |
| **经济与商业** | 17 | 130 | 日本 METI 矿工业生产、新加坡 SingStat Table Builder & GeBIZ、印度 MOSPI、德国 Destatis、法国 INSEE、企业工商注册与商业模式/定价追踪细分渠道 |
| **AI 与计算技术** | 55 | 170 | 芯片厂商（NVIDIA CUDA/AMD ROCm/TSMC/ASML）技术文档与发布日志、三大云厂商（AWS/Azure/GCP）What's New RSS、Cloudflare Radar API、机器人（ROS 2）及更多开源数据库/OS 渠道 |
| **其他 6 个领域** | 137 | 570 | 金融（SEDAR+、SEBI、ASIC、IFRS/ISSB、各交易所交割库存）、生命医疗（TGA、MFDS、Health Canada、US CDC MMWR、ECDC、CCDC Weekly）、工程制造（日本 NIMS MatNavi、韩国 KISTI、航空 CAAC）等 |

---

## 二、国家与地区覆盖缺口

当前 251 个来源中，**全球国际组织（68）、东亚（65）、北美（60）、欧洲（41）** 合计占比 **93.2%**，而以下新兴区域明显偏薄（合计仅占 **6.8%**），是下一轮去“欧美/东亚中心化”的首要扩张区：

- **东南亚（当前 2 个，仅新加坡）**：缺少印尼（BPS/BI/OJK）、越南（GSO/SBV）、泰国（BOT/NESDC）、马来西亚（DOSM/BNM）、菲律宾（PSA/BSP）及东盟秘书处（ASEANstats）原生语言官方发布渠道。
- **南亚（当前 2 个，仅印度 RBI/CTRI）**：缺少印度 MOSPI、SEBI、MCA 企业注册、Grid-India、印度专利局（IP India）以及巴基斯坦/孟加拉国核心统计与央行源。
- **拉丁美洲（当前 3 个，巴西 2 + 巴拿马 1）**：缺少墨西哥（INEGI/Banxico）、智利（BCCh/Cochilco 全球铜锂数据）、阿根廷（INDEC）、哥伦比亚（DANE）及联合国拉美经委会（CEPALSTAT API）。
- **中东与北非（当前 3 个，沙特/IRENA/OPEC）**：缺少阿联酋（FCSC/CBUAE）、以色列（CBS/创新局）、土耳其（TurkStat/CBRT）、卡塔尔与埃及官方数据门户。
- **非洲（当前 3 个，南非 SARB/Africa CDC/FEWS NET）**：缺少尼日利亚（NBS/CBN）、肯尼亚（KNBS/CBK）、摩洛哥、非洲开发银行（AfDB Open Data）及非盟统计局。

---

## 三、受限来源、版权与许可风险清单

### 1. 本次明确标记为 `RESTRICTED` 的 4 个高价值受限源
1. **`src_cn_wenshu_judgments`（中国裁判文书网）**：强制实名/手机号登录，反爬极严，禁止自动化批量抓取，仅适合人工定向核查。
2. **`src_cn_cnvd`（CNVD 国家信息安全漏洞共享平台）**：存在强反爬与登录墙，且未修复高危漏洞按合规要求延迟披露。
3. **`src_cn_ccgp_procurement`（中国政府采购网）**：无官方 API，`search.ccgp.gov.cn` 实施极严访问频率封禁。
4. **`src_global_semi_standards`（SEMI 国际半导体制造标准目录）**：标准全文商业付费并带严格 DRM 保护，仅可合法监控公开题录更新。

### 2. 存在许可、商业复用或隐私合规约束的来源
- **个人隐私法规约束**：`src_hk_egazette`（香港宪报含个人资料，受《个人资料（私隐）条例》第 486 章限制，不得用于原收集目的外商业用途）。
- **第三方版权混杂**：`src_us_fred_api`（FRED 部分商业指数序列带版权标记，不可商业再分发）；`src_global_zenodo_api` / `src_us_loc_json_api`（逐条记录版权协议不同，入库必须保存单条 `license` 元数据）。
- **非商业/流量上限约束**：`src_eu_epo_ops_api`（免费账号限 4GB/周且限非商业）、`src_global_un_comtrade_api`（免费层单次行数受限）、`src_global_wipo_patentscope`（批量数据与高级接口收费）。
- **免责与非临床/非法定效力声明**：`src_us_openfda_drug_api`（严禁直接用于临床决策）、`src_us_federal_register_api`（XML/JSON 版不具法定通知效力，正式法律引用须核对 govinfo PDF）。

---

## 四、本次研究环境的技术能力限制

1. **沙箱 VM 无外网出站权限**：本地执行环境禁用 `curl`/Python 外网请求，因此所有 251 个来源均通过搜索与网页/文档浏览完成核验（最高标记至 `DOCS_VERIFIED` / `CHANNEL_VERIFIED`），**未执行真实 HTTP 响应码探测与样例 JSON/XML 解析实测**，故严守诚信未将任何来源标为 `SAMPLE_VALIDATED`。
2. **目标项目仓库不可公开访问**：`https://github.com/xietwarm-debug/information-workbench`（`dev/v0.5`）在检索与浏览工具中均不可访问（疑似私有仓库），因此无法直接读取现有 ORM/数据库 Schema；已在 `09_IMPLEMENTATION_HANDOFF.md` 提供标准化字段映射模板，供拥有仓库权限的开发代理快速对齐。

---

## 五、下一轮深度调研与开发代理验证任务清单

1. **开发代理首期验证（立即执行）**：对 `02_SOURCE_REGISTRY.json` 中 123 个免认证程序化渠道运行自动化 HTTP `GET/HEAD` 探活与样例解析测试，将通过校验的记录晋升为 `SAMPLE_VALIDATED`，并记录实际响应耗时与字段样例。
2. **第二轮信息源扩充（目标补齐至 500+ 核验源 / 250+ 程序化源）**：
   - **批次 A（新兴市场本地化）**：定向补充东南亚、拉美、中东、非洲及印度央行、统计局、证券披露与矿产/农业官方渠道（+80 源）。
   - **批次 B（科技与云基础设施补全）**：补充 NVIDIA/AMD/Intel/TSMC/ASML、AWS/Azure/GCP/Cloudflare、ROS 2 及主流开源数据库/运行时发布频道（+60 源）。
   - **批次 C（社会、能源、农业、文化细分补全）**：补充各国电网、碳市场、住房/公共安全、全球森林与海洋观测、以及中国/东亚数字档案与古籍开放库（+110 源）。
