# -*- coding: utf-8 -*-
"""看 articles_fts 里到底存了什么"""
import sqlite3, sys
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row
for r in con.execute("select article_id, title, title_zh, summary, substr(content,1,40) c from articles_fts limit 5"):
    print({k: (v[:40] if isinstance(v, str) else v) for k, v in dict(r).items()})
print("非空 title 行数:", con.execute("select count(*) from articles_fts where length(coalesce(title,''))>0").fetchone()[0])
print("非空 title_zh 行数:", con.execute("select count(*) from articles_fts where length(coalesce(title_zh,''))>0").fetchone()[0])
print("非空 content 行数:", con.execute("select count(*) from articles_fts where length(coalesce(content,''))>0").fetchone()[0])
print("非空 summary 行数:", con.execute("select count(*) from articles_fts where length(coalesce(summary,''))>0").fetchone()[0])
# 直接对 articles 表做对比
print("articles 非空 title_zh:", con.execute("select count(*) from articles where length(coalesce(title_zh,''))>0").fetchone()[0])
