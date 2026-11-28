import sqlite3, os
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
BASE = """from articles where length(clean_content)>=400 and duplicate_of is null and value_tier in ('S','A','B','C')"""
print('--- non-en articles ---')
for r in con.execute("select a.article_id,a.pub_id,p.name pn,a.original_language,a.published_at,a.primary_domain,a.content_kind,a.original_title " + BASE.replace('from articles','from articles a left join publisher p on p.pub_id=a.pub_id') + " and a.original_language<>'en' order by a.original_language, a.published_at"):
    print(r['article_id'], r['original_language'], r['published_at'][:10], r['pub_id'], r['pn'], '|', (r['original_title'] or '')[:90])
print()
print('--- 2024/2025/older ---')
for r in con.execute("select a.article_id,a.pub_id,p.name pn,a.original_language,a.published_at,a.primary_domain,a.original_title " + BASE.replace('from articles','from articles a left join publisher p on p.pub_id=a.pub_id') + " and a.published_at < '2026' order by a.published_at"):
    print(r['article_id'], r['published_at'][:10], r['original_language'], r['pub_id'], r['pn'], '|', (r['original_title'] or '')[:90])
print()
print('--- month histogram 2026 ---')
for r in con.execute("select substr(a.published_at,1,7) m, count(*) c " + BASE.replace('from articles','from articles a') + " group by 1 order by 1"):
    print(dict(r))
