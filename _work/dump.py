import sqlite3, os
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.title_zh,a.published_at,a.primary_domain pd,a.content_kind ck,a.original_language lang,length(a.clean_content) cl
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')
order by p.name, a.published_at"""
rows = [dict(r) for r in con.execute(q)]
lines = []
cur = None
for r in rows:
    if r['pn'] != cur:
        cur = r['pn']
        lines.append('\n### %s (%s)' % (cur, r['pub_id']))
    lines.append('%5d %s %s|%s|%s|%s %s' % (r['article_id'], (r['published_at'] or '?')[:10], r['lang'], (r['pd'] or '')[:6], r['ck'], r['cl'], (r['original_title'] or '')[:110]))
open('_work/by_pub.txt','w',encoding='utf-8').write('\n'.join(lines))
print(len(lines))
