# -*- coding: utf-8 -*-
"""Task 1: JSON <-> CSV field-by-field consistency (251 x 44)."""
import json, collections, os, sys
sys.path.insert(0, os.path.dirname(__file__))
from common import *

jd = load_json(); jm = {r['source_id']: r for r in jd}
crows, ccols = load_csv()
cm = {r['source_id']: r for r in crows}
jkeys = [r['source_id'] for r in jd]
ckeys = [r['source_id'] for r in crows]
jcols = list(jd[0].keys())

print('json records', len(jd), 'json fields', len(jcols))
print('csv rows', len(crows), 'csv cols', len(ccols))
print('json ids', len(set(jkeys)), 'unique; csv ids', len(set(ckeys)), 'unique')
print('col order identical:', jcols == ccols)
print('col set identical:', set(jcols) == set(ccols))
print('only-json cols:', sorted(set(jcols)-set(ccols)), 'only-csv:', sorted(set(ccols)-set(jcols)))
only_j = [k for k in jkeys if k not in cm]
only_c = [k for k in ckeys if k not in jm]
print('ids only in JSON ({}):'.format(len(only_j)), only_j)
print('ids only in CSV  ({}):'.format(len(only_c)), only_c)
print('order identical:', jkeys == ckeys)

diffs = []            # (row_idx, source_id, field, jval, cval, kind)
row_diff_fields = collections.defaultdict(set)
for i, sid in enumerate(jkeys):
    if sid not in cm:
        diffs.append((i, sid, '<record>', 'present', 'MISSING', 'missing_row'))
        for f in jcols: row_diff_fields[sid].add(f)
        continue
    jr = jm[sid]; cr = cm[sid]
    for f in jcols:
        jv = jr.get(f)
        cv = csv_to_native(cr.get(f), f)
        kind = None
        if isinstance(cv, tuple):
            kind = cv[0].strip('_')
            diffs.append((i, sid, f, jv, cr.get(f), 'csv_' + kind))
            row_diff_fields[sid].add(f)
            continue
        if f in LIST_FIELDS:
            a = jv if isinstance(jv, list) else ([] if jv is None else jv)
            b = cv if isinstance(cv, list) else ([] if cv is None else cv)
            if (jv is None) != (cv is None):
                # None vs [] both "empty"? treat None/[] as equal-empty but record separately
                if (jv is None and b == []) or (cv is None and a == []):
                    kind = 'null_vs_empty_list'
                else:
                    kind = 'null_mismatch'
            elif [norm_scalar(x) for x in a] != [norm_scalar(x) for x in b]:
                kind = 'list_value' if set(map(norm_scalar,a))==set(map(norm_scalar,b)) else 'list_content'
        elif f in DICT_FIELDS:
            if jv is None and cv is None: pass
            elif jv is None or cv is None: kind = 'null_mismatch'
            elif {k: norm_scalar(v) for k,v in jv.items()} != {k: norm_scalar(v) for k,v in cv.items()}:
                same_set = set(jv)==set(cv)
                kind = 'dict_value' if same_set else 'dict_keys'
        elif f in BOOL_FIELDS:
            if jv is None and cv is None: pass
            elif jv is None or cv is None: kind = 'null_mismatch'
            elif bool(jv) != bool(cv): kind = 'bool_value'
        elif f in NUM_FIELDS:
            if jv is None and cv is None: pass
            elif jv is None or cv is None: kind = 'null_mismatch'
            elif float(jv) != float(cv): kind = 'num_value'
        else:
            if (jv is None) != (cv is None): kind = 'null_mismatch'
            elif jv is not None and str(jv) != str(cv): kind = 'str_value'
        if kind:
            diffs.append((i, sid, f, jv, cv, kind))
            row_diff_fields[sid].add(f)

print('\n=== TASK1 SUMMARY ===')
print('total cell-level mismatches', len(diffs))
print('rows with >=1 mismatch', len(row_diff_fields))
print('fields involved', len(set(d[2] for d in diffs)))
kinds = collections.Counter(d[5] for d in diffs)
print('kinds:', dict(kinds))
fld = collections.Counter(d[2] for d in diffs)
print('per-field mismatch counts:')
for f, n in fld.most_common():
    print('   ', f, n)

print('\n--- sample of each kind (up to 3) ---')
for k, _ in kinds.most_common():
    print('###', k)
    for x in [d for d in diffs if d[5]==k][:3]:
        print('   ', x[1], '|', x[2], '| json=', json.dumps(x[3], ensure_ascii=False)[:120], '| csv=', json.dumps(x[4], ensure_ascii=False)[:120])

out = {
 'json_records': len(jd), 'json_fields': len(jcols), 'csv_rows': len(crows), 'csv_cols': len(ccols),
 'col_order_identical': jcols == ccols, 'col_set_identical': set(jcols) == set(ccols),
 'ids_only_json': only_j, 'ids_only_csv': only_c, 'row_order_identical': jkeys == ckeys,
 'total_cell_mismatches': len(diffs), 'rows_with_mismatch': len(row_diff_fields),
 'fields_with_mismatch': len(set(d[2] for d in diffs)),
 'kinds': dict(kinds),
 'per_field_counts': dict(fld),
 'rows_with_mismatch_ids': sorted(row_diff_fields),
 'detail': [dict(row=i, source_id=s, field=f, json=json.dumps(j, ensure_ascii=False),
                 csv=c, kind=k) for (i,s,f,j,c,k) in diffs],
}
json.dump(out, open(os.path.join(os.path.dirname(__file__),'out_task1.json'),'w',encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nwrote out_task1.json')
