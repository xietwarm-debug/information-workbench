# -*- coding: utf-8 -*-
"""Referential integrity: do source_ids cited in docs exist? Do doc-derived tables match registry?"""
import json, os, re, sys, collections
sys.path.insert(0, os.path.dirname(__file__))
from common import *
jd = load_json(); ids = {r['source_id'] for r in jd}; jm = {r['source_id']: r for r in jd}

print('=== source_ids cited in docs but absent from registry ===')
for f in sorted(os.listdir(BASE)):
    if not f.endswith('.md'): continue
    t = open(os.path.join(BASE, f), encoding='utf-8').read()
    cited = set(re.findall(r'src_[a-z0-9_]+', t))
    miss = sorted(cited - ids)
    print(f'{f:40s} cited={len(cited):4d} missing={len(miss):3d} {miss[:8]}')

print('\n=== 05_COLLECTION_FEASIBILITY: parse its 251 rows and cross-check against registry ===')
t5 = open(os.path.join(BASE, '05_COLLECTION_FEASIBILITY.md'), encoding='utf-8').read()
sec = re.split(r'\n## ', t5)
rows = []
for s in sec:
    head = s.split('\n')[0]
    m = re.match(r'([0-9２-９]+\.)?\s*(.+?)（(\d+) 个）', head) or re.match(r'(\d+)\.\s*(.+)（(\d+) 个）', head)
    if not m: continue
    cat, cnt = head, int(re.search(r'（(\d+) 个）', head).group(1))
    tbl = re.findall(r'^\|\s*`(src_[a-z0-9_]+)`\s*\|\s*\[[^\]]*\]\(([^)]+)\)\s*\|\s*([^|]+?)\s*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*`([^`]+)`\s*\|\s*(\d+)\s*\|', s, re.M)
    rows.append((head[:40], cnt, len(tbl), tbl))
for h, c, got, _ in rows:
    print(f'  {h:44s} declared={c:4d} parsed={got:4d} {"OK" if c==got else "MISMATCH"}')
allrows = {sid: (url, methods, auth, status, poll) for _, _, _, tbl in rows for sid, url, dom, methods, auth, status, poll in tbl}
print('05 total distinct rows:', len(allrows), '| missing from registry:', sorted(set(allrows)-ids))

bad = []
for sid, (url, methods, auth, status, poll) in allrows.items():
    r = jm[sid]
    if r['authentication'] != auth.strip(): bad.append((sid, 'auth', auth, r['authentication']))
    if r['verification_status'] != status.strip(): bad.append((sid, 'status', status, r['verification_status']))
    if int(poll) != r['recommended_poll_interval_minutes']: bad.append((sid, 'poll', poll, r['recommended_poll_interval_minutes']))
    if set(x.strip() for x in methods.split(',')) != set(r['collection_methods']): bad.append((sid, 'methods', methods, r['collection_methods']))
    if url != r['publication_url']: bad.append((sid, 'url', url, r['publication_url']))
print('05 cell mismatches vs registry:', len(bad))
for b in bad[:20]: print('   ', b)

print('\n=== 04: detail block score/tier vs registry (already 0) ; check name field ===')
t4 = open(os.path.join(BASE, '04_CORE_SOURCES.md'), encoding='utf-8').read()
print('04 。； artifacts:', t4.count('。；'), '(=1 per core record?)')

print('\n=== 06 cited ids vs (are they first-party?) ===')
t6 = open(os.path.join(BASE, '06_WEAK_SIGNAL_SOURCE_ATLAS.md'), encoding='utf-8').read()
c6 = set(re.findall(r'src_[a-z0-9_]+', t6))
print('06 cited:', len(c6), 'missing:', sorted(c6-ids))
print('06 cited with source_type INDEX_OR_AGGREGATOR:', [x for x in c6 if x in jm and jm[x]['source_type']=='INDEX_OR_AGGREGATOR'])
print('06 cited default_enabled=True:', sum(1 for x in c6 if x in jm and jm[x]['default_enabled']))

print('\n=== 01 taxonomy vs registry enum ===')
t1 = open(os.path.join(BASE, '01_WORLD_SOURCE_TAXONOMY.md'), encoding='utf-8').read()
tax = sorted(set(re.findall(r'`([A-Z][A-Z_]{4,})`', t1)))
print('01 declared enums:', tax)
used = sorted({r['source_type'] for r in jd})
print('registry used:', used)
print('declared-but-unused:', sorted(set(tax) - set(used)))
print('used-but-undeclared:', sorted(set(used) - set(tax)))
print('01 mentions parent_source_id:', t1.count('parent_source_id'), '| channel_id:', t1.count('channel_id'))

print('\n=== 08 claim: 68+65+60+41 = 93.2% ===')
r = collections.Counter(x['region'] for x in jd)
print(dict(r), 'sum top4=', r['Global']+r['East Asia']+r['North America']+r['Europe'],
      f"= {(r['Global']+r['East Asia']+r['North America']+r['Europe'])/251:.1%}")
