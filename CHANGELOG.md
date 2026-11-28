# CHANGELOG

## v0.2.2 — 2026-11-28

> 主题：**AI 真正接通 + 质量验收**。不新增产品功能，只做接通、修复与验收。

### 安全修复
- **`scripts/ai_eval.py` 凭据外发风险**：v0.2.1 的候选地址里含 `https://api.openai.com/v1`，
  一旦配置密钥，探测会把 `Authorization: Bearer` 发给第三方主机。
  v0.2.2 改为**本机/私网白名单**：只有 loopback/私网地址携带凭据；远程地址必须显式 `--allow-remote`，
  并在输出里记录 `credentials_sent_to` / `credentials_withheld`。
  `scripts/ai_setup.py` 采用同一策略，且**不会**把密钥写进日志或报告。

### AI 接通
- 本地 OpenAI 兼容反代（`IW_AI_BASE_URL=http://127.0.0.1:7863/v1`）接通，凭据只从 `.env` 读取
- `scripts/ai_setup.py`：探测本机模型清单、打开数据库 `ai.enabled`、设置 credits 预算
- **真实成本记账**：每次调用记录反代返回的 `usage.credit`（`ai_usage_logs.credits`），
  并有 `IW_AI_DAILY_CREDIT_LIMIT` 硬闸（默认 500）
- 适配**推理型模型**：自动放大输出预算、空输出重试、非法 JSON 重试、`reasoning_content` 与答案分离

### 调度与阶段分离
- 新增 `article_analysis_stage` 表：L2（基础）与 L3（深度）**各自**记录
  status / model / prompt_version / content_hash / tokens / credits / latency / error
- **修复 L3 饥饿**：v0.2.1 里 L2 完成会把 `processing_status` 改成 `ANALYZED`，
  L3 的候选选择条件永远选不到 → 深度分析实际上从未自动执行。
  现在 `pick_l2_queue()` / `pick_l3_queue()` 分开选，调度器 `auto_run()` 先补 L2 再对 S/A/B 做 L3
- L2/L3 缓存键分别为 (stage, content_hash, prompt_version, model)，换 L3 模型不会让 L2 失效

### AI 结果保护
- `articles.ai_verified` / `ai_verified_at` / `ai_fields_locked`：AI 写入后锁定字段
- 规则重评估（`reprocess` / `/quality/reassess`）**不再覆盖**被锁定的字段
  （content_kind / value_tier / primary_domain / secondary_domains / topic_tags /
  global_importance / domain_importance / title_zh / summary_zh）

### 评测与验收
- `scripts/ai_benchmark.py`：用**现有 200 条冻结评测集**逐条跑真实模型，
  报告每项指标的**真实分母**，支持多模型对比、断点续跑、每模型独立原始文件
- `scripts/ai_audit.py`：逐条核查 AI 输出的**原文依据**（数字可归因、引用可逐字核对）
- 新增 `backend/tests/test_ai_v022.py`（9 项）：凭据安全、阶段缓存独立、队列不饥饿、
  AI 锁定不被覆盖

### 迁移
- `0005_ai_stages`：`article_analysis_stage` 新表；`articles` +4 列；`ai_usage_logs` +2 列


## v0.2.1 — 2026-11-28

### 新增（信息质量）
- **价值分层 S/A/B/C/D/U**：硬门槛 + 多维评分（影响范围/新颖性/证据价值/长期影响/独特性/完整性/置信度），
  论文与数据集默认封顶 B，例行公告只会是 C
- **首页准入门槛**：`GET /api/v1/home` 取代按时间取前 10；含同机构 ≤2、同领域 ≤3、同事件一条、
  不足 10 条不硬凑、未分析内容进"尚待判断"区
- **12 种内容类型**（与领域完全独立）+ **内容驱动领域判定**（三字段并存：内容/机构/渠道）
- **时间模型 6 状态** + 7 个时间字段分离；历史补采不进今日情报
- **语言识别 v2**：脚本 + 停用词打分，记录 method 与 confidence，不再默认 en
- **分层 AI 流水线**：L2 一次调用完成分类+中文标题+摘要+关键事实，L3 仅对 S/A/B 候选；
  缓存键 = content_hash + prompt_version + model + level
- 质量 API：`/quality/distribution`、`/quality/reassess`；文章列表新增
  `quality` 快捷筛选、`value_tier` / `content_kind` / `time_state` 过滤与 `sort=global`

### 修复
- **历史简报窗口错误**：`build_brief(day=...)` 之前内部仍用 now-24h；现按本地自然日窗口，
  支持时区（默认 Asia/Shanghai），并标注 `rebuild_from_backfill`
- 语言被 feed 元数据/机构国家覆盖 → 只看标题与正文
- 分类继承机构领域 → 改为内容判定 + 置信度 + 回退标记
- `_collector_of` 误用 `adapter_hint` 自由文本 → 改为读订阅上的真实适配器名

### 采集与信源
- 学术 API 全部加上时间窗与条数上限（datacite/zenodo/hal/arxiv/biorxiv/clinicaltrials）
- 停用 4 个零产出且失败的订阅（记录保留，可恢复）
- 新增 10 个实测通过的信源（LoC、UN Population、Pew×2、worldsteel、CB Insights、JETRO×3、US Chamber）
- 12 个领域现在都有实际订阅与内容

### 迁移
- `0003_value_time_lang`（articles +15 列 / article_analysis +5 列）
- `0004_domain_method`（domain_method / domain_confidence / topic_tags）

### 测试
- 新增 `backend/tests/test_quality.py`（15 项）与 `test_api_v021.py`（6 项）
- 全量：**35 passed**

### 未验证
- AI 真实模型调用（本地反代需密钥，环境无凭据）
- Docker 镜像实际构建（本机无 Docker）


## v0.2.0 — 2026-11-27

### 新增（v0.2）
- AI 处理流水线：分类 / 中文标题 / 结构化摘要 / 七维重要性评分 / 简报叙事（OpenAI 兼容接口）
- 成本与预算控制：分任务模型、日 token 与费用上限、用量日志、失败不落假数据
- 每日情报简报：四块结构 + 规则版（无密钥）+ AI 增强版 + Markdown 导出
- 关注主题：包含/排除关键词 + 领域/地区/信源限制 + 命中原因
- 收藏与阅读状态：收藏 / 稍后读 / 已读 / 未读 / 不感兴趣 / 标签
- 笔记与 Obsidian 导出：稳定文件名、不覆盖已有笔记、默认只导出摘要
- 系统设置页：AI 预算、评分权重、采集参数、主题、备份

### 新增（v0.1）
- Phase 1 信源库导入（1 170 机构 / 2 830 渠道 / 2 983 入口，幂等 + 三方核对）
- 采集引擎：RSS/Atom、6 个 API 适配器、6 个配置化网页列表适配器
- 调度：APScheduler + 单实例锁 + 到期判定 + 连续失败自动暂停
- 正文提取：feed 全文 → trafilatura → meta 描述 → 标注缺失
- 三层去重：精确 / 近似 / 跨信源相关组（只标记不删除）
- 信息流、详情阅读、全文搜索（FTS5 trigram，中文子串可用）
- 采集管理与健康状态（10 类运行时状态，与 Phase 1 验证状态分离）
- 前端 7 个页面（React + TS + Vite + Tailwind + TanStack Query）

### 修复（开发过程中）
- SQLite 并发写 `database is locked` → 写锁 + 采集分两阶段（无锁网络 / 加锁入库）
- 近似去重"与自己比较"导致全部条目被判重复 → 增加 `exclude_id`
- FTS5 在写事务内同步失败 → 改为事务提交后同步
- `alembic_version` 被隐式事务回滚导致基线重复执行 → env.py 显式 commit
- ClinicalTrials 空 `pageToken` 返回 400 → 空值不传
- HAL API 字段返回 list 导致解析异常 → 统一类型归一
- 中文检索：`unicode61` 无法命中中日子串 → 改用 `trigram`
- 规则初筛把"只有标题的一手公告"误删 → 改为保留并标注正文缺失
- `alembic.ini` 含中文导致 Windows 下 configparser 解码失败 → 改为纯 ASCII

### 已知未验证
- AI 真实模型调用（无密钥）
- Docker Compose 实际构建运行（本机无 Docker）

## v0.1.0 — 2026-11-27
首个可用版本（见上"新增（v0.1）"）。
