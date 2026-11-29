import sqlite3

con = sqlite3.connect(r"E:\Work\search\information-workbench\data\runtime\workbench.db")
q = ("SELECT name FROM sqlite_master WHERE type='table' AND "
     "(name LIKE '%user%' OR name LIKE '%article%' OR name LIKE '%material%' OR name LIKE '%fts%') "
     "ORDER BY name")
for r in con.execute(q):
    print(r[0])
