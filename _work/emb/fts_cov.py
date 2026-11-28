# -*- coding: utf-8 -*-
"""检查 articles_fts 覆盖情况"""
import sqlite3, sys
sys.path.insert(0, r"E:\Work\search\information-workbench")
sys.stdout.reconfigure(encoding="utf-8")
con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
con.row_factory = sqlite3.Row

print("articles_fts rows:", con.execute("select count(*) from articles_fts").fetchone()[0])
print("articles rows:", con.execute("select count(*) from articles").fetchone()[0])
print("missing from fts:", con.execute(
    "select count(*) from articles a where not exists "
    "(select 1 from articles_fts f where cast(f.article_id as int)=a.article_id)").fetchone()[0])
for term in ("人工智能", "数据安全", "模型", "美国政府"):
    try:
        n = con.execute("select count(*) from articles_fts where articles_fts match ?", ('"%s"' % term,)).fetchone()[0]
    except Exception as e:
        n = "ERR %s" % e
    print("  match %-8s -> %s" % (term, n))
print("sample rows:", [dict(r) for r in con.execute(
    "select article_id, substr(title_zh,1,30) t from articles_fts limit 3")])
