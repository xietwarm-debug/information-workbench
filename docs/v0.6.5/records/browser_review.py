"""Run with Playwright Chromium against an isolated, writable test instance."""
import argparse
import json
import re
from pathlib import Path
from playwright.sync_api import sync_playwright, expect

parser = argparse.ArgumentParser()
parser.add_argument("--url", required=True, help="Local front end using an isolated database")
parser.add_argument("--round", required=True)
args = parser.parse_args()
if not re.fullmatch(r"http://127\.0\.0\.1:\d+", args.url):
    parser.error("Pass a loopback URL backed by a test database")
out = Path(__file__).resolve().parent
shots = out.parent / "screenshots"
rows = []
errors = []

def record(name, clicks, fn):
    try:
        detail = fn()
        rows.append(dict(task=name, clicks=clicks, passed=True, detail=detail))
    except Exception as exc:
        rows.append(dict(task=name, passed=False, error=str(exc)[:550]))
    (out / f"{args.round}-tasks.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf8")

with sync_playwright() as pw:
    browser = pw.chromium.launch()
    p = browser.new_page(viewport=dict(width=1366, height=768))
    p.set_default_timeout(5000)
    p.on("pageerror", lambda err: errors.append(str(err)))
    health = p.request.get(args.url + "/api/v1/health").json()
    if ".audit-runtime" not in health["db"]["path"]:
        parser.error("Use a disposable copy under .audit-runtime")
    def go(path):
        p.goto(args.url + path)
        p.wait_for_timeout(650)
    def shot(name):
        p.screenshot(path=shots / f"{args.round}-{name}.png", animations="disabled")
    def link(name):
        p.get_by_role("link", name=name, exact=True).first.click()
    def button(name):
        p.get_by_role("button", name=name, exact=True).first.click()
    def text():
        return p.locator("main").inner_text()
    go("/")
    record("首次进入今日", 0, lambda: text()[:320])
    shot("today")
    record("进入发现", 1, lambda: link("发现"))
    card = p.get_by_test_id("article-row").first
    card.wait_for()
    cardid = card.get_attribute("data-article-id")
    before_read = p.request.get(args.url + "/api/v1/articles/" + cardid).json()["read"]
    before_scroll = p.locator("main").evaluate("e=>e.scrollTop")
    record("预览第一篇", 1, lambda: card.get_by_role("button").click())
    expect(p.locator("dialog")).to_be_visible()
    p.wait_for_timeout(350)
    shot("preview")
    record("列表内预览的内容", 0, lambda: p.locator("dialog").inner_text()[:1000])
    def switch():
        button("下一篇 →")
        button("← 上一篇")
        button("关闭")
        assert p.request.get(args.url + "/api/v1/articles/" + cardid).json()["read"] == before_read
        assert abs(p.locator("main").evaluate("e=>e.scrollTop") - before_scroll) < 2
        card.get_by_role("button").click()
        return dict(route=p.url, article=cardid, saved_position=p.locator("main").evaluate("(e)=>e.scrollTop"))
    record("切换预览并返回原条目、阅读标志保持", 4, switch)
    def toggle(which):
        btn=p.locator("dialog button").filter(has_text=re.compile(which)).first
        expect(btn).to_be_enabled()
        before=btn.get_attribute("aria-pressed")
        btn.click()
        expect(btn).to_have_attribute("aria-pressed","false" if before=="true" else "true")
        return btn.inner_text()
    record("切换收藏",1,lambda:toggle("收藏"))
    record("撤销收藏",1,lambda:toggle("收藏"))
    record("切换稍后阅读",1,lambda:toggle("稍后阅读"))
    record("还原队列",1,lambda:toggle("稍后阅读"))
    record("打开阅读器",1,lambda:link("打开阅读器"))
    p.get_by_test_id("article-detail").wait_for()
    p.wait_for_timeout(500)
    shot("reader")
    def source():
        source=p.get_by_test_id("source-link")
        href=source.get_attribute("href")
        with p.expect_popup() as tab:
            source.click(no_wait_after=True,timeout=5000)
        tab.value.close()
        return href
    record("核对并打开原始出处",1,source)
    def notes():
        note=p.get_by_test_id("note-textarea")
        if not note.is_visible():
            p.get_by_role("button",name=re.compile("笔记")).first.click()
        old=note.input_value()
        marker="（隔离副本刷新验收）"
        note.fill(old+marker)
        p.get_by_test_id("note-save").click()
        expect(p.get_by_test_id("note-status")).to_contain_text("已保存")
        p.reload()
        if not note.is_visible():
            candidate=p.get_by_role("button",name=re.compile("笔记"))
            if candidate.count():candidate.first.click()
        expect(note).to_have_value(old+marker)
        note.fill(old);p.get_by_test_id("note-save").click()
        return "刷新后内容一致，已还原测试笔记"
    record("保存笔记并刷新核对",2,notes)
    def restore_position():
        reader = p.get_by_test_id("article-detail")
        reader.evaluate("e=>e.scrollTop=560")
        p.wait_for_timeout(250)
        previous = reader.evaluate("e=>e.scrollTop")
        assert previous > 0
        p.reload()
        expect(reader).to_be_visible()
        restored = reader.evaluate("e=>e.scrollTop")
        assert abs(restored - previous) <= 2, (previous,restored)
        return dict(before=previous, after=restored)
    record("阅读位置刷新恢复",0,restore_position)
    go("/latest")
    def search():
        p.get_by_role("searchbox").first.fill("AI")
        p.get_by_role("searchbox").first.press("Enter")
        p.wait_for_timeout(750)
        return dict(url=p.url,first=p.get_by_test_id("article-row").first.inner_text(timeout=15000)[:200])
    record("搜索文章",1,search)
    def domain():
        go("/latest")
        p.get_by_label("领域",exact=True).select_option(index=1)
        p.wait_for_timeout(650)
        p.get_by_test_id("article-row").first.wait_for(timeout=15000)
        return dict(url=p.url,domains=p.get_by_test_id("article-row").evaluate_all("(els)=>[...new Set(els.map(e=>e.dataset.domain))]"))
    record("筛选领域",1,domain)
    link("研究"); p.wait_for_timeout(500)
    def report():
        button("历史研究报告")
        options=p.locator(".desk-report-title")
        options.first.click()
        p.wait_for_timeout(500)
        return dict(url=p.url,text=text()[:350])
    record("打开历史研究记录",2,report)
    record("查看关注事件",1,lambda:(link("我的关注"),text()[:300])[1])
    go("/settings")
    record("确认功能可用性",0,lambda:text()[:650])
    def sound():
        checkbox=p.get_by_label("开启音效")
        expect(checkbox).not_to_be_checked()
        checkbox.check()
        p.get_by_role("slider",name=re.compile("音量")).fill("33")
        button("试听")
        p.reload()
        expect(checkbox).to_be_checked()
        expect(p.get_by_role("slider",name=re.compile("音量"))).to_have_value("33")
        checkbox.uncheck()
        return "开启→33%→试听→刷新恢复→关闭"
    record("音效开关、音量、试听及持久化",4,sound)
    matrix=[]
    for width,height,label in [(1366,768,"laptop"),(1920,1080,"desktop"),(820,1180,"tablet"),(390,844,"phone")]:
        p.set_viewport_size(dict(width=width,height=height))
        for dark in [False,True]:
            p.evaluate("(mode)=>localStorage.setItem('iw-theme',mode)", "dark" if dark else "light")
            for name,path in [("today","/"),("discover","/latest"),("reader","/article/"+cardid),("research","/research"),("library","/notes"),("settings","/settings")]:
                go(path)
                overflow=p.evaluate("Math.max(document.body.scrollWidth,document.documentElement.scrollWidth)-innerWidth")
                matrix.append(dict(width=width,height=height,dark=dark,route=path,overflow=overflow))
                if (name=="today" and dark==(label in ["phone","desktop"])) or (name=="reader" and label=="phone" and dark) or (name=="discover" and label=="tablet" and not dark):shot(f"{label}-{name}-{'dark' if dark else 'light'}")
    def validate_layout():
        assert all(row["overflow"] == 0 for row in matrix)
        return matrix
    record("响应式与双主题",0,validate_layout)
    p.emulate_media(reduced_motion="reduce")
    go("/latest")
    record("减少动态效果",0,lambda:p.locator(".folio-card").first.evaluate("(e)=>({reduce:matchMedia('(prefers-reduced-motion: reduce)').matches,duration:getComputedStyle(e).animationDuration,transition:getComputedStyle(e).transitionDuration})"))
    record("浏览器运行时异常",0,lambda:errors)
    browser.close()
    if any(not row["passed"] for row in rows) or errors:
        raise SystemExit(1)
