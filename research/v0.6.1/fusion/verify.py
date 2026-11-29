import json, re

recs = json.load(open('research/v0.6.1/fusion/out/merged_registry.json', encoding='utf-8'))
ours = json.load(open('docs/v0.6/source_engineering/07_VALIDATED_EXPERIMENTAL_SOURCES.json',
                      encoding='utf-8'))['sources']
gem = json.load(open('research/v0.6.1/gemini_raw/02_SOURCE_REGISTRY.json', encoding='utf-8'))
gem_by = {g['source_id']: g for g in gem}
by = {r['source_id']: r for r in recs}

CORE = ['source_id', 'organization_id', 'publisher_id', 'channel_id', 'source_group_id',
        'independence_key', 'group_reason', 'display_name', 'organization_name', 'publisher_name',
        'country', 'languages', 'domain_category', 'endpoint', 'endpoint_kind', 'observed_format',
        'status', 'probe', 'quality', 'adapter', 'verification', 'evidence', 'notes',
        'publisher_role', 'legal', 'rate_policy', 'auth_notes', 'alt_endpoints']

missing = [r['source_id'] for r in ours if r['source_id'] not in by]
print('our records missing from merged:', len(missing))
diff, filled = [], []
for r in ours:
    m = by[r['source_id']]
    for k in CORE:
        if r.get(k) != m.get(k):
            (filled if k in ('legal', 'access_mode', 'auth_notes', 'rate_policy') else diff).append(
                (r['source_id'], k))
print('core-field differences (non-fill):', len(diff), diff[:5])
print('provider-filled fields on twin:', len(filled), filled[:5])
print('twin records (provenance.sources > 1 with self_built):',
      sum(1 for m in recs if m['provenance']['provider'] == 'merged'
          and any(s['provider'] == 'self_built' for s in m['provenance']['sources'])))

absorbed = set()
for m in recs:
    p = m.get('provider_payload')
    if not p:
        continue
    if 'primary' in p:
        for s in [p['primary']] + p.get('merged_siblings', []):
            absorbed.add(s['source_id'])
    else:
        absorbed.add(p['source_id'])
print('provider records absorbed:', len(absorbed), '/', len(gem),
      '| not absorbed:', sorted(set(gem_by) - absorbed))

mismatch = []
for m in recs:
    p = m.get('provider_payload')
    if not p:
        continue
    raw = p['primary'] if 'primary' in p else p
    if raw != gem_by[raw['source_id']]:
        mismatch.append(raw['source_id'])
print('provider_payload verbatim mismatches:', len(mismatch))

print('merged count', len(recs), '| unique source_id', len(by),
      '| unique org', len({r['organization_id'] for r in recs}),
      '| unique independence_key', len({r['independence_key'] for r in recs}))
print('every record has provenance:', all('provenance' in r and 'provider' in r['provenance'] for r in recs))
print('field_groups complete:', all(set(r['provenance']['field_groups']) ==
      {'org_identity', 'endpoint_identity', 'descriptive', 'access', 'legal', 'verification', 'quality'}
      for r in recs))

t = open('docs/v0.6.1/02_SCHEMA_MAPPING_AND_DEDUPLICATION.md', encoding='utf-8').read()
cjk = len(re.findall(r'[\u4e00-\u9fff]', t))
words = len(re.findall(r'[A-Za-z0-9_]+', t))
print('doc CJK', cjk, '| latin tokens', words, '| word-like', cjk + words)
