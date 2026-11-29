# -*- coding: utf-8 -*-
"""Task 2: field completeness / placeholder statistics."""
import json, collections, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json(); n = len(jd)
jcols = list(jd[0].keys())

print('=== placeholder / null census per field ===')
rows = []
ph_tot = collections.Counter()
per_field_examples = {}
for f in jcols:
    c = collections.Counter()
    ex = collections.defaultdict(list)
    for r in jd:
        k = is_placeholder(r.get(f))
        if k:
            c[k] += 1
            if len(ex[k]) < 4: ex[k].append(r['source_id'])
    miss = sum(c.values())
    rows.append((f, miss, dict(c)))
    per_field_examples[f] = dict(ex)
    for k, v in c.items(): ph_tot[k] += v
print(f"{'field':36s} {'missing':>7s}  breakdown")
for f, m, c in sorted(rows, key=lambda x: -x[1]):
    print(f'{f:36s} {m:7d}  {c}')

print('\n=== semantic REQUIRED fields ===')
REQ = ['source_id','publisher_id','organization_id','source_group_id','name','publication_url',
       'collection_methods','collection_endpoints']
for f in REQ:
    bad = []
    for r in jd:
        v = r.get(f)
        k = is_placeholder(v)
        if k: bad.append((r['source_id'], k))
        elif f == 'publication_url' and not str(v).startswith(('http://','https://')):
            bad.append((r['source_id'], 'not_http'))
        elif f == 'collection_methods' and isinstance(v, list):
            unk = [m for m in v if m not in KNOWN_METHODS]
            if unk: bad.append((r['source_id'], 'unknown_method:' + ','.join(unk)))
        elif f == 'collection_endpoints' and isinstance(v, list):
            badu = [u for u in v if not str(u).startswith(('http://','https://'))]
            if badu: bad.append((r['source_id'], 'bad_endpoint:' + ','.join(map(str,badu))[:80]))
    print(f'{f:26s} violations={len(bad)}  {bad[:6]}')

print('\n=== whole-record emptiness ===')
zero = [r['source_id'] for r in jd if all(is_placeholder(r.get(f)) or f in ('parent_source_id',) for f in jcols)]
print('fully-empty rows:', zero)

print('\n=== constant fields (1 distinct) ===')
for f in jcols:
    vals = {json.dumps(r.get(f), ensure_ascii=False, sort_keys=True) for r in jd}
    if len(vals) == 1:
        print(f'{f}: constant = {list(vals)[0][:200]}')

print('\n=== near-constant (<=3 distinct) ===')
for f in jcols:
    vals = collections.Counter(json.dumps(r.get(f), ensure_ascii=False, sort_keys=True) for r in jd)
    if 1 < len(vals) <= 3:
        print(f, dict(vals))

print('\n=== parent_source_id ===')
print(collections.Counter(json.dumps(r.get('parent_source_id')) for r in jd))

print('\n=== rate_limit (only 7 non-null) ===')
for r in jd:
    if r.get('rate_limit'): print('  ', r['source_id'], '|', r['rate_limit'])

json.dump({'required':{f:[('x')] for f in REQ}}, open('x.json','w'))
