"""Recount part 2: default_enabled 45, admission batches, fusion counts, review queue."""
import json, sys, collections, csv, os
sys.stdout.reconfigure(encoding='utf-8')
ROOT = r"E:\Work\search\information-workbench"
def P(*a): return os.path.join(ROOT, *a)

sc = json.load(open(P('research/v0.6.1/records/stage_c_final.json'), encoding='utf-8'))['sources']
print("=== T1c-bis: 45 default_enabled using stage_c_final (post-retry) ===")
de = {cid: c for cid, c in sc.items() if (c.get('gemini') or {}).get('default_enabled') is True}
print("count default_enabled True:", len(de))
b = collections.Counter()
for cid, c in de.items():
    lv = c.get('levels') or {}
    b['L4' if lv.get('sample_parsed') else ('L3' if lv.get('sample_obtained') else ('L2' if lv.get('endpoint_reachable') else ('L1' if lv.get('official_entry_reachable') else 'L0')))] += 1
print("buckets:", dict(b))
fails = collections.Counter(((c.get('failure') or {}).get('stage'), (c.get('failure') or {}).get('reason')) for c in de.values() if not (c.get('levels') or {}).get('sample_parsed'))
for k, v in fails.most_common(): print("   FAIL", k, v)
print("\nnon-L4 default_enabled list:")
for cid, c in sorted(de.items()):
    lv = c.get('levels') or {}
    if not lv.get('sample_parsed'):
        print("  ", cid, c.get('endpoint'), c.get('admission_class'), (c.get('failure') or {}).get('stage'), '|', (c.get('failure') or {}).get('reason'))

print("\n=== T1d: verification_status vs L4 (doc03 §0 item2) ===")
rv = collections.Counter(); rv_l4 = collections.Counter()
for cid, c in sc.items():
    g = c.get('gemini') or {}
    st = g.get('verification_status')
    rv[st] += 1
    if (c.get('levels') or {}).get('sample_parsed'): rv_l4[st] += 1
for k in rv: print(f"  {k}: total={rv[k]} L4={rv_l4.get(k,0)}")

print("\n=== T1e: json_api declared but html observed ===")
n = sum(1 for c in sc.values() if c.get('endpoint_kind_declared') == 'json_api' and c.get('observed_format') == 'html')
print("declared json_api & observed html:", n)
print("declared kinds:", collections.Counter(c.get('endpoint_kind_declared') for c in sc.values()).most_common())
# collection_methods based
print("\n=== T1f: admission classes ===")
ad = json.load(open(P('research/v0.6.1/records/admission_batches.json'), encoding='utf-8'))
print("summary:", ad['summary'])
print("classes keys:", list(ad['classes'].keys()))
for k, v in ad['classes'].items():
    print(f"  {k}: {len(v) if hasattr(v,'__len__') else v}")
print("records n:", len(ad['records']))
print("sum summary:", sum(ad['summary'].values()))
print("policy:", json.dumps(ad['policy'], ensure_ascii=False)[:800])

print("\n=== T1g: core_catalog ===")
cc = json.load(open(P('research/v0.6.1/records/core_catalog.json'), encoding='utf-8'))
print(type(cc), list(cc.keys()) if isinstance(cc, dict) else len(cc))
if isinstance(cc, dict):
    for k, v in cc.items():
        print("  ", k, type(v).__name__, len(v) if hasattr(v, '__len__') else v)
