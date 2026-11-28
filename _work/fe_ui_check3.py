import io
import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8077"
OUT = pathlib.Path(r"E:\Work\search\information-workbench\evidence\v0.4\screenshots")
TASK = "RTb1964f12df8e154e59"
R = {}

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(viewport={"width": 1680, "height": 1150})
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))

    page.goto(BASE + "/research/task/" + TASK, wait_until="networkidle")
    page.wait_for_timeout(1500)
    page.get_by_role("button", name="生成研究报告").click()
    # 报告由后端生成（可能调用 AI，等它出现或超时）
    try:
        page.wait_for_selector("text=报告已生成", timeout=120000)
    except Exception as e:  # noqa: BLE001
        R["report_wait_error"] = str(e)[:200]
    page.wait_for_timeout(1500)
    page.screenshot(path=str(OUT / "18_research_task_report.png"), full_page=True)
    body = page.inner_text("body")
    R["report_rendered"] = "报告已生成" in body
    R["export_button"] = "导出报告" in body
    R["report_block"] = page.evaluate(
        """() => {
          const cards = Array.from(document.querySelectorAll('div.card'));
          const c = cards.find(d => /报告已生成/.test(d.innerText));
          return c ? c.innerText.split('\\n').slice(0, 14) : null;
        }""")
    R["console_errors"] = errors
    browser.close()

io.open(r"E:\Work\search\information-workbench\_work\fe_ui_result3.json", "w",
        encoding="utf-8", newline="\n").write(json.dumps(R, ensure_ascii=False, indent=1))
print(json.dumps(R, ensure_ascii=False, indent=1))
