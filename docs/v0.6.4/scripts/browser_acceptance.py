"""Exercise the built SPA on a disposable online backup of a migrated SQLite snapshot."""
import argparse
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlencode, urlparse
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "docs/v0.6.4/evidence/browser"
BASE = "http://127.0.0.1:8099"
VIEWS = {"readable": "可读一手材料", "analysis": "专业分析及报道",
         "original_research": "原创研究", "unknown": "角色待核验", "all": "全部材料"}


def run(page, db, checks):
    def api(path):
        response = page.request.get(BASE + "/api/v1/" + path)
        assert response.ok, (path, response.status)
        return response.json()

    def visit(path):
        page.goto(BASE + path)
        page.wait_for_load_state("networkidle")

    def check_view(view):
        button = page.get_by_role("button", name=VIEWS[view], exact=True)
        button.click()
        page.wait_for_load_state("networkidle")
        expect(button).to_have_attribute("aria-pressed", "true")

    visit("/latest")
    for view in VIEWS:
        check_view(view)
        result = api("articles?" + urlencode({"material_view": view, "size": 40}))
        expect(page.get_by_test_id("material-visible-count")).to_have_text(str(result["total"]))
        expect(page.get_by_test_id("material-total-count")).to_have_text(str(result["material_summary"]["total"]))
        assert result["total"] > 0
        if view == "unknown":
            expect(page.get_by_text("角色待核验", exact=True).filter(visible=True).first).to_be_visible()
            assert all(item["material_role"] == "UNKNOWN" for item in result["items"])
        if result["pages"] > 1:
            with page.expect_response(lambda r: "/api/v1/articles?" in r.url and "page=2&" in r.url) as response:
                page.get_by_role("button", name="下一页", exact=True).click()
            second = response.value.json()
            assert second["total"] == result["total"]
            assert not ({a["article_id"] for a in second["items"]} & {a["article_id"] for a in result["items"]})
            expect(page.get_by_text(f'2 / {result["pages"]}', exact=True)).to_be_visible()
            page.wait_for_load_state("networkidle")
        checks.append({"view": view, "total": result["total"], "pages": result["pages"]})
        page.screenshot(path=OUT / (view + ".png"))

    cases = [(2762,"INDEPENDENT_ANALYSIS","analysis"), (2760,"INDEPENDENT_ANALYSIS","analysis"),
             (2759,"ORIGINAL_RESEARCH","original_research"), (1177,"PRIMARY_RECORD","readable"),
             (2236,"PRIMARY_RECORD","readable"), (1295,"ORIGINAL_RESEARCH","original_research"),
             (134,"PRIMARY_RECORD","readable"), (136,"UNKNOWN","unknown"), (2543,"UNKNOWN","unknown"),
             (425,"PRIMARY_STATEMENT","all"), (426,"PRIMARY_STATEMENT","all")]
    for aid, role, view in cases:
        title, url = db.execute("SELECT original_title,original_url FROM articles WHERE article_id=?", (aid,)).fetchone()
        # Search the full title. The list and detail must agree about the selected article.
        visit("/latest?" + urlencode({"q": title}))
        check_view(view)
        query = {"q": title, "material_view": view, "size": 40}
        items = api("articles?" + urlencode(query))["items"]
        assert any(a["article_id"] == aid and a["material_role"] == role for a in items), (aid, query)
        expect(page.get_by_test_id("material-visible-count")).not_to_have_text("0")
        shell = aid in (425, 426)
        if role in ("INDEPENDENT_ANALYSIS", "UNKNOWN") or shell:
            check_view("readable")
            excluded = api("articles?" + urlencode({**query,"material_view":"readable"}))
            assert aid not in [r["article_id"] for r in excluded["items"]]
            expect(page.get_by_test_id("material-visible-count")).to_have_text(str(excluded["total"]))
        visit("/article/" + str(aid))
        label = {"ORIGINAL_RESEARCH":"原创研究","PRIMARY_RECORD":"原始记录","INDEPENDENT_ANALYSIS":"专业分析",
                 "PRIMARY_STATEMENT":"主体声明", "UNKNOWN":"角色待核验"}[role]
        expect(page.get_by_text(label, exact=True).first).to_be_visible()
        expect(page.get_by_role("link", name="原文 ↗", exact=True)).to_have_attribute("href", url)
        detail = api(f"articles/{aid}")
        assert detail["material_role"] == role
        if shell:
            assert detail["content_grade"] == "METADATA"
            assert not detail["clean_content"] and detail["content_len"] == 0
            expect(page.get_by_text("完整原文", exact=True)).to_have_count(0)
            expect(page.get_by_test_id("content-missing")).to_be_visible()
            expect(page.get_by_test_id("content-body")).to_have_count(0)
            page.screenshot(path=OUT / f"{aid}-detail.png")
        checks.append({"article":aid, "material_role":role,"view":view,"link":url,
                       "grade":detail["content_grade"], "excluded_from_readable":role in ("INDEPENDENT_ANALYSIS","UNKNOWN") or shell})

    visit("/article/2759")
    note = page.get_by_test_id("note-textarea")
    saved = note.input_value() + "\n隔离浏览器复核 v0.6.4"
    note.fill(saved)
    page.get_by_test_id("note-save").click()
    expect(page.get_by_test_id("note-status")).to_contain_text("已保存")
    page.reload()
    expect(note).to_have_value(saved)
    checks.append({"note_save_and_reload": True})
    event = db.execute("SELECT event_id FROM events ORDER BY article_count DESC LIMIT 1").fetchone()[0]
    fields = {"去重材料":"deduped_material_count","独立机构":"independent_organization_count",
              "一手材料":"primary_material_count","分析及报道":"analysis_material_count",
              "角色待核验":"unknown_role_material_count","核实证据":"verified_evidence_count"}
    stored = db.execute("SELECT " + ",".join(fields.values()) + " FROM events WHERE event_id=?", (event,)).fetchone()
    visit("/events/" + event)
    data = api("events/" + event)
    for (label, key), value in zip(fields.items(), stored):
        assert data[key] == value, (event,key,data[key],value)
        cell = page.get_by_text(label, exact=True).first.locator("..")
        expect(cell.get_by_text(str(value), exact=True)).to_be_visible()
    page.screenshot(path=OUT / "event.png")
    checks.append({"event":event, "counts":dict(zip(fields.values(),stored))})
    task = db.execute("SELECT task_id FROM research_reports WHERE review_status='NEEDS_REVIEW' LIMIT 1").fetchone()[0]
    visit("/research/task/" + task)
    expect(page.get_by_text("历史报告待复核",exact=False).first).to_be_visible()
    page.get_by_text("阅读保存的报告", exact=True).first.click()
    page.screenshot(path=OUT / "report.png")
    checks.append({"legacy_report_task":task})
    visit("/settings")
    expect(page.get_by_text("部署强制关闭：是", exact=False)).to_contain_text("实际调用：关闭")
    page.screenshot(path=OUT / "ai.png")
    checks.append({"ai_deployment_veto":True})


def main():
    global OUT
    p = argparse.ArgumentParser()
    p.add_argument("--snapshot", type=Path, required=True)
    p.add_argument("--output-dir", type=Path, default=OUT)
    args = p.parse_args()
    OUT = args.output_dir.resolve()
    OUT.mkdir(parents=True,exist_ok=True)
    checks = []
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / "browser.db"
        source = sqlite3.connect(args.snapshot.resolve().as_uri() + "?mode=ro",uri=True)
        db = sqlite3.connect(target)
        source.backup(db)
        source.close()
        env = dict(os.environ, IW_DB_PATH=str(target), IW_DATA_DIR=tmp, IW_LOG_DIR=tmp,
                   IW_AI_ENABLED="false", IW_AI_API_KEY="", IW_SCHEDULER="false",
                   IW_REGISTRY_SCHEDULER="false", IW_REGISTRY_JS_RENDER="false",
                   IW_OPPORTUNITY_ENABLED="false", PYTHONUTF8="1")
        os.environ["TMP"] = os.environ["TEMP"] = tmp
        with (OUT / "server.log").open("w",encoding="utf8") as log:
            proc = subprocess.Popen([sys.executable, "-m", "uvicorn","app.main:app","--host","127.0.0.1","--port","8099"],
                                    cwd=ROOT/"backend", env=env, stdout=log,stderr=subprocess.STDOUT)
            try:
                for _ in range(100):
                    assert proc.poll() is None, "See browser/server.log"
                    try:
                        with urlopen(BASE + "/api/v1",timeout=1):
                            break
                    except OSError:
                        time.sleep(.2)
                else:
                    raise RuntimeError("Server startup timed out")
                with sync_playwright() as pw:
                    browser = pw.chromium.launch(headless=True)
                    ctx = browser.new_context(viewport={"width":1440,"height":900},service_workers="block")
                    ctx.route("**/*", lambda route: route.continue_() if urlparse(route.request.url).netloc == "127.0.0.1:8099" else route.abort())
                    page = ctx.new_page()
                    page.set_default_timeout(60000)
                    try:
                        run(page, db, checks)
                    except Exception:
                        page.screenshot(path=OUT / "failure.png")
                        raise
                    finally:
                        browser.close()
            finally:
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL)
                else:
                    proc.terminate()
                proc.wait()
                db.close()
                (OUT/"checks.json").write_text(json.dumps(checks,ensure_ascii=False,indent=2),encoding="utf8")
    print(f"{len(checks)} browser checks passed")


if __name__ == "__main__":
    main()
