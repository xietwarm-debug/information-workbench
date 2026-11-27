# 01 基线与升级后审计（Baseline Audit）

> 口径说明：本文件所有数字都由 `scripts/baseline_audit.py` 直接查询运行时数据库生成，与之前的交付报告是**不同时间点的快照**，不与历史报告混用。

## 1. 规模

| 指标 | v0.2.0 基线（before） |
|---|---|
| publishers | 1170 |
| channels | 2830 |
| endpoints | 2983 |
| subscriptions_total | 61 |
| subscriptions_enabled | 61 |
| articles | 1449 |
| analyzed | 0 |
| topics | 0 |
| briefs | 1 |
| subscriptions_by_collector | {'api': 5, 'html': 6, 'rss': 50} |

## 2. 采集健康

| 入口运行时状态 | 数量 |
|---|---|
| NOT_VERIFIED | 2922 |
| OK | 39 |
| EMPTY | 18 |
| NETWORK_ERROR | 3 |
| PARSE_ERROR | 1 |

任务结果：{'EMPTY': 30, 'FAILED': 8, 'SUCCESS': 95}；失败类型：{'PARSE': 2, 'INTERNAL': 2, 'HTTP': 2, 'DNS': 2}

## 3. 正文提取

| 状态 | 数量 | 占比 |
|---|---|---|
| failed | 278 | 19.2% |
| ok | 640 | 44.2% |
| partial | 531 | 36.6% |

完整正文率 **44.2%**，平均正文长度 5578 字符。

## 4. 语言

| 语言 | 数量 |
|---|---|
| en | 1382 |
| ja | 36 |
| en-us | 18 |
| fr | 7 |
| es | 3 |
| zh | 1 |
| UNKNOWN | 1 |
| EN-US | 1 |

非英语 66 条、未知 1 条。⚠️ 语言只有一个字段，无识别方法与置信度。

## 5. 日期

| 指标 | 值 |
|---|---|
| published_null | 67 |
| published_future | 14 |
| published_before_2026 | 150 |
| published_equals_collected | 0 |
| published_within_24h | 151 |
| has_time_state_field | False |

⚠️ 没有 `time_state` 字段，历史补采与今日发布无法在本层区分。

## 6. 领域覆盖

| 领域 | 文章数 |
|---|---|
| 信息技术与人工智能 | 526 |
| 经济、金融与资本市场 | 267 |
| 政治、政策与法律 | 153 |
| 数学与基础科学 | 134 |
| 工程、制造与基础设施 | 106 |
| 国际关系与地缘政治 | 90 |
| 教育与社会发展 | 58 |
| 生命科学与医疗健康 | 56 |
| 能源、资源与生态环境 | 39 |
| 商业、产业与企业动态 | 20 |

有文章的领域：**10/12**；无文章：['人文、历史与文化', '人口与社会趋势']

## 7. 分类

文章领域与机构领域完全相同的比例：**100.0%**（1449/1449）—— 说明分类实际上是「继承」，不是按内容判断。

## 8. 首页当前行为

算法：v0.2.0：/dashboard 的 recent 按 collected_at 排序；top_importance 需要 AI 分析（当前 0 条）

当前前 10 条（按采集时间）：

| # | 标题 | 机构 | 等级 | 领域 |
|---|---|---|---|---|
| 1 | Elections - Municipales 2026 - 1erTour - conseil | Open Government, F | L1 | 政治、政策与法律 |
| 2 | Elections - Municipales 2026 - 1erTour - conseil | Open Government, F | L1 | 政治、政策与法律 |
| 3 | État des lieux des masses d'eau 2025 en Grand Es | Open Government, F | L1 | 政治、政策与法律 |
| 4 | Production et rentabilité d'un kit solaire de ba | Open Government, F | L1 | 政治、政策与法律 |
| 5 | Géostandards Risques - Plan de Prévention des Ri | Open Government, F | L1 | 政治、政策与法律 |
| 6 | Retards observés des trains SNCF, train par trai | Open Government, F | L1 | 政治、政策与法律 |
| 7 | Historique des disponibilités TGV Max (Max Jeune | Open Government, F | L1 | 政治、政策与法律 |
| 8 | Géostandards Risques - Plan de Prévention des Ri | Open Government, F | L1 | 政治、政策与法律 |
| 9 | Géostandards Risques - Plan de Prévention des Ri | Open Government, F | L1 | 政治、政策与法律 |
| 10 | Géostandards Risques - Plan de Prévention des Ri | Open Government, F | L1 | 政治、政策与法律 |

## 9. 结论（v0.2.0 的真实问题）

1. **没有价值分层**：没有 S/A/B/C/D/U，首页只能按时间取，等于「最新 10 条」。
2. **时间模型缺失**：无 time_state，历史补采与今日发布混在一起。
3. **分类是继承**：100.0% 与机构领域相同，MIT 的医学论文会被算作「教育」。
4. **语言判定单一**：只有一个字段、无方法/置信度，非英语覆盖被低估。
5. **正文提取 44.2%**：约六成文章只有摘要或抓取失败。
6. **AI 未接通**：analysis 表 0 行。

## 10. 升级后对比（同一脚本、同一口径）

| 指标 | v0.2.0 | v0.2.1 |
|---|---|---|
| 文章数 | 1449 | 1535 |
| 启用订阅 | 61 | 67 |
| AI 分析条数 | 0 | 0 |
| 完整正文率 | 44.2% | 53.4% |
| 非英语条数 | 66 | 119 |
| 有文章的领域 | 10 | 12 |
| 分类继承率 | 100.0% | 88.9% |
| 发布时间未知 | 67 | 77 |