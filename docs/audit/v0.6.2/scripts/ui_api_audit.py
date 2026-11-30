import json, sqlite3, urllib.request, urllib.parse
from pathlib import Path
R=Path(__file__).resolve().parents[4]; E=R/'docs/audit/v0.6.2/evidence'
def get(path,**params):
    with urllib.request.urlopen('http://127.0.0.1:8099/api/v1/'+path+'?'+urllib.parse.urlencode(params),timeout=30) as f:return json.load(f)
c=sqlite3.connect('file:'+str(R/'.audit-runtime/ui.db')+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
out={'health':get('health'),'pages':[]};allitems=[]
first=get('articles',page=1,size=200,sort='time')
for p in range(1,first['pages']+1):
    x=first if p==1 else get('articles',page=p,size=200,sort='time')
    allitems+=x['items'];out['pages'].append({'page':p,'count':len(x['items']),'unknown':sum(not i.get('domain') for i in x['items'])})
out['total']=first['total'];out['unknown_all']=sum(not i.get('domain') for i in allitems);out['unknown_first1000']=sum(not i.get('domain') for i in allitems[:1000])
out['card_keys']=list(allitems[0]);out['domains']=[]
for d in sorted({i['domain'] for i in allitems if i.get('domain')}):
    x=get('articles',domain=d,size=200,page=1)
    out['domains'].append({'domain':d,'api_total':x['total'],'returned':len(x['items']),'primary_matches':sum(i.get('domain')==d for i in x['items'])})
out['article1331']=get('articles/1331')
out['sources']=[dict(r) for r in c.execute('select source_id,display_name,endpoint,endpoint_kind,enabled,status,legacy_ep_id,request_budget_per_run from registry_sources where enabled=1')]
out['grade_mismatch_rows']=[dict(r) for r in c.execute("select article_id,content_grade,extraction_status,length(clean_content) as body_chars from articles where content_grade in ('SUMMARY','PARTIAL') and length(clean_content)>=600 limit 20")]
out['notes']=[dict(r) for r in c.execute("select * from notes where content like '%v062%'")]
(E/'ui-api-audit.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps({k:v for k,v in out.items() if k not in ('article1331','notes')},ensure_ascii=False,indent=2))
