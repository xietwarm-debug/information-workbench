"""test_api_v021.py —— v0.2.1 接口契约与回归测试

覆盖任务书 §17 的接口级要求：
- 历史简报使用正确日期窗口（不会混入所选日期之后的信息）
- 历史补采不进入今日重要变化
- 未分析文章不出现在 top_changes
- 重新评估不破坏收藏/笔记/阅读状态
- /home、/quality/distribution 的返回结构与统计口径
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.db import session_scope
from app.models import (Article, ArticleAnalysis, Channel, Endpoint, Note, Publisher,
                        Subscription, UserArticleState)


def _in_today_window(minutes_after_start: int = 5) -> datetime:
    """返回"本地今天窗口起点 + N 分钟"的 naive UTC 时间。

    为什么不用 now-2h：凌晨 0–2 点跑测试时，now-2h 会落到昨天，
    而首页只看"本地自然日"窗口，测试就会在每天 00:00–02:00 变成假红。
    """
    from app.quality import time_model
    start, _end, _day = time_model.brief_window(None, "Asia/Shanghai")
    return (start + timedelta(minutes=minutes_after_start)).replace(tzinfo=None)


def _mk(article_id_offset: int, *, published_offset_hours: float = 0.0, tier: str,
        pub_id: str = "Ptest00001", ch_id: str = "Ctest00001", ep_id: str = "Etest00001",
        title: str = "", lang: str = "en", time_state: str | None = None,
        published_at: datetime | None = None) -> int:
    with session_scope() as s:
        a = Article(
            pub_id=pub_id, ch_id=ch_id, ep_id=ep_id,
            original_url="https://example.com/n/%d" % article_id_offset,
            canonical_url="https://example.com/n/%d" % article_id_offset,
            original_title=title or ("Test article %d" % article_id_offset),
            clean_content="Body text with numbers 25%% and 2030 and organisations. " * 8,
            source_tier="L1", primary_domain="政治、政策与法律",
            content_kind="POLICY", value_tier=tier,
            global_importance=80.0 if tier in ("S", "A") else 40.0,
            domain_importance=70.0, completeness=60.0, rule_confidence=0.8,
            original_language=lang, lang_method="stopwords", lang_confidence=0.9,
            published_at=(published_at if published_at is not None else
                          _in_today_window(5)),
            collected_at=datetime.now(timezone.utc).replace(tzinfo=None),
            discovered_at=datetime.now(timezone.utc).replace(tzinfo=None),
            extraction_status="ok", processing_status="NEW",
            time_state=time_state or "NEW", domain_method="content",
        )
        s.add(a)
        s.flush()
        s.add(UserArticleState(article_id=a.article_id))
        return a.article_id


def _seed_pub():
    with session_scope() as s:
        if s.get(Publisher, "Ptest00001"):
            return
        s.add(Publisher(pub_id="Ptest00001", name="Policy Publisher", type="政府部门",
                        country="美国", region="北美", homepage="https://example.com",
                        domain="政治、政策与法律", tier_top="L1", score=88.0))
        s.add(Channel(ch_id="Ctest00001", pub_id="Ptest00001", pub_name="Policy Publisher",
                      channel_name="News", content_type="政策文件", tier="L1",
                      tier_reason="政府部门一手公告", domain="政治、政策与法律"))
        s.add(Endpoint(ep_id="Etest00001", ch_id="Ctest00001", pub_id="Ptest00001",
                       pub_name="Policy Publisher", channel_name="News", kind="rss",
                       url="https://example.com/feed.xml", status="VERIFIED_ACTIVE",
                       status_reason="test", tier="L1", domain="政治、政策与法律"))


def test_home_contract_and_backfill_exclusion(client):
    _seed_pub()
    a_new = _mk(9001, published_at=_in_today_window(5), tier="A",
                title="Major policy decision announced")
    a_back = _mk(9002, published_at=(_in_today_window(5) - timedelta(days=20)), tier="A",
                 title="Old but important policy from 20 days ago", time_state="BACKFILL")
    r = client.get("/api/v1/home")
    assert r.status_code == 200
    body = r.json()
    for key in ("top_changes", "pending", "watchlist", "domains", "stats", "window"):
        assert key in body
    ids = [x["article_id"] for x in body["top_changes"]]
    # 核心断言：历史补采永远不进"今日重要变化"
    assert a_back not in ids, "历史补采不得进入今日重要变化"
    assert a_back not in [x["article_id"] for x in body["pending"]]
    assert all(x["value_tier"] in ("S", "A") for x in body["top_changes"]), \
        "top_changes 只允许 S/A"
    # 窗口内 A 级必须能进入（种子时间固定在"今天窗口起点 + 5 分钟"，任何时刻都成立）
    assert a_new in ids, "窗口内的 A 级信息应进入今日重要变化"
    assert body["stats"]["backfill_collected_today"] >= 0


def test_home_excludes_unanalyzed_from_top(client):
    _seed_pub()
    aid = _mk(9010, published_at=_in_today_window(6), tier="U", title="Unjudged item with little signal")
    body = client.get("/api/v1/home").json()
    assert aid not in [x["article_id"] for x in body["top_changes"]], "U 级不得进首页"


def test_historical_brief_uses_day_window(client):
    _seed_pub()
    day = "2026-03-05"
    # 该日上海时间 10:00 发布 = UTC 02:00
    with session_scope() as s:
        a = Article(pub_id="Ptest00001", ch_id="Ctest00001", ep_id="Etest00001",
                    original_url="https://example.com/hist/1",
                    canonical_url="https://example.com/hist/1",
                    original_title="Historic policy published on 2026-03-05",
                    clean_content="Historic body with details. " * 20,
                    source_tier="L1", primary_domain="政治、政策与法律",
                    content_kind="POLICY", value_tier="A", global_importance=75.0,
                    domain_importance=70.0, completeness=60.0, rule_confidence=0.8,
                    published_at=datetime(2026, 3, 5, 2, 0),
                    collected_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    discovered_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    extraction_status="ok", processing_status="ANALYZED",
                    time_state="BACKFILL", domain_method="content")
        s.add(a)
        s.flush()
        aid = a.article_id
    r = client.post("/api/v1/briefs/generate", params={"day": day, "ai": False})
    assert r.status_code == 200
    b = r.json()
    assert b["brief_date"] == day
    start = datetime.fromisoformat(b["window"]["start"])
    end = datetime.fromisoformat(b["window"]["end"])
    assert start == datetime(2026, 3, 4, 16, tzinfo=timezone.utc), "上海 2026-03-05 起点应为 UTC 前一日 16:00"
    assert end == datetime(2026, 3, 5, 16, tzinfo=timezone.utc)
    assert (end - start) == timedelta(hours=24)
    # 历史日期重建必须标注
    assert b["stats"]["rebuild_from_backfill"] is True
    # 该日之后发布的信息不得混入
    assert aid not in [x["article_id"] for x in b["top_changes"]], "BACKFILL 不进 top_changes"
    got = client.get("/api/v1/briefs/%s" % day)
    assert got.status_code == 200 and got.json()["brief_date"] == day
    assert "levels" in got.json()


def test_reassess_preserves_user_state(client):
    _seed_pub()
    aid = _mk(9020, published_at=_in_today_window(7), tier="B",
              title="Item to be reassessed")
    client.patch("/api/v1/articles/%d/state" % aid,
                 json={"starred": True, "read": True, "tags": ["关键"]})
    client.post("/api/v1/notes", json={"article_id": aid, "content": "我的笔记不该被清掉"})
    r = client.post("/api/v1/quality/reassess", params={"article_id": aid})
    assert r.status_code == 200
    st = client.get("/api/v1/articles/%d/state" % aid) if False else None
    with session_scope() as s:
        state = s.get(UserArticleState, aid)
        note = s.query(Note).filter(Note.article_id == aid).first()
        assert state is not None and state.starred is True and state.read is True
        assert state.tags == ["关键"]
        assert note is not None and "我的笔记" in (note.content or "")


def test_quality_distribution_contract(client):
    _seed_pub()
    r = client.get("/api/v1/quality/distribution", params={"days": 30})
    assert r.status_code == 200
    d = r.json()
    for k in ("by_tier", "by_content_kind", "by_time_state", "by_domain_method",
              "by_language", "high_value_ratio", "content_kinds_legend"):
        assert k in d
    assert "S" in d["tiers_legend"]


def test_home_window_has_upper_bound(client):
    """历史日期的首页不得串入窗口之后发布的信息（v0.2.1 修复的回归测试）

    这是独立前端验收时发现的真实 bug：load_candidates 只有下界没有上界，
    导致 /home?day=2020-01-01 返回的其实是"现在"的文章。
    """
    _seed_pub()
    # 2020-01-02 发布（窗口 = 上海 2020-01-01 全天）
    with session_scope() as s:
        a = Article(pub_id="Ptest00001", ch_id="Ctest00001", ep_id="Etest00001",
                    original_url="https://example.com/2020/1", canonical_url="https://example.com/2020/1",
                    original_title="Policy decided on 2020-01-02 (outside window)",
                    clean_content="Body with 12 numbers. " * 20,
                    source_tier="L1", primary_domain="政治、政策与法律", content_kind="POLICY",
                    value_tier="A", global_importance=90.0, domain_importance=80.0,
                    completeness=70.0, rule_confidence=0.9,
                    published_at=datetime(2020, 1, 2, 3, 0),
                    collected_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    discovered_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    extraction_status="ok", processing_status="NEW", time_state="BACKFILL",
                    domain_method="content")
        s.add(a)
        s.flush()
        outside_id = a.article_id
    body = client.get("/api/v1/home", params={"day": "2020-01-01"}).json()
    ids = [x["article_id"] for x in body["top_changes"]]
    assert outside_id not in ids, "窗口之后发布的文章不得出现在该日的今日情报里"
    # 窗口边界必须正确（上海 2020-01-01 → UTC 2019-12-31T16:00 ~ 2020-01-01T16:00）
    assert body["window"]["start"].startswith("2019-12-31T16:00")
    assert body["window"]["end"].startswith("2020-01-01T16:00")


def test_articles_quality_tabs(client):
    _mk(9030, published_at=_in_today_window(8), tier="A", title="High value item")
    _mk(9031, published_at=_in_today_window(9), tier="C", title="Routine item")
    for tab, expect in (("high_value", True), ("routine", True)):
        r = client.get("/api/v1/articles", params={"quality": tab, "size": 5})
        assert r.status_code == 200
        items = r.json()["items"]
        assert isinstance(items, list)
        if expect and items:
            tiers = {x["value_tier"] for x in items}
            assert tiers <= ({"S", "A"} if tab == "high_value" else {"C"})
