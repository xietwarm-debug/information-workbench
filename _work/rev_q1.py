# -*- coding: utf-8 -*-
"""基础统计：事件表行数、表清单、列定义"""
import sqlite3, sys, json

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
cur = c.cursor()

print("== 表清单 ==")
rows = cur.execute("select name from sqlite_master where type='table' order by name").fetchall()
names = [r[0] for r in rows]
print(", ".join(names))

print("\n== 关键表行数 ==")
for t in ["articles", "sources", "events", "event_articles", "event_updates",
          "event_claims", "entities", "event_entities", "event_relations",
          "event_watchlist", "event_history", "clustering_jobs", "user_event_state",
          "event_embeddings", "ai_service_state", "ai_usage_logs"]:
    try:
        n = cur.execute("select count(*) from %s" % t).fetchone()[0]
        print("%-22s %d" % (t, n))
    except Exception as e:
        print("%-22s ERR %s" % (t, e))

print("\n== alembic_version ==")
try:
    print(cur.execute("select * from alembic_version").fetchall())
except Exception as e:
    print("ERR", e)

print("\n== events 状态分布 ==")
for r in cur.execute("select event_status, count(*) from events group by 1 order by 2 desc"):
    print(r)

print("\n== events 类型分布 ==")
for r in cur.execute("select event_type, count(*) from events group by 1 order by 2 desc"):
    print(r)
