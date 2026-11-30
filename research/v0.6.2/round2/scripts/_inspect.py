import json, collections, sys, os
EV = r"E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\evidence"
recs = json.load(open(os.path.join(EV, "round2_records_review_copy.json"), encoding="utf-8"))
print("REVIEW_COPY type", type(recs).__name__, "len", len(recs))
keys = collections.Counter()
for r in recs:
    for k in r:
        keys[k] += 1
print("n_keys", len(keys))
for k, v in sorted(keys.items()):
    print("  ", k, v)
print("--- first record ---")
print(json.dumps(recs[0], ensure_ascii=False, indent=1))

rc = json.load(open(os.path.join(EV, "round2_recomputed.json"), encoding="utf-8"))
print("=== RECOMPUTED ===", type(rc).__name__)
def walk(o, pre=""):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, (dict, list)):
                print(pre + k, type(v).__name__, len(v)); walk(v, pre + "  ")
            else:
                print(pre + k, "=", str(v)[:160])
    elif isinstance(o, list):
        if o and isinstance(o[0], (dict, list)):
            walk(o[0], pre + "  ")
        else:
            print(pre, o[:5])
walk(rc)
