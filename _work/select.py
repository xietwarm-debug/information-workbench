import sqlite3, os, json, re, sys
from collections import defaultdict, Counter
sys.path.insert(0, '_work')
from labels_def import GROUPS, HN, GROUP_IDS, HN_IDS, rows

TARGET = 330
EXCLUDE = set([
 # remaining members of series families already represented in HN or groups
 1247,1244,            # State of the Web
 575,576,577,578,579,580,572,  # PSF candidate interviews
 910,914,920,922,      # BEA PIO series
 497,494,493,491,486,  # AWS weekly roundups
 1218,1505,1506,1507,1538,1695,1696,1697,138, # Zenodo 2019-12-31 taxonomy batch
 1136,1135,1123,1120,1112,1111,1103,1101,     # MPA speeches/remarks series
 1427,1430,1433,1437,1438,1444,1424,          # PPRN-I / Mvt 剩余 commune 数据集
])
POOL = [i for i in rows if i not in GROUP_IDS and i not in HN_IDS and i not in EXCLUDE]
print('pool', len(POOL))

def year(r):
    return (r['published_at'] or '')[:4]

chosen = []
counts = Counter()
daypub = Counter()
def ok(r):
    return daypub[(r['pub_id'], (r['published_at'] or '')[:10])] < 2

# phase 1: language/domain/kind guarantees
need_lang = {'fr': 9, 'ja': 7, 'es': 3, 'pt': 2, 'el': 2, 'ru': 1, 'UNKNOWN': 2}
lang_have = Counter(rows[i]['lang'] for i in GROUP_IDS | HN_IDS)
picked = set()
def take(i):
    if i in picked: return False
    r = rows[i]
    if not ok(r): return False
    picked.add(i); chosen.append(i)
    counts[(r['pd'], r['ck'])] += 1
    daypub[(r['pub_id'], (r['published_at'] or '')[:10])] += 1
    return True

for lang, n in need_lang.items():
    have = lang_have[lang]
    cands = [i for i in POOL if rows[i]['lang'] == lang]
    cands.sort(key=lambda i: -(len(rows[i]['clean_content'] or '')))
    for i in cands:
        if have >= n: break
        if take(i): have += 1

# phase 2: domain x kind coverage (all 12 domains, all 12 kinds)
doms = sorted(set(r['pd'] for r in rows.values() if r['pd']))
kinds = sorted(set(r['ck'] for r in rows.values() if r['ck']))
have_dom = Counter(rows[i]['pd'] for i in list(GROUP_IDS | HN_IDS) + chosen)
have_kind = Counter(rows[i]['ck'] for i in list(GROUP_IDS | HN_IDS) + chosen)
print('doms missing:', [d for d in doms if have_dom[d] == 0])
print('kinds missing:', [k for k in kinds if have_kind[k] == 0])
for d in doms:
    if have_dom[d] == 0:
        c = [i for i in POOL if rows[i]['pd'] == d]
        c.sort(key=lambda i: len(rows[i]['clean_content'] or ''))
        # prefer mid-length
        for i in c[::3][:6]:
            if take(i): break
for k in kinds:
    if have_kind[k] == 0:
        c = [i for i in POOL if rows[i]['ck'] == k]
        c.sort(key=lambda i: len(rows[i]['clean_content'] or ''))
        for i in c[::3][:6]:
            if take(i): break

# phase 3: time span — ensure 2025 and pre-2025 representatives
def have_year(y):
    return sum(1 for i in list(GROUP_IDS|HN_IDS)+chosen if year(rows[i]) == y)
for y, n in [('2025', 12), ('2024', 2), ('2023', 1), ('2022', 1), ('2021', 1), ('2020', 1), ('2019', 1), ('2017', 1), ('2016', 1), ('2013', 1), ('2009', 1)]:
    cands = [i for i in POOL if year(rows[i]) == y]
    cands.sort(key=lambda i: -(len(rows[i]['clean_content'] or '')))
    got = have_year(y)
    for i in cands:
        if got >= n: break
        if take(i): got += 1

# phase 4: round-robin over (domain, kind) to reach TARGET, keeping publisher/time spread
base = list(GROUP_IDS | HN_IDS) + chosen
buckets = defaultdict(list)
for i in POOL:
    if i in picked: continue
    r = rows[i]
    buckets[(r['pd'], r['ck'])].append(i)
import hashlib
def horder(i):
    return hashlib.md5(str(i).encode()).hexdigest()
for k in buckets:
    buckets[k].sort(key=horder)
keys = sorted(buckets, key=lambda k: -len(buckets[k]))
while len(base) < TARGET:
    progressed = False
    for k in keys:
        if len(base) >= TARGET: break
        b = buckets[k]
        for _ in range(len(b)):
            i = b.pop(0)
            if take(i):
                base = list(GROUP_IDS | HN_IDS) + chosen
                progressed = True
                break
    if not progressed: break

sel = sorted(set(GROUP_IDS | HN_IDS) | set(chosen))
print('selected', len(sel))
d = Counter(rows[i]['pd'] for i in sel); print('domains', dict(d))
l = Counter(rows[i]['lang'] for i in sel); print('langs', dict(l))
kk = Counter(rows[i]['ck'] for i in sel); print('kinds', dict(kk))
yy = Counter(year(rows[i]) for i in sel); print('years', dict(sorted(yy.items(), reverse=True)))
json.dump(sel, open('_work/selected_ids.json','w'), indent=0)
