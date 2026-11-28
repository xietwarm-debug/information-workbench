import sqlite3, os, json, re, itertools, sys
from collections import defaultdict, Counter
sys.path.insert(0,'_work')
from labels_def import GROUPS, HN, GROUP_IDS, HN_IDS, rows
sel = json.load(open('_work/selected_ids.json'))
sel = [i for i in sel if i != 139]  # drop 1953 anachronism
def norm(s):
    s=(s or '').lower(); return re.sub(r'[^0-9a-z\u4e00-\u9fff]+',' ',s)
def sh(s,n=5):
    s=norm(s); return set(s[i:i+n] for i in range(max(0,len(s)-n+1)))
labelled_pairs=set()
for g in GROUPS.values():
    for a,b in itertools.combinations(sorted(g['ids']),2): labelled_pairs.add((a,b))
for p,_ in HN:
    for a,b in itertools.combinations(sorted(p),2): labelled_pairs.add((a,b))
S=set(sel)
def tj(t1,t2):
    a=set(re.findall(r'[a-z0-9][a-z0-9\.\-\+]{2,}',(t1 or '').lower()))
    b=set(re.findall(r'[a-z0-9][a-z0-9\.\-\+]{2,}',(t2 or '').lower()))
    return len(a&b)/len(a|b) if a|b else 0
out=[]
for a,b in itertools.combinations(sorted(S),2):
    ra,rb=rows[a],rows[b]
    j=0
    sa,sb=sh(ra['clean_content'][:2500]),sh(rb['clean_content'][:2500])
    if sa and sb:
        i_=len(sa&sb)
        j=i_/len(sa|sb) if i_ else 0
    t=tj(ra['original_title'],rb['original_title'])
    if j>=0.12 or t>=0.45:
        out.append((j,t,a,b,(a,b) in labelled_pairs))
out.sort(key=lambda x:(-x[0],-x[1]))
print('suspicious pairs in eval set:',len(out),'unlabelled:',sum(1 for x in out if not x[4]))
for j,t,a,b,lab in out:
    if lab: continue
    print('%.2f/%.2f | %s %s %s | %s %s %s' % (j,t,a,rows[a]['pn'][:18],(rows[a]['published_at'] or '?')[:10],b,rows[b]['pn'][:18],(rows[b]['published_at'] or '?')[:10]))
    print('    A:',(rows[a]['original_title'] or '')[:85])
    print('    B:',(rows[b]['original_title'] or '')[:85])
json.dump(sel, open('_work/selected_ids.json','w'), indent=0)
print('sel count', len(sel))
