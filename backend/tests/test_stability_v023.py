"""
test_stability_v023.py —— v0.2.3 运行稳定性专项测试（不调用真实模型）

覆盖任务书 1/2/3/4/5/6/7/8 的可验证行为：
  1. 队列饥饿：SQL 层排除缓存有效项（旧实现会被"已完成"的行挡住而返回空）
  2. 缓存失效：内容 / 模型 / 提示词任一变化都要重新排队；都没变则不重跑
  3. 失败不得计成功
  4. 成本：失败调用也要计费、一次尝试只记一条账、预算闸在调用前生效
  5. 凭据只发往用户配置的那一个地址
  6. 状态接口提供队列/速度/成功率/credits/失败原因
  7. 优先级：关注/收藏 & 近期发布 & 高价值优先；过旧补采不排队
  8. 僵死 RUNNING 自愈
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

import pytest

from app.db import session_scope
from app.models import (Article, ArticleAnalysisStage, Channel, Endpoint, Publisher,
                        Topic, TopicMatch, UserArticleState)

TESTS_PUB = "Pv23000001"
TESTS_CH = "Cv23000001"
TESTS_EP = "Ev23000001"


@pytest.fixture(autouse=True)
def _cleanup_v023():
    yield
    from sqlalchemy import delete, select

    from app.db import session_scope as _ss
    from app.models import (AiUsageLog, Article as _A, ArticleAnalysis as _AA,
                            ArticleAnalysisStage as _AS, Channel as _C, Endpoint as _E,
                            Publisher as _P, Topic as _T, TopicMatch as _TM,
                            UserArticleState as _US)
    with _ss() as s:
        try:
            ids = list(s.execute(select(_A.article_id)
                                 .where(_A.canonical_url.like("https://v23.test/%"))
                                 ).scalars())
        except Exception:  # noqa: BLE001 —— 未建库的纯单元用例
            return
        if ids:
            s.execute(delete(_TM).where(_TM.article_id.in_(ids)))
            s.execute(delete(_US).where(_US.article_id.in_(ids)))
            s.execute(delete(_AS).where(_AS.article_id.in_(ids)))
            s.execute(delete(_AA).where(_AA.article_id.in_(ids)))
            s.execute(delete(_A).where(_A.article_id.in_(ids)))
        s.execute(delete(_T).where(_T.name.like("v23test%")))
        s.execute(delete(_E).where(_E.ep_id == TESTS_EP))
        s.execute(delete(_C).where(_C.ch_id == TESTS_CH))
        s.execute(delete(_P).where(_P.pub_id == TESTS_PUB))
        s.execute(delete(AiUsageLog).where(AiUsageLog.model.like("test-model%")))
        s.commit()


def _seed(slug: str, *, tier: str = "C", time_state: str = "NEW",
          published_hours: float = -2, days_old: float | None = None,
          starred: bool = False, topic: bool = False, importance: float = 40.0) -> int:
    with session_scope() as s:
        if not s.get(Publisher, TESTS_PUB):
            s.add(Publisher(pub_id=TESTS_PUB, name="v23 test pub", type="政府部门",
                            country="美国", region="北美", homepage="https://v23.test",
                            domain="政治、政策与法律", tier_top="L1", score=80.0))
            s.add(Channel(ch_id=TESTS_CH, pub_id=TESTS_PUB, pub_name="v23 test pub",
                          channel_name="News", content_type="政策文件", tier="L1",
                          tier_reason="t", domain="政治、政策与法律"))
            s.add(Endpoint(ep_id=TESTS_EP, ch_id=TESTS_CH, pub_id=TESTS_PUB,
                           pub_name="v23 test pub", channel_name="News", kind="rss",
                           url="https://v23.test/feed", status="VERIFIED_ACTIVE",
                           status_reason="t", tier="L1", domain="政治、政策与法律"))
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        pub = now + timedelta(hours=published_hours) if days_old is None \
            else now - timedelta(days=days_old)
        a = Article(pub_id=TESTS_PUB, ch_id=TESTS_CH, ep_id=TESTS_EP,
                    original_url="https://v23.test/%s" % slug,
                    canonical_url="https://v23.test/%s" % slug,
                    original_title="v23 %s" % slug,
                    clean_content=("body text with 42 and 2030 numbers. " * 30),
                    content_hash="h-" + slug,
                    source_tier="L1", primary_domain="政治、政策与法律",
                    content_kind="POLICY", value_tier=tier, global_importance=importance,
                    domain_importance=40.0, completeness=60.0, rule_confidence=0.7,
                    original_language="en", lang_method="stopwords", lang_confidence=0.9,
                    published_at=pub, collected_at=now, discovered_at=now,
                    extraction_status="ok", processing_status="NEW",
                    time_state=time_state, domain_method="content", ai_level=0)
        s.add(a)
        s.flush()
        aid = a.article_id
        st = UserArticleState(article_id=aid)
        st.starred = starred
        s.add(st)
        if topic:
            t = s.query(Topic).filter(Topic.name == "v23test").first()
            if t is None:
                t = Topic(name="v23test", include_keywords=["v23"], enabled=True)
                s.add(t)
                s.flush()
            s.add(TopicMatch(topic_id=t.id, article_id=aid, reason="v23 test",
                             matched_at=datetime.now(timezone.utc)))
        return aid


def _fake_cfg() -> dict:
    from app.analysis import pipeline
    base = pipeline.ai_runtime_config()
    fake = dict(base)
    fake.update({"configured": True, "enabled": True, "deployment_forced_disabled": False, "base_url": "http://127.0.0.1:7863/v1",
                 "retries": 0, "timeout": 10, "max_output_tokens": 2048, "json_mode": "auto",
                 "daily_token_limit": 20_000_000, "daily_cost_limit_usd": 100.0,
                 "daily_credit_limit": 10_000.0,
                 "models": {"classify": "test-model-basic", "translate": "test-model-basic",
                            "summarize": "test-model-basic", "score": "test-model-deep",
                            "brief": "test-model-basic"}})
    return fake


def _ai_on(monkeypatch):
    """让 pipeline 与 client 都认为"AI 已配置且启用"（不触碰真实服务）"""
    from app.analysis import client as cl
    from app.analysis import pipeline

    fake = _fake_cfg()
    monkeypatch.setattr(pipeline, "ai_runtime_config", lambda: fake)
    monkeypatch.setattr(cl, "ai_runtime_config", lambda: fake)
    return fake


def _stage(aid: int, stage: int, *, status: str = "DONE", model: str = "test-model-basic",
           prompt_version: str | None = None, content_hash: str | None = None,
           minutes_ago: float = 1.0) -> None:
    from app.analysis import prompts
    with session_scope() as s:
        a = s.get(Article, aid)
        s.add(ArticleAnalysisStage(
            article_id=aid, stage=stage, status=status,
            model=model, prompt_version=prompt_version or prompts.PROMPT_VERSION,
            content_hash=(a.content_hash if content_hash is None else content_hash),
            tokens_in=1, tokens_out=1, credits=0.01, latency_ms=10, attempts=1,
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None)
            - timedelta(minutes=minutes_ago)))
        s.commit()


# ---------------------------------------------------------------- 1. 队列饥饿
def test_queue_not_starved_by_finished_rows(client):
    """已完成且缓存有效的行不能把队列堵死（旧实现 limit*8 会返回空）"""
    from app.analysis import pipeline

    done = [_seed("done-%d" % i, tier="S", importance=99.0) for i in range(30)]
    for aid in done:
        _stage(aid, 2, model=pipeline.ai_runtime_config()["models"]["classify"])
    pending = [_seed("pend-%d" % i, tier="C", importance=10.0) for i in range(3)]

    # 关键回归点：30 条"已完成且缓存有效"的高优先级行不能把队列堵死
    got = pipeline.pick_l2_queue(300)
    assert len(got) >= 3, "有待分析的文章时队列不应为空（旧实现会被已完成的行挡住）"
    assert set(pending).issubset(set(got)), "待分析的文章必须出现在队列里"
    assert pipeline.count_queue(2) >= 3
    # 已完成且缓存有效的不能被重复排进来
    assert not (set(done) & set(got)), "缓存有效的已完成文章不应再排队"


# ---------------------------------------------------------------- 2. 缓存失效
def test_cache_invalidation_matrix(client):
    from app.analysis import pipeline, prompts

    cfg = pipeline.ai_runtime_config()
    m_basic = cfg["models"]["classify"]
    aid = _seed("cache-1", tier="B")
    _stage(aid, 2, model=m_basic)

    # 什么都没变 → 不进队列
    assert aid not in pipeline.pick_l2_queue(50)

    # 模型变了 → 进队列
    assert aid in pipeline.pick_l2_queue(50, model="test-model-z"), \
        "模型变化后必须重新排队"

    # 提示词版本变了 → 进队列
    hits = pipeline.pick_l2_queue(50, model=m_basic, prompt_version="1999-01-01.0")
    assert aid in hits, "提示词版本变化后必须重新排队"

    # 正文变了 → 进队列
    with session_scope() as s:
        a = s.get(Article, aid)
        a.content_hash = "h-changed"
        s.commit()
    assert aid in pipeline.pick_l2_queue(50, model=m_basic)

    # 再次对齐后 → 不进队列
    with session_scope() as s:
        a = s.get(Article, aid)
        a.content_hash = "h-cache-1"
        s.commit()
    assert aid not in pipeline.pick_l2_queue(50, model=m_basic)


def test_skipped_l3_requeued_when_tier_upgraded(client):
    from app.analysis import pipeline

    cfg = pipeline.ai_runtime_config()
    aid = _seed("skip-l3", tier="A")
    _stage(aid, 2, model=cfg["models"]["classify"])
    _stage(aid, 3, status="SKIPPED", model=cfg["models"]["score"])
    assert aid in pipeline.pick_l3_queue(50), "L2 完成且层级够，L3 被跳过也应重新纳入"


# ---------------------------------------------------------------- 3. 失败不计成功
def test_failed_stage_not_counted_as_success(client, monkeypatch):
    from app.analysis import pipeline
    from app.analysis.client import AiCallError

    _ai_on(monkeypatch)
    aid = _seed("fail-1", tier="B")

    def _boom(*a, **k):
        raise AiCallError("模拟模型失败")

    monkeypatch.setattr(pipeline, "chat_json", _boom)
    r = pipeline.analyze_article(aid, level=2)
    assert r["ok"] is False
    assert r["reason"] == "CALL_FAILED"

    res = pipeline._run_queue(1, 2)
    assert res["analyzed"] == 0, "失败不能被算成已完成"
    assert res["failed"] >= 1


# ---------------------------------------------------------------- 4. 成本与预算
def test_failed_attempt_cost_is_counted(client):
    from app.analysis.client import _today_usage_detail, _log

    before = _today_usage_detail()
    _log("classify", "test-model-cost", None, 100, 20, 0.001, 100, False,
         "空输出", credits=0.5, stage=2)
    after = _today_usage_detail()
    assert after["credits"] - before["credits"] == pytest.approx(0.5, abs=1e-6), \
        "失败调用的 credit 也必须计入用量"
    assert after["failed_credits"] >= before["failed_credits"] + 0.5
    assert after["failed_calls"] == before["failed_calls"] + 1


def test_one_log_per_attempt_no_double_count(client, monkeypatch):
    """模型返回非法 JSON 后重试成功：每次尝试只能落一条账"""
    from app.analysis import client as cl
    from app.models import AiUsageLog

    _ai_on(monkeypatch)

    calls = {"n": 0}

    class FakeResp:
        def __init__(self, payload):
            self.status_code = 200
            self._p = payload

        def json(self):
            return self._p

    payloads = [
        {"choices": [{"message": {"content": '{"a": 1'}, "finish_reason": "length"}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 5, "credit": 0.3}},
        {"choices": [{"message": {"content": '{"a": 1}'}, "finish_reason": "stop"}],
         "usage": {"prompt_tokens": 10, "completion_tokens": 5, "credit": 0.3}},
    ]

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def post(self, *a, **k):
            i = min(calls["n"], 1)
            calls["n"] += 1
            return FakeResp(payloads[i])

    monkeypatch.setattr(cl.httpx, "Client", FakeClient)
    with session_scope() as s:
        n0 = s.query(AiUsageLog).filter(AiUsageLog.model == "test-model-nodouble").count()
    r = cl.chat_json("classify", "s", "u", model="test-model-nodouble", stage=2)
    assert r["data"] == {"a": 1}
    with session_scope() as s:
        rows = s.query(AiUsageLog).filter(AiUsageLog.model == "test-model-nodouble").all()
        mine = [x for x in rows][n0:]
    assert len(mine) == 2, "两次尝试 = 两条账（不能多也不能少）"
    assert sum(1 for x in mine if x.ok) == 1
    assert sum(x.credits or 0 for x in mine) == pytest.approx(0.6, abs=1e-6)


def test_budget_gate_blocks_before_call(client, monkeypatch):
    from app.analysis import client as cl
    from app.analysis.client import AiBudgetExceeded

    _ai_on(monkeypatch)
    monkeypatch.setattr(cl, "_today_usage_full", lambda: (0, 0.0, 10_000.0))
    monkeypatch.setattr(cl.httpx, "Client", lambda *a, **k: (_ for _ in ()).throw(
        AssertionError("预算已超时不得发起 HTTP 调用")))
    with pytest.raises(AiBudgetExceeded):
        cl.chat_json("classify", "s", "u", model="test-model-budget")


# ---------------------------------------------------------------- 5. 凭据只发配置地址
def test_probe_uses_single_configured_address(monkeypatch):
    import importlib.util
    from pathlib import Path

    from app.config import settings

    path = Path(__file__).resolve().parents[2] / "scripts" / "ai_eval.py"
    spec = importlib.util.spec_from_file_location("ai_eval_v23", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    monkeypatch.setattr(settings, "ai_api_key", "sk-test-v23", raising=False)
    monkeypatch.setattr(settings, "ai_base_url", "http://127.0.0.1:7863/v1", raising=False)

    seen = []

    class FakeResp:
        status_code = 200
        text = '{"data":[]}'

        def json(self):
            return {"data": []}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, headers=None, timeout=None):
            seen.append(url)
            return FakeResp()

    monkeypatch.setattr(mod.httpx, "Client", FakeClient)
    res = mod.probe(None)
    assert len(seen) == 1, "只应探测用户配置的那一个地址，实际 %d 次" % len(seen)
    assert seen[0].startswith("http://127.0.0.1:7863")
    assert len(res["credentials_sent_to"]) == 1


# ---------------------------------------------------------------- 6. 状态接口
def test_analysis_status_contract(client):
    r = client.get("/api/v1/analysis/status")
    assert r.status_code == 200
    d = r.json()
    for key in ("queue", "history", "usage", "rate_series_10min"):
        assert key in d
    for key in ("l2_queue", "l3_queue", "queue_total", "throughput_per_hour",
                "stale_cache_l2", "coverage_pct", "prompt_version", "models"):
        assert key in d["queue"]
    assert isinstance(d["rate_series_10min"], list)
    assert "credits_today" in d["usage"] and "failed_credits_today" in d["usage"]


# ---------------------------------------------------------------- 7. 优先级与补采保护
def test_priority_prefers_interest_and_fresh(client):
    from app.analysis import pipeline

    old_backfill = _seed("bf-old", tier="B", time_state="BACKFILL", days_old=200,
                         importance=90.0)
    fresh = _seed("fresh", tier="C", time_state="NEW", published_hours=-1,
                  importance=20.0)
    starred_old = _seed("bf-star", tier="C", time_state="BACKFILL", days_old=90,
                        importance=5.0, starred=True)

    within_guard = _seed("bf-recent", tier="C", time_state="BACKFILL", days_old=5,
                         importance=5.0)
    got = pipeline.pick_l2_queue(200)
    assert old_backfill not in got, "超过保护期的历史补采不应排队"
    assert starred_old in got, "用户收藏的旧内容仍然要分析"
    assert fresh in got and within_guard in got
    # 用户收藏/关注优先（显式意图最强）
    assert got.index(starred_old) < got.index(within_guard), "收藏的内容应优先于普通旧补采"
    # 同为非收藏：近期发布（NEW）优先于 5 天前的补采
    assert got.index(fresh) < got.index(within_guard), "近期发布应优先于历史补采"


def test_topic_matched_old_backfill_is_queued(client):
    from app.analysis import pipeline

    aid = _seed("bf-topic", tier="C", time_state="BACKFILL", days_old=120, topic=True)
    assert aid in pipeline.pick_l2_queue(200), "命中关注主题的旧内容应优先处理"


# ---------------------------------------------------------------- 8. 僵死 RUNNING 自愈
def test_release_stale_running(client):
    from app.analysis import pipeline

    stale = _seed("stale-running", tier="B")
    fresh = _seed("fresh-running", tier="B")
    _stage(stale, 2, status="RUNNING", minutes_ago=120)
    _stage(fresh, 2, status="RUNNING", minutes_ago=1)

    # 僵死 RUNNING：SQL 条件本身就能把它重新纳入（>15 分钟未更新视为僵死）
    assert stale in pipeline.pick_l2_queue(20), "僵死 RUNNING 必须能被重新取到（否则队列会卡住）"
    assert fresh not in pipeline.pick_l2_queue(20), "刚跑的不应被抢"

    # release_stale_running 把僵死行显式改回 PENDING（状态页可见、可重试）
    released = pipeline.release_stale_running()
    assert released >= 1
    with session_scope() as s:
        row = s.query(ArticleAnalysisStage).filter(
            ArticleAnalysisStage.article_id == stale,
            ArticleAnalysisStage.stage == 2).first()
        assert row.status == "PENDING"
