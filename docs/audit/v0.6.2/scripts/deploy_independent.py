import subprocess,os,json,sys,sqlite3
from pathlib import Path
R=Path(__file__).resolve().parents[4]; O=R/'docs/audit/v0.6.2/evidence'; P=sys.executable
records=[]
for label in ['empty','upgrade']:
 db=R/'.audit-runtime'/ (label+'.db'); env={**os.environ,'IW_DB_PATH':str(db),'IW_AI_ENABLED':'false','IW_FULLTEXT_FETCH':'0','PYTHONPATH':str(R/'backend')}
 commands=[['-m','app.internal.import_sources'],['scripts/import_registry.py','--mode','init' if label=='empty' else 'upgrade','--apply','--db',str(db)],['scripts/migrate_v062.py','--steps','schema,identity_rekey,domain,fulltext','--apply','--db',str(db)],['scripts/import_registry.py','--mode','upgrade','--apply','--db',str(db)],['scripts/migrate_v062.py','--steps','schema,identity_rekey,domain,fulltext','--apply','--db',str(db)]]
 for i,args in enumerate(commands):
  q=subprocess.run([P,'-X','utf8',*args],cwd=R,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=180)
  (O/f'deploy_{label}_{i}.log').write_text(q.stdout+'\nSTDERR\n'+q.stderr,encoding='utf8'); records.append({'database':label,'command':args,'exit':q.returncode});print(label,i,q.returncode,flush=True)
  if q.returncode:break
(O/'deploy_commands.json').write_text(json.dumps(records,indent=2),encoding='utf8')
