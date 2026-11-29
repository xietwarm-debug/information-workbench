# -*- coding: utf-8 -*-
"""Final metrics for the report."""
import json, collections, os, re, sys
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *
jd = load_json(); jm={r['source_id']:r for r in jd}

def host(u):
    try: return (urlsplit(str(u)).hostname or '').lower()
    except: return ''
def root(h):
    p = h.split('.')
    return '.'.join(p[-2:]) if len(p) >= 2 else h

print('=== evidence URL == publication_url exactly (self-referential verification) ===')
n = 0; ex=[]
for r in jd:
    ev = set(r.get('verification_evidence_urls') or [])
    if ev and ev == {r['publication_url']}: n += 1; ex.append(r['source_id'])
print('count:', n); print(ex[:15])
print('\nevidence host != publication host:')
m = [r['source_id'] for r in jd if r.get('verification_evidence_urls') and
     any(root(host(u)) != root(host(r['publication_url'])) for u in r['verification_evidence_urls'])]
print('count:', len(m), m[:15])

print('\n=== endpoint host vs publication host ===')
x = collections.Counter(); ex2 = collections.defaultdict(list)
for r in jd:
    ph = root(host(r['publication_url']))
    for e in (r['collection_endpoints'] or []):
        eh = root(host(e))
        if eh != ph:
            x[(ph, eh)] += 1; ex2[(ph,eh)].append(r['source_id'])
print('distinct cross-host endpoint pairs:', len(x))
for (a,b),c in x.most_common(20): print(f'   {c:3d} {a} -> {b}   {ex2[(a,b)][:3]}')

print('\n=== official_website host vs publication_url host (different) ===')
d = [(r['source_id'], host(r['official_website']), host(r['publication_url'])) for r in jd
     if root(host(r['official_website'])) != root(host(r['publication_url']))]
print('count:', len(d))
for x2 in d[:20]: print('   ', x2)

print('\n=== per-component scoring behaviour (discrimination) ===')
sb = jd[0]['score_breakdown']
for k in sb:
    vals = [r['score_breakdown'][k] for r in jd]
    mx = max(vals)
    print(f'   {k:28s} min={min(vals):3d} max={mx:3d} distinct={len(set(vals)):3d} modal={collections.Counter(vals).most_common(1)[0]}')
    # how many at max
    print(f'      at max: {sum(1 for v in vals if v==mx)} / 251')
tot = [r['quality_score'] for r in jd]
print('quality_score: distinct', len(set(tot)), 'span', min(tot), '-', max(tot))
print('share >=90:', f'{sum(1 for v in tot if v>=90)/251:.1%}', 'share >=80:', f'{sum(1 for v in tot if v>=80)/251:.1%}')

print('\n=== tier rule check ===')
def tier_of(s):
    if s >= 90: return 'S'
    if s >= 80: return 'A'
    if s >= 70: return 'B'
    return 'C'
mism = [(r['source_id'], r['quality_score'], r['quality_tier'], tier_of(r['quality_score'])) for r in jd if r['quality_tier'] != tier_of(r['quality_score'])]
print('records whose tier != score-threshold rule:', len(mism))
for x3 in mism: print('   ', x3)

print('\n=== S-tier composition ===')
S = [r for r in jd if r['quality_tier']=='S']
print('S count', len(S))
print('  by verification:', dict(collections.Counter(r['verification_status'] for r in S)))
print('  by source_type:', dict(collections.Counter(r['source_type'] for r in S)))
print('  S where evidence only homepage/pub:', sum(1 for r in S if (r.get('verification_evidence_urls') and all(host(u)==host(r['publication_url']) for u in r['verification_evidence_urls']))))
print('  S with publication_url == official_website:', sum(1 for r in S if r['publication_url']==r['official_website']))
print('  S sample:', [r['source_id'] for r in S][:8])

print('\n=== A/B/C with first-party gov publishers (counter-example test) ===')
gov = [r for r in jd if r['publisher_id'].startswith(('pub_us_gov','pub_cn_','pub_eu','pub_global_who','pub_global_un'))]
print('gov-prefixed publishers:', len(gov), 'mean score', round(sum(r['quality_score'] for r in gov)/len(gov),2))
corp = [r for r in jd if r['publisher_id'].startswith(('pub_us_openai','pub_us_anthropic','pub_us_google','pub_cn_deepseek','pub_cn_alibaba','pub_us_xai','pub_cn_baidu'))]
print('big-tech publishers:', len(corp), 'mean score', round(sum(r['quality_score'] for r in corp)/len(corp),2))
print('   corp S share:', f"{sum(1 for r in corp if r['quality_tier']=='S')/len(corp):.1%}", ' gov S share:', f"{sum(1 for r in gov if r['quality_tier']=='S')/len(gov):.1%}")

print('\n=== licence enum freeze test ===')
norm = collections.Counter()
for r in jd:
    l = r['license']
    norm[l.split('(')[0].split('/')[0].strip()] += 1
print('distinct raw:', len({r['license'] for r in jd}), '| distinct after naive split:', len(norm))
print('records with "/" in license (multi-licence):', sum(1 for r in jd if '/' in r['license']))

print('\n=== http:// inventory ===')
for r in jd:
    for f in ['official_website','publication_url','api_documentation_url']:
        if str(r.get(f) or '').startswith('http://'): print('   ', r['source_id'], f, r[f])
    for e in (r['collection_endpoints'] or []):
        if str(e).startswith('http://'): print('   ', r['source_id'], 'endpoint', e)

print('\n=== content_type vocab size / tail ===')
ct = collections.Counter(c for r in jd for c in r['content_types'])
print('distinct content_types:', len(ct), '| singletons:', sum(1 for v in ct.values() if v==1))
print('methods per record:', collections.Counter(len(r['collection_methods']) for r in jd))
print('endpoints per record:', collections.Counter(len(r['collection_endpoints']) for r in jd))
print('max endpoints:', max(len(r['collection_endpoints']) for r in jd))
big = max(jd, key=lambda r: len(r['collection_endpoints']))
print('  ', big['source_id'], big['collection_endpoints'])
