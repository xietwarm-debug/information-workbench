import sqlite3, os, json
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
BASE = """from articles where length(clean_content)>=400 and duplicate_of is null
  and value_tier in ('S','A','B','C')"""
rows = con.execute("select a.article_id, a.pub_id, p.name pname, a.original_title, a.title_zh, a.published_at, a.primary_domain, a.content_kind, a.original_language, length(a.clean_content) cl " + BASE.replace('from articles','from articles a left join publisher p on p.pub_id=a.pub_id') + " and a.pub_id=? order by a.published_at", (os.environ.get('PUB','P4367ac77fb'),)).fetchall()
for r in rows:
    print(r['article_id'], '|', r['published_at'], '|', r['primary_domain'], '|', r['content_kind'], '|', r['cl'])
    print('   T:', (r['original_title'] or '')[:160])
    print('   Z:', (r['title_zh'] or '')[:120])
