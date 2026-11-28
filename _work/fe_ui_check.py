import json
import pathlib

from playwright.sync_api import sync_playwright

BASE = "http://127.0.0.1:8077"
OUT = pathlib.Path(r"E:\Work\search\information-workbench\evidence\v0.4\screenshots")
OUT.mkdir(parents=True, exist_ok=True)
RESULT = {}

with sync_playwright() as p:
    browser = p.chromium.launch(channel="msedge", headless=True)
    ctx = browser.new_context(viewport={"width": 1680, "height": 1150})
    page = ctx.new_page()
    errors = []
    page.on("console", lambda m: errors.append("console:" + m.text) if m.type == "error" else None)
    page.on("pageerror", lambda e: errors.append("pageerror:" + str(e)))

    # ---------------- 1. 主动研究首页
    page.goto(BASE + "/research", wait_until="networkidle")
    page.wait_for_selector("text=主动研究", timeout=20000)
    page.wait_for_timeout(1200)
    page.screenshot(path=str(OUT / "10_research_home.png"), full_page=True)
    body = page.inner_text("body")
    RESULT["home_has"] = {k: (k in body) for k in ["主动研究", "缺口", "候选信源", "搜索服务状态", "新建研究任务"]}
    RESULT["home_counts"] = page.evaluate(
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
    RESULT["home_empty_task_state"] = "还没有研究任务" in body

    # ---------------- 2. 新建任务表单
    form_card = page.locator("div.card").filter(has_text="新建研究任务").first
    form_card.scroll_into_view_if_needed()
    form_card.screenshot(path=str(OUT / "11_research_new_task_form.png"))

    # ---------------- 3. 候选信源
    page.goto(BASE + "/sources/candidates", wait_until="networkidle")
    page.wait_for_timeout(1200)
    page.screenshot(path=str(OUT / "12_source_candidates.png"), full_page=True)
    cand_body = page.inner_text("body")
    RESULT["candidates_has"] = {k: (k in cand_body) for k in ["候选信源", "还没有候选信源", "状态筛选"]}
    RESULT["candidate_empty_state"] = "还没有候选信源" in cand_body

    # ---------------- 4. 事件详情：证据完整性 + 主动研究
    ev_id = "EV3c2a5bfd42e84796fc"
    page.goto(BASE + "/events/" + ev_id, wait_until="networkidle")
    page.wait_for_timeout(2000)
    page.screenshot(path=str(OUT / "13_event_detail_research.png"), full_page=True)
    ev_body = page.inner_text("body")
    RESULT["event_has"] = {k: (k in ev_body) for k in
                           ["证据完整性", "主动研究", "查找原始来源", "补全缺失证据", "搜索独立验证",
                            "搜索最新进展", "深入研究", "分析证据缺口"]}
    RESULT["event_integrity"] = page.evaluate(
        """() => {
          const d = document.querySelector('#integrity');
          return d ? d.innerText.split('\\n').slice(0, 14) : null;
        }"""
    )

    # 缺口分析（真实调用 POST /research/events/{id}/gaps/analyze）
    try:
        page.get_by_role("button", name="分析证据缺口").click()
        page.wait_for_timeout(2500)
        RESULT["gap_analyze"] = page.evaluate(
            """() => {
              const d = document.querySelector('#active-research');
              return d ? d.innerText.split('\\n').slice(0, 12) : null;
            }"""
        )
        page.locator("#active-research").screenshot(
            path=str(OUT / "14_event_gap_analyze.png"))
    except Exception as e:  # noqa: BLE001
        RESULT["gap_analyze_error"] = str(e)

    # ---------------- 5. 通过表单新建一个真实任务（不立即执行）
    page.goto(BASE + "/research", wait_until="networkidle")
    page.wait_for_timeout(1000)
    selects = page.locator("form select")
    options = selects.nth(0).locator("option").all_inner_texts()
    values = selects.nth(0).locator("option").evaluate_all("els => els.map(e => e.value)")
    target = None
    for v, txt in zip(values, options):
        if v:
            target = v
            break
    RESULT["event_picker_first"] = target
    if target:
        selects.nth(0).select_option(target)
        page.wait_for_timeout(300)
        page.get_by_role("button", name="新建研究任务").click()
        page.wait_for_selector("text=已创建任务", timeout=20000)
        page.wait_for_timeout(1200)
        page.screenshot(path=str(OUT / "15_research_task_created.png"), full_page=True)
        created_text = page.inner_text("body")
        RESULT["created_ok"] = "已创建任务" in created_text
        task_id = page.evaluate(
            """() => {
              const els = Array.from(document.querySelectorAll('span.font-mono'));
              const t = els.find(e => /^RT/.test(e.innerText.trim()));
              return t ? t.innerText.trim() : null;
            }"""
        )
        RESULT["task_id"] = task_id
        if task_id:
            page.goto(BASE + "/research/task/" + task_id, wait_until="networkidle")
            page.wait_for_timeout(2500)
            page.screenshot(path=str(OUT / "16_research_task_detail.png"), full_page=True)
            t_body = page.inner_text("body")
            RESULT["task_page_has"] = {k: (k in t_body) for k in
                                       ["研究任务详情", "搜索计划", "已执行查询", "搜索结果与判断",
                                        "已发现证据", "事件证据缺口", "本次没有发现实质新证据",
                                        "生成研究报告", "发现候选信源"]}
            RESULT["task_page_head"] = t_body.split("\n")[:24]

    RESULT["console_errors"] = errors
    RESULT["url_final"] = page.url
    browser.close()

io = __import__("io")
io.open(r"E:\Work\search\information-workbench\_work\fe_ui_result.json", "w",
        encoding="utf-8", newline="\n").write(
    json.dumps(RESULT, ensure_ascii=False, indent=1))
print(json.dumps(RESULT, ensure_ascii=False, indent=1)[:6000])
