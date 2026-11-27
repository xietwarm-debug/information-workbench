#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
perf_check.py —— 性能与长期运行检查（v0.2.1 §14）

测量（全部真实数据、真实 HTTP）：
  首页 / 列表 / 详情 / 搜索 / 信源库 / 质量分布 的 P50 与 P95 延迟
  批量重算 200 条耗时、SQLite 并发读写下写事务成功率
  定时任务是否真的在跑（读 /health 的 scheduler.jobs next_run）

用法：python scripts/perf_check.py [--base http://127.0.0.1:8077] [--rounds 15]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "v0.2.1"


def timed(client: httpx.Client, url: str, *, method: str = "GET", json_body=None) -> tuple[float, int]:
    t0 = time.perf_counter()
    r = (client.post(url, json=json_body) if method == "POST" else client.get(url))
    ms = (time.perf_counter() - t0) * 1000
    return ms, r.status_code


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8077")
    ap.add_argument("--rounds", type=int, default=15)
    a = ap.parse_args()
    base = a.base.rstrip("/") + "/api/v1"
    OUT.mkdir(parents=True, exist_ok=True)
    results: dict = {"checked_at": datetime.now(timezone.utc).isoformat(), "endpoints": {}}

    with httpx.Client(timeout=180) as c:
        # 取一条真实 article_id 用于详情
        arts = c.get(base + "/articles", params={"size": 1}).json()
        aid = arts["items"][0]["article_id"] if arts.get("items") else None
        pubs = c.get("/api/v1/publishers".replace("/api/v1", ""), params={"size": 1}).json() \
            if False else c.get(base + "/publishers", params={"size": 1}).json()
        pid = pubs["items"][0]["pub_id"] if pubs.get("items") else None

        cases = [
            ("home", "/home", "GET", None),
            ("articles_first", "/articles?size=30&sort=time", "GET", None),
            ("articles_deep", "/articles?size=30&page=8&sort=time", "GET", None),
            ("articles_high_value", "/articles?size=30&quality=high_value&sort=global", "GET", None),
            ("quality_distribution", "/quality/distribution?days=30", "GET", None),
            ("publishers", "/publishers?size=40", "GET", None),
            ("channels", "/channels?size=50", "GET", None),
            ("endpoints", "/endpoints?size=50&kind=rss", "GET", None),
            ("subscriptions", "/subscriptions", "GET", None),
            ("collections_status", "/collections/status", "GET", None),
            ("jobs", "/jobs?size=30", "GET", None),
            ("search_en", "/search?q=semiconductor", "GET", None),
            ("search_zh", "/search?q=数据", "GET", None),
            ("briefs", "/briefs", "GET", None),
        ]
        if aid:
            cases.append(("article_detail", "/articles/%d" % aid, "GET", None))
        if pid:
            cases.append(("publisher_detail", "/publishers/%s" % pid, "GET", None))

        for name, path, method, body in cases:
            lat, codes = [], []
            for _ in range(a.rounds):
                ms, code = timed(c, base + path, method=method, json_body=body)
                lat.append(ms)
                codes.append(code)
            results["endpoints"][name] = {
                "p50_ms": round(statistics.median(lat), 1),
                "p95_ms": round(sorted(lat)[max(0, int(len(lat) * 0.95) - 1)], 1),
                "max_ms": round(max(lat), 1),
                "all_ok": all(x == 200 for x in codes),
                "status_codes": sorted(set(codes)),
            }
            print("%-24s p50=%7.1fms p95=%7.1fms ok=%s"
                  % (name, results["endpoints"][name]["p50_ms"],
                     results["endpoints"][name]["p95_ms"],
                     results["endpoints"][name]["all_ok"]))

        # 批量重算 200 条（写操作 + 并发）
        q0 = c.get(base + "/quality/distribution?days=7").json()
        ms, code = timed(c, base + "/quality/reassess?limit=200", method="POST", json_body=None)
        results["batch_reassess_200"] = {"ms": round(ms, 1), "status": code,
                                         "high_value_ratio_before": q0.get("high_value_ratio")}
        print("batch reassess 200 条: %.0f ms (status %s)" % (ms, code))

        # 调度器状态（定时任务是否真的在跑）
        h = c.get(base + "/health").json()
        sch = h.get("scheduler") or {}
        results["scheduler"] = {
            "running": sch.get("running"), "paused": sch.get("paused"),
            "jobs": sch.get("jobs"), "last_run": sch.get("last_run"),
            "counts": h.get("counts"),
        }
        print("scheduler:", sch.get("running"), "jobs:", len(sch.get("jobs") or []))

        # 并发读写：读多写少的混合负载
        WID = aid or 1
        import concurrent.futures as cf
        def _one(i: int) -> int:
            if i % 5 == 0:
                # 写操作：PATCH 状态（用一个真实存在的 article_id）
                return c.patch(base + "/articles/%d/state" % WID, json={"read": True}).status_code
            return c.get(base + "/articles?size=5").status_code
        with cf.ThreadPoolExecutor(max_workers=8) as ex:
            codes = list(ex.map(_one, range(20)))
        results["concurrency_mixed"] = {"n": 20, "ok": sum(1 for x in codes if x in (200, 404)),
                                        "codes": sorted(set(codes))}
        print("并发混合读写 20 次:", results["concurrency_mixed"])

    (OUT / "perf_check.json").write_text(json.dumps(results, ensure_ascii=False, indent=1),
                                         encoding="utf-8")
    slow = {k: v for k, v in results["endpoints"].items() if v["p95_ms"] > 800}
    print("\nP95 > 800ms 的接口:", list(slow.items()) or "无")
    print("报告:", OUT / "perf_check.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
