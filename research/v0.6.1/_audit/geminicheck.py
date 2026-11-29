import json, sys, collections
sys.stdout.reconfigure(encoding='utf-8')
R = r"E:\Work\search\information-workbench\research\v0.6.1\records"
raw = json.load(open(R + r"\gemini_raw_dummy", encoding="utf-8")) if False else None
prov = json.load(open(r"E:\Work\search\information-workbench\research\v0.6.1\gemini_raw\02_SOURCE_REGISTRY.json",
                     encoding="utf-8"))
recs = prov["sources"] if isinstance(prov, dict) and "sources" in prov else prov
if isinstance(prov, dict):
    print("top keys:", list(prov.keys())[:10])
    for k, v in prov.items():
        if isinstance(v, list):
            recs = v; print("using list key:", k, len(v)); break
print("n =", len(recs))
print("tier dist:", collections.Counter(r.get("quality_tier") for r in recs).most_common())
print("verification_status:", collections.Counter(r.get("verification_status") for r in recs).most_common())
print("source_type:", collections.Counter(r.get("source_type") for r in recs).most_common())
print("default_enabled:", collections.Counter(r.get("default_enabled") for r in recs).most_common())
de = [r for r in recs if r.get("default_enabled") is True]
print("default_enabled True n =", len(de))
CRED = {"API_KEY_FREE", "API_KEY_OPTIONAL", "API_KEY_APPROVAL", "APPROVAL_REQUIRED",
        "API_KEY_PAID_OR_FREE_TIER", "TOKEN_OPTIONAL", "OAUTH2_FREE", "LOGIN_REQUIRED",
        "LOGIN_OPTIONAL", "USER_AGENT_REQUIRED"}
cred = [r for r in de if r.get("authentication") in CRED]
print("default_enabled & needs-cred/UA n =", len(cred))
print(collections.Counter(r.get("authentication") for r in cred).most_common())
for r in cred: print("   ", r.get("source_id"), r.get("authentication"), r.get("access_cost"))
print("\nauthentication all:", collections.Counter(r.get("authentication") for r in recs).most_common())
print("access_cost all:", collections.Counter(r.get("access_cost") for r in recs).most_common())
print("\nscore saturation: records with quality_score>=80:",
      sum(1 for r in recs if (r.get("quality_score") or 0) >= 80),
      "of", len(recs))
# collection methods contradictions
cm = collections.Counter()
for r in recs:
    for m in (r.get("collection_methods") or []):
        cm[m] += 1
print("\ncollection_methods:", cm.most_common())
