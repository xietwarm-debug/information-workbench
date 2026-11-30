"""
adm_repro.py —— 复现 AUD-ADM-01 / AUD-SCH-02（before/after 同一脚本，绝不触外网）

用例 1（AUD-ADM-01 admission）：新建一条**没有任何 probe、quality=0** 的候选源，
    依次 PATCH probed → verified → active + enabled=true，看每一步的返回
    （200 字典 / 4xx 信封），以及该源是否进入 `_due_candidates`。

用例 2（AUD-SCH-02 paused_execution）：源**已认领排队**后被置 enabled=false，
    再调用真实执行器 `execute_source()`，用 MockTransport 统计"真实发出的 HTTP 请求数"。
    审计原证据：适配器照常 collect、请求照常发出、outcome.ok=True。
    修复后期望：外部请求数 = 0，outcome 标记 cancelled/released。

用法：
    $py research/v0.6.2/experiments/adm_repro.py --label before
    $py research/v0.6.2/experiments/adm_repro.py --label after
输出：research/v0.6.2/records/adm_repro/<label>.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[3]
DB = os.environ.get("IW_DB_PATH") or str(REPO / "data/runtime/v062_adm.db")
os.environ.setdefault("IW_DB_PATH", DB)
os.environ.setdefault("IW_REGISTRY_JS_RENDER", "false")
os.environ.setdefault("IW_SCHEDULER", "false")


def _early_backend() -> Path:
    """`--backend PATH` 允许对**基线代码副本**跑同一脚本（before/after 同一套用例）。"""
    argv = sys.argv[1:]
    for i, arg in enumerate(argv):
        if arg == "--backend" and i + 1 < len(argv):
            return Path(argv[i + 1]).resolve()
        if arg.startswith("--backend="):
            return Path(arg.split("=", 1)[1]).resolve()
    return Path(os.environ.get("IW_REPRO_BACKEND") or str(REPO / "backend")).resolve()


BACKEND = _early_backend()
sys.path.insert(0, str(BACKEND))

OUT = REPO / "research/v0.6.2/records/adm_repro"

import httpx  # noqa: E402

from app.api.registry import patch_source  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.registry import fetch, health_service  # noqa: E402
from app.registry.adapters import base as adapter_base  # noqa: E402
from app.registry.models import RegistrySource  # noqa: E402
from app.scheduler import registry_runner  # noqa: E402

ADM_ID = "src_admrepro000000001"        # 用例 1 的合成候选
PAUSE_ID = "src_admrepro000000002"      # 用例 2 的合成源
RSS = (b"<?xml version='1.0'?><rss version='2.0'><channel><title>repro</title>"
       b"<item><title>a</title><link>https://example.com/a</link>"
       b"<pubDate>Mon, 30 Nov 2026 00:00:00 GMT</pubDate>"
       b"<description>hello world</description></item></channel></rss>")


def _result_of(out) -> dict:
    """把 patch_source 的返回统一成"可比较的响应码 + 原因码"。"""
    if isinstance(out, dict):
        return {"http_status": 200, "kind": "dict", "changed": out.get("changed"),
                "status": (out.get("source") or {}).get("status"),
                "enabled": (out.get("source") or {}).get("enabled")}
    body = getattr(out, "body", b"")
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:  # noqa: BLE001
        payload = {}
    err = payload.get("error") or {}
    return {"http_status": getattr(out, "status_code", None), "kind": type(out).__name__,
            "code": err.get("code"), "message": err.get("message"),
            "checks": (err.get("detail") or {}).get("checks")}


def _cleanup(ids: list[str]) -> None:
    from sqlalchemy import text
    with session_scope() as s:
        for sid in ids:
            for table in ("probe_runs", "source_health", "source_status_history",
                          "review_queue", "source_drift_events"):
                try:
                    s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
                except Exception:  # noqa: BLE001
                    pass
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})


def _make_source(sid: str, *, status: str, enabled: bool) -> None:
    with session_scope() as s:
        org = s.query(RegistrySource).first().organization_id
        row = s.get(RegistrySource, sid)
        if row is None:
            row = RegistrySource(
                source_id=sid, organization_id=org, publisher_key="pub_admrepro",
                publisher_name="adm repro", independence_key="admrepro-indep",
                display_name="adm repro %s" % sid[-3:], endpoint="https://example.com/repro",
                endpoint_url_key="https://example.com/repro?%s" % sid, endpoint_kind="rss",
                adapter="feed_default", access_mode="open", status=status,
                quality_score=0.0, quality_tier="E", enabled=enabled, soft_deleted=False,
                priority_class=90, poll_interval_minutes=360,
                request_budget_per_run=6, max_items=20)
            s.add(row)
        else:
            row.status = status
            row.enabled = enabled
        s.flush()


def case_admission() -> dict:
    """零证据候选的"爬状态机"：合法元数据迁移必须仍然放行，**任何"变可调度"必须被拒**。"""
    _make_source(ADM_ID, status="candidate", enabled=False)
    chain = [
        {"status": "probed"},                        # ① 合法元数据迁移（不是启用）
        {"status": "verified"},                      # ② 合法元数据迁移（不是启用）
        {"status": "active", "enabled": True},       # ③ 审计攻击：零证据直接变可调度
        {"enabled": True},                           # ④ 审计攻击：只改 enabled
        {"status": "active"},                        # ⑤ 审计攻击：只改 status（enabled 已被 ④ 拒）
    ]
    steps = []
    for payload in chain:
        out = patch_source(ADM_ID, dict(payload))
        steps.append({"request": payload, **_result_of(out)})
    with session_scope() as s:
        row = s.get(RegistrySource, ADM_ID)
        state = {"status": row.status, "enabled": bool(row.enabled),
                 "quality_score": row.quality_score}
    due = ADM_ID in [x.source_id for x in health_service._due_candidates(datetime.utcnow())]  # noqa: SLF001
    with session_scope() as s:
        probes = s.execute(
            __import__("sqlalchemy").text("SELECT COUNT(*) FROM probe_runs WHERE source_id=:s"),
            {"s": ADM_ID}).scalar()
    # 再验一次"仅 enabled"的纯属性攻击（源仍是 candidate）
    _make_source(ADM_ID + "9", status="candidate", enabled=False)
    only_enabled = _result_of(patch_source(ADM_ID + "9", {"enabled": True}))
    return {"steps": steps, "final_state": state, "probe_rows": int(probes or 0),
            "in_due_candidates": bool(due),
            "only_enabled_on_candidate": only_enabled,
            "admitted_via_patch": bool(state["enabled"]) and bool(state["status"] == "active")}


def case_paused() -> dict:
    _make_source(PAUSE_ID, status="verified", enabled=True)
    # 排到队列里（= 已认领），然后再停用：这正是审计的"认领后暂停"场景。
    with session_scope() as s:
        row = s.get(RegistrySource, PAUSE_ID)
        row.next_run_at = datetime.utcnow() - timedelta(hours=1)
    claimed = health_service.claim_due(5, now=datetime.utcnow(), worker_id="repro-worker")
    paused = patch_source(PAUSE_ID, {"enabled": False})
    calls = {"collect": 0, "http": 0}

    def respond(request: httpx.Request) -> httpx.Response:
        calls["http"] += 1
        return httpx.Response(200, content=RSS, headers={"content-type": "application/rss+xml"})

    class CountingAdapter:
        adapter_name = "repro"
        kind = "rss"

        def collect(self, ctx):
            calls["collect"] += 1
            out, early = adapter_base.fetch_once(ctx)
            calls["adapter_attempts"] = int(getattr(out, "attempts", 0) or 0)
            return adapter_base.AdapterResult(ok=True, items=[]) if early is None else early

    real_client_cls = httpx.Client

    def _client_factory(*a, **kw):
        kw.pop("transport", None)
        kw.pop("verify", None)
        return real_client_cls(transport=httpx.MockTransport(respond))

    # 让被测客户端用 MockTransport、关掉钉扎（不触外网、不做 DNS），并去掉每日预算记账
    built: dict = {}
    if hasattr(registry_runner, "_build_client"):
        _real_build = registry_runner._build_client

        def _build(**kw):
            c = _real_build(**kw)
            c.pin_dns = False
            c.daily = None
            built["client"] = c
            return c
        build_patch = patch.object(registry_runner, "_build_client", _build)
    else:                                    # 基线代码：execute_source 直接调 default_client
        def _legacy_build(**kw):
            c = fetch.HttpClient(sleep=False, pin_dns=False)
            built["client"] = c
            return c
        build_patch = patch.object(registry_runner, "default_client", _legacy_build)

    outcome: dict
    with patch.object(registry_runner.adapters, "resolve_adapter",
                      lambda *a, **k: CountingAdapter()), \
            build_patch, \
            patch.object(fetch.httpx, "Client", _client_factory), \
            patch.object(fetch, "assert_safe_url",
                         lambda u: fetch.DNSResult("example.com", True, ["93.184.216.34"])):
        outcome = registry_runner.execute_source(PAUSE_ID, now=datetime.utcnow())
    keep = {k: outcome.get(k) for k in
            ("ok", "error_type", "reason_code", "cancelled", "claim_state", "released",
             "budget_used", "budget_left", "budget_denied", "http_attempts", "skipped")}
    with session_scope() as s:
        row = s.get(RegistrySource, PAUSE_ID)
        after = {"enabled": bool(row.enabled), "claimed_at": str(row.claimed_at)}
    health_service.release_claim([PAUSE_ID])
    return {"claimed_in_queue": PAUSE_ID in claimed,
            "pause_result": _result_of(paused),
            "adapter_collect_calls": calls["collect"],
            "external_http_requests": calls["http"],
            "adapter_reported_attempts": calls.get("adapter_attempts", 0),
            "outcome": keep, "db_after": after,
            "client_stats": dict(getattr(built.get("client"), "stats", {}) or {})}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="before")
    ap.add_argument("--backend", default=str(BACKEND))
    args = ap.parse_args(argv)
    OUT.mkdir(parents=True, exist_ok=True)
    try:
        result = {"label": args.label, "at": datetime.utcnow().isoformat() + "Z",
                  "baseline": "e7a4ead", "db": DB, "backend": str(BACKEND),
                  "admission": case_admission(), "paused_execution": case_paused()}
    finally:
        _cleanup([ADM_ID, ADM_ID + "9", PAUSE_ID])
    path = OUT / ("%s.json" % args.label)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    print("\nwritten:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
