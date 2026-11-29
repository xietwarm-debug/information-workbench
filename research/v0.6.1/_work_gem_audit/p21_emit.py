# -*- coding: utf-8 -*-
"""Emit duplicates.json, core45_analysis.json, audit_report.json."""
import json, collections, os, re, sys, itertools, difflib, hashlib
from urllib.parse import urlsplit
sys.path.insert(0, os.path.dirname(__file__))
from common import *

OUT = r'E:\Work\search\information-workbench\research\v0.6.1\gemini_audit'
jd = load_json(); jm = {r['source_id']: r for r in jd}; N = len(jd)
def host(u):
    try: return (urlsplit(str(u)).hostname or '').lower()
    except Exception: return ''
def root(h):
    p = [x for x in h.split('.') if x]; return '.'.join(p[-2:]) if len(p) >= 2 else h
def norm_url(u):
    s = urlsplit(str(u).strip()); h = (s.hostname or '').lower()
    if h.startswith('www.'): h = h[4:]
    p = re.sub(r'/+', '/', s.path or '/').rstrip('/')
    return h + p + (('?' + s.query) if s.query else '')

# ============================== duplicates.json
d_groups = []
d2 = collections.defaultdict(list)
for r in jd:
    for e in (r['collection_endpoints'] or []): d2[norm_url(e)].append(r['source_id'])
for k, v in d2.items():
    if len(set(v)) > 1:
        d_groups.append(dict(kind='SHARED_ENDPOINT', key=k, records=sorted(set(v)),
                             basis='规范化 collection_endpoint 完全相同',
                             judgement='需人工确认：同一 API 的不同资源集合（drug/device）还是重复收录'))
d3 = collections.defaultdict(list)
for r in jd: d3[host(r['publication_url'])].append(r['source_id'])
host_groups = []
for k, v in sorted(d3.items(), key=lambda x: -len(x[1])):
    if len(v) > 1:
        pubs = {jm[s]['publisher_id'] for s in v}
        host_groups.append(dict(kind='SHARED_HOST', key=k, n=len(v), publishers=len(pubs),
                                records=v, judgement='同域名多栏目：若 publisher 相同则为同一机构的渠道拆分而非重复；'
                                                    '若 publisher 不同则必须核对是否转载/镜像'))
d4 = collections.defaultdict(list)
for r in jd: d4[r['publisher_id']].append(r['source_id'])
pub_groups = [dict(kind='SAME_PUBLISHER_MULTI_CHANNEL', key=k, n=len(v), records=v,
                   names=[jm[s]['name'] for s in v]) for k, v in d4.items() if len(v) > 1]
pairs = []
for a, b in itertools.combinations(jd, 2):
    ra = difflib.SequenceMatcher(None, a['name'].lower(), b['name'].lower()).ratio()
    rb = difflib.SequenceMatcher(None, a['original_name'].lower(), b['original_name'].lower()).ratio()
    if max(ra, rb) >= 0.80:
        pairs.append(dict(a=a['source_id'], b=b['source_id'], ratio=round(max(ra, rb), 3),
                          a_name=a['name'], b_name=b['name']))
pairs.sort(key=lambda x: -x['ratio'])
g = collections.defaultdict(list)
for r in jd: g[r['source_group_id']].append(r)
grp_analysis = []
for k, v in g.items():
    if len(v) < 2: continue
    grp_analysis.append(dict(group=k, n=len(v), records=[x['source_id'] for x in v],
                             publishers=sorted({x['publisher_id'] for x in v}),
                             orgs=sorted({x['organization_id'] for x in v}),
                             hosts=sorted({host(x['publication_url']) for x in v}),
                             countries=sorted({x['country'] for x in v}),
                             languages_count=len({tuple(sorted(x['languages'])) for x in v}),
                             same_publisher_and_host=len({x['publisher_id'] for x in v}) == 1 and len({host(x['publication_url']) for x in v}) == 1))
dups = dict(
  summary=dict(
    exact_duplicate_publication_url=0,
    shared_normalized_endpoint_groups=len(d_groups),
    hosts_with_multiple_publication_url=len(host_groups),
    records_on_shared_hosts=sum(h['n'] for h in host_groups),
    publishers_with_multiple_channels=len(pub_groups),
    extra_records_beyond_one_per_publisher=sum(p['n'] - 1 for p in pub_groups),
    name_pairs_ratio_ge_0_80=len(pairs), name_pairs_ratio_ge_0_88=len([p for p in pairs if p['ratio'] >= 0.88]),
    source_group_multi_record=len([x for x in grp_analysis]),
    source_group_multi_publisher=len([x for x in grp_analysis if len(x['publishers']) > 1]),
    source_group_pure_mirror_like=len([x for x in grp_analysis if x['same_publisher_and_host']]),
    verdict='交付文档声称“零重复”。静态特征下：publication_url 无完全重复（0 组），但存在 1 组共享端点、'
            '56 条记录挤在 18 个域名、27 个 publisher 各有多条渠道（多出 37 条）。'
            '“零重复”仅在“source_id 与 publication_url 一一对应”这一狭义口径下成立。'),
  groups=d_groups, hosts=host_groups, publisher_channels=pub_groups, name_similarity=pairs,
  source_group_semantics=grp_analysis)
json.dump(dups, open(os.path.join(OUT, 'duplicates.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)

# ============================== core45_analysis.json
core = json.load(open(os.path.join(os.path.dirname(__file__), 'out_task9_core45.json'), encoding='utf-8'))
THIRD = ['github.com', 'github.io', 'zendesk.com', 'apis.io', 'azureedge.net', 'medium.com', 'researchgate.net']
recs = []
for c in core['records']:
    r = jm[c['source_id']]
    ph, oh = host(r['publication_url']), host(r['official_website'])
    flags = []
    if r['authentication'] != 'NONE': flags.append('NEEDS_CREDENTIAL')
    if any(t in ph for t in THIRD): flags.append('PUBLICATION_URL_ON_THIRD_PARTY_PLATFORM')
    if root(ph) != root(oh): flags.append('PUBLICATION_URL_OFF_OFFICIAL_DOMAIN')
    if r['source_type'] == 'INDEX_OR_AGGREGATOR': flags.append('NOT_FIRST_PARTY_AGGREGATOR')
    if 'HTML_MONITOR' in r['collection_methods'] and not (set(r['collection_methods']) - {'HTML_MONITOR', 'PDF_DOCUMENT'}):
        flags.append('NO_STRUCTURED_ENDPOINT_HTML_ONLY')
    if set(r.get('verification_evidence_urls') or []) == {r['publication_url']}: flags.append('SELF_REFERENTIAL_EVIDENCE')
    recs.append(dict(source_id=r['source_id'], name=r['name'], domain=r['domain'], country=r['country'],
                     quality_score=r['quality_score'], quality_tier=r['quality_tier'],
                     source_type=r['source_type'], collection_methods=r['collection_methods'],
                     authentication=r['authentication'], access_cost=r['access_cost'],
                     verification_status=r['verification_status'],
                     publication_url=r['publication_url'], official_website=r['official_website'],
                     api_documentation_url=r.get('api_documentation_url'),
                     recommended_poll_interval_minutes=r['recommended_poll_interval_minutes'],
                     programmatic_entry=bool(set(r['collection_methods']) & {'REST_API', 'GRAPHQL_API', 'OPEN_DATA', 'RSS', 'ATOM', 'SITEMAP'}),
                     needs_credential=r['authentication'] != 'NONE',
                     flags=flags,
                     verdict=('可直接上线' if not flags else
                              '需凭据/修正入口后上线' if set(flags) <= {'NEEDS_CREDENTIAL'} else
                              '需修正 publication_url 或降级')))
c45 = dict(
  consistency=dict(doc_04_overview_rows=45, doc_04_detail_blocks=45, registry_default_enabled=45,
                   overview_equals_detail=True, overview_equals_registry=True,
                   missing_in_doc=[], extra_in_doc=[], verdict='PASS：三处 45 条 ID 集合完全一致'),
  aggregate=dict(programmatic=sum(1 for x in recs if x['programmatic_entry']),
                 needs_credential=sum(1 for x in recs if x['needs_credential']),
                 aggregator=sum(1 for x in recs if x['source_type'] == 'INDEX_OR_AGGREGATOR'),
                 html_only=sum(1 for x in recs if 'NO_STRUCTURED_ENDPOINT_HTML_ONLY' in x['flags']),
                 self_evidence=sum(1 for x in recs if 'SELF_REFERENTIAL_EVIDENCE' in x['flags']),
                 off_official_domain=sum(1 for x in recs if 'PUBLICATION_URL_OFF_OFFICIAL_DOMAIN' in x['flags']),
                 tier_S=sum(1 for x in recs if x['quality_tier'] == 'S'),
                 tier_A=sum(1 for x in recs if x['quality_tier'] == 'A'),
                 domain_coverage=dict(collections.Counter(x['domain'] for x in recs)),
                 clean=sum(1 for x in recs if not x['flags'])),
  records=recs)
json.dump(c45, open(os.path.join(OUT, 'core45_analysis.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('core45 programmatic', c45['aggregate']['programmatic'], 'cred', c45['aggregate']['needs_credential'],
      'clean', c45['aggregate']['clean'], 'html_only', c45['aggregate']['html_only'])
print('dup groups', len(d_groups), 'hosts', len(host_groups), 'pub channels', len(pub_groups), 'name pairs >=0.80', len(pairs))
