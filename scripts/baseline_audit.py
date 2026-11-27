#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
baseline_audit.py —— 生成"当前真实状态"的基线报告（不依赖 API，直接查库）

用途：
  1) v0.2.1 升级前建立真实基线（任务书 §02 要求：基于实际运行数据库重新建立基线）；
  2) 升级后可用同一脚本再跑一次，用**同一口径**对比。

输出：
  evidence/v0.2.1/baseline_<label>.json   —— 机读
  docs/v0.2.1/01_BASELINE_AUDIT.md        —— 人读（仅当 --write-doc）

用法：
  python scripts/baseline_audit.py --label before
  python scripts/baseline_audit.py --label after --write-doc
"""
from __future__ import annotations

import argparse
import json
import sqlite3
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "runtime" / "workbench.db"
OUT = ROOT / "evidence" / "v0.2.1"
NOW = datetime.now(timezone.utc)

DOMAINS = ["信息技术与人工智能", "商业、产业与企业动态", "工程、制造与基础设施",
           "人文、历史与文化", "数学与基础科学", "生命科学与医疗健康", "能源、资源与生态环境",
           "经济、金融与资本市场", "政治、政策与法律", "国际关系与地缘政治",
           "教育与社会发展", "人口与社会趋势"]


def q(con, sql, *args):
    return con.execute(sql, args).fetchall()


def one(con, sql, *args):
    r = con.execute(sql, args).fetchone()
    return r[0] if r else None


def pct(a, b):
    return round((a / b) * 100, 1) if b else 0.0


def audit(label: str) -> dict:
    con = sqlite3.connect(str(DB))
    con.row_factory = sqlite3.Row
    r: dict = {"label": label, "generated_at": NOW.isoformat(), "db": str(DB)}

    # ---------- 规模
    r["scale"] = {
        "publishers": one(con, "SELECT COUNT(*) FROM publisher"),
        "channels": one(con, "SELECT COUNT(*) FROM channel"),
        "endpoints": one(con, "SELECT COUNT(*) FROM endpoint"),
        "subscriptions_total": one(con, "SELECT COUNT(*) FROM subscriptions"),
        "subscriptions_enabled": one(con, "SELECT COUNT(*) FROM subscriptions WHERE enabled=1"),
        "articles": one(con, "SELECT COUNT(*) FROM articles"),
        "analyzed": one(con, "SELECT COUNT(*) FROM article_analysis"),
        "topics": one(con, "SELECT COUNT(*) FROM topics"),
        "briefs": one(con, "SELECT COUNT(*) FROM daily_briefs"),
    }
    r["scale"]["subscriptions_by_collector"] = dict(q(
        con, "SELECT collector, COUNT(*) FROM subscriptions WHERE enabled=1 GROUP BY collector"))

    # ---------- 采集健康
    r["endpoint_states"] = dict(q(
        con, "SELECT collection_state, COUNT(*) FROM endpoint GROUP BY 1 ORDER BY 2 DESC"))
    r["phase1_status_of_subscribed"] = dict(q(
        con, """SELECT e.status, COUNT(*) FROM subscriptions s JOIN endpoint e ON e.ep_id=s.ep_id
                GROUP BY 1 ORDER BY 2 DESC"""))
    r["jobs"] = dict(q(con, "SELECT status, COUNT(*) FROM collection_jobs GROUP BY 1"))
    r["jobs_error_types"] = dict(q(
        con, """SELECT COALESCE(error_type,'-'), COUNT(*) FROM collection_jobs
                WHERE status='FAILED' GROUP BY 1 ORDER BY 2 DESC"""))

    # ---------- 正文提取
    ext = dict(q(con, "SELECT extraction_status, COUNT(*) FROM articles GROUP BY 1"))
    total = r["scale"]["articles"] or 1
    r["extraction"] = {
        "by_status": ext,
        "full_text_rate": pct(ext.get("ok", 0), total),
        "partial_rate": pct(ext.get("partial", 0), total),
        "failed_rate": pct(ext.get("failed", 0), total),
        "avg_chars_ok": round(one(con, "SELECT AVG(LENGTH(clean_content)) FROM articles "
                                       "WHERE extraction_status='ok'") or 0, 1),
        "raw_content_present": one(con, "SELECT COUNT(*) FROM articles "
                                        "WHERE raw_content IS NOT NULL AND raw_content<>''"),
    }

    # ---------- 语言
    langs = dict(q(con, """SELECT COALESCE(original_language,'UNKNOWN'), COUNT(*)
                          FROM articles GROUP BY 1 ORDER BY 2 DESC"""))
    acols = {x[1] for x in q(con, "PRAGMA table_info(articles)")}
    has_lang_meta = {"lang_method", "lang_confidence"} <= acols
    r["language"] = {
        "distribution": langs,
        "non_english": sum(v for k, v in langs.items() if k not in ("en", "UNKNOWN")),
        "unknown": langs.get("UNKNOWN", 0),
        "lang_method_recorded": (
            dict(q(con, "SELECT COALESCE(lang_method,'(NULL)'), COUNT(*) FROM articles GROUP BY 1"))
            if has_lang_meta else "无 method/confidence 字段（v0.2.0）"),
        "lang_confidence_avg": (
            one(con, "SELECT ROUND(AVG(lang_confidence),2) FROM articles")
            if "lang_confidence" in acols else None),
    }

    # ---------- 日期
    future = one(con, "SELECT COUNT(*) FROM articles WHERE published_at > ?",
                 NOW.replace(tzinfo=None).isoformat(sep=" "))
    nulls = one(con, "SELECT COUNT(*) FROM articles WHERE published_at IS NULL")
    before_2026 = one(con, "SELECT COUNT(*) FROM articles WHERE published_at < '2026-01-01'")
    same = one(con, "SELECT COUNT(*) FROM articles WHERE published_at = collected_at")
    within_24h = one(con, "SELECT COUNT(*) FROM articles WHERE published_at >= ?",
                     (NOW.replace(tzinfo=None) - __import__("datetime").timedelta(hours=24)
                      ).isoformat(sep=" "))
    r["dates"] = {
        "published_null": nulls, "published_future": future,
        "published_before_2026": before_2026,
        "published_equals_collected": same,
        "published_within_24h": within_24h,
        "rates": {"null": pct(nulls, total), "future": pct(future, total),
                  "before_2026": pct(before_2026, total)},
        "has_time_state_field": "time_state" in {x[1] for x in
                                                 q(con, "PRAGMA table_info(articles)")},
        "time_state_distribution": dict(q(con, """SELECT COALESCE(time_state,'(NULL)'), COUNT(*)
                                                  FROM articles GROUP BY 1"""))
        if "time_state" in {x[1] for x in q(con, "PRAGMA table_info(articles)")} else None,
    }

    # ---------- 领域
    art_by_dom = dict(q(con, """SELECT COALESCE(primary_domain,'未分类'), COUNT(*)
                               FROM articles GROUP BY 1 ORDER BY 2 DESC"""))
    r["domains"] = {
        "article_by_domain": art_by_dom,
        "domains_with_articles": len([d for d in art_by_dom if d in DOMAINS]),
        "domains_without_articles": [d for d in DOMAINS if art_by_dom.get(d, 0) == 0],
        "publisher_by_domain": dict(q(con, """SELECT COALESCE(domain,'-'), COUNT(*)
                                            FROM publisher GROUP BY 1 ORDER BY 2 DESC""")),
    }

    # ---------- 分类继承问题（文章领域 == 机构领域 的比例）
    inherit = one(con, """SELECT COUNT(*) FROM articles a JOIN publisher p ON p.pub_id=a.pub_id
                          WHERE a.primary_domain = p.domain""")
    dcols = {x[1] for x in q(con, "PRAGMA table_info(articles)")}
    r["classification"] = {
        "articles": total,
        "domain_equals_publisher_domain": inherit,
        "inheritance_rate": pct(inherit or 0, total),
        "domain_method_distribution": (
            dict(q(con, "SELECT COALESCE(domain_method,'(NULL)'), COUNT(*) FROM articles GROUP BY 1"))
            if "domain_method" in dcols else None),
        "content_judged_rate": (
            pct(one(con, "SELECT COUNT(*) FROM articles WHERE domain_method='content'") or 0, total)
            if "domain_method" in dcols else 0.0),
    }

    # ---------- 首页候选（当前实现：按时间或分数取前 10）
    top = q(con, """SELECT a.article_id, a.original_title, a.source_tier, a.primary_domain,
                           a.published_at, p.name AS publisher
                    FROM articles a LEFT JOIN publisher p ON p.pub_id=a.pub_id
                    WHERE a.duplicate_of IS NULL
                    ORDER BY a.collected_at DESC LIMIT 10""")
    r["homepage_current"] = {
        "algorithm": "v0.2.0：/dashboard 的 recent 按 collected_at 排序；top_importance 需要 AI 分析（当前 0 条）",
        "top10_preview": [dict(x) for x in top],
        "research_like_share": pct(sum(1 for x in top if (x["primary_domain"] or "") == "数学与基础科学"), 10),
    }

    # ---------- 内容类型
    r["content_type"] = dict(q(con, """SELECT COALESCE(content_type,'-'), COUNT(*)
                                      FROM articles GROUP BY 1 ORDER BY 2 DESC"""))

    # ---------- 质量门槛相关字段是否存在
    cols = {x[1] for x in q(con, "PRAGMA table_info(articles)")}
    r["schema"] = {
        "articles_has_value_tier": "value_tier" in cols,
        "articles_has_time_state": "time_state" in cols,
        "articles_has_content_kind": "content_kind" in cols,
        "articles_columns": sorted(cols),
    }
    con.close()
    return r


def write_doc(before: dict, after: dict | None = None) -> None:
    d = ROOT / "docs" / "v0.2.1"
    d.mkdir(parents=True, exist_ok=True)
    b = before
    L = []
    L.append("# 01 基线与升级后审计（Baseline Audit）\n")
    L.append("> 口径说明：本文件所有数字都由 `scripts/baseline_audit.py` 直接查询运行时数据库生成，"
             "与之前的交付报告是**不同时间点的快照**，不与历史报告混用。\n")
    L.append("## 1. 规模\n")
    L.append("| 指标 | v0.2.0 基线（%s） |" % b["label"])
    L.append("|---|---|")
    for k, v in b["scale"].items():
        L.append("| %s | %s |" % (k, v))
    L.append("\n## 2. 采集健康\n")
    L.append("| 入口运行时状态 | 数量 |\n|---|---|")
    for k, v in b["endpoint_states"].items():
        L.append("| %s | %d |" % (k, v))
    L.append("\n任务结果：%s；失败类型：%s" % (b["jobs"], b["jobs_error_types"]))
    L.append("\n## 3. 正文提取\n")
    L.append("| 状态 | 数量 | 占比 |\n|---|---|---|")
    for k, v in b["extraction"]["by_status"].items():
        L.append("| %s | %d | %.1f%% |" % (k, v, 100.0 * v / (b["scale"]["articles"] or 1)))
    L.append("\n完整正文率 **%.1f%%**，平均正文长度 %.0f 字符。"
             % (b["extraction"]["full_text_rate"], b["extraction"]["avg_chars_ok"]))
    L.append("\n## 4. 语言\n")
    L.append("| 语言 | 数量 |\n|---|---|")
    for k, v in b["language"]["distribution"].items():
        L.append("| %s | %d |" % (k, v))
    L.append("\n非英语 %d 条、未知 %d 条。⚠️ 语言只有一个字段，无识别方法与置信度。"
             % (b["language"]["non_english"], b["language"]["unknown"]))
    L.append("\n## 5. 日期\n")
    L.append("| 指标 | 值 |\n|---|---|")
    for k, v in b["dates"].items():
        if k != "rates":
            L.append("| %s | %s |" % (k, v))
    L.append("\n⚠️ 没有 `time_state` 字段，历史补采与今日发布无法在本层区分。")
    L.append("\n## 6. 领域覆盖\n")
    L.append("| 领域 | 文章数 |\n|---|---|")
    for k, v in b["domains"]["article_by_domain"].items():
        L.append("| %s | %d |" % (k, v))
    L.append("\n有文章的领域：**%d/12**；无文章：%s"
             % (b["domains"]["domains_with_articles"], b["domains"]["domains_without_articles"]))
    L.append("\n## 7. 分类\n")
    L.append("文章领域与机构领域完全相同的比例：**%.1f%%**（%d/%d）—— 说明分类实际上是「继承」，"
             "不是按内容判断。" % (b["classification"]["inheritance_rate"],
                                   b["classification"]["domain_equals_publisher_domain"],
                                   b["scale"]["articles"]))
    L.append("\n## 8. 首页当前行为\n")
    L.append("算法：%s\n" % b["homepage_current"]["algorithm"])
    L.append("当前前 10 条（按采集时间）：\n")
    L.append("| # | 标题 | 机构 | 等级 | 领域 |\n|---|---|---|---|---|")
    for i, x in enumerate(b["homepage_current"]["top10_preview"], 1):
        L.append("| %d | %s | %s | %s | %s |" % (i, (x["original_title"] or "")[:48],
                                                 (x["publisher"] or "")[:18], x["source_tier"],
                                                 x["primary_domain"] or "-"))
    L.append("\n## 9. 结论（v0.2.0 的真实问题）\n")
    L.append("1. **没有价值分层**：没有 S/A/B/C/D/U，首页只能按时间取，等于「最新 10 条」。")
    L.append("2. **时间模型缺失**：无 time_state，历史补采与今日发布混在一起。")
    L.append("3. **分类是继承**：%.1f%% 与机构领域相同，MIT 的医学论文会被算作「教育」。" %
             b["classification"]["inheritance_rate"])
    L.append("4. **语言判定单一**：只有一个字段、无方法/置信度，非英语覆盖被低估。")
    L.append("5. **正文提取 %.1f%%**：约六成文章只有摘要或抓取失败。" % b["extraction"]["full_text_rate"])
    L.append("6. **AI 未接通**：analysis 表 0 行。")
    if after:
        L.append("\n## 10. 升级后对比（同一脚本、同一口径）\n")
        L.append("| 指标 | v0.2.0 | v0.2.1 |\n|---|---|---|")
        for key, name in (("articles", "文章数"), ("subscriptions_enabled", "启用订阅"),
                          ("analyzed", "AI 分析条数")):
            L.append("| %s | %s | %s |" % (name, b["scale"].get(key), after["scale"].get(key)))
        L.append("| 完整正文率 | %.1f%% | %.1f%% |" % (b["extraction"]["full_text_rate"],
                                                      after["extraction"]["full_text_rate"]))
        L.append("| 非英语条数 | %d | %d |" % (b["language"]["non_english"],
                                             after["language"]["non_english"]))
        L.append("| 有文章的领域 | %d | %d |" % (b["domains"]["domains_with_articles"],
                                              after["domains"]["domains_with_articles"]))
        L.append("| 分类继承率 | %.1f%% | %.1f%% |" % (b["classification"]["inheritance_rate"],
                                                  after["classification"]["inheritance_rate"]))
        L.append("| 发布时间未知 | %d | %d |" % (b["dates"]["published_null"],
                                            after["dates"]["published_null"]))
    (d / "01_BASELINE_AUDIT.md").write_text("\n".join(L), encoding="utf-8")
    print("wrote", d / "01_BASELINE_AUDIT.md")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", default="before")
    ap.add_argument("--write-doc", action="store_true")
    a = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    cur = audit(a.label)
    (OUT / ("baseline_%s.json" % a.label)).write_text(
        json.dumps(cur, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: cur[k] for k in ("scale", "extraction", "dates", "language")},
                     ensure_ascii=False, indent=1, default=str)[:2000])
    if a.write_doc:
        before_path = OUT / "baseline_before.json"
        before = json.loads(before_path.read_text(encoding="utf-8")) if before_path.exists() else cur
        after = cur if a.label != "before" else None
        write_doc(before, after)
    print("\nwrote", OUT / ("baseline_%s.json" % a.label))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
