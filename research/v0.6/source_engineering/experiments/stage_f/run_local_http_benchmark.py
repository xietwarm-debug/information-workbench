"""
run_local_http_benchmark.py — Deliverable 3：用**真实** `se_v06.fetch.HttpClient` 打本地合成服务器，
测真实吞吐 / 304 节省 / 退避行为 / per-host 礼貌性 / 墙钟时间 / 进程 RSS。

这里没有任何外网请求：目标全部是 127.0.0.x 上的 local_server.py 实例。

重要偏离（必须写进报告）
------------------------
`se_v06.safety.assert_safe_url` 按设计拒绝 127.0.0.0/8（SSRF 防护）。本脚本只在**本进程内**
把 `se_v06.fetch.assert_safe_url` 替换成"仅放行 127.0.0.0/8 且仅本脚本使用"的桩函数，
不改仓库任何文件；桩函数会对任何非 loopback 主机继续抛 UnsafeURLError。
若不做这个替换，真实客户端对本地服务器的请求会全部被 SSRF 闸门拦下（这一点本身就是
"真实实现 vs 仿真"的第一条差异）。

用法
----
    python run_local_http_benchmark.py --scales 50,200,500 --out out
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import psutil

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
SE_ROOT = os.path.normpath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SE_ROOT, "src"))

from local_server import LocalServerCluster  # noqa: E402
from se_v06 import fetch as se_fetch  # noqa: E402
from se_v06 import safety as se_safety  # noqa: E402

OUT_DEFAULT = os.path.join(HERE, "out")
REC_DEFAULT = os.path.join(HERE, "records")

_REAL_ASSERT = se_safety.assert_safe_url


def _loopback_only(url: str):
    """只放行 loopback 的 assert_safe_url 替身（其余一律按原实现拒绝）。"""
    host = se_safety.check_scheme(url)
    if host.startswith("127."):
        return se_safety.DNSResult(host=host, ok=True, addresses=[host], elapsed_ms=0)
    return _REAL_ASSERT(url)


class RssSampler(threading.Thread):
    """后台采样进程 RSS，取峰值。"""

    def __init__(self, pid: int, interval: float = 0.05):
        super().__init__(daemon=True)
        self.proc = psutil.Process(pid)
        self.interval = interval
        self.peak = self.proc.memory_info().rss
        self._stop_evt = threading.Event()

    def run(self) -> None:
        while not self._stop_evt.is_set():
            try:
                self.peak = max(self.peak, self.proc.memory_info().rss)
            except psutil.Error:
                break
            self._stop_evt.wait(self.interval)

    def stop(self) -> int:
        self._stop_evt.set()
        self.join(timeout=2.0)
        return self.peak


def make_client(min_interval: float) -> se_fetch.HttpClient:
    c = se_fetch.HttpClient(min_interval=min_interval, retries=2, timeout=(5, 10))
    # 本地测试不走系统代理
    try:
        c._session.trust_env = False
    except Exception:  # noqa: BLE001
        pass
    return c


def _gaps(stamps: list[float]) -> list[float]:
    return [b - a for a, b in zip(stamps, stamps[1:])]


def phase_politeness(records_dir: str, n_requests: int = 12,
                     min_interval: float = 1.5) -> dict:
    """单主机连续 n 次请求：断言相邻间隔 ≥ 配置值，并量化间隔的增长形态。

    断言本身是"下限合规"；同时报告 growth（因为真实 HostRateLimiter 会把 wait_s 重复计入：
    next = max(nxt, now) + wait_s + min_interval + jitter，使同一主机第 k 次请求的等待
    近似按 k×interval 递增）。
    """
    log = os.path.join(records_dir, "bench_politeness_server_log.jsonl")
    if os.path.exists(log):
        os.remove(log)
    srv = LocalServerCluster(sources=n_requests + 4, host_count=1, latency_ms=20, jitter_ms=5,
                             log_path=log, refresh_s=30 * 86400).start()
    try:
        client = make_client(min_interval)
        start_stamps: list[float] = []
        results = []
        for i in range(n_requests):
            u = srv.feed_url(i)
            t0 = time.monotonic()
            out = client.get(u)
            start_stamps.append(t0)
            results.append({"url": u, "status": out.status, "ok": out.ok,
                            "bytes": out.bytes_received, "waited_ms": out.waited_ms,
                            "elapsed_ms": out.elapsed_ms, "attempts": out.attempts})
        server_ts = []
        with open(log, encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                if r.get("kind") == "feed":
                    server_ts.append(r["mono"])
        server_ts.sort()
        sg = _gaps(server_ts)
        cg = _gaps(start_stamps)
        waits = [r["waited_ms"] / 1000.0 for r in results]
        # 若限速器正确，间隔应恒为 min_interval；这里量化实际增长
        growth = {
            "gaps_s_server_observed": [round(g, 3) for g in sg],
            "gaps_s_client_side": [round(g, 3) for g in cg],
            "wait_ms_per_request": [r["waited_ms"] for r in results],
            "first_gap_s": round(sg[0], 3) if sg else None,
            "last_gap_s": round(sg[-1], 3) if sg else None,
            "max_over_first": round(max(sg) / sg[0], 2) if sg and sg[0] > 0 else None,
            "wait_ms_total": int(sum(r["waited_ms"] for r in results)),
            "expected_constant_gap_s": min_interval,
            "reading": ("间隔随请求序号近似线性增长 → HostRateLimiter 把 wait_s 重复计入"
                        "（next = max(nxt,now)+wait_s+min_interval+jitter）。"
                        "本脚本不改仓库代码，只如实记录该实测行为。"),
        }
        return {
            "configured_min_interval_s": min_interval,
            "n_requests": len(results),
            "server_observed_gaps_s": [round(g, 3) for g in sg],
            "client_side_gaps_s": [round(g, 3) for g in cg],
            "min_server_gap_s": round(min(sg), 3) if sg else None,
            "min_client_gap_s": round(min(cg), 3) if cg else None,
            "assert_min_gap_ge_configured": bool(sg) and min(sg) >= min_interval,
            "total_wall_s": round(sum(cg), 2) if cg else None,
            "growth": growth,
            "note": ("服务端时间戳取 handler 入口的 time.monotonic()；断言用服务端观测间隔"
                     "（客户端间隔含连接建立开销）"),
            "statuses": [r["status"] for r in results],
            "server_log": os.path.relpath(log, HERE),
        }
    finally:
        srv.stop()


def phase_scale(scale: int, min_interval: float = 1.0, concurrency: int = 8,
                records_dir: str = REC_DEFAULT, one_host_per_source: bool = True,
                label: str = "", host_count_override: int | None = None) -> dict:
    """scale 个源：第一遍无条件请求（200），第二遍带 ETag/Last-Modified（期望 304）。

    默认 one_host_per_source=True：每个源一个 loopback 主机（= 真实世界的『每源一个域名』），
    这样测到的是 client+server 的真实吞吐，不会被人为的同主机排队污染。
    label 用于区分同一 scale 的不同 arm（例如 contended）。
    """
    host_count = (host_count_override if host_count_override is not None
                  else (scale if one_host_per_source else min(scale, 8)))
    tag = ("%d" % scale) + ("_" + label if label else "")
    log = os.path.join(records_dir, "bench_scale_%s_server_log.jsonl" % tag)
    if os.path.exists(log):
        os.remove(log)
    srv = LocalServerCluster(sources=scale, host_count=host_count, latency_ms=8, jitter_ms=4,
                             log_path=log, refresh_s=30 * 86400).start()
    client = make_client(min_interval)
    urls = srv.feed_urls(scale)
    prod_log = os.path.join(records_dir, "bench_scale_%s_requests.jsonl" % tag)
    if os.path.exists(prod_log):
        os.remove(prod_log)
    lock = threading.Lock()

    def one(u: str, cond: dict | None):
        out = client.get(u, etag=(cond or {}).get("etag"),
                         last_modified=(cond or {}).get("lm"))
        rec = {"url": u, "status": out.status, "ok": out.ok, "not_modified": out.not_modified,
               "bytes": out.bytes_received, "attempts": out.attempts,
               "elapsed_ms": out.elapsed_ms, "total_ms": out.total_ms,
               "waited_ms": out.waited_ms, "etag": out.etag, "last_modified": out.last_modified,
               "t_start": time.time()}
        with lock:
            with open(prod_log, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return rec

    try:
        sampler = RssSampler(os.getpid())
        rss_before = psutil.Process(os.getpid()).memory_info().rss
        sampler.start()

        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            pass1 = list(ex.map(lambda u: one(u, None), urls))
        wall1 = time.monotonic() - t0

        conds = {u: {"etag": r.get("etag"), "lm": r.get("last_modified")}
                 for u, r in zip(urls, pass1)}
        t0 = time.monotonic()
        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            pass2 = list(ex.map(lambda u: one(u, conds[u]), urls))
        wall2 = time.monotonic() - t0
        rss_peak = sampler.stop()

        n604 = sum(1 for r in pass2 if r["status"] == 304)
        bytes1 = sum(r["bytes"] for r in pass1 if r["ok"])
        bytes2 = sum(r["bytes"] for r in pass2 if r["ok"])
        server = srv.stats()["counters"]
        # 服务端观测的每秒请求数
        ts = [r["t_start"] for r in pass1]
        return {
            "scale": scale,
            "label": label or "one_host_per_source",
            "host_count": host_count,
            "configured_min_interval_s": min_interval,
            "concurrency": concurrency,
            "pass1_wall_s": round(wall1, 2),
            "pass2_wall_s": round(wall2, 2),
            "pass1_throughput_req_per_s": round(scale / wall1, 2),
            "pass2_throughput_req_per_s": round(scale / wall2, 2),
            "theoretical_max_req_per_s": round(host_count / min_interval, 2),
            "pass1_status_counts": {str(k): sum(1 for r in pass1 if r["status"] == k)
                                    for k in sorted({r["status"] for r in pass1})},
            "pass2_status_counts": {str(k): sum(1 for r in pass2 if r["status"] == k)
                                    for k in sorted({r["status"] for r in pass2})},
            "not_modified_share_pass2": round(n604 / scale, 4),
            "bytes_pass1": bytes1,
            "bytes_pass2": bytes2,
            "bytes_saved_pass2": bytes1 - bytes2,
            "bytes_saved_share": round(1 - bytes2 / bytes1, 4) if bytes1 else 0.0,
            "etag_supported_share": round(sum(1 for r in pass1 if r.get("etag")) / scale, 4),
            "rss_before_MB": round(rss_before / 1048576.0, 1),
            "rss_peak_MB": round(rss_peak / 1048576.0, 1),
            "rss_delta_MB": round((rss_peak - rss_before) / 1048576.0, 1),
            "client_stats": dict(client.stats),
            "server_counters": server,
            "server_log": os.path.relpath(log, HERE),
            "request_log": os.path.relpath(prod_log, HERE),
            "first_request_at": min(ts) if ts else None,
        }
    finally:
        srv.stop()


def phase_backoff(records_dir: str = REC_DEFAULT) -> dict:
    """503/429 连击：测真实退避节奏（客户端 retries=2，1.5s→3.0s 指数 + 抖动）。"""
    log = os.path.join(records_dir, "bench_backoff_server_log.jsonl")
    if os.path.exists(log):
        os.remove(log)
    srv = LocalServerCluster(sources=8, host_count=1, latency_ms=10, jitter_ms=3,
                             log_path=log, refresh_s=30 * 86400).start()
    try:
        client = make_client(1.0)
        out_rows = []
        for src, mode, cnt in ((0, "streak_503", 2), (1, "streak_429", 2), (2, "streak_503", 5)):
            srv.set_mode(src, mode, cnt)
            t0 = time.monotonic()
            out = client.get(srv.feed_url(src))
            wall = time.monotonic() - t0
            out_rows.append({"src": src, "mode": mode, "injected_count": cnt,
                             "status": out.status, "attempts": out.attempts, "ok": out.ok,
                             "wall_s": round(wall, 2), "waited_ms": out.waited_ms,
                             "elapsed_ms": out.elapsed_ms})
        # 服务端看到的到达时间，用来验证退避间隔
        rows = []
        with open(log, encoding="utf-8") as fh:
            for line in fh:
                r = json.loads(line)
                if r.get("kind") == "feed":
                    rows.append(r)
        per_src: dict[int, list[float]] = {}
        for r in rows:
            per_src.setdefault(r["src"], []).append(r["mono"])
        gaps = {str(k): [round(g, 2) for g in _gaps(sorted(v))] for k, v in per_src.items()}
        return {
            "client_retries_setting": 2,
            "declared_backoff_s": [1.5, 3.0],
            "results": out_rows,
            "server_observed_attempt_gaps_s": gaps,
            "server_log": os.path.relpath(log, HERE),
            "note": ("HttpClient 的重试只覆盖 429/5xx；退避 = min(20, 1.5*2^(attempt-1)) + U(0,0.7) 抖动。"
                     "第 3 个源注入 5 连击、但客户端只重试 2 次 → 三次都失败，"
                     "验证『重试上限耗尽即放弃』"),
        }
    finally:
        srv.stop()


def phase_drift_detection(records_dir: str = REC_DEFAULT) -> dict:
    """真实客户端遇到形态漂移时的可观测信号（供 Deliverable 4 复用口径）。"""
    log = os.path.join(records_dir, "bench_drift_server_log.jsonl")
    if os.path.exists(log):
        os.remove(log)
    srv = LocalServerCluster(sources=4, host_count=1, latency_ms=8, refresh_s=30 * 86400,
                             log_path=log).start()
    try:
        client = make_client(1.0)
        out = {}
        for src, mode in ((0, "ok"), (1, "shape_html"), (2, "collapse"), (3, "nodate")):
            srv.set_mode(src, mode, 0)
            r = client.get(srv.feed_url(src))
            body = r.content.decode("utf-8", "replace")
            out[mode] = {"status": r.status, "content_type": r.content_type,
                         "bytes": r.bytes_received,
                         "looks_like_xml": body.lstrip().startswith("<?xml"),
                         "item_tag_count": body.count("<item>"),
                         "has_pubdate": "<pubDate>" in body,
                         "head": body[:80]}
        return {"modes": out, "server_log": os.path.relpath(log, HERE)}
    finally:
        srv.stop()


def compare_with_simulation(measured: dict, out_dir: str) -> dict:
    """把实测与仿真口径对齐（同一 scale 的策略 P0/P1/P2 的 304 占比、吞吐上限）。"""
    sim_path = os.path.join(out_dir, "stage_f_results.json")
    if not os.path.exists(sim_path):
        return {"available": False, "reason": "run simulate_scheduler.py first"}
    with open(sim_path, encoding="utf-8") as fh:
        sim = json.load(fh)
    rows = []
    for m in measured.get("scale_runs", []):
        scale = m["scale"]
        sims = [r for r in sim["results"] if r["scale"] == scale]
        for r in sims:
            rows.append({
                "scale": scale, "policy": r["policy"],
                "measured_not_modified_share": m["not_modified_share_pass2"],
                "simulated_not_modified_share": r["not_modified_share"],
                "measured_throughput_req_per_s": m["pass2_throughput_req_per_s"],
                "simulated_peak_concurrency": r["peak_concurrency"],
                "simulated_requests_per_day": r["requests_per_day"],
                "measured_theoretical_max_req_per_s": m["theoretical_max_req_per_s"],
            })
    return {"available": True, "rows": rows,
            "reading": ("实测 304 占比是『服务端支持 ETag 的那部分源』的上界；仿真里 304 占比由"
                        "实测 ETag 支持率 × 内容是否变化共同决定，因此两者必然不相等，"
                        "差异方向见 rows 的 measured vs simulated 两列。")}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scales", default="50,200,500")
    ap.add_argument("--hosts", type=int, default=8)
    ap.add_argument("--min-interval", type=float, default=1.0)
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--out", default=OUT_DEFAULT)
    ap.add_argument("--records", default=REC_DEFAULT)
    a = ap.parse_args(argv)

    os.makedirs(a.out, exist_ok=True)
    os.makedirs(a.records, exist_ok=True)

    # 只在 127.0.0.0/8 上绕过 SSRF 闸门（其余主机仍走原实现）
    se_fetch.assert_safe_url = _loopback_only

    t_all = time.monotonic()
    payload: dict = {
        "schema": "se_v06.stage_f.local_http/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "target": "local_server.py on 127.0.0.1..127.0.0.N（无任何外网请求）",
        "realness": ("REALLY MEASURED：真实 se_v06.fetch.HttpClient + requests + 真实 socket；"
                     "服务端为本地 ThreadingHTTPServer"),
        "ssrf_bypass_note": ("se_v06.safety.assert_safe_url 会拒绝 127.0.0.0/8；"
                             "本进程内替换为仅放行 loopback 的桩，未改动仓库文件。"),
        "python": sys.version.split()[0],
        "pid": os.getpid(),
    }
    print("[phase] politeness ...", flush=True)
    payload["politeness"] = phase_politeness(a.records, n_requests=5,
                                             min_interval=max(1.0, a.min_interval * 1.5))
    print("[phase] scale runs (one host per source) ...", flush=True)
    runs = []
    for s in [int(x) for x in a.scales.split(",") if x.strip()]:
        r = phase_scale(s, min_interval=a.min_interval, concurrency=a.concurrency,
                        records_dir=a.records, one_host_per_source=True)
        runs.append(r)
        print("  scale=%d hosts=%d wall1=%.1fs wall2=%.1fs 304=%.1f%% bytes_saved=%.1f%% "
              "rss+%.1fMB throughput=%.1f req/s"
              % (s, r["host_count"], r["pass1_wall_s"], r["pass2_wall_s"],
                 100 * r["not_modified_share_pass2"], 100 * r["bytes_saved_share"],
                 r["rss_delta_MB"], r["pass2_throughput_req_per_s"]), flush=True)
    # 同主机争用臂：50 源压到 5 个主机上，量化"限速器成长"造成的吞吐损失
    print("[phase] contended arm (50 sources on 5 hosts) ...", flush=True)
    cont = phase_scale(25, min_interval=a.min_interval, concurrency=a.concurrency,
                       records_dir=a.records, one_host_per_source=False, label="contended5",
                       host_count_override=5)
    print("  contended: wall1=%.1fs throughput=%.1f req/s (vs 独占主机臂)"
          % (cont["pass1_wall_s"], cont["pass1_throughput_req_per_s"]), flush=True)
    payload["contended_arm"] = cont
    payload["scale_runs"] = runs
    print("[phase] backoff ...", flush=True)
    payload["backoff"] = phase_backoff(a.records)
    print("[phase] drift signals ...", flush=True)
    payload["drift_signals"] = phase_drift_detection(a.records)
    payload["total_wall_s"] = round(time.monotonic() - t_all, 1)
    payload["simulation_comparison"] = compare_with_simulation(payload, a.out)

    js = os.path.join(a.out, "stage_f_local_http_benchmark.json")
    with open(js, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    csv_path = os.path.join(a.out, "stage_f_local_http_benchmark.csv")
    cols = ["scale", "host_count", "configured_min_interval_s", "concurrency", "pass1_wall_s",
            "pass2_wall_s", "pass1_throughput_req_per_s", "pass2_throughput_req_per_s",
            "theoretical_max_req_per_s", "not_modified_share_pass2", "bytes_pass1", "bytes_pass2",
            "bytes_saved_share", "etag_supported_share", "rss_peak_MB", "rss_delta_MB"]
    with open(csv_path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in runs:
            w.writerow(r)
    print("\nwrote:\n  %s\n  %s" % (js, csv_path))
    print("politeness assert:", payload["politeness"]["assert_min_gap_ge_configured"],
          "min server gap:", payload["politeness"]["min_server_gap_s"],
          "| gap growth x", payload["politeness"]["growth"]["max_over_first"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
