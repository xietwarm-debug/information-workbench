import sqlite3, sys, json, collections
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]

print("=== articles_fts ddl ===")
print(q("select sql from sqlite_master where name='articles_fts'"))
print("\n=== articles columns ===")
print([r['name'] for r in q("pragma table_info(articles)")])
print("\n=== fts rowid min/max/count ===")
print(q("select min(rowid) mn, max(rowid) mx, count(*) n from articles_fts"))
print("articles id min/max:", q("select min(article_id) mn, max(article_id) mx from articles"))
print("fts rowids >=2572 count:", q("select count(*) n from articles_fts where rowid>=2572"))
print("fts rowids not in articles:", q("select count(*) n from articles_fts where rowid not in (select article_id from articles)"))
print("articles not in fts:", q("select count(*) n from articles where article_id not in (select rowid from articles_fts)"))
print("sample missing:", q("select article_id, processing_status, extraction_status, length(clean_content) lc from articles where article_id not in (select rowid from articles_fts) order by article_id desc limit 20"))

print("\n=== time_state anywhere? ===")
cols = [r['name'] for r in q("pragma table_info(articles)")]
print([x for x in cols if 'time' in x or 'state' in x or 'backfill' in x])
print("distinct source_metadata keys:")
rows = q("select article_id, source_metadata from articles where article_id>2571 limit 3")
for r in rows:
    print("  ", r['article_id'], sorted((json.loads(r['source_metadata']) if r['source_metadata'] else {}).keys()))
print("any source_metadata containing 'time_state':",
      q("select count(*) n from articles where source_metadata like '%time_state%'")[0])
print("any articles column value 'BACKFILL'?")
for col in cols:
    try:
        n = q(f"select count(*) n from articles where cast({col} as text) like '%BACKFILL%'")[0]['n']
        if n: print("   ", col, n)
    except Exception:
        pass

print("\n=== publisher pollution ===")
pcols = [r['name'] for r in q("pragma table_info(publisher)")]
print("publisher cols:", pcols)
print("by source:", q("select source, count(*) n from publisher group by 1 order by n desc"))
print("by publisher_status:", q("select publisher_status, count(*) n from publisher group by 1 order by n desc"))
auto = q("select pub_id,name,domain,source,publisher_status,n_channels,n_endpoints from publisher where source='v0.6.1/ingest_bridge'")
print("auto-created publishers:", len(auto))
for r in auto[:40]: print("   ", r)
print("\n=== channel ===")
ccols = [r['name'] for r in q("pragma table_info(channel)")]
print("channel cols:", ccols)
print("channel by status:", q("select status, count(*) n from channel group by 1 order by n desc"))
print("auto channels:", q("select count(*) n from channel where status='AUTO_REGISTRY'")[0])
print("\n=== endpoint by status ===")
print(q("select status, count(*) n from endpoint group by 1 order by n desc"))
