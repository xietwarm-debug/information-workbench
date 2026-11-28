"""
research/loop.py —— 有界主动研究循环（任务书 §10/§14）

流程（每次只做一轮，可被调度反复调用，也可手动"跑到底"）：
  1 读事件与缺口 → 2 取最高优先级缺口 → 3 生成/复用计划 → 4 执行查询
  → 5 质量筛选 → 6 抓正文 → 7 证据判断 → 8 归入事件/缺口 → 9 决定是否继续

硬约束（全部来自配置，禁止无限循环）：
  · 单任务最大轮数（普通 3 / 深度 5）
  · 每轮最大查询数（默认 5）、最大抓取页数（默认 6）
  · 任务预算（credits）与每日搜索/抓取配额
  · 用户可随时暂停/取消
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from ..db import raw_connect, session_scope
from ..research_models import (EvidenceDiscovery, ResearchGap, SearchQuery, SearchResult,
                               SearchTask, SearchUsageLog)
from . import dossier_helpers as dh
from . import gaps as gaps_mod
from . import ingest, planner, quality

MODE_LIMITS = {
    "QUICK": {"rounds": 1, "queries": 3, "pages": 3, "budget": 1.0},
    "STANDARD": {"rounds": 3, "queries": 5, "pages": 6, "budget": 2.5},
    "DEEP": {"rounds": 5, "queries": 5, "pages": 10, "budget": 5.0},
    "TRACKING": {"rounds": 2, "queries": 4, "pages": 4, "budget": 1.5},
}


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _tid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:18]


# ---------------------------------------------------------------- 任务
def create_task(*, task_type: str = "GAP_FILL", mode: str = "STANDARD",
                event_id: str | None = None, gap_id: str | None = None,
                question: str | None = None, priority: int | None = None,
                budget: float | None = None, params: dict | None = None) -> dict:
    lim = MODE_LIMITS.get(mode, MODE_LIMITS["STANDARD"])
    prio = priority if priority is not None else {
        "MANUAL": 0, "GAP_FILL": 1, "PRIMARY_SOURCE": 2, "FOLLOWUP": 2,
        "INDEPENDENT": 1, "TOPIC": 3, "SOURCE_DISCOVERY": 5}.get(task_type, 3)
    task_id = "RT" + _tid(task_type, event_id or "", gap_id or "", question or "",
                          datetime.now(timezone.utc).isoformat())
    with session_scope() as s:
        s.add(SearchTask(task_id=task_id, task_type=task_type, mode=mode,
                         target_event_id=event_id, target_gap_id=gap_id,
                         question=(question or None), priority=int(prio),
                         status="QUEUED", budget_limit=float(budget or lim["budget"]),
                         max_iterations=int(lim["rounds"]), current_iteration=0,
                         params=params or {}, created_at=_now()))
    return {"ok": True, "task_id": task_id, "priority": prio, "mode": mode}


def ensure_gaps_for_event(event_id: str) -> int:
    g = gaps_mod.analyze_event(event_id)
    gaps_mod.upsert_gaps(event_id, g)
    return len(g)


def task_state(task_id: str) -> dict | None:
    con = raw_connect()
    try:
        r = con.execute("SELECT * FROM search_tasks WHERE task_id = ?", (task_id,)).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


def set_status(task_id: str, status: str, *, error: str | None = None,
               summary: str | None = None) -> dict:
    with session_scope() as s:
        t = s.execute(select(SearchTask).where(SearchTask.task_id == task_id)
                      ).scalars().first()
        if t is None:
            return {"ok": False, "error": "NOT_FOUND"}
        t.status = status
        if error:
            t.error = error[:4000]
        if summary:
            t.summary = summary[:4000]
        if status == "RUNNING" and not t.started_at:
            t.started_at = _now()
        if status in ("COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"):
            t.completed_at = _now()
    return {"ok": True, "task_id": task_id, "status": status}


def claim_next_task(*, max_priority: int = 5) -> dict | None:
    """取一个可执行任务（按优先级；跳过暂停/完成/超预算）"""
    con = raw_connect()
    try:
        r = con.execute("""
            SELECT * FROM search_tasks
            WHERE status = 'QUEUED' AND priority <= ?
              AND (next_run_at IS NULL OR next_run_at <= ?)
            ORDER BY priority ASC, created_at ASC LIMIT 1""",
                        (int(max_priority), _now().isoformat(sep=" "))).fetchone()
        return dict(r) if r else None
    finally:
        con.close()


# ---------------------------------------------------------------- 搜索执行
def _router():
    """惰性获取搜索路由器；不可用时返回 (None, 原因)"""
    try:
        from .providers import SearchRouter          # 由 search 子代理提供
        r = SearchRouter()
        if not getattr(r, "available_providers", None):
            return r, None
        return r, None
    except Exception as e:  # noqa: BLE001
        return None, str(e)[:200]


def _make_request(q: dict, plan: dict, task: dict):
    from .providers import SearchRequest
    lang = q.get("language") or "en"
    return SearchRequest(
        query=q["query"], language=("zh" if lang == "zh" else ("en" if lang == "en" else lang)),
        country=None, date_from=plan.get("date_from"), date_to=plan.get("date_to"),
        # 说明：priority_domains 只作为"建议优先"，**不能**变成 include 限制，
        # 否则搜索服务会退化成该域名的站内检索，返回与问题无关的页面（实测踩过）。
        include_domains=[],
        exclude_domains=list(plan.get("exclude") or [])[:3],
        content_type=None, max_results=int(q.get("max_results") or 8),
        purpose=task.get("task_type") or "GAP_FILL", task_id=task.get("task_id"))


def _log_usage(task_id: str, kind: str, *, provider: str | None = None, units: int = 1,
               cost: float = 0.0, credits: float = 0.0, ok: bool = True,
               latency: int | None = None, error: str | None = None) -> None:
    with session_scope() as s:
        s.add(SearchUsageLog(task_id=task_id, kind=kind, provider=provider, units=units,
                             cost_usd=cost, credits=credits, ok=ok, latency_ms=latency,
                             error=(error or None), created_at=_now()))


def run_round(task_id: str, *, model: str | None = None, do_fetch: bool = True,
              max_fetch: int | None = None) -> dict:
    """执行**一轮**研究（幂等：同一轮不会重复出相同查询）"""
    task = task_state(task_id)
    if not task:
        return {"ok": False, "error": "TASK_NOT_FOUND"}
    if task["status"] in ("COMPLETED", "CANCELLED", "FAILED"):
        return {"ok": False, "error": "TASK_CLOSED", "status": task["status"]}
    mode = task.get("mode") or "STANDARD"
    lim = MODE_LIMITS.get(mode, MODE_LIMITS["STANDARD"])
    rnd = (task.get("current_iteration") or 0) + 1
    if rnd > int(task.get("max_iterations") or lim["rounds"]):
        set_status(task_id, "COMPLETED", summary="达到最大轮数")
        return {"ok": True, "stopped": "MAX_ROUNDS"}
    if (task.get("actual_cost") or 0) >= (task.get("budget_limit") or lim["budget"]):
        set_status(task_id, "BUDGET_EXHAUSTED", summary="任务预算已耗尽")
        return {"ok": True, "stopped": "BUDGET"}

    event_id = task.get("target_event_id")
    report: dict = {"ok": True, "task_id": task_id, "round": rnd, "queries": [],
                    "results": 0, "accepted": 0, "fetched": 0, "imported": 0,
                    "evidence": 0, "credits": 0.0, "gaps_before": {}, "gaps_after": {}}

    # 1) 缺口
    if event_id:
        ensure_gaps_for_event(event_id)
        open_g = gaps_mod.open_gaps(event_id, limit=8)
    else:
        open_g = []
    report["gaps_before"] = {"open": len(open_g),
                             "types": [g["gap_type"] for g in open_g[:5]]}

    # 2) 计划
    if not event_id:
        set_status(task_id, "FAILED", error="本版本仅支持事件定向研究（topic 见 v0.5）")
        return {"ok": False, "error": "NO_EVENT_TARGET"}
    plan_dict = (planner.ai_plan(event_id, open_g, mode=mode, model=model)
                 if open_g else planner.rule_plan(event_id, open_g, mode=mode))
    report["credits"] += float(plan_dict.get("credits") or 0.0)
    plan_id = planner.save_plan(task_id, plan_dict)
    report["plan_id"] = plan_id
    report["plan_source"] = plan_dict.get("source")

    # 3) 查询（与历史去重）
    con = raw_connect()
    try:
        hist = [r[0] for r in con.execute(
            "SELECT query FROM search_queries WHERE task_id = ?", (task_id,)).fetchall()]
    finally:
        con.close()
    qs = planner.materialize_queries(task_id, plan_id, plan_dict, already=hist,
                                    iteration=rnd)
    if not qs:
        set_status(task_id, "COMPLETED", summary="没有新的可执行查询（已覆盖）")
        return {"ok": True, "stopped": "NO_NEW_QUERY"}

    router, err = _router()
    if router is None:
        set_status(task_id, "FAILED", error="搜索服务不可用：%s" % err)
        report["error"] = err
        return report

    # 4) 执行查询
    accepted: list[dict] = []
    summary = dh.summary_text(event_id)
    needles = quality.needles_from(summary)
    known_domains = {ingest.canonicalize(a.get("url") or "") and
                     quality.domain_of(a.get("url") or "") for a in
                     (summary.get("articles") or [])} - {""}
    for q in qs:
        try:
            req = _make_request(q, plan_dict, task)
            t0 = datetime.now(timezone.utc)
            hits = router.search(req) or []
            lat = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)
            _log_usage(task_id, "SEARCH", provider=(hits[0].provider if hits else None),
                       units=1, latency=lat, ok=bool(hits))
        except Exception as e:  # noqa: BLE001
            _log_usage(task_id, "SEARCH", ok=False, error=str(e)[:300])
            hits = []
        q_res = {"query_id": q["query_id"], "query": q["query"], "hits": len(hits),
                 "accepted": 0}
        # 查询本身是针对该事件生成的，因此查询词也是有效的相关性线索
        q_needles = quality.query_tokens(q["query"])
        for i, h in enumerate(hits):
            sc = quality.score_result(
                title=getattr(h, "title", None), url=getattr(h, "url", ""),
                snippet=getattr(h, "snippet", None), needles=needles + q_needles,
                known_domains=known_domains,
                published_at=getattr(h, "published_at", None))
            rid = "SR" + _tid(task_id, getattr(h, "url", ""), q["query_id"])[:18]
            with session_scope() as s:
                if not s.execute(select(SearchResult).where(
                        SearchResult.result_id == rid)).scalars().first():
                    s.add(SearchResult(
                        result_id=rid, query_id=q["query_id"], task_id=task_id,
                        title=(getattr(h, "title", "") or "")[:400],
                        url=getattr(h, "url", "")[:800],
                        canonical_url=ingest.canonicalize(getattr(h, "url", ""))[:800],
                        snippet=(getattr(h, "snippet", "") or "")[:2000],
                        provider=getattr(h, "provider", None),
                        rank=getattr(h, "rank", i), published_at=getattr(h, "published_at", None),
                        date_confidence=getattr(h, "date_confidence", "UNKNOWN"),
                        domain=sc["domain"], accessible="UNKNOWN",
                        relevance_score=sc["score"], quality_score=sc["score"],
                        is_primary=sc["is_primary"],
                        decision=sc["decision"],
                        reject_reason=(None if sc["decision"] == "ACCEPT"
                                       else "；".join(sc["reasons"])[:190]),
                        extra={"reasons": sc["reasons"]}, fetched_at=_now()))
            report["results"] += 1
            if sc["decision"] == "ACCEPT":
                accepted.append({"result_id": rid, "url": getattr(h, "url", ""),
                                 "title": getattr(h, "title", None),
                                 "score": sc["score"], "is_primary": sc["is_primary"]})
                q_res["accepted"] += 1
        report["queries"].append(q_res)
        with session_scope() as s:
            row = s.execute(select(SearchQuery).where(
                SearchQuery.query_id == q["query_id"])).scalars().first()
            if row is not None:
                row.status = "DONE" if hits else "EMPTY"
                row.results_count = len(hits)
                row.valid_results = q_res["accepted"]
                row.executed_at = _now()

    # 5) 抓正文（有界）
    pages = 0
    limit_pages = int(max_fetch if max_fetch is not None else lim["pages"])
    accepted.sort(key=lambda x: -x["score"])
    for acc in accepted[:limit_pages]:
        if not do_fetch:
            break
        try:
            page = router.fetch_page(acc["url"]) if hasattr(router, "fetch_page") else None
            if page is None:
                from .providers import fetch_page as _fetch
                page = _fetch(acc["url"])
        except Exception as e:  # noqa: BLE001
            _log_usage(task_id, "FETCH", ok=False, error=str(e)[:300])
            page = None
        pages += 1
        report["fetched"] += 1
        ok = bool(page and page.get("ok") and (page.get("chars") or 0) >= 200)
        _log_usage(task_id, "FETCH", units=1, ok=ok,
                   error=None if ok else ((page or {}).get("error") or "empty")[:300])
        with session_scope() as s:
            row = s.execute(select(SearchResult).where(
                SearchResult.result_id == acc["result_id"])).scalars().first()
            if row is not None:
                row.accessible = "OK" if ok else "FAILED"
        if not ok:
            continue
        # 6) 归入文章库（溯源齐全，但不强行归事件）
        r = ingest.ingest_result(
            url=page.get("final_url") or acc["url"], title=acc.get("title"),
            text=page.get("text"), publisher=quality.domain_of(acc["url"]),
            published_at=None, task_id=task_id, query_id=acc["result_id"][:32],
            provider=None, reason="主动研究：%s" % (plan_dict.get("goal") or "")[:120],
            target_event_id=event_id, gap_id=(open_g[0]["gap_id"] if open_g else None),
            method="EVENT_SEARCH")
        if r.get("ok") and not r.get("duplicate"):
            report["imported"] += 1
            with session_scope() as s:
                row = s.execute(select(SearchResult).where(
                    SearchResult.result_id == acc["result_id"])).scalars().first()
                if row is not None:
                    row.article_id = r["article_id"]
            # 7) 证据判断 + 归入事件（只有模型判为同一事件才挂）
            # 关键：单条证据判断失败**不能**中断整个事件的其它材料处理
            try:
                judged = judge_evidence(event_id, r["article_id"], page.get("text") or "",
                                        open_g, model=model)
            except Exception as e:  # noqa: BLE001
                _log_usage(task_id, "AI", ok=False, error=("judge: %s" % str(e))[:300])
                judged = {"relation": "UNCERTAIN", "credits": 0.0,
                          "reason": "判断异常：%s" % str(e)[:120]}
                report.setdefault("judge_errors", []).append(
                    {"article_id": r["article_id"], "error": str(e)[:200]})
            report["credits"] += float(judged.get("credits") or 0.0)
            if judged.get("relation") in ("SAME_EVENT",):
                ingest.link_to_event(event_id, r["article_id"],
                                     relation=("PRIMARY" if judged.get("is_primary_source")
                                               else "EVIDENCE"),
                                     confidence=float(judged.get("confidence") or 0.6),
                                     reason=(judged.get("reason") or "")[:300],
                                     contribution=judged.get("contribution") or "NEW_FACT")
                report["evidence"] += 1
                with session_scope() as s:
                    s.add(EvidenceDiscovery(
                        gap_id=(open_g[0]["gap_id"] if open_g else None),
                        task_id=task_id, article_id=r["article_id"], event_id=event_id,
                        discovery_type=("PRIMARY_SOURCE" if judged.get("is_primary_source")
                                        else "NEW_EVIDENCE"),
                        is_independent=bool(judged.get("is_independent")),
                        note=(judged.get("reason") or "")[:1000], created_at=_now()))
                for gt in (judged.get("resolved_gaps") or [])[:3]:
                    if gt in gaps_mod.GAP_TYPES:
                        for g in open_g:
                            if g["gap_type"] == gt:
                                gaps_mod.mark(g["gap_id"], "PARTIALLY_RESOLVED",
                                              note="主动研究补到新材料（文章 %d）"
                                                   % r["article_id"],
                                              article_id=r["article_id"],
                                              attempt={"task_id": task_id,
                                                       "query": acc["url"][:200]})
        if pages >= limit_pages:
            break

    # 8) 更新任务与缺口
    report["gaps_after"] = {"open": len(gaps_mod.open_gaps(event_id, limit=50))}
    with session_scope() as s:
        t = s.execute(select(SearchTask).where(SearchTask.task_id == task_id)
                      ).scalars().first()
        if t is not None:
            t.current_iteration = rnd
            t.queries_used = (t.queries_used or 0) + len(qs)
            t.pages_fetched = (t.pages_fetched or 0) + pages
            t.new_articles = (t.new_articles or 0) + report["imported"]
            t.new_evidence = (t.new_evidence or 0) + report["evidence"]
            t.actual_cost = round((t.actual_cost or 0) + report["credits"], 4)
            t.status = "RUNNING"
            if not t.started_at:
                t.started_at = _now()
            done = (report["evidence"] > 0 or report["imported"] > 0)
            if t.current_iteration >= (t.max_iterations or lim["rounds"]) or \
                    (not done and t.current_iteration >= 1 and report["results"] == 0):
                t.status = "COMPLETED"
                t.completed_at = _now()
                t.summary = ("完成 %d 轮：新增文章 %d，新增证据 %d"
                             % (t.current_iteration, t.new_articles, t.new_evidence))
    return report


def judge_evidence(event_id: str, article_id: int, body: str, open_g: list[dict],
                   *, model: str | None = None) -> dict:
    """判断新材料对事件的证据价值（模型不可用时保守返回 UNCERTAIN）"""
    from ..analysis import prompts
    from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json,
                                   redact)
    s = dh.summary_text(event_id)
    con = raw_connect()
    try:
        r = con.execute("SELECT original_title, original_url, published_at "
                        "FROM articles WHERE article_id = ?", (article_id,)).fetchone()
    finally:
        con.close()
    title = r[0] if r else ""
    domain = quality.domain_of((r[1] if r else "") or "")
    gap_txt = "\n".join("- [%s] %s" % (g["gap_type"], g["description"]) for g in open_g[:5]) \
        or "（无）"
    user = prompts.EVIDENCE_JUDGE_USER.format(
        title=s.get("title") or "-", summary=(s.get("summary") or "")[:400],
        n_articles=len(s.get("articles") or []),
        n_identities=s.get("independent_identity_count") or 0,
        gaps=gap_txt, a_title=title or "-", a_publisher=domain or "-", a_domain=domain or "-",
        a_published=(str(r[2])[:10] if r and r[2] else "未知"),
        a_body=(body or "")[:1500])
    try:
        resp = chat_json("evidence_judge", prompts.SYSTEM_EVIDENCE_JUDGE, user,
                         model=model, max_tokens=2400, stage=8)
        d = resp.get("data") or {}
        return {"relation": str(d.get("relation") or "UNCERTAIN").upper(),
                "is_primary_source": bool(d.get("is_primary_source")),
                "is_independent": bool(d.get("is_independent")),
                "contribution": str(d.get("contribution") or "NONE").upper(),
                "resolved_gaps": [str(x) for x in (d.get("resolved_gaps") or [])][:4],
                "new_facts": [str(x)[:200] for x in (d.get("new_facts") or [])][:4],
                "reason": str(d.get("reason") or "")[:300],
                "confidence": float(d.get("confidence") or 0.0),
                "credits": resp.get("credits", 0.0)}
    except (AiNotConfigured, AiBudgetExceeded) as e:
        return {"relation": "UNCERTAIN", "credits": 0.0,
                "reason": "AI 不可用：%s" % redact(str(e))[:120]}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        return {"relation": "UNCERTAIN", "credits": 0.0,
                "reason": "判断失败：%s" % redact(str(e))[:120]}


def run_task(task_id: str, *, max_rounds: int | None = None, model: str | None = None,
             do_fetch: bool = True) -> dict:
    """把一个任务跑到底（受 max_iterations / 预算约束）"""
    out = []
    rounds = 0
    while True:
        t = task_state(task_id)
        if not t or t["status"] in ("COMPLETED", "FAILED", "CANCELLED", "BUDGET_EXHAUSTED"):
            break
        if max_rounds is not None and rounds >= max_rounds:
            break
        r = run_round(task_id, model=model, do_fetch=do_fetch)
        out.append(r)
        rounds += 1
        if r.get("stopped") or r.get("error"):
            break
        if not r.get("queries"):
            break
    t = task_state(task_id) or {}
    return {"task_id": task_id, "rounds": len(out), "status": t.get("status"),
            "actual_cost": t.get("actual_cost"), "new_articles": t.get("new_articles"),
            "new_evidence": t.get("new_evidence"), "detail": out}
