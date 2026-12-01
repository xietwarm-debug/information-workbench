"""
test_v062_admission.py —— AUD-ADM-01 回归：**唯一生产准入服务** + 所有启用路径都必须过它。

覆盖的验收条件（审计原文）：
  * 候选（无 probe）、无正文、索引伪 primary、过期 probe **都不能**人工启用；
  * 合格正例**能**启用（不是"全关闭即安全"的伪通过）；
  * 导入与迁移的默认值是 `enabled=false`；
  * `assert_signal_safety()` 在**生产启用路径**上真的被调用（不再是只读包装）；
  * 拒绝必须留痕（复核队列 `ADMISSION_DENIED`），不能静默失败。

所有用例都在测试库（conftest 的临时库）里跑，绝不连外网。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from app.db import session_scope
from app.registry import admission, health_service, identity, service
from app.registry.models import ProbeRun, RegistrySource, ReviewQueueItem, SourceStatusHistory
from app.scheduler import registry_runner

API = "/api/v1/registry"
ORG_ID = "org_v062adm"
# 新鲜度检查是相对"真实当前时间"的：固定一个过去的 NOW 会让 probe 立刻变成"过期"，
# 因此这里用真实 utcnow 作为基准（用例之间仍互不影响）。
NOW = datetime.utcnow().replace(microsecond=0)

_CREATED: list[str] = []


# ============================================================ fixtures / 工具
@pytest.fixture(scope="module", autouse=True)
def _db(db):
    yield db


@pytest.fixture(scope="module", autouse=True)
def _cleanup(db):
    yield
    with session_scope() as s:
        for sid in _CREATED:
            for table in ("probe_runs", "source_health", "source_status_history",
                          "source_drift_events"):
                s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
            s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"), {"sid": sid})
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})
        s.execute(text("DELETE FROM organizations WHERE organization_id=:oid "
                       "AND NOT EXISTS (SELECT 1 FROM registry_sources "
                       "WHERE organization_id=:oid)"), {"oid": ORG_ID})


def _make_source(*, tag: str, status: str = "candidate", enabled: bool = False,
                 role: str = "primary", endpoint: str | None = None,
                 quality: float | None = 0.0, tier: str | None = "E",
                 access_mode: str = "open", robots: str | None = "allowed") -> str:
    sid = identity.make_id("source", "v062adm", tag)
    suffix = uuid.uuid4().hex[:6]
    with session_scope() as s:
        org = service.ensure_organization(s, organization_id=ORG_ID,
                                         display_name="v0.6.2 准入测试机构",
                                         endpoint="http://127.0.0.1/")
        row = RegistrySource(
            source_id=sid, organization_id=org.organization_id,
            publisher_key="pub_v062adm", publisher_name="v0.6.2 pub",
            independence_key="v062adm-%s" % tag, role=role, publisher_role=role,
            display_name="v0.6.2 %s" % tag,
            endpoint=endpoint or "https://%s.v062.example/feed.xml" % tag,
            endpoint_url_key="//v062.example/%s?s=%s" % (tag, suffix),
            endpoint_kind="rss", adapter="feed_default", access_mode=access_mode,
            status=status, quality_score=quality, quality_tier=tier,
            priority_class=20, poll_interval_minutes=60, next_run_at=None,
            enabled=enabled, soft_deleted=False, request_budget_per_run=3, max_items=20,
            legal={"robots_status": robots} if robots else None)
        s.add(row)
        s.flush()
        service.record_initial_status(s, sid, status)
        service.ensure_health(s, sid)
    _CREATED.append(sid)
    return sid


def _add_probe(source_id: str, *, days_ago: float = 0.0, sample_parsed: bool = True,
               sample_obtained: bool = True, robots: str = "allowed",
               text_chars: int = 1200, failure: str | None = None) -> str:
    pid = identity.make_id("probe", "v062adm", source_id + str(days_ago) + uuid.uuid4().hex[:4])
    with session_scope() as s:
        s.add(ProbeRun(
            record={"configuration_fingerprint": admission.configuration_fingerprint(s.get(RegistrySource, source_id))},
            probe_id=pid, source_id=source_id, run_kind="manual", tested_at=NOW - timedelta(days=days_ago),
            official_entry_reachable=True, endpoint_reachable=True,
            sample_obtained=sample_obtained, sample_parsed=sample_parsed,
            http_status=200, observed_format="rss" if sample_parsed else "not_probed",
            robots_status=robots, attempts=1, text_chars=text_chars if sample_parsed else 0,
            date_available=sample_parsed, failure_reason=failure))
    return pid


# ============================================================ 1. API PATCH 不得伪造准入
def test_patch_cannot_make_zero_evidence_candidate_schedulable(client):
    """审计原反例：candidate → probed → verified → active + enabled 全部 200 且进入调度队列。"""
    sid = _make_source(tag="zero")
    ok1 = client.patch("%s/sources/%s" % (API, sid), json={"status": "probed"})
    assert ok1.status_code == 200, ok1.text            # 合法元数据迁移仍然放行
    ok2 = client.patch("%s/sources/%s" % (API, sid), json={"status": "verified"})
    assert ok2.status_code == 200, ok2.text

    denied = client.patch("%s/sources/%s" % (API, sid),
                          json={"status": "active", "enabled": True})
    assert denied.status_code == 409, denied.text
    err = denied.json()["error"]
    assert err["code"] == "ADMISSION_DENIED"
    assert "NO_PROBE" in err["detail"]["failed_codes"]
    assert {c["name"] for c in err["detail"]["checks"]} >= {"probe_present", "quality",
                                                            "sample_parsed", "signal_safety"}

    denied2 = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert denied2.status_code == 422, denied2.text
    assert denied2.json()["error"]["code"] == "ADMISSION_DENIED"

    # 状态与 enabled 都没变；也没有进入调度候选
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.status == "verified" and row.enabled is False
        assert row.next_run_at is None
        codes = {r.reason_code for r in s.query(ReviewQueueItem).filter(
            ReviewQueueItem.subject_id == sid).all()}
    assert "ADMISSION_DENIED" in codes, "拒绝启用必须留痕（复核队列）"
    assert sid not in [r.source_id for r in health_service._due_candidates(  # noqa: SLF001
        NOW + timedelta(minutes=30))]


def test_candidate_cannot_be_enabled_directly(client):
    sid = _make_source(tag="cand")
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422
    assert r.json()["error"]["detail"]["decision_code"] == "STATUS_NOT_ADMITTABLE"


# ============================================================ 2. 四类"不能启用"的反例
def test_index_pseudo_primary_cannot_be_enabled(client):
    """声明 primary 但入口是索引库：入口不算独立一手来源，不能自动启用。"""
    sid = _make_source(tag="idx", status="verified", role="primary", quality=88.0, tier="A",
                       endpoint="https://api.crossref.org/works?query=ai")
    _add_probe(sid)
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422, r.text
    detail = r.json()["error"]["detail"]
    assert "INDEX_PSEUDO_PRIMARY" in detail["failed_codes"]
    assert "not_index_pseudo_primary" in {c["name"] for c in detail["checks"]}


def test_stale_probe_cannot_be_enabled(client):
    sid = _make_source(tag="stale", status="verified", quality=70.0, tier="B")
    _add_probe(sid, days_ago=40)                       # 40 天前 → 过期
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422, r.text
    codes = r.json()["error"]["detail"]["failed_codes"]
    assert "PROBE_STALE" in codes


def test_no_body_cannot_be_enabled_when_text_required():
    """正文可用性按策略要求：`require_text=True` 时无正文一律不放行（admit 层）。"""
    sid = _make_source(tag="nobody", status="verified", quality=70.0, tier="B")
    _add_probe(sid, text_chars=0)
    with session_scope() as s:
        d = admission.admit(s, sid, actor="test", reason="正文要求", target_enabled=True,
                            require_text=True, now=NOW)
    assert not d.ok
    assert "NO_BODY_TEXT" in [c.code for c in d.failed]
    # 同一源在不要求正文时是可以通过的（证明拒绝确实来自"正文"这一项）
    with session_scope() as s:
        d2 = admission.admit(s, sid, actor="test", reason="不要求正文", target_enabled=True,
                             require_text=False, now=NOW)
    assert d2.ok, d2.as_dict()


def test_non_primary_role_cannot_be_enabled(client):
    sid = _make_source(tag="agg", status="verified", role="aggregator", quality=80.0, tier="A")
    _add_probe(sid)
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422
    assert "NON_PRIMARY_ROLE" in r.json()["error"]["detail"]["failed_codes"]


def test_blocked_access_mode_cannot_be_enabled(client):
    sid = _make_source(tag="blocked", status="verified", quality=80.0, tier="A",
                       access_mode="blocked")
    _add_probe(sid)
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422
    assert "ACCESS_MODE_NOT_COLLECTABLE" in r.json()["error"]["detail"]["failed_codes"]


def test_robots_disallow_cannot_be_enabled(client):
    sid = _make_source(tag="robots", status="verified", quality=80.0, tier="A")
    _add_probe(sid, robots="disallowed")
    r = client.patch("%s/sources/%s" % (API, sid), json={"enabled": True})
    assert r.status_code == 422
    assert "ROBOTS_DISALLOWED" in r.json()["error"]["detail"]["failed_codes"]


# ============================================================ 3. 正例：合格源能启用
def test_qualified_source_is_admitted_and_scheduled(client):
    sid = _make_source(tag="good", status="verified", quality=78.0, tier="B")
    pid = _add_probe(sid)
    pre = client.get("%s/sources/%s/admission" % (API, sid))
    assert pre.status_code == 200, pre.text
    assert pre.json()["admission"]["ok"] is True
    assert pre.json()["pause"]["allowed"] is False        # 还没启用

    ok = client.patch("%s/sources/%s" % (API, sid),
                      json={"status": "active", "enabled": True,
                            "reason": "单测：合格源启用"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body["source"]["status"] == "active" and body["source"]["enabled"] is True
    assert "enabled" in body["changed"]

    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.enabled is True and row.status == "active"
        assert row.next_run_at is not None
        receipts = [e for e in (row.evidence or []) if isinstance(e, dict)
                    and e.get("kind") == "admission"]
        assert receipts and receipts[-1]["code"] == "ADMITTED"
        assert receipts[-1]["probe_id"] == pid
        assert {c["name"] for c in receipts[-1]["checks"]} >= {"probe_present", "probe_fresh",
                                                              "sample_parsed", "quality",
                                                              "role_primary", "robots_allowed",
                                                              "signal_safety"}
        hist = s.query(SourceStatusHistory).filter(
            SourceStatusHistory.source_id == sid,
            SourceStatusHistory.to_status == "active").first()
        assert hist is not None, "状态迁移必须留痕"
    assert sid in [r.source_id for r in health_service._due_candidates(  # noqa: SLF001
        NOW + timedelta(minutes=30))]


def test_disable_is_always_allowed_and_cancels():
    """停用是"收紧"，永远放行；且立刻让调度侧的暂停闸门失效（无需等缓存 TTL）。"""
    sid = _make_source(tag="pause", status="active", enabled=True, quality=80.0, tier="A")
    _add_probe(sid)
    admission.note_pause(sid)
    assert admission.pause_state(sid).allowed is True
    from app.api.registry import patch_source
    out = patch_source(sid, {"enabled": False, "reason": "单测：停用"})
    assert isinstance(out, dict) and "enabled" in out["changed"]
    assert admission.pause_state(sid).allowed is False     # note_pause 已让缓存失效


# ============================================================ 4. 调度侧在认领/执行前也要过闸门
def test_scheduler_skips_paused_source_after_claim(db):
    """认领后、执行前暂停 → 执行器拿不到任何新请求，认领释放，且留痕。"""
    sid = _make_source(tag="fence", status="active", enabled=True, quality=80.0, tier="A")
    _add_probe(sid)
    with session_scope() as s:
        assert admission.enable_source(s, sid, actor="test", reason="valid scheduling fixture", now=NOW).ok
        row = s.get(RegistrySource, sid)
        row.next_run_at = NOW
        row.priority_class = -1000          # 保证本轮唯一被认领者（测试库是共享的）
    from app.api.registry import patch_source
    seen: list[str] = []

    def _executor(source_id: str, *, now=None):
        seen.append(source_id)
        patch_source(source_id, {"enabled": False})     # 认领之后、执行之前被停用
        return registry_runner.execute_source(source_id, now=now)

    res = registry_runner.run_due_sources(1, now=NOW, executor=_executor, concurrency=1)
    assert res["claimed_ids"] == [sid], res
    assert seen == [sid], "执行器确实被调用了（否则用例没有证明力）"
    mine = [r for r in res["results"] if r["source_id"] == sid][0]
    assert mine.get("cancelled") is True
    assert mine.get("claim_state") == "released"
    assert res["cancelled"] == 1 and res["released"] == 1
    with session_scope() as s:
        row = s.get(RegistrySource, sid)
        assert row.claimed_at is None, "已认领未执行的任务必须立即释放"
        trace = s.query(SourceStatusHistory).filter(
            SourceStatusHistory.source_id == sid,
            SourceStatusHistory.reason_code == "PAUSED_CANCEL").first()
        assert trace is not None, "暂停收尾必须留痕"


# ============================================================ 5. 导入 / 迁移默认关闭
def test_import_commit_defaults_to_disabled(db):
    """导入 commit 出来的新源必须 enabled=false（启用只能经准入）。

    直接走 `import_service._apply_record()` 的 create 分支（commit_batch 用的就是它），
    避免触发真实 probe 与 legacy 三件套写入，也不破坏其它用例的行数断言。
    """
    import uuid as _uuid
    from pathlib import Path
    from app.registry import import_service

    docs = Path(__file__).resolve().parents[2] / "docs" / "v0.6" / "source_engineering"
    csv_path = docs / "08_VALIDATED_EXPERIMENTAL_SOURCES.csv"
    if not csv_path.exists():                                    # pragma: no cover
        pytest.skip("seed CSV 不存在")
    rec = dict(import_service.load_records(csv_path.read_text(encoding="utf-8-sig"), "csv")[0])
    tag = _uuid.uuid4().hex[:6]
    rec["source_id"] = identity.make_id("source", "v062adm", "import-" + tag)
    rec["endpoint"] = "https://import-%s.v062.example/feed.xml" % tag
    rec["publisher_name"] = "v0.6.2 import %s" % tag
    with session_scope() as s:
        action, sid = import_service._apply_record(s, rec, actor="unit-test",  # noqa: SLF001
                                                   batch_id="v062-import")
        _CREATED.append(sid)
        row = s.get(RegistrySource, sid)
        assert action == "create", action
        assert row is not None and row.enabled is False, "导入默认必须是关闭（AUD-ADM-01）"
        assert row.next_run_at is None


def test_schema_default_enabled_is_zero(db):
    """迁移/建库层默认值：不带 enabled 列的裸 INSERT 落库必须是 0。"""
    sid = identity.make_id("source", "v062adm", "raw-" + uuid.uuid4().hex[:6])
    suffix = uuid.uuid4().hex[:6]
    with session_scope() as s:
        s.execute(text(
            "INSERT INTO registry_sources(source_id, organization_id, publisher_key, "
            "independence_key, publisher_role, role, display_name, endpoint, endpoint_url_key, "
            "endpoint_kind, adapter, access_mode, status, created_at, updated_at) "
            "VALUES(:sid, :oid, 'pub_raw', 'v062adm-raw', 'primary', 'primary', 'raw insert', "
            "'https://raw.v062.example/f.xml', :uk, 'rss', 'feed_default', 'open', 'candidate', "
            "datetime('now'), datetime('now'))"),
            {"sid": sid, "oid": ORG_ID, "uk": "//raw.v062.example/%s" % suffix})
    _CREATED.append(sid)
    with session_scope() as s:
        enabled = s.execute(text("SELECT enabled FROM registry_sources WHERE source_id=:s"),
                            {"s": sid}).scalar()
    assert int(enabled) == 0


# ============================================================ 6. CLI / 批量启用走同一服务
def test_enable_batch_script_uses_admission_service():
    """v0.6.1 的批量启用脚本只是研究脚本；v0.6.2 的副本必须调统一准入服务。"""
    import importlib.util
    from pathlib import Path
    path = (Path(__file__).resolve().parents[2] / "research/v0.6.2/scripts/enable_batch.py")
    if not path.exists():                                        # pragma: no cover
        pytest.skip("v0.6.2 enable_batch 副本不存在")
    spec = importlib.util.spec_from_file_location("v062_enable_batch", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert hasattr(mod, "enable_ids")
    bad = _make_source(tag="clibad")                              # 候选：无证据
    good = _make_source(tag="cligood", status="verified", quality=75.0, tier="B")
    _add_probe(good)
    out = mod.enable_ids([bad, good], actor="unit-test", reason="脚本准入")
    assert bad in out["refused"] and good in out["enabled"]
    with session_scope() as s:
        assert s.get(RegistrySource, bad).enabled is False
        assert s.get(RegistrySource, good).enabled is True
