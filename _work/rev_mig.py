# -*- coding: utf-8 -*-
"""对比原库与迁移往返后副本的表/索引结构，检查残留"""
import sqlite3, hashlib, re

ORIG = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
COPY = r"E:\Work\search\information-workbench\_work\rev_copy.db"

def snap(path):
    c = sqlite3.connect(path)
    tabs = {}
    for name, sql in c.execute("select name, sql from sqlite_master where type='table' order by name"):
        tabs[name] = re.sub(r"\s+", " ", (sql or "")).strip()
    idx = {}
    for name, tbl, sql in c.execute(
            "select name, tbl_name, sql from sqlite_master where type='index' order by name"):
        idx[name] = (tbl, re.sub(r"\s+", " ", (sql or "")).strip())
    c.close()
    return tabs, idx

o_t, o_i = snap(ORIG)
c_t, c_i = snap(COPY)

print("原库表数:", len(o_t), " 副本表数:", len(c_t))
print("只在原库:", sorted(set(o_t) - set(c_t)))
print("只在副本:", sorted(set(c_t) - set(o_t)))

diff = [t for t in set(o_t) & set(c_t) if o_t[t].lower() != c_t[t].lower()]
print("\n表结构有差异的表:", diff)
for t in diff:
    print("  原:", o_t[t][:400])
    print("  副:", c_t[t][:400])

print("\n原库索引数:", len(o_i), "副本索引数:", len(c_i))
print("只在原库的索引:", sorted(set(o_i) - set(c_i)))
print("只在副本的索引:", sorted(set(c_i) - set(o_i)))

c = sqlite3.connect(COPY)
print("\n副本数据校验：")
for t in ["articles", "events", "event_articles", "event_updates", "event_claims",
          "entities", "event_entities", "event_relations", "event_embeddings",
          "clustering_jobs", "ai_service_state", "ai_usage_logs"]:
    try:
        print("  %-20s %d" % (t, c.execute("select count(*) from %s" % t).fetchone()[0]))
    except Exception as e:
        print("  %-20s ERR" % t, e)
print("  alembic_version:", c.execute("select * from alembic_version").fetchall())
c.close()
