import json, os
AUD = r'E:\Work\Knowledge-OS\information-workbench-audit\docs\audit\v0.6.1'
OUT = r'E:\Work\search\iw-v062\research\v0.6.2\_audit_i2'
os.makedirs(OUT, exist_ok=True)
d = json.load(open(os.path.join(AUD, '10_DEFECT_REGISTER.json'), encoding='utf-8'))
print('baseline', d['baseline_sha'], 'verdict', d['verdict'], 'n', len(d['defects']))
lines = []
full = []
for x in d['defects']:
    lines.append("\t".join([x['id'], x['severity'], x['title'].replace("\n", " "), "%s:%s" % (x['file'], x['line'])]))
    full.append({
        'id': x['id'], 'sev': x['severity'], 'title': x['title'],
        'loc': [x['file'], x['line']],
        'trigger': x.get('trigger'), 'steps': x.get('reproduction_steps'),
        'actual': x.get('actual_result'), 'expected': x.get('expected_result'),
        'acc': x.get('acceptance_criteria'),
    })
open(os.path.join(OUT, 'defects.tsv'), 'w', encoding='utf-8').write("\n".join(lines))
json.dump(full, open(os.path.join(OUT, 'defects_full.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
for l in lines:
    print(l)
