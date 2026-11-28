import sqlite3, os, sys, re
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
ids = [int(x) for x in sys.argv[1].split(',')]
n = int(sys.argv[2]) if len(sys.argv) > 2 else 700
for i in ids:
    r = con.execute("select a.article_id,p.name pn,a.original_title,a.title_zh,a.published_at,a.original_language,a.original_url,a.clean_content from articles a left join publisher p on p.pub_id=a.pub_id where a.article_id=?", (i,)).fetchone()
    if not r:
        print(i, 'MISSING'); continue
    print('='*100)
    print('#%s | %s | %s | %s | %s' % (r['article_id'], r['pn'], r['original_language'], r['published_at'], r['original_url']))
    print('T:', r['original_title'])
    if r['title_zh']: print('Z:', r['title_zh'])
    body = re.sub(r'\s+', ' ', r['clean_content'] or '')
    print('B:', body[:n])
