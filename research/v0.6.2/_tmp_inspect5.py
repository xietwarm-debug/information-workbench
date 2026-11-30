import sqlite3, json, collections, sys
ROOT = r"E:\Work\search\iw-v062"
sys.path.insert(0, ROOT + r"\backend")
sys.path.insert(0, ROOT + r"\research\v0.6\source_engineering\src")
from app.registry.identity import make_id, registrable_domain, host_of
from se_v06.registry import organization_slug, is_platform_domain

DB = ROOT + r"\data\runtime\v062_ident.db"
con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
src = {r["source_id"]: dict(r) for r in con.execute("SELECT * FROM registry_sources")}
org = {o["organization_id"]: dict(o) for o in con.execute("SELECT * FROM organizations")}
recs = json.load(open(ROOT + r"\research\v0.6.1\fusion\out\merged_registry_with_probes.json", encoding="utf-8"))

def keys_for(r):
    d = src[r["source_id"]]
    dom = registrable_domain(host_of(r.get("endpoint") or ""))
    out = {
        "slug_pub": make_id("organization", organization_slug(r.get("publisher_name") or "")),
        "slug_orgname": make_id("organization", organization_slug(r.get("organization_name") or "")),
        "slug_db_pubname": make_id("organization", organization_slug(d.get("publisher_name") or "")),
        "dom": make_id("organization", dom) if dom else None,
        "dom_platform": is_platform_domain(dom) if dom else None,
        "dom_canon_org": org[d["organization_id"]]["canonical_domain"],
    }
    return out

stat = collections.Counter()
unresolved = []
for r in recs:
    k = keys_for(r)
    d = src[r["source_id"]]
    oid = d["organization_id"]
    if k["dom"] == oid and not k["dom_platform"]:
        stat["DOMAIN"] += 1
    elif k["slug_db_pubname"] == oid:
        stat["SLUG_pubname"] += 1
    elif k["slug_orgname"] == oid:
        stat["SLUG_orgname"] += 1
    elif k["slug_pub"] == oid:
        stat["SLUG_pub"] += 1
    else:
        stat["OTHER"] += 1
        unresolved.append((r["source_id"], r.get("publisher_name"), r.get("organization_name"),
                           d.get("publisher_name"), registrable_domain(host_of(r.get("endpoint") or "")),
                           oid, org[oid]["display_name"], org[oid]["canonical_domain"], org[oid]["extra_domains"]))
print(stat)
print("unresolved:", len(unresolved))
for u in unresolved:
    print("  ", u)

# platform rows: does slug(publisher_name) match?
print("\nplatform-domain rows detail:")
n = 0
for r in recs:
    d = src[r["source_id"]]
    dom = registrable_domain(host_of(r.get("endpoint") or ""))
    if dom and is_platform_domain(dom):
        n += 1
print("rows with platform endpoint domain:", n)
for r in recs:
    d = src[r["source_id"]]
    dom = registrable_domain(host_of(r.get("endpoint") or ""))
    if dom and is_platform_domain(dom) and make_id("organization", organization_slug(d.get("publisher_name") or "")) != d["organization_id"]:
        print("   PLATFORM-NOTSLUG", r["source_id"], d.get("publisher_name"), dom, d["organization_id"], org[d["organization_id"]]["display_name"])
