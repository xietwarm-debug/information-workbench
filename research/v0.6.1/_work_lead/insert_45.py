"""计算"声明方法 vs 实测格式"对照表，并插入到 03 文档 §4.5。"""
import json
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
DOC = Path(r"E:\Work\search\information-workbench\docs\v0.6.1\03_LIVE_SOURCE_VALIDATION.md")
final = json.loads((V / "records/stage_c_final.json").read_text(encoding="utf-8"))["sources"]
raw = {r["source_id"]: r for r in json.loads((V / "gemini_raw/02_SOURCE_REGISTRY.json")
                                            .read_text(encoding="utf-8-sig"))}

GROUPS = {
    "RSS/ATOM": (("RSS", "ATOM"), ("rss", "atom", "rdf")),
    "OPEN_DATA": (("OPEN_DATA",), ("json", "csv", "xml_other", "text")),
    "REST_API": (("REST_API", "GRAPHQL_API"), ("json",)),
    "HTML_MONITOR": (("HTML_MONITOR",), ("html",)),
    "PDF_DOCUMENT": (("PDF_DOCUMENT",), ("pdf",)),
    "SITEMAP": (("SITEMAP",), ("xml_other", "text")),
}
rows = []
for label, (methods, fmts) in GROUPS.items():
    total = match = 0
    for sid, r in final.items():
        ms = raw[sid].get("collection_methods") or []
        if not any(m in methods for m in ms):
            continue
        total += 1
        if r.get("observed_format") in fmts:
            match += 1
    rows.append((label, total, match, total - match))

print("| 声明 | 条数 | 实测符合 | 实测不符合 |")
print("|---|---|---|---|")
for label, total, match, other in rows:
    print("| 含 `%s` | %d | %d | %d |" % (label, total, match, other))

table = ["| 声明 | 条数 | 实测符合 | 实测不符合 |", "|---|---|---|---|"]
for label, total, match, other in rows:
    table.append("| 含 `%s` | %d | %d | %d |" % (label, total, match, other))
table_md = "\n".join(table)

section = """---

## 4.5 声明方法 vs 实测格式（对照 Gemini 的 collection_methods）

%s

> 口径：一条记录可声明多种方法，故各行不可相加；"实测符合"按**主端点**的 `observed_format` 判定
> （RSS/ATOM→rss/atom/rdf；OPEN_DATA→json/csv/xml_other/text；REST_API/GRAPHQL_API→json；
> HTML_MONITOR→html；PDF_DOCUMENT→pdf）。
>
> 结论：**HTML_MONITOR 的声明最可信**（几乎全部命中 HTML）；`REST_API` 与 `OPEN_DATA` 的声明
> 大量落空，根因是"文档页/仓库主页被当成数据端点"（见 §5 的端点修正实验）。

""" % table_md

text = DOC.read_text(encoding="utf-8")
anchor = "---\n\n## 5. 端点修正（Stage C 补充实验）"
if "## 4.5" not in text:
    text = text.replace(anchor, section + anchor, 1)
    DOC.write_text(text, encoding="utf-8", newline="\n")
    print("\ninserted §4.5")
else:
    print("\n§4.5 already present")
