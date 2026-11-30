"""adm_inspect.py — 只读查看实验库状态（不改库）。"""
import sqlite3
import sys

DB = sys.argv[1] if len(sys.argv) > 1 else r"E:\Work\search\iw-v062\data\runtime\v062_adm.db"
con = sqlite3.connect(DB)
q = lambda s: con.execute(s).fetchall()  # noqa: E731

print("status/enabled", q("select status, enabled, count(*) from registry_sources group by 1,2"))
print("access_mode", q("select access_mode, count(*) from registry_sources group by 1"))
print("roles", q("select publisher_role, count(*) from registry_sources group by 1"))
print("quality", q("select min(quality_score), max(quality_score), avg(quality_score), count(*) "
                  "from registry_sources"))
print("probes", q("select count(*), sum(sample_parsed) from probe_runs"))
print("latest probe age sample", q("select source_id, tested_at, sample_parsed, sample_obtained, "
                                   "robots_status, text_chars from probe_runs "
                                   "order by tested_at desc limit 5"))
print("legal", q("select source_id, legal from registry_sources where legal is not null limit 3"))
print("schema version", q("select * from schema_meta") if q(
    "select name from sqlite_master where name='schema_meta'") else "no schema_meta")
