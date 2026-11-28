"""
test_ai_v022.py —— v0.2.2 AI 接入相关的确定性测试（不调用真实模型）

覆盖任务书 1/3/4/5 条对应的可验证行为：
- 凭据安全：API Key 绝不发往非本机地址（含 probe 与 evaluate 两条路径）
- 阶段分离：L2 与 L3 的缓存键/状态互不影响
- 队列不饥饿：L2 完成后进入 L3 队列；低层级不进 L3
- AI 结果保护：规则重评估不得覆盖已核实的 AI 结论
"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from app.db import session_scope
from app.models import (Article, ArticleAnalysisStage, Channel, Endpoint, Publisher,
                        UserArticleState)


# ---------------------------------------------------------------- 清理（保持用例隔离）
@pytest.fixture(autouse=True)
def _cleanup_ai_rows():
    """每个用例结束后删掉本模块插入的数据，避免污染其它测试的列表/排序断言"""
    yield
    from sqlalchemy import delete, select

    from app.db import session_scope as _ss
    from app.models import (Article as _A, ArticleAnalysis as _AA,
                            ArticleAnalysisStage as _AS, Channel as _C, Endpoint as _E,
                            Publisher as _P, UserArticleState as _US)
    with _ss() as s:
        try:
            ids = list(s.execute(select(_A.article_id)
                                 .where(_A.canonical_url.like("https://e.test/%"))).scalars())
        except Exception:  # noqa: BLE001 —— 未建库的纯单元用例无需清理
            return
        if ids:
            s.execute(delete(_US).where(_US.article_id.in_(ids)))
            s.execute(delete(_AS).where(_AS.article_id.in_(ids)))
            s.execute(delete(_AA).where(_AA.article_id.in_(ids)))
            s.execute(delete(_A).where(_A.article_id.in_(ids)))
        s.execute(delete(_E).where(_E.ep_id == "Eai0000001"))
        s.execute(delete(_C).where(_C.ch_id == "Cai0000001"))
        s.execute(delete(_P).where(_P.pub_id == "Pai0000001"))
        s.commit()


# ---------------------------------------------------------------- 凭据安全
def test_host_is_local_matrix():
    import importlib.util
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "scripts" / "ai_eval.py"
    spec = importlib.util.spec_from_file_location("ai_eval_mod", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert mod.host_is_local("http://127.0.0.1:7863/v1") is True
    assert mod.host_is_local("http://localhost:11434/v1") is True
    assert mod.host_is_local("http://192.168.1.10:8000/v1") is True
    assert mod.host_is_local("https://api.openai.com/v1") is False
    assert mod.host_is_local("https://example.com/v1") is False
    assert mod.host_is_local("") is False


def test_probe_never_sends_key_to_remote(monkeypatch):
    """把 base_url 指向公网时，probe 必须不发凭据，并明确标记 withheld"""
    import importlib.util
    from pathlib import Path

    from app.config import settings

    path = Path(__file__).resolve().parents[2] / "scripts" / "ai_eval.py"
    spec = importlib.util.spec_from_file_location("ai_eval_mod2", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    sent = []
    real_get = mod.httpx.get if hasattr(mod, "httpx") else None

    class FakeResp:
        status_code = 200
        text = '{"data":[{"id":"x"}]}'

        def json(self):
            return {"data": [{"id": "x"}]}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def get(self, url, headers=None, timeout=None):
            sent.append((url, dict(headers or {})))
            return FakeResp()

    monkeypatch.setattr(mod.httpx, "Client", FakeClient)
    monkeypatch.setattr(settings, "ai_api_key", "sk-test-not-real", raising=False)
    res = mod.probe_one("https://api.openai.com/v1", "sk-test-not-real")
    assert res["credentials_sent"] is False
    assert res["credentials_withheld"] is True
    assert all("Authorization" not in h for _u, h in sent), "远程地址不得收到 Authorization 头"

    # 本机地址则应当携带（这是允许的行为）
    sent.clear()
    res2 = mod.probe_one("http://127.0.0.1:7863/v1", "sk-test-not-real")
    assert res2["credentials_sent"] is True
    assert any("Authorization" in h for _u, h in sent)
    assert real_get is not None


# ---------------------------------------------------------------- 测试数据
def _seed_article(article_id_url: str, *, tier: str = "A", kind: str = "POLICY") -> int:
    with session_scope() as s:
        if not s.get(Publisher, "Pai0000001"):
            s.add(Publisher(pub_id="Pai0000001", name="AI Test Publisher", type="政府部门",
                            country="美国", region="北美", homepage="https://e.test",
                            domain="政治、政策与法律", tier_top="L1", score=90.0))
            s.add(Channel(ch_id="Cai0000001", pub_id="Pai0000001", pub_name="AI Test Publisher",
                          channel_name="News", content_type="政策文件", tier="L1",
                          tier_reason="test", domain="政治、政策与法律"))
            s.add(Endpoint(ep_id="Eai0000001", ch_id="Cai0000001", pub_id="Pai0000001",
                           pub_name="AI Test Publisher", channel_name="News", kind="rss",
                           url="https://e.test/feed", status="VERIFIED_ACTIVE",
                           status_reason="test", tier="L1", domain="政治、政策与法律"))
        a = Article(pub_id="Pai0000001", ch_id="Cai0000001", ep_id="Eai0000001",
                    original_url="https://e.test/%s" % article_id_url,
                    canonical_url="https://e.test/%s" % article_id_url,
                    original_title="Article %s" % article_id_url,
                    clean_content=("Body text with numbers 42 and 2030. " * 40),
                    content_hash="h-" + article_id_url,
                    source_tier="L1", primary_domain="政治、政策与法律",
                    content_kind=kind, value_tier=tier, global_importance=70.0,
                    domain_importance=65.0, completeness=60.0, rule_confidence=0.7,
                    original_language="en", lang_method="stopwords", lang_confidence=0.9,
                    # 故意用较老的发布时间，避免影响其它测试对"最新列表"的断言
                    published_at=datetime(2020, 6, 1, 3, 0),
                    collected_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    discovered_at=datetime.now(timezone.utc).replace(tzinfo=None),
                    extraction_status="ok", processing_status="NEW",
                    time_state="NEW", domain_method="content", ai_level=0)
        s.add(a)
        s.flush()
        s.add(UserArticleState(article_id=a.article_id))
        return a.article_id


# ---------------------------------------------------------------- 阶段分离
def test_stage_cache_is_independent_per_stage(client):
    from app.analysis import pipeline
    from app.analysis import prompts

    aid = _seed_article("stage1")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        s.add(ArticleAnalysisStage(article_id=aid, stage=2, status="DONE",
                                   model="m-basic", prompt_version=prompts.PROMPT_VERSION,
                                   content_hash="h-stage1", tokens_in=10, tokens_out=5,
                                   credits=0.01, latency_ms=100, attempts=1, updated_at=now))
        s.commit()

    with session_scope() as s:
        a = s.get(Article, aid)
        l2 = pipeline.get_stage(s, aid, 2)
        l3 = pipeline.get_stage(s, aid, 3)
        # L2 命中缓存
        assert pipeline.stage_cache_valid(a, l2, "m-basic") is True
        # 换 L2 模型 → 失效；但 L3 本来就没有记录，互不影响
        assert pipeline.stage_cache_valid(a, l2, "m-other") is False
        assert l3 is None
        need2, why2 = pipeline.stage_needed(a, l2, 2, "m-basic")
        assert need2 is False and "缓存" in why2
        # L3 只有 L2 完成还不够：它自己的记录是空的，所以要跑
        need3, _ = pipeline.stage_needed(a, l3, 3, "m-deep")
        assert need3 is True


def test_l3_queue_only_takes_done_l2_and_high_tier(client):
    from app.analysis import pipeline
    from app.analysis import prompts

    a_high = _seed_article("q-high", tier="A")
    a_low = _seed_article("q-low", tier="C")
    a_pending = _seed_article("q-pending", tier="A")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        for aid in (a_high, a_low):
            s.add(ArticleAnalysisStage(article_id=aid, stage=2, status="DONE",
                                       model="m-basic", prompt_version=prompts.PROMPT_VERSION,
                                       content_hash="", tokens_in=1, tokens_out=1,
                                       credits=0.0, latency_ms=10, attempts=1, updated_at=now))
        s.commit()

    q = pipeline.pick_l3_queue(50)
    assert a_high in q, "L2 已完成且 A 级的应进入 L3 队列"
    assert a_low not in q, "C 级不应占用 L3 预算"
    assert a_pending not in q, "L2 未完成的不能进 L3"


def test_l2_queue_excludes_done(client):
    """v0.2.3 起"已完成"的判定更严格：必须 status=DONE **且** 模型/提示词/正文都没变才算有效缓存。

    旧断言只写 status=DONE 就要求不进队列 —— 那正是 v0.2.2 的 bug：
    换了模型却仍然"缓存命中"，永远不会重新分析。
    """
    from app.analysis import pipeline
    from app.analysis import prompts

    cfg = pipeline.ai_runtime_config()
    model_now = cfg["models"].get("classify") or "m"
    a1 = _seed_article("l2-done", tier="B")
    a2 = _seed_article("l2-new", tier="B")
    a3 = _seed_article("l2-stale-model", tier="B")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        # a1：DONE + 当前模型 + 当前提示词 + 正文哈希一致 → 缓存有效，不重跑
        s.add(ArticleAnalysisStage(article_id=a1, stage=2, status="DONE", model=model_now,
                                   prompt_version=prompts.PROMPT_VERSION,
                                   content_hash="h-l2-done",
                                   tokens_in=1, tokens_out=1, credits=0.0, latency_ms=5,
                                   attempts=1, updated_at=now))
        # a3：DONE 但用的是旧模型 → 缓存失效，必须重跑
        s.add(ArticleAnalysisStage(article_id=a3, stage=2, status="DONE", model="old-model",
                                   prompt_version=prompts.PROMPT_VERSION,
                                   content_hash="h-l2-stale-model",
                                   tokens_in=1, tokens_out=1, credits=0.0, latency_ms=5,
                                   attempts=1, updated_at=now))
        s.commit()
    q = pipeline.pick_l2_queue(300)
    assert a1 not in q, "缓存仍然有效的（模型/提示词/正文都没变）不应重跑"
    assert a2 in q, "从未分析的必须排队"
    assert a3 in q, "换了模型必须重新分析"


# ---------------------------------------------------------------- AI 结果保护
def test_rule_reassess_cannot_overwrite_ai_verified(client):
    from app.quality import assess_service

    aid = _seed_article("lock1", tier="A", kind="POLICY")
    with session_scope() as s:
        a = s.get(Article, aid)
        a.title_zh = "AI 给出的中文标题"
        a.summary_zh = "AI 给出的一句话摘要"
        a.content_kind = "MAJOR_EVENT"
        a.value_tier = "S"
        a.primary_domain = "国际关系与地缘政治"
        a.global_importance = 88.0
        a.ai_verified = True
        a.ai_verified_at = datetime.now(timezone.utc)
        a.ai_fields_locked = ("content_kind,value_tier,primary_domain,summary_zh,title_zh,"
                              "global_importance")
        a.ai_level = 3
        s.commit()

    res = assess_service.assess_article_id(aid)
    assert res is not None
    with session_scope() as s:
        a = s.get(Article, aid)
        assert a.title_zh == "AI 给出的中文标题"
        assert a.summary_zh == "AI 给出的一句话摘要"
        assert a.content_kind == "MAJOR_EVENT", "规则重算不得覆盖 AI 判定的内容类型"
        assert a.value_tier == "S", "规则重算不得覆盖 AI 判定的层级"
        assert a.primary_domain == "国际关系与地缘政治"
        assert a.global_importance == 88.0
        # 未锁定的字段仍然可以被规则更新
        assert a.time_state in ("NEW", "BACKFILL", "UPDATED", "UNKNOWN_DATE", "FUTURE_DATE")


def test_reprocess_skips_locked_fields(client):
    from app.quality import assess_service

    aid = _seed_article("lock2", tier="A")
    with session_scope() as s:
        a = s.get(Article, aid)
        a.value_tier = "S"
        a.content_kind = "SCIENCE"
        a.ai_verified = True
        a.ai_verified_at = datetime.now(timezone.utc)
        a.ai_fields_locked = "value_tier,content_kind"
        s.commit()
    assess_service.reprocess(limit=200, only_missing=False)
    with session_scope() as s:
        a = s.get(Article, aid)
        assert a.value_tier == "S"
        assert a.content_kind == "SCIENCE"


def test_stage_status_endpoint(client):
    _seed_article("st1")
    r = client.get("/api/v1/analysis/stages")
    assert r.status_code == 200
    body = r.json()
    assert "summary" in body and "items" in body
    assert "stage2" in body["summary"] and "stage3" in body["summary"]


def test_analysis_run_reports_not_configured_when_key_missing(client, monkeypatch):
    from app.config import settings
    monkeypatch.setattr(settings, "ai_api_key", "", raising=False)
    r = client.post("/api/v1/analysis/run", params={"limit": 1})
    assert r.status_code == 200
    body = r.json()
    assert body.get("ok") is False
    assert body.get("reason") in ("AI_NOT_CONFIGURED", "AI_DISABLED")
