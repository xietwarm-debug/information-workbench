# -*- coding: utf-8 -*-
import json, collections, csv, io, os
BASE = r'E:\Work\search\information-workbench\research\v0.6.1\gemini_raw'
d = json.load(open(os.path.join(BASE,'02_SOURCE_REGISTRY.json'), encoding='utf-8'))
keys = list(d[0].keys())
print('n_records', len(d), 'n_fields', len(keys))
# field presence uniformity
kcount = collections.Counter()
for r in d:
    for k in r: kcount[k]+=1
print('--- fields not present in all records ---')
for k in keys:
    if kcount[k]!=len(d): print(k, kcount[k])
for k in kcount:
    if k not in keys: print('EXTRA', k, kcount[k])

print('\n--- per-field type sets & distinct ---')
for k in keys:
    types = collections.Counter(type(r.get(k)).__name__ for r in d)
    vals = [r.get(k) for r in d]
    try:
        dist = collections.Counter(vals)
        nd = len(dist)
    except TypeError:
        dist=None; nd='unhashable'
    print(f'{k:36s} types={dict(types)} ndistinct={nd}')

print('\n--- categorical distributions ---')
def show(k, topn=60):
    c = collections.Counter(json.dumps(r.get(k), ensure_ascii=False) for r in d)
    print(f'### {k} ({len(c)} distinct)')
    for v,n in c.most_common(topn):
        print('   ', n, v[:150])
for k in ['country','region','domain','source_type','authentication','access_cost','license','quality_tier','verification_status','publication_schedule','fulltext_available','historical_data_available','default_enabled','recommended_poll_interval_minutes','quality_score','verification_date']:
    show(k)
print('\n--- list-valued: flatten ---')
for k in ['collection_methods','content_types','languages','subdomains','known_biases','limitations','independent_crosscheck_sources']:
    c=collections.Counter()
    for r in d:
        v=r.get(k)
        if isinstance(v,list):
            for x in v: c[x]+=1
    print(f'### {k} ({len(c)} distinct)')
    for v,n in c.most_common(40): print('   ',n,str(v)[:90])
print('\n--- score_breakdown keys ---')
sk=collections.Counter()
for r in d:
    sb=r.get('score_breakdown')
    if isinstance(sb,dict):
        for kk in sb: sk[kk]+=1
print(dict(sk))
print(json.dumps(d[0]['score_breakdown'],ensure_ascii=False))
