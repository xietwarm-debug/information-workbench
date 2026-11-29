# -*- coding: utf-8 -*-
"""Extra: country/id token mismatch, org concentration, evidence depth, claim verification."""
import json, collections, os, re, sys
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *
jd = load_json(); n=len(jd)

print('=== source_id country token vs country field ===')
cls = collections.Counter(); ex = collections.defaultdict(list)
for r in jd:
    parts = r['source_id'].split('_')
    tok = parts[1] if len(parts) > 1 else ''
    if tok == 'global':
        cls['pseudo_country_global'] += 1; ex['pseudo_country_global'].append((r['source_id'], r['country']))
    elif tok.upper() != r['country']:
        cls['token_ne_country'] += 1; ex['token_ne_country'].append((r['source_id'], tok, r['country']))
    elif len(parts) < 4:
        cls['missing_publisher_segment'] += 1; ex['missing_publisher_segment'].append((r['source_id'], r['country']))
print(dict(cls))
for k, v in ex.items():
    print(' ', k, len(v), v[:14])
# combined
badset = set()
for k, v in ex.items():
    for x in v: badset.add(x[0])
print('total nonconforming by any rule:', len(badset))

print('\n=== publisher/org concentration ===')
org = collections.Counter(r['organization_id'] for r in jd)
print('top orgs:', org.most_common(10))
umbrella = [o for o, c in org.items() if o.endswith('_gov') or o in ('org_eu','org_un','org_cn_miit')]
print('umbrella pseudo-orgs:', len(umbrella), [(o, org[o]) for o in umbrella])
cov = sum(org[o] for o in umbrella) / n
print(f'records under umbrella pseudo-orgs: {sum(org[o] for o in umbrella)} / {n} = {cov:.1%}')
pub = collections.Counter(r['publisher_id'] for r in jd)
print('publishers per org distribution:', collections.Counter(collections.Counter(r['organization_id'] for r in jd).values()))
# HHI over publishers
tot = sum(pub.values()); hhi = sum((c/tot)**2 for c in pub.values())
print(f'publisher HHI={hhi:.5f} effective_N={1/hhi:.1f}')
print('records-per-publisher mean:', round(tot/len(pub),2))

print('\n=== group semantics quantification ===')
g = collections.defaultdict(list)
for r in jd: g[r['source_group_id']].append(r)
multi = {k: v for k, v in g.items() if len(v) > 1}
npub_multi = {k: v for k, v in multi.items() if len({x['publisher_id'] for x in v}) > 1}
nhost_multi = {k: v for k, v in multi.items() if len({urlsplit(x['publication_url']).hostname for x in v}) > 1}
nlang = {k: v for k, v in multi.items() if len({tuple(sorted(x['languages'])) for x in v}) > 1}
nctry = {k: v for k, v in multi.items() if len({x['country'] for x in v}) > 1}
print('groups total:', len(g), '| multi-record groups:', len(multi))
print('multi-record groups with >1 publisher:', len(npub_multi))
print('multi-record groups with >1 host:', len(nhost_multi))
print('multi-record groups with >1 language set:', len(nlang))
print('multi-record groups spanning >1 country:', len(nctry))
print('pure same-publisher & same-host groups:', len([k for k,v in multi.items() if len({x["publisher_id"] for x in v})==1 and len({urlsplit(x["publication_url"]).hostname for x in v})==1]))
print('ex: grp_research_funding countries:', sorted({x['country'] for x in g['grp_research_funding']}),
      'langs:', sorted({l for x in g['grp_research_funding'] for l in x['languages']}))
print('ex: grp_clinical_trials countries:', sorted({x['country'] for x in g['grp_clinical_trials']}))
print('ex: grp_food_safety countries:', sorted({x['country'] for x in g['grp_food_safety']}))
print('ex: grp_open_museums hosts:', sorted({urlsplit(x["publication_url"]).hostname for x in g['grp_open_museums']}))

print('\n=== singleton groups ===')
print('groups with exactly 1 record:', len([k for k,v in g.items() if len(v)==1]))

print('\n=== verification evidence depth ===')
def is_home(u):
    s = urlsplit(str(u))
    return (s.path in ('', '/') or s.path.strip('/')=='') and not s.query
st = collections.Counter()
detail = collections.defaultdict(list)
for r in jd:
    ev = r.get('verification_evidence_urls') or []
    home_only = bool(ev) and all(is_home(u) or u == r['publication_url'] for u in ev)
    st[(r['verification_status'], 'home_or_pub_only' if home_only else 'multi/other')] += 1
    if home_only: detail[r['verification_status']].append(r['source_id'])
for k, v in sorted(st.items()): print('   ', k, v)
print('n evidence urls distribution:', collections.Counter(len(r.get('verification_evidence_urls') or []) for r in jd))
print('CHANNEL_VERIFIED but evidence only homepage/publication_url:',
      len(detail['CHANNEL_VERIFIED']), detail['CHANNEL_VERIFIED'][:12])
print('DOCS_VERIFIED with single evidence url:',
      len([r['source_id'] for r in jd if r['verification_status']=='DOCS_VERIFIED' and len(r.get('verification_evidence_urls') or [])==1]))
# CHANNEL_VERIFIED + claims RSS but no feed endpoint
print('CHANNEL_VERIFIED records claiming RSS/ATOM without feed-looking endpoint:')
FEED = re.compile(r'(\.(xml|rss|atom)(\?|$)|/feed|/rss|/atom|feeds?\.|\.rdf)')
cv = [r['source_id'] for r in jd if r['verification_status']=='CHANNEL_VERIFIED' and set(r['collection_methods'])&{'RSS','ATOM'}
      and not any(FEED.search(str(u).lower()) for u in (r['collection_endpoints'] or []))]
print('   ', len(cv), cv)

print('\n=== apis.io third-party substitution ===')
for r in jd:
    for f in ['official_website','publication_url','api_documentation_url']:
        if 'apis.io' in str(r.get(f)): print('   ', r['source_id'], f, '=', r[f], '| type', r['source_type'], '| tier', r['quality_tier'], r['quality_score'])

print('\n=== doc claim: 182 programmatic ===')
PROG = {'REST_API','GRAPHQL_API','OPEN_DATA','RSS','ATOM','SITEMAP'}
prog = [r for r in jd if set(r['collection_methods']) & PROG and not (set(r['collection_methods']) <= {'MANUAL_SEARCH','MANUAL_ONLY'})]
print('any programmatic method:', len(prog))
noauth = [r for r in prog if r['authentication']=='NONE']
print('  of which authentication==NONE:', len(noauth))
withauth = [r for r in prog if r['authentication']!='NONE']
print('  of which auth required:', len(withauth))
print('  claim was 123 no-auth + 59 keyed = 182; actual', len(noauth), '+', len(withauth), '=', len(prog))
print('  records with ONLY HTML/PDF/MANUAL:', len([r for r in jd if not (set(r['collection_methods']) & PROG)]))

print('\n=== claim: source_type counts (190/20/19/17/3/2) ===')
print(dict(collections.Counter(r['source_type'] for r in jd)))

print('\n=== domain x default_enabled ===')
print(dict(collections.Counter((r['domain'], r['default_enabled']) for r in jd)))

print('\n=== cross-field contradictions: poll interval vs schedule ===')
for r in jd:
    sch = r['publication_schedule'].lower(); p = r['recommended_poll_interval_minutes']
    if 'real-time' in sch and p >= 10080: print('   realtime-but-weekly', r['source_id'], r['publication_schedule'], p)
    if 'annual' in sch and p <= 180: print('   annual-but-frequent', r['source_id'], r['publication_schedule'], p)
print('=== fulltext_available=True but license paid/proprietary: counted earlier ===')
print('=== source_type COMMUNITY_SIGNAL / INDEPENDENT_ANALYSIS ===')
for r in jd:
    if r['source_type'] in ('COMMUNITY_SIGNAL','INDEPENDENT_ANALYSIS'):
        print('   ', r['source_id'], r['source_type'], r['publisher_name'], r['quality_score'], r['quality_tier'])
