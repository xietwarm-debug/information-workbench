# -*- coding: utf-8 -*-
import io, re
p = r'E:\Work\search\information-workbench\docs\v0.6.1\01_GEMINI_DELIVERY_AUDIT.md'
lines = io.open(p, encoding='utf-8').read().splitlines()
bad = []
intbl = False
ncols = None
for i, l in enumerate(lines, 1):
    t = l.strip()
    if t.startswith('|'):
        c = t.count('|')
        if not intbl:
            intbl = True; ncols = c
        elif c != ncols:
            bad.append((i, c, ncols, t[:70]))
    else:
        intbl = False; ncols = None
print('tables with inconsistent column count:', len(bad))
for b in bad[:12]:
    print('  ', b)
print('\nsections:')
for l in lines:
    if l.startswith('## ') or l.startswith('# '):
        print('  ', l)
print('\ntotal lines', len(lines))
