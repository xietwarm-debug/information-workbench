import sqlite3, sys, json
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]

print("=== registry_sources legacy triple for enabled 10 ===")
for r in q("""select source_id, display_name, endpoint, legacy_pub_id, legacy_ch_id, legacy_ep_id,
                     organization_id, publisher_key, independence_key, source_group_id, publisher_role
              from registry_sources where enabled=1 order by source_id"""):
    print("  ", r)

print("\n=== publisher rows for the involved ids ===")
print(q("select pub_id,name,domain,source,publisher_status,n_channels,n_endpoints from publisher where pub_id in ('rgpy5ymwkdmfkypv','rgphmfpcife7quxu','P5f5846e5fa','P108c61f9f2','Pe59276a231')"))
print("\npublisher rows whose name like Federal Reserve:")
print(q("select pub_id,name,domain,source,publisher_status from publisher where name like '%Federal Reserve%'"))
print("publisher rows with domain like federalreserve:")
print(q("select pub_id,name,domain,source from publisher where domain like '%federalreserve%'"))

print("\n=== new articles: pub_id vs ch_id consistency ===")
print(q("""select a.pub_id, a.ch_id, c.pub_id ch_pub_id, p.name pub_name, c.channel_name, count(*) n
           from articles a
           left join channel c on c.ch_id=a.ch_id
           left join publisher p on p.pub_id=a.pub_id
           where a.article_id>2571 group by 1,2 order by n desc"""))

print("\n=== MHRA/CMA collapse evidence ===")
rows = q("""select json_extract(a.source_metadata,'$.registry_source_id') sid, a.pub_id, a.ch_id,
                   c.pub_id ch_pub, c.channel_name, count(*) n
            from articles a left join channel c on c.ch_id=a.ch_id
            where a.article_id>2571 group by 1,2,3 order by sid""")
for r in rows: print("  ", r)

print("\n=== how many distinct publisher rows for gov.uk-backed sources ===")
print(q("""select publisher_name, legacy_pub_id, count(*) n, group_concat(source_id) sids
           from registry_sources where publisher_name like '%MHRA%' or publisher_name like '%Competition%'
           group by 1,2"""))

print("\n=== independent source count impact in v0.5 tables ===")
print("distinct article pub_id for new materials:", q("select count(distinct pub_id) n from articles where article_id>2571")[0])
print("distinct registry_source_id for new materials:", q("select count(distinct json_extract(source_metadata,'$.registry_source_id')) n from articles where article_id>2571")[0])
