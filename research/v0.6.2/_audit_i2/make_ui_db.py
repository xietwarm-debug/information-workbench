import sqlite3, os
src = 'file:E:/Work/search/iw-v062/data/runtime/v062_acceptance.db?mode=ro'
dst = 'E:/Work/search/iw-v062/data/runtime/v062_i2_ui.db'
s = sqlite3.connect(src, uri=True)
if os.path.exists(dst):
    os.remove(dst)
d = sqlite3.connect(dst)
s.backup(d)
d.close()
s.close()
c = sqlite3.connect(dst)
print('alembic', c.execute('select version_num from alembic_version').fetchall())
print('articles', c.execute('select count(*) from articles').fetchone()[0])
q = ("select primary_domain, count(*) from articles where primary_domain like '%.com' "
     "or primary_domain like '%.org' or primary_domain like '%.uk' or primary_domain like 'www.%' "
     "group by primary_domain")
print('host_like rows', c.execute(q).fetchall())
print('content_grade dist', c.execute(
    'select content_grade, count(*) from articles group by content_grade order by 2 desc').fetchall())
