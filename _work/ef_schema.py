import sqlite3
c=sqlite3.connect("evidence/v0.3/eval_db.db")
for (name,sql) in c.execute("select name,sql from sqlite_master where type='table' order by name"):
    print("###",name)
    print(sql)
    print()
