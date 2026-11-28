import sqlite3, os
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
for name, sql in con.execute("select name, sql from sqlite_master where type='table' order by name"):
    print('='*70)
    print(sql)
    try:
        n = con.execute('select count(*) from "%s"' % name).fetchone()[0]
        print('-- rows:', n)
    except Exception as e:
        print('-- err', e)
