"""Additional UI acceptance on an online backup; reuse only the localhost browser fixture."""
import importlib.util
import json
import sys
from pathlib import Path
from urllib.parse import urlencode

ROOT=Path.cwd()
E=ROOT/"docs/audit/v0.6.4-targeted/evidence"
spec=importlib.util.spec_from_file_location("fixture",ROOT/".audit-runtime/regression/docs/v0.6.4/scripts/browser_acceptance.py")
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)
fixture.OUT=E/"browser-counterexamples"

def inspect(page,db,checks):
    for aid in (425,426,136,2699):
        title = db.execute("select original_title from articles where article_id=?",(aid,)).fetchone()[0]
        query = {"q":title,"material_view":"readable"}
        page.goto(fixture.BASE+"/latest?"+urlencode({"q":title}))
        page.wait_for_load_state("networkidle")
        rows=page.request.get(fixture.BASE+"/api/v1/articles?"+urlencode(query)).json()
        article=page.request.get(fixture.BASE+f"/api/v1/articles/{aid}").json()
        in_list=any(r["article_id"]==aid for r in rows["items"])
        visible=page.get_by_test_id("material-visible-count").inner_text()
        page.goto(fixture.BASE+f"/article/{aid}")
        page.wait_for_load_state("networkidle")
        full=page.get_by_text("完整原文",exact=True).count()>0
        if aid==425:
            page.screenshot(path=fixture.OUT/"425-detail.png")
        checks.append(dict(id=aid,title=title,role=article["material_role"],grade=article["content_grade"],
                           readable_api=in_list,filtered_ui_total=visible,api_total=rows["total"],
                           full_label_in_detail=full,current_body_length=len(article.get("clean_content") or ""),
                           body_excerpt=(article.get("clean_content") or "")[:250]))
fixture.run=inspect
fixture.main()
