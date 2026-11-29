"""
events/judge.py —— 第 3 阶段：AI 边界判断（只处理规则判不准的候选）

对应任务书 §08 第 3 阶段与 §10：默认保守合并；模型必须给出可解释理由；
判定结果 6 类；EVENT_UPDATE 还要给出贡献类型与是否实质变化。
"""
from __future__ import annotations

from datetime import datetime, timezone

from ..analysis import prompts
from ..analysis.client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json, redact)
from ..db import session_scope
from ..event_models import ClusteringJob
from .core import CLUSTER_VERSION, EVENT_TYPES, EventSeed
from .matching import Candidate

DECISIONS = ("SAME_EVENT", "EVENT_UPDATE", "DUPLICATE", "RELATED_EVENT", "SAME_TOPIC_ONLY",
             "UNRELATED", "UNCERTAIN")
CONTRIBUTIONS = ("NEW_FACT", "CORROBORATION", "CORRECTION", "CONTRADICTION", "STATUS_CHANGE",
                 "NEW_ACTOR", "NEW_IMPACT", "NEW_MILESTONE", "ANALYSIS", "DUPLICATE",
                 "HISTORICAL_BACKFILL")


def _log_job(article_id: int, event_id: str | None, candidates: list, decision: str | None,
             confidence: float | None, reason: str | None, model: str | None,
             credits: float = 0.0, tokens_in: int = 0, tokens_out: int = 0,
             latency: int | None = None, ok: bool = True, error: str | None = None) -> None:
    with session_scope() as s:
        s.add(ClusteringJob(
            job_type="judge", status="DONE" if ok else "FAILED", article_id=article_id,
            event_id=event_id, model=model, prompt_version=prompts.EVENT_PROMPT_VERSION,
            clustering_version=CLUSTER_VERSION,
            candidates=[c.as_dict() for c in candidates][:5], decision=decision,
            confidence=confidence, reason=(reason or "")[:2000], tokens_in=tokens_in,
            tokens_out=tokens_out, credits=round(credits, 4), latency_ms=latency, ok=ok,
            error=(error or None), finished_at=datetime.now(timezone.utc)))


def _fmt_events(events: list[dict]) -> str:
    out = []
    for e in events[:4]:
        out.append("- event_id=%s\n  标题：%s\n  类型/领域：%s / %s\n  发生时间：%s\n"
                   "  摘要：%s\n  主体：%s"
                   % (e["event_id"], e.get("title_zh") or "",
                      EVENT_TYPES.get(e.get("event_type") or "", e.get("event_type")),
                      e.get("primary_domain") or "-",
                      (e.get("occurred_at").strftime("%Y-%m-%d")
                       if e.get("occurred_at") else "未知"),
                      (e.get("summary") or "")[:200],
                      "、".join(list(e.get("entity_set") or [])[:5])))
    return "\n".join(out) if out else "（无候选）"


def judge(seed: EventSeed, candidates: list[Candidate], events_by_id: dict,
          *, body: str = "", model: str | None = None) -> dict:
    """返回 {decision, event_id, confidence, reason, contribution_type, is_material,
    new_title, credits, model}；调用失败时给出 UNRELATED + 理由，绝不编造。"""
    top = [events_by_id[c.event_id] for c in candidates[:4] if c.event_id in events_by_id]
    if not top:
        return {"decision": "UNRELATED", "event_id": None, "confidence": 0.9,
                "reason": "无候选事件", "credits": 0.0}
    user = prompts.EVENT_JUDGE_USER.format(
        a_title=seed.title_zh or seed.title_original,
        a_summary=(seed.summary or "")[:400],
        a_type=EVENT_TYPES.get(seed.event_type, seed.event_type),
        a_domain=seed.domain or "-",
        a_publisher=seed.publisher or "-",
        a_time=(seed.occurred_at.strftime("%Y-%m-%d") if seed.occurred_at else
                ("未知" if seed.occurred_precision == "UNKNOWN" else seed.occurred_precision)),
        a_numbers="、".join(seed.numbers[:6]) or "无",
        a_body=(body or "")[:1200],
        events=_fmt_events(top))
    try:
        r = chat_json("event_judge", prompts.SYSTEM_EVENT_JUDGE, user, model=model,
                      max_tokens=900, stage=4)
    except (AiNotConfigured, AiBudgetExceeded) as e:
        _log_job(seed.article_id, None, candidates, "UNCERTAIN", None, str(e), model,
                 ok=False, error=redact(str(e)))
        return {"decision": "UNCERTAIN", "event_id": None, "confidence": 0.0,
                "reason": "模型不可用：%s" % redact(str(e))[:120], "credits": 0.0,
                "error": "AI_NOT_CONFIGURED"}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        _log_job(seed.article_id, None, candidates, "UNCERTAIN", None, str(e), model,
                 ok=False, error=redact(str(e)))
        return {"decision": "UNCERTAIN", "event_id": None, "confidence": 0.0,
                "reason": "判断调用失败：%s" % redact(str(e))[:120], "credits": 0.0,
                "error": "CALL_FAILED"}

    d = r.get("data") or {}
    decision = str(d.get("decision") or "").upper()
    if decision not in DECISIONS:
        decision = "UNCERTAIN"
    ev_id = d.get("event_id") or (candidates[0].event_id if candidates else None)
    if decition_invalid(ev_id, events_by_id):
        ev_id = candidates[0].event_id if candidates else None
    contrib = str(d.get("contribution_type") or "").upper()
    if contrib not in CONTRIBUTIONS:
        contrib = "NEW_FACT" if decision == "EVENT_UPDATE" else None
    try:
        conf = float(d.get("confidence") or 0.0)
    except (TypeError, ValueError):
        conf = 0.0
    out = {"decision": decision, "event_id": ev_id, "confidence": round(min(1.0, max(0.0, conf)), 3),
           "reason": str(d.get("reason") or "")[:400],
           "contribution_type": contrib, "is_material": bool(d.get("is_material")),
           "new_title": str(d.get("new_title") or "")[:200],
           "credits": r.get("credits", 0.0), "model": r.get("model"),
           "tokens_in": r.get("tokens_in"), "tokens_out": r.get("tokens_out"),
           "latency_ms": r.get("latency_ms")}
    _log_job(seed.article_id, ev_id, candidates, decision, out["confidence"], out["reason"],
             out["model"], credits=out["credits"], tokens_in=out["tokens_in"] or 0,
             tokens_out=out["tokens_out"] or 0, latency=out["latency_ms"])
    return out


def decition_invalid(ev_id: str | None, events_by_id: dict) -> bool:
    """模型返回了不在候选里的 event_id → 视为无效，回退到最高分候选"""
    return bool(ev_id) and ev_id not in events_by_id


def extract_claims(event_title: str, articles: list[dict], *, model: str | None = None,
                   max_articles: int = 6) -> dict:
    """从事件的文章里提取事实主张（第 E 阶段）"""
    arts = articles[:max_articles]
    body = "\n\n".join(
        "- 文章ID %s｜%s｜%s\n  摘要：%s\n  片段：%s"
        % (a["article_id"], a.get("publisher") or "-",
           (a.get("published_at") or "")[:10], (a.get("summary") or "")[:200],
           (a.get("body") or "")[:700])
        for a in arts)
    user = prompts.EVENT_CLAIMS_USER.format(event_title=event_title or "-", articles=body)
    try:
        r = chat_json("event_claims", prompts.SYSTEM_EVENT_CLAIMS, user, model=model,
                      max_tokens=1600, stage=4)
        claims = (r.get("data") or {}).get("claims") or []
        return {"claims": claims[:10], "credits": r.get("credits", 0.0), "ok": True,
                "model": r.get("model")}
    except (AiNotConfigured, AiBudgetExceeded) as e:
        return {"claims": [], "credits": 0.0, "ok": False, "error": "AI_NOT_CONFIGURED",
                "message": redact(str(e))[:160]}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        return {"claims": [], "credits": 0.0, "ok": False, "error": "CALL_FAILED",
                "message": redact(str(e))[:160]}


def digest_event(payload: dict, articles: list[dict], *, model: str | None = None) -> dict:
    """事件档案摘要（标题/概述/确认事实/最新变化/争议/影响/观察点）"""
    user = prompts.EVENT_DIGEST_USER.format(
        title=payload.get("title") or "-", etype=payload.get("etype") or "-",
        domain=payload.get("domain") or "-", status=payload.get("status") or "-",
        occurred=payload.get("occurred") or "未知",
        first_reported=payload.get("first_reported") or "未知",
        articles="\n\n".join(
            "- [%s] %s｜%s\n  %s" % (a.get("published_at") or "?", a.get("publisher") or "-",
                                     a.get("title") or "", (a.get("summary") or "")[:260])
            for a in articles[:8]))
    try:
        r = chat_json("event_digest", prompts.SYSTEM_EVENT_DIGEST, user, model=model,
                      max_tokens=1800, stage=5)
        return {"data": r.get("data") or {}, "credits": r.get("credits", 0.0), "ok": True,
                "model": r.get("model")}
    except (AiNotConfigured, AiBudgetExceeded) as e:
        return {"data": {}, "credits": 0.0, "ok": False, "error": "AI_NOT_CONFIGURED",
                "message": redact(str(e))[:160]}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        return {"data": {}, "credits": 0.0, "ok": False, "error": "CALL_FAILED",
                "message": redact(str(e))[:160]}
