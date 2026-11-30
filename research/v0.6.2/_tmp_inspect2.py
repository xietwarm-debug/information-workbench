import sqlite3, json, sys, os
sys.path.insert(0, r"E:\Work\search\iw-v062\backend")
from app.registry.identity import make_id, registrable_domain, host_of
from pathlib import Path
sys.path.insert(0, r"E:\Work\search\iw-v062\research\v0.6\source_engineering\src")
from se_v06.registry import organization_slug, is_platform_domain

DB = os.environ.get("IW_DB_PATH", r"E:\Work\search\iw-v062\data\runtime\v062_ident.db")
con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
orgs = [dict(r) for r in con.execute("SELECT * FROM organizations")]
print("organizations:", len(orgs))
print("sample orgs:")
for o in orgs[:6]:
    print("  ", o["organization_id"], "|", o["display_name"], "|", o["canonical_domain"], "|",
          o["independence_key"], "| parent=", o["parent_organization_id"], "| extras=", o["extra_domains"])

srcs = [dict(r) for r in con.execute(
    "SELECT source_id,legacy_pub_id,organization_id,publisher_key,publisher_name,source_group_id,"
    "independence_key,publisher_role,role,display_name,endpoint FROM registry_sources")]
print("sources:", len(srcs))

match_slug = match_dom = 0
mismatch = []
for s in srcs:
    name = s["publisher_name"] or s["display_name"] or ""
    dom = registrable_domain(host_of(s["endpoint"] or ""))
    by_slug = make_id("organization", organization_slug(name)) if organization_slug(name) else None
    by_dom = make_id("organization", dom) if dom and not is_platform_domain(dom) else None
    if by_slug == s["organization_id"]:
        match_slug += 1
    elif by_dom == s["organization_id"]:
        match_dom += 1
    else:
        mismatch.append((s["source_id"], name, dom, s["organization_id"], by_slug, by_dom))
print("org matches slug:", match_slug, "dom:", match_dom, "other:", len(mismatch))
for m in mismatch[:25]:
    print("  MISMATCH", m)

# material_links
print("material_links:", list(con.execute("SELECT COUNT(*) FROM material_links"))[0][0])
print("registry_channels:", list(con.execute("SELECT COUNT(*) FROM registry_channels"))[0][0])
print("source_groups:", list(con.execute("SELECT COUNT(*) FROM source_groups"))[0][0])
print("source_group_members:", list(con.execute("SELECT COUNT(*) FROM source_group_members"))[0][0])
print("review_queue open:", list(con.execute("SELECT COUNT(*) FROM review_queue WHERE status='open'"))[0][0])
print("roles:", list(con.execute("SELECT publisher_role,COUNT(*) FROM registry_sources GROUP BY 1")))
