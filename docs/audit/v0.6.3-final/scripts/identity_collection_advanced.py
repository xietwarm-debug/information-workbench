import os,sys,json,tempfile,sqlite3
from pathlib import Path
from datetime import datetime
R=Path('E:\\Work\\Knowledge-OS\\information-workbench-final-audit'); O=R/'docs/audit/v0.6.3-final/evidence/original-retest'
T=Path(tempfile.mkdtemp(prefix='iw-v062-audit-'))
os.environ['IW_DB_PATH']=str(T/'isolated.db');os.environ['IW_DATA_DIR']=str(T);os.environ['IW_SCHEDULER']='false'
sys.path[:0]=[str(R/'backend'),str(R/'research/v0.6/source_engineering/src')]
from app.internal.schema import create_all,ensure_defaults,fts_sync
from app.db import session_scope,raw_connect
from app.models import Article,Publisher
from app.research_models import EvidenceDiscovery
from app.signal_models import SignalEvidenceLink
from app.registry.models import Organization,RegistrySource,MaterialLink
from app.registry import fulltext_backfill as ft
from app.registry.ingest_bridge import ingest_items,_prepare_body
from app.registry.adapters.feed import FeedAdapter
from app.registry.adapters.base import AdapterContext
from app.registry.fetch import FetchOutcome,RequestBudget
from app.collectors.base import CollectedItem
from app.events import source_identity as si
from app.signals import detector,opportunity
from sqlalchemy import text
create_all();ensure_defaults();ft.ensure_schema()
out={'scope':'OFFLINE synthetic data + production execution paths; no real network/LLM','db':str(T/'isolated.db')}

# Reference reanchoring, repeat/short/missing and signal evidence consumer.
out['body_changes']=[]
for label,quote,new in [('unique','Long original verified quotation','PREFIX Long original verified quotation tail'),('repeat','Long original verified quotation','Long original verified quotation first. Long original verified quotation second.'),('short','增长10%','Changed text without original short quotation'),('missing','Long original verified quotation','Entirely replaced independent document content')]:
 old='PRE '+quote+' SUFFIX'
 with session_scope() as s:
  a=Article(original_url='https://audit.example/'+label,original_title=label,clean_content=old,extraction_status='partial',time_state='BACKFILL',published_at=datetime(2025,1,1),source_identity='URL:'+label)
  s.add(a);s.flush();aid=a.article_id
  e=EvidenceDiscovery(article_id=aid,raw_quote=quote,snippet=quote,quote_verified=True,char_start=4,char_end=4+len(quote),quote_match_kind='VERBATIM',final_evidence_class='CORROBORATING_EVIDENCE');s.add(e)
  lk=SignalEvidenceLink(signal_id='AUDIT',article_id=aid,quote_snippet=quote,quote_verified=True,char_start=4,char_end=4+len(quote));s.add(lk);s.flush()
  res=ft.apply_fulltext(s,a,content=new,raw_html=None,grade='FULLTEXT',method='audit')
 fts_sync(*res['fts'])
 with session_scope() as s:
  e=s.query(EvidenceDiscovery).filter_by(article_id=aid).one();lk=s.query(SignalEvidenceLink).filter_by(article_id=aid).one();a=s.get(Article,aid)
  result={'case':label,'refs':res['refs'],'evidence':{'verified':e.quote_verified,'kind':e.quote_match_kind,'start':e.char_start,'end':e.char_end,'class':e.final_evidence_class,'matches':a.clean_content[e.char_start:e.char_end]==e.snippet},'signal_link':{'verified':lk.quote_verified,'matches':a.clean_content[lk.char_start:lk.char_end]==lk.quote_snippet},'source_identity':a.source_identity,'time_state':a.time_state,'published':str(a.published_at),'version':dict(s.execute(text('SELECT * FROM article_content_versions WHERE article_id=:a'),{'a':aid}).one()._mapping),'fts_content':s.execute(text('SELECT content FROM articles_fts WHERE article_id=:a'),{'a':aid}).scalar()}
  out['body_changes'].append(result)

# Feed body and summary/detail fallback; no developer fixtures reused.
html='<article><h1>Processor research result</h1>'+''.join('<p>Independent laboratory trial number %d measured memory bandwidth with controlled workloads and reproducible instrumentation. The results describe operating constraints and measured observations.</p>'%i for i in range(9))+'</article>'
class Client:
 def get(self,*a,**kw):return FetchOutcome(ok=True,status=200,requested_url='https://audit.example/feed',content=('<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel><item><title>Processor study</title><link>https://audit.example/feeditem</link><description>Short source summary</description><content:encoded><![CDATA['+html+']]></content:encoded></item></channel></rss>').encode(),content_type='application/rss+xml')
feed=FeedAdapter().collect(AdapterContext(source_id='audit',endpoint_url='https://audit.example/feed',http=Client(),budget=RequestBudget(1)))
calls=[]
def fetch(url):calls.append(url);return html
plan=_prepare_body(feed.items[0],fetch,[1]);out['feed']={'summary':feed.items[0].summary,'content_preserved':bool(feed.items[0].content_html),'grade':plan.grade,'detail_calls':len(calls)}
calls.clear();plan=_prepare_body(CollectedItem(url='https://audit.example/short',title='Processor research',summary='18-character brief'),fetch,[1]);out['short_summary']={'grade':plan.grade,'chars':len(plan.content),'calls':len(calls)}
with session_scope() as s:
 s.add(Organization(canonical_domain='audit.example',organization_id='org_audit',display_name='Audit Lab',independence_key='org_audit'));s.flush()
 s.add(RegistrySource(source_id='src_audit',organization_id='org_audit',publisher_key='pub_audit',publisher_name='Audit Lab',independence_key='org_audit',publisher_role='primary',role='primary',display_name='Audit source',endpoint='https://audit.example/feed',endpoint_url_key='//audit.example/feed/',endpoint_kind='rss',adapter='feed_default',adapter_config={},status='verified',enabled=False))
items=[CollectedItem(url='https://audit.example/item'+str(i),title='Processor independent study '+str(i)) for i in range(3)]
out['rounds']=[]
for i in range(5):
 calls.clear();stats=ingest_items('src_audit',items,detail_fetcher=fetch,max_detail_fetches=1,run_id='audit-'+str(i));out['rounds'].append({'calls':list(calls),'stats':stats})

out['forecast_binding']={q:opportunity.sanitize_qualitative_text(q) for q in ['Annual revenue will reach $500 million.','According to our invented report, annual revenue will reach $500 million.','Source: hallucination, ROI will be 99%.','The audited 2024 annual report recorded revenue of $10 million.']}

# Same legacy publisher, explicit per-article source metadata and material link: event vs detector entropy.
with session_scope() as s:
 s.add(Publisher(pub_id='shared_audit',name='Platform legacy publisher'));s.flush()
 for i in [1,2]:
  oid='org_ind'+str(i);sid='src_ind'+str(i)
  s.add(Organization(canonical_domain='audit.example',organization_id=oid,display_name=oid,independence_key=oid));s.flush()
  s.add(RegistrySource(source_id=sid,organization_id=oid,publisher_key='pub_ind'+str(i),publisher_name=oid,independence_key=oid,publisher_role='primary',role='primary',legacy_pub_id='shared_audit',display_name=sid,endpoint='https://audit.example/ind'+str(i),endpoint_url_key='//audit.example/ind'+str(i),endpoint_kind='rss',enabled=False));s.flush()
 aids=[]
 for i in range(6):
  sid='src_ind'+str(i%2+1)
  a=Article(pub_id='shared_audit',original_url='https://audit.example/ind-article'+str(i),original_title='Coding agents independent experiment '+str(i),clean_content='Coding agents independent experiment %d measures reproducible changes in repository sandbox isolation and documents independent results.'%i,source_identity='URL:independent'+str(i),source_metadata={'registry_source_id':sid},source_tier='L1',value_tier='A',primary_domain='信息技术与人工智能',content_kind='TECH',published_at=datetime(2026,11,29),collected_at=datetime(2026,11,29),time_state='NEW',discovery_method='SUBSCRIPTION');s.add(a);s.flush();aids.append(a.article_id)
  s.add(MaterialLink(material_key=a.source_identity,source_id=sid,article_id=a.article_id,link_kind='exact',is_primary_material=True))
 s.flush();out['independence_count']=si.count_independent_detail(aids,session=s)
out['entropy_path']=detector.detect_candidates(as_of=datetime(2026,11,30))
unknown_ids=[]
with session_scope() as s:
 for i in range(6):
  pid='unknown'+str(i);s.add(Publisher(pub_id=pid,name='Unverified publisher '+str(i)));s.flush()
  a=Article(pub_id=pid,original_url='https://unknown'+str(i)+'.example/a',original_title='Coding agents sandbox experiment '+str(i),clean_content='Coding agents reproducible independent sandbox experiment '+str(i)+' measures new repository automation and safety results.',source_identity='URL:unknown'+str(i),source_tier='L1',value_tier='A',primary_domain='信息技术与人工智能',content_kind='TECH',published_at=datetime(2026,11,29),collected_at=datetime(2026,11,29),time_state='NEW',discovery_method='SUBSCRIPTION');s.add(a);s.flush();unknown_ids.append(a.article_id)
 s.flush();out['unknown_identity_count']=si.count_independent_detail(unknown_ids,session=s)
out['unknown_identity_detection']=detector.detect_candidates(as_of=datetime(2026,11,30))
(O/'identity_collection_advanced.json').write_text(json.dumps(out,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
print(json.dumps({'body_changes':[{k:v for k,v in c.items() if k not in ('version','fts_content')} for c in out['body_changes']],'feed':out['feed'],'summary':out['short_summary'],'round_calls':[len(r['calls']) for r in out['rounds']],'forecast_binding':out['forecast_binding'],'independent':out['independence_count']['independent_source_count'],'candidates':len(out['entropy_path']['candidates']),'suppressed':out['entropy_path']['suppressed_examples']},ensure_ascii=False,indent=2))


