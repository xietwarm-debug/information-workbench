# -*- coding: utf-8 -*-
"""查看 samples 合并结果的前排顺序与来源分布。"""
import json
from pathlib import Path

p = Path(r"E:\Work\search\information-workbench\evidence\v0.4\search_samples.json")
d = json.loads(p.read_text("utf-8"))
for q in d["queries"]:
    print("==", q["id"], "|", q["query"], "| merged", q["merged"]["results_count"])
    for h in q["merged"]["hits"][:6]:
        print("   %2d %-14s %-55s %s" % (h["rank"], h["provider"], h["title"][:55], h["canonical_url"][:65]))
    provs = {}
    for h in q["merged"]["hits"]:
        provs[h["provider"]] = provs.get(h["provider"], 0) + 1
    print("   来源分布:", provs)
print("\npage_fetches:", len(d["page_fetches"]))
print("supplementary:", d["supplementary"]["results_count"], d["supplementary"]["error"])
