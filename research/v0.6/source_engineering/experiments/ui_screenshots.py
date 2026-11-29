"""
ui_screenshots.py — 用 Playwright 给 v0.6 新增页面与既有页面拍照（1366×900，与真实使用分辨率一致）。

前置：后端已在 http://127.0.0.1:8099 启动（`frontend/dist` 已构建，由后端静态托管）。

用法：
    & $py research/v0.6/source_engineering/experiments/ui_screenshots.py
产物：docs/v0.6/ui_screenshots/*.png，并写 docs/v0.6/ui_screenshots/INDEX.md
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

BASE = "http://127.0.0.1:8099"
ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "docs" / "v0.6" / "ui_screenshots"

PAGES = [
    ("01_registry_list", "/sources/registry", "信息源注册中心·列表（141 源，含筛选与质量分）"),
    ("02_registry_detail", "/sources/registry/{source_id}", "来源详情（六层身份 / 探测历史 / 质量维度）"),
    ("03_registry_import", "/sources/import", "批量导入（上传 → dry-run 校验 → 提交）"),
    ("04_registry_health", "/sources/health", "来源健康总览（熔断/退避/失效/漂移）"),
    ("05_registry_review", "/sources/review", "人工复核队列"),
    ("06_sources_existing", "/sources", "v0.5 既有信源页（未重设计，仅作为设计系统基准）"),
    ("07_today", "/today", "v0.5 既有今日视图（未改动）"),
]


def main() -> int:
    from playwright.sync_api import sync_playwright
    import json
    import urllib.request

    OUT.mkdir(parents=True, exist_ok=True)

    # 取一个真实 source_id 用于详情页
    try:
        with urllib.request.urlopen(BASE + "/api/v1/registry/sources?page_size=1&status=verified") as r:
            sid = json.loads(r.read().decode("utf-8"))["items"][0]["source_id"]
    except Exception as exc:  # noqa: BLE001
        print("无法获取 source_id（后端未启动？）：%s" % exc)
        return 2
    print("source_id =", sid)

    rows = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 900},
                                  locale="zh-CN", timezone_id="Asia/Shanghai")
        page = ctx.new_page()
        for name, path, desc in PAGES:
            url = BASE + path.replace("{source_id}", sid)
            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
            except Exception:  # noqa: BLE001 - 有长轮询页面会超时，仍然截图
                pass
            page.wait_for_timeout(1200)
            file = OUT / ("%s.png" % name)
            page.screenshot(path=str(file), full_page=True)
            title = page.title()
            text_len = len(page.inner_text("body") or "")
            print("%-22s %-46s text=%d" % (name, url.replace(BASE, ""), text_len))
            rows.append((name, path, desc, title, text_len))
        browser.close()

    stamp = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    index = ["# v0.6 页面截图索引", "",
             "> 截图时间：%s（1366×900，全页截图，zh-CN）" % stamp,
             "> 由 `research/v0.6/source_engineering/experiments/ui_screenshots.py` 生成，"
             "对 `frontend/dist` 构建产物 + 真实后端（141 源已导入）截图，非静态稿。", "",
             "| 文件 | 路由 | 说明 | 页面标题 | 正文长度 |", "|---|---|---|---|---|"]
    for name, path, desc, title, ln in rows:
        index.append("| `%s.png` | `%s` | %s | %s | %d |" % (name, path, desc, title, ln))
    (OUT / "INDEX.md").write_text("\n".join(index) + "\n", encoding="utf-8")
    print("written:", OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
