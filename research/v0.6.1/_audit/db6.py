import sqlite3, sys
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True); c.row_factory = sqlite3.Row
q = lambda s, *a: [dict(r) for r in c.execute(s, a).fetchall()]

print("=== E1: articles ep_id for new materials vs registry_sources.legacy_ep_id ===")
rows = q("""select json_extract(a.source_metadata,'$.registry_source_id') sid, a.ep_id, a.pub_id, a.ch_id,
                   count(*) n, r.legacy_ep_id reg_ep, r.legacy_pub_id reg_pub, r.legacy_ch_id reg_ch
            from articles a left join registry_sources r
              on r.source_id = json_extract(a.source_metadata,'$.registry_source_id')
            where a.article_id>2571 group by 1,2,3,4 order by sid""")
for r in rows: print("  ", r, "  EP_MATCH=", r['ep_id'] == r['reg_ep'], "PUB_MATCH=", r['pub_id'] == r['reg_pub'], "CH_MATCH=", r['ch_id'] == r['reg_ch'])

print("\n=== E2: does endpoint Ee744283f7d exist? ===")
print(q("select ep_id,ch_id,pub_id,pub_name,kind,url,status from endpoint where ep_id in ('Ee744283f7d','Cb5bded0ec9')"))
print("channel Cb5bded0ec9:", q("select ch_id,pub_id,channel_name,status from channel where ch_id='Cb5bded0ec9'"))

print("\n=== E3: org collapse: org_7ybbttwtu22bvp4u members ===")
print(q("""select source_id, display_name, publisher_name, organization_id, independence_key,
                  domain_category, country from registry_sources
           where organization_id='org_7ybbttwtu22bvp4u' """))
print("\norgs with >1 distinct publisher_name (platform-domain collapse candidates):")
print(q("""select organization_id, count(*) n, count(distinct publisher_name) pubs,
                  group_concat(distinct publisher_name) names
           from registry_sources where publisher_role='primary'
           group by 1 having pubs>1 order by pubs desc limit 15"""))

print("\n=== E4: primary orgs with a platform domain (gov.uk/github.com/etc) ===")
print(q("""select organization_id, publisher_name, endpoint from registry_sources
           where endpoint like '%gov.uk%' and publisher_role='primary' order by organization_id"""))
