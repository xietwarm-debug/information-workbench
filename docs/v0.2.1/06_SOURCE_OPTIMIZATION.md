# 06 信源组合优化（Source Optimization）

> 目标（任务书 §10）：**不扩大账面信源数量**，只优化"实际接入的信息组合"。
> 全部动作基于 Phase 1 已有的 2 983 个入口，新增订阅必须先通过真实采集验证。

---

## 1. 优化前后对比（同一口径）

| 指标 | v0.2.0 | v0.2.1 |
|---|---|---|
| 启用订阅 | 61 | **67**（新增 10 个实测通过，停用 4 个零产出/长期失败） |
| 有内容的领域 | 9 | **12** |
| 订阅覆盖（按入口领域） | 10 个领域，人文/人口为 0 | **12 个领域**：IT·AI 16、经济 9、数学 7、政治 7、商业 7、国际关系 5、工程 4、生命科学 3、教育 3、**人口 3**、能源 2、**人文 1** |
| 语言覆盖 | en 之外 66 条 | en 之外 **119 条**（fr 57 / ja 51 / es 6 / pt 2 / el 2 / zh 1）+ 160 条 UNKNOWN |
| API 数据库约束 | 5 个学术 API **无约束**（各抓 60 条/轮） | 全部加上时间窗与条数上限（见 §3） |

## 2. 新增的 10 个订阅（全部先实测再启用）

| 领域 | 机构 | 类型 | 实测抓取 |
|---|---|---|---|
| 人文、历史与文化 | Library of Congress（loc.gov/blog/feed） | rss | 5 条 |
| 人口与社会趋势 | United Nations Population Division（population.un.org/rss.xml） | rss | 5 条 |
| 人口与社会趋势 | Pew Research Center（pewresearch.org/feed） | rss | 5 条 |
| 人口与社会趋势 | Pew Research Center（comments/feed） | rss | 5 条（0 新增，内容与上一条重叠 → 保留观察） |
| 商业、产业与企业动态 | World Steel Association（worldsteel.org/feed） | rss | 5 条 |
| 商业、产业与企业动态 | CB Insights（cbinsights.com/research/feed） | rss | 5 条 |
| 商业、产业与企业动态 | JETRO biznews / event / news（3 条） | rss | 各 5 条 |
| 商业、产业与企业动态 | U.S. Chamber of Commerce | rss | 5 条 |

**2 个未通过**（如实记录，不进订阅）：
- The National Archives Discovery API —— 需专用适配器（查询参数）
- World Bank Population API —— 同上
→ 这两条进入"待适配器"队列（`ADAPTER_NEEDED`），不硬接。

## 3. 对"高产低值"来源的处理

**问题**：v0.2.0 的 5 个学术 API 每轮各抓 60 条，且是"最新全部"，导致
科研论文/数据集在信息流里占据绝对多数（实测 Zenodo 60 条 / ArXiv 60 条，S/A 命中率 0%）。

**处理**（`scripts/source_optimization.py --apply-tune`，已应用）：

| 适配器 | v0.2.0 | v0.2.1 约束 |
|---|---|---|
| datacite | 无约束 | `days=7, max_items=10, query=Dataset` |
| zenodo | 无约束 | `days=7, max_items=10, query=type:(dataset OR publication)` |
| hal | 无约束 | `days=7, max_items=10` |
| arxiv | 无分类限制 | `days=3, max_items=15, categories=[cs.AI, cs.LG, cs.CL, econ.GN, q-fin.GN]` |
| biorxiv/medrxiv | 无约束 | `days=2, max_items=12` |
| clinicaltrials | 无约束 | `days=14, max_items=10` |

**停用 4 个**（零产出且状态为 NETWORK_ERROR / PARSE_ERROR / ADAPTER_NEEDED）：
BIS India RSS、Global Infrastructure Hub RSS、U.S. State Dept RSS、Federal Register RSS。
**信源记录全部保留**（只是 `enabled=false` + note 说明原因），可在「采集管理」一键恢复。

## 4. 实际表现（近 14 天，真数据）

| 入口 | 类型 | 文章数 | S/A 命中 | S/A 率 | 正文 ok |
|---|---|---|---|---|---|
| MIT News | rss | 50 | 8 | **16.0%** | 50 |
| Bank of England | rss | 50 | 7 | **14.0%** | 3 |
| Central Bank of UAE | rss | 60 | 1 | 1.7% | 3 |
| OpenAI | rss | 60 | 1 | 1.7% | 3 |
| U.S. BEA | rss | 50 | 0 | 0% | 47 |
| Zenodo | api | 60 | 0 | 0% | 9 |
| Hugging Face | rss | 60 | 0 | 0% | 3 |
| IETF | rss | 60 | 0 | 0% | 5 |
| ACL Anthology | rss | 60 | 0 | 0% | 3 |
| NVIDIA | rss | 60 | 0 | 0% | 60 |
| ArXiv AI | rss | 60 | 0 | 0% | 60 |
| Kubernetes | rss | 50 | 0 | 0% | 50 |

**读数**：
1. **S/A 命中最高的不是"最高产"的源**（MIT News 16%、BoE 14%），而是政策/研究类机构；
2. 学术与技术博客（Zenodo/ArXiv/IETF/HF/NVIDIA/K8s）产量大但 S/A 为 0 —— 它们**不该进首页**，
   但**也不该删**：它们是"专业研究"筛选与主题流的主力（这正是分级 + 快捷筛选存在的意义）；
3. 正文获取率与来源类型强相关（NVIDIA/ArXiv/K8s/MIT 100%，CBUAE/HF 5%）——
   见 `05_EXTRACTION_OPTIMIZATION.md`。

## 5. 领域覆盖策略

| 领域 | 现状 | 策略 |
|---|---|---|
| IT·AI | 16 订阅，产量最大 | 保持；但 ArXiv/HF/NVIDIA/K8s 的内容只进"专业研究"流 |
| 政治/经济 | 7+9 订阅，S/A 命中最高 | 保持，是首页主力 |
| 商业产业 | 由 1 → **7**（worldsteel/CB Insights/JETRO×3/US Chamber/Pew） | 新增后已有内容 |
| 人口社会 | 由 0 → **3**（UN Population、Pew×2） | 已产出 |
| 人文历史 | 由 0 → **1**（LoC blog） | 仍薄，属"低频领域"，用周更频率；Phase 1 里该域多为馆藏 API，需适配器 |
| 教育社会 | 3（MIT News/Harvard Gazette 等） | 保持 |
| 工程制造/能源/生命科学 | 4/2/3 | 保持，低频领域按实际更新周期调度 |

> 没有为了"十二领域每天都有新闻"而硬塞低质源。
> 事实是：**人文与人口领域天然低频**，用周更/月更策略比每天灌水更诚实。

## 6. 仍缺什么（如实）

- 中国官方中文一手源：目前只有 1 条中文文章（`zh`），因为多数中国部委站点对脚本 UA 返回 412/JS 挑战；
  这是**访问限制**，不是没找到（Phase 1 已登记，可在信源库看到 `ACCESS_RESTRICTED`）。
- 人文领域：馆藏类接口需要专用适配器（LoC `?fo=json`、Gallica SRU 等）。
- 距任务书建议的 80–120 个优质入口还差：当前 67 个，**优先保证质量**；
  补齐方式已经脚本化（`scripts/source_optimization.py --apply-add`），补齐前必须逐条实测。
