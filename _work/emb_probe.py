# -*- coding: utf-8 -*-
"""探查数据库结构与样本可用性"""
import sqlite3, sys, json
sys.stdout.reconfigure(encoding="utf-8")

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row
print("== tables ==")
for r in con.execute("select name,type from sqlite_master where type in ('table','view') order by name"):
    print(" ", r[0], r[1])
print("== articles count ==", con.execute("select count(*) from articles").fetchone()[0])
print("== articles columns ==")
for r in con.execute("PRAGMA table_info(articles)"):
    print(" ", r["name"], r["type"])
print("== event_embeddings schema ==")
for r in con.execute("select sql from sqlite_master where name='event_embeddings'"):
    print(r[0])
print("== article_embeddings? ==")
print(con.execute("select count(*) from event_embeddings").fetchone() if con.execute(
    "select count(*) from sqlite_master where name='event_embeddings'").fetchone()[0] else "no table")
