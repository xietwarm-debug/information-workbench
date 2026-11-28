import sqlite3, os
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row

BASE = """
from articles
where length(clean_content)>=400 and duplicate_of is null
  and value_tier in ('S','A','B','C')
"""
print('base count:', con.execute('select count(*) ' + BASE).fetchone()[0])
print('total articles:', con.execute('select count(*) from articles').fetchone()[0])
print()
print('--- value_tier all ---')
for r in con.execute("select value_tier, count(*) from articles where length(clean_content)>=400 and duplicate_of is null group by 1 order by 2 desc"):
    print(dict(r))
print()
print('--- primary_domain ---')
for r in con.execute("select primary_domain, count(*) c " + BASE + " group by 1 order by c desc"):
    print(dict(r))
print()
print('--- content_kind ---')
for r in con.execute("select content_kind, count(*) c " + BASE + " group by 1 order by c desc"):
    print(dict(r))
print()
print('--- original_language ---')
for r in con.execute("select original_language, count(*) c " + BASE + " group by 1 order by c desc"):
    print(dict(r))
print()
print('--- year ---')
for r in con.execute("select substr(published_at,1,4) y, count(*) c " + BASE + " group by 1 order by 1"):
    print(dict(r))
print()
print('--- publisher top 40 by count ---')
for r in con.execute("select p.name, a.pub_id, count(*) c " + BASE.replace('from articles','from articles a left join publisher p on p.pub_id=a.pub_id') + " group by a.pub_id order by c desc limit 40"):
    print(dict(r))
