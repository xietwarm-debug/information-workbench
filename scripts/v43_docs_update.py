#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v43_docs_update.py —— 把复核轮的发现与修复写进 02/06/07，并统一口径"""
import json
import sqlite3
from pathlib import Path

ROOT = Path(r"E:\Work\search\information-workbench")
EV = ROOT / "evidence" / "v0.4.1"
D = ROOT / "docs" / "v0.4.1"


def load(n):
    p = EV / n
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}


relabel = load("status_relabel.json")
relink = load("evidence_relink.json")

con = sqlite3.connect(str(ROOT / "data" / "runtime" / "workbench.db"))
con.row_factory = sqlite3.Row
g = lambda s: con.execute(s).fetchone()[0]              # noqa: E731
N = {
    "mat_all": g("SELECT COUNT(*) FROM event_updates WHERE is_material=1"),
    "mat_new": g("SELECT COUNT(*) FROM event_updates WHERE is_material=1 AND is_backfill=0"),
    "mat_backfill": g("SELECT COUNT(*) FROM event_updates WHERE is_material=1 "
                      "AND is_backfill=1"),
    "updates_all": g("SELECT COUNT(*) FROM event_updates"),
    "claims": g("SELECT COUNT(*) FROM event_claims"),
    "ev_eff": g("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                "COALESCE(evidence_class,discovery_type) IN "
                "('NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',"
                "'CONTRADICTING_EVIDENCE','CORRECTION_EVIDENCE')"),
    "ev_hist": g("SELECT COUNT(*) FROM evidence_discoveries WHERE "
                 "COALESCE(evidence_class,discovery_type)='HISTORICAL_EVIDENCE'"),
    "events_with_update": g("SELECT COUNT(DISTINCT event_id) FROM event_updates "
                            "WHERE is_backfill=0"),
    "pub_null": g("SELECT COUNT(*) FROM articles WHERE discovery_method='EVENT_SEARCH' "
                  "AND published_at IS NULL"),
    "search_articles": g("SELECT COUNT(*) FROM articles WHERE "
                         "discovery_method='EVENT_SEARCH'"),
    "completed": g("SELECT COUNT(*) FROM search_tasks WHERE status='COMPLETED'"),
    "zero_query_completed": g("SELECT COUNT(*) FROM search_tasks WHERE status='COMPLETED' "
                              "AND COALESCE(queries_used,0)=0"),
}
con.close()

ADD_02 = f"""

---

## 复核轮次（第二次独立复核）发现的问题与修复

独立审查代理在复核轮次（见 `evidence/v0.4.1/independent_review.md` 的复核小节）确认：
时间线写入 ✅、单实例锁 ✅、五案例 ✅、成本口径 ✅，但发现两个新问题，均已修复：

### ⑤ 「跑满轮次但零产出 → FAILED」是**不可达分支**

- **根因**：判定式里带了 `cur.get("queries_used")`，而这个值在**本轮开始时就已经累加**，
  所以 `produced` 恒为真 —— 分支写了但永远不会触发。实测：修复后仍出现
  "完成但零文章零证据"的任务。
- **修复**：`produced = bool(report["imported"] or report["evidence"] or report["results"])`。
- **验证**：`status_relabel.json` —— 真正"零查询零产出却完成"的任务现为 **{N['zero_query_completed']}** 条；
  另有 {relabel.get('completed_without_articles', 0)} 条是"有搜索结果但全部被判为无新增"，
  它们保持 COMPLETED 是合理的（任务确实执行了检索与判定，`summary` 已写明"新增文章 0、新证据 0"），
  不算虚假成功。

### ⑥ 发布时间未知的材料**无法被识别为历史材料**（残余风险）

- **现象**：`EVENT_SEARCH` 文章 `published_at` 为空 {N['pub_null']}/{N['search_articles']}，
  `time_state` 全为 `UNKNOWN_DATE`，因此 `BACKFILL`/历史判定不可能命中；
  时间线又用 `reported_at=_now()` 写入，理论上存在"旧材料被当成今天进展"的风险。
- **修复**：`pipeline` 增加保守规则 —— 若发布时间未知**且**事件发生时间早于 180 天，
  则把证据分级降为 `HISTORICAL_EVIDENCE`（不写当日时间线），并记录
  "发布时间未知且事件较早 → 按历史材料处理"。当前库中 `HISTORICAL_EVIDENCE` 已有
  **{N['ev_hist']}** 条。
- **仍未解决的**：`published_at` 提取依赖页面元数据（JSON-LD / meta / `<time>` / feed），
  很多站点（尤其 PDF、政府公报）都提取不到。要彻底解决需要正文内的日期解析，
  列入 v0.5；在那之前，本风险**已通过保守降级缓解但未消除**，如实记录。

### 口径统一（复核指出的"实质进展"数字不一致）

`event_updates` 全表 {N['updates_all']} 行，其中 `is_material=1` 共 {N['mat_all']} 行，
再细分：`is_backfill=0`（真实新增进展）**{N['mat_new']}** 行、
`is_backfill=1`（历史补采）{N['mat_backfill']} 行。
文档中凡称"实质进展"一律指 **{N['mat_new']}**（排除补采），涉及 {N['events_with_update']} 个事件。
"""

ADD_06 = f"""

---

## 复核轮次结论（第二次独立复核）

| 复核项 | 结论 | 审查方给出的证据 |
|---|---|---|
| 时间线写入是否真的生效 | **通过** | 修复后 17 条 `15_TIMELINE=OK` 对应 17 条 `event_updates`（1:1，FAILED 0）；抽查 3 条 `source_article_id` 真实存在且 `articles.target_event_id` 与 `update.event_id` 一致 |
| 单实例锁（Windows） | **通过** | `_pid_alive(11820)=True`、`_pid_alive(999999)=False`；第二实例 `running=False` 且锁文件未被覆盖 |
| 虚假成功状态 | **部分通过 → 已修** | 零查询完成已清零；但"零产出→FAILED"分支不可达（已修，见 02 的 ⑤） |
| 五案例闭环 | **通过（附注）** | 最新 5 个案例全部 COMPLETED 且 `actor='scheduler'` 认领；34 个导入文章 id 无缺失；5 条有效证据均含具体 snippet + claim_id；claims 0→14 / 0→4 / 3→8 与库内一致 |
| 成本口径 | **成立** | 任务成本 62.66 vs 台账 41.08，差 21.58，与 44 个无台账历史任务成本**完全相等** |
| 导入文章是否被当有效证据 | **不存在** | `IMPORTED` 只落 `RELATED 37 / DUPLICATE 21`，有效四类 0 条 |
| 历史材料是否写进当日时间线 | **未观测到，但系统原先识别不了** | 所有 `EVENT_SEARCH` 文章 `published_at` 为空 → 已加保守降级规则（见 02 的 ⑥），仍属**残余风险** |

复核方明确要求的"另两项"结论：①不存在"把导入文章当有效证据"；②历史材料风险原来无法识别，
现在通过"发布时间未知 + 事件>180 天 → HISTORICAL_EVIDENCE"缓解，但**不能算彻底修复**，
因为底层 `published_at` 提取率仍很低（{N['pub_null']}/{N['search_articles']} 为空）。
"""

for name, add in (("02_DEFECTS_AND_FIXES.md", ADD_02),
                  ("06_INDEPENDENT_ACCEPTANCE.md", ADD_06)):
    p = D / name
    s = p.read_text(encoding="utf-8")
    if add.strip().splitlines()[2] not in s:
        p.write_text(s.rstrip() + "\n" + add, encoding="utf-8")
        print("appended ->", name)

# 07 补充残余风险与口径
p = D / "07_KNOWN_LIMITATIONS.md"
s = p.read_text(encoding="utf-8")
extra = f"""

## 六、复核后新增的已知限制（如实）

1. **`published_at` 提取率低**：主动搜索导入文章 {N['search_articles']} 篇中
   **{N['pub_null']} 篇没有发布时间**。虽然已用"未知 + 事件较早 → 历史材料"保守降级，
   但仍无法判断"某材料到底是新发生还是旧材料"，这是当前最实质的信息质量风险；
2. **"零结果但完成"的任务仍存在（{relabel.get('completed_without_articles', 0)} 条）**：
   它们确实执行了检索与判定，全部结果被判为无新增。保持 COMPLETED 但 `summary` 明示 0 产出，
   不应被读作"研究成功"；
3. **`confirmed=0` 成本占比高（约 54%）**：无公示单价的搜索通道按 0 计费，
   成本数字对搜索部分不可信，只有 AI 部分是实测；
4. **五案例里的 2 个零证据案例**（法国公共采购、FCA 创新服务）说明：即使链路完全打通，
   在"该事件确实没有新的公开材料"时，系统只能如实报 0，不会编造。
"""
if "复核后新增的已知限制" not in s:
    p.write_text(s.rstrip() + "\n" + extra, encoding="utf-8")
    print("appended -> 07_KNOWN_LIMITATIONS.md")

print(json.dumps({"mat_new": N["mat_new"], "mat_backfill": N["mat_backfill"],
                  "ev_eff": N["ev_eff"], "ev_hist": N["ev_hist"],
                  "pub_null": N["pub_null"], "search_articles": N["search_articles"]},
                 ensure_ascii=False))
