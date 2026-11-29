# -*- coding: utf-8 -*-
"""Task 5 (type accuracy), Task 6 (scoring), Task 8 (license/access)."""
import json, collections, os, re, sys
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *
jd = load_json()

print('##### TASK 5 #####')
print('source_type x collection_methods combos:')
combo = collections.Counter((r['source_type'], ','.join(sorted(r['collection_methods']))) for r in jd)
for k, v in combo.most_common(30): print(f'   {v:4d} {k}')

FEED_HINT = re.compile(r'(\.(xml|rss|atom)(\?|$)|/feed|/rss|/atom|feeds?\.|\.rdf)')
def looks_feed(u):
    return bool(FEED_HINT.search(str(u).lower()))

def looks_html(u):
    return not re.search(r'\.(json|xml|csv|tsv|zip|gz|tif|pdf|txt|rdf|nt|ttl)\b', str(u).lower()) and not looks_feed(u)

print('\n--- A) feed method but endpoint looks like HTML page ---')
a = []
for r in jd:
    ms = set(r['collection_methods'])
    if ms & {'RSS','ATOM'}:
        eps = r['collection_endpoints'] or []
        if eps and all(not looks_feed(u) for u in eps):
            a.append((r['source_id'], sorted(ms), eps[0]))
print('count', len(a))
for x in a: print('   ', x)

print('\n--- B) REST_API/GRAPHQL but no api_documentation_url ---')
b = [(r['source_id'], r['collection_endpoints'][0] if r['collection_endpoints'] else '') for r in jd
     if set(r['collection_methods']) & {'REST_API','GRAPHQL_API'} and not r.get('api_documentation_url')]
print('count', len(b)); [print('   ', x) for x in b[:20]]

print('\n--- C) API + authentication=NONE + no api_documentation_url (or doc = homepage) ---')
c = []
for r in jd:
    if set(r['collection_methods']) & {'REST_API','GRAPHQL_API'} and r['authentication'] == 'NONE':
        doc = r.get('api_documentation_url')
        if not doc or doc == r['official_website'] or 'github.com' in str(doc):
            c.append((r['source_id'], doc))
print('count', len(c)); [print('   ', x) for x in c[:20]]

print('\n--- D) API endpoints pointing at docs/help pages (not machine endpoints) ---')
DOCISH = re.compile(r'(/docs?/|/documentation|/api-docs|/help|/developer|/signup|/login|/pricing|/home$)')
d = []
for r in jd:
    if set(r['collection_methods']) & {'REST_API','GRAPHQL_API','OPEN_DATA'}:
        for u in (r['collection_endpoints'] or []):
            if DOCISH.search(urlsplit(str(u)).path or '/'):
                d.append((r['source_id'], r['collection_methods'], u)); break
print('count', len(d)); [print('   ', x) for x in d[:25]]

print('\n--- E) OPEN_DATA but endpoints have no machine-readable extension/host api ---')
e = []
for r in jd:
    if 'OPEN_DATA' in r['collection_methods']:
        eps = r['collection_endpoints'] or []
        if eps and all(not re.search(r'(\.(json|xml|csv|zip|gz|xls|xlsx|rdf|ttl|sparql|xml)\b|/api|api\.|download|data\.|query|sdmx|rest)', str(u).lower()) for u in eps):
            e.append((r['source_id'], eps[0]))
print('count', len(e)); [print('   ', x) for x in e[:15]]

print('\n--- F) MANUAL_SEARCH / MANUAL_ONLY present (not automatable) ---')
f = [(r['source_id'], r['collection_methods'], r['default_enabled']) for r in jd if set(r['collection_methods']) & {'MANUAL_SEARCH','MANUAL_ONLY'}]
print('count', len(f), 'with default_enabled=', sum(1 for x in f if x[2]))
[print('   ', x) for x in f[:15]]

print('\n--- G) source_type vs publisher self (PRIMARY_RECORD but publisher is aggregator) ---')
print('agency/aggregator-ish publisher names among PRIMARY_RECORD:')
SELF_AGG = ['Hugging Face','ModelScope','GitHub','arXiv','OpenAlex','Crossref','apis.io','Postman','Zenodo','OSF']
for r in jd:
    if r['source_type'] == 'PRIMARY_RECORD' and any(k.lower() in (r['publisher_name']+r['name']).lower() for k in SELF_AGG):
        print('   ', r['source_id'], '|', r['publisher_name'], '|', r['name'])

print('\n##### TASK 6 #####')
sb = jd[0]['score_breakdown']
print('breakdown keys:', list(sb.keys()))
rng = {k: (min(r['score_breakdown'][k] for r in jd), max(r['score_breakdown'][k] for r in jd)) for k in sb}
print('per-component min/max:', rng)
print('implied max total:', sum(v[1] for v in rng.values()))
mis = []
for r in jd:
    s = sum(r['score_breakdown'].values())
    if s != r['quality_score']: mis.append((r['source_id'], r['quality_score'], s, s - r['quality_score']))
print('\nquality_score != sum(breakdown):', len(mis))
for x in mis[:25]: print('   ', x)
diff = collections.Counter(x[3] for x in mis)
print('delta distribution:', dict(diff))

print('\nquality_score range:', min(r['quality_score'] for r in jd), max(r['quality_score'] for r in jd))
print('\ntier vs score:')
byt = collections.defaultdict(list)
for r in jd: byt[r['quality_tier']].append(r['quality_score'])
for t in sorted(byt): print('   ', t, 'n=', len(byt[t]), 'min', min(byt[t]), 'max', max(byt[t]), 'mean', round(sum(byt[t])/len(byt[t]),1))
# monotonic check
order = ['S','A','B','C']
for i in range(len(order)-1):
    hi, lo = byt.get(order[i], []), byt.get(order[i+1], [])
    if hi and lo:
        print(f'monotone {order[i]}>{order[i+1]}: min(hi)={min(hi)} vs max(lo)={max(lo)} -> {"OK" if min(hi)>max(lo) else "OVERLAP"}')

print('\nverification_status x tier:')
ct = collections.Counter((r['verification_status'], r['quality_tier']) for r in jd)
for k, v in sorted(ct.items()): print('   ', k, v)
print('\nS-tier records by verification_status:')
sc = collections.Counter(r['verification_status'] for r in jd if r['quality_tier']=='S')
print('   ', dict(sc))
print('S + RESTRICTED examples:', [r['source_id'] for r in jd if r['quality_tier']=='S' and r['verification_status']=='RESTRICTED'][:5])
print('\nRESTRICTED records:', [(r['source_id'], r['quality_score'], r['quality_tier'], r['authentication'], r['default_enabled']) for r in jd if r['verification_status']=='RESTRICTED'])

print('\nhigh score + aggregator, low score + first-party-official:')
agg_hi = [(r['source_id'], r['quality_score'], r['source_type']) for r in jd if r['source_type']=='INDEX_OR_AGGREGATOR']
agg_hi.sort(key=lambda x: -x[1])
print('  aggregators:', agg_hi)
gov_lo = sorted([(r['source_id'], r['quality_score'], r['publisher_id']) for r in jd if r['publisher_id'].startswith(('pub_us_gov','pub_eu','pub_cn'))],key=lambda x:x[1])[:12]
print('  lowest-scored among gov publishers:', gov_lo)

print('\n##### TASK 8 #####')
print('license tokens:', len(set(r['license'] for r in jd)))
lic = collections.Counter(r['license'] for r in jd)
print('license top15:', lic.most_common(15))
print('\nlicense normalized families:')
def fam(l):
    s = l.lower()
    if 'public domain' in s: return 'PUBLIC_DOMAIN'
    if 'cc0' in s: return 'CC0'
    if 'cc-by-sa' in s: return 'CC-BY-SA'
    if 'cc-by' in s: return 'CC-BY'
    if 'apache' in s: return 'APACHE'
    if 'mit' in s: return 'MIT'
    if 'bsd' in s: return 'BSD'
    if 'gpl' in s: return 'GPL'
    if 'proprietary' in s: return 'PROPRIETARY'
    if 'open government' in s or 'ogl' in s: return 'OGL'
    if 'statutory' in s or 'statute' in s: return 'STATUTORY'
    if 'terms of use' in s or '/ terms' in s or 'terms' in s: return 'TERMS_OF_USE'
    if 'license' in s: return 'OTHER_LICENSE'
    return 'OPEN_GOV_DATA_OTHER'
famc = collections.Counter(fam(r['license']) for r in jd)
print(dict(famc))
prop = [r for r in jd if fam(r['license']) in ('PROPRIETARY','STATUTORY','TERMS_OF_USE')]
print('\nPROPRIETARY/STATUTORY/TERMS family count:', len(prop))
print('  of which fulltext_available=True:', sum(1 for r in prop if r['fulltext_available']))
print('  examples:', [(r['source_id'], r['license'], r['fulltext_available']) for r in prop if r['fulltext_available']][:12])

print('\nauth x access_cost:', dict(collections.Counter((r['authentication'], r['access_cost']) for r in jd)))
print('\ndefault_enabled=True with non-NONE auth:')
d1 = [(r['source_id'], r['authentication'], r['access_cost'], r['quality_score']) for r in jd if r['default_enabled'] and r['authentication'] != 'NONE']
print(' count', len(d1)); [print('   ', x) for x in d1]
print('\ndefault_enabled=True with access_cost!=FREE:')
d2 = [(r['source_id'], r['access_cost'], r['authentication']) for r in jd if r['default_enabled'] and r['access_cost'] != 'FREE']
print(' count', len(d2), d2)
print('\nPAID/FREEMIUM overall:', [(r['source_id'], r['access_cost'], r['authentication'], r['default_enabled']) for r in jd if r['access_cost'] != 'FREE'])
print('\nLOGIN_REQUIRED/APPROVAL/KEY_APPROVAL records:')
print([(r['source_id'], r['authentication'], r['default_enabled'], r['verification_status']) for r in jd if r['authentication'] in ('LOGIN_REQUIRED','APPROVAL_REQUIRED','API_KEY_APPROVAL','API_KEY_PAID_OR_FREE_TIER')])
print('\nfulltext_available=False records:', [(r['source_id'], r['license'], r['authentication']) for r in jd if not r['fulltext_available']])
print('\nusage_restrictions referencing key/cost/login:')
ur = [(r['source_id'], r['usage_restrictions'][:110]) for r in jd if re.search(r'(密钥|付费|登录|API ?key|api_key|订阅|费用|注册|注册账户|token|配额|rate limit)', r['usage_restrictions'])]
print(' count', len(ur)); [print('   ', x) for x in ur[:20]]
