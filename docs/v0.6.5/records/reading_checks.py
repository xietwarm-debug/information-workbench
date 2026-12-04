"""Run from the checkout against the isolated review instance on port 5173."""
import json
from pathlib import Path
from playwright.sync_api import expect, sync_playwright

out = Path(__file__).parent
base = "http://127.0.0.1:5173"
data = {}
with sync_playwright() as pw:
    page = pw.chromium.launch().new_page(viewport={"width":1366,"height":768})
    health = page.request.get(base+"/api/v1/health").json()
    if ".audit-runtime" not in health["db"]["path"] or health["ai"]["enabled"] or health["scheduler"]["running"]:
        raise ValueError("Expected isolated review database with AI and scheduler disabled")
    page.goto(base+"/latest")
    row = page.get_by_test_id("article-row").nth(15)
    row.scroll_into_view_if_needed()
    scroll = page.locator(".folio-page")
    offset = scroll.evaluate("e=>e.scrollTop")
    assert offset > 0
    aid = row.get_attribute("data-article-id")
    def read_flag():
        return page.request.get(base+"/api/v1/articles/"+aid).json()["read"]
    original = read_flag()
    row.get_by_role("button").click()
    page.get_by_role("button",name="下一篇 →").click()
    page.get_by_role("button",name="关闭").click()
    assert scroll.evaluate("e=>e.scrollTop")==offset and read_flag()==original
    data["preview"] = {"article":aid,"before_after_offset":offset,"read_before_after":original}
    page.goto(base+"/article/2759")
    body = page.locator(".read-body").first
    body.wait_for()
    body.evaluate("""e => {const t=e.firstChild; const r=document.createRange(); r.setStart(t,0);r.setEnd(t,8); const s=getSelection();s.removeAllRanges();s.addRange(r)}""")
    page.get_by_role("button",name="划线",exact=True).click()
    page.reload()
    expect(page.locator("u.reader-underline").first).to_be_visible()
    data["highlight"] = page.locator("u.reader-underline").first.inner_text()
    page.get_by_role("button",name="阅读设置").click()
    page.get_by_role("searchbox",name="正文搜索").fill("model")
    assert page.locator(".read-body mark").count()>0
    data["reader_search"] = page.locator(".read-body mark").count()
    page.goto(base+"/settings")
    page.evaluate("""() => {window.tones=0;const create=AudioContext.prototype.createOscillator; AudioContext.prototype.createOscillator=function(){window.tones++;return create.call(this)}}""")
    page.get_by_label("开启音效").check()
    page.get_by_role("button",name="试听").click()
    page.wait_for_function("window.tones >= 2")
    data["oscillators"] = page.evaluate("window.tones")
    page.get_by_label("开启音效").uncheck()
    page.goto(base+"/collect")
    page.get_by_role("button",name="采集已获准来源").click()
    result=page.get_by_role("status").filter(has_text="本轮").or_(page.get_by_role("status").filter(has_text="当前没有")).or_(page.get_by_role("status").filter(has_text="采集失败"))
    result.first.wait_for(timeout=300000)
    data["manual_collection"] = result.first.inner_text()
    page.screenshot(path=str(out.parent/"screenshots"/"collection-result.png"))
    (out/"reading-checks.json").write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf8")
