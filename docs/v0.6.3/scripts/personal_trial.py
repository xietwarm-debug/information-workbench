"""Bounded live collection against an explicitly prepared non-production copy."""
import os, sys, json, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[3]
RUN=os.environ.get('IW_TRIAL_RUN','personal-trial')
assert RUN.replace('-','').isalnum()
DB=ROOT/'.audit-runtime'/(RUN+'.db')
assert DB.exists(), 'Prepare a consistent backup and upgrade it first'
sys.path.insert(0,str(ROOT/'backend'))
os.environ.update(IW_DB_PATH=str(DB),IW_DATA_DIR=str(ROOT/'.audit-runtime'),
    IW_SCHEDULER='false',IW_AI_ENABLED='false',IW_REGISTRY_JS_RENDER='false',IW_OPPORTUNITY_ENABLED='false')
from app.db import session_scope
from app.models import Article
from app.registry.models import RegistrySource
from app.registry import admission, probe_service
from app.registry.fetch import DailyRequestBudget
from app.scheduler import registry_runner
from sqlalchemy import select

SELECTED=['src_4rwpphaokciwriid','src_bz6jjorth5qgnumq','src_frwy2iqspql6gaow','src_zk6mtbgkivwdxi24']
OUT=ROOT/'docs/v0.6.3/evidence'/(RUN+'-collection.json')
assert not OUT.exists(), 'Preserve earlier trial evidence; use a new explicit run file'
daily=DailyRequestBudget(limit=24,persist=False)
report={'database':'isolated consistent backup','sources':[],'budget_limit':24}
with session_scope() as s:
    before=set(s.scalars(select(Article.article_id)))
    for row in s.scalars(select(RegistrySource)):
        row.enabled=False
        row.claimed_at=None
        if row.source_id in SELECTED:
            row.max_items=10;row.request_budget_per_run=4;row.next_run_at=None
report['before_count']=len(before)
for sid in SELECTED:
    start=time.monotonic()
    probe=probe_service.probe_source(sid,force=True,detail=True,requests_budget=4,daily=daily,actor='v063-trial')
    with session_scope() as s:
        decision=admission.enable_source(s,sid,actor='v063-trial',reason='bounded personal trial')
    report['sources'].append({'source_id':sid,'probe':probe,'admission':decision.as_dict(),'elapsed_seconds':time.monotonic()-start})
    OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf8')
report['tick']=registry_runner.run_due_sources(limit=len(SELECTED),concurrency=1,deadline_seconds=120,daily=daily,
    tick_budget={'requests_per_source':4,'requests_remaining':daily.remaining})
with session_scope() as s:
    rows=list(s.scalars(select(Article).where(Article.article_id.notin_(before))))
    report['new_articles']=[{'article_id':a.article_id,'url':a.original_url,'title':a.original_title,
        'published_at':str(a.published_at),'collected_at':str(a.collected_at),'content_grade':a.content_grade,
        'content_chars':len(a.clean_content or ''),'source_metadata':a.source_metadata} for a in rows]
report['budget']=daily.snapshot()
OUT.write_text(json.dumps(report,ensure_ascii=False,indent=2,default=str),encoding='utf8')
print(json.dumps({'new_articles':len(report['new_articles']),'budget':report['budget']},ensure_ascii=False))
