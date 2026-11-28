from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\CHANGELOG.md")
s = p.read_text(encoding="utf-8")

NEW = """# CHANGELOG

## v0.4.1 — 2026-11-28

> 主题：**系统集成与真实运行验收**。不新增业务模块，只把已有能力连成闭环，并接受独立第三方验收。

### 修复（全部经独立审查确认并复核）
- **自动调度只注册 4 个 job** → 改为声明式 10 个 job（新增研究任务消费、关注搜索、信源验证）；
  根因是 v0.4 的字符串替换锚点不匹配、静默失败。
- **事件时间线从未写入却记 OK** → `add_update` 为 keyword-only 签名，代码传了不存在的 `summary/reason`；
  兜底使用了不存在的列；步骤状态写死为恒真。改真实签名 + 13–17 步各自独立失败 + 显式成功标志。
- **Windows 单实例锁失效（可双开调度器）** → `os.kill(pid,0)` 抛 WinError 87 被当作进程不存在；
  改用 `OpenProcess + GetExitCodeProcess`。
- **`'int' object is not iterable` 反复杀死任务** → `new_facts` 是"计数(int)"却被当列表迭代；
  改用 `new_fact_items`，并让单条材料异常不再终止整个任务。
- **零产出仍标 COMPLETED** → 判定式包含轮次开始就已累加的 `queries_used`，分支不可达。
- **证据只写证据表、未挂 `event_articles`** → 事件档案看不到材料；写入后统一 `link_to_event`。
- **候选信源渠道抽取用正文文本找 HTML 链接** → 新增 `fetch_html()`，渠道记录 0 → 271。
- **模型与数据库列不一致 5 处**（`search_result_id` / `extraction_status` / `claim_text` 等）。
- **质量闸把无关官方页面当相关结果** → 增加相关性硬下限（`rel < 0.12` 即使官方域名也拒绝）。

### 新增
- `research/tasks.py`：8 状态机 + 合法转换矩阵 + 6 个检查点 + 心跳/回收/重启恢复。
- `research/budget.py`：调用级预算（reserve/settle/release）+ `budget_ledger` 台账。
- `research/pipeline.py`：17 步材料处理链 + 8 类证据分级。
- 迁移 `0008_v041`：任务状态审计、预算台账、证据分级、溯源字段。
- 实测基准：`evidence/v0.4.1/search_benchmark_20q.json`（20 条冻结查询）。

### 数据（验收时点）
- 事实主张 124 → 744；时间线新增进展 0 → 19；有效证据 1 → 28；缺口完整解决 0 → 39。
- 聚类错误合并 13 → 5，同事件精确率 0.2353 → 0.4444；召回率仍 0.0247（标注口径争议，已并列两套口径）。

## v0.4 — 2026-11-28

> 主题：**主动情报获取与证据补全**。从"被动聚合"升级为"有界主动研究"。

### 新增
- 统一搜索接口与 11 个 provider 适配器（searxng/brave/tavily/exa/serper/ddgs/bing_html/
  so360/crossref/official_site/jina_reader），支持限速、配额、冷却、缓存、脱敏。
- 信息缺口识别（11 类）、AI 搜索计划生成（含规则兜底）、有界研究循环（轮次/查询/页数/预算硬上限）。
- 证据判断与分级、缺口状态机、研究报告与 Obsidian 导出、候选信源发现与验证。
- 前端：主动研究首页、任务详情、候选信源；事件详情新增"证据完整性"与"主动研究"入口。

### 修复（v0.3 遗留）
- 中文 FTS 索引真正生效（`fts_with_title_zh` 2 → 677，`欧盟` 检索 0 → 3 条）。
- 聚类评测口径（B-cubed 纳入全部 335 篇；错误合并拆三类；进展识别与同事件判定分离）。
- 证据独立性：按 DOI / arXiv / 转载组计数，同一原始材料只算一个独立来源。
- 语义召回接入主流程并可安全降级。

"""

i = s.find("\n## v0.3.0")
if i > 0 and "## v0.4.1" not in s:
    s = NEW.rstrip("\n") + "\n" + s[i:]
    p.write_text(s, encoding="utf-8")
    print("CHANGELOG: 已插入 v0.4.1 / v0.4")
else:
    print("CHANGELOG: 已存在或未找到锚点 (i=%s)" % i)
