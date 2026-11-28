# -*- coding: utf-8 -*-
"""聚类质量、updates、claims 深入核查"""
import sqlite3

DB = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
c = sqlite3.connect(DB)
cur = c.cursor()

print("== event_articles 每事件文章数分布 ==")
for r in cur.execute("""select article_count, count(*) from (
    select event_id, count(*) as article_count from event_articles group by event_id
) group by 1 order by 1"""):
    print("  %d 篇 -> %d 个事件" % r)

print("\n== events.article_count 字段分布 ==")
for r in cur.execute("select article_count, count(*) from events group by 1 order by 1"):
    print("  article_count=%s -> %d 事件" % r)

print("\n== events 无任何 event_articles 的数量 ==")
print(cur.execute("""select count(*) from events e where not exists
  (select 1 from event_articles ea where ea.event_id=e.event_id)""").fetchone()[0])

print("\n== relation_type 分布 ==")
for r in cur.execute("select relation_type, count(*) from event_articles group by 1 order by 2 desc"):
    print(" ", r)

print("\n== contribution_type 分布 ==")
for r in cur.execute("select contribution_type, count(*) from event_articles group by 1 order by 2 desc"):
    print(" ", r)

print("\n== 多文章事件（>=2 篇）列表 ==")
for r in cur.execute("""select event_id, count(*) n from event_articles
  group by event_id having n>=2 order by n desc limit 30"""):
    print(" ", r)

print("\n== event_updates 全部内容 ==")
for r in cur.execute("""select id,event_id,substr(title,1,60),update_type,occurred_at,
  is_material,is_backfill,source_article_id,evidence_article_ids,reported_at,discovered_at
  from event_updates order by id"""):
    print(" ", r)

print("\n== events 中 update_count>0 的 ==")
print(cur.execute("select count(*) from events where update_count>0").fetchone()[0])
print("== events 中 claim_count>0 的 ==")
print(cur.execute("select count(*) from events where claim_count>0").fetchone()[0])
print("== events 中 independent_source_count 分布 ==")
for r in cur.execute("select independent_source_count, count(*) from events group by 1 order by 1"):
    print(" ", r)
