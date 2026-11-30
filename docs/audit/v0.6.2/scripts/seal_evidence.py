import hashlib,json,subprocess
from pathlib import Path
from datetime import datetime,timezone
R=Path(__file__).resolve().parents[4];D=R/'docs/audit/v0.6.2'
required=['00_REAUDIT_VERDICT.md','01_ORIGINAL_DEFECT_RETEST.json','02_NEW_DEFECTS.json','03_RUNTIME_AND_DEPLOYMENT_EVIDENCE.md','04_PERSONAL_TRIAL_ACCEPTANCE.md','05_HARNESS_FINAL_FIX_HANDOFF.md','06_ANTIGRAVITY_FINAL_HANDOFF.md']
assert all((D/f).is_file() for f in required)
retests=json.loads((D/required[1]).read_text(encoding='utf8'));assert len(retests['defects'])==22
assert len({d['id'] for d in retests['defects']})==22
for d in retests['defects']:
 for p in d['evidence']:assert (D/p).is_file(),p
for f in D.rglob('*.json'):
 if f.name!='artifact_manifest.json':json.loads(f.read_text(encoding='utf8'))
files=[]
for p in sorted(D.rglob('*')):
 if not p.is_file() or p.name=='artifact_manifest.json' or '__pycache__' in p.parts:continue
 b=p.read_bytes();files.append({'path':p.relative_to(D).as_posix(),'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest()})
out={'audited_code_sha':'f3d34c646bf8a27228acab6445b8a117c672a6ea','sealed_utc':datetime.now(timezone.utc).isoformat(),'files':files,'original_retest_counts':retests['counts'],'db_snapshot':'evidence/release-snapshot.json','note':'Self manifest excluded. Raw database intentionally retained locally, not committed.'}
(D/'artifact_manifest.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
print(json.dumps({'validated_original_defects':22,'artifact_count':len(files),'bytes':sum(x['bytes'] for x in files)}))
