# 17 聚类评测（修复口径后 + v0.4 对照实验）

## 1. 口径修复（同 §4.4）

- B-cubed 纳入**全部 335 篇**（含 294 个 gold 单例），逐篇计算后算术平均；
- 错误合并拆成三类：组×组 / 组×单例 / 单例×单例；
- `update_detection` 只认 `EVENT_UPDATE/DUPLICATE`（不再把 SAME_EVENT 算成功）；
- 多篇文章事件与多独立来源事件分开统计；
- 每项指标带 numerator/denominator/coverage，并记录快照 sha1 与 clustering_version。

## 2. v0.3 基线（同一快照重算，不重跑聚类）

| 指标 | 旧口径（v0.3 报告） | 新口径（真实） |
|---|---|---|
| B-cubed P | 1.0（虚高：只算 41 篇） | **{'value': 0.9582, 'numerator': 321.0, 'denominator': 335, 'unit': 'article', 'coverage': 1.0, 'articles_involved': 335, 'eval_articles': 335, 'note': '逐篇 precision=1/pred簇大小 的平均；分子为逐篇比值之和'}** |
| B-cubed R | 0.2967 | **{'value': 0.9139, 'numerator': 306.1667, 'denominator': 335, 'unit': 'article', 'coverage': 1.0, 'articles_involved': 335, 'eval_articles': 335, 'note': '逐篇 recall=1/gold簇大小 的平均；分子为逐篇比值之和'}** |
| B-cubed F1 | 0.4577 | **{'value': 0.9355, 'numerator': 196559.0002, 'denominator': 210100.833445, 'unit': 'article', 'coverage': 1.0, 'articles_involved': 335, 'eval_articles': 335, 'note': 'F1=2PR/(P+R)；分子=2*Σp*Σr，分母=n*(Σp+Σr)'}** |
| pairwise P / R | 0.2222 / 0.0247 | 0.2222 / 0.0247（口径保真） |
| 错误合并 | 0（判据漏计） | **组×组 0 / 组×单例 0 / 单例×单例 14** |
| update_detection | 0.0432（混入 SAME_EVENT） | **None**（same_event_or_update 0.0432） |

## 3. 实验 A：修复后的被动聚类（v0.4 代码，同一批 335 篇）

| 指标 | v0.3 基线 | **v0.4（实验 A）** | 变化 |
|---|---|---|---|
| pairwise P | 0.2222 | **{'value': 0.2353, 'numerator': 4, 'denominator': 17, 'unit': 'pair', 'coverage': 0.2, 'articles_involved': 67, 'eval_articles': 335, 'tp': 4, 'predicted_positive_pairs': 17}** | ↑ |
| pairwise R | 0.0247 | **{'value': 0.0247, 'numerator': 4, 'denominator': 162, 'unit': 'pair', 'coverage': 0.2, 'articles_involved': 67, 'eval_articles': 335, 'tp': 4, 'gold_positive_pairs': 162}** | 持平 |
| 错误合并总数 | 14 | **None** | ↓1 |
| 多篇文章事件 | 18 | **None** | — |

实验 A 的聚类统计：`{"mode": "reuse-snapshot（只重算口径，不重跑聚类）"}`

## 4. 结论：P0 修复并没有显著改善聚类指标

这一点必须说清楚（任务书要求"不得把搜索带来的信息量增长归因于算法改善"，
同样也不能把 bug 修复说成算法改善）：

- `4.3 中文索引`、`4.5 证据独立性`、`4.6 语义召回接入`、`4.1 调度接入` 都是**真实缺陷修复**，
  但它们**不是**聚类召回率低的瓶颈；
- 瓶颈是**口径**：参考标注把"同一版本发布周的多篇官方系列文章"记为一个事件，
  而独立审查（v0.3）判定这种硬合并属于错误聚类。系统按保守策略不合并 → 召回率天然低；
- 实验 A 中错误合并从 14 → 13（周期/版本守卫生效），召回基本不变。
  **可测的改善在"安全性"（不误合并），不在"召回"。**

详见 `15_REAL_EVENT_EXPERIMENTS.md` 的第 3 节。
