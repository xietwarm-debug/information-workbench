import sqlite3, json, os, sys, collections
ROOT = r"E:\Work\search\iw-v062"
DB = ROOT + r"\data\runtime\v062_ident.db"
con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
srcs = {r["source_id"]: dict(r) for r in con.execute("SELECT * FROM registry_sources")}
orgs = {o["organization_id"]: dict(o) for o in con.execute("SELECT * FROM organizations")}
groups = {g["group_id"]: dict(g) for g in con.execute("SELECT * FROM source_groups")}
recs = json.load(open(ROOT + r"\research\v0.6.1\fusion\out\merged_registry_with_probes.json", encoding="utf-8"))

drift_org, drift_group, drift_pub, drift_indep = [], [], [], []
for r in recs:
    d = srcs.get(r["source_id"])
    if not d:
        print("MISSING in db:", r["source_id"]); continue
    if r.get("organization_id") != d["organization_id"]:
        drift_org.append((r["source_id"], r.get("publisher_name"), r.get("organization_name"), r.get("organization_id"), d["organization_id"]))
    if (r.get("source_group_id") or "") != (d["source_group_id"] or ""):
        drift_group.append((r["source_id"], r.get("source_group_id"), d["source_group_id"]))
    if r.get("publisher_id") != d["publisher_key"]:
        drift_pub.append((r["source_id"], r.get("publisher_id"), d["publisher_key"]))
    if r.get("independence_key") != d["independence_key"]:
        drift_indep.append((r["source_id"], r.get("independence_key"), d["independence_key"]))
print("drift org:", len(drift_org), "group:", len(drift_group), "pub:", len(drift_pub), "indep:", len(drift_indep))
print("first org drifts:")
for x in drift_org[:10]:
    print("   ", x)
print("distinct old orgs in drift:", len({x[3] for x in drift_org}))
print("distinct new orgs in drift:", len({x[4] for x in drift_org}))

# name->org mapping consistency
name2org = collections.defaultdict(set)
for r in recs:
    d = srcs[r["source_id"]]
    nm = (r.get("organization_name") or "").strip()
    name2org[nm].add(d["organization_id"])
conflicts = {k: sorted(v) for k, v in name2org.items() if len(v) > 1}
print("org_name -> multiple db orgs:", len(conflicts))
for k, v in list(conflicts.items())[:15]:
    print("   ", k, v, [orgs[i]["display_name"] for i in v if i in orgs])

org2names = collections.defaultdict(set)
for r in recs:
    d = srcs[r["source_id"]]
    org2names[d["organization_id"]].add((r.get("organization_name"), r.get("publisher_name")))
multi = {k: v for k, v in org2names.items() if len({x[0] for x in v}) > 1}
print("db org with >1 organization_name:", len(multi))
for k, v in list(multi.items())[:12]:
    print("   ", k, orgs.get(k, {}).get("display_name"), sorted(v))

# extra domains
extra = [(i, o["display_name"], o["canonical_domain"], o["extra_domains"]) for i, o in orgs.items() if o.get("extra_domains")]
print("orgs with extra_domains:", len(extra))
for e in extra[:20]:
    print("   ", e)

print("parent orgs:", [(i, o["display_name"], o["parent_organization_id"]) for i, o in orgs.items() if o.get("parent_organization_id")][:10])
print("soft deleted orgs:", sum(1 for o in orgs.values() if o["soft_deleted"]))
print("group reasons:", collections.Counter(g["group_reason"] for g in groups.values()).most_common())
print("group org null:", sum(1 for g in groups.values() if not g.get("organization_id")))
