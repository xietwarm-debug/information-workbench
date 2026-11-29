import json
from collections import Counter
from pathlib import Path

V = Path(r"E:\Work\search\information-workbench\research\v0.6.1")
final = json.loads((V / "records/stage_c_final.json").read_text(encoding="utf-8"))["sources"]
raw = {r["source_id"]: r for r in json.loads((V / "gemini_raw/02_SOURCE_REGISTRY.json")
                                            .read_text(encoding="utf-8-sig"))}

vs = Counter()
vs_l4 = Counter()
for sid, r in final.items():
    g = raw[sid]
    vs[g["verification_status"]] += 1
    if r["levels"].get("sample_parsed"):
        vs_l4[g["verification_status"]] += 1
print("verification_status total:", dict(vs))
print("verification_status L4   :", dict(vs_l4))

st = Counter(r["source_type"] for r in raw.values())
st_l4 = Counter()
for sid, r in final.items():
    if r["levels"].get("sample_parsed"):
        st_l4[raw[sid]["source_type"]] += 1
print("\nsource_type total:", dict(st))
print("source_type L4   :", dict(st_l4))

print("\n声称 RSS/ATOM 但实测不是 feed：")
n = 0
for sid, r in final.items():
    g = raw[sid]
    if any(m in ("RSS", "ATOM") for m in (g.get("collection_methods") or [])):
        fmt = r.get("observed_format")
        if fmt not in ("rss", "atom", "rdf"):
            n += 1
            print("  %-40s methods=%-16s fmt=%-9s L4=%s" % (
                sid, ",".join(g["collection_methods"]), fmt, r["levels"].get("sample_parsed")))
print("  total:", n)

print("\n声称 OPEN_DATA 但实测不是 json/csv/xml：")
n2 = 0
for sid, r in final.items():
    g = raw[sid]
    if "OPEN_DATA" in (g.get("collection_methods") or []):
        fmt = r.get("observed_format")
        if fmt not in ("json", "csv", "xml_other", "text"):
            n2 += 1
print("  total:", n2)
