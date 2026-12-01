"""Final-state PATCH and configuration-bound execution regressions."""
import uuid
from datetime import datetime, timezone
from app.db import session_scope
from app.registry import admission, service, health_service
from app.registry.models import RegistrySource, ProbeRun

def source(db):
    sid='v063_'+uuid.uuid4().hex[:16]
    with session_scope() as s:
        org=service.ensure_organization(s,organization_id=sid,display_name='Audit lab',endpoint='https://example.org')
        row=RegistrySource(source_id=sid,organization_id=org.organization_id,publisher_name='Audit lab',
            publisher_key=sid,independence_key=sid,publisher_role='primary',role='primary',display_name=sid,
            endpoint='https://example.org/'+sid,endpoint_url_key=sid,endpoint_kind='rss',adapter='feed_default',
            status='verified',enabled=False,quality_score=90,quality_tier='A',access_mode='open',legal={'robots_status':'allowed'})
        s.add(row);s.flush()
        s.add(ProbeRun(probe_id=sid,source_id=sid,tested_at=datetime.now(timezone.utc).replace(tzinfo=None),
            sample_obtained=True,sample_parsed=True,text_chars=1200,observed_format='rss',
            record={'configuration_fingerprint':admission.configuration_fingerprint(row)}))
    return sid

def test_final_patch_atomic_and_positive(client,db):
    sid=source(db);url='/api/v1/registry/sources/'+sid
    r=client.patch(url,json={'enabled':True,'publisher_role':'index','legal':{'robots_status':'disallowed'}})
    assert r.status_code==422,r.text
    with session_scope() as s:
        row=s.get(RegistrySource,sid)
        assert not row.enabled and row.publisher_role=='primary'
    assert not admission.execution_check(sid).allowed
    r=client.patch(url,json={'enabled':True});assert r.status_code==200,r.text
    assert admission.execution_check(sid).allowed
    r=client.patch(url,json={'adapter_config':{'changed':True}});assert r.status_code==422,r.text
    assert admission.execution_check(sid).allowed # rejected change rolled back
    r=client.patch(url,json={'enabled':False});assert r.status_code==200,r.text
    assert not admission.execution_check(sid).allowed

def test_physical_enabled_without_receipt_not_schedulable(db):
    sid=source(db)
    with session_scope() as s:
        row=s.get(RegistrySource,sid);row.enabled=True;row.status='active'
    assert not admission.execution_check(sid).allowed
    assert sid not in [r.source_id for r in health_service._due_candidates(datetime.now(timezone.utc).replace(tzinfo=None))]

def test_endpoint_change_invalidates_receipt(db):
    sid=source(db)
    with session_scope() as s:
        assert admission.enable_source(s,sid,actor='test',reason='legitimate').ok
    assert admission.execution_check(sid).allowed
    # Simulate a changed stored endpoint; no stale receipt may authorize it.
    with session_scope() as s:
        s.get(RegistrySource,sid).endpoint='https://example.org/new-endpoint'
    assert not admission.execution_check(sid).allowed
