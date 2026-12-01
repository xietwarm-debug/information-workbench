import uuid
from datetime import datetime, timedelta
from app.db import session_scope
from app.models import Article, Publisher

def test_unknown_and_primary_filter_before_pagination(client,db):
    pid='ui'+uuid.uuid4().hex[:10]
    with session_scope() as s:
        s.add(Publisher(pub_id=pid,name='Controlled API fixture'));s.flush()
        for i in range(1105):
            s.add(Article(pub_id=pid,original_url='https://example.org/'+pid+'/'+str(i),
                original_title='Controlled '+str(i),primary_domain=None if i<105 else '信息技术与人工智能',
                secondary_domains='经济、金融与资本市场',clean_content='Abstract '*100,
                content_grade='SUMMARY',extraction_status='partial',time_state='NEW',
                published_at=datetime(2026,1,1)+timedelta(minutes=i)))
    url='/api/v1/articles'
    params={'pub_id':pid,'domain':'__UNKNOWN__','size':40,'quality':'all','material_view':'all'}
    ids=[]
    for page in (1,2,3):
        r=client.get(url,params={**params,'page':page});assert r.status_code==200,r.text
        data=r.json();assert data['total']==105
        ids.extend(x['article_id'] for x in data['items'])
        assert all(x['content_grade']=='SUMMARY' for x in data['items'])
    assert len(ids)==len(set(ids))==105
    r=client.get(url,params={'pub_id':pid,'domain':'经济、金融与资本市场','domain_scope':'primary','quality':'all'})
    assert r.json()['total']==0
    r=client.get(url,params={'pub_id':pid,'domain':'信息技术与人工智能','domain_scope':'primary','quality':'all','size':40})
    assert r.json()['total']==1000 and len(r.json()['items'])==40

def test_reanalysis_does_not_duplicate_pagination(client,db):
    from app.models import ArticleAnalysis
    pid='ui'+uuid.uuid4().hex[:10]
    with session_scope() as s:
        s.add(Publisher(pub_id=pid,name='Repeated analysis'));s.flush()
        a=Article(pub_id=pid,original_url='https://example.org/'+pid,original_title='one material',clean_content='Abstract',content_grade='SUMMARY')
        s.add(a);s.flush();aid=a.article_id
        s.add_all([ArticleAnalysis(article_id=aid,analyzed_at=datetime(2026,1,1)),
                   ArticleAnalysis(article_id=aid,analyzed_at=datetime(2026,1,2))])
    response=client.get('/api/v1/articles',params={'pub_id':pid,'size':1,'material_view':'all'})
    assert response.status_code==200,response.text
    assert response.json()['total']==1
    assert response.json()['items'][0]['article_id']==aid
    assert client.get('/api/v1/articles',params={'pub_id':pid,'size':1,'page':2}).json()['items']==[]
