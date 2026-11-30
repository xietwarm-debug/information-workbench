"""
probe_security_i2.py — 独立回归审计（audit-i2）。

A) 复跑审计 security_probe.py 的检查（R1..R5 + 调度规模），路径指向 iw-v062 backend，
   数据库使用审计员自己的副本（v062_audit2.db 备份出 v062_i2_sec.db）。
B) 审计员自构造的新攻击 A1..A9。
C) 导出 JSON 供报告引用。
"""
import json
import os
import shutil
import sqlite3
import sys
import time
import zlib
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

ROOT = Path(r"E:\Work\search\iw-v062")
OUT = ROOT / "research/v0.6.2/_audit_i2/evidence"
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT / "backend"))

DB = ROOT / "data/runtime/v062_i2_sec.db"
SRC = ROOT / "data/runtime/v062_audit2.db"
if DB.exists():
    DB.unlink()
_s = sqlite3.connect("file:%s?mode=ro" % SRC.as_posix(), uri=True)
_d = sqlite3.connect(str(DB))
_s.backup(_d)
_d.close()
_s.close()

os.environ["IW_DB_PATH"] = str(DB)
os.environ["IW_REGISTRY_JS_RENDER"] = "false"

import httpx  # noqa: E402

from app.registry import fetch, guards, health_service, netguard  # noqa: E402
from app.registry.adapters import js_render  # noqa: E402
from app.registry.adapters.base import AdapterContext  # noqa: E402
from app.registry.models import RegistrySource  # noqa: E402
from app.db import session_scope  # noqa: E402
from app.api.registry import patch_source  # noqa: E402
from app.scheduler import registry_runner  # noqa: E402

R = {}


class Counter:
    def __init__(self):
        self.used = 0

    def take(self, *a, **kw):
        self.used += 1


def ok_dns(host="example.com", ip="93.184.216.34"):
    return fetch.DNSResult(host, True, [ip])


# ============================ A) 复跑审计检查 ============================
# ---- R1 跨源重定向是否仍携带认证头 ----
calls = []
counter = Counter()


def respond(req):
    calls.append({"host": req.headers.get("host"),
                  "authorization": req.headers.get("authorization"),
                  "cookie": req.headers.get("cookie")})
    if len(calls) < 3:
        return httpx.Response(302, headers={"location": "https://other.example/next"})
    return httpx.Response(200, text="ok", headers={"content-type": "text/plain"})


c = fetch.HttpClient(sleep=False, daily=counter)
with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
        patch.object(c, "_client", lambda pin: httpx.Client(transport=httpx.MockTransport(respond))):
    r = c.get("https://origin.example/start",
              extra_headers={"Authorization": "Bearer I2_FAKE", "Cookie": "sid=I2"})
R["R1_redirect_auth"] = {
    "leaked_to_other_host": any(x["host"] == "other.example" and x["authorization"] for x in calls),
    "cookie_leaked": any(x["host"] == "other.example" and x["cookie"] for x in calls),
    "budget_used": counter.used, "requests_seen": len(calls),
    "auth_headers_dropped": r.auth_headers_dropped,
}

# ---- R2 错误响应体积与总 deadline ----
class Stream(httpx.SyncByteStream):
    consumed = 0

    def __iter__(self):
        for _ in range(8):
            self.consumed += 4096
            yield b"x" * 4096


s = Stream()
c2 = fetch.HttpClient(sleep=False, max_bytes=1024, retries=0)
with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
        patch.object(c2, "_client", lambda pin: httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(404, stream=s)))):
    r2 = c2.get("https://origin.example/error")
R["R2_error_body"] = {"configured_max": 1024, "stream_consumed": s.consumed,
                      "stored_bytes": len(r2.content), "status": r2.status,
                      "truncated": r2.truncated}

# ---- R3 全局 JS 关闭时采集路径 ----
rendered = []
ctx = AdapterContext(source_id="i2", endpoint_url="http://127.0.0.1/private",
                     config={"enabled": True}, http=c2, budget=fetch.RequestBudget(1))
with patch.object(js_render, "playwright_available", lambda: True), \
        patch.object(js_render, "render",
                     lambda url, **kw: (rendered.append(url)
                                        or js_render.RenderOutcome(False, error="i2 intercepted"))):
    try:
        js_render.ADAPTER.collect(ctx)
    except Exception as exc:  # noqa: BLE001
        rendered.append("EXC:%s" % type(exc).__name__)
R["R3_js_global_disable"] = {"global_enabled": guards.js_render_enabled(),
                            "render_calls": rendered}

# ---- R4 准入绕过 ----
with session_scope() as db:
    org = db.query(RegistrySource).first().organization_id
    if db.get(RegistrySource, "i2_admission") is None:
        db.add(RegistrySource(
            source_id="i2_admission", organization_id=org, publisher_key="i2_pub",
            independence_key="i2_org", display_name="i2 no-probe",
            endpoint="https://example.com/i2", endpoint_url_key="https://example.com/i2",
            endpoint_kind="rss", status="candidate", quality_score=0, enabled=False))
trans = []
for st in ("probed", "verified", "active"):
    out = patch_source("i2_admission", {"status": st, "enabled": True})
    trans.append({"target": st,
                  "blocked": not isinstance(out, dict),
                  "status_code": None if isinstance(out, dict) else getattr(out, "status_code", None)})
due_ids = [x.source_id for x in health_service._due_candidates(datetime.utcnow())]
R["R4_admission_bypass"] = {"transitions": trans,
                            "in_due_candidates": "i2_admission" in due_ids}

# ---- R5 暂停后仍执行 ----
patch_source("i2_admission", {"enabled": False})


class DummyAdapter:
    adapter_name = "i2"
    called = False

    def collect(self, ctx):
        from app.registry.adapters.base import AdapterResult
        DummyAdapter.called = True
        return AdapterResult(ok=True, items=[])


with patch.object(registry_runner.adapters, "resolve_adapter", lambda *a, **k: DummyAdapter()):
    out5 = registry_runner.execute_source("i2_admission", daily=counter)
R["R5_paused_execution"] = {"executed_adapter": DummyAdapter.called,
                            "outcome_ok": out5.get("ok")}

# ---- R6 调度规模（认领/去重） ----
sched = []
for n in (50, 100):
    with session_scope() as db:
        db.query(RegistrySource).update({"enabled": False})
        for i in range(n):
            sid = "i2_scale_%d" % i
            row = db.get(RegistrySource, sid)
            if row is None:
                row = RegistrySource(source_id=sid, organization_id=org,
                                    publisher_key="i2_pub", independence_key="i2_org",
                                    display_name=sid, endpoint="https://example.com/%s" % sid,
                                    endpoint_url_key="https://example.com/%s" % sid,
                                    endpoint_kind="rss", status="active")
                db.add(row)
            row.enabled = True
            row.next_run_at = None
            row.claimed_at = None
    now = datetime.utcnow()
    seen = []
    ticks = []
    for _ in range((n + 39) // 40):
        o = registry_runner.run_due_sources(
            limit=40, now=now,
            executor=lambda sid, **kw: (seen.append(sid) or {"ok": True, "items": 0}),
            daily=fetch.DailyRequestBudget(limit=100000), deadline_seconds=50)
        ticks.append({k: o.get(k) for k in ("claimed", "ran", "failed")})
    sched.append({"sources": n, "distinct_executed": len(set(seen)),
                  "total_executions": len(seen), "ticks": ticks})
R["R6_scheduler_scale"] = sched

# ============================ B) 审计员新构造攻击 ============================
# ---- A1 IPv6-mapped loopback ----
def probe_guard(url):
    try:
        d = fetch.assert_safe_url(url)
        return {"blocked": False, "addresses": d.addresses}
    except fetch.UnsafeURLError as exc:
        return {"blocked": True, "reason": str(exc)[:160]}
    except Exception as exc:  # noqa: BLE001
        return {"blocked": None, "error": "%s: %s" % (type(exc).__name__, str(exc)[:120])}


R["A1_guard_matrix"] = {u: probe_guard(u) for u in [
    "http://[::ffff:127.0.0.1]:8080/",
    "http://[::1]/",
    "http://127.0.0.1/",
    "http://2130706433/",
    "http://0177.0.0.1/",
    "http://127.1/",
    "http://0.0.0.0/",
    "http://169.254.169.254/latest/meta-data/",
    "http://[::ffff:169.254.169.254]/",
    "http://metadata.google.internal/",
    "http://localhost/",
    "http://localhost./",
]}

# ---- A2 未知名字的凭据头 / 跨端口 / 协议降级 / 跳回 loopback ----
def redirect_case(label, location, extra_headers, final_status=200):
    seen = []

    def handler(req):
        seen.append({"host": req.headers.get("host"),
                     "headers": {k.lower(): v for k, v in req.headers.items()
                                 if k.lower() not in ("host", "accept", "user-agent",
                                                      "accept-encoding", "connection")}})
        if len(seen) == 1:
            return httpx.Response(302, headers={"location": location})
        return httpx.Response(final_status, text="ok", headers={"content-type": "text/plain"})

    cc = fetch.HttpClient(sleep=False, retries=0, max_bytes=65536)
    with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
            patch.object(cc, "_client", lambda pin: httpx.Client(
                transport=httpx.MockTransport(handler))):
        out = cc.get("https://origin.example/start", extra_headers=extra_headers)
    return {"label": label, "location": location,
            "hop2_headers": seen[1]["headers"] if len(seen) > 1 else None,
            "hops": len(seen), "error_type": out.error_type,
            "dropped": out.auth_headers_dropped}


CREDS = {"Authorization": "Bearer I2", "X-Auth-Token": "I2_TOKEN",
         "X-Api-Key": "I2_KEY", "X-Creds": "I2_CREDS", "Cookie": "sid=I2"}
R["A2_redirect_header_scope"] = [
    redirect_case("cross-host", "https://other.example/next", CREDS),
    redirect_case("same-host-diff-port", "https://origin.example:8443/next", CREDS),
    redirect_case("downgrade-https-to-http", "http://origin.example/next", CREDS),
    redirect_case("scheme-relative", "//other.example/next", CREDS),
    redirect_case("same-origin-path-only", "/other/path", CREDS),
]

# ---- A3 重定向跳回 loopback（应被逐跳 pin/assert 拦下） ----
loop_seen = []


def loop_handler(req):
    loop_seen.append(req.url.host)
    if len(loop_seen) == 1:
        return httpx.Response(302, headers={"location": "http://127.0.0.1:9/steal"})
    return httpx.Response(200, text="pwned")


_real_guard = fetch.assert_safe_url

c3 = fetch.HttpClient(sleep=False, retries=0)
with patch.object(fetch, "assert_safe_url",
                  side_effect=lambda u: ok_dns() if "origin.example" in u
                  else _real_guard(u)), \
        patch.object(c3, "_client", lambda pin: httpx.Client(
            transport=httpx.MockTransport(loop_handler))):
    r3 = c3.get("https://origin.example/start")
R["A3_redirect_to_loopback"] = {"hosts_contacted": loop_seen, "error_type": r3.error_type,
                                "reason_code": r3.reason_code,
                                "body": (r3.content or b"")[:20].decode("utf-8", "replace")}

# ---- A4 gzip 错误响应是否绕过上限 ----
def gzip_bytes(raw):
    co = zlib.compressobj(9, zlib.DEFLATED, 16 + zlib.MAX_WBITS)
    return co.compress(raw) + co.flush()


bomb_raw = b"\x00" * (4 * 1024 * 1024)          # 4 MiB 解压后
bomb = gzip_bytes(bomb_raw)
gb = {"compressed_bytes": len(bomb), "raw_bytes": len(bomb_raw)}


def gz_handler(status):
    return httpx.Response(status, content=bomb,
                          headers={"content-encoding": "gzip",
                                   "content-type": "text/plain"})


for st in (404, 500, 200):
    cg = fetch.HttpClient(sleep=False, retries=0, max_bytes=65536)
    with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
            patch.object(cg, "_client", lambda pin: httpx.Client(
                transport=httpx.MockTransport(lambda req, _st=st: gz_handler(_st)))):
        rg = cg.get("https://origin.example/gz")
    gb["status_%d" % st] = {"stored": len(rg.content), "truncated": rg.truncated,
                            "reason": rg.body_truncated_reason,
                            "content_encoding": rg.content_encoding}
R["A4_gzip_bomb"] = gb

# ---- A5 错误响应慢速吐字节是否受总 deadline ----
class SlowErr(httpx.SyncByteStream):
    def __iter__(self):
        for _ in range(40):
            time.sleep(0.15)
            yield b"y" * 512


c4 = fetch.HttpClient(sleep=True, retries=0, total_deadline_s=2.0, max_bytes=10 ** 6)
t0 = time.monotonic()
with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
        patch.object(c4, "_client", lambda pin: httpx.Client(
            transport=httpx.MockTransport(lambda req: httpx.Response(503, stream=SlowErr())))):
    r4 = c4.get("https://origin.example/slow")
R["A5_error_slow_trickle"] = {"deadline_s": 2.0,
                              "wall_s": round(time.monotonic() - t0, 2),
                              "stored": len(r4.content), "reason_code": r4.reason_code,
                              "truncated_reason": r4.body_truncated_reason}

# ---- A6 请求预算是否逐次扣账（重试 + 重定向 + 详情） ----
cnt = Counter()
def flaky(req):
    cnt.used += 0
    return httpx.Response(302, headers={"location": "https://origin.example/hop2"})


seq = []


def budget_handler(req):
    seq.append(req.url)
    if len(seq) == 1:
        return httpx.Response(302, headers={"location": "https://origin.example/hop2"})
    if len(seq) == 2:
        return httpx.Response(503, text="busy")
    return httpx.Response(200, text="ok")


c5 = fetch.HttpClient(sleep=False, retries=2, daily=cnt)
seen_requests = []
with patch.object(fetch, "assert_safe_url", lambda u: ok_dns()), \
        patch.object(c5, "_client", lambda pin: httpx.Client(
            transport=httpx.MockTransport(lambda req: (seen_requests.append(str(req.url)),
                                                       budget_handler(req))[1]))):
    r5 = c5.get("https://origin.example/start")
R["A6_budget_accounting"] = {"real_requests": len(seen_requests),
                             "charged": cnt.used,
                             "attempts": r5.attempts,
                             "verdict": "EQUAL" if len(seen_requests) == cnt.used else "MISMATCH"}

# ---- A7 知识路径：导入 commit 是否绕过准入 ----
try:
    import inspect
    from app.registry import import_service
    src_txt = inspect.getsource(import_service)
    R["A7_import_admission_code"] = {
        "has_admission_ref": ("ADMISSION" in src_txt) or ("admission" in src_txt),
        "has_status_guard": ("candidate" in src_txt),
        "mentions_evidence_gate": [k for k in ("probe", "evidence", "quality_score",
                                              "STATUS_NOT_ADMITTABLE")
                                   if k in src_txt],
    }
except Exception as exc:  # noqa: BLE001
    R["A7_import_admission_code"] = {"error": str(exc)[:200]}

json.dump(R, open(OUT / "security_probe_i2.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=2, default=str)
print(json.dumps(R, ensure_ascii=False, indent=2, default=str))
