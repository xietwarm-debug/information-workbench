import os,sys,sqlite3,subprocess,json
from pathlib import Path
R=Path(__file__).resolve().parents[4];E=R/'docs/audit/v0.6.2/evidence';db=R/'.audit-runtime/offline-diagnostic.db'
src=sqlite3.connect('file:'+str(R/'.audit-runtime/readonly_copy_workbench.db')+'?mode=ro',uri=True);dst=sqlite3.connect(db);src.backup(dst);src.close()
dst.execute('update articles set content_grade=NULL');dst.commit();dst.close()
net=E/'offline-network-attempts.jsonl';net.write_text('',encoding='utf8')
env={**os.environ,'IW_DB_PATH':str(db),'IW_FULLTEXT_FETCH':'0','IW_AI_ENABLED':'false','IW_AUDIT_NETBLOCK_LOG':str(net),'PYTHONPATH':str(Path(__file__).parent)+os.pathsep+str(R/'backend'),'PYTHONIOENCODING':'utf-8'}
out={'scope':'Independent offline diagnostic bypasses blocked identity_rekey only; does not make standard deployment pass. Audit copy grades nulled to verify writes.'}
for i in range(2):
 args=[sys.executable,'scripts/migrate_v062.py','--db',str(db),'--steps','schema,domain,fulltext','--apply']
 p=subprocess.run(args,cwd=R,env=env,capture_output=True,text=True,encoding='utf8',errors='replace',timeout=90)
 (E/f'offline-diagnostic-{i}.log').write_text(p.stdout+'\n'+p.stderr,encoding='utf8')
 c=sqlite3.connect(db);out[str(i)]={'exit':p.returncode,'grades':c.execute('select content_grade,count(*) from articles group by content_grade').fetchall()};c.close()
out['network_attempts']=net.read_text();(E/'offline-diagnostic.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(out,ensure_ascii=False,indent=2))
