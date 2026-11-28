# -*- coding: utf-8 -*-
"""复制数据库到 _work/rev_copy.db（sqlite3 backup API）"""
import sqlite3
src = r"E:\Work\search\information-workbench\data\runtime\workbench.db"
dst = r"E:\Work\search\information-workbench\_work\rev_copy.db"
s = sqlite3.connect(src)
d = sqlite3.connect(dst)
with d:
    s.backup(d)
print("copied")
print("src tables:", s.execute("select count(*) from sqlite_master where type='table'").fetchone()[0])
print("dst tables:", d.execute("select count(*) from sqlite_master where type='table'").fetchone()[0])
print("dst alembic:", d.execute("select * from alembic_version").fetchall())
for t in ["events","event_articles","event_updates","event_claims","articles"]:
    print(" ", t, d.execute("select count(*) from %s" % t).fetchone()[0])
s.close(); d.close()
