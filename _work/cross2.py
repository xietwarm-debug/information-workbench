import sqlite3, os, re, itertools
from collections import defaultdict
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.published_at,a.original_language,a.clean_content
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')"""
rows = [dict(r) for r in con.execute(q)]
def norm(s):
    s=(s or '').lower()
    return re.sub(r'[^0-9a-z\u4e00-\u9fff]+',' ',s)
def sh(s,n=5):
    s=norm(s); return set(s[i:i+n] for i in range(max(0,len(s)-n+1)))
for r in rows: r['sh']=sh(r['clean_content'][:3000])
idx=defaultdict(list)
for i,r in enumerate(rows):
    for k in list(itertools.islice(sorted(r['sh']),8)): idx[k].append(i)
cands=set()
for k,v in idx.items():
    if 2<=len(v)<=60:
        for i,j in itertools.combinations(sorted(v),2): cands.add((i,j))
res=[]
for i,j in cands:
    a,b=rows[i],rows[j]
    if a['pub_id']==b['pub_id']: continue
    inter=len(a['sh']&b['sh'])
    if not inter: continue
    jac=inter/len(a['sh']|b['sh'])
    if jac>=0.06:
        res.append((jac,a,b))
res.sort(key=lambda x:-x[0])
print('cross-publisher content-similar pairs (jac>=0.06):',len(res))
for jac,a,b in res[:45]:
    print('%.3f | %s %s %s | %s %s %s' % (jac,a['article_id'],a['pn'][:22],(a['published_at'] or '')[:10],b['article_id'],b['pn'][:22],(b['published_at'] or '')[:10]))
    print('   A:',(a['original_title'] or '')[:95])
    print('   B:',(b['original_title'] or '')[:95])
