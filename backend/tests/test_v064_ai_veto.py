import httpx
import pytest
import os
import subprocess
import sys
from pathlib import Path
from app.config import settings
from app.services import settings_service
from app.analysis import client


@pytest.mark.parametrize('forced,preferred,key,expected', [
    (True, True, 'synthetic', False), (True, False, 'synthetic', False),
    (False, False, 'synthetic', False), (False, True, '', False),
    (False, True, 'synthetic', True),
])
def test_deployment_veto_matrix(db, monkeypatch, forced, preferred, key, expected):
    monkeypatch.setattr(settings, 'ai_force_disabled', forced)
    monkeypatch.setattr(settings, 'ai_api_key', key)
    monkeypatch.setattr(settings_service, 'get', lambda *_: {'enabled': preferred})
    cfg = settings_service.ai_runtime_config()
    assert cfg['enabled'] is expected
    assert cfg['requested_enabled'] is preferred
    assert cfg['deployment_forced_disabled'] is forced


def test_veto_blocks_actual_call_even_with_key(db, monkeypatch):
    monkeypatch.setattr(settings, 'ai_force_disabled', True)
    monkeypatch.setattr(settings, 'ai_api_key', 'synthetic')
    monkeypatch.setattr(settings_service, 'get', lambda *_: {'enabled': True})
    calls = []
    monkeypatch.setattr(client.httpx, 'Client', lambda *a, **k: calls.append(1))
    with pytest.raises(client.AiNotConfigured, match='AI_DEPLOYMENT_DISABLED'):
        client.chat_json('classify', 'system', 'input')
    assert calls == []


def test_settings_api_cannot_override_deployment_veto(client, monkeypatch):
    monkeypatch.setattr(settings, 'ai_force_disabled', True)
    monkeypatch.setattr(settings, 'ai_api_key', 'synthetic')
    original = settings_service.get('ai', {})
    try:
        response = client.put('/api/v1/settings', json={'ai': {'enabled': True}})
        assert response.status_code == 200
        result = client.get('/api/v1/settings').json()
        assert result['settings']['ai']['enabled'] is True
        assert result['ai']['deployment_forced_disabled'] is True
        assert result['ai']['enabled'] is False
    finally:
        settings_service.set_many({'ai': original})


def test_enabled_model_path_uses_mock_transport(db, monkeypatch):
    monkeypatch.setattr(settings, 'ai_force_disabled', False)
    monkeypatch.setattr(settings, 'ai_api_key', 'synthetic')
    monkeypatch.setattr(settings_service, 'get', lambda *_: {'enabled': True})
    monkeypatch.setattr(client, '_today_usage_full', lambda: (0, 0, 0))
    monkeypatch.setattr(client, '_log', lambda *a, **k: None)
    monkeypatch.setattr(client.governor, 'acquire_slot', lambda **k: (True, ''))
    monkeypatch.setattr(client.governor, 'release_slot', lambda *a: None)
    monkeypatch.setattr(client.governor, 'record_result', lambda **k: None)
    calls = []
    monkeypatch.setattr(settings, 'ai_base_url', 'http://127.0.0.1:9/v1')
    real_client = httpx.Client

    def reply(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={'choices': [{'message': {'content': '{"ok": true}'}}]})
    monkeypatch.setattr(client.httpx, 'Client', lambda **kw: real_client(
        transport=httpx.MockTransport(reply), **kw))
    assert client.chat_json('classify', 'system', 'input')['data'] == {'ok': True}
    assert calls == ['/v1/chat/completions']


@pytest.mark.parametrize('setting,expected', [('false', 'True'), ('true', 'False'), (None, 'False')])
def test_deployment_setting_is_read_at_restart(db, setting, expected):
    env = os.environ.copy()
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[1])
    if setting is None:
        env.pop('IW_AI_ENABLED', None)
    else:
        env['IW_AI_ENABLED'] = setting
    result = subprocess.check_output([sys.executable, '-c',
        'from app.config import settings; print(settings.ai_force_disabled)'], env=env, text=True)
    assert result.strip() == expected


def test_retry_rechecks_veto_before_network(db, monkeypatch):
    monkeypatch.setattr(settings, 'ai_force_disabled', False)
    monkeypatch.setattr(settings, 'ai_api_key', 'synthetic')
    monkeypatch.setattr(settings_service, 'get', lambda *_: {'enabled': True})
    monkeypatch.setattr(client, '_today_usage_full', lambda: (0, 0, 0))
    monkeypatch.setattr(client, '_log', lambda *a, **k: None)
    monkeypatch.setattr(client.governor, 'acquire_slot', lambda **k: (True, ''))
    monkeypatch.setattr(client.governor, 'release_slot', lambda *a: None)
    monkeypatch.setattr(client.governor, 'record_result', lambda **k: None)
    monkeypatch.setattr(client.time, 'sleep', lambda *_: None)
    calls = []
    monkeypatch.setattr(settings, 'ai_base_url', 'http://127.0.0.1:9/v1')
    real_client = httpx.Client

    def reply(request):
        calls.append(request.url.path)
        monkeypatch.setattr(settings, 'ai_force_disabled', True)
        return httpx.Response(429, text='retry')
    monkeypatch.setattr(client.httpx, 'Client', lambda **kw: real_client(
        transport=httpx.MockTransport(reply), **kw))
    with pytest.raises(client.AiNotConfigured, match='AI_DEPLOYMENT_DISABLED'):
        client.chat_json('classify', 'system', 'input')
    assert calls == ['/v1/chat/completions']


def test_restart_with_enabled_database_and_queued_job(tmp_path):
    """A persisted preference and queued work survive process restart."""
    from textwrap import dedent

    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]),
               IW_DATA_DIR=str(tmp_path), IW_DB_PATH=str(tmp_path / 'restart.db'),
               IW_AI_BASE_URL='http://127.0.0.1:9/v1', IW_AI_API_KEY='synthetic',
               IW_SCHEDULER='false', IW_REGISTRY_SCHEDULER='false',
               IW_OPPORTUNITY_ENABLED='false', IW_REGISTRY_JS_RENDER='false')

    def run(code, enabled):
        return subprocess.check_output([sys.executable, '-c', dedent(code)],
                                       env={**env, 'IW_AI_ENABLED': enabled}, text=True)

    run("""
        from app.internal.schema import create_all, ensure_defaults
        from app.db import session_scope
        from app.models import Article
        from app.services.settings_service import set_many
        create_all()
        ensure_defaults()
        set_many({'ai': {'enabled': True}})
        with session_scope() as s:
            s.add(Article(original_url='https://example.invalid/queued'))
    """, 'true')

    result = run("""
        import httpx
        from fastapi.testclient import TestClient
        from app.main import app
        from app.analysis import client, pipeline
        from app.services.settings_service import ai_runtime_config

        requests = []
        def reply(req):
            requests.append(req)
            return httpx.Response(200, json={'choices':[{'message':{'content':'{}'}}]})
        with TestClient(app) as api:
            assert api.put('/api/v1/settings', json={'ai': {'enabled': True}}).status_code == 200
            cfg = ai_runtime_config()
            assert cfg['configured'] and cfg['requested_enabled'] and cfg['deployment_forced_disabled']
            assert not cfg['enabled']
            real_client = httpx.Client
            httpx.Client = lambda **kw: real_client(transport=httpx.MockTransport(reply), **kw)
            assert pipeline.pick_l2_queue(1) == [1]
            job = pipeline._run_queue(1, pipeline.STAGE_BASIC)
            assert job['failed'] == 1 and job['errors'][0]['reason'] == 'AI_DISABLED'
            # Unknown task uses the classify fallback model, explicit model overrides it.
            for task, model in [('classify', None), ('research_report', None), ('score', 'alternate')]:
                try:
                    client.chat_json(task, 'sys', 'input', model=model)
                except client.AiNotConfigured as exc:
                    assert 'AI_DEPLOYMENT_DISABLED' in str(exc)
                else:
                    raise AssertionError('disabled call admitted')
            assert not requests, len(requests)
            print('disabled transport requests:', len(requests))
    """, 'false')
    assert 'disabled transport requests: 0' in result
