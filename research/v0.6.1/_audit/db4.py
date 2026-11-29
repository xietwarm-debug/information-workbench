import sqlite3, sys, json
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]

print("=== time_state for new materials ===")
print(q("select time_state, count(*) n from articles where article_id>2571 group by 1 order by n desc"))
print("time_state all:", q("select time_state, count(*) n from articles group by 1 order by n desc"))
print("time_state_reason sample:", q("select time_state_reason, count(*) n from articles where article_id>2571 group by 1"))

print("\n=== FTS by article_id column ===")
print("fts total:", q("select count(*) n from articles_fts")[0])
print("fts new(>2571):", q("select count(*) n from articles_fts where cast(article_id as integer)>2571")[0])
print("articles missing from fts:", q("select count(*) n from articles where article_id not in (select cast(article_id as integer) from articles_fts)")[0])
print("missing sample:", q("select article_id, processing_status, extraction_status, length(clean_content) lc from articles where article_id not in (select cast(article_id as integer) from articles_fts) order by article_id desc limit 12"))
print("missing by status:", q("select extraction_status, processing_status, count(*) n from articles where article_id not in (select cast(article_id as integer) from articles_fts) group by 1,2"))

print("\n=== publisher name/domain duplication vs auto rows ===")
for name in ('Microsoft Research','Federal Reserve Board','Carbon Brief',
             'Medicines and Healthcare products Regulatory Agency (MHRA)','Our World in Data'):
    rows = q("select pub_id,name,domain,source,publisher_status,n_channels from publisher where name=?", name)
    print(f"  name={name!r}: {len(rows)} rows")
    for r in rows: print("      ", r)
for dom in ('microsoft.com','federalreserve.gov','carbonbrief.org','www.gov.uk','ourworldindata.org'):
    rows = q("select pub_id,name,domain,source,publisher_status from publisher where domain=?", dom)
    print(f"  domain={dom!r}: {len(rows)} rows -> {[ (r['pub_id'], r['name'], r['source']) for r in rows ]}")

print("\n=== publishers used by new articles ===")
print(q("""select a.pub_id, p.name, p.source, p.publisher_status, count(*) n
           from articles a left join publisher p on p.pub_id=a.pub_id
           where a.article_id>2571 group by 1 order by n desc"""))
print("\n=== old rows in v0.5 with these pub_ids? ===")
print(q("select count(*) n from articles where article_id<=2571 and pub_id in (select pub_id from publisher where source='v0.6.1/ingest_bridge')"))

print("\n=== new status values injected into v0.5 tables ===")
print("publisher AUTO_REGISTRY:", q("select count(*) n from publisher where publisher_status='AUTO_REGISTRY' or source='v0.6.1/ingest_bridge'")[0])
print("channel AUTO_REGISTRY:", q("select ch_id,pub_id,channel_name,status from channel where status='AUTO_REGISTRY'"))
print("endpoint AUTO_REGISTRY:", q("select ep_id,ch_id,kind,url,status from endpoint where status='AUTO_REGISTRY'"))
