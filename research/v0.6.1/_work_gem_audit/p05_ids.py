# -*- coding: utf-8 -*-
"""Task 3: ID system analysis."""
import json, collections, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json()
def dump(name, obj):
    json.dump(obj, open(name,'w',encoding='utf-8'), ensure_ascii=False, indent=1)

print('=== source_id format ===')
pat = re.compile(r'^src_([a-z]{2})_([a-z0-9]+(?:-[a-z0-9]+)*)_(.+)$')
bad = []
for r in jd:
    s = r['source_id']
    m = pat.match(s)
    prob = []
    if not m: prob.append('no_match')
    else:
        cc = m.group(1)
        if cc.upper() != r['country']:
            prob.append(f"country_token={cc.upper()} vs country={r['country']}")
        if len(m.group(3)) < 3: prob.append('slug_too_short')
    if not re.fullmatch(r'[a-z0-9_\-]+', s): prob.append('illegal_char')
    if len(s) > 64: prob.append(f'len={len(s)}')
    if s != s.lower(): prob.append('uppercase')
    if '__' in s: prob.append('double_underscore')
    if prob: bad.append((s, prob))
print('nonconforming source_id:', len(bad))
for b in bad: print('   ', b[0], b[1])
lens = sorted(len(r['source_id']) for r in jd)
print('len min/median/max:', lens[0], lens[len(lens)//2], lens[-1])
print('longest:', max((r['source_id'] for r in jd), key=len))

print('\n=== publisher_id / organization_id / source_group_id ===')
for f in ['publisher_id','organization_id','source_group_id']:
    vals = [r[f] for r in jd]
    print(f, 'records', len(vals), 'distinct', len(set(vals)))
    # prefix convention
    pre = collections.Counter(v.split('_')[0] for v in set(vals))
    print('   prefixes', dict(pre))
    print('   sample', sorted(set(vals))[:4])

print('\n=== publisher_id -> publisher_name mapping (1:1?) ===')
p2n = collections.defaultdict(set); n2p = collections.defaultdict(set)
for r in jd:
    p2n[r['publisher_id']].add(r['publisher_name']); n2p[r['publisher_name']].add(r['publisher_id'])
multi_n = {k: sorted(v) for k, v in p2n.items() if len(v) > 1}
multi_p = {k: sorted(v) for k, v in n2p.items() if len(v) > 1}
print('publisher_id with >1 publisher_name:', len(multi_n))
for k, v in list(multi_n.items())[:20]: print('   ', k, v)
print('publisher_name with >1 publisher_id (same name, diff ids):', len(multi_p))
for k, v in list(multi_p.items())[:20]: print('   ', k, v)

print('\n=== publisher_id <-> organization_id many-to-many ===')
p2o = collections.defaultdict(set); o2p = collections.defaultdict(set)
for r in jd:
    p2o[r['publisher_id']].add(r['organization_id']); o2p[r['organization_id']].add(r['publisher_id'])
p_multi_o = {k: sorted(v) for k, v in p2o.items() if len(v) > 1}
o_multi_p = {k: sorted(v) for k, v in o2p.items() if len(v) > 1}
print('publisher_id -> multiple organization_id :', len(p_multi_o))
for k, v in sorted(p_multi_o.items()): print('   ', k, '->', v)
print('organization_id -> multiple publisher_id :', len(o_multi_p))
for k, v in sorted(o_multi_p.items()): print('   ', k, '->', v)

print('\n=== org id naming: org_<slug> vs country prefix ===')
badorg = [(r['organization_id'], r['country']) for r in jd if not re.match(r'^org_[a-z0-9_\-]+$', r['organization_id'])]
print('bad org ids:', badorg[:10])
print('org ids count', len(set(r['organization_id'] for r in jd)))

dump('out_task3_ids.json', {
 'source_id_nonconforming': bad,
 'publisher_ids': sorted(set(r['publisher_id'] for r in jd)),
 'organization_ids': sorted(set(r['organization_id'] for r in jd)),
 'source_group_ids': sorted(set(r['source_group_id'] for r in jd)),
 'publisher_to_names': {k: sorted(v) for k, v in p2n.items()},
 'publisher_multi_org': p_multi_o,
 'org_multi_publisher': o_multi_p,
})
print('\nwrote out_task3_ids.json')
