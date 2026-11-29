# -*- coding: utf-8 -*-
"""Task 7: duplicates & mirrors (static features only). Also group semantics."""
import json, collections, os, re, sys, itertools
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *
jd = load_json(); jm = {r['source_id']: r for r in jd}

def norm_url(u):
    s = urlsplit(str(u).strip())
    h = (s.hostname or '').lower()
    if h.startswith('www.'): h = h[4:]
    p = re.sub(r'/+', '/', s.path or '/')
    p = p.rstrip('/')
    p = re.sub(r'\.(html?|aspx?|php)$', '', p)
    q = s.query
    return h + p + (('?'+q) if q else '')

print('=== D1: identical normalized publication_url ===')
g = collections.defaultdict(list)
for r in jd: g[norm_url(r['publication_url'])].append(r['source_id'])
d1 = {k: v for k, v in g.items() if len(v) > 1}
print('groups:', len(d1))
for k, v in d1.items(): print('   ', k, v)

print('\n=== D2: shared normalized collection_endpoint (>=2 records) ===')
g2 = collections.defaultdict(set)
for r in jd:
    for e in (r['collection_endpoints'] or []): g2[norm_url(e)].add(r['source_id'])
d2 = {k: sorted(v) for k, v in g2.items() if len(v) > 1}
print('groups:', len(d2))
for k, v in sorted(d2.items()): print('   ', k, v)

print('\n=== D3: same host (normalized) with >=2 publication_url records ===')
g3 = collections.defaultdict(list)
for r in jd: g3[urlsplit(r['publication_url']).hostname and norm_url(r['publication_url']).split('/')[0]].append(r['source_id'])
d3 = {k: v for k, v in g3.items() if len(v) > 1}
print('hosts with multiple records:', len(d3), '| records involved:', sum(len(v) for v in d3.values()))
for k, v in sorted(d3.items(), key=lambda x: -len(x[1])): print('   ', k, len(v), v)

print('\n=== D4: same publisher_id with multiple records ===')
g4 = collections.defaultdict(list)
for r in jd: g4[r['publisher_id']].append(r['source_id'])
d4 = {k: v for k, v in g4.items() if len(v) > 1}
print('publishers with multiple records:', len(d4), '| extra records beyond one per publisher:', sum(len(v)-1 for v in d4.values()))
for k, v in sorted(d4.items(), key=lambda x: -len(x[1])): print('   ', k, len(v), v)

print('\n=== D5: high name similarity (difflib on name+original_name) ===')
import difflib
names = [(r['source_id'], r['name'], r['original_name']) for r in jd]
pairs = []
for (a, na, oa), (b, nb, ob) in itertools.combinations(names, 2):
    ra = difflib.SequenceMatcher(None, na.lower(), nb.lower()).ratio()
    rb = difflib.SequenceMatcher(None, oa.lower(), ob.lower()).ratio()
    if max(ra, rb) >= 0.88:
        pairs.append((round(max(ra, rb), 3), a, na, b, nb))
pairs.sort(reverse=True)
print('near-duplicate name pairs (>=0.88):', len(pairs))
for p in pairs[:30]: print('   ', p)

print('\n=== D6: same source_group_id with different publishers (group semantics test) ===')
g6 = collections.defaultdict(list)
for r in jd: g6[r['source_group_id']].append(r)
d6 = {k: v for k, v in g6.items() if len(v) > 1}
print('source_group_id with >1 record:', len(d6))
for k, v in d6.items():
    pubs = {x['publisher_id'] for x in v}
    orgs = {x['organization_id'] for x in v}
    hosts = {norm_url(x['publication_url']).split('/')[0] for x in v}
    langs = set(tuple(x['languages']) for x in v)
    print(f'   {k}: n={len(v)} publishers={len(pubs)} orgs={len(orgs)} hosts={len(hosts)} ids={[x["source_id"] for x in v]}')
    if len(pubs) > 1 or len(hosts) > 1:
        print('      DETAIL publishers:', sorted(pubs), 'hosts:', sorted(hosts))

print('\n=== D7: cross-language named duplicates (same org, similar content_types) ===')
# same organization + overlapping content_types + different country/language
for a, b in itertools.combinations(jd, 2):
    if a['organization_id'] == b['organization_id'] and a['source_type'] == b['source_type']:
        ov = set(a['content_types']) & set(b['content_types'])
        if len(ov) >= 3 and set(a['languages']) != set(b['languages']) and a['publisher_id'] != b['publisher_id']:
            print('   ', a['source_id'], '<->', b['source_id'], '| shared ct:', sorted(ov)[:5])

json.dump({'D1_pub_url_dup': d1, 'D2_endpoint_dup': d2, 'D3_host_multi': {k: v for k, v in d3.items()},
           'D4_publisher_multi': d4, 'D5_name_pairs': pairs,
           'D6_group_multi': {k: [x['source_id'] for x in v] for k, v in d6.items()}},
          open('out_task7_dups.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nwrote out_task7_dups.json')
