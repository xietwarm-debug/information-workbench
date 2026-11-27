#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
collect_once.py —— 命令行采集（用于手动触发、冒烟测试与 CI）

用法：
  python scripts/collect_once.py --list                 # 列出订阅与状态
  python scripts/collect_once.py --ep E1234567890       # 采集单个入口
  python scripts/collect_once.py --due --limit 10       # 采集到期的前 10 个入口
  python scripts/collect_once.py --all --limit 20       # 忽略频率，采前 20 个已订阅入口
  python scripts/collect_once.py --api-probe            # 逐个探测 4 个 API 适配器是否可用
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.db import session_scope                      # noqa: E402
from app.models import Endpoint, Subscription          # noqa: E402
from app.services import collector_runner as runner    # noqa: E402


def cmd_list() -> None:
    with session_scope() as s:
        rows = []
        for sub in s.query(Subscription).all():
            ep = s.get(Endpoint, sub.ep_id)
            if not ep:
                continue
            rows.append({
                "ep_id": ep.ep_id, "collector": sub.collector, "enabled": sub.enabled,
                "freq_min": sub.frequency_minutes, "state": ep.collection_state,
                "fails": ep.consecutive_failures, "last_run": str(ep.last_run_at or ""),
                "url": ep.url[:100],
            })
        print(json.dumps({"subscriptions": len(rows), "items": rows}, ensure_ascii=False, indent=1))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--ep", nargs="*", default=[])
    ap.add_argument("--due", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--api-probe", action="store_true")
    ap.add_argument("--no-body", action="store_true", help="不抓原文正文（只解析列表/feed）")
    a = ap.parse_args()

    if a.list:
        cmd_list()
        return 0

    if a.api_probe:
        from app.collectors.api_adapters import ADAPTERS
        out = {}
        for key, ad in ADAPTERS.items():
            res = ad.collect(url="", config=dict(ad.default_config, max_items=3))
            out[key] = {"ok": res.ok, "items": len(res.items), "http": res.http_status,
                        "error": res.error_message,
                        "sample": [i.title[:70] for i in res.items[:2]]}
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    ep_ids: list[str] = list(a.ep)
    if a.due:
        ep_ids += runner.due_subscriptions()
    if a.all:
        with session_scope() as s:
            ep_ids += [sub.ep_id for sub in s.query(Subscription)
                       .filter(Subscription.enabled.is_(True)).all()]
    ep_ids = list(dict.fromkeys(ep_ids))
    if a.limit:
        ep_ids = ep_ids[:a.limit]
    if not ep_ids:
        print("没有要采集的入口（可用 --list 查看）", file=sys.stderr)
        return 2
    results = runner.run_many(ep_ids, trigger="cli")
    ok = sum(1 for r in results if r.get("ok"))
    total_new = sum(r.get("new", 0) for r in results)
    print(json.dumps({"attempted": len(results), "ok": ok, "new_articles": total_new,
                      "results": results}, ensure_ascii=False, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
