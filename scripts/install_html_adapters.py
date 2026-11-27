#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
install_html_adapters.py —— 把 config/adapters/*.yaml 装成订阅（HTML 列表适配器）

用途：Phase 1 有 1 013 个"结构稳定的列表页"，本脚本把人工验证过的选择器配置
落地为可用订阅，并把测试结果写入 evidence/collection_logs/html_adapter_tests.json。

用法：
  python scripts/install_html_adapters.py --test        # 只测试，不改数据库
  python scripts/install_html_adapters.py --install     # 测试通过后写入订阅
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.collectors.html_list import HtmlListCollector      # noqa: E402
from app.config import settings                             # noqa: E402
from app.db import session_scope                            # noqa: E402
from app.models import Endpoint, Subscription                # noqa: E402

CFG = ROOT / "config" / "adapters"
OUT = ROOT / "evidence" / "collection_logs" / "html_adapter_tests.json"


def load_specs() -> list[dict]:
    specs = []
    for p in sorted(CFG.glob("html_*.yaml")):
        d = yaml.safe_load(p.read_text(encoding="utf-8"))
        d["_file"] = p.name
        specs.append(d)
    return specs


def test_one(spec: dict) -> dict:
    col = HtmlListCollector()
    with session_scope() as s:
        ep = s.get(Endpoint, spec["ep_id"])
        url = ep.url if ep else None
    if not url:
        return {"name": spec["name"], "ep_id": spec["ep_id"], "ok": False,
                "error": "端点不存在"}
    res = col.collect(url=url, config=spec["config"])
    return {
        "name": spec["name"], "ep_id": spec["ep_id"], "url": url,
        "ok": bool(res.ok and res.items), "http_status": res.http_status,
        "items": len(res.items), "note": res.note, "error": res.error_message,
        "samples": [{"title": i.title[:80], "url": i.url[:120],
                     "published_at": i.published_at.isoformat() if i.published_at else None}
                    for i in res.items[:3]],
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--test", action="store_true")
    ap.add_argument("--install", action="store_true")
    a = ap.parse_args()
    specs = load_specs()
    results = []
    for spec in specs:
        r = test_one(spec)
        r["file"] = spec["_file"]
        results.append(r)
        print("%-22s items=%-3s %s %s" % (r["name"], r.get("items"),
                                          "OK" if r.get("ok") else "FAIL",
                                          (r.get("error") or r.get("note") or "")[:70]))
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"tested_at": "2026-11-27", "results": results},
                              ensure_ascii=False, indent=1), encoding="utf-8")
    print("报告：", OUT)

    if a.install:
        installed = 0
        for spec in specs:
            r = next((x for x in results if x["name"] == spec["name"]), None)
            if not r or not r.get("ok"):
                print("跳过（测试未通过）：", spec["name"])
                continue
            with session_scope() as s:
                ep = s.get(Endpoint, spec["ep_id"])
                if ep is None:
                    continue
                sub = s.execute(__import__("sqlalchemy").select(Subscription)
                                .where(Subscription.ep_id == ep.ep_id)).scalars().first()
                if sub is None:
                    sub = Subscription(ep_id=ep.ep_id, ch_id=ep.ch_id, pub_id=ep.pub_id)
                    s.add(sub)
                sub.enabled = True
                sub.collector = "html"
                sub.adapter = spec["name"]
                sub.config = spec["config"]
                sub.frequency_minutes = int(spec.get("frequency_minutes") or 360)
                sub.priority = 2
                sub.note = ("HTML 列表适配器（选择器已实测）：%s" % spec["_file"])[:500]
                ep.collection_state = "SEEDED"
                installed += 1
        print("已安装适配器订阅：", installed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
