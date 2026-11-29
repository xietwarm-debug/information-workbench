"""把 P0-1 修复后的独立性数字同步进 05 与 07/00，并在 05 标注旧值已作废。"""
from pathlib import Path

D = Path(r"E:\Work\search\information-workbench\docs\v0.6.1")

p = D / "05_SECURITY_AND_QUALITY_GATES.md"
s = p.read_text(encoding="utf-8")
s = s.replace(
    "活库 `independence` 快照 = `naive_source_count 390 / organization_count 261 / primary_only_organization_count 229 / inflation 1.70`",
    "活库 `independence` 快照（**P0-1 修复后**）= `naive_source_count 390 / organization_count 275 / "
    "primary_only_organization_count 242 / inflation 1.61`（`research/v0.6.1/records/independence_after_fix.json`）")
s = s.replace(
    "| 390 / 261 / 229 / 1.7 | naive 源数 / 机构数 / 仅 primary 机构数 / 膨胀比 | `import4.txt` 末行 |",
    "| 390 / 275 / 242 / 1.61 | naive 源数 / 机构数 / 仅 primary 机构数 / 膨胀比（修复后） | "
    "`records/independence_after_fix.json`（旧值 390/261/229/1.70 因平台域名当机构键已作废） |")
p.write_text(s, encoding="utf-8", newline="\n")
print("05 updated")

# 07 数据面
p = D / "07_END_TO_END_ACCEPTANCE.md"
s = p.read_text(encoding="utf-8")
s = s.replace("`independence 390/261/229`", "`independence 390/275/242`（P0-1 修复后；旧值 390/261/229 已作废）")
s = s.replace("独立性按 primary 机构：390 → 261 机构 → **229 独立**",
              "独立性按 primary 机构：390 → 275 机构 → **242 独立**（上界；保守读法 240）")
s = s.replace("- `independence_summary`：naive 390 → 机构 261 → **primary 机构 229**（膨胀比 1.70），",
              "- `independence_summary`：naive 390 → 机构 275 → **primary 机构 242**（膨胀比 1.61；上界，保守 240），")
s = s.replace("20 个索引/聚合源被显式排除在独立计数之外。",
              "20 个索引/聚合源被显式排除在独立计数之外；平台域名（github.com 等 44 项）不作机构键。")
p.write_text(s, encoding="utf-8", newline="\n")
print("07 updated")

# 00 补一句口径
p = D / "00_INTEGRATION_SUMMARY.md"
s = p.read_text(encoding="utf-8")
if "242" not in s:
    s = s.replace("| **实际启用数** | **10**（首批核心，全部有 L4 证据） |",
                  "| **独立机构数（primary）** | **242**（390 源 → 275 机构 → 242 独立；膨胀比 1.61，为上界，保守读法 240） |\n"
                  "| **实际启用数** | **10**（首批核心，全部有 L4 证据） |")
p.write_text(s, encoding="utf-8", newline="\n")
print("00 updated")
