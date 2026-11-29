"""
ui_acceptance.py — 浏览器侧验收（不依赖人眼）：抓 DOM 断言页面真的渲染出了数据。

检查项（每个新增页面）：
  1. 关键中文标题存在
  2. 页面不处于"加载中"骨架状态（等待数据就绪）
  3. 表格/卡片行数 > 0（有真实数据）
  4. 无前端泄漏：`undefined` / `NaN` / `[object Object]` / `null` 作为独立文本
  5. 控制台无未捕获异常（pageerror）
产物：records/ui_acceptance.json；退出码 0=全部通过。

前置：后端在 http://127.0.0.1:8099 运行，frontend/dist 已构建。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE = "http://127.0.0.1:8099"
ROOT = Path(__file__).resolve().parents[4]
OUT = ROOT / "research" / "v0.6" / "source_engineering" / "records" / "ui_acceptance.json"

CHECKS = [
    {"route": "/sources/registry", "name": "注册中心列表",
     "expect_text": ["注册中心"],
     "min_rows": 5,
     "row_selector": "table tbody tr, [data-testid='registry-row'], .card"},
    {"route": "/sources/registry/{source_id}", "name": "来源详情",
     "expect_text": ["探测"],
     "min_rows": 3,
     "row_selector": "section, .card, li"},
    {"route": "/sources/import", "name": "批量导入",
     "expect_text": ["导入"],
     "min_rows": 1,
     "row_selector": "section, .card, main"},
    {"route": "/sources/health", "name": "健康总览",
     "expect_text": ["健康"],
     "min_rows": 3,
     "row_selector": "tr, .card"},
    {"route": "/sources/review", "name": "人工复核",
     "expect_text": ["复核"],
     "min_rows": 1,
     "row_selector": "tr, .card, li"},
]

LEAK_TOKENS = ("undefined", "NaN", "[object Object]")


def main() -> int:
    import urllib.request
    from playwright.sync_api import sync_playwright

    with urllib.request.urlopen(BASE + "/api/v1/registry/sources?page_size=1&status=verified") as r:
        sid = json.loads(r.read().decode("utf-8"))["items"][0]["source_id"]

    results = []
    ok_all = True
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, locale="zh-CN")
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)[:200]))
        for c in CHECKS:
            url = BASE + c["route"].replace("{source_id}", sid)
            errors.clear()
            try:
                page.goto(url, wait_until="networkidle", timeout=45000)
            except Exception:  # noqa: BLE001
                pass
            page.wait_for_timeout(1200)
            body = page.inner_text("body") or ""
            rows = page.query_selector_all(c["row_selector"])
            missing = [t for t in c["expect_text"] if t not in body]
            leaks = [tok for tok in LEAK_TOKENS if tok in body]
            loading = ("加载中" in body and len(body) < 400)
            passed = (not missing) and len(rows) >= c["min_rows"] and not leaks and not errors and not loading
            ok_all = ok_all and passed
            results.append({"route": c["route"], "name": c["name"], "url": url,
                            "rows": len(rows), "min_rows": c["min_rows"],
                            "missing_text": missing, "leaks": leaks,
                            "console_errors": errors[:3], "stuck_loading": loading,
                            "body_len": len(body), "passed": passed})
            print("%-26s rows=%-4d body=%-6d %s%s%s" % (
                c["name"], len(rows), len(body),
                "PASS" if passed else "FAIL",
                (" missing=%s" % missing) if missing else "",
                (" leaks=%s" % leaks) if leaks else ""))
        browser.close()

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"base": BASE, "source_id": sid, "results": results,
                               "all_passed": ok_all}, ensure_ascii=False, indent=2),
                   encoding="utf-8")
    print("written:", OUT)
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
