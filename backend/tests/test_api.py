"""test_api.py —— API 契约测试（临时库，不依赖真实网络）"""
from __future__ import annotations

from app.db import session_scope
from app.models import Article, Channel, Endpoint, Publisher, Subscription


def _seed():
    with session_scope() as s:
        if s.get(Publisher, "Ptest00001"):
            return
        s.add(Publisher(pub_id="Ptest00001", name="Test Publisher", type="政府部门",
                        country="美国", region="北美", homepage="https://example.com",
                        domain="政治、政策与法律", tier_top="L1", score=80.0, n_channels=1))
        s.add(Channel(ch_id="Ctest00001", pub_id="Ptest00001", pub_name="Test Publisher",
                      channel_name="Test Channel", content_type="新闻发布",
                      url="https://example.com/news", tier="L1",
                      tier_reason="政府部门一手公告", domain="政治、政策与法律", score=80.0))
        s.add(Endpoint(ep_id="Etest00001", ch_id="Ctest00001", pub_id="Ptest00001",
                       pub_name="Test Publisher", channel_name="Test Channel",
                       kind="rss", url="https://example.com/feed.xml", status="VERIFIED_ACTIVE",
                       status_reason="测试数据", tier="L1", domain="政治、政策与法律"))
        s.add(Article(pub_id="Ptest00001", ch_id="Ctest00001", ep_id="Etest00001",
                      original_url="https://example.com/news/1",
                      canonical_url="https://example.com/news/1",
                      original_title="半导体出口管制新规发布", title_zh="半导体出口管制新规发布",
                      clean_content="这是一条用于测试的中文正文，包含半导体与出口管制关键词。" * 3,
                      source_tier="L1", primary_domain="政治、政策与法律",
                      extraction_status="ok", processing_status="NEW"))


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200
    body = r.json()
    assert body["db"]["integrity"] == "ok"
    assert "counts" in body


def test_sources_and_articles(client):
    _seed()
    r = client.get("/api/v1/publishers", params={"size": 5})
    assert r.status_code == 200 and r.json()["total"] >= 1
    r = client.get("/api/v1/channels", params={"size": 5})
    assert r.status_code == 200 and r.json()["total"] >= 1
    r = client.get("/api/v1/endpoints", params={"size": 5, "kind": "rss"})
    assert r.status_code == 200 and r.json()["total"] >= 1
    r = client.get("/api/v1/articles", params={"size": 5})
    assert r.status_code == 200
    items = r.json()["items"]
    assert items, "应至少有一条测试文章"
    aid = items[0]["article_id"]
    d = client.get("/api/v1/articles/%d" % aid).json()
    assert d["url"].startswith("https://example.com")
    assert d["tier"] in ("L1", "L2", "L3", "L4", "L5")


def test_search_chinese_substring(client):
    _seed()
    r = client.get("/api/v1/search", params={"q": "半导体"})
    assert r.status_code == 200
    # trigram 分词应能命中 3 字子串
    assert r.json()["total"] >= 1
    r2 = client.get("/api/v1/search", params={"q": "出口管制"})
    assert r2.json()["total"] >= 1


def test_missing_article_404_has_error_shape(client):
    r = client.get("/api/v1/articles/999999")
    assert r.status_code == 404
    detail = r.json()["detail"]
    assert detail["code"] == "ARTICLE_NOT_FOUND" and detail["message"]


def test_settings_never_leak_key(client):
    r = client.get("/api/v1/settings")
    body = r.text
    assert "sk-" not in body
    assert "api_key" not in body or "ai_key_present" in body


def test_topic_lifecycle(client):
    _seed()
    r = client.post("/api/v1/topics", json={"name": "测试主题",
                                           "include_keywords": ["半导体"], "run_now": True})
    assert r.status_code == 200
    tid = r.json()["id"]
    feed = client.get("/api/v1/topics/%d/articles" % tid).json()
    assert "items" in feed
    assert client.delete("/api/v1/topics/%d" % tid).status_code == 200


def test_subscription_validation(client):
    r = client.post("/api/v1/subscriptions", json={})
    assert r.status_code == 400
    r = client.post("/api/v1/subscriptions", json={"ep_id": "E_nope"})
    assert r.status_code == 404
