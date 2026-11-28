import json
a=json.load(open("evidence/v0.4/clustering_benchmark_v03_baseline.json",encoding="utf-8"))
b=json.load(open("evidence/v0.4/clustering_benchmark_v04.json",encoding="utf-8"))
print("headline identical:", a["headline"]==b["headline"], "| metrics identical:", a["metrics"]==b["metrics"])
print(json.dumps(a["legacy_v03_report"],ensure_ascii=False,indent=1))
print("cand_recall:", json.dumps(a["metrics"]["candidate_recall"],ensure_ascii=False))
print("upd article level:", json.dumps(a["metrics"]["update_detection_group"]["article_level"],ensure_ascii=False))
print("wm examples:", json.dumps(a["metrics"]["wrong_merges"]["merge_two_singletons"]["examples"][:2],ensure_ascii=False))
