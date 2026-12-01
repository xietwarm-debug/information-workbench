"""
tests/test_v06_1_ingest.py —— v0.6.1 `registry/ingest_bridge.py` 离线回归（全程不发网络请求）

覆盖的缺口：`registry_runner.execute_source()` 对**没有 legacy_ep_id** 的源只返回计数、
从不写 `articles`。本文件锁定四件事：
  1. 骨架行（publisher/channel/endpoint）确定性创建 + `legacy_ep_id` 回写 + 明确标注"自动创建"；
  2. 与 `collector_runner` 一致的入库语义（URL 精确去重 / 内容指纹去重 / 初筛 FILTERED /
     `UserArticleState` / FTS），**再跑一次 0 新增**；
  3. 跨源同一材料：不重复建 Article，只加 `material_links` 边（本文件锁定"reprint"策略）；
  4. 未知发布时间恒为 NULL —— 绝不用采集时间顶替。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select, text

from app.collectors.base import CollectedItem
from app.db import raw_connect, session_scope
from app.models import Article, Channel, Endpoint, Publisher, UserArticleState
from app.registry import identity, service
from app.registry.adapters.base import AdapterResult
from app.registry.ingest_bridge import (AUTO_MARK, AUTO_STATUS, ingest_items,
                                        ensure_legacy_triple)
from app.registry.models import MaterialLink, RegistrySource
from app.scheduler import registry_runner

PUB_BODY = ("The central bank raised its key interest rate by 25 basis points on Thursday, "
            "citing persistent services inflation and a still-tight labour market. "
            "Policymakers said further tightening may be needed if wage growth does not cool.")


# ============================================================ 工具
def _host(tag: str) -> str:
    """每个用例一个独立注册域名：避免测试之间因"同域名=同机构"而互相复用 publisher。"""
    return "feed-%s.org" % tag


def _items(tag: str, *, count: int = 3) -> list[CollectedItem]:
    """一批条目。标题/正文都带批次 token：测试库是共享的，内容指纹去重会跨用例命中，
    若不唯一化就会出现"上一个用例的文章把我的新条目当重复"的假失败。"""
    base = "https://%s" % _host(tag)
    token = uuid.uuid4().hex[:8]
    out = []
    for i in range(count):
        out.append(CollectedItem(
            url="%s/articles/%s-%d" % (base, token, i),
            title="Rate decision %s number %d from the central bank" % (token, i),
            summary="%s Batch reference %s item %d." % (PUB_BODY, token, i),
            published_at=datetime(2026, 11, 20 + i, 9, 0, tzinfo=timezone.utc),
            guid="%s-guid-%d" % (token, i),
            language="en",
            raw={"provider_item_field": "value-%d" % i},
        ))
    return out


class _Env:
    """一次用例的注册表环境（源 + 机构），退出时把自己造的行全部删干净。"""

    def __init__(self, org_id: str):
        self.org_id = org_id
        self.sources: list[str] = []


@pytest.fixture()
def env(db):
    org_id = "org_ing_" + uuid.uuid4().hex[:8]
    with session_scope() as s:
        service.ensure_organization(s, organization_id=org_id,
                                    display_name="ingest 桥测试机构 %s" % org_id,
                                    endpoint="https://%s/" % _host(org_id[4:12]))
    box = _Env(org_id)
    yield box
    _cleanup(box)


def _make_source(box: _Env, *, tag: str, kind: str = "rss", notes: str | None = None,
                 adapter_config: dict | None = None, host_tag: str | None = None) -> str:
    host_tag = host_tag or tag
    endpoint = "https://%s/feed.xml?t=%s" % (_host(host_tag), uuid.uuid4().hex[:8])
    sid = identity.make_id("source", "ingest-bridge-test", tag, uuid.uuid4().hex)
    with session_scope() as s:
        s.add(RegistrySource(
            source_id=sid, organization_id=box.org_id, publisher_key="pub_ingest_test",
            publisher_name="Ingest Bridge 测试机构", independence_key=box.org_id,
            role="primary", publisher_role="primary",
            display_name="ingest 桥测试源 %s" % tag,
            endpoint=endpoint, endpoint_url_key=identity.url_key(endpoint),
            endpoint_kind=kind, adapter="feed_default", adapter_config=adapter_config or {},
            observed_format="rss", access_mode="open", status="verified",
            priority_class=10, poll_interval_minutes=60, enabled=True, soft_deleted=False,
            request_budget_per_run=3, max_items=60, notes=notes,
            quality_tier="B",
        ))
        from _v063_admitted_fixture import admit_fixture
        s.flush()
        admit_fixture(s, s.get(RegistrySource, sid))
    box.sources.append(sid)
    return sid


def _cleanup(box: _Env) -> None:
    ids = box.sources
    if not ids:
        with session_scope() as s:
            s.execute(text("DELETE FROM organizations WHERE organization_id=:o"), {"o": box.org_id})
        return
    marks = ",".join(":s%d" % i for i in range(len(ids)))
    params = {"s%d" % i: sid for i, sid in enumerate(ids)}
    aids: list[int] = []
    with session_scope() as s:
        eps = [r[0] for r in s.execute(text(
            "SELECT legacy_ep_id FROM registry_sources WHERE legacy_ep_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        pubs = [r[0] for r in s.execute(text(
            "SELECT legacy_pub_id FROM registry_sources WHERE legacy_pub_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        chs = [r[0] for r in s.execute(text(
            "SELECT legacy_ch_id FROM registry_sources WHERE legacy_ch_id IS NOT NULL "
            "AND source_id IN (%s)" % marks), params)]
        s.execute(text("DELETE FROM material_links WHERE source_id IN (%s)" % marks), params)
        if eps:
            eps_sql = ",".join("'%s'" % e for e in eps)
            aids = [int(r[0]) for r in s.execute(text(
                "SELECT article_id FROM articles WHERE ep_id IN (%s)" % eps_sql))]
            if aids:
                body = ",".join(str(a) for a in aids)
                s.execute(text("DELETE FROM user_article_state WHERE article_id IN (%s)" % body))
                s.execute(text("DELETE FROM material_links WHERE article_id IN (%s)" % body))
                s.execute(text("DELETE FROM articles WHERE article_id IN (%s)" % body))
        for table in ("probe_runs", "source_status_history"):
            s.execute(text("DELETE FROM %s WHERE source_id IN (%s)" % (table, marks)), params)
        s.execute(text("DELETE FROM source_health WHERE source_id IN (%s)" % marks), params)
        s.execute(text("DELETE FROM registry_sources WHERE source_id IN (%s)" % marks), params)
        if eps:
            s.execute(text("DELETE FROM endpoint WHERE ep_id IN (%s)"
                           % ",".join("'%s'" % e for e in eps)))
        if chs:
            s.execute(text("DELETE FROM channel WHERE ch_id IN (%s)"
                           % ",".join("'%s'" % c for c in chs)))
        if pubs:
            s.execute(text("DELETE FROM publisher WHERE pub_id IN (%s)"
                           % ",".join("'%s'" % p for p in pubs)))
        s.execute(text("DELETE FROM organizations WHERE organization_id=:o "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:o)"), {"o": box.org_id})
    # FTS 走原生连接：必须在写事务**提交之后**清理，否则 "database is locked"
    if aids:
        con = raw_connect()
        try:
            con.execute("DELETE FROM articles_fts WHERE article_id IN (%s)"
                        % ",".join(str(a) for a in aids))
            con.commit()
        finally:
            con.close()


def _articles(ep_id: str) -> list[Article]:
    with session_scope() as s:
        return list(s.execute(select(Article).where(Article.ep_id == ep_id)
                              .order_by(Article.article_id)).scalars())


# ============================================================ 1. 三件套 + 三条材料
def test_ingest_creates_articles_with_provenance_and_legacy_triple(env):
    sid = _make_source(env, tag="triple")
    items = _items("triple", count=3)

    stats = ingest_items(sid, items, run_id="run-1")
    assert stats["items"] == 3
    assert stats["new_articles"] == 3, stats
    assert stats["duplicates"] == 0 and stats["errors"] == 0

    with session_scope() as s:
        src = s.get(RegistrySource, sid)
        assert src.legacy_ep_id and src.legacy_ch_id and src.legacy_pub_id
        ep = s.get(Endpoint, src.legacy_ep_id)
        ch = s.get(Channel, src.legacy_ch_id)
        pub = s.get(Publisher, src.legacy_pub_id)
        # 骨架必须**显式**标注自动创建，人类能一眼分辨（不是 Phase-1 真实行）
        assert ep.status == AUTO_STATUS and AUTO_MARK in (ep.status_reason or "")
        assert ep.kind == "rss" and ep.ch_id == ch.ch_id
        assert ch.status == AUTO_STATUS and pub.source == AUTO_MARK
        assert pub.publisher_status == AUTO_STATUS
        ep_id, ch_id, pub_id = src.legacy_ep_id, src.legacy_ch_id, src.legacy_pub_id
    assert stats["legacy_ep_id"] == ep_id
    # ID 形状：确定性派生（前缀可辨），且与 v0.5 的 `[PEC]+sha1[:10]` 不撞号
    assert ep_id.startswith("rge") and ch_id.startswith("rgc") and pub_id.startswith("rgp")
    assert all(len(x) <= 16 for x in (ep_id, ch_id, pub_id))

    arts = _articles(ep_id)
    assert len(arts) == 3
    for art in arts:
        meta = art.source_metadata or {}
        assert meta["registry_source_id"] == sid
        assert meta["adapter"] == "feed_default"
        assert meta["observed_format"] == "rss"
        assert meta["endpoint_kind"] == "rss"
        assert meta["ingest_bridge"] == AUTO_MARK
        assert meta["run_id"] == "run-1"
        # 材料键与 `events/source_identity.compute_identity()` 同域（URL:/REPRINT:/DOI:…），
        # 不允许出现自造的第四种格式（那会让下游 mat_key 再次分裂）
        assert meta["material_key"].split(":")[0] in ("URL", "REPRINT", "DOI", "ARXIV", "TITLE")
        assert meta["provider"] is None and meta["provider_record_id"] is None
        assert art.source_identity == meta["material_key"]      # C1：入库即写材料身份
    keys = [a.source_metadata["material_key"] for a in arts]
    assert len(set(keys)) == 3, "三条不同材料必须是三个材料键"

    with session_scope() as s:
        links = list(s.execute(select(MaterialLink).where(MaterialLink.source_id == sid)).scalars())
        assert len(links) == 3
        assert all(lk.link_kind == "exact" for lk in links)
        assert all(lk.is_primary_material for lk in links)
        states = list(s.execute(select(UserArticleState).where(
            UserArticleState.article_id.in_([a.article_id for a in arts]))).scalars())
        assert len(states) == 3


def test_ensure_legacy_triple_is_idempotent(env):
    """同一源连着调两次：行数与 ID 都不变（否则并发首采会制造同义骨架）。"""
    sid = _make_source(env, tag="idem-triple")
    with session_scope() as s:
        src = s.get(RegistrySource, sid)
        first = ensure_legacy_triple(s, src)
    with session_scope() as s:
        src = s.get(RegistrySource, sid)
        second = ensure_legacy_triple(s, src)
    assert first == second
    with session_scope() as s:
        assert s.execute(select(Publisher).where(Publisher.pub_id == first[0])).scalars().first()
        assert s.execute(select(Channel).where(Channel.ch_id == first[1])).scalars().first()
        assert s.execute(select(Endpoint).where(Endpoint.ep_id == first[2])).scalars().first()


# ============================================================ 2. 幂等 / 两条去重路径
def test_rerun_same_items_creates_zero_new(env):
    sid = _make_source(env, tag="rerun")
    items = _items("rerun", count=3)
    first = ingest_items(sid, items, run_id="r1")
    assert first["new_articles"] == 3

    # ① 原样重跑 → 全部按 canonical URL 命中
    second = ingest_items(sid, items, run_id="r2")
    assert second["new_articles"] == 0, second
    assert second["duplicates"] == 3
    assert second["linked"] == 0            # material_links 唯一键已存在，不再加边

    # ② 换 slug 但同一 canonical URL（跟踪参数 + 末尾斜杠 + 大写 host）→ 仍按 URL 去重
    variants = []
    for i, it in enumerate(items):
        variants.append(CollectedItem(
            url="%s/articles/%d/?utm_source=newsletter&utm_medium=email" % (
                "https://%s" % it.url.split("/")[2], i),
            title=it.title, summary=it.summary, published_at=it.published_at,
            guid="other-%d" % i))
    third = ingest_items(sid, variants, run_id="r3")
    assert third["new_articles"] == 0 and third["duplicates"] == 3, third

    # ③ 不同 URL、同标题同正文 → 内容指纹去重（collector_runner 的第二条路径）
    clone = [CollectedItem(url="https://%s/mirror/copy-0" % _host("rerun"),
                           title=items[0].title, summary=items[0].summary,
                           published_at=items[0].published_at)]
    fourth = ingest_items(sid, clone, run_id="r4")
    assert fourth["new_articles"] == 0 and fourth["duplicates"] == 1, fourth

    with session_scope() as s:
        src = s.get(RegistrySource, sid)
    assert len(_articles(src.legacy_ep_id)) == 3


# ============================================================ 3. 跨源同一材料
def test_same_material_from_other_source_links_instead_of_duplicating(env):
    """跨源策略（本文件锁定，两种情形分开断言）：

    A. **同一 canonical URL**（镜像/同一入口被两个源收录）：视为同一材料，**不新建 Article**，
       也不再写第二条边 —— `material_links` 的唯一键是 `(material_key, article_id)`，
       表建模的是"材料 ⇄ 文章"而不是"材料 ⇄ 来源"，同一篇文章只能有一条记录。
       信息不丢：两个 registry_source 最终都指向同一篇 `articles`（就是去重本身）。

    B. **同一份通稿、URL 与标题不同**（真正需要"跨源材料边"的情形）：内容指纹不同 →
       新 Article；材料键相同 → 追加一条 `reprint` 边（`is_primary_material=False`）。
       这条边就是 `events/cluster.py` 与 `signals/detector.py` 后面判断"多源同一材料"的依据。
    """
    sid_a = _make_source(env, tag="xa", host_tag="cross")
    sid_b = _make_source(env, tag="xb", host_tag="cross")
    item = _items("cross", count=1)[0]

    # ---- A. 同 URL
    assert ingest_items(sid_a, [item], run_id="a1")["new_articles"] == 1
    stats_b = ingest_items(sid_b, [item], run_id="b1")
    assert stats_b["new_articles"] == 0 and stats_b["duplicates"] == 1, stats_b
    assert stats_b["linked"] == 0                     # 同一篇文章不可能有两条边
    with session_scope() as s:
        ep_a = s.get(RegistrySource, sid_a).legacy_ep_id
        ep_b = s.get(RegistrySource, sid_b).legacy_ep_id
        assert ep_a != ep_b                           # 两个源各自的骨架 endpoint
        rows = list(s.execute(select(Article).where(Article.canonical_url == item.url)).scalars())
        assert len(rows) == 1, "跨源同 URL 不得重复建 Article"
        shared_id = rows[0].article_id
        key = rows[0].source_metadata["material_key"]

    # ---- B. 同材料、不同 URL/标题（镜像稿）
    mirror = CollectedItem(url="https://%s/mirror/1" % _host("cross"),
                          title="Mirrored wire copy: central bank rate decision",
                          summary=item.summary, published_at=item.published_at)
    stats_b2 = ingest_items(sid_b, [mirror], run_id="b2")
    assert stats_b2["new_articles"] == 1 and stats_b2["linked"] == 1, stats_b2
    with session_scope() as s:
        links = list(s.execute(select(MaterialLink).where(MaterialLink.material_key == key)
                               .order_by(MaterialLink.id)).scalars())
        assert len(links) == 2, [lk.article_id for lk in links]
        assert links[0].article_id == shared_id and links[0].is_primary_material
        assert links[0].link_kind == "exact" and links[0].source_id == sid_a
        assert not links[1].is_primary_material and links[1].link_kind == "reprint"
        assert links[1].source_id == sid_b
    assert len(_articles(ep_b)) == 1


# ============================================================ 4. 未知发布时间
def test_missing_published_at_stays_null(env):
    sid = _make_source(env, tag="nodate")
    item = CollectedItem(url="https://%s/articles/no-date" % _host("nodate"),
                         title="Undated policy statement released by the central bank",
                         summary=PUB_BODY, published_at=None)
    ingest_items(sid, [item], run_id="nd1")
    with session_scope() as s:
        ep_id = s.get(RegistrySource, sid).legacy_ep_id
    arts = _articles(ep_id)
    assert len(arts) == 1
    assert arts[0].published_at is None, "未知发布时间必须为 NULL，绝不填采集时间"
    assert arts[0].collected_at is not None and arts[0].discovered_at is not None
    assert arts[0].time_state == "UNKNOWN_DATE"


# ============================================================ 5. 初筛
def test_prefilter_rejects_junk_item_with_reason(env):
    sid = _make_source(env, tag="junk")
    junk = CollectedItem(url="https://%s/index" % _host("junk"), title="Home",
                         summary="")
    ok = _items("junk", count=1)[0]
    stats = ingest_items(sid, [junk, ok], run_id="j1")
    assert stats["new_articles"] == 2 and stats["filtered"] == 1, stats
    with session_scope() as s:
        ep_id = s.get(RegistrySource, sid).legacy_ep_id
        art = s.execute(select(Article).where(Article.ep_id == ep_id,
                                              Article.original_title == "Home")).scalars().first()
        assert art is not None and art.processing_status == "FILTERED"
        assert art.source_metadata["filtered_reason"] == "导航/栏目页标题"


# ============================================================ 6. FTS
def test_fts_rows_exist_for_created_articles(env):
    sid = _make_source(env, tag="fts")
    token = "ZebraFund%s" % uuid.uuid4().hex[:6]
    item = CollectedItem(url="https://%s/articles/%s" % (_host("fts"), token),
                         title="%s quarterly allocation report published" % token,
                         summary=PUB_BODY,
                         published_at=datetime(2026, 11, 25, 8, 0, tzinfo=timezone.utc))
    ingest_items(sid, [item], run_id="f1")
    with session_scope() as s:
        ep_id = s.get(RegistrySource, sid).legacy_ep_id
    arts = _articles(ep_id)
    assert len(arts) == 1
    from app.internal.schema import fts_search
    hits = [aid for aid, _score in fts_search(token, limit=20)]
    assert arts[0].article_id in hits, "入库后必须同步 FTS（否则搜索里查不到）"


# ============================================================ 7. execute_source 接线
class _FakeAdapter:
    """假适配器：不发网络，直接给条目（本用例只验证"采集 → 落库"的接线）。"""

    adapter_name = "fake_feed"
    kind = "feed"

    def __init__(self, items):
        self._items = items

    def collect(self, ctx):  # noqa: ANN001
        return AdapterResult(ok=True, items=list(self._items), http_status=200,
                             observed_format="rss", note="fake", elapsed_ms=1)


def test_execute_source_reports_new_articles(env, monkeypatch):
    sid = _make_source(env, tag="exec")
    items = _items("exec", count=2)
    fake = _FakeAdapter(items)
    monkeypatch.setattr(registry_runner.adapters, "resolve_adapter",
                        lambda kind, observed_format=None: fake)
    monkeypatch.setattr(registry_runner, "default_client", lambda **kw: object())

    out = registry_runner.execute_source(sid)
    assert out["ok"] is True and out["path"] == "adapter"
    assert out["items"] == 2
    assert out["new_articles"] == 2, out
    assert out["duplicates"] == 0 and out["ingest_error"] is None

    with session_scope() as s:
        ep_id = s.get(RegistrySource, sid).legacy_ep_id
    assert len(_articles(ep_id)) == 2

    # 再采一次（同一条目）：计数如实报告"全是重复"，且不新增材料
    again = registry_runner.execute_source(sid)
    assert again["new_articles"] == 0 and again["duplicates"] == 2, again
    assert len(_articles(ep_id)) == 2


def test_execute_source_still_delegates_real_legacy_source(env, monkeypatch):
    """有 legacy_ep_id 但**没有订阅**的骨架 endpoint 不得被转发给 collector_runner
    （否则首采之后再采必然 "端点或订阅不存在"）。真正的老源（有订阅）仍走转发。"""
    from app.models import Subscription
    sid = _make_source(env, tag="legacy")
    items = _items("legacy", count=1)
    ingest_items(sid, items, run_id="lg1")                       # 造出骨架 endpoint
    with session_scope() as s:
        ep_id = s.get(RegistrySource, sid).legacy_ep_id
    assert registry_runner._has_runtime_subscription(ep_id) is False

    fake = _FakeAdapter(items)
    monkeypatch.setattr(registry_runner.adapters, "resolve_adapter",
                        lambda kind, observed_format=None: fake)
    monkeypatch.setattr(registry_runner, "default_client", lambda **kw: object())
    out = registry_runner.execute_source(sid)
    assert out["path"] == "adapter" and out["duplicates"] == 1, out

    with session_scope() as s:                       # 补一条订阅 → 变成"真老源"
        s.add(Subscription(ep_id=ep_id, ch_id=None, pub_id=None, enabled=True,
                           frequency_minutes=60, priority=100, collector="rss"))
    try:
        assert registry_runner._has_runtime_subscription(ep_id) is True
    finally:                                          # 订阅必须立刻清掉：它是共享测试库的状态
        with session_scope() as s:
            s.execute(text("DELETE FROM subscriptions WHERE ep_id=:e"), {"e": ep_id})
