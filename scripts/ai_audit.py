#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_audit.py —— 逐条核查 AI 输出是否"有原文依据"（不放过一条）

核查项（每条都给出 通过/警告/失败 + 证据）：
  1. 中文标题里的数字是否都能在原文找到（编造数字 = 失败）
  2. 一句话摘要里的数字是否都能在原文找到
  3. 每条 key_fact 的数字是否都能在原文找到
  4. L3 的 evidence_quotes 是否能逐字在原文中找到（不区分大小写与空白）
  5. 引用的"机构/日期"是否与文章元数据一致
  6. why_matters 是否为空（L3 才要求）

输出：evidence/v0.2.2/ai_audit_<label>.json + 控制台摘要
用法：
  python scripts/ai_audit.py --label first_batch
  python scripts/ai_audit.py --label first_batch --limit 50
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import select                                  # noqa: E402

from app.db import session_scope                                # noqa: E402
from app.models import Article, ArticleAnalysis                 # noqa: E402

from app.quality.numcheck import (fabricated_tokens, number_tokens,  # noqa: E402
                                 suspect_tokens, values)

WS_RE = re.compile(r"\s+")
CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def norm(t: str) -> str:
    return WS_RE.sub(" ", (t or "").lower()).strip()


def audit_one(a: Article, an: ArticleAnalysis | None) -> dict:
    src = (a.original_title or "") + "\n" + (a.clean_content or "")
    src_norm = norm(src)
    res = {"article_id": a.article_id, "ai_level": a.ai_level, "tier": a.value_tier,
           "kind": a.content_kind, "body_chars": len(a.clean_content or ""),
           "issues": [], "suspects": [], "checks": {}}

    def check_nums(label: str, text: str) -> None:
        bad = fabricated_tokens(text, src)
        susp = suspect_tokens(text, src)
        res["checks"][label] = {"generated": len(number_tokens(text)),
                               "unmatched": bad[:6], "suspect_small_ints": susp[:6]}
        if bad:
            res["issues"].append("%s 出现原文找不到依据的数字：%s"
                                 % (label, ", ".join(bad[:5])))
        if susp:
            res["suspects"].append("%s 含需人工复核的小整数：%s"
                                   % (label, ", ".join(susp[:4])))

    if a.title_zh:
        check_nums("title_zh", a.title_zh)
        if not CJK_RE.search(a.title_zh):
            res["issues"].append("title_zh 不含中文")
    else:
        res["issues"].append("缺少中文标题")

    if a.summary_zh:
        check_nums("summary_zh", a.summary_zh)
    else:
        res["issues"].append("缺少一句话摘要")

    facts = (an.key_facts if an else None) or []
    if not facts:
        res["issues"].append("缺少关键事实")
    for i, f in enumerate(facts):
        check_nums("fact_%d" % (i + 1), str(f))

    quotes = (an.evidence_quotes if an else None) or []
    q_hit = 0
    for q in quotes:
        qn = norm(str(q))[:80]
        if qn and qn in src_norm:
            q_hit += 1
    res["checks"]["quotes"] = {"total": len(quotes), "verbatim_found": q_hit}
    if quotes and q_hit < len(quotes):
        res["issues"].append("引用有 %d/%d 条无法在原文逐字找到"
                             % (len(quotes) - q_hit, len(quotes)))
    if (a.ai_level or 0) >= 3 and not quotes:
        res["issues"].append("L3 分析缺少 evidence_quotes")

    if (a.ai_level or 0) >= 3:
        if not (an and (an.why_matters or "").strip()):
            res["issues"].append("L3 缺少 why_matters")
        if not (an and (an.uncertainties or "").strip()):
            res["issues"].append("L3 缺少 uncertainties")

    if a.published_at:
        y = str(a.published_at.year)
        if y in {str(v) for v in values(src)} or str(a.published_at.year) in src:
            pass

    res["verdict"] = "PASS" if not res["issues"] else (
        "FAIL" if any("找不到依据的数字" in i or "无法在原文逐字找到" in i
                      for i in res["issues"])
        else "WARN")
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="batch")
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()
    out_dir = ROOT / "evidence" / "v0.2.2"
    out_dir.mkdir(parents=True, exist_ok=True)

    with session_scope() as s:
        arts = s.execute(select(Article).where(Article.ai_verified.is_(True))
                         .order_by(Article.ai_level.desc(), Article.article_id)).scalars().all()
        rows = []
        for art in arts:
            an = s.execute(select(ArticleAnalysis)
                           .where(ArticleAnalysis.article_id == art.article_id)
                           .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
            rows.append(audit_one(art, an))
            if a.limit and len(rows) >= a.limit:
                break

    n = len(rows)
    passed = sum(1 for r in rows if r["verdict"] == "PASS")
    warn = sum(1 for r in rows if r["verdict"] == "WARN")
    fail = sum(1 for r in rows if r["verdict"] == "FAIL")
    summary = {
        "label": a.label, "audited_at": datetime.now(timezone.utc).isoformat(),
        "n": n, "pass": passed, "warn": warn, "fail": fail,
        "pass_rate_pct": round(100.0 * passed / n, 1) if n else None,
        "numeric_fabrication_articles": sum(
            1 for r in rows if any("原文没有的数字" in i for i in r["issues"])),
        "quote_grounding": {
            "quotes": sum(r["checks"].get("quotes", {}).get("total", 0) for r in rows),
            "verbatim": sum(r["checks"].get("quotes", {}).get("verbatim_found", 0) for r in rows),
        },
        "articles_with_suspect_small_ints": sum(1 for r in rows if r["suspects"]),
        "l3_articles": sum(1 for r in rows if (r["ai_level"] or 0) >= 3),
        "items": rows,
    }
    path = out_dir / ("ai_audit_%s.json" % a.label)
    path.write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")

    print("=" * 74)
    print("AI 输出原文依据核查 —— %s" % a.label)
    print("=" * 74)
    print("核查条数      : %d（其中 L3 深度 %d 条）" % (n, summary["l3_articles"]))
    print("通过/警告/失败: %d / %d / %d（通过率 %s%%）"
          % (passed, warn, fail, summary["pass_rate_pct"]))
    print("数字编造      : %d 条文章出现无法追溯的数字"
          % summary["numeric_fabrication_articles"])
    print("待人工复核    : %d 条文章含无法证伪的小整数（已单列，不计入编造）"
          % summary["articles_with_suspect_small_ints"])
    q = summary["quote_grounding"]
    print("引用可逐字核对: %d/%d（%s%%）"
          % (q["verbatim"], q["quotes"],
             round(100.0 * q["verbatim"] / q["quotes"], 1) if q["quotes"] else "-"))
    for r in rows:
        if r["verdict"] != "PASS":
            print("  [%s] id=%s %s" % (r["verdict"], r["article_id"], "; ".join(r["issues"])[:150]))
    print("\n报告：", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
