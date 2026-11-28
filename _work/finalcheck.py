# -*- coding: utf-8 -*-
import sqlite3, os, json, re, itertools, sys
from collections import Counter
sys.path.insert(0,'_work')
from labels_final import GROUPS, HN
db = os.path.join('data','runtime','workbench.db')
con = sqlite3.connect('file:' + db + '?mode=ro', uri=True); con.row_factory=sqlite3.Row
rows = {r['article_id']: dict(r) for r in con.execute(
  "select a.article_id,a.pub_id,p.name pn,a.original_title,a.published_at,a.clean_content from articles a left join publisher p on p.pub_id=a.pub_id where length(a.clean_content)>=400 and a.duplicate_of is null and a.value_tier in ('S','A','B','C')")}
S = set(r['article_id'] for r in json.load(open('evidence/v0.3/eval_set.json')))
lab = set()
for g in GROUPS:
    for a,b in itertools.combinations(sorted(g['ids']),2): lab.add((a,b))
for h in HN:
    for a,b in itertools.combinations(sorted(h['ids']),2): lab.add((a,b))
def norm(s):
    s=(s or '').lower(); return re.sub(r'[^0-9a-z\u4e00-\u9fff]+',' ',s)
def sh(s,n=5):
    s=norm(s); return set(s[i:i+n] for i in range(max(0,len(s)-n+1)))
unl=[]
for a,b in itertools.combinations(sorted(S),2):
    ra,rb=rows[a],rows[b]
    sa,sb=sh(ra['clean_content'][:2500]),sh(rb['clean_content'][:2500])
    j = len(sa&sb)/len(sa|sb) if sa and sb and (sa&sb) else 0
    ta=set(re.findall(r'[a-z0-9][a-z0-9\.\-\+]{2,}',(ra['original_title'] or '').lower()))
    tb=set(re.findall(r'[a-z0-9][a-z0-9\.\-\+]{2,}',(rb['original_title'] or '').lower()))
    t = len(ta&tb)/len(ta|tb) if (ta|tb) else 0
    if (j>=0.15 or t>=0.5) and (a,b) not in lab: unl.append((j,t,a,b))
unl.sort(key=lambda x:(-x[0],-x[1]))
print('eval set size',len(S),'| labelled pairs',len(lab),'| unlabelled suspicious',len(unl))
for j,t,a,b in unl[:40]:
    print('%.2f/%.2f %s %s (%s,%s) | %s %s (%s,%s)' % (j,t,a,rows[a]['pn'][:16],(rows[a]['published_at'] or '?')[:10],rows[a]['original_title'][:34],b,rows[b]['pn'][:16],(rows[b]['published_at'] or '?')[:10],rows[b]['original_title'][:34]))
