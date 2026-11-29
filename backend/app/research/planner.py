"""
research/planner.py —— AI 搜索计划生成（任务书 §09）

输入：事件摘要 + 缺口列表（含类型与已有证据）
输出：结构化计划（16 项）+ 具体查询（中/英/当地语言），并做**查询规范化与去重**，
避免对同一事件反复执行语义相近的搜索。

AI 不可用时退回**规则计划**（按缺口类型的查询模板），保证系统在无模型时仍可运转。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone

from sqlalchemy import select

from ..analysis import prompts
from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json,
                               redact)
from ..db import session_scope
from ..research_models import SearchPlan, SearchQuery
from . import budget as budget_mod
from . import dossier_helpers as dh
from .gaps import GAP_QUERY_HINTS, GAP_TYPES

MAX_QUERIES_PER_ROUND = 5


def _hash(*parts: str) -> str:
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()[:18]


def norm_query(q: str) -> str:
    """查询规范化：小写、去标点、压缩空白（用于相似查询去重）"""
    s = (q or "").lower()
    s = re.sub(r"[\s\u3000]+", " ", s)
    s = re.sub(r"[^\w\u4e00-\u9fff ]+", " ", s)
    return " ".join(s.split())


def _similar(a: str, b: str) -> float:
    ta, tb = set(norm_query(a).split()), set(norm_query(b).split())
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def rule_plan(event_id: str, gaps: list[dict], *, mode: str = "STANDARD") -> dict:
    """无模型时的规则计划：按缺口类型套模板查询

    注意：中文查询用中文标题，英文/当地语言查询必须用**原文标题**，
    否则会生成“英文标题 + 中文提示词”这种搜不出东西的混合串（v0.4 实测问题）。
    """
    s = dh.summary_text(event_id)
    title = s.get("title") or ""
    title_en = (s.get("title_original") or "").strip()
    if not title_en:
        arts = s.get("articles") or []
        title_en = ((arts[0].get("title") if arts else "") or "").strip()
    if not title_en:
        title_en = title
    title_en = re.sub(r"[\u4e00-\u9fff]+", " ", title_en).strip() or title
    ents = [e for e in (s.get("entities") or []) if e][:2]
    base = " ".join([title] + ents[:1])
    zh_queries, en_queries = [], []
    for g in gaps[:4]:
        hints = GAP_QUERY_HINTS.get(g["gap_type"], [])
        if g["gap_type"] in ("MISSING_PRIMARY_SOURCE", "MISSING_DOCUMENT"):
            for e in ents[:2]:
                en_queries.append("%s official announcement %s" % (e, title_en[:60]))
                zh_queries.append("%s 官方公告 %s" % (e, title[:24]))
        elif g["gap_type"] == "MISSING_DATE":
            en_queries.append("%s effective date" % title_en[:70])
            zh_queries.append("%s 生效时间" % title[:30])
        elif g["gap_type"] == "MISSING_INDEPENDENT_EVIDENCE":
            en_queries.append("%s independent analysis review" % title_en[:60])
            zh_queries.append("%s 独立 分析" % title[:26])
        elif g["gap_type"] == "MISSING_FOLLOWUP":
            en_queries.append("%s latest update" % title_en[:60])
            zh_queries.append("%s 最新进展" % title[:26])
        elif g["gap_type"] == "CONFLICTING_CLAIMS":
            en_queries.append("%s correction clarification" % title_en[:60])
            zh_queries.append("%s 澄清 更正" % title[:26])
        else:
            en_queries.append("%s %s" % (title_en[:60], hints[0] if hints else ""))
    def _uniq(xs: list[str], n: int) -> list[str]:
        seen, out = set(), []
        for x in xs:
            k = norm_query(x)
            if not k or k in seen:
                continue
            seen.add(k)
            out.append(x.strip()[:200])
        return out[:n]
    return {
        "goal": "补齐事件 %s 的关键缺口：%s" % (
            event_id, "、".join(GAP_TYPES.get(g["gap_type"], g["gap_type"]) for g in gaps[:3])),
        "claims_to_verify": [c["text"] for c in (s.get("claims") or [])[:5]],
        "target_types": ["official", "report", "paper", "news"],
        "priority_domains": [],
        "priority_orgs": ents,
        "keywords_zh": _uniq(zh_queries, MAX_QUERIES_PER_ROUND),
        "keywords_en": _uniq(en_queries, MAX_QUERIES_PER_ROUND),
        "keywords_local": [],
        "date_from": None, "date_to": None,
        "exclude": [],
        "max_queries": MAX_QUERIES_PER_ROUND,
        "max_pages": 6 if mode == "STANDARD" else (10 if mode == "DEEP" else 3),
        "budget": {"QUICK": 1.0, "STANDARD": 2.5, "DEEP": 5.0, "TRACKING": 1.5}.get(mode, 2.5),
        "success_criteria": "找到原始材料或独立证据，使至少 1 个缺口从 OPEN 变为 PARTIALLY_RESOLVED/RESOLVED",
        "stop_criteria": "达到 max_queries/max_pages/预算上限，或无新的有效结果",
        "source": "RULE",
        "credits": 0.0,
    }


def ai_plan(event_id: str, gaps: list[dict], *, mode: str = "STANDARD",
            model: str | None = None, task_id: str | None = None) -> dict:
    """用模型生成计划（先预留任务预算；失败结算真实消耗并自动退回规则计划）"""
    s = dh.summary_text(event_id)
    gap_lines = "\n".join(
        "- [%s] %s（优先级 %s；已有证据 %s 篇；重要原因：%s）"
        % (g["gap_type"], g["description"], g.get("priority"),
           len(g.get("existing_evidence") or []), (g.get("why_matters") or "")[:80])
        for g in gaps[:6])
    art_lines = "\n".join(
        "- %s｜%s｜%s" % (a.get("publisher") or "-", (a.get("published_at") or "")[:10],
                          (a.get("title") or "")[:90])
        for a in (s.get("articles") or [])[:5])
    user = prompts.RESEARCH_PLAN_USER.format(
        title=s.get("title") or "-", domain=s.get("domain") or "-",
        etype=s.get("event_type") or "-", summary=(s.get("summary") or "")[:500],
        occurred=s.get("occurred_at") or "未知",
        claims="\n".join("- %s（%s）" % (c["text"], c["status"])
                         for c in (s.get("claims") or [])[:6]) or "（暂无结构化主张）",
        entities="、".join(s.get("entities") or []) or "（未识别）",
        gaps=gap_lines or "（无缺口）", articles=art_lines or "（无文章）",
        mode=mode, maxq=MAX_QUERIES_PER_ROUND)

    est = 0.25
    rid = None
    if task_id:
        res = budget_mod.reserve(task_id, est, "AI", provider="planner", detail="search_plan")
        rid = res.get("reservation_id")

    try:
        r = chat_json("research_plan", prompts.SYSTEM_RESEARCH_PLAN, user,
                      model=model, max_tokens=2200, stage=7)
        actual_credits = float(r.get("credits") or 0.0)
        if task_id:
            budget_mod.settle(task_id, est, actual_credits, "AI", provider="planner",
                              ok=True, confirmed=True, detail="search_plan",
                              reservation_id=rid)
        d = r.get("data") or {}
        plan = {
            "goal": str(d.get("goal") or "")[:600],
            "claims_to_verify": [str(x)[:200] for x in (d.get("claims_to_verify") or [])][:8],
            "target_types": [str(x)[:30] for x in (d.get("target_types") or [])][:6],
            "priority_domains": [str(x)[:80] for x in (d.get("priority_domains") or [])][:6],
            "priority_orgs": [str(x)[:80] for x in (d.get("priority_orgs") or [])][:6],
            "keywords_zh": [str(x)[:200] for x in (d.get("keywords_zh") or [])][:MAX_QUERIES_PER_ROUND],
            "keywords_en": [str(x)[:200] for x in (d.get("keywords_en") or [])][:MAX_QUERIES_PER_ROUND],
            "keywords_local": [str(x)[:200] for x in (d.get("keywords_local") or [])][:3],
            "date_from": d.get("date_from"), "date_to": d.get("date_to"),
            "exclude": [str(x)[:80] for x in (d.get("exclude") or [])][:6],
            "max_queries": int(d.get("max_queries") or MAX_QUERIES_PER_ROUND),
            "max_pages": int(d.get("max_pages") or (6 if mode == "STANDARD" else 10)),
            "budget": float(d.get("budget") or 2.5),
            "success_criteria": str(d.get("success_criteria") or "")[:400],
            "stop_criteria": str(d.get("stop_criteria") or "")[:400],
            "source": "AI",
            "credits": actual_credits,
            "model": r.get("model"),
        }
        if not (plan["keywords_zh"] or plan["keywords_en"]):
            fb = rule_plan(event_id, gaps, mode=mode)
            fb["source"] = "AI_EMPTY_FALLBACK"
            fb["credits"] = actual_credits
            return fb
        return plan
    except budget_mod.BudgetExceeded:
        raise
    except (AiNotConfigured, AiBudgetExceeded) as e:
        spent = float(getattr(e, "credits", 0.0) or 0.0)
        if task_id:
            budget_mod.settle(task_id, est, spent, "AI", provider="planner",
                              ok=False, confirmed=(spent > 0),
                              detail=("AI 不可用：%s" % redact(str(e))[:120]),
                              reservation_id=rid)
        fb = rule_plan(event_id, gaps, mode=mode)
        fb["credits"] = spent
        fb["note"] = "AI 不可用：%s" % redact(str(e))[:120]
        return fb
    except AiCallError as e:
        spent = float(getattr(e, "credits", 0.0) or 0.0)
        if task_id:
            budget_mod.settle(task_id, est, spent, "AI", provider="planner",
                              ok=False, confirmed=True,
                              detail=("AI 调用失败：%s" % redact(str(e))[:120]),
                              reservation_id=rid)
        fb = rule_plan(event_id, gaps, mode=mode)
        fb["credits"] = spent
        fb["note"] = "AI 调用失败：%s" % redact(str(e))[:120]
        return fb
    except Exception as e:  # noqa: BLE001
        spent = float(getattr(e, "credits", 0.0) or 0.0)
        if task_id:
            budget_mod.settle(task_id, est, spent, "AI", provider="planner",
                              ok=False, confirmed=(spent > 0),
                              detail=("计划异常：%s" % redact(str(e))[:120]),
                              reservation_id=rid)
        fb = rule_plan(event_id, gaps, mode=mode)
        fb["credits"] = spent
        fb["note"] = "AI 调用失败：%s" % redact(str(e))[:120]
        return fb


def save_plan(task_id: str, plan: dict) -> str:
    plan_id = "PL" + _hash(task_id, datetime.now(timezone.utc).isoformat())[:18]
    with session_scope() as s:
        s.add(SearchPlan(
            plan_id=plan_id, task_id=task_id, version=1,
            goal=plan.get("goal"), claims_to_verify=plan.get("claims_to_verify"),
            target_types=plan.get("target_types"),
            priority_domains=plan.get("priority_domains"),
            priority_orgs=plan.get("priority_orgs"),
            keywords_zh=plan.get("keywords_zh"), keywords_en=plan.get("keywords_en"),
            keywords_local=plan.get("keywords_local"),
            date_from=plan.get("date_from"), date_to=plan.get("date_to"),
            exclude=plan.get("exclude"),
            max_queries=int(plan.get("max_queries") or MAX_QUERIES_PER_ROUND),
            max_pages=int(plan.get("max_pages") or 6),
            budget=float(plan.get("budget") or 2.5),
            success_criteria=plan.get("success_criteria"),
            stop_criteria=plan.get("stop_criteria"),
            model=plan.get("model"), credits=float(plan.get("credits") or 0.0),
            created_at=datetime.now(timezone.utc)))
    return plan_id


def materialize_queries(task_id: str, plan_id: str, plan: dict, *,
                        already: list[str] | None = None,
                        iteration: int = 1) -> list[dict]:
    """把计划变成可执行查询：规范化 + 与历史去重（相似度 >0.8 视为重复）"""
    already = already or []
    out: list[dict] = []
    limit = int(plan.get("max_queries") or MAX_QUERIES_PER_ROUND)
    for lang, key in (("zh", "keywords_zh"), ("en", "keywords_en"), ("local", "keywords_local")):
        for q in (plan.get(key) or []):
            q = (q or "").strip()
            if not q:
                continue
            if any(_similar(q, a) >= 0.65 for a in already):
                continue
            if any(_similar(q, o["query"]) >= 0.65 for o in out):
                continue
            out.append({"query": q[:380], "language": lang, "iteration": iteration})
            if len(out) >= limit:
                break
        if len(out) >= limit:
            break
    created = []
    with session_scope() as s:
        for q in out:
            qid = "SQ" + _hash(task_id, q["query"], str(iteration))[:18]
            exists = s.execute(select(SearchQuery).where(SearchQuery.query_id == qid)
                               ).scalars().first()
            if exists:
                continue
            s.add(SearchQuery(query_id=qid, task_id=task_id, plan_id=plan_id,
                              iteration=int(iteration), query=q["query"],
                              query_norm=norm_query(q["query"]), language=q["language"],
                              max_results=8, status="PENDING",
                              created_at=datetime.now(timezone.utc)))
            created.append({"query_id": qid, **q})
    return created
