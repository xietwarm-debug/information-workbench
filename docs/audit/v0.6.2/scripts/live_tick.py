import os,sys,json,time,sqlite3,threading
from pathlib import Path
R=Path(__file__).resolve().parents[4];sys.path.insert(0,str(R/'backend'))
os.environ.update(IW_DB_PATH=str(R/'.audit-runtime/ui.db'),IW_DATA_DIR=str(R/'.audit-runtime'),IW_SCHEDULER='false',IW_AI_ENABLED='false',IW_REGISTRY_JS_RENDER='false')
from app.db import session_scope
from app.registry.models import RegistrySource
from app.registry import admission,fetch
from app.scheduler import registry_runner
from app.models import Article
from sqlalchemy import select,func
sid='src_4rwpphaokciwriid'
class Daily:
 def __init__(self):self.used=0;self.limit=3;self.lock=threading.Lock()
 def take(self,n=1):
  with self.lock:
   if self.used+n>self.limit:raise fetch.BudgetExhausted('audit',self.limit)
   self.used+=n
 def exhausted(self):return self.used>=self.limit
 @property
 def remaining(self):return self.limit-self.used
 def snapshot(self):return {'used':self.used,'limit':self.limit}
with session_scope() as s:
 row=s.get(RegistrySource,sid);decision=admission.admit(s,sid,actor='audit',reason='bounded live tick')
 out={'source_id':sid,'admission':decision.as_dict(),'before_count':s.scalar(select(func.count()).select_from(Article)),'fixture':'Audit DB only: priority=-100, next_run_at=NULL, max_items=3, request_budget_per_run=3. Other sources unchanged; tick limit 1.'}
 if not decision.ok:
  out['blocked']='Admission refused; did not weaken gate'
 else:
  row.priority_class=-100;row.next_run_at=None;row.claimed_at=None;row.max_items=3;row.request_budget_per_run=3
start=time.monotonic();daily=Daily()
if decision.ok:out['tick']=registry_runner.run_due_sources(limit=1,concurrency=1,deadline_seconds=40,daily=daily,tick_budget={'requests_per_source':3,'requests_remaining':3})
out['elapsed_seconds']=round(time.monotonic()-start,3);out['daily']=daily.snapshot()
with session_scope() as s:
 out['after_count']=s.scalar(select(func.count()).select_from(Article))
 out['latest']=[{'id':a.article_id,'url':a.original_url,'title':a.original_title,'published_at':str(a.published_at),'collected_at':str(a.collected_at),'grade':a.content_grade,'body_chars':len(a.clean_content or '')} for a in s.scalars(select(Article).order_by(Article.article_id.desc()).limit(5))]
(R/'docs/audit/v0.6.2/evidence/live-tick.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps(out,ensure_ascii=False,indent=2,default=str))
