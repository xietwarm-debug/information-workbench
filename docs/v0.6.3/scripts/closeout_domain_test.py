import sqlite3,sys,os,importlib.util,json
from pathlib import Path
R=Path.cwd();db=R/'.audit-runtime/domain-all-codes.db'
assert not db.exists()
a=sqlite3.connect('file:.audit-runtime/closeout.db?mode=ro',uri=True);b=sqlite3.connect(db);a.backup(b);a.close()
sys.path.insert(0,str(R/'backend'));from app.registry.domain_taxonomy import CATEGORY_TO_DOMAIN
codes=list(CATEGORY_TO_DOMAIN)+['unregistered_category']
ids=[r[0] for r in b.execute('select article_id from articles order by article_id limit 12')]
for aid,code in zip(ids,codes):b.execute('update articles set primary_domain=? where article_id=?',(code,aid))
b.commit();b.close()
os.environ['IW_DB_PATH']=str(db);os.environ['IW_SCHEDULER']='false'
spec=importlib.util.spec_from_file_location('migration',R/'research/v0.6.2/scripts/domain_migration.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
record=R/'docs/v0.6.3/evidence/closeout-all-category-migration.json'
a=m.run_migration(apply=True,commit=True,db_path=str(db),record_path=record)
c=sqlite3.connect(db)
for aid,code in zip(ids,codes):assert c.execute('select primary_domain from articles where article_id=?',(aid,)).fetchone()[0]==CATEGORY_TO_DOMAIN.get(code,'UNKNOWN')
c.close()
b=m.run_migration(apply=True,commit=True,db_path=str(db),record_path=record);assert b['rows_changed']==0
m.rollback(apply=True,commit=True,db_path=str(db),record_path=record)
c=sqlite3.connect(db)
for aid,code in zip(ids,codes):assert c.execute('select primary_domain from articles where article_id=?',(aid,)).fetchone()[0]==code
print(json.dumps({'all_codes':len(codes),'changed':a['rows_changed'],'repeat':b['rows_changed'],'rollback':'PASS'}))
