"""生成 06_CORE_SUBSCRIPTION_CATALOG.md（表格由真实数据生成，避免手抄错误）。"""
import json
from collections import Counter
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
V = REPO / "research/v0.6.1"
cat = json.loads((V / "records/core_catalog.json").read_text(encoding="utf-8"))
adm = json.loads((V / "records/admission_batches.json").read_text(encoding="utf-8"))
stage_c = json.loads((V / "records/stage_c_final.json").read_text(encoding="utf-8"))["sources"]
DOC = REPO / "docs/v0.6.1/06_CORE_SUBSCRIPTION_CATALOG.md"

recs = cat["records"]
t1 = [r for r in recs if r["admission"] == "core_tier1"]
t2 = [r for r in recs if r["admission"] == "core_tier2"]
bg = [r for r in recs if r["admission"] == "background"]
disc = [r for r in recs if r["admission"] == "background_discovery"]

def row(r):
    return "| `%s` | %s | %s | %s | %s | %s | %s |" % (
        r["source_id"], (r["display_name"] or "")[:30], r["domain_category"],
        r["observed_format"], r["country"], r["provider"],
        (r["endpoint"] or "")[:60])

HDR = ("| source_id | 名称 | 领域 | 实测格式 | 国别 | 来源方 | 端点 |\n"
       "|---|---|---|---|---|---|---|")

lines = []
A = lines.append

A("# 06 · 核心订阅目录与分批准入（Stage F）\n")
A("> 生成脚本：`research/v0.6.1/build_core_catalog.py` + `enable_batch.py`")
A("> 输入：`research/v0.6.1/fusion/out/merged_registry_with_probes.json`（390 条，含 Stage C 真实探测结果）")
A("> 输出：`records/core_catalog.json`、`records/core_catalog.csv`、`records/admission_batches.json`、"
  "`records/admission_review.csv`\n")

A("## 0. 结论：默认全部关闭，按证据分批开门\n")
A("1. **导入 ≠ 启用**。390 条来源导入后一律 `enabled=0`（本次修掉了 v0.6 遗留的"
  "`enabled` 服务端默认值 1 的问题：实测导入后 390/390 全是 enabled=1，已通过 "
  "`import_service` 显式置 `enabled=False` + `--reset` 修正为 0）。")
A("2. **核心候选 50 个**（Tier1 10 + Tier2 40），全部满足：`status=verified`（有程序化 L4 证据）"
  "+ `publisher_role=primary` + 端点是结构化通道或带日期的栏目页 + 非索引/聚合站 + 免认证。")
A("3. **首批只启用 10 个**（Tier1），跑通全链路后再放 Tier2；`enable_batch.py --batch core_tier2` 才动第二批。")
A("4. 另有 **80 个后台监控候选**（可采但价值档一般）、**15 个索引/聚合**（只作发现用，不计独立信源）、"
  "**25 个需配置**（缺 key/登录）、**36 个受限**（robots 禁止/403/DNS 失效）。")

A("\n## 1. 准入判定链（每一道都可复核）\n")
A("| 门禁 | 规则 | 结果 |\n|---|---|---|")
g = json.loads((V / "records/gate_report.json").read_text(encoding="utf-8"))["gates"]
A("| 未通过程序化验证 | `status != verified`（无 L4 证据） | **拒绝 %d** |" % g.get("rejected_unverified", 0))
A("| 命中 robots/策略禁止 | robots.txt 明确 disallow | **拒绝 %d** |" % g.get("rejected_robots_or_policy", 0))
A("| 已死（404/DNS） | 端点不存在 | **拒绝 %d** |" % g.get("rejected_dead", 0))
A("| 文档/说明页 | URL 命中 /docs /help /apidoc /reference 等，且实测为 HTML | **拒绝 %d** |" % g.get("rejected_doc_page", 0))
A("| GitHub 仓库/组织页 | 实测是仓库页面（真实入口是 releases.atom） | **拒绝 %d** |" % g.get("rejected_github_page", 0))
A("| 单篇文章 | 路径像 /news/xxx-slug、/publication/xxx | **拒绝 %d** |" % g.get("rejected_single_article", 0))
A("| 访问受限 | access_mode ∈ blocked/institutional/manual | **拒绝 %d** |" % g.get("rejected_access", 0))

A("\n> 为什么要把「文档页」和「GitHub 仓库页」单独拒掉：Stage C 实测 142 条声明 `REST_API` 的记录里"
  "有 62 条返回的是 HTML，其中大量是把仓库主页/文档页当成了数据端点。不拒掉它们，"
  "核心目录就会被这些「永远采不到内容」的来源稀释。\n")

A("## 2. Tier1：首批启用（10 个，已通过端到端验证）\n")
A(HDR)
for r in t1:
    A(row(r))
A("\n选择理由：6 个是我们自己 v0.6 已两次实测的 feed（结构化 + 高频），"
  "4 个来自 Gemini 交付（PostgreSQL RSS、UK CMA Atom、IETF JSON API、UK MHRA Atom），"
  "覆盖 ai_compute / gov_policy / macro_econ / energy_env / research / engineering / health 七个领域，"
  "用于证明「外部交付的源确实能被生产管线采到」，而不是只采自建源。\n")

A("## 3. Tier2：核心里程碑后第二批（40 个）\n")
A(HDR)
for r in t2:
    A(row(r))

A("\n**Tier2 的结构**：%s。其中结构化通道 %d 个、HTML 栏目页 %d 个（需选择器配置）。\n" % (
    dict(Counter(r["observed_format"] for r in t2)),
    sum(1 for r in t2 if r["observed_format"] in ("rss", "atom", "json", "xml_other", "pdf")),
    sum(1 for r in t2 if r["observed_format"] == "html")))

A("## 4. 后台监控（80 个，不占核心名额）\n")
A("这些来源已通过 L4，但价值档/领域优先级不足，或需要选择器配置。批准入方式："
  "`enable_batch.py --ids <src>` 逐个开，或在 Tier2 稳定后整批开。\n")
A("| 领域 | 数量 | 示例 |\n|---|---|---|")
bg_by_dom = Counter(r["domain_category"] for r in bg)
for dom, n in bg_by_dom.most_common():
    ex = [r for r in bg if r["domain_category"] == dom][:2]
    A("| %s | %d | %s |" % (dom, n, "、".join((r["display_name"] or r["source_id"])[:22] for r in ex)))

A("\n## 5. 索引/聚合（%d 个，只作发现，不计独立信源）\n" % len(disc))
A(HDR)
for r in disc[:12]:
    A(row(r))
A("\n> 这些来源的价值是「发现新的一手来源」，不是「提供独立信号」。它们被强制标为 "
  "`publisher_role=index/aggregator`，在 `independence_summary` 中不计入独立机构数。\n")

A("## 6. 需配置（25 个）与受限（36 个）\n")
A("**需配置**（有 L4 证据但缺凭据，或只到 L3）：")
A("\n| source_id | 领域 | 认证要求 | 缺什么 |\n|---|---|---|---|")
for sid, v in sorted(adm["records"].items(), key=lambda x: x[0]):
    if v["class"] == "needs_config":
        A("| `%s` | %s | %s | %s |" % (sid, v["domain"], v["authentication"],
                                       "；".join(v["reasons"])[:60]))
A("\n**受限**（robots 禁止 / 403 出口封锁 / DNS 失效），一律不采集：\n")
A("| source_id | 原因 |\n|---|---|")
n = 0
for sid, v in sorted(adm["records"].items()):
    if v["class"] == "restricted" and n < 20:
        A("| `%s` | %s |" % (sid, "；".join(v["reasons"])[:70]))
        n += 1

A("\n## 7. 启用与回滚（运维手册）\n")
A("```powershell\n"
  "# 安全态：全部关闭\n"
  "$py research/v0.6.1/enable_batch.py --reset\n"
  "# 首批 10 个\n"
  "$py research/v0.6.1/enable_batch.py --batch core_tier1\n"
  "# 定点追加（必须显式给 id）\n"
  "$py research/v0.6.1/enable_batch.py --ids src_xxx,src_yyy\n"
  "# 查看当前开启状态\n"
  "$py research/v0.6.1/enable_batch.py --status\n"
  "```\n")
A("`enable_batch.py` 的硬约束：")
A("- 只有 `status=verified` 能启用；`suspended/dead/retired` 直接拒绝并在 `records/admission_log.jsonl` 留痕；")
A("- 轮询间隔不低于 **60 分钟**（Gemini 建议值若更短则上调，避免把对方站点打爆）；")
A("- 每次启用都写 `source_status_history`（actor=`stage_f_admission`）；")
A("- 回滚 = `--reset`（关闭全部）+ 需要时 `enable_batch.py --batch core_tier1`。\n")

A("## 8. 与目标数量的对照\n")
A("| 指标 | 目标 | 实际 |\n|---|---|---|")
A("| 候选总数 | — | 251（Gemini）+ 141（自建）= 392，融合去重后 **390** |")
A("| 去重后来源数 | — | **390**（跨库完全相同端点仅 1 对） |")
A("| 实际验证数 | 「尽可能全部」 | **251/251 全部发起真实请求** |")
A("| 样本解析成功 | — | **128/251 = 51.0%**（自建侧 75/141 = 53.2%） |")
A("| 核心订阅候选 | 30–50 | **50**（Tier1 10 + Tier2 40） |")
A("| 首批实际启用 | 「先少量」 | **10** |")
A("| 失败/受限 | 如实列出 | 受限 36 + 不可用 35 + 需配置 25 |")

DOC.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
print("written", DOC, len(lines), "lines")
