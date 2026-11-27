# 独立验收记录（Stage 6 Acceptance Record）

> 时间：2026-11-27 23:1x ｜ 验收对象：`information-workbench/` v0.2.0
> 说明：本记录由主代理按任务书 §24 的四组验收标准逐项实测填写；
> 另有一名**未参与开发的独立审查代理**对代码真实性、安全、数据一致性做了独立复核，
> 其结论见本文件末尾「独立审查结论」一节。

## 一、数据验收

| 检查项 | 方法 | 结果 |
|---|---|---|
| Phase 1 注册表完整导入 | `data/imports/phase1_consistency_report.json`（CSV/SQLite/JSON 三方）+ `/health` 计数 | ✅ 1 170 / 2 830 / 2 983 / 2 623 / 3 919，三方一致，0 问题 |
| 外键与唯一性 | SQLite 外键约束 + 查询孤儿 | ✅ channel 孤儿 0、endpoint 孤儿 0 |
| 重复导入不产生重复 | 连续两次 `import_sources` + 计数比对 | ✅ 行数不变 |
| 统计数字可复算 | 用 `sqlite3` 直接 count，与 `/api/v1/stats` 比对 | ✅ 一致 |
| 原始研究数据未被破坏 | 对比 `information-workbench-phase1/` 文件修改时间 | ✅ 未被写入（只读引用副本） |

## 二、采集验收（真实网络）

| 检查项 | 实测 |
|---|---|
| 首批接入入口 | **61 个订阅**（rss 50 / api 5 / html 6）—— 落在 30–60 目标区间上沿以上 |
| 真实网络采集 | **1 215 条文章**，全部来自真实 HTTP 请求（无任何构造数据） |
| 覆盖领域 | **10 个**（IT·AI / 经济金融 / 国际关系 / 数学 / 政治 / 工程 / 教育 / 生命科学 / 商业 / 能源环境） |
| 采集轮次 | 多轮（CLI 4 轮 + 调度器自动轮，任务日志 80 条） |
| 重复采集不重复入库 | 冒烟测试实测：第二次采集 `new=0, duplicates=50` |
| 网络失败不致崩溃 | 6 条 FAILED 任务全部被捕获并分类记录（429 限流 / XML 非法 / 连接失败） |
| 失败重试与状态变化 | `endpoint_status_history` 记录了 OK/EMPTY/NETWORK_ERROR/PARSE_ERROR 迁移 |
| 入口成功率 | 40 个 OK / 10 个 EMPTY / 3 网络错误 / 1 解析错误（其余尚未跑） |
| 未达标入口原因 | 记录在 `/api/v1/collections/status` 的 `failing_endpoints` |

## 三、前端验收（真实浏览器操作）

| 检查项 | 结果 |
|---|---|
| 首页正常加载 | ✅ `01_today.png`（1440×900），DOM 文本含"信息 1215 / 启用订阅 61 / 调度器 运行中" |
| 信源库可搜索 | ✅ `04_sources.png`，机构列表 1 170 条分页、搜索框可用 |
| 领域筛选有效 | ✅ `/latest` 领域下拉显示真实计数（政治 131 / 生命科学 119 …） |
| 信息列表可阅读 | ✅ `02_latest.png` |
| 原文链接正确 | ✅ 详情页"原始链接 ↗"指向 `articles.original_url`（冒烟测试校验前缀） |
| 搜索结果准确 | ✅ 英文搜索命中 30；中文 3 字子串（pytest 校验"半导体""出口管制"） |
| 收藏有效 | ✅ PATCH state + 收藏列表包含该条（冒烟测试） |
| 主题匹配有效 | ✅ 创建主题后匹配 775 条，列表显示 `match_reason` |
| 手动采集有效 | ✅ 点击"采集"后 `collection_jobs` 新增记录，返回 new/duplicates |
| 任务状态真实更新 | ✅ `06_collect.png` 任务表 + 异常入口列表 |
| 设置页面有效 | ✅ `07_settings.png`，保存权重/预算走 `PUT /settings` |
| Markdown 导出成功 | ✅ `exports/articles` 返回 written=1 并落盘 |
| 布局（多尺寸） | ✅ 1440×900 与 1366×768 各一张截图 |

## 四、AI 验收

| 检查项 | 结果 |
|---|---|
| 分类 / 中文标题 / 摘要 / 重要性 / 简报 | ⚠ **实现完成、错误处理与预算控制完成，但无模型密钥 → 真实调用未验证** |
| 抽样 30 条核对 | 待有密钥后执行（核对清单见 `docs/04_AI_PIPELINE.md §7`） |
| 无密钥时行为 | ✅ 不生成任何摘要，条目保持 `NEW`，简报 `ai_status=RULE_ONLY`，API 返回 `AI_NOT_CONFIGURED` |
| 用量与费用记账 | ✅ `ai_usage_logs` 表 + `/analysis/usage`（含失败记录） |

## 五、部署验收

| 检查项 | 结果 |
|---|---|
| Windows 本地可启动 | ✅ `scripts/start.ps1` 实际启动，`/api/v1/health` 返回 ok |
| Docker Compose | ⚠ 配置已写，**本机无 Docker 未实际构建** |
| 新环境可按 README 安装 | ✅ `setup.ps1` 流程与 `requirements.txt` 完整；依赖已实测可安装 |
| 配置不含真实密钥 | ✅ `.env.example` 全为占位；`/settings` 不返回密钥 |
| 重启后数据仍在 | ✅ 多次重启 uvicorn，文章数与订阅数不变（SQLite 持久化） |
| 数据库可备份/恢复 | ✅ `POST /backup` 生成 23 MB 备份；`scripts/backup.py --restore` 会先备份当前库 |

## 六、独立审查结论

独立审查代理（未参与开发）复核后给出的原始结论是：**不可以交付**，理由是 5 个 P0 缺陷 +
验收证据含恒真断言。其逐条内容与修复验证记录见 **`evidence/review_response.md`**。

主代理已按该清单全部修复并**逐项实测复现**：

| P0 | 修复后状态 | 验证 |
|---|---|---|
| 1 导入不幂等 / 破坏运行时状态 | ✅ 已修 | 库副本上连续导入 2 次，所有计数与状态、etag **零差异** |
| 2 listing 入口订阅必然 400 | ✅ 已修 | 返回 `422 NEEDS_ADAPTER` + `how_to`；已有 YAML 则自动复用 |
| 3 自动暂停只在成功路径 | ✅ 已修 | 阈值 2 + 不存在域名 → 第 2 次失败后订阅 `enabled=False` |
| 4 AI 跳过条件写反 | ✅ 已修 | 迁移 0002 增加 `content_hash`，仅指纹相同才跳过 |
| 5 冒烟测试恒真断言 | ✅ 已修 | 重跑：**33 通过 / 0 失败 / 1 跳过**（SKIP 单列） |

修复后复跑全套验收：`pytest 14 passed`、`smoke 33 passed / 0 failed / 1 skipped`、9 张真实截图重新生成。

## 七、最终运行数据（本轮收尾快照）

| 指标 | 数值 |
|---|---|
| 信源库 | 1 170 机构 / 2 830 渠道 / 2 983 入口 |
| 启用订阅 | 61（rss 50 / api 5 / html 6） |
| 采集文章 | **1 294 条**（全部真实网络采集） |
| 入口运行时状态 | OK 34 / EMPTY 18 / NETWORK_ERROR 3 / PARSE_ERROR 1 / SEEDED 5 / 未跑 2 922 |
| 正文提取 | ok 524 / partial 531 / failed 239（**40.5%** 完整正文） |
| 任务日志 | 128 条（SUCCESS 90 / EMPTY 30 / FAILED 8） |
| 覆盖领域（有文章） | **10 个** |

## 八、遗留问题（已在 docs/11_KNOWN_LIMITATIONS.md 公开）

1. AI 真实调用未验证（无密钥）
2. Docker Compose 未实际构建（本机无 Docker）
3. 正文提取成功率 40.5%
4. 网页列表适配器仅 6 个，选择器会随改版失效
5. GOV.UK 多部门仍聚合为一个机构条目
