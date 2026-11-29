import sqlite3, sys, json
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True); c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]
rows = q("""select article_id, original_url, original_title, published_at,
                   json_extract(source_metadata,'$.registry_source_id') sid,
                   length(clean_content) lc, extraction_status
            from articles where article_id>2571 order by article_id""")
print("n =", len(rows))
# deterministic spread across sources
seen = {}
for r in rows:
    seen.setdefault(r['sid'], []).append(r)
pick = []
# take from 8 distinct sources, spread across the id range
order = sorted(seen.keys())
for i, sid in enumerate(order):
    lst = seen[sid]
    pick.append(lst[len(lst)//2])
for r in pick:
    print(json.dumps(r, ensure_ascii=False))
json.dump(pick, open(r"E:\Work\search\information-workbench\research\v0.6.1\_audit\sample.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
# also fetch registry endpoints for those sids
sids = sorted({p['sid'] for p in pick})
print("\nregistry rows:")
for r in q(f"select source_id, display_name, endpoint, publisher_name, organization_id from registry_sources where source_id in ({','.join('?'*len(sids))})", *sids):
    print("  ", r)
