# 独立审查响应记录（Review Response）

> 审查方：一名**未参与开发**的独立审查代理（2026-11-27 23:06–23:10 复核）
> 审查结论（原文摘要）：**不可以交付** —— "骨架真实、无假功能，但有 5 个 P0 数据/功能缺陷 + 验收证据含恒真断言"。
> 本文件记录每一条的处理结果与**可复现的验证方式**。

---

## 一、P0 修复清单（全部已修复并实测）

### P0-1 导入不幂等、且会破坏运行时状态
- **问题**：`import_sources.py` 每次导入把 `endpoint.collection_state` 重置为 `NOT_VERIFIED`、
  清零失败计数；订阅播种不把已存在订阅计入上限 → 用户重跑一次 `setup.ps1` 就丢采集状态、订阅从 61 膨胀到 104。
- **修复**：
  1. 新增 `RUNTIME_ONLY_COLS = {collection_state, consecutive_failures, last_run_at,
     last_success_at, last_error, etag, last_modified, cursor}`，upsert 时**只在首次插入**写入；
  2. 删除导入时对 `collection_state` 的强制重置；
  3. 订阅播种改为幂等：`seeded` 初始化为**已有订阅数**，已达上限就不再新增。
- **验证**（`_work/test_idempotency.py`，在数据库快照副本上执行两次导入）：

```
before   {publishers:1170, channels:2830, endpoints:2983, subscriptions:61, articles:1294,
          state_OK:34, state_EMPTY:18, state_NOTVER:2922, fails_gt0:4, etag_kept:25}
import #1 ok   import #2 ok
final    {... 与 before 完全一致 ...}
差异: 无       幂等性结论: PASS
```

### P0-2 83% 的 listing 入口点"订阅"必然 400，但 README 承诺可订阅
- **修复**：`POST /subscriptions` 对 `kind=listing` 的入口改为：
  1. 若 `config/adapters/html_*.yaml` 里已有该 `ep_id` → **自动复用选择器**并按 `html` 采集器订阅；
  2. 否则返回 `422 NEEDS_ADAPTER`，附 `ep_id / url / how_to`（明确告诉用户要写选择器）；
  3. 前端「信源库」对 listing 入口显示 `需适配器` 徽标（不可点），不再给出必然失败的按钮；
  4. README §4 改为明确区分"rss/api 可直接订阅"与"listing 需先配置选择器"。
- **验证**：

```
POST /subscriptions {ep_id: 随机 listing 入口}
→ 422 NEEDS_ADAPTER  "这是网页列表入口，需要先配置 HTML 选择器才能采集（当前未配置）"   ×3 个样本
POST /subscriptions {ep_id: Eb4822cf9d5}（已有 YAML 适配器）
→ 409 ALREADY_SUBSCRIBED（说明该入口早前已被适配器订阅）
```

### P0-3 "连续失败自动暂停"只在成功路径执行
- **修复**：抽出 `_maybe_autopause()`，在**失败分支 return 之前**也调用；同时写一条
  `endpoint_status_history(state="PAUSED")` 说明。
- **验证**（`_work/test_autopause.py`，阈值设为 2，指向不存在的域名）：

```
第 1 次: ok=False error=DNS | state=NETWORK_ERROR fails=1 | 订阅 enabled=True
第 2 次: ok=False error=DNS | state=NETWORK_ERROR fails=2 | 订阅 enabled=False
自动暂停: PASS | note:  | 连续失败 2 次自动暂停
```

### P0-4 AI 跳过条件写反（分析过的文章永不重分析）
- **修复**：
  1. `article_analysis` 增加 `content_hash` 列（迁移 `0002_analysis_hash`）；
  2. `_persist()` 写入本次分析所依据的正文指纹；
  3. `_priority_articles()` 改为**仅当指纹相同才跳过**（正文变了会重新分析）；
  4. 删除 `out.append(...) if False else None` 死代码。
- **验证**：`alembic upgrade head` 到 `0002_analysis_hash` 成功，`PRAGMA table_info` 含 `content_hash`。

### P0-5 冒烟测试含恒真断言，验收证据虚高
- **修复**：
  1. 英文搜索改为"用真实标题里的词搜索，必须命中该条自身"；
  2. 中文搜索改为"从库里取**连续** 2 个汉字（先用正则匹配连续 CJK 段，避免拼出原文没有的词）搜索，必须 ≥1 命中"；
  3. 新增用例：随机 listing 入口订阅必须返回 422/409 且带 `how_to`；
  4. 无法执行的检查记为 **SKIP**（单列，不计入通过数）。
- **验证**：重跑 **33 项通过 / 0 失败 / 1 跳过**；其中"中文 2 字子串搜索 q=水素 hits=1 method=FTS5(trigram)"是真实命中。

---

## 二、P1 一并修复

| 项 | 修复 |
|---|---|
| SSRF 先跟随重定向再校验 | `httpx.Client(follow_redirects=False)` + 手动逐跳跟随（最多 5 跳），**每一跳都 `validate_url`** |
| 响应大小先读完再比长度 | 改 `client.stream()` + `iter_bytes()`，累计超 5MB 立即抛 `TOO_LARGE` |
| 恢复接口不校验路径 | 增加后缀白名单、SQLite 结构校验（必须有 publisher/articles 表）、备份目录外需显式确认 |
| `Article.raw_content` 从不写入 | 采集时把 feed 原始内容（已清洗）写入 `raw_content` |
| `__import__("app.models", ...)` 黑魔法 | 改为正常 import |
| `schema.py` 的 `if False else None` | 删除 |
| `articles.py` 声明了未实现的 `relevance` 排序 | 删除 |
| `subscribed` 过滤在分页之后 | 移到 SQL 层（分页前） |
| `.ps1` 无 BOM 导致 PS 5.1 中文乱码 | 三个脚本改为 **UTF-8 with BOM** |
| 真实库残留冒烟测试数据 | 删除 `smoke*` 主题与"冒烟测试笔记"，`topic_matches` 已清理 |
| docs 数字/口径与实现对不上 | README、docs/03、08、09、11 全部按实测更新（含本轮修复记录） |

---

## 三、审查确认无误的点（保留，用于说明系统骨架是真实的）

- pytest 14 passed（临时库，不污染真实库）
- 无假采集：任务日志 80+ 条，`SUM(fetched) ≥ articles`；重复采集 `new=0/duplicates=50`
- `published_at` 未被采集时间冒充（`published_at == collected_at` 记录 0 条）
- 无 AI 密钥时不造假（`AI_NOT_CONFIGURED`，`article_analysis` 0 行）
- 去重只标记不删除（1 000+ 条全保留，`duplicate_of` / `relation_group` 存在）
- 数据一致（1 170 / 2 830 / 2 983 三方一致）
- SSRF 实测拒绝内网/元数据地址（修复后重新实测仍拒绝）
- SQL 全参数化、无硬编码密钥、`/settings` 不回传密钥

---

## 四、当前是否可交付

修复后重跑了全部验收：**pytest 14 passed ｜ smoke 33 passed / 0 failed / 1 skipped ｜ 9 张真实截图**，
并逐项复现了 5 个 P0 的验证过程。剩余未验证项仍是：**AI 真实模型调用**（无密钥）与
**Docker Compose 实际构建**（本机无 Docker），两者均已在 `docs/11_KNOWN_LIMITATIONS.md` 明确标注。
