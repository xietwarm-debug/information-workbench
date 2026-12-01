import os,sys,json,time,gzip,tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime,timezone
ROOT=Path('E:\\Work\\Knowledge-OS\\information-workbench-final-audit');sys.path.insert(0,str(ROOT/'backend'))
DB=Path(tempfile.mkdtemp(prefix='security-',dir=ROOT/'.audit-runtime'))/'experiment.db'
os.environ['IW_DB_PATH']=str(DB);os.environ['IW_REGISTRY_JS_RENDER']='false'
import httpx
from app.registry import fetch,guards,admission,probe_service
from app.registry.adapters import js_render
from app.registry.adapters.base import AdapterContext,AdapterResult
from app.registry.models import RegistrySource,Organization,ProbeRun
from app.db import Base,engine,session_scope
from app.api.registry import patch_source
from app.scheduler import registry_runner
from app.models import Subscription
Base.metadata.create_all(engine)
results={'baseline':'f3d34c646bf8a27228acab6445b8a117c672a6ea','database':str(DB),'method':'isolated SQLite, mock network transport, production services; no external attacks'}
class Counter:
 def __init__(self,limit=999):self.used=0;self.limit=limit
 def take(self,n=1):
  if self.used+n>self.limit:raise fetch.BudgetExhausted('daily',self.limit)
  self.used+=n
 def exhausted(self):return self.used>=self.limit
 @property
 def remaining(self):return self.limit-self.used
 def snapshot(self):return {'used':self.used,'limit':self.limit}
class Stream(httpx.SyncByteStream):
 def __init__(self,data,delay=0):self.data=data;self.consumed=0;self.delay=delay
 def __iter__(self):
  for b in self.data:
   if self.delay:time.sleep(self.delay)
   self.consumed+=len(b);yield b
DNS=lambda u:fetch.DNSResult('example.com',True,['93.184.216.34'])
results['headers']=[]
for label,location in [('same','https://origin.example/next'),('cross','https://other.example/next'),('downgrade','http://origin.example/next')]:
 calls=[]
 def handler(req):
  calls.append({'host':req.headers.get('host'),'authorization':req.headers.get('Authorization'),'custom':req.headers.get('X-Private-Credential')})
  return httpx.Response(302,headers={'location':location},stream=Stream([])) if len(calls)==1 else httpx.Response(200,stream=Stream([b'ok']))
 c=fetch.HttpClient(sleep=False,retries=0)
 with patch.object(fetch,'assert_safe_url',DNS),patch.object(c,'_client',lambda pin:httpx.Client(transport=httpx.MockTransport(handler))):
  out=c.get('https://origin.example/start',extra_headers={'Authorization':'Bearer AUDIT_FAKE','X-Private-Credential':'opaque-fake'})
 results['headers'].append({'case':label,'calls':calls,'ok':out.ok})
results['bounded']=[]
for status,enc,payload in [(200,'', [b'x'*4096]*8),(404,'',[b'x'*4096]*8),(500,'gzip',[gzip.compress(b'x'*100000)])]:
 stream=Stream(payload);c=fetch.HttpClient(sleep=False,retries=0,max_bytes=1024)
 with patch.object(fetch,'assert_safe_url',DNS),patch.object(c,'_client',lambda pin:httpx.Client(transport=httpx.MockTransport(lambda req:httpx.Response(status,headers={'content-encoding':enc},stream=stream)))):
  out=c.get('https://origin.example/body')
 results['bounded'].append({'status':status,'encoding':enc,'consumed':stream.consumed,'stored':len(out.content),'truncated':out.truncated})
rendered=[];ctx=AdapterContext(source_id='audit',endpoint_url='http://127.0.0.1/private',config={'enabled':True},http=fetch.HttpClient(),budget=fetch.RequestBudget(1))
with patch.object(js_render,'playwright_available',lambda:True),patch.object(js_render,'render',lambda u,**kw:rendered.append(u)):
 out=js_render.ADAPTER.collect(ctx)
results['js_disabled']={'render_called':rendered,'reason':out.reason_code,'direct':js_render.render('http://127.0.0.1/private').as_dict()}
results['request_budget']=[]
for limit in (1,3):
 calls=[];daily=Counter();budget=fetch.RequestBudget(limit);c=fetch.HttpClient(sleep=False,retries=0,daily=daily,budget=budget)
 def handler(req):
  calls.append(str(req.url));return httpx.Response(302,headers={'location':'https://origin.example/next'},stream=Stream([])) if len(calls)<3 else httpx.Response(200,stream=Stream([b'ok']))
 with patch.object(fetch,'assert_safe_url',DNS),patch.object(c,'_client',lambda pin:httpx.Client(transport=httpx.MockTransport(handler))):out=c.get('https://origin.example/start')
 results['request_budget'].append({'limit':limit,'calls':len(calls),'per_source_used':budget.used,'daily_used':daily.used,'reason':out.reason_code,'ok':out.ok})
with session_scope() as db:
 db.add(Organization(organization_id='org_audit',display_name='Audit organization',canonical_domain='example.com',independence_key='org_audit'));db.flush()
 for sid in ['candidate','good','mutate','probe','physical','legacy']:
  db.add(RegistrySource(source_id='audit_'+sid,organization_id='org_audit',publisher_key='pub_audit',independence_key='org_audit',publisher_role='primary',display_name=sid,endpoint='https://example.com/'+sid,endpoint_url_key='https://example.com/'+sid,endpoint_kind='rss',status='candidate' if sid=='candidate' else 'verified',quality_score=80,quality_tier='A',access_mode='open',enabled=False))
 db.flush()
 for sid in ['good','mutate']:
  db.add(ProbeRun(probe_id='probe_'+sid,source_id='audit_'+sid,tested_at=datetime.now(timezone.utc).replace(tzinfo=None),sample_obtained=True,sample_parsed=True,observed_format='rss',text_chars=600,record={'configuration_fingerprint':admission.configuration_fingerprint(db.get(RegistrySource,'audit_'+sid))}))
def response(out):return out if isinstance(out,dict) else {'status_code':out.status_code,'body':json.loads(out.body)}
results['admission']={}
results['admission']['candidate']=response(patch_source('audit_candidate',{'enabled':True}))
results['admission']['positive']=response(patch_source('audit_good',{'enabled':True}))
results['admission']['same_request_mutation']=response(patch_source('audit_mutate',{'enabled':True,'publisher_role':'index','legal':{'robots_status':'disallowed'}}))
with session_scope() as db:
 results['admission']['mutation_postcheck']=admission.admit(db,'audit_mutate',actor='audit',reason='verify').as_dict()
 results['admission']['mutation_stored_enabled']=db.get(RegistrySource,'audit_mutate').enabled
# Physical enabled=1 models pre-existing migrated state, not ordinary API exploit.
with session_scope() as db:
 row=db.get(RegistrySource,'audit_physical');row.enabled=True;row.status='active';row.quality_score=0
class Dummy:
 adapter_name='audit';kind='feed'
 def collect(self,ctx):return AdapterResult(ok=True,items=[])
with patch.object(registry_runner.adapters,'resolve_adapter',lambda *a,**kw:Dummy()):
 results['physical_execution']=registry_runner.execute_source('audit_physical',daily=Counter())
 patch_source('audit_physical',{'enabled':False})
 results['paused_execution']=registry_runner.execute_source('audit_physical',daily=Counter())
# Probe production orchestration, endpoint returns two redirects; limit=2 should cover robots+first endpoint only.
feed=b'<rss version="2.0"><channel><title>Audit</title><item><title>Audit sample</title><link>https://example.com/item</link><pubDate>Mon, 30 Nov 2026 01:00:00 GMT</pubDate></item></channel></rss>'
calls=[];daily=Counter();c=fetch.HttpClient(sleep=False,retries=0,daily=daily)
def handler(req):
 path=req.url.path;calls.append(path)
 if path=='/robots.txt':return httpx.Response(200,stream=Stream([b'User-agent: *\nAllow: /']))
 if path=='/probe':return httpx.Response(302,headers={'location':'https://example.com/next'},stream=Stream([]))
 if path=='/next':return httpx.Response(302,headers={'location':'https://example.com/final'},stream=Stream([]))
 return httpx.Response(200,headers={'content-type':'application/rss+xml'},stream=Stream([feed]))
with patch.object(fetch,'assert_safe_url',DNS),patch.object(probe_service,'resolve_host',DNS),patch.object(c,'_client',lambda pin:httpx.Client(transport=httpx.MockTransport(handler))):
 out=probe_service.probe_source('audit_probe',http=c,daily=daily,requests_budget=2,detail=False,force=True,store_record=False)
results['probe_budget']={'calls':calls,'daily_used':daily.used,'declared_budget':2,'recorded_used':out['result'].get('requests_used'),'failure':out['result'].get('failure')}
OUT=ROOT/'docs/audit/v0.6.3-final/evidence/original-retest/legacy_pause_raw.json';OUT.write_text(json.dumps(results,ensure_ascii=False,indent=2,default=str),encoding='utf8');print(json.dumps(results,ensure_ascii=False,indent=2,default=str))
# Legacy forwarding uses real run_one -> RssCollector -> legacy Fetcher with only transport replaced.
from app.registry.ingest_bridge import ensure_legacy_triple
from app.collectors import http as legacy_http
with session_scope() as db:
 row=db.get(RegistrySource,'audit_legacy');row.request_budget_per_run=3
 db.add(ProbeRun(probe_id='probe_legacy',source_id=row.source_id,tested_at=datetime.now(timezone.utc).replace(tzinfo=None),sample_obtained=True,sample_parsed=True,observed_format='rss',text_chars=600,record={'configuration_fingerprint':admission.configuration_fingerprint(row)}));db.flush()
 assert admission.enable_source(db,row.source_id,actor='audit',reason='positive fixture with current bound evidence').ok
 ids=ensure_legacy_triple(db,row);db.add(Subscription(ep_id=ids[2],enabled=True,collector='rss'))
legacy_calls=[];zero_daily=Counter(5)
def legacy_handler(req):
 legacy_calls.append(str(req.url))
 if len(legacy_calls)==1:
  patch_source('audit_legacy',{'enabled':False})
  return httpx.Response(302,headers={'location':'https://example.com/legacy-next'},stream=Stream([]))
 return httpx.Response(304,stream=Stream([]))
with patch.object(fetch,'assert_safe_url',DNS),patch.object(fetch.HttpClient,'_client',lambda self,pin:httpx.Client(transport=httpx.MockTransport(legacy_handler))):
 out=registry_runner.execute_source('audit_legacy',daily=zero_daily)
results['legacy_forwarding']={'calls':legacy_calls,'daily_limit':5,'daily_used':zero_daily.used,'per_source_limit':3,'paused_after_first_request':True,'outcome':out}
# Ordinary collect shares per-source accounting across redirect; same-process pause blocks second attempt.
with session_scope() as db:
 row=db.get(RegistrySource,'audit_good');row.request_budget_per_run=2
calls=[]
def handler(req):
 calls.append(str(req.url))
 if len(calls)==1:
  patch_source('audit_good',{'enabled':False})
  return httpx.Response(302,headers={'location':'https://example.com/good-next'},stream=Stream([]))
 return httpx.Response(200,headers={'content-type':'application/rss+xml'},stream=Stream([feed]))
with patch.object(fetch,'assert_safe_url',DNS),patch.object(fetch.HttpClient,'_client',lambda self,pin:httpx.Client(transport=httpx.MockTransport(handler))):
 out=registry_runner.execute_source('audit_good',daily=Counter())
results['native_midflight_pause']={'calls':calls,'outcome':out}
OUT.write_text(json.dumps(results,ensure_ascii=False,indent=2,default=str),encoding='utf8');print(json.dumps({k:results[k] for k in ['legacy_forwarding','native_midflight_pause']},ensure_ascii=False,indent=2,default=str))
from app.registry import health_service
claimed=health_service.claim_due(20,worker_id='codex-audit')
executed=[]
class TrackAdapter:
 adapter_name='audit';kind='feed'
 def collect(self,ctx):executed.append(ctx.source_id);return AdapterResult(ok=True,items=[])
with patch.object(registry_runner.adapters,'resolve_adapter',lambda *a,**kw:TrackAdapter()):
 mutation_out=registry_runner.execute_source('audit_mutate',daily=Counter())
results['supported_patch_to_scheduler']={'claimed':claimed,'executed':executed,'outcome':mutation_out,'note':'Only the ordinary patch_source API enabled/mutated this source; no raw enabled write for audit_mutate.'}
OUT.write_text(json.dumps(results,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps(results['supported_patch_to_scheduler'],indent=2))
