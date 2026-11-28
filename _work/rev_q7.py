# -*- coding: utf-8 -*-
"""聚类决策日志、review_status、生命周期"""
import sqlite3
DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB); cur = c.cursor()

print("== events 状态/复核状态 ==")
print("event_status:", cur.execute("select event_status,count(*) from events group by 1").fetchall())
print("review_status:", cur.execute("select review_status,count(*) from events group by 1").fetchall())

print("\n== clustering_jobs 决策分布 ==")
for r in cur.execute("select job_type, decision, count(*) from clustering_jobs group by 1,2 order by 3 desc"):
    print("  ", r)

print("\n== clustering_jobs 时间范围 / 失败数 ==")
print(cur.execute("select min(finished_at), max(finished_at), count(*), sum(ok), sum(1-ok) from clustering_jobs").fetchone())

print("\n== clustering_jobs 决策为 NEED/UNCERTAIN 的样例理由 ==")
for r in cur.execute("""select decision, count(*) n from clustering_jobs group by 1"""):
    print("  ", r)
print("\n-- 前 5 条 UNCERTAIN 的 reason --")
for r in cur.execute("select article_id, decision, round(confidence,3), substr(reason,1,120) from clustering_jobs where decision='UNCERTAIN' limit 5"):
    print("  ", r)

print("\n-- 前 8 条 SAME_EVENT 的 reason（是否来自版本号/批量规则）--")
for r in cur.execute("select article_id, event_id, round(confidence,3), substr(reason,1,110) from clustering_jobs where decision='SAME_EVENT' limit 8"):
    print("  ", r)

print("\n== 多文章事件的聚类理由（定位错聚来源）==")
for ev in ('EV3c2a5bfd42e84796fc','EVdfbadeba88da164661','EV98e58a0ab3a9b6d40b'):
    print(" 事件", ev)
    for r in cur.execute("""select article_id, decision, round(confidence,3), substr(reason,1,150),
        substr(candidates,1,180) from clustering_jobs where event_id=? """, (ev,)):
        print("   ", r)
