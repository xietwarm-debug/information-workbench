"""Recount part 3: core catalog tiers, merged registry counts, review queue."""
import json, sys, collections, csv, os
sys.stdout.reconfigure(encoding='utf-8')
ROOT = r"E:\Work\search\information-workbench"
def P(*a): return os.path.join(ROOT, *a)

cc = json.load(open(P('research/v0.6.1/records/core_catalog.json'), encoding='utf-8'))
print("core_catalog summary:", json.dumps(cc['summary'], ensure_ascii=False))
print("policy:", json.dumps(cc['policy'], ensure_ascii=False)[:600])
recs = cc['records']
print("n records:", len(recs))
print("record keys:", sorted(recs[0].keys()))
print("tiers:", collections.Counter(r.get('tier') for r in recs).most_common())
# for core tiers, check verified
for t in ('core_tier1', 'core_tier2', 'background', 'background_discovery'):
    sub = [r for r in recs if r.get('tier') == t]
    print(f"  {t}: n={len(sub)} status={dict(collections.Counter(r.get('status') for r in sub))}")
t1 = [r for r in recs if r.get('tier') == 'core_tier1']
print("\ntier1 ids:", [r.get('source_id') for r in t1])
print("tier1 rows:")
for r in t1:
    print("   ", r.get('source_id'), r.get('status'), r.get('endpoint_kind'), r.get('provider'), (r.get('probe') or {}).get('sample_parsed') if r.get('probe') else None)

print("\n=== merged_registry_with_probes ===")
m = json.load(open(P('research/v0.6.1/fusion/out/merged_registry_with_probes.json'), encoding='utf-8'))
print("n:", len(m))
print("status:", collections.Counter(r.get('status') for r in m).most_common())
print("provenance.provider:", collections.Counter((r.get('provenance') or {}).get('provider') for r in m).most_common())
print("sample_parsed true:", sum(1 for r in m if (r.get('probe') or {}).get('sample_parsed') is True))
print("enabled field present?:", 'enabled' in m[0], collections.Counter(str(r.get('enabled')) for r in m).most_common()[:5])

print("\n=== merged_registry.json (pre-probe) ===")
m0 = json.load(open(P('research/v0.6.1/fusion/out/merged_registry.json'), encoding='utf-8'))
print("n:", len(m0), "provider:", collections.Counter((r.get('provenance') or {}).get('provider') for r in m0).most_common())

print("\n=== review_queue.csv ===")
q = list(csv.DictReader(open(P('research/v0.6.1/fusion/out/review_queue.csv'), encoding='utf-8-sig')))
print("rows:", len(q), "cols:", list(q[0].keys()))
print("by kind:", collections.Counter(r['kind'] for r in q).most_common())

print("\n=== independence / duplicates in fusion_stats ===")
fs = json.load(open(P('research/v0.6.1/fusion/out/fusion_stats.json'), encoding='utf-8'))
for k in ('duplicates', 'independence', 'validation', 'per_access_mode', 'per_endpoint_kind', 'per_status', 'per_research_verification', 'review_queue_rows'):
    print(f"-- {k}:", json.dumps(fs[k], ensure_ascii=False)[:1500])
