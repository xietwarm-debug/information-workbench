"""
research/report.py —— 用户主动研究报告（任务书 §27）

13 个固定板块，全部来自真实数据；每条重要事实附原始链接；
严格区分：原始事实 / 来源自身陈述 / AI 推断 / 尚无证据的可能性。
支持导出 Markdown 到 Obsidian，**重复导出不覆盖用户手写笔记**（复用事件导出的受控区机制）。
"""
from __future__ import annotations

from ..material_migration import archive_document

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from ..analysis import prompts
from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json,
                               redact)
from ..db import raw_connect, session_scope
from ..research_models import ResearchReport
from . import dossier_helpers as dh
from . import gaps as gaps_mod

AUTO_BEGIN = "<!-- IW:AUTO:BEGIN -->"
AUTO_END = "<!-- IW:AUTO:END -->"
NOTE_MARK = "## 我的笔记"


def _rows(sql: str, params=()) -> list[dict]:
    con = raw_connect()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def build(task_id: str, *, model: str | None = None) -> dict:
    con = raw_connect()
    try:
        t = con.execute("SELECT * FROM search_tasks WHERE task_id = ?",
                        (task_id,)).fetchone()
    finally:
        con.close()
    if t is None:
        return {"ok": False, "error": "TASK_NOT_FOUND"}
    t = dict(t)
    event_id = t.get("target_event_id")
    d = dh.build(event_id) if event_id else None
    queries = _rows("SELECT query, language, provider, results_count, valid_results, status,"
                    " executed_at FROM search_queries WHERE task_id = ? ORDER BY id",
                    (task_id,))
    results = _rows("""SELECT title, url, domain, quality_score, decision, is_primary,
                              reject_reason FROM search_results WHERE task_id = ?
                       ORDER BY quality_score DESC LIMIT 40""", (task_id,))
    discoveries = _rows("""SELECT d.article_id,
                                  COALESCE(d.final_evidence_class, d.evidence_class, d.discovery_type) AS discovery_type,
                                  d.is_independent, d.quote_verified, d.snippet,
                                  a.original_title, a.original_url, a.published_at,
                                  a.source_identity
                           FROM evidence_discoveries d JOIN articles a
                             ON a.article_id = d.article_id
                           WHERE d.task_id = ?
                             AND COALESCE(d.quote_verified, 0) = 1 AND d.verification_status = 'CURRENT'
                             AND COALESCE(d.final_evidence_class, d.evidence_class, '') IN (
                                 'NEW_FACT_EVIDENCE','INDEPENDENT_CORROBORATION',
                                 'CONTRADICTING_EVIDENCE','CORRECTION','CORRECTION_EVIDENCE'
                             )""",
                        (task_id,))
    gaps = _rows("""SELECT gap_id, gap_type, description, status, resolution_note
                    FROM research_gaps WHERE event_id = ?
                    ORDER BY priority""", (event_id,)) if event_id else []
    facts = [f for f in ((d or {}).get("facts") or [])]
    other = [c for c in ((d or {}).get("other_claims") or [])]
    disputes = (d or {}).get("disputes") or []
    open_q = [g for g in gaps if g["status"] in ("OPEN", "SEARCHING", "PARTIALLY_RESOLVED")]

    asked = t.get("question") or ((d or {}).get("title_zh") or "")
    try:
        r = chat_json("research_report", prompts.SYSTEM_RESEARCH_REPORT,
                      prompts.RESEARCH_REPORT_USER.format(
                          question=asked[:300], event_title=(d or {}).get("title_zh") or "-",
                          gaps="、".join(sorted({g["gap_type"] for g in gaps[:8]})) or "（无）",
                          queries="\n".join("- [%s] %s → %s 条" %
                                            (q.get("language") or "-", q["query"],
                                             q.get("results_count") or 0)
                                            for q in queries[:10]) or "（未执行）",
                          materials="\n".join("- %s｜%s" % (x["domain"] or "-",
                                                           (x["title"] or "")[:80])
                                              for x in results[:8]) or "（无）",
                          facts="\n".join("- %s" % f["text"] for f in facts[:6]) or "（无）",
                          new_evidence="\n".join("- #%s %s" % (e["article_id"],
                                                              (e["original_title"] or "")[:70])
                                                 for e in discoveries[:6]) or "（无）",
                          open_questions="\n".join("- %s" % g["description"]
                                                   for g in open_q[:6]) or "（无）"),
                      model=model, max_tokens=1400, stage=9)
        ai = r.get("data") or {}
        credits = float(r.get("credits") or 0.0)
        ai_status = "AI"
    except (AiNotConfigured, AiBudgetExceeded) as e:
        ai, credits, ai_status = {}, 0.0, "AI_UNAVAILABLE"
        ai["note"] = redact(str(e))[:160]
    except (AiCallError, Exception) as e:  # noqa: BLE001
        ai, credits, ai_status = {}, 0.0, "AI_FAILED"
        ai["note"] = redact(str(e))[:160]

    sections = {
        "1_question": asked,
        "2_background": {
            "event_id": event_id,
            "event_title": (d or {}).get("title_zh"),
            "summary": (d or {}).get("summary"),
            "occurred_at": (d or {}).get("occurred_at"),
            "occurred_precision": (d or {}).get("occurred_precision"),
            "existing_articles": len((d or {}).get("articles") or []),
            "deduped_materials": (d or {}).get("deduped_material_count"),
            "primary_materials": (d or {}).get("primary_material_count"),
            "analysis_materials": (d or {}).get("analysis_material_count"),
            "unknown_role_materials": (d or {}).get("unknown_role_material_count"),
            "independent_organizations": (d or {}).get("independent_organization_count"),
            "independent_sources": (d or {}).get("independent_source_count"),
            "verified_evidence": (d or {}).get("verified_evidence_count"),
        },
        "3_scope": {"mode": t.get("mode"), "task_type": t.get("task_type"),
                    "budget_limit": t.get("budget_limit"),
                    "max_iterations": t.get("max_iterations"),
                    "queries_used": t.get("queries_used"),
                    "pages_fetched": t.get("pages_fetched")},
        "4_queries": queries,
        "5_sources": [{"title": x["title"], "url": x["url"], "domain": x["domain"],
                       "score": x["quality_score"], "decision": x["decision"]}
                      for x in results],
        "6_confirmed_facts": [{"text": f["text"], "status": f["status"],
                               "evidence": f["support_article_ids"]} for f in facts],
        "7_independent_evidence": [{"article_id": e["article_id"],
                                    "title": e["original_title"], "url": e["original_url"],
                                    "type": e["discovery_type"],
                                    "independent": bool(e["is_independent"])}
                                   for e in discoveries if e["is_independent"]],
        "8_viewpoints": [{"text": c["text"], "claimant": c.get("claimant"),
                          "status": c["status"]} for c in other],
        "9_disputes": disputes,
        "10_unresolved": [{"gap_id": g["gap_id"], "type": g["gap_type"],
                           "description": g["description"]} for g in open_q],
        "11_next_steps": ai.get("next_steps") or [],
        "12_limits": ai.get("coverage_limits") or [
            "本报告只覆盖本次实际执行的 %d 条查询与 %d 条可获取材料" %
            (len(queries), len([x for x in results if x["decision"] == "ACCEPT"]))],
        "13_cost": {"credits_task": t.get("actual_cost"),
                    "credits_report": credits,
                    "queries": len(queries), "pages": t.get("pages_fetched"),
                    "new_articles": t.get("new_articles"),
                    "new_evidence": t.get("new_evidence")},
        "ai_summary": ai.get("summary"),
        "ai_status": ai_status,
    }
    review_status = "NEEDS_REVIEW" if t.get("review_status") == "NEEDS_REVIEW" else "AUTO"
    review_note = t.get("review_note") if review_status == "NEEDS_REVIEW" else None
    md = render_markdown(t, sections)
    rid = "RR" + hashlib.sha1(task_id.encode("utf-8")).hexdigest()[:18]
    with session_scope() as s:
        row = s.execute(__import__("sqlalchemy").select(ResearchReport).where(
            ResearchReport.report_id == rid)).scalars().first()
        if row is None:
            row = ResearchReport(report_id=rid, task_id=task_id, event_id=event_id,
                                 title=("研究报告：" + (asked or "")[:100]),
                                 question=asked, sections=sections, markdown=md,
                                 credits=credits,
                                 taxonomy_version="v0.6.4",
                                 review_status=review_status,
                                 review_note=review_note,
                                 created_at=datetime.now(timezone.utc))
            s.add(row)
        else:
            archive_document(s, row)
            row.sections = sections
            row.markdown = md
            row.credits = credits
            row.taxonomy_version = "v0.6.4"
            row.review_status = review_status
            row.review_note = review_note
            row.created_at = datetime.now(timezone.utc)
    return {"ok": True, "report_id": rid, "task_id": task_id, "ai_status": ai_status,
            "taxonomy_version": "v0.6.4", "review_status": review_status, "review_note": review_note,
            "credits": credits, "markdown": md, "sections": sections}


def render_markdown(t: dict, sec: dict) -> str:
    L = ["---", 'report: "%s"' % (sec["1_question"] or "")[:120],
         "task_id: %s" % t.get("task_id"), "generated_at: %s" %
         datetime.now(timezone.utc).isoformat(), "---", "", AUTO_BEGIN, "",
         "# 研究报告：%s" % (sec["1_question"] or "（未命名）"), ""]
    if sec.get("ai_summary"):
        L += ["> %s" % sec["ai_summary"].replace("\n", " "), ""]
    L += ["## 1 研究问题", sec["1_question"] or "—", ""]
    b = sec["2_background"]
    L += ["## 2 已知背景", "- 事件：%s（`%s`）" % (b.get("event_title") or "-",
                                                 b.get("event_id") or "-"),
          "- 概述：%s" % (b.get("summary") or "—"),
          "- 发生时间：%s（精度 %s）" % (b.get("occurred_at") or "未知",
                                       b.get("occurred_precision") or "UNKNOWN"),
          "- 收录 %s 篇，去重材料 %s，独立发布机构 %s" % (b.get("existing_articles"), b.get("deduped_materials"), b.get("independent_organizations")),
          "- 一手材料 %s，专业分析及报道 %s，角色待核验 %s，已核验具体事实证据 %s" % (
              b.get("primary_materials"), b.get("analysis_materials"), b.get("unknown_role_materials"), b.get("verified_evidence")), ""]
    s = sec["3_scope"]
    L += ["## 3 搜索范围", "- 模式：%s｜类型：%s｜预算：%s credits｜最多 %s 轮" %
          (s.get("mode"), s.get("task_type"), s.get("budget_limit"), s.get("max_iterations")),
          "- 实际：%s 条查询 / %s 个页面" % (s.get("queries_used"), s.get("pages_fetched")), ""]
    L += ["## 4 实际查询记录"]
    for q in sec["4_queries"]:
        L.append("- [%s] `%s` → %s 条（有效 %s）" % (q.get("language") or "-",
                                                    q["query"], q.get("results_count"),
                                                    q.get("valid_results")))
    if not sec["4_queries"]:
        L.append("- （未执行查询）")
    L += ["", "## 5 检索到的材料（按质量分排序）"]
    for x in sec["5_sources"][:15]:
        L.append("- %s｜%s｜%s｜分 %s｜%s" % (x.get("title") or "-", x.get("domain") or "-",
                                            x.get("url") or "-", x.get("score"),
                                            x.get("decision")))
    if not sec["5_sources"]:
        L.append("- （没有获得搜索结果）")
    L += ["", "## 6 已确认事实（每条可回溯原文）"]
    for f in sec["6_confirmed_facts"]:
        L.append("- %s（%s）证据：#%s" % (f["text"], f["status"],
                                          " #".join(str(i) for i in f["evidence"] or [])))
    if not sec["6_confirmed_facts"]:
        L.append("- （本次没有新增可确认事实）")
    L += ["", "## 7 独立证据"]
    for e in sec["7_independent_evidence"]:
        L.append("- #%s %s｜%s｜独立=%s" % (e["article_id"], (e.get("title") or "")[:70],
                                           e.get("url") or "-", e.get("independent")))
    if not sec["7_independent_evidence"]:
        L.append("- （本次未获得独立证据）")
    L += ["", "## 8 不同来源观点"]
    for v in sec["8_viewpoints"][:10]:
        L.append("- %s（%s｜%s）" % (v["text"], v.get("claimant") or "-", v["status"]))
    if not sec["8_viewpoints"]:
        L.append("- （无来源陈述）")
    L += ["", "## 9 争议与矛盾"]
    for x in sec["9_disputes"][:10]:
        L.append("- %s（%s）" % (x.get("text"), x.get("status_label")))
    if not sec["9_disputes"]:
        L.append("- （未发现明确争议）")
    L += ["", "## 10 尚未解决的问题"]
    for q in sec["10_unresolved"][:10]:
        L.append("- [%s] %s" % (q["type"], q["description"]))
    if not sec["10_unresolved"]:
        L.append("- （无）")
    L += ["", "## 11 后续观察建议"]
    for x in sec["11_next_steps"][:8]:
        L.append("- %s" % x)
    if not sec["11_next_steps"]:
        L.append("- （无）")
    L += ["", "## 12 信息覆盖限制"]
    for x in sec["12_limits"][:8]:
        L.append("- %s" % x)
    c = sec["13_cost"]
    L += ["", "## 13 实际研究成本", "- 任务花费：%s credits｜报告生成：%s credits" %
          (c.get("credits_task"), c.get("credits_report")),
          "- 查询 %s 条｜抓取 %s 页｜新增文章 %s｜新增证据 %s" %
          (c.get("queries"), c.get("pages"), c.get("new_articles"),
           c.get("new_evidence")),
          "", "> 说明：搜索摘要只作线索；事实区只放有原文支撑的内容；"
          "AI 推断与尚无证据的可能性已分别标注。", "", AUTO_END, "", NOTE_MARK, ""]
    return "\n".join(L)


def export(report_id: str, out_dir: Path) -> dict:
    con = raw_connect()
    try:
        r = con.execute("SELECT task_id, markdown, review_note, review_status FROM research_reports WHERE "
                        "report_id = ?", (report_id,)).fetchone()
    finally:
        con.close()
    if not r:
        return {"ok": False, "error": "NOT_FOUND"}
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / ("%s-%s.md" % (report_id, (r[0] or "")[:20]))
    body = r[1] or ""
    note = r[2] or ("历史报告待复核" if r[3] == "NEEDS_REVIEW" else None)
    if note:
        body = body.replace(AUTO_BEGIN, AUTO_BEGIN + "\n\n> " + note, 1) if AUTO_BEGIN in body else "> " + note + "\n\n" + body
    if path.exists():
        old = path.read_text(encoding="utf-8", errors="replace")
        if AUTO_BEGIN in old and AUTO_END in old:
            post = old.split(AUTO_END, 1)[1]
            generated = body.partition(AUTO_END)[0] + AUTO_END
            path.write_text(generated + post, encoding="utf-8")
        elif NOTE_MARK in old:
            user = old.split(NOTE_MARK, 1)[1]
            path.write_text(body.partition(NOTE_MARK)[0] + NOTE_MARK + user, encoding="utf-8")
        else:
            path.write_text(body + "\n" + old, encoding="utf-8")
    else:
        path.write_text(body + "\n（此处可自由撰写，重复导出不会覆盖。）\n",
                        encoding="utf-8")
    return {"ok": True, "report_id": report_id, "path": str(path),
            "chars": len(body)}
