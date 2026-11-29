import sqlite3, sys, collections, json
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]

print("=== T3a independence: role distribution ===")
print(q("select publisher_role, role, count(*) n from registry_sources group by 1,2 order by n desc"))
print("\nprimary orgs:", q("select count(distinct organization_id) n from registry_sources where coalesce(publisher_role,role,'primary')='primary'")[0])
print("all orgs:", q("select count(distinct organization_id) n from registry_sources")[0])
print("independence_keys:", q("select count(distinct independence_key) n from registry_sources")[0])
print("soft_deleted:", q("select soft_deleted, count(*) n from registry_sources group by 1"))

print("\n=== T3b index/aggregator roles marked primary? endpoint domain in known index list ===")
IDX = ('crossref','openalex','pubmed','ncbi','doaj','dblp','europepmc','semanticscholar','zenodo',
       'figshare','hal.','openaire','dataverse','inspirehep','osf.io','arxiv','psyarxiv','ssrn')
rows = q("select source_id, display_name, endpoint, publisher_role, role, organization_id from registry_sources where coalesce(publisher_role,role,'primary')='primary'")
sus = [r for r in rows if any(k in (r['endpoint'] or '').lower() for k in IDX)]
print("primary rows total:", len(rows), "suspects:", len(sus))
for r in sus:
    print("   SUSPECT", r['source_id'], '|', r['display_name'], '|', r['endpoint'], '|org=', r['organization_id'])

print("\n=== T3c independence crowding (>3 sources per key) ===")
crowd = q("""select independence_key, count(*) n, count(distinct organization_id) orgs
             from registry_sources where soft_deleted=0 group by 1 having n>3 order by n desc limit 25""")
print("n crowded keys:", len(crowd))
for r in crowd: print("   ", r)

print("\n=== T3d material_links ===")
print("link_kind:", q("select link_kind, count(*) n from material_links group by 1"))
print("is_primary_material:", q("select is_primary_material, count(*) n from material_links group by 1"))
print("distinct source_id in material_links:", q("select count(distinct source_id) n from material_links")[0])
print("material_key groups with >1 source_id:", q("select count(*) n from (select material_key from material_links group by 1 having count(distinct source_id)>1)")[0])
print("material_key groups with >1 article:", q("select count(*) n from (select material_key from material_links group by 1 having count(distinct article_id)>1)")[0])
print("rows per source:", q("select source_id, count(*) n from material_links group by 1 order by n desc"))
print("sample reprint rows:", q("select * from material_links where link_kind='reprint'"))

print("\n=== T3e new materials (article_id>2571) ===")
print("count:", q("select count(*) n from articles where article_id>2571")[0])
print("with registry_source_id:", q("select count(*) n from articles where article_id>2571 and json_extract(source_metadata,'$.registry_source_id') is not null")[0])
print("published_at null:", q("select count(*) n from articles where article_id>2571 and published_at is null")[0])
print("processing_status:", q("select processing_status, count(*) n from articles where article_id>2571 group by 1 order by n desc"))
print("extraction_status:", q("select extraction_status, count(*) n from articles where article_id>2571 group by 1 order by n desc"))
print("by registry_source_id:", q("select json_extract(source_metadata,'$.registry_source_id') sid, count(*) n from articles where article_id>2571 group by 1 order by n desc"))
print("time_state:", q("select json_extract(source_metadata,'$.time_state') ts, count(*) n from articles where article_id>2571 group by 1"))
print("discovery_method:", q("select discovery_method, count(*) n from articles group by 1 order by n desc"))
print("clean_content len=0:", q("select count(*) n from articles where article_id>2571 and (clean_content is null or length(clean_content)=0)")[0])
print("fts rows for new:", q("select count(*) n from articles_fts where rowid in (select article_id from articles where article_id>2571)")[0])
