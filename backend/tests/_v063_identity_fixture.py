"""Explicit governed identity for tests whose premise is known publishers."""
import uuid
from app.db import session_scope
from app.models import Article
from app.registry.models import Organization, RegistrySource

def known_source(article_ids, *, organization_id=None):
    sid='fixture_'+uuid.uuid4().hex[:18];oid=organization_id or sid
    with session_scope() as s:
        if not s.get(Organization,oid):
            s.add(Organization(organization_id=oid,display_name='Verified test institution',canonical_domain='fixture.example',independence_key=oid));s.flush()
        s.add(RegistrySource(source_id=sid,organization_id=oid,publisher_key=sid,publisher_name='Verified test institution',display_name=sid,
            endpoint='https://fixture.example/'+sid,endpoint_url_key=sid,endpoint_kind='rss',
            publisher_role='primary',role='primary',independence_key=oid,status='verified',enabled=False))
        s.flush()
        for aid in article_ids:
            a=s.get(Article,aid);a.source_metadata={**(a.source_metadata or {}),'registry_source_id':sid}
    return sid
