# -*- coding: utf-8 -*-
"""探查是否有更可靠的"同事件/同稿"真实标注：duplicate_of、relation_group、events、event_articles"""
import sqlite3, sys
sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row

def q(sql, *p):
    return con.execute(sql, p).fetchall()

print("dup 非空:", q("select count(*) c from articles where duplicate_of is not null")[0][0])
print("relation_group 非空:", q("select count(*) c from articles where coalesce(relation_group,'')<>''")[0][0])
for r in q("select relation_group g, count(*) c from articles where coalesce(relation_group,'')<>'' group by g order by c desc limit 10"):
    print("   rg", r["g"], r["c"])
print("events:", q("select count(*) from events")[0][0], "event_articles:", q("select count(*) from event_articles")[0][0])
print("events 有文章的:", q("select count(distinct event_id) from event_articles")[0][0])
print("topic_matches:", q("select count(*) from topic_matches")[0][0])
print("article_analysis:", q("select count(*) from article_analysis")[0][0])
print("content_hash 重复组数:", q("""select count(*) from (select content_hash h, count(*) c from articles
   where coalesce(content_hash,'')<>'' group by h having c>1)""")[0][0])
print("canonical_url 重复组数:", q("""select count(*) from (select canonical_url u, count(*) c from articles
   where coalesce(canonical_url,'')<>'' group by u having c>1)""")[0][0])
print("original_url 重复组数:", q("""select count(*) from (select original_url u, count(*) c from articles
   where coalesce(original_url,'')<>'' group by u having c>1)""")[0][0])

# 同一 events 内的多篇文章分布在多少机构
for r in q("""select ea.event_id, count(*) n, count(distinct a.pub_id) pubs from event_articles ea
   join articles a on a.article_id=ea.article_id group by ea.event_id order by pubs desc limit 10"""):
    print("   event", r["event_id"], "n=", r["n"], "pubs=", r["pubs"])
