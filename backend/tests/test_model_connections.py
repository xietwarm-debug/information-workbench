"""Exercise each connection through the shared client, without external requests."""
import pytest

from app.analysis import client as ai_client
from app.analysis.protocols import BASES, TASKS, credentials
from app.config import settings
from app.services import settings_service as service


@pytest.fixture
def isolated_ai(db):
    from app.db import raw_connect
    con = raw_connect()
    old = con.execute("SELECT value FROM app_settings WHERE key='ai'").fetchone()
    yield
    if old:
        con.execute("UPDATE app_settings SET value=? WHERE key='ai'", (old[0],))
    else:
        con.execute("DELETE FROM app_settings WHERE key='ai'")
    con.commit()
    con.close()


@pytest.mark.parametrize("protocol,path,text,usage", [
    ("chat", "/chat/completions", {"choices": [{"message": {"content": "{}"}}]},
     {"usage": {"prompt_tokens": 7, "completion_tokens": 3}}),
    ("responses", "/responses", {"output": [{"type": "message", "content": [{"type": "output_text", "text": "{}"}]}]},
     {"usage": {"input_tokens": 7, "output_tokens": 3}}),
    ("anthropic", "/messages", {"content": [{"type": "text", "text": "{}"}]},
     {"usage": {"input_tokens": 7, "output_tokens": 3}}),
    ("gemini", "/models/demo:generateContent", {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]},
     {"usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2, "thoughtsTokenCount": 1}}),
    ("ollama", "/api/chat", {"message": {"content": "{}"}}, {"prompt_eval_count": 7, "eval_count": 3}),
])
def test_protocol_through_client(client, isolated_ai, monkeypatch, protocol, path, text, usage):
    base = BASES[protocol]
    monkeypatch.setattr(settings, "ai_api_key", "test-key" if protocol != "ollama" else "")
    monkeypatch.setattr(settings, "ai_base_url", base)
    monkeypatch.setattr(settings, "ai_force_disabled", False)
    connection = dict(protocol=protocol, base_url=base + path, models={k: "demo" for k in TASKS})
    result = client.put("/api/v1/settings", json={"ai": {"connection": connection, "enabled": True}})
    assert result.status_code == 200
    assert client.put("/api/v1/settings", json={"ai": {"daily_token_limit": 999999}}).status_code == 200
    config = client.get("/api/v1/settings").json()["ai"]
    assert config["base_url"] == base and config["protocol"] == protocol and config["enabled"]

    def respond(self, url, json, headers):
        assert url == base + path
        if protocol == "gemini":
            assert headers["x-goog-api-key"] == "test-key" and "generationConfig" in json
        elif protocol == "anthropic":
            assert headers["x-api-key"] == "test-key" and json["system"] == "system"
        elif protocol == "ollama":
            assert "Authorization" not in headers and json["stream"] is False
        else:
            assert headers["Authorization"] == "Bearer test-key"
            assert ("input" if protocol == "responses" else "messages") in json
        return ai_client.httpx.Response(200, json={**text, **usage})

    monkeypatch.setattr(ai_client.httpx.Client, "post", respond)
    result = ai_client.chat_json("classify", "system", "reply in JSON")
    assert (result["data"], result["tokens_in"], result["tokens_out"]) == ({}, 7, 3)


def test_custom_address_cannot_inherit_key(monkeypatch):
    monkeypatch.setattr(settings, "ai_api_key", "test-key")
    monkeypatch.setattr(settings, "ai_base_url", BASES["chat"])
    assert not credentials("https://other.example/v1")


def test_invalid_connection_is_atomic(client, isolated_ai):
    before = service.get("ai")
    result = client.put("/api/v1/settings", json={"ai": {
        "enabled": True, "connection": {"protocol": "chat", "base_url": "https://host/v1?key=x"}
    }})
    assert result.status_code == 422
    assert service.get("ai") == before
