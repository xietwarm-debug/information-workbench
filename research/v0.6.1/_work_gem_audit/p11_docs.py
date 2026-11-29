# -*- coding: utf-8 -*-
"""Task 10: document quality / redundancy analysis."""
import json, os, re, sys, itertools, difflib, collections
sys.path.insert(0, os.path.dirname(__file__))
from common import BASE, load_json

docs = ['00_EXECUTIVE_SUMMARY.md','01_WORLD_SOURCE_TAXONOMY.md','02_SOURCE_REGISTRY.json','03_SOURCE_REGISTRY.csv',
        '04_CORE_SOURCES.md','05_COLLECTION_FEASIBILITY.md','06_WEAK_SIGNAL_SOURCE_ATLAS.md',
        '07_SOURCE_DISCOVERY_STRATEGY.md','08_COVERAGE_GAPS_AND_LIMITATIONS.md','09_IMPLEMENTATION_HANDOFF.md']
MD = [d for d in docs if d.endswith('.md')]

def load(f):
    return open(os.path.join(BASE, f), encoding='utf-8').read()

texts = {f: load(f) for f in MD}
def lines(f):
    return [re.sub(r'\s+', ' ', l).strip() for l in texts[f].splitlines()]
def content_lines(f):
    out = []
    for l in lines(f):
        if not l: continue
        if l.startswith('#'): continue
        if set(l) <= set('|-: '): continue
        out.append(l)
    return out

print('=== doc sizes ===')
for f in MD:
    t = texts[f]
    cl = content_lines(f)
    print(f'{f:40s} chars={len(t):6d} lines={t.count(chr(10)):4d} content_lines={len(cl):4d} '
          f'src_ids={len(set(re.findall(r"src_[a-z0-9_]+", t))):4d} tables={t.count("| :")}')

print('\n=== pairwise content-line overlap (exact normalized line match) ===')
def jac(a, b):
    A, B = set(content_lines(a)), set(content_lines(b))
    if not A or not B: return 0.0, 0, 0
    return len(A & B)/len(A | B), len(A & B), len(A)
rows = []
for a, b in itertools.combinations(MD, 2):
    j, inter, na = jac(a, b)
    # containment: share of a's lines present in b
    A, B = set(content_lines(a)), set(content_lines(b))
    cont = len(A & B)/max(1, len(A))
    cont2 = len(A & B)/max(1, len(B))
    rows.append((round(j, 3), round(cont, 3), round(cont2, 3), inter, a, b))
rows.sort(reverse=True)
print(f"{'jaccard':>8} {'in_a':>6} {'in_b':>6} {'inter':>6}  pair")
for r in rows[:14]:
    print(f'{r[0]:8.3f} {r[1]:6.3f} {r[2]:6.3f} {r[3]:6d}  {r[4]} <-> {r[5]}')

print('\n=== 00 vs 09 detailed ===')
a, b = '00_EXECUTIVE_SUMMARY.md', '09_IMPLEMENTATION_HANDOFF.md'
A, B = content_lines(a), content_lines(b)
inter = set(A) & set(B)
print('00 content lines:', len(A), '| 09 content lines:', len(B), '| shared:', len(inter))
print('share of 09 lines that also appear in 00:', f'{len(inter)/len(set(B)):.1%}')
print('share of 00 lines that also appear in 09:', f'{len(inter)/len(set(A)):.1%}')
sm = difflib.SequenceMatcher(None, texts[a], texts[b])
print('char-level similarity ratio:', round(sm.ratio(), 4))
# token/5-gram shingle similarity
def shingles(t, k=5):
    w = re.findall(r'[\u4e00-\u9fff]|[A-Za-z0-9_./-]+', t)
    return set(tuple(w[i:i+k]) for i in range(len(w)-k+1))
S1, S2 = shingles(texts[a]), shingles(texts[b])
print('5-token shingle Jaccard 00/09:', round(len(S1 & S2)/len(S1 | S2), 4),
      '| containment of 09 in 00:', round(len(S1 & S2)/len(S2), 4))
print('heading sets:')
h1 = [l.strip() for l in texts[a].splitlines() if l.startswith('#')]
h2 = [l.strip() for l in texts[b].splitlines() if l.startswith('#')]
print('  00 headings:', h1)
print('  09 headings:', h2)
print('  09 title line ==', h2[0])
print('  00 title line ==', h1[0])
print('  title identical:', h1[0] == h2[0])

print('\n=== does 09 contain actionable implementation content? ===')
impl_terms = ['CREATE TABLE','字段映射','migration','迁移','ORM','schema','Schema','DDL','INSERT','JSONB','upsert','foreign key','索引','pipeline','ETL','conflict','去重键']
for t in impl_terms:
    print(f'  {t:16s} occurrences in 09: {texts[b].count(t)}  | in 00: {texts[a].count(t)}')
print('\n09 mentions of 09 (self reference):', texts[b].count('09_IMPLEMENTATION_HANDOFF'))
print('00 mentions of 09:', texts[a].count('09_IMPLEMENTATION_HANDOFF'))
print('\n09 last 400 chars:\n', texts[b][-400:])

print('\n=== executable-information density per doc ===')
for f in MD:
    t = texts[f]
    ids = set(re.findall(r'src_[a-z0-9_]+', t))
    urls = set(re.findall(r'https?://[^\s)\]]+', t))
    print(f'{f:40s} src_ids={len(ids):3d} urls={len(urls):4d} table_rows={sum(1 for l in t.splitlines() if l.strip().startswith("|")) :4d}')

json.dump({'pairs': [{'a': r[4], 'b': r[5], 'jaccard': r[0], 'contain_a': r[1], 'contain_b': r[2], 'inter': r[3]} for r in rows],
           'doc_stats': {f: {'chars': len(texts[f]), 'content_lines': len(content_lines(f)),
                             'src_ids': len(set(re.findall(r'src_[a-z0-9_]+', texts[f]))),
                             'urls': len(set(re.findall(r'https?://[^\s)\]]+', texts[f])))} for f in MD},
           'v00_vs_09': {'shared_lines': len(inter), 'n00': len(set(A)), 'n09': len(set(B)),
                         'share_of_09_in_00': len(inter)/len(set(B)),
                         'share_of_00_in_09': len(inter)/len(set(A)),
                         'char_ratio': sm.ratio(),
                         'shingle_jaccard': len(S1&S2)/len(S1|S2),
                         'title_identical': h1[0]==h2[0]}},
          open('out_task10_docs.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nwrote out_task10_docs.json')
