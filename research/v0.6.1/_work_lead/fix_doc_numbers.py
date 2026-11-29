"""把 07/08/00 里的"167/47"更新为最终实测的"187/52"，并补上 IETF 映射成功的记录。"""
from pathlib import Path

DOCS = Path(r"E:\Work\search\information-workbench\docs\v0.6.1")

reps = [
    ("167 条新材料，全部为 v0.6 基线之后新增", "187 条新材料，全部为 v0.6 基线之后新增"),
    ("| 167/167 带 `source_metadata.registry_source_id` + 原始 URL + `material_links` 边（207 条） |",
     "| 187/187 带 `source_metadata.registry_source_id` + 原始 URL + `material_links` 边（227 条） |"),
    ("| **新增 167 条 articles**，`material_links` 207 条", "| **新增 187 条 articles**，`material_links` 227 条"),
    ("| 新材料总数（v0.6 基线之后） | **167** |", "| 新材料总数（v0.6 基线之后） | **187** |"),
    ("| 带 `registry_source_id`（可追溯到登记表行） | **167 / 167 = 100%** |",
     "| 带 `registry_source_id`（可追溯到登记表行） | **187 / 187 = 100%** |"),
    ("| 带原始 URL | 167 / 167 |", "| 带原始 URL | 187 / 187 |"),
    ("| `material_links` 边 | **207**（exact 206、reprint 1） |",
     "| `material_links` 边 | **227**（exact 226、reprint 1） |"),
    ("| `time_state=BACKFILL`（历史材料） | **165 / 167 = 98.8%** |",
     "| `time_state=BACKFILL`（历史材料） | **185 / 187 = 98.9%** |"),
    ("167 条新材料中 **165 条被标 `time_state=BACKFILL`**", "187 条新材料中 **185 条被标 `time_state=BACKFILL`**"),
    ("重采得到 **167 条新材料，其中 47 条带正文**", "重采得到 **167 条新材料，其中 47 条带正文**；随后 IETF 映射配置成功再添 20 条（共 187）"),
    ("正文覆盖只有 47/167", "正文覆盖只有 52/187"),
]

for name in ("07_END_TO_END_ACCEPTANCE.md",):
    p = DOCS / name
    s = p.read_text(encoding="utf-8")
    for a, b in reps:
        s = s.replace(a, b)
    # IETF 那一行：从"失败"改为"配置映射后成功"
    s = s.replace(
        "| `src_s5znskllgcdyisjr` IETF Datatracker API | json | 0 | **失败** | `ADAPTER`：JSON 条目需字段映射（Stage D 的 `json_generic` 配置位尚未填），**如实记为失败，不掩盖** |",
        "| `src_s5znskllgcdyisjr` IETF Datatracker API | json | 0 → **20** | 失败 → **已修复** | 首轮 `ADAPTER_REQUIRED`；补 `record_path=objects / title_field=title / date_field=time / url_field=resource_uri` 后重采 **20 条全部入库**（`records/ietf_after_mapping.json`）。这是「需适配器」类失败的典型：不是源不可用，是没告诉它怎么解析 |")
    p.write_text(s, encoding="utf-8", newline="\n")
    print("updated", name)

# 08 的限制条目也同步
p = DOCS / "08_KNOWN_LIMITATIONS.md"
s = p.read_text(encoding="utf-8")
s = s.replace("6. **正文覆盖只有 47/167**", "6. **正文覆盖只有 52/187**")
s = s.replace("CMA/MHRA 各有 40 条，只有部分条目拿到正文。",
              "CMA/MHRA 各有 40 条，只有部分条目拿到正文；IETF 20 条为 API 记录，正文即结构化字段摘要。")
p.write_text(s, encoding="utf-8", newline="\n")
print("updated 08")

# 00 的总览数字
p = DOCS / "00_INTEGRATION_SUMMARY.md"
s = p.read_text(encoding="utf-8")
s = s.replace("| **实际采集入库材料数** | **167 条新材料**（v0.6 基线之后新增） |",
              "| **实际采集入库材料数** | **187 条新材料**（v0.6 基线之后新增） |")
s = s.replace("真实采到 167 条新材料并走完事件与弱信号链路", "真实采到 187 条新材料并走完事件与弱信号链路")
s = s.replace("采集 167 条新材料 → 事件 38", "采集 187 条新材料 → 事件 38")
s = s.replace("重采后 167 条中 47 条带正文", "重采后 167 条中 47 条带正文（随后 IETF 映射补 20 条，共 187/52）")
p.write_text(s, encoding="utf-8", newline="\n")
print("updated 00")
