import sys,os,json,time,hashlib,xml.etree.ElementTree as ET
from pathlib import Path
R=Path(__file__).resolve().parents[4];sys.path.insert(0,str(R/'backend'));os.environ['IW_DB_PATH']=str(R/'.audit-runtime/r2-network.db')
from app.registry.fetch import HttpClient,RequestBudget
rows=json.loads((R/'research/v0.6.2/round2/data/round2_normalized.json').read_text(encoding='utf8'))
gh=[r for r in rows if any('github.com/' in str(e) and 'releases.atom' in str(e) for e in r['collection_endpoints'])]
oc=next(r for r in rows if r['source_id']=='src_r2_uk_find_a_tender_ocds')
out={'rows':len(rows),'field_counts':sorted({len(r) for r in rows}),'github_atom_records':len(gh),'samples':[]}
for r in [gh[0],oc]:
 endpoints=r['collection_endpoints'];url=next((e for e in endpoints if isinstance(e,str) and ('releases.atom' in e or 'ocdsReleasePackages' in e)),None)
 if not url:out['samples'].append({'source_id':r['source_id'],'endpoints':endpoints,'error':'No string machine endpoint'});continue
 budget=RequestBudget(3);c=HttpClient(retries=0,budget=budget,max_bytes=2000000,total_deadline_s=20,timeout=(5,10));t=time.monotonic();res=c.get(url)
 rec={'source_id':r['source_id'],'endpoint':url,'ok':res.ok,'http_status':res.status,'reason':res.error_type,'requests':c.stats,'bytes':len(res.content),'sha256':hashlib.sha256(res.content).hexdigest(),'elapsed_s':round(time.monotonic()-t,3)}
 if res.ok:
  try:
   if 'releases.atom' in url:
    root=ET.fromstring(res.content);entries=root.findall('{http://www.w3.org/2005/Atom}entry');rec['count']=len(entries);rec['sample']=[{'title':e.findtext('{http://www.w3.org/2005/Atom}title'),'updated':e.findtext('{http://www.w3.org/2005/Atom}updated'),'id':e.findtext('{http://www.w3.org/2005/Atom}id')} for e in entries[:2]]
   else:
    data=json.loads(res.content);rec['keys']=list(data);rec['count']=len(data.get('releases',[]));rec['sample']=data.get('releases',[])[:1];rec['links']=data.get('links')
  except Exception as e:rec['parse_error']=repr(e)
 out['samples'].append(rec)
 if '{iso8601}' in url:
  # A documented template must be instantiated before judging endpoint health.
  expanded=url.replace('{iso8601}','2026-11-27T00%3A00%3A00Z').replace('limit=100','limit=2')
  res2=c.get(expanded);rec2={'source_id':r['source_id'],'endpoint':expanded,'template_instantiated':True,'http_status':res2.status,'ok':res2.ok,'requests_cumulative':c.stats,'bytes':len(res2.content)}
  if res2.ok:
   data=json.loads(res2.content);rec2.update(keys=list(data),count=len(data.get('releases',[])),sample=data.get('releases',[])[:1],links=data.get('links'))
  else:rec2['error']=res2.error_type
  out['samples'].append(rec2)
(R/'docs/audit/v0.6.2/evidence/round2-independent.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf8');print(json.dumps(out,ensure_ascii=False,indent=2,default=str))
