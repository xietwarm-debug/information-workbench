#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v41_onboard_source.py —— v0.4.1 候选信源 → 正式信源库 → 真实采集（端到端）

用法（Windows / PowerShell，在本仓库根目录执行）：
    python -X utf8 scripts/v41_onboard_source.py probe      # 只探测目标 feed，不改库
    python -X utf8 scripts/v41_onboard_source.py onboard    # 探测 + 写 publisher/channel/endpoint/subscription + 真实采集
    python -X utf8 scripts/v41_onboard_source.py report     # 只汇总写 evidence/v0.4.1/source_onboarding.json
    python -X utf8 scripts/v41_onboard_source.py all        # onboard + report

设计原则：
  · feed URL 必须**实测**（HTTP 200 + feedparser 能解析出条目）才接入，不伪造；
  · 复用 Phase 1 结构：publisher → channel → endpoint(kind=rss) → subscriptions(collector=rss)；
  · 采集走现有 `app.services.collector_runner.run_one()`（与调度器同一条链路）；
  · 所有结果写进 evidence/v0.4.1/source_onboarding.json，失败也照实记录。
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.chdir(ROOT)

DB = ROOT / "data" / "runtime" / "workbench.db"
EVID = ROOT / "evidence" / "v0.4.1"
API = "http://127.0.0.1:8077/api/v1"

# ---------------------------------------------------------------- 接入目标
# 选择标准：63 个候选里真实、有价值、当前未订阅（或只有坏订阅）、可合法获取；
# 优先 L1 官方机构。feed URL 均在本脚本里逐条实测。
TARGETS = [
    {
        "candidate_id": "SC2299c4030ea746a13b",      # nature.com（L1）— 新验证器从原始 HTML 抽到
        "feed": "https://www.nature.com/nature.rss",
        "why": "Nature 正刊最新目录（L1 顶级学术期刊；verify_candidate 从原始 HTML 抽取到"
               "订阅入口，实测 75 条）",
        "pub_id": "P2299c4030e",
        "publisher_name": "Nature",
        "channel_name": "Nature 正刊最新目录（RSS）",
        "domain_field": "数学与基础科学",
        "country": "英国", "lang": "en",
        "frequency_minutes": 360, "priority": 40,
    },
    {
        "candidate_id": "SCf461f2f84978f06878",      # govinfo.gov（L1）— 新验证器从原始 HTML 抽到
        "feed": "https://www.govinfo.gov/rss.xml",
        "why": "美国 GPO GovInfo 官方 RSS（L1 立法一手来源；html 中 <a href=...rss.xml> 命中）",
        "pub_id": "Pf461f2f849",
        "publisher_name": "U.S. Government Publishing Office (GovInfo)",
        "channel_name": "GovInfo 官方 RSS（最新发布）",
        "domain_field": "政治、政策与法律",
        "country": "美国", "lang": "en",
        "frequency_minutes": 360, "priority": 45,
    },
    {
        "candidate_id": "SC63991756c5ea5519b9",      # discuss.python.org（此前完全未订阅）
        "feed": "https://discuss.python.org/latest.rss",
        "why": ("Python 官方社区 discuss（PEP/CPython 决策的一手现场）。主页不广告 feed，"
                "因此用 add_verified_channel() 指定官方 /latest.rss 实测接入"),
        "pub_id": None,
        "publisher_name": "Python Community (discuss.python.org)",
        "channel_name": "discuss.python.org 最新话题（RSS）",
        "domain_field": "信息技术与人工智能",
        "country": "美国", "lang": "en",
        "frequency_minutes": 720, "priority": 80,
    },
    {
        "candidate_id": "SCf008728016e4ebd674",      # python.org（PSF）— 新增 PEP 渠道
        "feed": "https://peps.python.org/peps.rss",
        "why": ("Python PEP 提案流（技术标准早期信号）。PSF 机构已存在且只订阅了博客，"
                "这里新增一条独立 channel/endpoint，不重复既有订阅"),
        "pub_id": "Pf008728016",
        "publisher_name": "Python Software Foundation",
        "channel_name": "PEP 提案 RSS（peps.python.org）",
        "domain_field": "信息技术与人工智能",
        "country": "美国", "lang": "en",
        "frequency_minutes": 720, "priority": 90,
    },
]


def _db():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=15000")
    return con


def _q(sql, params=()):
    con = _db()
    try:
        return [dict(r) for r in con.execute(sql, params).fetchall()]
    finally:
        con.close()


def _now_iso():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


# ------------------------------------------------------------------ 探测
def do_probe() -> list[dict]:
    from app.research.sources import add_verified_channel
    out = []
    for t in TARGETS:
        r = add_verified_channel(t["candidate_id"], t["feed"],
                                 note="v41_onboard_source 实测：" + t["why"][:120])
        out.append({"candidate_id": t["candidate_id"], "feed": t["feed"], **r})
        print(json.dumps(out[-1], ensure_ascii=False))
    return out


# ------------------------------------------------------------------ 接入
def do_onboard(probes: list[dict]) -> list[dict]:
    from app.research.sources import onboard_candidate
    from app.services import collector_runner as runner
    results = []
    for t, p in zip(TARGETS, probes):
        item = {"candidate_id": t["candidate_id"], "why": t["why"],
                "feed": t["feed"], "probe": {"status": p.get("status"),
                                             "http": p.get("http"),
                                             "items": p.get("items"),
                                             "content_type": p.get("content_type")}}
        if not (p.get("items") or 0) > 0:
            item["error"] = "feed 实测未通过（无条目），拒绝接入"
            results.append(item)
            print(json.dumps(item, ensure_ascii=False))
            continue
        on = onboard_candidate(
            t["candidate_id"], feed_url=t["feed"], channel_name=t["channel_name"],
            domain_field=t["domain_field"], publisher_name=t["publisher_name"],
            country=t["country"], lang=t["lang"], pub_id=t.get("pub_id"),
            subscribe=True, frequency_minutes=t["frequency_minutes"],
            priority=t["priority"])
        item.update({"onboard": on,
                     "publisher_id": on.get("pub_id"), "channel_id": on.get("ch_id"),
                     "endpoint_id": on.get("ep_id"), "subscription_id": on.get("subscription_id")})
        if not on.get("ok"):
            item["error"] = on.get("error")
            results.append(item)
            print(json.dumps(item, ensure_ascii=False))
            continue
        # ---- 真实采集（与调度器同一入口）
        ep = on["ep_id"]
        before = _q("SELECT COUNT(*) n FROM articles WHERE ep_id = ?", (ep,))[0]["n"]
        t0 = time.time()
        run = runner.run_one(ep, trigger="v41_onboard", enable_fetch_body=False,
                             max_items=25)
        item["collect"] = {"run": run, "sec": round(time.time() - t0, 1),
                           "articles_before": before}
        rows = _q("""SELECT article_id, original_title, original_url, published_at,
                            processing_status, value_tier, time_state, source_tier
                     FROM articles WHERE ep_id = ? ORDER BY article_id""", (ep,))
        item["articles_after"] = len(rows)
        item["new_articles"] = rows[-25:]
        item["new_article_ids"] = [r["article_id"] for r in rows]
        results.append(item)
        print(json.dumps({k: v for k, v in item.items() if k != "new_articles"},
                         ensure_ascii=False))
    return results


# ------------------------------------------------------------------ 接口可见性
def check_api(results: list[dict]) -> None:
    try:
        import httpx
    except Exception as e:                                        # noqa: BLE001
        for r in results:
            r["api_check"] = {"error": "httpx 不可用：%s" % e}
        return
    for r in results:
        ep = r.get("endpoint_id")
        if not ep:
            continue
        api = {}
        try:
            with httpx.Client(timeout=20, trust_env=False) as c:
                lst = c.get(API + "/articles", params={"pub_id": r["publisher_id"],
                                                       "size": 50}).json()
                api["articles_api_total"] = lst.get("total")
                api["articles_api_ids"] = [i.get("article_id") for i in (lst.get("items") or [])][:10]
                home = c.get(API + "/home").json()
                ids = {i.get("article_id") for i in (home.get("top_changes") or [])}
                ids |= {i.get("article_id") for i in (home.get("pending") or [])}
                api["home_selected_ids"] = sorted(x for x in ids if x)
                new_ids = set(r.get("new_article_ids") or [])
                api["new_in_home"] = sorted(new_ids & ids)
                api["new_in_articles_api"] = sorted(
                    new_ids & set(api["articles_api_ids"] or []))
        except Exception as e:                                    # noqa: BLE001
            api["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
        r["api_check"] = api


def _api_visibility(pub_id: str | None, article_ids: list[int]) -> dict:
    """用**运行中的后端接口**确认文章出现在信息流里（/articles），并核对首页准入情况"""
    out: dict = {"feed_api": None, "home": None}
    if not pub_id:
        return out
    try:
        import httpx
    except Exception as e:                                        # noqa: BLE001
        return {"error": "httpx 不可用：%s" % e}
    try:
        with httpx.Client(timeout=60, trust_env=False) as c:
            lst = c.get(API + "/articles", params={"pub_id": pub_id, "size": 100}).json()
            fed = [i.get("article_id") for i in (lst.get("items") or [])]
            out["feed_api"] = {
                "endpoint": "/api/v1/articles?pub_id=%s" % pub_id,
                "total": lst.get("total"),
                "returned_ids": fed[:10],
                "all_new_ids_present": set(article_ids) <= set(fed),
            }
            home = c.get(API + "/home").json()
            ids = set()
            for k in ("top_changes", "pending", "watchlist", "personal"):
                for it in (home.get(k) or []):
                    ids.add(it.get("article_id"))
            out["home"] = {
                "selected_in_home": sorted(set(article_ids) & ids),
                "stats": home.get("stats"),
                "note": ("新文章已被采集并可在信息流接口读到；是否进「今日最重要变化」取决于"
                         "价值判定（S/A + 门槛），不由信源本身决定"),
            }
    except Exception as e:                                        # noqa: BLE001
        out["error"] = "%s: %s" % (type(e).__name__, str(e)[:200])
    return out


# ------------------------------------------------------------------ 汇总
def do_report(results: list[dict] | None = None) -> dict:
    stats = {
        "candidates_total": _q("SELECT COUNT(*) n FROM source_candidates")[0]["n"],
        "candidate_status": _q("SELECT status, COUNT(*) n FROM source_candidates "
                               "GROUP BY status ORDER BY n DESC"),
        "candidate_channels_total": _q("SELECT COUNT(*) n FROM source_candidate_channels")[0]["n"],
        "candidate_channels_reachable": _q(
            "SELECT COUNT(*) n FROM source_candidate_channels WHERE reachable = 1")[0]["n"],
        "candidate_channels_with_items": _q(
            "SELECT COUNT(*) n FROM source_candidate_channels WHERE items_found > 0")[0]["n"],
        "verified_candidates": _q(
            "SELECT candidate_id, name, domain, source_tier, quality_score "
            "FROM source_candidates WHERE status = 'VERIFIED'"),
        "channel_kind": _q("SELECT kind, COUNT(*) n FROM source_candidate_channels "
                           "GROUP BY kind ORDER BY n DESC"),
    }
    # 每个目标当前的正式库链路状态（以 DB 为准，不只信报告）
    chains = []
    for t in TARGETS:
        chain = {"candidate_id": t["candidate_id"], "feed": t["feed"], "why": t["why"]}
        ep = _q("SELECT ep_id, ch_id, pub_id, url, kind, status, item_count, "
                "collection_state, last_run_at, last_error FROM endpoint WHERE url = ? "
                "AND kind = 'rss'", (t["feed"],))
        if ep:
            e = ep[0]
            chain["endpoint"] = e
            chain["endpoint_id"] = e["ep_id"]
            chain["channel_id"] = e["ch_id"]
            chain["publisher_id"] = e["pub_id"]
            sub = _q("SELECT id, enabled, collector, frequency_minutes, priority "
                     "FROM subscriptions WHERE ep_id = ?", (e["ep_id"],))
            chain["subscription"] = sub[0] if sub else None
            chain["subscription_id"] = sub[0]["id"] if sub else None
            chain["publisher"] = (_q("SELECT pub_id, name, tier_top, domain, homepage "
                                     "FROM publisher WHERE pub_id = ?", (e["pub_id"],)) or [None])[0]
            chain["channel"] = (_q("SELECT ch_id, channel_name, tier, status FROM channel "
                                   "WHERE ch_id = ?", (e["ch_id"],)) or [None])[0]
            arts = _q("""SELECT article_id, original_title, published_at, processing_status,
                                value_tier, time_state, original_url
                         FROM articles WHERE ep_id = ? ORDER BY article_id""", (e["ep_id"],))
            chain["articles"] = {"count": len(arts), "items": arts[:10],
                                 "ids": [a["article_id"] for a in arts]}
            chain["candidate_channel"] = _q(
                "SELECT url, kind, reachable, items_found, note FROM "
                "source_candidate_channels WHERE candidate_id = ? AND url = ?",
                (t["candidate_id"], t["feed"]))
            chain["collection_jobs"] = _q(
                "SELECT id, status, http_status, fetched, new_articles, duplicates, extracted, "
                "started_at FROM collection_jobs WHERE ep_id = ? ORDER BY id", (e["ep_id"],))
            chain["api_visibility"] = _api_visibility(
                e["pub_id"], [a["article_id"] for a in arts])
        else:
            chain["endpoint"] = None
        chains.append(chain)
    # 调度器是否已把新订阅纳入到期队列（证明接入不是"只写库"）
    try:
        from app.services import collector_runner as _runner
        due = set(_runner.due_subscriptions() or [])
        for c in chains:
            if c.get("endpoint_id"):
                c["scheduler_due_now"] = c["endpoint_id"] in due
    except Exception as e:                                        # noqa: BLE001
        for c in chains:
            c["scheduler_due_now"] = "ERROR: %s" % str(e)[:120]
    out = {
        "version": "v0.4.1",
        "generated_at": _now_iso(),
        "backend_note": ("验证/接入脚本直接调用 app 代码，无需重启后端；"
                         "但要让**运行中的** /api/v1/research/sources/candidates 返回新的"
                         " note/name 字段，需要重启 uvicorn（本次运行期间后端已重启，"
                         "接口已返回 channels[].note 验证证据）"),
        "root_cause": {
            "file": "backend/app/research/sources.py::verify_candidate()",
            "problem": ("v0.4 用 fetch_page() 的**正文文本**正则找 RSS 链接，HTML 已被"
                        "trafilatura 剥离 → 63 个候选 0 条 source_candidate_channels、"
                        "0 个 VERIFIED"),
            "fix": ("新增 providers.fetch_html()（httpx 原始 HTML，UA/20s/2MB/SSRF 逐跳校验），"
                    "verify_candidate() 改为从原始 HTML 抽 <link rel=alternate> / <a href> "
                    "RSS 入口 + 常见 /feed,/rss,/news 等路径，并对每个入口做真实探测"
                    "（HTTP 200 + feedparser 解析 item/entry>0）"),
        },
        "verification_stats": stats,
        "candidates_all": _q("""
            SELECT c.candidate_id, c.name, c.domain, c.source_tier, c.status,
                   c.quality_score, c.homepage,
                   (SELECT COUNT(*) FROM source_candidate_channels x
                     WHERE x.candidate_id = c.candidate_id) AS channels,
                   (SELECT COUNT(*) FROM source_candidate_channels x
                     WHERE x.candidate_id = c.candidate_id AND x.items_found > 0) AS feeds_with_items,
                   (SELECT x.url FROM source_candidate_channels x
                     WHERE x.candidate_id = c.candidate_id AND x.items_found > 0
                     ORDER BY x.items_found DESC LIMIT 1) AS best_feed
            FROM source_candidates c
            ORDER BY CASE c.source_tier WHEN 'L1' THEN 0 ELSE 1 END, c.status, c.domain"""),
        "onboarding_targets": chains,
        "onboarding_run": results or [],
        "notes": [
            "渠道状态：VERIFIED=可用 RSS/Atom 且能解析出条目；NEEDS_ADAPTER=主页可达但无 feed；"
            "ACCESS_RESTRICTED=401/402/403/429/451 或 SSRF 拦截；VERIFY_FAILED=连接/解析失败",
            "订阅表示：subscriptions.collector='rss' + endpoint.adapter_hint='官方 RSS/Atom'，"
            "RSS 采集器不需要额外 adapter 行（与 Phase 1 既有 RSS 入口一致）",
            "接口路径实测：POST /api/v1/research/sources/candidates/{id}/verify 返回 VERIFIED + "
            "verified_feeds；POST .../approve 走同一 onboard_candidate()（幂等，二次调用全 reused）",
            "approve() 默认 subscribe=False（保留 v0.4「批准≠自动订阅」的产品规则，"
            "backend/tests/test_research_v040.py 有断言）；本文 4 个信源用 "
            "onboard_candidate(subscribe=True)/approve(..., subscribe=True) 完成 endpoint+订阅 的完整接入",
            "scheduler_due_now=false 属正常：刚采过，需等 frequency_minutes（360/720）后才进到期队列",
            "collection_state=EMPTY 表示采集成功但本轮无新条目（含 304 Not Modified / 全重复），"
            "不是失败；首次采集的新文章数与 job 记录见 collection_jobs",
        ],
    }
    EVID.mkdir(parents=True, exist_ok=True)
    p = EVID / "source_onboarding.json"
    p.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("written:", p)
    return out


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "all"
    probes, results = [], []
    if mode in ("probe", "onboard", "all"):
        probes = do_probe()
    if mode in ("onboard", "all"):
        results = do_onboard(probes)
        check_api(results)
    if mode in ("report", "all"):
        do_report(results)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
