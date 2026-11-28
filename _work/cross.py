import sqlite3, os, re, itertools
from collections import defaultdict
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.title_zh,a.published_at,a.primary_domain,a.content_kind,a.original_language,a.clean_content,a.original_url
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')"""
rows = [dict(r) for r in con.execute(q)]
def norm(s):
    s = (s or '').lower()
    return re.sub(r'[^0-9a-z\u4e00-\u9fff]+', ' ', s)
for r in rows:
    r['tt'] = set(w for w in norm(r['original_title']).split() if len(w) > 2)

# cross-publisher title-similarity
idx = defaultdict(list)
for i, r in enumerate(rows):
    for w in r['tt']:
        idx[w].append(i)
cand = set()
for w, ids in idx.items():
    if 2 <= len(ids) <= 80:
        for i, j in itertools.combinations(sorted(ids), 2):
            cand.add((i, j))
res = []
for i, j in cand:
    a, b = rows[i], rows[j]
    if a['pub_id'] == b['pub_id']: continue
    tj = len(a['tt'] & b['tt']) / len(a['tt'] | b['tt'])
    if tj >= 0.45:
        res.append((tj, a, b))
res.sort(key=lambda x: -x[0])
print('cross-pub title-similar pairs:', len(res))
for tj, a, b in res[:120]:
    print('%.2f | %s %s %s | %s %s %s' % (tj, a['article_id'], a['pub_id'], (a['published_at'] or '')[:10], b['article_id'], b['pub_id'], (b['published_at'] or '')[:10]))
    print('     A:', (a['original_title'] or '')[:100])
    print('     B:', (b['original_title'] or '')[:100])
