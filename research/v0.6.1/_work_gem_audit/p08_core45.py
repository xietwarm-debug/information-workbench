# -*- coding: utf-8 -*-
"""Task 9: extract 45 core candidates from 04_CORE_SOURCES.md and compare with default_enabled=true."""
import json, collections, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json(); jm = {r['source_id']: r for r in jd}
de = [r for r in jd if r['default_enabled']]
txt = open(os.path.join(BASE, '04_CORE_SOURCES.md'), encoding='utf-8').read()

# 1) overview table rows: "| 01 | AI与计算技术 | [name](url) | US | 90 (S) | `HTML_MONITOR` | 每日 |"
rows = re.findall(r'^\|\s*(\d{2})\s*\|\s*([^|]+?)\s*\|\s*\[([^\]]+)\]\(([^)]+)\)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*`([^`]+)`\s*\|\s*([^|]*?)\s*\|', txt, re.M)
print('overview table rows parsed:', len(rows))
nums = [int(r[0]) for r in rows]
print('numbered 01..%02d contiguous:' % len(rows), nums == list(range(1, len(rows)+1)))

# 2) detail lines: **45. name**（`src_...` | Publisher | US | 82分/A级）
det = re.findall(r'\*\*(\d{1,2})\.\s*(.+?)\*\*（`(src_[a-z0-9_]+)`\s*\|\s*([^|]*)\|\s*([^|]*)\|\s*(\d+)分/([SABC])级）', txt)
print('detail blocks parsed:', len(det))
dnums = [int(d[0]) for d in det]
print('detail numbering contiguous:', dnums == list(range(1, len(det)+1)))
detail_ids = [d[2] for d in det]
print('detail distinct ids:', len(set(detail_ids)))

# 3) map overview rows -> registry ids by URL match
url2id = collections.defaultdict(list)
for r in jd:
    for u in [r.get('publication_url'), r.get('official_website')]:
        if u: url2id[u].append(r['source_id'])
ov_ids, unmapped = [], []
for n, dom, name, url, country, score, method, cad in rows:
    hits = url2id.get(url) or []
    if len(hits) == 1: ov_ids.append(hits[0])
    elif len(hits) > 1:
        # narrow by name
        cand = [h for h in hits if jm[h]['name'] == name] or hits
        ov_ids.append(cand[0]); unmapped.append((n, name, url, 'multi->' + cand[0]))
    else:
        unmapped.append((n, name, url, 'NO_URL_MATCH')); ov_ids.append(None)
print('\noverview ids resolved:', sum(1 for x in ov_ids if x), '/', len(ov_ids))
print('unmapped/multi:', len(unmapped))
for u in unmapped: print('   ', u)

de_ids = [r['source_id'] for r in de]
print('\ndefault_enabled=true count:', len(de_ids))
ov_set, det_set, de_set = set(x for x in ov_ids if x), set(detail_ids), set(de_ids)
print('04 overview set size:', len(ov_set), '| 04 detail set size:', len(det_set))
print('04 overview == 04 detail:', ov_set == det_set)
print('04overview-only:', sorted(ov_set - det_set))
print('04detail-only  :', sorted(det_set - ov_set))
print('de-only (in data, not in 04):', sorted(de_set - det_set))
print('04-only (in 04, not de)    :', sorted(det_set - de_set))

# score/tier cross-check for the 45
print('\n=== per-record eval for 45 ===')
FEED = re.compile(r'(\.(xml|rss|atom)(\?|$)|/feed|/rss|/atom|feeds?\.|\.rdf)')
res = []
for sid in de_ids:
    r = jm[sid]
    m = set(r['collection_methods'])
    prog = bool(m & {'REST_API','GRAPHQL_API','OPEN_DATA','RSS','ATOM','SITEMAP'})
    eps = r['collection_endpoints'] or []
    feed_ok = any(FEED.search(str(u).lower()) for u in eps)
    auth_hard = r['authentication'] in ('API_KEY_FREE','API_KEY_APPROVAL','API_KEY_PAID_OR_FREE_TIER','OAUTH2_FREE','LOGIN_REQUIRED','APPROVAL_REQUIRED','USER_AGENT_REQUIRED','LOGIN_OPTIONAL','TOKEN_OPTIONAL','API_KEY_OPTIONAL')
    agr = r['source_type'] == 'INDEX_OR_AGGREGATOR'
    res.append(dict(source_id=sid, name=r['name'], domain=r['domain'], score=r['quality_score'], tier=r['quality_tier'],
                    source_type=r['source_type'], methods=r['collection_methods'], auth=r['authentication'],
                    cost=r['access_cost'], status=r['verification_status'], programmatic=prog,
                    feed_endpoint=feed_ok, needs_credential=auth_hard, aggregator=agr,
                    has_api_doc=bool(r.get('api_documentation_url')), n_endpoints=len(eps),
                    host=re.sub(r'^https?://','',str(r['publication_url'])).split('/')[0],
                    publisher_id=r['publisher_id'], org=r['organization_id'], group=r['source_group_id'],
                    license=r['license'], fulltext=r['fulltext_available'], poll=r['recommended_poll_interval_minutes']))
print('programmatic:', sum(1 for x in res if x['programmatic']))
print('needs credential:', sum(1 for x in res if x['needs_credential']), [x['source_id'] for x in res if x['needs_credential']])
print('aggregator-typed:', [x['source_id'] for x in res if x['aggregator']])
print('domain coverage:', dict(collections.Counter(x['domain'] for x in res)))
print('tier dist:', dict(collections.Counter(x['tier'] for x in res)))
print('declared score vs registry mismatch:',
      [(n+1, jm[sid]['quality_score']) for n, sid in enumerate(de_ids)][:3])
# score declared in 04 detail vs registry
sc_bad = []
for d in det:
    sid = d[2]
    if sid in jm and int(d[5]) != jm[sid]['quality_score']:
        sc_bad.append((sid, int(d[5]), jm[sid]['quality_score']))
print('04-detail score != registry:', len(sc_bad), sc_bad)
tb_bad = []
for d in det:
    sid = d[2]
    if sid in jm and d[6] != jm[sid]['quality_tier']:
        tb_bad.append((sid, d[6], jm[sid]['quality_tier']))
print('04-detail tier != registry:', len(tb_bad), tb_bad)
json.dump({'core_ids_detail_order': detail_ids, 'core_ids_overview': ov_ids,
           'de_ids': de_ids, 'records': res,
           'overview_unmapped': unmapped}, open('out_task9_core45.json','w',encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('wrote out_task9_core45.json')
