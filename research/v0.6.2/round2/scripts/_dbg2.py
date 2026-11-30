import json
d = json.load(open(r"E:\Work\search\iw-v062\docs\v0.6\source_engineering\06_SOURCE_REGISTRY_SCHEMA.json", encoding="utf-8"))
print("top keys:", list(d.keys()))
print("root required:", d.get("required"))
print("root props:", len(d.get("properties", {})))
defs = d.get("$defs", {})
print("defs:", list(defs.keys()))
s = defs.get("source", {})
print("source required:", s.get("required"))
print("source additionalProperties:", s.get("additionalProperties"))
props = s.get("properties", {})
print("source props:", len(props))
for k, v in props.items():
    print("  ", k, json.dumps(v, ensure_ascii=False)[:200])
print("\ndiscovery enum:", defs.get("discovery_method") or props.get("discovery_method"))
print("\n--- defs detail ---")
for k, v in defs.items():
    print(k, json.dumps(v, ensure_ascii=False)[:600])
