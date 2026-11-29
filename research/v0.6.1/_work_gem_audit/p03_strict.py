# -*- coding: utf-8 -*-
"""Task 1b: strict/byte-level serialization checks."""
import json, collections, os, sys, csv, re
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json(); crows, ccols = load_csv()
cm = {r['source_id']: r for r in crows}

issues = collections.Counter(); samples = collections.defaultdict(list)
strict = 0
for jr in jd:
    cr = cm[jr['source_id']]
    for f in jr:
        jv = jr[f]
        cell = cr[f]
        # canonical serialization the CSV *should* use to round-trip
        if isinstance(jv, (list, dict)):
            canon = json.dumps(jv, ensure_ascii=False)
        elif jv is None:
            canon = ''
        elif isinstance(jv, bool):
            canon = 'True' if jv else 'False'
        else:
            canon = str(jv)
        if cell != canon:
            strict += 1
            # classify
            key = 'whitespace/serialization_only'
            if isinstance(jv, str):
                if cell.replace('\r\n', '\n') == jv.replace('\r\n', '\n'):
                    key = 'lineending_only'
                elif cell.strip() == jv.strip():
                    key = 'outer_whitespace_only'
            if len(samples[key]) < 3:
                samples[key].append((jr['source_id'], f, canon[:100], cell[:100]))
            issues[key] += 1

print('strict text-level cell differences (csv cell != canonical serialization):', strict)
print(dict(issues))
for k, v in samples.items():
    print('###', k)
    for s in v: print('   ', s)

# embedded newlines / commas / quotes robustness
nl = [(r['source_id'], f) for r in crows for f in r if isinstance(r[f], str) and ('\n' in r[f] or '\r' in r[f])]
print('\ncells containing newlines:', len(nl), nl[:5])
q = [(r['source_id'], f) for r in crows for f in r if isinstance(r[f], str) and '"' in r[f]]
print('cells containing double-quote:', len(q), q[:5])

# unicode sanity: mojibake detection (latin-1 misinterpretation)
moji = []
for r in crows:
    for f, v in r.items():
        if isinstance(v, str) and re.search(r'[ÃÂå][\u0080-\u00bf]', v):
            moji.append((r['source_id'], f))
print('potential mojibake cells:', len(moji), moji[:5])

# record count / duplicate id in csv raw
import io
raw = open(C, encoding='utf-8').read()
print('\ncsv physical lines:', raw.count('\n'), ' logical rows: 251 header+251')
print('csv quoting: sample line1 has quoted array cells:', '"["' in raw)
