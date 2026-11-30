import sqlite3, json
p = 'E:/Work/search/iw-v062/data/runtime/v062_i2_dom.db'
c = sqlite3.connect('file:%s?mode=ro' % p, uri=True)
out = {}
out['alembic'] = [r[0] for r in c.execute('select version_num from alembic_version')]
out['hostlike_domains'] = c.execute(
    "select primary_domain, count(*) from articles where primary_domain like '%.com' "
    "or primary_domain like '%.org' or primary_domain like '%.uk' "
    "or primary_domain like 'www.%' or primary_domain like '%.io' "
    "or primary_domain like '%.gov' or primary_domain like '%.eu' "
    "group by primary_domain").fetchall()
cols = [r[1] for r in c.execute('PRAGMA table_info(articles)')]
out['has_content_grade'] = 'content_grade' in cols
if 'content_grade' in cols:
    out['content_grade'] = c.execute(
        'select content_grade, count(*) from articles group by content_grade order by 2 desc').fetchall()
out['new_tables'] = [r[0] for r in c.execute(
    "select name from sqlite_master where type='table' and "
    "(name like '%queue%' or name like '%migration%' or name like '%version%')")]
out['distinct_domains'] = [r[0] for r in c.execute(
    'select distinct primary_domain from articles order by 1')]
print(json.dumps(out, ensure_ascii=False, indent=1, default=str))
