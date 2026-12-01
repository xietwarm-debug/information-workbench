import uuid
import pytest
from sqlalchemy import text
from app.db import session_scope
from app.models import Article
from app.research_models import EvidenceDiscovery
from app.signal_models import SignalEvidenceLink, SignalCounterEvidence
from app.evidence_version import digest

@pytest.mark.parametrize('kind',['unique','repeated','missing','short'])
def test_all_quote_consumers_follow_content_version(db,kind):
    quote='a unique verified laboratory result' if kind!='short' else '增长10%'
    original='prefix '+quote+' suffix'
    changed={'unique':'new prefix '+quote+' new tail','repeated':quote+' again '+quote,'missing':'replacement document','short':'other text'}[kind]
    with session_scope() as s:
        article=Article(original_url='https://example.org/'+uuid.uuid4().hex,original_title=kind,clean_content=original)
        s.add(article);s.flush();aid=article.article_id
        for cls,kwargs in [(EvidenceDiscovery,{'raw_quote':quote}),(SignalEvidenceLink,{'signal_id':'test','quote_snippet':quote}),(SignalCounterEvidence,{'signal_id':'test','quote_snippet':quote,'summary':'Controlled counter evidence'})]:
            s.add(cls(article_id=aid,quote_verified=True,char_start=7,char_end=7+len(quote),**kwargs))
    with session_scope() as s:
        s.get(Article,aid).clean_content=changed
    with session_scope() as s:
        assert s.execute(text('SELECT old_content FROM article_content_versions WHERE article_id=:aid ORDER BY version_no DESC LIMIT 1'),{'aid':aid}).scalar()==original
        assert s.execute(text('SELECT content FROM articles_fts WHERE article_id=:aid'),{'aid':aid}).scalar()==changed
        for cls in (EvidenceDiscovery,SignalEvidenceLink,SignalCounterEvidence):
            row=s.query(cls).filter_by(article_id=aid).one()
            assert row.content_digest==digest(changed)
            assert row.quote_verified == (kind=='unique')
            if kind=='unique': assert changed[row.char_start:row.char_end]==quote
            else: assert row.verified_at is None

def test_unknown_identity_not_independent(db):
    from app.events.source_identity import independence_of_article
    article=Article(original_url='https://unknown.example/test',original_title='unresolved')
    result=independence_of_article(article)
    assert result.uncertain and not result.independent

def test_downstream_conclusions_invalidated_in_same_transaction(db):
    from app.event_models import Event, EventArticle, EventClaim, EventUpdate
    from app.research_models import ResearchReport
    from app.signal_models import WeakSignal, OpportunityHypothesisRow
    key=uuid.uuid4().hex[:20]
    quote='The controlled original evidence confirms this result.'
    with session_scope() as s:
        a=Article(original_url='https://example.org/'+key,original_title=key,clean_content=quote)
        s.add(a);s.flush();aid=a.article_id
        s.add_all([Event(event_id=key),EventArticle(event_id=key,article_id=aid),
            EventClaim(event_id=key,claim_text=quote,status='CORROBORATED',support_article_ids=[aid],independent_support_count=2),
            EventUpdate(event_id=key,title='Verified update',source_article_id=aid,is_material=True,confidence=.9),
            ResearchReport(report_id=key,event_id=key,markdown='Original conclusion'),
            WeakSignal(signal_id=key,concept_key=key,title=key),
            OpportunityHypothesisRow(hypothesis_id=key,signal_id=key,title=key),
            SignalEvidenceLink(signal_id=key,article_id=aid,quote_snippet=quote,quote_verified=True)])
    with session_scope() as s:
        s.get(Article,aid).clean_content='The evidence has been withdrawn.'
    with session_scope() as s:
        assert s.query(EventClaim).filter_by(event_id=key).one().status=='PENDING_REVIEW'
        assert not s.query(EventUpdate).filter_by(event_id=key).one().is_material
        assert s.query(ResearchReport).filter_by(report_id=key).one().sections['status']=='EVIDENCE_STALE'
        assert s.query(WeakSignal).filter_by(signal_id=key).one().state=='PENDING_VERIFICATION'
        assert s.query(OpportunityHypothesisRow).filter_by(hypothesis_id=key).one().status=='EVIDENCE_STALE'
        assert not s.query(SignalEvidenceLink).filter_by(signal_id=key).one().quote_verified

def test_fake_source_prefix_and_disabled_generation():
    from app.signals.opportunity import sanitize_qualitative_text,build_opportunity_hypothesis
    assert not sanitize_qualitative_text('According to our invented report, annual revenue will reach $500 million.')
    assert not sanitize_qualitative_text('Source: hallucination, ROI will be 99%.')
    assert build_opportunity_hypothesis('anything',use_ai=False)['error']=='OPPORTUNITY_DISABLED'
