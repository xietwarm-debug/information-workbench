# -*- coding: utf-8 -*-
"""探查样本分布"""
import sqlite3, sys
sys.stdout.reconfigure(encoding="utf-8")

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row

print("== fts schema ==")
for r in con.execute("select sql from sqlite_master where name='articles_fts'"):
    print(r[0])
print("== event_embeddings rows ==", con.execute("select count(*) from event_embeddings").fetchone()[0])

q = """select count(*) from articles
 where coalesce(title_zh,'')<>'' and length(coalesce(clean_content,''))>=400
   and duplicate_of is null"""
print("== 候选池 (title_zh非空 & 正文>=400 & 非重复) ==", con.execute(q).fetchone()[0])

print("== 按领域 ==")
for r in con.execute("""select coalesce(primary_domain,'(null)') d, count(*) c
 from articles where coalesce(title_zh,'')<>'' and length(coalesce(clean_content,''))>=400
   and duplicate_of is null group by d order by c desc"""):
    print("  %-22s %d" % (r["d"], r["c"]))

print("== 按发布机构 top15 ==")
for r in con.execute("""select a.pub_id, coalesce(p.name,'?') n, count(*) c
 from articles a left join publisher p on p.pub_id=a.pub_id
 where coalesce(a.title_zh,'')<>'' and length(coalesce(a.clean_content,''))>=400
   and a.duplicate_of is null group by a.pub_id order by c desc limit 15"""):
    print("  %-14s %-24s %d" % (r["pub_id"], r["n"], r["c"]))

print("== published_at 范围 ==")
print(con.execute("""select min(published_at), max(published_at),
 count(*) from articles where coalesce(title_zh,'')<>'' and length(coalesce(clean_content,''))>=400""").fetchone()[:])

print("== 原文语言 ==")
for r in con.execute("""select coalesce(original_language,'(null)') l, count(*) c from articles
 where coalesce(title_zh,'')<>'' and length(coalesce(clean_content,''))>=400
 group by l order by c desc"""):
    print("  %-10s %d" % (r["l"], r["c"]))
