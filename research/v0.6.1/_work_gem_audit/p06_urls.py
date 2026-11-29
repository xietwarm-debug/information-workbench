# -*- coding: utf-8 -*-
"""Task 4 (offline) + Task 7 helper: URL inventory, scheme/host validity, duplication."""
import json, collections, os, re, sys
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json()

URL_FIELDS = ['official_website','publication_url','api_documentation_url']
LIST_URL_FIELDS = ['collection_endpoints','verification_evidence_urls']

def parse(u):
    try:
        s = urlsplit(u)
        return s
    except Exception:
        return None

inv = []  # (source_id, field, url)
for r in jd:
    for f in URL_FIELDS:
        v = r.get(f)
        if v: inv.append((r['source_id'], f, v))
    for f in LIST_URL_FIELDS:
        for u in (r.get(f) or []):
            inv.append((r['source_id'], f, u))
print('total URL occurrences:', len(inv), 'distinct URL strings:', len(set(u for _,_,u in inv)))

print('\n=== scheme ===')
sch = collections.Counter()
bad_scheme = []
for sid, f, u in inv:
    s = parse(u)
    sc = (s.scheme if s else 'UNPARSED').lower()
    sch[sc] += 1
    if sc not in ('http','https'): bad_scheme.append((sid, f, u))
print(dict(sch))
print('non-http(s):', len(bad_scheme), bad_scheme[:10])

http_only = [(sid,f,u) for sid,f,u in inv if str(u).lower().startswith('http://')]
https_only = [(sid,f,u) for sid,f,u in inv if str(u).lower().startswith('https://')]
print(f'http:// occurrences {len(http_only)} ({100*len(http_only)/max(1,len(http_only)+len(https_only)):.1f}% of scheme-bearing)')
print('http:// records (publication/endpoint only):', sorted({s for s,f,u in http_only})[:15])

print('\n=== host validity ===')
hosts = collections.Counter()
badhost = []
for sid, f, u in inv:
    s = parse(u)
    h = (s.hostname or '') if s else ''
    if not h: badhost.append((sid,f,u,'no_host')); continue
    hosts[h] += 1
    if '.' not in h and h != 'localhost': badhost.append((sid,f,u,'no_dot'))
    if ' ' in u: badhost.append((sid,f,u,'space_in_url'))
    if h.startswith('www.www.') or h.count('.')==0: badhost.append((sid,f,u,'suspect_host'))
    if re.search(r'[^\x00-\x7f]', h): badhost.append((sid,f,u,'nonascii_host'))
print('bad host cases:', len(badhost), badhost[:12])
print('distinct hosts:', len(hosts))
print('top hosts:', hosts.most_common(15))

print('\n=== suspicious path/typo patterns ===')
sus = []
for sid, f, u in inv:
    if re.search(r'(?i)(exmaple|examle|googel|microsft|openai\.com\.|wwww\.|\.com\.com|//double|tbd|todo|placeholder|xxx)', str(u)):
        sus.append((sid,f,u))
    if re.search(r'https?://[^/]*\d{1,3}(\.\d{1,3}){3}', str(u)): sus.append((sid,f,u,'raw_ip'))
print('typo/placeholder URLs:', len(sus), sus[:10])

print('\n=== duplicate URL strings across records ===')
u2r = collections.defaultdict(set)
for sid, f, u in inv: u2r[str(u)].add(sid)
multi = {u: sorted(rs) for u, rs in u2r.items() if len(rs) > 1}
print('URL strings appearing in >1 record:', len(multi))
for u, rs in list(sorted(multi.items(), key=lambda x:-len(x[1])))[:25]:
    print('   ', len(rs), u, rs)

print('\n=== publication_url == official_website or == endpoint ===')
same_pub_web = [r['source_id'] for r in jd if r.get('publication_url') == r.get('official_website')]
print('publication_url == official_website:', len(same_pub_web), same_pub_web[:10])
pub_in_ep = [r['source_id'] for r in jd if r.get('publication_url') in (r.get('collection_endpoints') or [])]
print('publication_url is also a collection_endpoint:', len(pub_in_ep), pub_in_ep[:10])
ev_only_home = [r['source_id'] for r in jd if (r.get('verification_evidence_urls') or []) and set(r['verification_evidence_urls']) <= {r.get('official_website'), r.get('publication_url')}]
print('verification evidence only = homepage or publication_url:', len(ev_only_home))

print('\n=== aggregator-ish hosts used as publication_url ===')
AGG = ['medium.com','twitter.com','x.com','facebook.com','linkedin.com','reddit.com','researchgate.net',
       'sciencedirect.com','springer.com','wikipedia.org','t.co','bit.ly','linktr.ee','youtube.com',
       'google.com/search','bing.com','duckduckgo','news.google','apple.com','amazon.com','github.com','zhihu.com','weixin.qq.com','t.me']
agg = []
for r in jd:
    u = str(r.get('publication_url') or '')
    h = (urlsplit(u).hostname or '').lower()
    for a in AGG:
        if h == a or h.endswith('.'+a) or a in u:
            agg.append((r['source_id'], r['source_type'], u)); break
print('publication_url on aggregator/social host:', len(agg))
for x in agg[:20]: print('   ', x)

print('\n=== github.com hosts (non-code sources) ===')
gh = [(r['source_id'], r['source_type'], r['publication_url']) for r in jd if 'github.com' in str(r.get('publication_url'))]
print(len(gh))
for x in gh[:15]: print('   ', x)

# write inventory
json.dump({'n_url_occurrences': len(inv),
           'n_distinct': len(set(u for _,_,u in inv)),
           'scheme': dict(sch), 'bad_scheme': bad_scheme,
           'http_only': http_only,
           'badhost': badhost, 'distinct_hosts': len(hosts), 'top_hosts': hosts.most_common(30),
           'suspicious': sus, 'dup_urls': multi,
           'pub_eq_web': same_pub_web, 'pub_in_endpoint': pub_in_ep,
           'ev_only_home': ev_only_home, 'aggregator_pub': agg, 'github_pub': gh},
          open('out_task4_urls.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nwrote out_task4_urls.json')
