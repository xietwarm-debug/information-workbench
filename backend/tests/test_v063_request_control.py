import pytest
from app.registry import fetch
from _v06_local_server import LocalServer

def test_probe_timestamps_preserve_utc():
    from datetime import datetime, timezone, timedelta
    from app.registry.service import parse_dt
    expected=datetime(2026,12,1,3,0)
    assert parse_dt('2026-12-01T03:00:00Z')==expected
    assert parse_dt('2026-12-01T11:00:00+08:00')==expected
    assert parse_dt(datetime(2026,12,1,11,tzinfo=timezone(timedelta(hours=8))))==expected

@pytest.fixture
def server(monkeypatch):
    srv=LocalServer().start()
    real=fetch.assert_safe_url
    monkeypatch.setattr(fetch,"assert_safe_url",lambda u: fetch.DNSResult("127.0.0.1",True,["127.0.0.1"]) if u.startswith(srv.url("/")) else real(u))
    yield srv
    srv.stop()

@pytest.mark.parametrize("daily_limit,source_limit,expected",[(0,3,0),(3,1,1),(3,3,3)])
def test_server_hits_equal_actual_budget(server,daily_limit,source_limit,expected):
    daily=fetch.DailyRequestBudget(daily_limit,persist=False)
    budget=fetch.RequestBudget(source_limit)
    c=fetch.HttpClient(daily=daily,budget=budget,sleep=False,retries=0)
    url=server.url("/redirect?to=/redirect?to=/feed.xml")
    before=server.hits("/")
    c.get(url)
    assert server.hits("/")-before==expected
    assert c.stats["attempts"]==budget.used==daily.used==expected

def test_cancel_check_error_fails_closed(server):
    def fail():raise RuntimeError("check unavailable")
    c=fetch.HttpClient(daily=fetch.DailyRequestBudget(3,persist=False),budget=fetch.RequestBudget(3),cancel_check=fail,sleep=False)
    before=server.hits("/")
    out=c.get(server.url("/feed.xml"))
    assert out.error_type=="CANCELLED"
    assert server.hits("/")==before
    assert c.budget.used==0


def test_retry_hits_and_cancel_after_first_response(server):
    daily=fetch.DailyRequestBudget(5,persist=False)
    budget=fetch.RequestBudget(5)
    c=fetch.HttpClient(daily=daily,budget=budget,sleep=False,retries=2)
    before=server.hits("/broken")
    out=c.get(server.url("/broken"))
    assert server.hits("/broken")-before==out.attempts==c.stats["attempts"]==budget.used==daily.used==3
    before=server.hits("/broken")
    c2=fetch.HttpClient(daily=fetch.DailyRequestBudget(5,persist=False),budget=fetch.RequestBudget(5),
        sleep=False,retries=2,cancel_check=lambda:server.hits("/broken")>before)
    out=c2.get(server.url("/broken"))
    assert out.error_type=="CANCELLED"
    assert server.hits("/broken")-before==out.attempts==c2.budget.used==1


@pytest.fixture
def source(db,server):
    import uuid
    from app.db import session_scope
    from app.registry.models import Organization,RegistrySource
    from sqlalchemy import text
    sid="request_"+uuid.uuid4().hex[:12]
    with session_scope() as s:
        s.add(Organization(organization_id=sid,display_name=sid,canonical_domain="fixture.example",independence_key=sid))
        s.flush()
        s.add(RegistrySource(source_id=sid,organization_id=sid,publisher_key=sid,publisher_name=sid,
            display_name=sid,endpoint=server.url("/redirect?to=/redirect?to=/feed.xml"),endpoint_url_key=sid,
            endpoint_kind="rss",adapter="feed_default",publisher_role="primary",role="primary",
            independence_key=sid,access_mode="open",quality_score=80,quality_tier="B",
            status="verified",enabled=False,request_budget_per_run=6))
    yield sid
    from app.registry.health_service import _ensure_drift_table
    _ensure_drift_table()
    with session_scope() as s:
        for table in ("probe_issues","probe_runs","source_health","source_status_history","source_drift_events"):
            s.execute(text("DELETE FROM "+table+" WHERE source_id=:sid"),{"sid":sid})
        s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"),{"sid":sid})
        s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"),{"sid":sid})
        s.execute(text("DELETE FROM organizations WHERE organization_id=:sid"),{"sid":sid})


def test_production_probe_counts_robots_and_multihop_then_admits(server,source):
    from app.registry import probe_service,admission
    from app.registry.models import RegistrySource
    from app.db import session_scope
    daily=fetch.DailyRequestBudget(4,persist=False)
    before=server.hits("/")
    result=probe_service.probe_source(source,force=True,detail=False,requests_budget=4,daily=daily)
    assert result["result"]["levels"]["sample_parsed"],result
    assert server.hits("/")-before==daily.used==result["result"]["attempts"]==4
    with session_scope() as s:
        row=s.get(RegistrySource,source)
        assert row.etag is None and row.last_modified is None, 'Probe must not advance collection validators'
        assert result["result"]["configuration_fingerprint"]==admission.configuration_fingerprint(row)
        decision=admission.enable_source(s,source,actor="test",reason="actual controlled probe")
        assert decision.ok,decision.as_dict()
    assert admission.execution_check(source).allowed


def test_probe_cannot_bless_concurrent_configuration_change(server,source,monkeypatch):
    from app.registry import probe_service,admission
    from app.registry.models import RegistrySource
    from app.db import session_scope
    original=probe_service._apply_outcome
    def change_before_apply(sid,record,**kwargs):
        with session_scope() as s:
            s.get(RegistrySource,sid).adapter_config={"changed_during_probe":True}
        return original(sid,record,**kwargs)
    monkeypatch.setattr(probe_service,"_apply_outcome",change_before_apply)
    result=probe_service.probe_source(source,force=True,detail=False,requests_budget=4,
        daily=fetch.DailyRequestBudget(4,persist=False))
    assert result["result"]["failure"]["reason"]=="PROBE_CONFIG_MISMATCH"
    with session_scope() as s:
        decision=admission.enable_source(s,source,actor="test",reason="must refuse stale probe")
        assert not decision.ok
    assert not admission.execution_check(source).allowed


def test_legacy_fetch_scope_pause_after_first_request(server,source):
    from app.registry import admission
    from app.registry.models import RegistrySource
    from app.db import session_scope
    from app.collectors.http import request_scope,fetcher,FetchError
    from app.api.registry import patch_source
    from _v063_admitted_fixture import admit_fixture
    with session_scope() as s:
        row=s.get(RegistrySource,source)
        admit_fixture(s,row)
        fp=admission.configuration_fingerprint(row)
    ctx=fetch.RequestContext(source_id=source,admission_fingerprint=fp,budget=fetch.RequestBudget(5),
        daily=fetch.DailyRequestBudget(5,persist=False),
        cancel_check=lambda:not admission.execution_check(source,expected_fingerprint=fp).allowed)
    before=server.hits("/")
    with request_scope(ctx) as client:
        assert fetcher().get(server.url("/feed.xml")).status==200
        patch_source(source,{"enabled":False,"reason":"pause after completed legacy request"})
        with pytest.raises(FetchError):
            fetcher().get(server.url("/html/article.html"))
        assert client.stats["attempts"]==ctx.budget.used==ctx.daily.used==1
    assert server.hits("/")-before==1
