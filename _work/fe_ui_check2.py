import io
import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8077"
OUT = pathlib.Path(r"E:\Work\search\information-workbench\evidence\v0.4\screenshots")
TASK = "RTb1964f12df8e154e59"
EV = "EV3c2a5bfd42e84796fc"
R = {}

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(viewport={"width": 1680, "height": 1150})
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))

    # 1) 首页（已有一个真实任务，来自表单创建）
    page.goto(BASE + "/research", wait_until="networkidle")
    page.wait_for_selector("text=新建研究任务", timeout=20000)
    page.wait_for_timeout(1500)
    page.screenshot(path=str(OUT / "10_research_home.png"), full_page=True)
    body = page.inner_text("body")
    R["home_has"] = {k: (k in body) for k in
                     ["主动研究", "缺口", "候选信源", "搜索服务状态", "新建研究任务", "当前任务"]}
    R["home_counts"] = page.evaluate(
        """() => {
          const out = {};
          document.querySelectorAll('div.card').forEach(d => {
            const t = d.innerText || '';
            const m = t.match(/^(进行中任务|开放缺口|已解决缺口|候选信源|今日查询数|今日 AI credits)/);
            if (m) out[m[1]] = t.split('\\n').slice(0, 3).join(' | ');
          });
          return out;
        }"""
    )
    R["home_gap_samples"] = page.evaluate(
        """() => Array.from(document.querySelectorAll('div.card'))
             .filter(d => /缺少准确时间|缺少后续进展|缺少实际影响证据/.test(d.innerText))
             .slice(0, 2).map(d => d.innerText.split('\\n').slice(0, 4).join(' | '))"""
    )
    cur = page.locator("div.space-y-2").filter(has_text="当前任务（进行中 / 排队中）").first
    cur.screenshot(path=str(OUT / "17_research_current_task.png"))

    # 2) 新建任务表单
    page.locator("div.card").filter(has_text="新建研究任务").first.screenshot(
        path=str(OUT / "11_research_new_task_form.png"))

    # 3) 候选信源
    page.goto(BASE + "/sources/candidates", wait_until="networkidle")
    page.wait_for_timeout(1200)
    page.screenshot(path=str(OUT / "12_source_candidates.png"), full_page=True)
    cb = page.inner_text("body")
    R["candidates_has"] = {k: (k in cb) for k in ["候选信源", "还没有候选信源", "状态筛选"]}

    # 4) 事件详情：证据完整性 + 主动研究 + 缺口分析
    page.goto(BASE + "/events/" + EV, wait_until="networkidle")
    page.wait_for_timeout(2200)
    page.screenshot(path=str(OUT / "13_event_detail_research.png"), full_page=True)
    eb = page.inner_text("body")
    R["event_has"] = {k: (k in eb) for k in
                      ["证据完整性", "主动研究", "查找原始来源", "补全缺失证据",
                       "搜索独立验证", "搜索最新进展", "深入研究", "分析证据缺口"]}
    R["event_integrity"] = page.evaluate(
        "() => { const d = document.querySelector('#integrity');"
        " return d ? d.innerText.split('\\n').slice(0, 14) : null; }")
    page.get_by_role("button", name="分析证据缺口").click()
    page.wait_for_timeout(2500)
    R["gap_analyze"] = page.evaluate(
        "() => { const d = document.querySelector('#active-research');"
        " return d ? d.innerText.split('\\n').slice(6, 16) : null; }")
    page.locator("#active-research").screenshot(path=str(OUT / "14_event_gap_analyze.png"))

    # 5) 任务详情（真实任务，QUEUED，未执行）
    page.goto(BASE + "/research/task/" + TASK, wait_until="networkidle")
    page.wait_for_timeout(2500)
    page.screenshot(path=str(OUT / "16_research_task_detail.png"), full_page=True)
    tb = page.inner_text("body")
    R["task_has"] = {k: (k in tb) for k in
                     ["研究任务详情", "搜索计划", "已执行查询", "搜索结果与判断", "已发现证据",
                      "事件证据缺口", "本次没有发现实质新证据", "还没有执行过任何一轮",
                      "生成研究报告", "发现候选信源", "导出报告"]}
    R["task_header"] = page.evaluate(
        """() => {
          const c = document.querySelectorAll('div.card')[0];
          return c ? c.innerText.split('\\n').slice(0, 22) : null;
        }""")
    R["console_errors"] = errors
    browser.close()

io.open(r"E:\Work\search\information-workbench\_work\fe_ui_result2.json", "w",
        encoding="utf-8", newline="\n").write(json.dumps(R, ensure_ascii=False, indent=1))
print(json.dumps(R, ensure_ascii=False, indent=1))
