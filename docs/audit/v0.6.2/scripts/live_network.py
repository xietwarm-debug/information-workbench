import sys,os,json,sqlite3,datetime,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];sys.path.insert(0,str(ROOT/'backend'))
os.environ['IW_DB_PATH']=str(ROOT/'.audit-runtime/network.db');os.environ['IW_DATA_DIR']=str(ROOT/'.audit-runtime');os.environ['IW_SCHEDULER']='false'
from app.registry.fetch import HttpClient,RequestBudget
from app.registry.adapters.base import AdapterContext,require_adapter
c=sqlite3.connect(ROOT/'.audit-runtime/ui.db');c.row_factory=sqlite3.Row
rows=[dict(r) for r in c.execute('select * from registry_sources where enabled=1')]
cat=json.loads((ROOT/'research/v0.6.1/records/core_catalog.json').read_text(encoding='utf-8'))['records']
ids=[r['source_id'] for r in cat if r.get('admission')=='core_tier2'][:3]
for sid in ids:
 r=c.execute('select * from registry_sources where source_id=?',(sid,)).fetchone()
 if r:rows.append(dict(r))
out=[]
for r in rows:
 start=time.time(); h=HttpClient(retries=0,total_deadline_s=20,timeout=(5,10),max_bytes=2000000)
 ctx=AdapterContext(source_id=r['source_id'],endpoint_url=r['endpoint'],config=json.loads(r['adapter_config'] or '{}'),http=h,budget=RequestBudget(3),max_items=40,kind=r['endpoint_kind'])
 try:
  a=require_adapter(r['endpoint_kind']);res=a.collect(ctx)
  items=[{'title':i.title,'url':i.url,'date':str(i.published_at),'summary_chars':len(i.summary or ''),'content_html_chars':len(i.content_html or ''),'sample':(i.summary or i.content_html or '')[:450]} for i in res.items]
  entry={'source_id':r['source_id'],'name':r['display_name'],'publisher':r['publisher_name'],'enabled_snapshot':r['enabled'],'entry':r['endpoint'],'ok':res.ok,'status':res.http_status,'error':res.error_type,'reason':res.error_message,'items':items,'item_count':len(items),'requests':h.stats,'latest_date':max([i['date'] for i in items if i['date']!='None'],default=None),'elapsed_s':round(time.time()-start,2),'utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
 except Exception as e:entry={'source_id':r['source_id'],'entry':r['endpoint'],'error':repr(e)}
 out.append(entry); print(r['display_name'],entry.get('status'),entry.get('item_count'),flush=True)
 (ROOT/'docs/audit/v0.6.2/evidence/live-network.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')

