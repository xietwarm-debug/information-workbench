import os,sys,json,sqlite3,hashlib,subprocess,time
from pathlib import Path
R=Path(__file__).resolve().parents[3]; E=R/'docs/v0.6.3/evidence/phase0';T=R/'.audit-runtime';E.mkdir(parents=True,exist_ok=True);T.mkdir(exist_ok=True)
env={**os.environ,'PYTHONIOENCODING':'utf-8','PYTHONPATH':str(R/'backend'),'IW_DB_PATH':str(T/'baseline-tests.db'),'IW_SCHEDULER':'false','IW_AI_ENABLED':'false'}
records=[]
source=Path('E:/Work/search/iw-v062/data/runtime/workbench.db')
c=sqlite3.connect(source.as_uri()+'?mode=ro',uri=True);d=sqlite3.connect(T/'readonly_copy_workbench.db');c.backup(d);c.close();schema=d.execute('select version_num from alembic_version').fetchone()[0];d.close()
(E/'database.json').write_text(json.dumps({'source':str(source),'backup':str(T/'readonly_copy_workbench.db'),'sha256':hashlib.sha256((T/'readonly_copy_workbench.db').read_bytes()).hexdigest(),'schema':schema},indent=2))
def run(name,args,cwd=R,extra=None):
 start=time.monotonic()
 with (E/(name+'.log')).open('w',encoding='utf8') as f:
  p=subprocess.run(args,cwd=cwd,env={**env,**(extra or {})},stdout=f,stderr=subprocess.STDOUT)
 records.append({'name':name,'command':args,'cwd':str(cwd),'exit':p.returncode,'seconds':round(time.monotonic()-start,3)})
 (E/'commands.json').write_text(json.dumps(records,indent=2),encoding='utf8')
run('pip-freeze',[sys.executable,'-m','pip','freeze'])
for name in ['security_retest','original_identity_retest','identity_collection_advanced']:
 p=R/'docs/audit/v0.6.2/scripts'/f'{name}.py'
 run(name,[sys.executable,str(p)])
run('backend-tests',[sys.executable,'-m','pytest','backend/tests','-q'])
run('research-tests',[sys.executable,'-m','pytest','tests','-q'],R/'research/v0.6/source_engineering',{'PYTHONPATH':str(R/'research/v0.6/source_engineering/src')})
run('frontend-install',['cmd','/c','npm','ci','--no-audit','--no-fund'],R/'frontend')
run('frontend-build',['cmd','/c','npm','run','build'],R/'frontend')
(E/'COMPLETE.json').write_text(json.dumps({'python':sys.executable,'results':records},indent=2))
