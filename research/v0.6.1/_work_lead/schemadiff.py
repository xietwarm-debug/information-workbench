import json
from collections import Counter
from pathlib import Path

REPO = Path(r"E:\Work\search\information-workbench")
schema = json.loads((REPO / "docs/v0.6/source_engineering/06_SOURCE_REGISTRY_SCHEMA.json")
                    .read_text(encoding="utf-8"))
allowed = set(schema["$defs"]["source"]["properties"])
merged = json.loads((REPO / "research/v0.6.1/fusion/out/merged_registry_with_probes.json")
                    .read_text(encoding="utf-8"))
extra, missing = Counter(), Counter()
for r in merged:
    extra.update(set(r) - allowed)
    missing.update(allowed - set(r))
print("extra:", dict(extra))
print("missing:", dict(missing))
