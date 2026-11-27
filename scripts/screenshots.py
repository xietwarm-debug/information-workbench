#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
screenshots.py —— 用真实浏览器打开真实运行的界面并截图（不接受"示意图"）

前置：后端已启动（默认 http://127.0.0.1:8077），前端已构建（frontend/dist）。
用法：python scripts/screenshots.py [--base http://127.0.0.1:8077]
输出：evidence/screenshots/*.png
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence" / "v0.2.1" / "screenshots_after"

PAGES = [
    ("01_today", "/", "今日情报"),
    ("02_latest", "/latest", "最新信息"),
    ("03_topics", "/topics", "关注主题"),
    ("04_sources", "/sources", "信源库"),
    ("05_notes", "/notes", "收藏与笔记"),
    ("06_collect", "/collect", "采集管理"),
    ("07_settings", "/settings", "系统设置"),
    ("10_today_empty", "/?day=2020-01-01", "今日情报(空态/历史日)"),
    ("11_latest_high_value", "/latest?quality=high_value", "最新信息(高价值)"),
    ("12_latest_backfill", "/latest?quality=backfill", "最新信息(历史补采)"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8077")
    ap.add_argument("--width", type=int, default=1440)
    ap.add_argument("--height", type=int, default=900)
    a = ap.parse_args()
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("未安装 playwright：pip install playwright && playwright install chromium")
        return 2
    OUT.mkdir(parents=True, exist_ok=True)
    made = []
    with sync_playwright() as p:
        browser = None
        # 优先用本机已装的 Edge/Chrome（避免下载 Chromium）；都不行再退回自带浏览器
        for kwargs in ({"channel": "msedge"}, {"channel": "chrome"}, {}):
            try:
                browser = p.chromium.launch(**kwargs)
                print("  使用浏览器：", kwargs.get("channel") or "playwright-chromium")
                break
            except Exception as e:  # noqa: BLE001
                last = e
        if browser is None:
            print("无法启动浏览器：", str(last)[:200])
            return 2
        page = browser.new_page(viewport={"width": a.width, "height": a.height},
                                device_scale_factor=1)
        for name, path, title in PAGES:
            url = a.base.rstrip("/") + path
            page.goto(url, wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(2200)
            f = OUT / ("%s.png" % name)
            page.screenshot(path=str(f), full_page=False)
            made.append((name, title, str(f)))
            print("  截图 %-16s %s" % (name, url))
        # 详情页：直接走深链（v0.2.1 新增 /article/:id）
        try:
            import json as _json, urllib.request as _u
            with _u.urlopen(a.base.rstrip("/") + "/api/v1/articles?size=1&quality=high_value") as r:
                aid = _json.loads(r.read().decode())["items"][0]["article_id"]
            page.goto(a.base.rstrip("/") + "/article/%d" % aid, wait_until="networkidle",
                      timeout=60000)
            page.wait_for_timeout(2500)
            f = OUT / "08_article_detail.png"
            page.screenshot(path=str(f), full_page=False)
            made.append(("08_article_detail", "信息详情", str(f)))
            print("  截图 08_article_detail (article_id=%d)" % aid)
        except Exception as e:  # noqa: BLE001
            print("  详情页截图失败：", str(e)[:120])
        try:
            page.goto(a.base.rstrip("/") + "/latest", wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(1500)
            btns = page.locator("ul li button")
            if btns.count() > 0:
                btns.first.click()
                page.wait_for_timeout(2500)
                f = OUT / "08_article_detail.png"
                page.screenshot(path=str(f), full_page=False)
                made.append(("08_article_detail", "信息详情", str(f)))
                print("  截图 08_article_detail")
        except Exception as e:  # noqa: BLE001
            print("  详情页截图失败：", str(e)[:120])
        # 小窗口（1366x768）验证布局
        page.set_viewport_size({"width": 1366, "height": 768})
        page.goto(a.base.rstrip("/") + "/", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(1800)
        f = OUT / "09_today_1366x768.png"
        page.screenshot(path=str(f), full_page=False)
        made.append(("09_today_1366x768", "今日情报(1366)", str(f)))
        browser.close()
    print("完成：%d 张" % len(made))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
