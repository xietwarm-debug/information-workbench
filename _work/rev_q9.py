# -*- coding: utf-8 -*-
import sqlite3
c = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
cur = c.cursor()
print("event_articles added_at:", cur.execute("select min(added_at),max(added_at) from event_articles").fetchone())
print("clustering_jobs finished_at:", cur.execute("select min(finished_at),max(finished_at) from clustering_jobs").fetchone())
print("events created_at:", cur.execute("select min(created_at),max(created_at) from events").fetchone())
print()
print("按小时 event_articles:")
for r in cur.execute("select substr(added_at,1,16) h, count(*) from event_articles group by 1 order by 1"):
    print("  ", r)
print("按小时 clustering_jobs:")
for r in cur.execute("select substr(finished_at,1,16) h, job_type, count(*) from clustering_jobs group by 1,2 order by 1"):
    print("  ", r)
print()
print("无对应 job 的 event_articles 按分钟分布:")
for r in cur.execute("""select substr(ea.added_at,1,16) m, count(*) from event_articles ea
   where not exists (select 1 from clustering_jobs j where j.article_id=ea.article_id and j.event_id=ea.event_id)
   group by 1 order by 1"""):
    print("  ", r)
print()
print("有 job 的 event_articles 按分钟分布:")
for r in cur.execute("""select substr(ea.added_at,1,16) m, count(*) from event_articles ea
   where exists (select 1 from clustering_jobs j where j.article_id=ea.article_id and j.event_id=ea.event_id)
   group by 1 order by 1"""):
    print("  ", r)
