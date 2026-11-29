"""Independent recount of all v0.6.1 delivery numbers. Read-only."""
import json, sys, collections, csv, os
sys.stdout.reconfigure(encoding='utf-8')
ROOT = r"E:\Work\search\information-workbench"
def P(*a): return os.path.join(ROOT, *a)

probe = [json.loads(l) for l in open(P('research/v0.6.1/records/gemini_live_probe.jsonl'), encoding='utf-8')]
print("=== T1a. gemini_live_probe.jsonl rows:", len(probe))
keys = set()
for r in probe:
    lv = r.get('levels')
    if isinstance(lv, str): lv = eval(lv)
    keys |= set(lv.keys())
print("levels keys:", sorted(keys))
cnt = collections.Counter()
for r in probe:
    lv = r.get('levels')
    if isinstance(lv, str): lv = eval(lv)
    for k, v in lv.items():
        if v is True: cnt[k] += 1
print("level true counts:", dict(cnt))
print("failure==None:", sum(1 for r in probe if r.get('failure') in (None, 'None')))
print("failure set:", collections.Counter((r.get('failure') or 'None') if not isinstance(r.get('failure'), dict) else r['failure'].get('stage') for r in probe).most_common(15))

# L1..L4 based on doc 03 definition
order = ['official_entry_reachable', 'endpoint_reachable', 'sample_obtained', 'sample_parsed']
for n, k in enumerate(order, 1):
    print(f"L{n} {k} =", sum(1 for r in probe if (eval(r['levels']) if isinstance(r['levels'], str) else r['levels']).get(k) is True))

# retry probe
rp = [json.loads(l) for l in open(P('research/v0.6.1/records/gemini_retry_probe.jsonl'), encoding='utf-8')]
print("\n=== T1b. gemini_retry_probe.jsonl rows:", len(rp))
print("retry keys:", sorted(rp[0].keys()))
print("retry levels true:", {k: sum(1 for r in rp if (eval(r['levels']) if isinstance(r['levels'], str) else r['levels']).get(k) is True) for k in order})
print("retry improved_to_l4:", sum(1 for r in rp if (r.get('previous_levels') and (eval(r['previous_levels']) if isinstance(r['previous_levels'], str) else r['previous_levels']).get('sample_parsed') is False and (eval(r['levels']) if isinstance(r['levels'], str) else r['levels']).get('sample_parsed') is True)))

# 45 default_enabled
de = [r for r in probe if (eval(r['gemini']) if isinstance(r['gemini'], str) else r['gemini']).get('default_enabled') is True]
print("\n=== T1c. default_enabled=True count:", len(de))
cntde = collections.Counter()
for r in de:
    lv = eval(r['levels']) if isinstance(r['levels'], str) else r['levels']
    cntde['L4' if lv.get('sample_parsed') else ('L3' if lv.get('sample_obtained') else ('L2' if lv.get('endpoint_reachable') else ('L1' if lv.get('official_entry_reachable') else 'L0')))] += 1
print("default_enabled level buckets:", dict(cntde))
fs = collections.Counter((r.get('failure') or 'None') if not isinstance(r.get('failure'), dict) else (r['failure'].get('stage'), r['failure'].get('reason')) for r in de)
for k, v in fs.most_common(20): print("   ", k, v)

# also count default_enabled value distribution
dd = collections.Counter((eval(r['gemini']) if isinstance(r['gemini'], str) else r['gemini']).get('default_enabled') for r in probe)
print("default_enabled value dist:", dict(dd))
