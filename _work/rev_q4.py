# -*- coding: utf-8 -*-
"""occurred_at 非空事件 + 编造日期检查 + ECHO/DUPLICATE 检查"""
import sqlite3, re, json

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
cur = c.cursor()

n_all = cur.execute("select count(*) from events").fetchone()[0]
n_occ = cur.execute("select count(*) from events where occurred_at is not null").fetchone()[0]
print("events 总数=%d, occurred_at 非空=%d" % (n_all, n_occ))

print("\n== occurred_precision 分布 ==")
for r in cur.execute("select occurred_precision, count(*) from events group by 1 order by 2 desc"):
    print("  ", r)

print("\n== occurred_at 非空的全部事件 ==")
rows = cur.execute("""select event_id, title_zh, occurred_at, occurred_precision, summary
   from events where occurred_at is not null order by occurred_at""").fetchall()
print("count =", len(rows))
for r in rows:
    print("  %s | %s | %s | %s" % (r[0], r[2], r[3], (r[1] or "")[:60]))

print("\n== ECHO / DUPLICATE 检查 ==")
print("relation_type=ECHO:", cur.execute("select count(*) from event_articles where relation_type='ECHO'").fetchone()[0])
print("contribution_type=DUPLICATE:", cur.execute("select count(*) from event_articles where contribution_type='DUPLICATE'").fetchone()[0])
print("articles.duplicate_of 非空:", cur.execute("select count(*) from articles where duplicate_of is not null").fetchone()[0])

print("\n== 最新变化口径 (is_material=1 AND is_backfill=0) ==")
print("满足的行数:", cur.execute("select count(*) from event_updates where is_material=1 and is_backfill=0").fetchone()[0])
print("is_backfill 分布:", cur.execute("select is_backfill, count(*) from event_updates group by 1").fetchall())
print("events.last_material_update_at 非空:", cur.execute("select count(*) from events where last_material_update_at is not null").fetchone()[0])
print("events.material_update_count>0:", cur.execute("select count(*) from events where material_update_count>0").fetchone()[0])
