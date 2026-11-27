# 12 下一阶段交接（Next Phase Handoff）

## 1. 当前状态一句话

一个**能跑、能采、能读、能搜、能收藏**的 v0.2 单机工作台：1 170 机构 / 2 830 渠道 / 2 983 入口已导入，
61 个订阅在真实采集，累计 1 011 条文章，9 个页面全部可用；AI 链路完整但**未用真实密钥验证**。

## 2. 建议的优先级（按投入产出比排序）

### P0-1 把"能采的"接完（预计 3–5 天，收益最大）
- 现状：2 983 入口里只有 29 个真正跑通；`NOT_VERIFIED` 里还躺着大量已验证可用的 RSS/API
- 做法：读 `data/runtime/import_report.json` + `endpoint.status`，按 P0/P1 批量试订阅 →
  用 `--due` 跑一轮 → 看 `collection_jobs` 的 `error_type` 分类处理
- 产出：可用入口从 29 → 150+，文章量自然上去

### P0-2 正文提取率从 39% 提到 70%（预计 2–3 天）
- 现状：`partial 398 / failed 220` 多为"feed 只有摘要"
- 做法：对高价值站点加"正文选择器"配置（复用 `html_list` 的 `config`，加 `content_selector`），
  或在 `extract.from_webpage` 里加站点特定规则；失败样本已记录在 `source_metadata.extract_note`

### P0-3 AI 真实链路验收（有密钥后 1 天）
- 跑 30–50 条真实分析，按 `docs/04_AI_PIPELINE.md §7` 抽样核对数字/日期/事实与推断分离
- 校准评分权重（用真实样本看高分是否真的重要），必要时调整 `app_settings.scoring_weights`

### P1-1 网页列表适配器扩到 20–30 个
- 优先补**教育 / 人文 / 人口**三个域（这三个域当前活跃入口最少）
- 复用"链接回溯祖先链"的推导方法（见 `docs/03_COLLECTION_ENGINE.md §2.3`）
- 目标：让"只能看不能订阅"的领域也有可用的自动采集

### P1-2 引入"实体/事件"轻量聚合
- 现状：`relation_group` 只是把相似标题分组
- 下一步：用 AI 抽取事件五要素（主体/动作/时间/地点/影响），把同一事件的多个一手源聚成"事件卡"
- 明确边界：**仍然不删除任何条目**，只做呈现层聚合

### P2-1 机构层治理
- GOV.UK 多部门拆分（`publisher` 增加 `parent_portal` 或按 URL 路径拆分）
- `publisher_alias` 落地：别名归一（World Bank / World Bank Group 等），人工确认后合并

### P2-2 运维增强
- 定时自动备份（Windows 任务计划 / compose 侧车）
- `status_history` 时间序列分析：自动识别"最近 3 次都是 INVALID"并提示替换源
- 依赖锁定（pip-compile/uv）、CSP 头、可选 Basic Auth

## 3. 接口与数据契约（接手必读）

| 你会用到 | 位置 | 注意 |
|---|---|---|
| 新采集器 | `backend/app/collectors/base.py` | 实现 `collect()` 返回 `CollectorResult`；`published_at` 未知必须是 `None` |
| 新 API 适配器 | `backend/app/collectors/api_adapters.py` | 注册进 `ADAPTERS` 并在 `API_HOST_MAP` 加域名；必须有 `max_items`/时间窗约束 |
| 新网页适配器 | `config/adapters/html_*.yaml` | 纯配置；用 `scripts/install_html_adapters.py --test` 验证 |
| 数据库变更 | `backend/migrations/versions/` | `alembic revision --autogenerate`；不要写 DROP TABLE |
| 新增 API | `backend/app/api/*.py` | 统一错误用 `ApiError`；分页用 `Page` |
| 前端新增页面 | `frontend/src/pages/` + `App.tsx` 的 NAV | 三栏布局复用 `ArticleList` + `ArticleDetailPane` |

**数据不变量（改动前务必确认）**
1. Phase 1 五张表是只读镜像；运行时状态只写 `collection_state` 等运行时字段
2. `published_at` 与 `collected_at` 不许互相冒充
3. `(ep_id, original_url)` 唯一、`(url, kind)` 唯一 —— 幂等的根基
4. 去重只做标记，不删除任何条目
5. 无密钥时 AI 必须"什么都不做"，不许造数据

## 4. 建议的下一轮验收清单

- [ ] 可用入口 ≥150，覆盖 ≥11 个领域
- [ ] 正文提取成功率 ≥60%
- [ ] AI 抽样 30 条：数字/日期零错误、事实与推断可区分、每条可溯源
- [ ] 每日简报连续 7 天可读（且没有"凑数条目"）
- [ ] 备份/恢复演练一次（恢复后文章数与收藏不丢）
- [ ] Docker 在干净机器上跑通（当前唯一未验证的部署路径）

## 5. 交接时请一并阅读

- `docs/11_KNOWN_LIMITATIONS.md`（诚实清单）
- `docs/02_DATABASE_DESIGN.md`（两层结构与不变量）
- `docs/03_COLLECTION_ENGINE.md`（采集契约与状态机）
- `evidence/collection_logs/`（真实失败样本，最有价值）
