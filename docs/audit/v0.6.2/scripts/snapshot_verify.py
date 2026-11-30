import sys,os,json,sqlite3,hashlib,subprocess,platform,importlib.util
from pathlib import Path
from datetime import datetime,timezone
R=Path(__file__).resolve().parents[4];E=R/'docs/audit/v0.6.2/evidence';db=R/'.audit-runtime/manifest_snapshot.db'
os.environ['IW_DB_PATH']=str(db)
spec=importlib.util.spec_from_file_location('manifest_tool',R/'scripts/make_release_manifest.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
actual=m._metrics(db);original=json.loads((R/'docs/v0.6.2/11_RELEASE_SNAPSHOT_MANIFEST.json').read_text(encoding='utf8'))
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
out={'schema':'codex.independent_snapshot/1','measured_utc':datetime.now(timezone.utc).isoformat(),'audit_code_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=R,text=True).strip(),'remote_head':subprocess.check_output(['git','ls-remote','origin','refs/heads/dev/v0.6.2'],cwd=R,text=True).strip(),'db_backup_path':str(db),'db_sha256':sha(db),'original_manifest_db_sha256':original['db_backup_sha256'],'metrics':actual,'differences':{k:{'original':v,'actual':actual.get(k)} for k,v in original['metrics'].items() if actual.get(k)!=v},'python_version':platform.python_version(),'python_executable':sys.executable,'node':'v25.2.1','npm':'11.6.2','dependency_freeze_sha256':sha(E/'pip-freeze.txt'),'backend_tests':{'passed':549,'failed':3,'errors':6,'log':'backend-tests.log'},'research_tests':{'passed':64,'log':'research-tests.log'},'frontend_build':{'exit':0,'log':'frontend-build.log'},'same_business_code_diff':subprocess.check_output(['git','diff','--name-only','1f4ee458c51dfc0c18702abcc8784f4c560a3021','f3d34c646bf8a27228acab6445b8a117c672a6ea'],cwd=R,text=True).splitlines()}
out['db_hash_matches']=out['db_sha256']==out['original_manifest_db_sha256']
c=sqlite3.connect('file:'+str(db)+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
names=json.loads((E/'identity_signal_results.json').read_text(encoding='utf8'))['runtime']['publisher_names_cross_org']
out['cross_org_source_state']=[dict(r) for r in c.execute('select source_id,publisher_name,organization_id,enabled,status,legacy_pub_id from registry_sources') if r['publisher_name'] in names]
out['physical_enabled_default']=[dict(r) for r in c.execute('pragma table_info(registry_sources)') if r['name']=='enabled']
out['grades']=[list(r) for r in c.execute('select content_grade,count(*) from articles group by content_grade')]
out['registry_reinitialization']={}
for name in ['empty.db','upgrade.db']:
 q=sqlite3.connect('file:'+str(R/'.audit-runtime'/name)+'?mode=ro',uri=True)
 out['registry_reinitialization'][name]={'sources':q.execute('select count(*) from registry_sources').fetchone()[0],'enabled':q.execute('select count(*) from registry_sources where enabled=1').fetchone()[0]};q.close()
(E/'release-snapshot.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps({'metrics':len(actual),'differences':out['differences'],'db_hash_matches':out['db_hash_matches'],'cross_org_enabled':sum(r['enabled'] for r in out['cross_org_source_state']),'reinit':out['registry_reinitialization']},ensure_ascii=False))
