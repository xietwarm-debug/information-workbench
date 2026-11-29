import json

d = json.load(open("../../docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json",
                   encoding="utf-8-sig"))
s = d["$defs"]["source"]["properties"]
for k in ("notes", "display_name", "alt_endpoints", "evidence", "source_id", "endpoint"):
    print(k, json.dumps(s[k], ensure_ascii=False)[:220])
