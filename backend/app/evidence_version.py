"""One content-version contract for all persisted quotation consumers."""
import hashlib
import json
from datetime import datetime, timezone
from sqlalchemy import event, inspect, select, text
from sqlalchemy.orm import Session

def digest(body):
    return hashlib.sha256((body or '').encode('utf8')).hexdigest()

def bind(row, body):
    previously_verified = bool(row.quote_verified)
    quote = (getattr(row, 'raw_quote', None) or getattr(row, 'quote_snippet', None) or '').strip()
    count = (body or '').count(quote) if quote else 0
    valid = len(quote) >= 8 and count == 1
    row.content_digest = digest(body)
    row.verification_status = 'CURRENT' if valid else ('AMBIGUOUS' if count > 1 else 'UNVERIFIED')
    row.quote_verified = bool(row.quote_verified and valid)
    row.verified_at = datetime.now(timezone.utc).replace(tzinfo=None) if row.quote_verified else None
    if valid:
        row.char_start = body.index(quote); row.char_end = row.char_start + len(quote)
    else:
        row.char_start = None; row.char_end = None
        if previously_verified:
            if hasattr(row, 'quote_match_kind'): row.quote_match_kind = 'reanchor_ambiguous' if count > 1 else 'reanchor_failed'
            if hasattr(row, 'final_evidence_class'): row.final_evidence_class = 'INSUFFICIENT_EVIDENCE'
            if hasattr(row, 'impact'): row.impact = 'UNVERIFIED'
    return valid

def reanchor_article(session, article_id, body):
    from .research_models import EvidenceDiscovery, ResearchGap, ResearchReport
    from .signal_models import SignalEvidenceLink, SignalCounterEvidence, WeakSignal, OpportunityHypothesisRow
    from .event_models import EventArticle, Event, EventClaim, EventUpdate
    out = {'refs_checked':0,'refs_reanchored':0,'refs_invalidated':0}
    signals=set(); tasks=set()
    for cls in (EvidenceDiscovery,SignalEvidenceLink,SignalCounterEvidence):
        for row in session.scalars(select(cls).where(cls.article_id==article_id)):
            out['refs_checked']+=1
            valid=bind(row,body);out['refs_reanchored' if valid else 'refs_invalidated']+=1
            if getattr(row,'signal_id',None): signals.add(row.signal_id)
            if getattr(row,'task_id',None): tasks.add(row.task_id)
    for signal in session.scalars(select(WeakSignal).where(WeakSignal.signal_id.in_(signals))):
        signal.state='PENDING_VERIFICATION'
    for hypothesis in session.scalars(select(OpportunityHypothesisRow).where(OpportunityHypothesisRow.signal_id.in_(signals))):
        hypothesis.status='EVIDENCE_STALE'
    eids=set(session.scalars(select(EventArticle.event_id).where(EventArticle.article_id==article_id)))
    for e in session.scalars(select(Event).where(Event.event_id.in_(eids))):
        e.review_status='NEEDS_REVIEW';e.verified_evidence_count=0;e.confidence=None
    for claim in session.scalars(select(EventClaim).where(EventClaim.event_id.in_(eids))):
        claim.status='PENDING_REVIEW';claim.independent_support_count=0;claim.confidence=None
    for update in session.scalars(select(EventUpdate).where(EventUpdate.event_id.in_(eids))):
        update.confidence=None
        update.update_type='EVIDENCE_STALE'
        update.is_material=False
    for gap in session.scalars(select(ResearchGap)):
        ids = gap.evidence_article_ids or []
        if isinstance(ids, str):
            try:
                ids = json.loads(ids)
            except (ValueError, TypeError):
                ids = []
        if isinstance(ids, list) and str(article_id) in {str(v) for v in ids}:
            gap.status='OPEN'
    for report in session.scalars(select(ResearchReport)):
        if report.event_id in eids or report.task_id in tasks:
            report.markdown='原始正文已更新；本报告证据需重新核验。';report.sections={'status':'EVIDENCE_STALE'}
    return out

@event.listens_for(Session,'before_flush')
def guard(session, context, instances):
    from .models import Article
    from .research_models import EvidenceDiscovery
    from .signal_models import SignalEvidenceLink, SignalCounterEvidence
    if session.info.get('evidence_guard'): return
    session.info['evidence_guard']=True
    try:
        for obj in list(session.dirty):
            if isinstance(obj,Article) and inspect(obj).attrs.clean_content.history.has_changes():
                from .registry.fulltext_backfill import ensure_schema
                ensure_schema(session)
                history = inspect(obj).attrs.clean_content.history
                previous = history.deleted[0] if history.deleted else session.execute(
                    text('SELECT clean_content FROM articles WHERE article_id=:id'),{'id':obj.article_id}).scalar()
                # apply_fulltext already creates a version; raw ORM changes need
                # the same durable old-body history, in this transaction.
                latest = session.execute(text('SELECT old_content, content_hash_after FROM article_content_versions WHERE article_id=:id ORDER BY version_no DESC LIMIT 1'),{'id':obj.article_id}).first()
                from .processing import dedup
                expected_hashes = {digest(obj.clean_content), dedup.compute_hash(obj.original_title or '', obj.clean_content or '')}
                if not latest or (latest[0] or '') != (previous or '') or latest[1] not in expected_hashes:
                    session.execute(text('INSERT INTO article_content_versions (article_id,version_no,old_content,chars_before,chars_after,content_hash_before,content_hash_after,method,source,created_at) VALUES (:id,(SELECT COALESCE(MAX(version_no),0)+1 FROM article_content_versions WHERE article_id=:id),:old,:before,:after,:hb,:ha,:method,:source,:at)'),
                        {'id':obj.article_id,'old':previous or '', 'before':len(previous or ''),'after':len(obj.clean_content or ''),'hb':digest(previous),'ha':digest(obj.clean_content),'method':'orm_update','source':'version_guard','at':datetime.now(timezone.utc).isoformat()})
                reanchor_article(session,obj.article_id,obj.clean_content or '')
                if session.execute(text("SELECT 1 FROM sqlite_master WHERE name='articles_fts'")).scalar():
                    session.execute(text('DELETE FROM articles_fts WHERE article_id=:id'),{'id':obj.article_id})
                    session.execute(text('INSERT INTO articles_fts(article_id,title,title_zh,summary,content) VALUES (:id,:title,:zh,:summary,:body)'),{'id':obj.article_id,'title':obj.original_title or '', 'zh':obj.title_zh or '', 'summary':obj.summary_zh or '', 'body':(obj.clean_content or '')[:20000]})
        for obj in list(session.new)+list(session.dirty):
            if isinstance(obj,(EvidenceDiscovery,SignalEvidenceLink,SignalCounterEvidence)):
                art=session.get(Article,obj.article_id) if obj.article_id else None
                bind(obj,art.clean_content or '' if art else '')
    finally: session.info.pop('evidence_guard',None)
