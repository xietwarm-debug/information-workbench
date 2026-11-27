#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
source_optimization.py —— 现有信源组合优化（v0.2.1 §10）

不新增调研，只用 Phase 1 已有的 2 983 个入口：
  1. 统计每个已订阅入口的真实产出（文章数、S/A 命中、正文率、重复率）
  2. 对"量大低值"的学术数据库加约束（关键词 / 条数上限 / 频率）
  3. 对 0 产出或长期失败的入口降级（停用但保留记录）
  4. 为缺内容的领域（人文、人口、商业、工程等）从已验证入口里补 3–6 个，**先实测再订阅**
  5. 输出优化报告 evidence/v0.2.1/source_optimization.json

用法：
  python scripts/source_optimization.py --report          # 只出报告
  python scripts/source_optimization.py --apply-tune      # 应用"约束/降级"
  python scripts/source_optimization.py --apply-add --add-limit 30   # 实测并补充入口
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.config import settings                          # noqa: E402
from app.db import raw_connect, session_scope             # noqa: E402
from app.models import Endpoint, Subscription              # noqa: E402
from app.services import collector_runner                 # noqa: E402

DOMAINS = ["信息技术与人工智能", "商业、产业与企业动态", "工程、制造与基础设施",
           "人文、历史与文化", "数学与基础科学", "生命科学与医疗健康", "能源、资源与生态环境",
           "经济、金融与资本市场", "政治、政策与法律", "国际关系与地缘政治",
           "教育与社会发展", "人口与社会趋势"]

# 学术数据库默认约束（防止"更新数量"占据信息流）
API_CONSTRAINTS = {
    "arxiv": {"days": 3, "max_items": 15,
              "categories": ["cs.AI", "cs.LG", "cs.CL", "econ.GN", "q-fin.GN"]},
    "datacite": {"days": 7, "max_items": 10, "query": 'types.resourceTypeGeneral:"Dataset"'},
    "zenodo": {"days": 7, "max_items": 10, "query": "type:(dataset OR publication)"},
    "biorxiv": {"days": 2, "max_items": 12},
    "hal": {"days": 7, "max_items": 10},
    "clinicaltrials": {"days": 14, "max_items": 10},
}


def per_subscription_stats(days: int = 14) -> list[dict]:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(sep=" ")
    con = raw_connect()
    try:
        rows = con.execute("""
            SELECT s.id AS sub_id, s.ep_id, s.collector, s.adapter, s.enabled, s.frequency_minutes,
                   e.url, e.domain, e.pub_name, e.collection_state,
                   COUNT(a.article_id) AS articles,
                   SUM(CASE WHEN a.value_tier IN ('S','A') THEN 1 ELSE 0 END) AS high_value,
                   SUM(CASE WHEN a.extraction_status='ok' THEN 1 ELSE 0 END) AS full_text,
                   SUM(CASE WHEN a.duplicate_of IS NOT NULL THEN 1 ELSE 0 END) AS dups,
                   SUM(CASE WHEN a.original_language NOT IN ('en','UNKNOWN') THEN 1 ELSE 0 END)
                       AS non_en
            FROM subscriptions s
            JOIN endpoint e ON e.ep_id = s.ep_id
            LEFT JOIN articles a ON a.ep_id = s.ep_id AND a.collected_at >= ?
            GROUP BY s.id
            ORDER BY articles DESC
        """, (since,)).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            n = d["articles"] or 0
            d["high_value_rate"] = round(100.0 * (d["high_value"] or 0) / n, 1) if n else 0.0
            d["full_text_rate"] = round(100.0 * (d["full_text"] or 0) / n, 1) if n else 0.0
            d["dup_rate"] = round(100.0 * (d["dups"] or 0) / n, 1) if n else 0.0
            out.append(d)
        return out
    finally:
        con.close()


def domain_coverage(days: int = 14) -> dict:
    since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(sep=" ")
    con = raw_connect()
    try:
        rows = con.execute("""SELECT COALESCE(primary_domain,'未分类'), COUNT(*),
                                     SUM(CASE WHEN value_tier IN ('S','A') THEN 1 ELSE 0 END)
                              FROM articles WHERE collected_at >= ? GROUP BY 1""",
                           (since,)).fetchall()
        have = {r[0]: {"articles": r[1], "high_value": r[2] or 0} for r in rows}
        subs = con.execute("""SELECT COALESCE(e.domain,'-'), COUNT(*) FROM subscriptions s
                              JOIN endpoint e ON e.ep_id=s.ep_id WHERE s.enabled=1
                              GROUP BY 1""").fetchall()
        return {"articles_by_domain": have,
                "subscriptions_by_endpoint_domain": dict(subs),
                "domains_without_articles": [d for d in DOMAINS if not have.get(d, {}).get("articles")],
                "domains_without_subscription": [d for d in DOMAINS if not dict(subs).get(d)]}
    finally:
        con.close()


def tune(apply: bool = False) -> dict:
    """给学术 API 加约束 + 停用零产出/长期失败入口"""
    stats = per_subscription_stats()
    changes = {"constraints": [], "disabled": [], "kept": 0}
    with session_scope() as s:
        for st in stats:
            sub = s.get(Subscription, st["sub_id"])
            if sub is None or not sub.enabled:
                continue
            adapter = (sub.adapter or "").split(":")[-1]
            # 1) 学术数据库约束
            if sub.collector == "api" and adapter in API_CONSTRAINTS:
                cfg = dict(sub.config or {})
                merged = {**API_CONSTRAINTS[adapter], **{k: v for k, v in cfg.items()
                                                         if k not in API_CONSTRAINTS[adapter]}}
                if cfg != merged:
                    changes["constraints"].append({"sub_id": sub.id, "adapter": adapter,
                                                   "before": cfg, "after": merged})
                    if apply:
                        sub.config = merged
                    continue
            # 2) 零产出 + 有失败记录 → 降级（保留记录，不删）
            if (st["articles"] or 0) == 0 and st["collection_state"] in (
                    "NETWORK_ERROR", "PARSE_ERROR", "ADAPTER_NEEDED", "RESTRICTED"):
                changes["disabled"].append({"sub_id": sub.id, "ep_id": st["ep_id"],
                                            "state": st["collection_state"],
                                            "url": (st["url"] or "")[:90]})
                if apply:
                    sub.enabled = False
                    sub.note = ((sub.note or "") + " | v0.2.1: 零产出且状态 %s，已降级"
                                % st["collection_state"])[-500:]
                continue
            changes["kept"] += 1
        if apply:
            s.commit()
    return changes


def find_gap_candidates(per_domain: int = 5, limit: int = 40) -> list[dict]:
    """从 Phase 1 已验证入口里，为缺内容的领域挑候选（未订阅、rss/api、VERIFIED_ACTIVE）"""
    cov = domain_coverage()
    targets = list(dict.fromkeys(
        (cov.get("domains_without_articles") or [])
        + (cov.get("domains_without_subscription") or [])
        + [d for d in DOMAINS if cov["articles_by_domain"].get(d, {}).get("articles", 0) < 25]))
    con = raw_connect()
    try:
        out = []
        for dom in targets:
            rows = con.execute("""
                SELECT e.ep_id, e.url, e.kind, e.status, e.domain, e.pub_name,
                       c.channel_name, c.score, c.tier
                FROM endpoint e JOIN channel c ON c.ch_id = e.ch_id
                LEFT JOIN subscriptions s ON s.ep_id = e.ep_id
                WHERE s.ep_id IS NULL AND e.domain = ?
                  AND e.status IN ('VERIFIED_ACTIVE','VERIFIED_LOW_FREQUENCY')
                  AND e.kind IN ('rss','api')
                ORDER BY c.score DESC LIMIT ?
            """, (dom, per_domain)).fetchall()
            for r in rows:
                out.append({**dict(r), "target_domain": dom})
        return out[:limit]
    finally:
        con.close()


def verify_and_add(limit: int = 30, apply: bool = False) -> dict:
    """先真实采集验证（每个入口一次），成功的才订阅"""
    cands = find_gap_candidates(per_domain=6, limit=limit)
    verified, failed = [], []
    for c in cands:
        with session_scope() as s:
            # 临时订阅以复用采集器逻辑
            ep = s.get(Endpoint, c["ep_id"])
            if ep is None:
                continue
            existing = s.query(Subscription).filter_by(ep_id=ep.ep_id).first()
            if existing:
                continue
            # 验证阶段必须 enabled=True，否则 run_one 会直接跳过
            sub = Subscription(ep_id=ep.ep_id, ch_id=ep.ch_id, pub_id=ep.pub_id, enabled=True,
                               frequency_minutes=720, priority=6, collector=ep.kind,
                               note="v0.2.1 补领域：%s（验证中）" % c["target_domain"])
            s.add(sub)
            s.commit()
            sid = sub.id
        res = collector_runner.run_one(c["ep_id"], trigger="verify", max_items=5)
        with session_scope() as s:
            sub = s.get(Subscription, sid)
            ep = s.get(Endpoint, c["ep_id"])
            ok = bool(res.get("ok")) and (res.get("fetched") or 0) > 0
            if not ok:
                # 验证失败：删除临时订阅，保留信源记录
                s.delete(sub)
                s.flush()
            if ok:
                verified.append({**c, "fetched": res.get("fetched"),
                                 "new": res.get("new"), "sub_id": sid})
                if apply:
                    sub.enabled = True
                    sub.note = "v0.2.1 补领域 %s（实测 %s 条）" % (c["target_domain"],
                                                                res.get("fetched"))
                    ep.collection_state = "OK"
            else:
                failed.append({**c, "error": res.get("error_type") or res.get("error")})
                if apply:
                    s.delete(sub)
                else:
                    s.delete(sub)
    return {"verified": verified, "failed": failed,
            "verified_count": len(verified), "failed_count": len(failed)}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--apply-tune", action="store_true")
    ap.add_argument("--apply-add", action="store_true")
    ap.add_argument("--add-limit", type=int, default=30)
    a = ap.parse_args()
    OUT = ROOT / "evidence" / "v0.2.1"
    OUT.mkdir(parents=True, exist_ok=True)
    report: dict = {"generated_at": datetime.now(timezone.utc).isoformat()}
    if a.report or not (a.apply_tune or a.apply_add):
        report["subscriptions"] = per_subscription_stats()
        report["coverage"] = domain_coverage()
        report["top_noise"] = [s for s in report["subscriptions"] if (s["articles"] or 0) >= 20][:10]
        report["zero_yield"] = [s for s in report["subscriptions"] if (s["articles"] or 0) == 0]
        print("订阅数:", len(report["subscriptions"]))
        print("缺内容领域:", report["coverage"]["domains_without_articles"])
        print("缺口候选（前 10）:")
        for c in find_gap_candidates(per_domain=3, limit=10):
            print("   %-13s %-6s %-20s %s" % (c["ep_id"], c["kind"], c["target_domain"], c["url"][:60]))
    if a.apply_tune:
        report["tune"] = tune(apply=True)
        print("约束调整:", len(report["tune"]["constraints"]),
              "降级:", len(report["tune"]["disabled"]),
              "保留:", report["tune"]["kept"])
    if a.apply_add:
        report["add"] = verify_and_add(limit=a.add_limit, apply=True)
        print("实测通过:", report["add"]["verified_count"],
              "失败:", report["add"]["failed_count"])
    (OUT / "source_optimization.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8")
    print("报告：", OUT / "source_optimization.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
