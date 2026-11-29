import sqlite3, sys, os
sys.stdout.reconfigure(encoding='utf-8')
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
q = lambda s, *a: c.execute(s, a).fetchall()
tabs = [r[0] for r in q("select name from sqlite_master where type='table' order by name")]
print("TABLES:", tabs)
for t in tabs:
    try:
        print(f"  {t}: {q(f'select count(*) from {t}')[0][0]}")
    except Exception as e:
        print("  ", t, e)
print()
print("--- registry_sources schema ---")
for r in q("pragma table_info(registry_sources)"):
    print("  ", r)
print()
print("status:", q("select status,count(*) from registry_sources group by status order by 2 desc"))
print("provider:", q("select provenance_provider,count(*) from registry_sources group by 1"))
print()
print("--- 10 enabled ---")
for r in q("""select source_id, display_name, status, enabled, endpoint_kind, poll_interval_minutes,
                      probe_sample_parsed, probe_sample_obtained, probe_http_status, observed_format,
                      publisher_role, independence_key
               from registry_sources where enabled=1 order by source_id"""):
    print("  ", r)
print()
print("--- columns of registry_sources having 'evidence' or 'verif' ---")
cols = [r[1] for r in q("pragma table_info(registry_sources)")]
print("  ", [x for x in cols if 'evid' in x or 'verif' in x or 'probe' in x or 'stat' in x])
