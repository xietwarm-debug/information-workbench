import json, collections, os
EV = r"E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1\evidence"
recs = json.load(open(os.path.join(EV, "round2_records_review_copy.json"), encoding="utf-8"))
rc = json.load(open(os.path.join(EV, "round2_recomputed.json"), encoding="utf-8"))

print("=== discovery_method values ===")
print(collections.Counter(r["discovery_method"] for r in recs))
print("\n=== invalid enum ids by value ===")
bad = collections.Counter()
for r in recs:
    if r["discovery_method"] in ("B_VALUE_CHAIN", "C_INSTITUTION_NETWORK", "D_EVENT_BACKTRACE"):
        bad[r["discovery_method"]] += 1
print(bad, "total", sum(bad.values()))

print("\n=== 19 github html endpoints ===")
for sid in rc["github_releases_html_endpoints"]:
    r = next(x for x in recs if x["source_id"] == sid)
    print(sid, "|", r["publication_url"])
    for e in r["collection_endpoints"]:
        print("     ep:", e)

print("\n=== OCDS uk find a tender ===")
for r in recs:
    if "uk_find_a_tender" in r["source_id"]:
        print(json.dumps({k: r[k] for k in ("source_id","name","publication_url","collection_endpoints","api_documentation_url","collection_methods","source_type","quality_tier","verification_status")}, ensure_ascii=False, indent=1))

print("\n=== status counts ===", collections.Counter(r["verification_status"] for r in recs))
print("=== default_enabled ===", collections.Counter(r["default_enabled"] for r in recs))
print("=== source_type ===", collections.Counter(r["source_type"] for r in recs))
print("=== collection_methods (flatten) ===")
cm = collections.Counter()
for r in recs:
    for m in r["collection_methods"]:
        cm[m] += 1
print(cm)
print("=== domains ===", collections.Counter(r["domain"] for r in recs).most_common())
print("=== orgs ===", len({r["organization_id"] for r in recs}), "groups", len({r["source_group_id"] for r in recs}))
print("=== source_id sample non-b32? ===")
import re
bad_ids = [r["source_id"] for r in recs if not re.match(r"^src_[a-z2-7]{16}$", r["source_id"])]
print(len(bad_ids), bad_ids[:5])
bad_org = [r["organization_id"] for r in recs if not re.match(r"^org_[a-z2-7]{16}$", r["organization_id"])]
print("bad org", len(bad_org), bad_org[:5])
bad_grp = [r["source_group_id"] for r in recs if not re.match(r"^(grp|src)_[a-z2-7]{16}$", r["source_group_id"])]
print("bad grp", len(bad_grp), bad_grp[:5])
bad_pub = [r["publisher_id"] for r in recs if not re.match(r"^pub_[a-z2-7]{16}$", r["publisher_id"])]
print("bad pub", len(bad_pub), bad_pub[:5])
print("=== previous_source_id nonnull ===", sum(1 for r in recs if r.get("previous_source_id")))
print("=== quality_tier ===", collections.Counter(r["quality_tier"] for r in recs))
