import sqlite3, json, collections, sys, re, unicodedata
ROOT = r"E:\Work\search\iw-v062"
sys.path.insert(0, ROOT + r"\backend")
sys.path.insert(0, ROOT + r"\research\v0.6\source_engineering\src")
from app.registry.identity import make_id, registrable_domain, host_of
from se_v06.registry import organization_slug, is_platform_domain, PLATFORM_DOMAINS, slugify

DB = ROOT + r"\data\runtime\v062_ident.db"
con = sqlite3.connect(DB); con.row_factory = sqlite3.Row
srcs = [dict(r) for r in con.execute("SELECT * FROM registry_sources")]
orgs = [dict(o) for o in con.execute("SELECT * FROM organizations")]
recs = {r["source_id"]: r for r in json.load(open(ROOT + r"\research\v0.6.1\fusion\out\merged_registry_with_probes.json", encoding="utf-8"))}

live = [o for o in orgs if not o["soft_deleted"]
        and any(s["organization_id"] == o["organization_id"] for s in srcs)]
print("live orgs used by sources:", len(live))

# domain index from live orgs
dom_idx = collections.defaultdict(set)
for o in live:
    for d in [o["canonical_domain"]] + list(json.loads(o["extra_domains"] or "[]")):
        d = (d or "").strip().lower()
        if d:
            dom_idx[d].add(o["organization_id"])
amb_dom = {d: v for d, v in dom_idx.items() if len(v) > 1}
print("ambiguous domains:", len(amb_dom))
for d, v in sorted(amb_dom.items()):
    print("   ", d, [next(o["display_name"] for o in live if o["organization_id"] == i) for i in v])

name_idx = collections.defaultdict(set)
for o in live:
    for n in [o["display_name"], o["display_name_local"]]:
        if n:
            name_idx[organization_slug(n)].add(o["organization_id"])
for s in srcs:
    pass
amb_name = {n: v for n, v in name_idx.items() if len(v) > 1}
print("ambiguous org names:", len(amb_name))
for n, v in sorted(amb_name.items()):
    print("   ", n, [next(o["display_name"] for o in live if o["organization_id"] == i) for i in v])

# same publisher_name cross org (audit: 8)
byname = collections.defaultdict(set)
for s in srcs:
    byname[s["publisher_name"]].add(s["organization_id"])
cross = {k: sorted(v) for k, v in byname.items() if len(v) > 1}
print("\nsame publisher_name cross-org:", len(cross))
for k, v in cross.items():
    print("   ", k, v, [(next(o["display_name"] for o in orgs if o["organization_id"] == i),
                         next(o["canonical_domain"] for o in orgs if o["organization_id"] == i)) for i in v])
