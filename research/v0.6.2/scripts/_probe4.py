from __future__ import annotations
import json
import sqlite3

DB = r"E:\Work\search\iw-v062\data\runtime\workbench.db"
MR = r"E:\Work\search\iw-v062\research\v0.6.1\fusion\out\merged_registry.json"
merged = {r["source_id"]: r for r in json.load(open(MR, encoding="utf-8"))}
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
db = {r["source_id"]: dict(r) for r in con.execute("select * from registry_sources")}
print("merged", len(merged), "db", len(db), "only_db", len(set(db) - set(merged)), "only_merged", len(set(merged) - set(db)))
diff_org = [s for s in merged if s in db and merged[s]["organization_id"] != db[s]["organization_id"]]
diff_grp = [s for s in merged if s in db and merged[s]["source_group_id"] != db[s]["source_group_id"]]
print("diff org", len(diff_org), "diff group", len(diff_grp))
for s in diff_org[:10]:
    print("ORG", s, merged[s]["organization_id"], "->", db[s]["organization_id"], merged[s].get("organization_name"), "|", db[s]["publisher_name"])
for s in diff_grp[:10]:
    print("GRP", s, merged[s]["source_group_id"], "->", db[s]["source_group_id"])
print()
print("enabled in db:", con.execute("select enabled, count(*) from registry_sources group by enabled").fetchall())
print("status:", con.execute("select status, count(*) from registry_sources group by status").fetchall())
print("soft_deleted:", con.execute("select soft_deleted, count(*) from registry_sources group by soft_deleted").fetchall())
print("orgs soft_deleted:", con.execute("select soft_deleted, count(*) from organizations group by soft_deleted").fetchall())
print("groups soft_deleted:", con.execute("select soft_deleted, count(*) from source_groups group by soft_deleted").fetchall())
print()
# org table details
orgs = {r["organization_id"]: dict(r) for r in con.execute("select * from organizations")}
morgs = {r["organization_id"]: r for r in merged.values()}
print("merged org ids", len(morgs), "db orgs", len(orgs))
print("merged orgs not in db:", len(set(morgs) - set(orgs)))
print("db orgs not in merged:", len(set(orgs) - set(morgs)))
for oid in list(set(orgs) - set(morgs))[:8]:
    print("  extra db org", oid, orgs[oid]["display_name"], orgs[oid]["soft_deleted"], orgs[oid]["notes"] and str(orgs[oid]["notes"])[:80])
