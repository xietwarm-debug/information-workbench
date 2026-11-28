#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ai_production_run.py —— 生产批次：对真实采集内容跑 L2/L3 并生成 AI 日报

做四件事（每步都记录真实 credits 与失败）：
  1. L2 基础分析：按价值优先级对真实文章生成中文标题 / 一句话摘要 / 关键事实 / 内容类型
  2. L3 深度分析：只对 S/A/B 候选生成七维评分 / 为什么重要 / 潜在影响 / 不确定性 / 原文引用
  3. 生成当日简报（AI 叙事 + 规则结构）
  4. 输出批次报告 evidence/v0.2.2/production_run_<label>.json

用法：
  python scripts/ai_production_run.py --label batch1 --l2 60 --l3 15
  python scripts/ai_production_run.py --label batch1 --brief-only
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from sqlalchemy import func, select                        # noqa: E402

from app.analysis import pipeline                            # noqa: E402
from app.analysis.client import usage_snapshot               # noqa: E402
from app.db import session_scope                              # noqa: E402
from app.models import Article, ArticleAnalysis, ArticleAnalysisStage  # noqa: E402
from app.services.settings_service import ai_runtime_config   # noqa: E402


def run_layer(level: int, limit: int) -> dict:
    started = time.time()
    picks = (pipeline.pick_l3_queue(limit) if level >= 3
             else pipeline.pick_l2_queue(limit))
    ok = fail = 0
    credits = 0.0
    errors = []
    done_ids = []
    for aid in picks:
        r = pipeline.analyze_article(aid, level=level)
        credits += r.get("credits", 0.0)
        if r.get("ok") and not (r.get("skipped") and not r.get("stages")):
            ok += 1
            done_ids.append(aid)
        elif not r.get("ok"):
            fail += 1
            msg = r.get("message") or (r.get("errors") or [""])[0]
            if msg:
                errors.append({"article_id": aid, "reason": r.get("reason"),
                               "message": msg[:200]})
            if r.get("reason") in ("AI_NOT_CONFIGURED", "AI_DISABLED", "BUDGET_OR_CONFIG"):
                break
    return {"level": level, "candidates": len(picks), "ok": ok, "fail": fail,
            "credits": round(credits, 4), "seconds": int(time.time() - started),
            "errors": errors[:10], "article_ids": done_ids}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default=datetime.now().strftime("%Y%m%d_%H%M"))
    ap.add_argument("--l2", type=int, default=40)
    ap.add_argument("--l3", type=int, default=10)
    ap.add_argument("--brief-only", action="store_true")
    ap.add_argument("--skip-brief", action="store_true")
    a = ap.parse_args()

    cfg = ai_runtime_config()
    out_dir = ROOT / "evidence" / "v0.2.2"
    out_dir.mkdir(parents=True, exist_ok=True)
    report: dict = {"label": a.label, "started_at": datetime.now(timezone.utc).isoformat(),
                    "base_url": cfg["base_url"], "models": cfg["models"],
                    "configured": cfg["configured"], "enabled": cfg["enabled"]}
    if not (cfg["configured"] and cfg["enabled"]):
        report["error"] = "AI_NOT_CONFIGURED_OR_DISABLED"
        (out_dir / ("production_run_%s.json" % a.label)).write_text(
            json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print("AI 未配置或未启用，未执行任何分析。请在本地 .env 配置 IW_AI_API_KEY 后重试。")
        return 2

    print("usage before:", json.dumps(usage_snapshot(), ensure_ascii=False))
    if not a.brief_only:
        print("\n== L2 基础分析 ==")
        report["l2"] = run_layer(2, a.l2)
        print(json.dumps({k: report["l2"][k] for k in ("candidates", "ok", "fail", "credits",
                                                       "seconds")}, ensure_ascii=False))
        print("\n== L3 深度分析 ==")
        report["l3"] = run_layer(3, a.l3)
        print(json.dumps({k: report["l3"][k] for k in ("candidates", "ok", "fail", "credits",
                                                       "seconds")}, ensure_ascii=False))

    if not a.skip_brief:
        print("\n== 生成当日简报 ==")
        from app.analysis import brief as brief_mod
        t0 = time.time()
        try:
            b = brief_mod.build_brief(ai=True)
            report["brief"] = {"brief_date": b["brief_date"], "ai_status": b["ai_status"],
                               "model": b.get("model"),
                               "narrative_chars": len(b.get("narrative_zh") or ""),
                               "top_changes": len(b["top_changes"]),
                               "seconds": int(time.time() - t0)}
            print(json.dumps(report["brief"], ensure_ascii=False))
        except Exception as e:  # noqa: BLE001
            report["brief"] = {"error": str(e)[:300]}
            print("简报生成失败：", str(e)[:200])

    with session_scope() as s:
        report["coverage"] = {
            "articles_total": s.execute(select(func.count()).select_from(Article)).scalar_one(),
            "ai_verified": s.execute(select(func.count()).select_from(Article)
                                     .where(Article.ai_verified.is_(True))).scalar_one(),
            "ai_level2": s.execute(select(func.count()).select_from(Article)
                                   .where(Article.ai_level == 2)).scalar_one(),
            "ai_level3": s.execute(select(func.count()).select_from(Article)
                                   .where(Article.ai_level == 3)).scalar_one(),
            "analysis_rows": s.execute(select(func.count())
                                       .select_from(ArticleAnalysis)).scalar_one(),
            "stages": dict(s.execute(select(ArticleAnalysisStage.stage,
                                            func.count()).group_by(ArticleAnalysisStage.stage)
                                    ).all()),
            "stage_status": {"%d:%s" % (st, stt): c for st, stt, c in
                             s.execute(select(ArticleAnalysisStage.stage,
                                              ArticleAnalysisStage.status,
                                              func.count())
                                       .group_by(ArticleAnalysisStage.stage,
                                                 ArticleAnalysisStage.status)).all()},
        }
    report["usage_after"] = usage_snapshot()
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    path = out_dir / ("production_run_%s.json" % a.label)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str),
                    encoding="utf-8")
    print("\n覆盖率:", json.dumps(report["coverage"], ensure_ascii=False))
    print("用量:", json.dumps(report["usage_after"], ensure_ascii=False))
    print("报告：", path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
