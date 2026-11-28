import sqlite3, os, re, itertools, json
from collections import defaultdict
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.title_zh,a.published_at,a.primary_domain,a.content_kind,a.original_language,a.clean_content,a.original_url
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')"""
rows = [dict(r) for r in con.execute(q)]
print('n=', len(rows))

def norm(s):
    s = (s or '').lower()
    s = re.sub(r'[^0-9a-z\u4e00-\u9fff]+', ' ', s)
    return s

def toks(s, n=4):
    s = norm(s)
    return set(s[i:i+n] for i in range(max(0, len(s)-n+1)))

for r in rows:
    r['sh'] = toks(r['clean_content'][:4000])
    r['tt'] = set(norm(r['original_title']).split())

# inverted index on shingles, minhash-free: bucket by a few shingles
buckets = defaultdict(list)
for i, r in enumerate(rows):
    sh = r['sh']
    if not sh: continue
    for key in list(itertools.islice(sorted(sh), 12)):
        buckets[key].append(i)

pairs = set()
for key, idxs in buckets.items():
    if len(idxs) < 2 or len(idxs) > 60: continue
    for i, j in itertools.combinations(sorted(idxs), 2):
        pairs.add((i, j))
print('cand pairs', len(pairs))

out = []
for i, j in pairs:
    a, b = rows[i], rows[j]
    inter = len(a['sh'] & b['sh'])
    if inter == 0: continue
    jac = inter / len(a['sh'] | b['sh'])
    tj = (len(a['tt'] & b['tt']) / len(a['tt'] | b['tt'])) if (a['tt'] | b['tt']) else 0
    out.append((jac, tj, a, b))
out.sort(key=lambda x: -x[0])
print('pairs with jac>0:', len(out))
with open('_work/pairs.tsv','w',encoding='utf-8') as f:
    for jac, tj, a, b in out[:800]:
        f.write('%.3f\t%.3f\t%s\t%s\t%s\t%s\t%s\t%s\t%s\n' % (
            jac, tj, a['article_id'], b['article_id'], a['pub_id'], b['pub_id'],
            (a['published_at'] or '')[:10], (b['published_at'] or '')[:10],
            (a['original_title'] or '')[:70].replace('\t',' ') + ' || ' + (b['original_title'] or '')[:70].replace('\t',' ')))
print('wrote _work/pairs.tsv')
