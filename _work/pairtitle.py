import sqlite3, os, re, itertools
from collections import defaultdict
from datetime import datetime
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
con.row_factory = sqlite3.Row
q = """select a.article_id,a.pub_id,p.name pn,a.original_title,a.published_at,a.original_language,a.clean_content
from articles a left join publisher p on p.pub_id=a.pub_id
where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')"""
rows=[dict(r) for r in con.execute(q)]
STOP=set('the a an of and for to in on with at by from is are as its it this that new how what why we our you your not but or be has have will can 2026 2025 v1 v2 vs'.split())
def toks(t):
    return set(w for w in re.findall(r'[a-z0-9][a-z0-9\.\-\+]{2,}', (t or '').lower()) if w not in STOP)
def dt(s):
    try: return datetime.strptime(s[:19], '%Y-%m-%d %H:%M:%S')
    except Exception: return None
bypub=defaultdict(list)
for r in rows: bypub[r['pub_id']].append(r)
out=[]
for pid, arts in bypub.items():
    for a,b in itertools.combinations(arts,2):
        ta,tb=toks(a['original_title']),toks(b['original_title'])
        if not ta or not tb: continue
        o=len(ta&tb)/len(ta|tb)
        if o<0.34: continue
        da,db_=dt(a['published_at'] or ''),dt(b['published_at'] or '')
        dd=abs((da-db_).days) if (da and db_) else 999
        if dd>30: continue
        out.append((dd,o,a,b))
out.sort(key=lambda x:(x[0],-x[1]))
print('same-pub title-overlap pairs:',len(out))
for dd,o,a,b in out:
    print('%3dd %.2f | %s %s | %s %s' % (dd,o,a['article_id'],(a['published_at'] or '?')[:10],b['article_id'],(b['published_at'] or '?')[:10]))
    print('      ', (a['original_title'] or '')[:80])
    print('      ', (b['original_title'] or '')[:80])
