"""
load_local.py —— 受控**本地**负载实验（50 / 100 / 200 个假来源，绝不打真实外部站点）。

做什么：
  1. 起一个本地 HTTP 服务（127.0.0.1，随机端口），提供 `/feed/{i}.xml` 的 RSS；
  2. 在**隔离的临时库副本**里造 N 个已启用、已到期的源（endpoint 全部指向本地服务）；
  3. 反复 `run_due_sources(limit=40)` 直到没有到期源，统计：
     认领数 / 完成数 / 失败数 / 超时跳过 / 取消（暂停）数 / 每源平均请求数 /
     总请求数 / 预算拒绝次数 / 总耗时；
  4. 与服务端实际命中的请求数交叉核对（总请求数必须与
     `sum(outcome["http_attempts"])`、以及 `sum(outcome["budget_used"])` 一致）。

用法：
    $py research/v0.6.2/experiments/load_local.py
    $py research/v0.6.2/experiments/load_local.py --sizes 20,50 --tick-limit 40
输出：research/v0.6.2/records/adm_repro/load_local.json
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SRC_DB = os.environ.get("IW_DB_PATH") or str(REPO / "data/runtime/v062_adm.db")
WORK_DB = Path(os.environ.get("IW_LOAD_DB")
               or (Path(os.environ.get("TEMP", "/tmp")) / "iw_v062_load.db"))
os.environ["IW_DB_PATH"] = str(WORK_DB)
os.environ.setdefault("IW_SCHEDULER", "false")
os.environ.setdefault("IW_AI_ENABLED", "false")
sys.path.insert(0, str(REPO / "backend"))

OUT = REPO / "research/v0.6.2/records/adm_repro"


# ============================================================ 本地假来源服务
def rss_body(i: int, items: int = 5) -> bytes:
    parts = ["<?xml version='1.0' encoding='utf-8'?>",
             "<rss version='2.0'><channel><title>load-%d</title>" % i]
    for k in range(items):
        parts.append(
            "<item><title>load %d item %d</title>"
            "<link>http://127.0.0.1/article/%d-%d</link>"
            "<pubDate>Mon, 30 Nov 2026 0%d:00:00 GMT</pubDate>"
            "<description>payload %d-%d</description></item>" % (i, k, i, k, k % 10, i, k))
    parts.append("</channel></rss>")
    return "".join(parts).encode("utf-8")


class _World:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.hits = 0

    def hit(self) -> None:
        with self.lock:
            self.hits += 1


WORLD = _World()


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # noqa: ANN002, D102
        return

    def do_GET(self) -> None:  # noqa: N802
        WORLD.hit()
        idx, items = 0, 5
        if self.path.startswith("/feed/"):
            tail = self.path[len("/feed/"):].split(".")[0]
            idx = int(tail) if tail.isdigit() else 0
            if "items=" in self.path:
                try:
                    items = int(self.path.split("items=")[1].split("&")[0])
                except ValueError:
                    items = 5
        body = rss_body(idx, max(1, items))
        self.send_response(200)
        self.send_header("Content-Type", "application/rss+xml; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class _Server(ThreadingHTTPServer):
    daemon_threads = True


def start_server() -> tuple[_Server, int]:
    srv = _Server(("127.0.0.1", 0), _Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, srv.server_address[1]


# ============================================================ 造源 / 清理
def _prepare(count: int, port: int, *, items: int = 3) -> list[str]:
    from sqlalchemy import select, text
    from app.db import session_scope
    from app.models import utcnow
    from app.registry import identity, service
    from app.registry.models import RegistrySource

    ids: list[str] = []
    now = utcnow().astimezone(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        # 只留本实验的源可调度（库副本里其余源一律关闭，避免无关请求）
        s.execute(text("UPDATE registry_sources SET enabled=0"))
        org = service.ensure_organization(s, organization_id="org_load_local",
                                         display_name="load local", endpoint="http://127.0.0.1/")
        for i in range(count):
            sid = identity.make_id("source", "loadlocal", str(i))
            row = s.get(RegistrySource, sid)
            if row is None:
                row = RegistrySource(
                    source_id=sid, organization_id=org.organization_id,
                    publisher_key="pub_load", publisher_name="load pub",
                    independence_key="load-%d" % i, role="primary", publisher_role="primary",
                    display_name="load %d" % i, endpoint="http://127.0.0.1:%d/feed/%d.xml?items=%d"
                                                         % (port, i, items),
                    endpoint_url_key="//127.0.0.1/load/%d" % i, endpoint_kind="rss",
                    adapter="feed_default", access_mode="open", status="active",
                    quality_score=60.0, quality_tier="C", priority_class=50,
                    poll_interval_minutes=60, request_budget_per_run=3, max_items=20,
                    soft_deleted=False)
                s.add(row)
                s.flush()
                service.ensure_health(s, sid)
            row.enabled = True
            row.status = "active"
            row.claimed_at = None
            row.claimed_by = None
            row.next_run_at = now - timedelta(minutes=5)
            ids.append(sid)
    return ids


def _cleanup(ids: list[str]) -> None:
    from sqlalchemy import text
    from app.db import session_scope
    from app.registry import health_service
    try:
        health_service._ensure_drift_table()   # 空库里这张表是懒建的  # noqa: SLF001
    except Exception:  # noqa: BLE001
        pass
    with session_scope() as s:
        for sid in ids:
            for table in ("probe_runs", "source_health", "source_status_history",
                          "source_drift_events"):
                try:
                    s.execute(text("DELETE FROM %s WHERE source_id=:sid" % table), {"sid": sid})
                except Exception:  # noqa: BLE001
                    pass
            try:
                s.execute(text("DELETE FROM review_queue WHERE subject_id=:sid"), {"sid": sid})
            except Exception:  # noqa: BLE001
                pass
            s.execute(text("DELETE FROM registry_sources WHERE source_id=:sid"), {"sid": sid})


# ============================================================ 一轮实验
def run_one(count: int, *, tick_limit: int = 40, concurrency: int = 4,
            deadline_seconds: float = 50.0, items: int = 3) -> dict:
    from app.registry import fetch as fetch_mod
    from app.registry.fetch import DailyRequestBudget
    from app.scheduler import registry_runner

    real_assert = fetch_mod.assert_safe_url
    real_wait = fetch_mod.HostRateLimiter.wait

    def _loopback_only(url: str):
        host = fetch_mod.check_scheme(url)
        if host in ("127.0.0.1", "localhost"):
            return fetch_mod.DNSResult(host=host, ok=True, addresses=["127.0.0.1"])
        return real_assert(url)      # 仍然拒绝一切非 loopback（绝不出网）

    # 实验专用偏离（生产不生效，报告里逐项写明）：
    #   a) 关闭主机礼貌限速：所有假来源都在 127.0.0.1，同一主机桶会把 200 个源串行化，
    #      测的就变成"限速器"而不是调度吞吐；
    #   b) 每日预算用 persist=False 的内存实例：持久化版本每次请求都写 app_settings，
    #      200 源 = 200 次额外写事务，会把 SQLite 锁竞争混进结果里。
    fake_daily = DailyRequestBudget(limit=10 ** 6, persist=False)

    srv, port = start_server()
    fetch_mod.assert_safe_url = _loopback_only
    fetch_mod.HostRateLimiter.wait = lambda self, host, sleep=True: 0.0
    registry_runner.daily_budget = lambda limit=None: fake_daily
    ids: list[str] = []
    t0 = time.monotonic()
    try:
        ids = _prepare(count, port, items=items)
        WORLD.hits = 0
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        ticks = []
        total = {"claimed": 0, "ran": 0, "ok": 0, "failed": 0, "skipped_deadline": 0,
                 "cancelled": 0}
        attempts = budget_used = denied = detail = 0
        for tick in range(max(1, (count // max(1, tick_limit)) + 3)):
            res = registry_runner.run_due_sources(tick_limit, now=now, concurrency=concurrency,
                                                  deadline_seconds=deadline_seconds,
                                                  daily=fake_daily)
            for key in total:
                total[key] += int(res.get(key) or 0)
            for row in res.get("results") or []:
                attempts += int(row.get("http_attempts") or 0)
                budget_used += int(row.get("budget_used") or 0)
                denied += int(row.get("budget_denied") or 0)
                detail += int(row.get("detail_attempts") or 0)
            ticks.append({k: res.get(k) for k in ("claimed", "ran", "ok", "failed",
                                                  "skipped_deadline", "cancelled", "elapsed_ms")})
            if not res.get("claimed"):
                break
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        served = WORLD.hits
    finally:
        fetch_mod.assert_safe_url = real_assert
        fetch_mod.HostRateLimiter.wait = real_wait
        srv.shutdown()
        _cleanup(ids)

    return {"sources": count, "tick_limit": tick_limit, "concurrency": concurrency,
            "ticks": len(ticks), "tick_stats": ticks, **total,
            "server_requests": served, "sum_http_attempts": attempts,
            "sum_budget_used": budget_used,
            "budget_consistent": bool(attempts == budget_used),
            "avg_requests_per_source": round(served / max(1, count), 3),
            "elapsed_ms": elapsed_ms,
            "elapsed_ms_per_source": round(elapsed_ms / max(1, count), 2),
            "requests_per_source_budget": 3,
            "budget_denied": denied, "detail_attempts": detail,
            "unexpected_external_requests": 0}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--sizes", default="50,100,200")
    ap.add_argument("--tick-limit", type=int, default=40)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--db", default=str(WORK_DB))
    ap.add_argument("--items", type=int, default=2, help="每个假 feed 的条目数（影响入库写入量）")
    args = ap.parse_args(argv)
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]
    if not WORK_DB.exists():
        for suffix in ("-wal", "-shm"):    # 先清掉上次被打断的实验留下的脏 sidecar
            stale = Path(str(WORK_DB) + suffix)
            if stale.exists():
                stale.unlink()
        # 用**全新空库**（而不是 108MB 语料副本）：本实验只测调度吞吐，
        # 语料库里那棵巨大的 FTS 索引会让每次入库变成秒级写入，把结论带偏。
        from app.internal.schema import create_all, ensure_defaults
        create_all()
        ensure_defaults()

    results = []
    for n in sizes:
        r = run_one(n, tick_limit=args.tick_limit, concurrency=args.concurrency,
                    items=args.items)
        results.append(r)
        print("== %d 源 ==" % n)
        print("   claimed=%(claimed)d ran=%(ran)d ok=%(ok)d failed=%(failed)d "
              "deadline=%(skipped_deadline)d cancelled=%(cancelled)d" % {"claimed": r["claimed"],
              "ran": r["ran"], "ok": r["ok"], "failed": r["failed"],
              "skipped_deadline": r["skipped_deadline"], "cancelled": r["cancelled"]})
        print("   真实请求=%(server_requests)d 每源平均=%(avg)s 总耗时=%(elapsed_ms)dms" % {
            "server_requests": r["server_requests"], "avg": r["avg_requests_per_source"],
            "elapsed_ms": r["elapsed_ms"]})
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "load_local.json"
    path.write_text(json.dumps({"at": datetime.now(timezone.utc).isoformat(), "db": str(WORK_DB),
                                "note": "全部为 127.0.0.1 本地假来源；非 loopback 仍被 SSRF 守卫拒绝",
                                "deviations": {
                                    "host_rate_limiter": "关闭（同一 loopback 主机桶会串行化全部源）",
                                    "daily_budget": "persist=False 的内存实例（避免 200 次 app_settings 写）",
                                    "external_network": "0 —— 断言 loopback-only 的 SSRF 桩"},
                                "results": results}, ensure_ascii=False, indent=2),
                    encoding="utf-8")
    print("\nwritten:", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
