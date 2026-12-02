"""
research/loop.py —— 有界主动研究循环（v0.4.2：运行中暂停/取消检查点 + 部分失败语义 + 预算零重算）

一轮的执行顺序（每一步前都做状态检查点，暂停/取消后立即停止发起新请求）：
  1 缺口 → 2 计划(AI 预留预算) → 3 查询（去重 + 恢复未跑查询） → 4 逐条搜索 → 5 质量筛选→入库
  → 6 逐条走 pipeline.process_material（抓取/正文/时间/发布者/去重/身份/L2/判断/
     证据分级/主张/缺口/时间线/摘要/提醒） → 7 汇总任务状态、部分失败与花费
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select

from ..db import raw_connect, session_scope
from ..models import Article
from ..events import source_identity as si
from ..research_models import SearchQuery, SearchResult, SearchTask
from . import budget as budget_mod
from . import dossier_helpers as dh
from . import gaps as gaps_mod
from . import ingest, pipeline, planner, quality
from . import tasks as tasks_mod

MODE_LIMITS = {
    "QUICK": {"rounds": 1, "queries": 3, "pages": 3, "budget": 1.0},
    "STANDARD": {"rounds": 3, "queries": 5, "pages": 6, "budget": 2.5},
    "DEEP": {"rounds": 5, "queries": 5, "pages": 10, "budget": 5.0},
    "TRACKING": {"rounds": 2, "queries": 4, "pages": 4, "budget": 1.5},
}

# 可选测试同步钩子：(task_id, checkpoint_name) -> None
_on_step_hook: Callable[[str, str], None] | None = None


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _tid(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:18]


def _checkpoint(task_id: str, where: str) -> str:
    if _on_step_hook is not None:
        _on_step_hook(task_id, where)
    return tasks_mod.checkpoint(task_id, where)


# ---------------------------------------------------------------- 任务
def create_task(*, task_type: str = "GAP_FILL", mode: str = "STANDARD",
                event_id: str | None = None, gap_id: str | None = None,
                question: str | None = None, target_url: str | None = None,
                topic_id: str | None = None, org: str | None = None,
                priority: int | None = None, budget: float | None = None,
                params: dict | None = None) -> dict:
    """创建研究任务。支持 5 种输入：事件 / 自由问题 / 主题 / 机构 / 指定 URL"""
    lim = MODE_LIMITS.get(mode, MODE_LIMITS["STANDARD"])
    prio = priority if priority is not None else {
        "MANUAL": 0, "URL": 0, "GAP_FILL": 1, "PRIMARY_SOURCE": 2, "FOLLOWUP": 2,
        "INDEPENDENT": 1, "QUESTION": 1, "ORG": 2, "TOPIC": 3,
        "SOURCE_DISCOVERY": 5}.get(task_type, 3)
    task_id = "RT" + _tid(task_type, event_id or "", gap_id or "", question or "",
                          target_url or "", topic_id or "", org or "",
                          datetime.now(timezone.utc).isoformat())
    p = dict(params or {})
    if target_url:
        p["target_url"] = target_url
    if topic_id:
        p["topic_id"] = topic_id
    if org:
        p["org"] = org
    with session_scope() as s:
        s.add(SearchTask(task_id=task_id, task_type=task_type, mode=mode,
                         target_event_id=event_id, target_gap_id=gap_id,
                         question=(question or None), priority=int(prio),
                         status=tasks_mod.PENDING,
                         budget_limit=float(budget or lim["budget"]),
                         max_iterations=int(lim["rounds"]), current_iteration=0,
                         params=p, attempts=0, partial_failure=False,
                         failed_steps=[], created_at=_now()))
    return {"ok": True, "task_id": task_id, "priority": prio, "mode": mode,
            "status": tasks_mod.PENDING}


def ensure_gaps_for_event(event_id: str) -> int:
    g = gaps_mod.analyze_event(event_id)
    gaps_mod.upsert_gaps(event_id, g)
    return len(g)


def task_state(task_id: str) -> dict | None:
    return tasks_mod.get(task_id)


def set_status(task_id: str, status: str, *, error: str | None = None,
               summary: str | None = None) -> dict:
    r = tasks_mod.set_status(task_id, status, reason=(summary or error or ""))
    if error or summary:
        try:
            con = raw_connect()
            con.execute("UPDATE search_tasks SET error = COALESCE(?, error), "
                        "summary = COALESCE(?, summary) WHERE task_id = ?",
                        ((error[:4000] if error else None),
                         (summary[:4000] if summary else None), task_id))
            con.commit()
            con.close()
        except Exception:  # noqa: BLE001
            pass
    return r


def claim_next_task(*, max_priority: int = 6) -> dict | None:
    return tasks_mod.claim_next(max_priority=max_priority)


# ---------------------------------------------------------------- 计划
def _plan(task: dict, open_g: list[dict], mode: str, model: str | None) -> dict:
    event_id = task.get("target_event_id")
    task_id = task.get("task_id")
    if event_id and open_g:
        return planner.ai_plan(event_id, open_g, mode=mode, model=model, task_id=task_id)
    if event_id:
        return planner.rule_plan(event_id, open_g, mode=mode)
    # 非事件任务：用问题/机构/URL 直接构造查询计划（不强行绑定事件）
    q = task.get("question") or ""
    params = task.get("params") or {}
    org = params.get("org") or ""
    url = params.get("target_url") or ""
    base = " ".join(x for x in (org, q) if x) or url
    return {
        "goal": ("围绕「%s」收集可核查材料" % (q or org or url))[:300],
        "claims_to_verify": [], "target_types": ["official", "paper", "report"],
        "priority_domains": ([quality.domain_of(url)] if url else []),
        "priority_orgs": ([org] if org else []),
        "keywords_zh": [q] if q and not q.isascii() else [],
        "keywords_en": [base] if base and base.isascii() else [],
        "keywords_local": [], "date_from": None, "date_to": None, "exclude": [],
        "max_queries": 3, "max_pages": 3, "budget": 1.0,
        "success_criteria": "获得至少一条可核实的原始材料",
        "stop_criteria": "达到查询/页面/预算上限",
        "source": "RULE_QUESTION", "credits": 0.0,
    }


def _collect_hit_failures(result_id: str | None, r: dict) -> list[dict]:
    """从 pipeline.process_material / process_hit 返回值提取失败步骤明细"""
    failures: list[dict] = []
    seen_steps: set[str] = set()

    raw_fs = r.get("failed_steps")
    if isinstance(raw_fs, list):
        for item in raw_fs:
            if isinstance(item, dict):
                step_name = str(item.get("step") or "UNKNOWN")
                failures.append({"result_id": result_id, **item, "step": step_name})
                seen_steps.add(step_name)
            elif item:
                step_name = str(item)
                failures.append({"result_id": result_id, "step": step_name, "note": ""})
                seen_steps.add(step_name)

    steps_obj = r.get("steps")
    step_items = getattr(steps_obj, "items", None) if steps_obj is not None else None
    if isinstance(step_items, list):
        for it in step_items:
            if isinstance(it, dict) and it.get("status") == "FAILED":
                step_name = str(it.get("step") or "UNKNOWN")
                if step_name not in seen_steps:
                    failures.append({
                        "result_id": result_id,
                        "step": step_name,
                        "note": str(it.get("note") or "")[:300],
                    })
                    seen_steps.add(step_name)

    if not r.get("ok") and not r.get("stopped") and not failures:
        failures.append({
            "result_id": result_id,
            "step": "PROCESS_HIT",
            "note": str(r.get("error") or "处理失败")[:300],
        })

    return failures


def _load_unprocessed_accepted(task_id: str, gap_id: str | None) -> list[dict]:
    """恢复暂停前已 ACCEPT 但尚未走处理链的候选结果"""
    con = raw_connect()
    try:
        rows = con.execute(
            """SELECT r.result_id, r.url, r.title, r.query_id, r.provider,
                      r.published_at, r.date_confidence, r.quality_score, r.extra,
                      q.query
               FROM search_results r
               LEFT JOIN search_queries q ON q.query_id = r.query_id
               WHERE r.task_id = ? AND r.decision = 'ACCEPT'
                 AND COALESCE(r.extraction_status, 'DISCOVERED') = 'DISCOVERED'
               ORDER BY COALESCE(r.quality_score, 0) DESC""",
            (task_id,),
        ).fetchall()
    finally:
        con.close()
    out: list[dict] = []
    for r in rows:
        extra = r[8]
        if isinstance(extra, str):
            try:
                extra = json.loads(extra) if extra.strip() else {}
            except Exception:  # noqa: BLE001
                extra = {}
        out.append({
            "result_id": r[0],
            "url": r[1] or "",
            "title": r[2],
            "query_id": r[3],
            "provider": r[4],
            "published_at": r[5],
            "date_confidence": r[6] or "UNKNOWN",
            "score": float(r[7] or 0.0),
            "extra": extra if isinstance(extra, dict) else {},
            "query": r[9] or "",
            "gap_id": gap_id,
        })
    return out


# ---------------------------------------------------------------- 一轮
def run_round(task_id: str, *, model: str | None = None, do_fetch: bool = True,
              max_fetch: int | None = None) -> dict:
    task = tasks_mod.get(task_id)
    if not task:
        return {"ok": False, "error": "TASK_NOT_FOUND"}
    st = tasks_mod.norm(task.get("status"))
    if st in tasks_mod.TERMINAL:
        return {"ok": False, "error": "TASK_CLOSED", "status": st}
    if st == tasks_mod.PAUSED:
        return {"ok": False, "error": "TASK_PAUSED", "status": st}

    mode = task.get("mode") or "STANDARD"
    lim = MODE_LIMITS.get(mode, MODE_LIMITS["STANDARD"])
    rnd = int(task.get("current_iteration") or 0) + 1
    if rnd > int(task.get("max_iterations") or lim["rounds"]):
        if tasks_mod.status_of(task_id) == tasks_mod.RUNNING:
            tasks_mod.set_status(task_id, tasks_mod.COMPLETED, reason="达到最大轮数")
        return {"ok": True, "stopped": "MAX_ROUNDS"}
    if budget_mod.remaining(task_id) <= 0.05:
        if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
            tasks_mod.set_status(task_id, tasks_mod.BUDGET_EXHAUSTED, reason="预算耗尽")
        return {"ok": True, "stopped": "BUDGET"}

    event_id = task.get("target_event_id")
    report: dict = {"ok": True, "task_id": task_id, "round": rnd, "queries": [],
                    "results": 0, "accepted": 0, "fetched": 0, "imported": 0,
                    "duplicates": 0, "evidence": 0, "effective": 0, "credits": 0.0,
                    "gaps_before": {}, "gaps_after": {}, "steps": [],
                    "evidence_classes": {}, "partial_failure": False,
                    "failed_steps": []}

    if event_id:
        ensure_gaps_for_event(event_id)
        open_g = gaps_mod.open_gaps(event_id, limit=8)
    else:
        open_g = []
    report["gaps_before"] = {"open": len(open_g),
                             "types": [g["gap_type"] for g in open_g[:5]]}

    # 1) 计划前状态检查点 + 调用级预算（planner.ai_plan 内部先 reserve 再调模型并 settle）
    try:
        _checkpoint(task_id, "before_plan")
    except tasks_mod.TaskStopped as e:
        budget_mod.release_all(task_id, settle_abandoned=True)
        report.update({"stopped": "TASK_STOPPED", "status": e.status})
        return report

    try:
        plan_dict = _plan(task, open_g, mode, model)
    except budget_mod.BudgetExceeded as e:
        if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
            tasks_mod.set_status(task_id, tasks_mod.BUDGET_EXHAUSTED,
                                 reason=("计划阶段预算不足：%s" % str(e))[:200])
        return {"ok": True, "stopped": "BUDGET", "task_id": task_id, "detail": str(e)}

    plan_credits = float(plan_dict.get("credits") or 0.0)
    report["credits"] += plan_credits
    plan_id = planner.save_plan(task_id, plan_dict)
    report["plan_id"] = plan_id
    report["plan_source"] = plan_dict.get("source")

    con = raw_connect()
    try:
        pending_rows = con.execute(
            "SELECT query_id, query, language, iteration, max_results "
            "FROM search_queries WHERE task_id = ? AND status = 'PENDING' ORDER BY id",
            (task_id,),
        ).fetchall()
        hist = [r[0] for r in con.execute(
            "SELECT query FROM search_queries WHERE task_id = ? AND status != 'PENDING'",
            (task_id,),
        ).fetchall()]
    finally:
        con.close()

    pending_qs = [{"query_id": r[0], "query": r[1], "language": r[2],
                   "iteration": r[3] or rnd, "max_results": r[4] or 8}
                  for r in pending_rows]
    new_qs = planner.materialize_queries(
        task_id, plan_id, plan_dict,
        already=hist + [p["query"] for p in pending_qs],
        iteration=rnd,
    )
    max_q = int(plan_dict.get("max_queries") or lim["queries"])
    qs = (pending_qs + new_qs)[:max_q]

    # 指定 URL 任务：直接作为一条"直取"查询
    url = (task.get("params") or {}).get("target_url")
    if url and rnd == 1 and url not in hist:
        qid = "SQ" + _tid(task_id, url, "direct")
        with session_scope() as s:
            if not s.execute(select(SearchQuery).where(
                    SearchQuery.query_id == qid)).scalars().first():
                s.add(SearchQuery(query_id=qid, task_id=task_id, plan_id=plan_id,
                                  iteration=rnd, query=url, query_norm=url,
                                  language="url", max_results=1, status="DONE",
                                  created_at=_now()))
        if not any(x["query_id"] == qid for x in qs):
            qs = [{"query_id": qid, "query": url, "language": "url", "iteration": rnd}] + qs

    default_gap_id = open_g[0]["gap_id"] if open_g else None
    carried_accepted = _load_unprocessed_accepted(task_id, default_gap_id)

    if not qs and not carried_accepted:
        if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
            tasks_mod.set_status(task_id, tasks_mod.FAILED,
                                 reason="没有可执行查询（计划为空或已全部去重），无产出")
        return {"ok": True, "stopped": "NO_NEW_QUERY", "failed": True}

    try:
        from .providers import SearchRouter, SearchRequest
        router = SearchRouter()
    except Exception as e:  # noqa: BLE001
        if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
            tasks_mod.set_status(task_id, tasks_mod.FAILED,
                                 reason="搜索服务不可用：%s" % str(e)[:200])
        report["error"] = str(e)[:200]
        return report

    summary = dh.summary_text(event_id) if event_id else {"title": task.get("question") or ""}
    needles = quality.needles_from(summary) if event_id else []
    known_domains: set[str] = set()
    for a in (summary.get("articles") or []):
        d = quality.domain_of(a.get("url") or "")
        if d:
            known_domains.add(d)
    existing_claims = [{"text": c.get("text"), "status": c.get("status")}
                       for c in ((summary.get("claims") or [])[:8])]

    accepted: list[dict] = list(carried_accepted)
    seen_rids = {x["result_id"] for x in accepted}
    queries_ran = 0

    for q in qs:
        try:
            _checkpoint(task_id, "before_search")
        except tasks_mod.TaskStopped as e:
            budget_mod.release_all(task_id, settle_abandoned=True)
            report.update({"stopped": "TASK_STOPPED", "status": e.status})
            return report

        hits = []
        if q.get("language") == "url":
            hits = [type("H", (), {"title": url, "url": url, "snippet": "",
                                   "provider": "direct", "rank": 0,
                                   "published_at": None,
                                   "date_confidence": "UNKNOWN",
                                   "extra": {}})()]
        else:
            est_s = 0.01
            try:
                res_s = budget_mod.reserve(task_id, est_s, "SEARCH", detail=q["query"][:120])
                rid_s = res_s.get("reservation_id")
            except budget_mod.BudgetExceeded as e:
                report.update({"stopped": "BUDGET", "detail": str(e)})
                if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
                    tasks_mod.set_status(task_id, tasks_mod.BUDGET_EXHAUSTED, reason=str(e)[:200])
                return report
            try:
                req = SearchRequest(query=q["query"],
                                    language=("zh" if q.get("language") == "zh" else "en"),
                                    max_results=int(q.get("max_results") or 8),
                                    purpose=task.get("task_type") or "GAP_FILL",
                                    task_id=task_id)
                t0 = datetime.now(timezone.utc)
                hits = router.search(req) or []
                lat = int((datetime.now(timezone.utc) - t0).total_seconds() * 1000)
                budget_mod.settle(
                    task_id, est_s, 0.0, "SEARCH", ok=bool(hits),
                    confirmed=False, reservation_id=rid_s,
                    detail="%s | %d hits | %d ms | 无公示定价按0计"
                           % (hits[0].provider if hits else "-", len(hits), lat),
                )
            except tasks_mod.TaskStopped as e:
                budget_mod.settle(task_id, est_s, 0.0, "SEARCH", ok=False,
                                  confirmed=False, reservation_id=rid_s,
                                  detail="stopped_during_search")
                budget_mod.release_all(task_id, settle_abandoned=True)
                report.update({"stopped": "TASK_STOPPED", "status": e.status})
                return report
            except Exception as e:  # noqa: BLE001
                budget_mod.settle(task_id, est_s, 0.0, "SEARCH", ok=False,
                                  confirmed=False, reservation_id=rid_s,
                                  detail=str(e)[:150])

        queries_ran += 1
        q_res = {"query_id": q["query_id"], "query": q["query"], "hits": len(hits),
                 "accepted": 0}
        qn = quality.query_tokens(q["query"])
        for i, h in enumerate(hits):
            sc = quality.score_result(
                title=getattr(h, "title", None), url=getattr(h, "url", ""),
                snippet=getattr(h, "snippet", None), needles=needles + qn,
                known_domains=known_domains,
                published_at=getattr(h, "published_at", None))
            rid = "SR" + _tid(task_id, getattr(h, "url", ""), q["query_id"])[:18]
            h_extra = getattr(h, "extra", None)
            merged_extra = {**(h_extra if isinstance(h_extra, dict) else {}),
                            "reasons": sc["reasons"]}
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
                        rank=getattr(h, "rank", i),
                        published_at=getattr(h, "published_at", None),
                        date_confidence=getattr(h, "date_confidence", "UNKNOWN"),
                        domain=sc["domain"], accessible="UNKNOWN",
                        relevance_score=sc["score"], quality_score=sc["score"],
                        is_primary=sc["is_primary"], decision=sc["decision"],
                        reject_reason=(None if sc["decision"] == "ACCEPT" else
                                       "；".join(sc["reasons"])[:190]),
                        extraction_status="DISCOVERED",
                        extra=merged_extra, fetched_at=_now()))
            report["results"] += 1
            if sc["decision"] == "ACCEPT" and rid not in seen_rids:
                seen_rids.add(rid)
                accepted.append({
                    "result_id": rid,
                    "url": getattr(h, "url", ""),
                    "title": getattr(h, "title", None),
                    "query_id": q["query_id"],
                    "provider": getattr(h, "provider", None),
                    "query": q["query"],
                    "gap_id": default_gap_id,
                    "score": sc["score"],
                    "published_at": getattr(h, "published_at", None),
                    "date_confidence": getattr(h, "date_confidence", "UNKNOWN"),
                    "extra": h_extra if isinstance(h_extra, dict) else {},
                })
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

    report["accepted"] = len(accepted)

    # 逐条走 17 步链路（每条材料前检查 before_hit）
    limit_pages = int(max_fetch if max_fetch is not None else lim["pages"])
    accepted.sort(key=lambda x: -x["score"])
    to_process = accepted[:limit_pages] if do_fetch else []
    round_failed_steps: list[dict] = []
    round_partial_failure = False

    for acc in to_process:
        try:
            _checkpoint(task_id, "before_hit")
        except tasks_mod.TaskStopped as e:
            budget_mod.release_all(task_id, settle_abandoned=True)
            report.update({"stopped": "TASK_STOPPED", "status": e.status})
            return report
        try:
            r = pipeline.process_material(task_id=task_id, event_id=event_id, result=acc,
                                          router=router, model=model,
                                          event_summary=summary,
                                          existing_claims=existing_claims,
                                          open_gaps=open_g)
        except tasks_mod.TaskStopped as e:
            budget_mod.release_all(task_id, settle_abandoned=True)
            report.update({"stopped": "TASK_STOPPED", "status": e.status})
            return report
        except Exception as e:  # noqa: BLE001 —— 单条材料失败记录进 failed_steps
            r = {"ok": False, "steps": None, "credits": 0.0,
                 "error": str(e)[:200]}
            report.setdefault("material_errors", []).append(
                {"result_id": acc.get("result_id"), "error": str(e)[:200]})

        report["credits"] += float(r.get("credits") or 0.0)
        if r.get("stopped") == "BUDGET":
            report["stopped"] = "BUDGET"
            if tasks_mod.status_of(task_id) not in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
                tasks_mod.set_status(task_id, tasks_mod.BUDGET_EXHAUSTED,
                                     reason="材料处理时预算不足")
            break
        if r.get("stopped"):
            budget_mod.release_all(task_id, settle_abandoned=True)
            report["stopped"] = "TASK_STOPPED"
            report["status"] = r["stopped"]
            return report

        hit_failures = _collect_hit_failures(acc.get("result_id"), r)
        if r.get("partial_failure") or hit_failures:
            round_partial_failure = True
            round_failed_steps.extend(hit_failures)

        report["fetched"] += 1 if r.get("steps") and r["steps"].ok("03_PAGE_FETCHED") else 0
        if r.get("duplicate"):
            report["duplicates"] += 1
        if r.get("article_id") and not r.get("duplicate"):
            report["imported"] += 1
        if r.get("evidence_id"):
            report["evidence"] += 1
            cls = r.get("final_evidence_class") or r.get("evidence_class") or "UNKNOWN"
            report["evidence_classes"][cls] = report["evidence_classes"].get(cls, 0) + 1
            if r.get("effective"):
                report["effective"] += 1
            nf_cnt = r.get("new_facts")
            report["new_facts"] = report.get("new_facts", 0) + (
                nf_cnt if isinstance(nf_cnt, int) else 0)
            for _t in (r.get("new_fact_items") or [])[:3]:
                existing_claims = existing_claims + [
                    {"text": str(_t)[:200], "status": "SOURCE_CLAIM"}]
        report["steps"].append({
            "result_id": acc["result_id"],
            "article_id": r.get("article_id"),
            "evidence_class": r.get("final_evidence_class") or r.get("evidence_class"),
            "error": r.get("error"),
            "steps": (r["steps"].items if r.get("steps") else []),
            "failed_steps": hit_failures,
        })

    report["partial_failure"] = round_partial_failure
    report["failed_steps"] = round_failed_steps

    if event_id:
        report["gaps_after"] = {"open": len(gaps_mod.open_gaps(event_id, limit=50))}

    # 若在持久化前任务已被暂停/取消，绝不覆盖状态
    st_now = tasks_mod.status_of(task_id)
    if st_now in (tasks_mod.PAUSED, tasks_mod.CANCELLED):
        budget_mod.release_all(task_id, settle_abandoned=True)
        report.update({"stopped": "TASK_STOPPED", "status": st_now})
        return report

    # 任务计数、部分失败记录与终态判定
    with session_scope() as s:
        t = s.execute(select(SearchTask).where(SearchTask.task_id == task_id)
                      ).scalars().first()
        if t is not None:
            t.current_iteration = rnd
            t.queries_used = (t.queries_used or 0) + queries_ran
            t.pages_fetched = (t.pages_fetched or 0) + report["fetched"]
            t.new_articles = (t.new_articles or 0) + report["imported"]
            t.new_evidence = (t.new_evidence or 0) + report["effective"]
            prev_failed = list(t.failed_steps or []) if isinstance(t.failed_steps, list) else []
            merged_failed = (prev_failed + round_failed_steps)[:200]
            if round_partial_failure or merged_failed:
                t.partial_failure = True
                t.failed_steps = merged_failed
            elif t.failed_steps is None:
                t.failed_steps = []
            suffix = "（含 %d 处步骤失败）" % len(merged_failed) if merged_failed else ""
            t.summary = ("%d 轮：新增文章 %d，新证据 %d（有效 %d）%s"
                         % (rnd, t.new_articles, t.new_evidence, report["effective"], suffix))

    cur = tasks_mod.get(task_id) or {}
    if tasks_mod.norm(cur.get("status")) == tasks_mod.RUNNING:
        total_articles = int(cur.get("new_articles") or 0)
        total_evidence = int(cur.get("new_evidence") or 0)
        all_failed_steps = cur.get("failed_steps") or []
        # §7.5：若命中结果进入处理链，但全部失败导致 0 篇入库且 failed_steps 非空 → FAILED（严禁假成功）
        all_hits_failed = (
            do_fetch
            and len(to_process) > 0
            and total_articles == 0
            and total_evidence == 0
            and report.get("duplicates", 0) == 0
            and len(all_failed_steps) > 0
        )
        produced = bool(total_articles or total_evidence or report["imported"] or report["evidence"] or report.get("duplicates", 0) > 0 or (report["results"] and (not do_fetch or len(to_process) == 0)))
        if rnd >= int(cur.get("max_iterations") or lim["rounds"]):
            if all_hits_failed:
                err_msg = "全部候选材料抓取或处理失败（%d 处步骤失败，0 篇入库）" % len(all_failed_steps)
                with session_scope() as s:
                    t_err = s.execute(select(SearchTask).where(SearchTask.task_id == task_id)).scalars().first()
                    if t_err is not None:
                        t_err.error = err_msg
                tasks_mod.set_status(task_id, tasks_mod.FAILED, reason=err_msg)
            elif produced:
                reason = "完成全部轮次（存在部分步骤失败）" if cur.get("partial_failure") else "完成全部轮次"
                tasks_mod.set_status(task_id, tasks_mod.COMPLETED, reason=reason)
            else:
                tasks_mod.set_status(task_id, tasks_mod.FAILED,
                                     reason="完成全部轮次但零查询/零结果，无产出")

    report["credits"] = round(report["credits"], 4)
    report["budget"] = budget_mod.summarise(task_id)
    return report


def run_task(task_id: str, *, max_rounds: int | None = None, model: str | None = None,
             do_fetch: bool = True) -> dict:
    """跑到底（受 max_iterations / 预算 / 状态机约束）"""
    out = []
    rounds = 0
    while True:
        t = tasks_mod.get(task_id)
        if not t:
            break
        st = tasks_mod.norm(t.get("status"))
        if st in tasks_mod.TERMINAL or st == tasks_mod.PAUSED:
            break
        if max_rounds is not None and rounds >= max_rounds:
            break
        if st == tasks_mod.PENDING:
            tasks_mod.set_status(task_id, tasks_mod.RUNNING, reason="开始执行")
        try:
            r = run_round(task_id, model=model, do_fetch=do_fetch)
        except tasks_mod.TaskStopped:
            budget_mod.release_all(task_id, settle_abandoned=True)
            break
        out.append(r)
        rounds += 1
        if r.get("stopped") or r.get("error"):
            break
        if not r.get("queries") and not r.get("steps"):
            break
    t = tasks_mod.get(task_id) or {}
    return {
        "task_id": task_id,
        "rounds": len(out),
        "status": tasks_mod.norm(t.get("status")),
        "actual_cost": t.get("actual_cost"),
        "new_articles": t.get("new_articles"),
        "new_evidence": t.get("new_evidence"),
        "partial_failure": bool(t.get("partial_failure")),
        "failed_steps": t.get("failed_steps") or [],
        "detail": out,
    }


def judge_evidence(event_id: str, article_id: int, body: str, open_g: list[dict],
                   *, model: str | None = None) -> dict:
    """兼容旧调用：单条证据判断（内部走 pipeline.judge）"""
    s = dh.summary_text(event_id)
    j = pipeline.judge(event_summary=s, article_title="", article_text=body,
                       existing_claims=[{"text": c.get("text"), "status": c.get("status")}
                                        for c in (s.get("claims") or [])],
                       open_gaps=open_g, published_at=None, is_primary_domain=False,
                       task_id=None, model=model)
    if not j.get("ok"):
        return {"relation": "UNCERTAIN", "credits": 0.0,
                "reason": "判断不可用：%s" % (j.get("message") or "")}
    from ..material_evidence import evaluate_research_primary_gate
    with session_scope() as db_s:
        art = db_s.get(Article, article_id)
        pipeline._verify_judgement_quotes(j, getattr(art, "clean_content", None) or "")
        gate = evaluate_research_primary_gate(art, j, quote_verified=j["quote_verified"])
        identity = si.independence_of_article(art, lookup=si._load_registry(db_s)) if art else None
    return {"relation": j["relation"], "is_primary_source": gate["effective_is_primary_source"],
            "model_primary_candidate": gate["model_primary_candidate"],
            "primary_gate": gate,
            "is_independent": bool(identity and identity.independent and not identity.uncertain),
            "contribution": j["evidence_class"],
            "resolved_gaps": j["resolved_gaps"], "new_facts": [f["text"] for f in j["new_facts"]],
            "reason": j["reason"], "confidence": j["confidence"], "credits": j["credits"]}
