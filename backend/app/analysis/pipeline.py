"""
pipeline.py —— 分层 AI 处理流水线（v0.2.1）

四层（任务书 §04/§12）：
  第 1 层  规则：精确去重 → 规则初筛 → 时间状态 → 内容类型/层级初判（不花钱）
  第 2 层  基础：**一次调用**完成 分类 + 中文标题 + 一句话摘要 + 关键事实
  第 3 层  深度：只对 S/A/B 候选（或用户主动触发）做评分 + 影响 + 不确定性
  第 4 层  简报：只基于已有分析，不重复分析全文

缓存与去重：同一 (article_id, content_hash, prompt_version, model, level) 只跑一次；
正文未变则不重复消耗模型资源。任何失败都不影响原始信息保存。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timezone

from sqlalchemy import select

from ..config import settings
from ..db import session_scope
from ..models import Article, ArticleAnalysis, Publisher
from ..quality import value as value_mod
from ..services.settings_service import ai_runtime_config, get as get_setting
from . import prompts
from .client import AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json, redact

DEPTH_ORDER = {"U": 0, "D": 0, "C": 1, "B": 2, "A": 3, "S": 4}


def _cache_key(article_id: int, chash: str | None, level: int, model: str) -> str:
    return hashlib.sha1(("%s|%s|%s|%s|%s" % (article_id, chash or "", prompts.PROMPT_VERSION,
                                             model, level)).encode()).hexdigest()


def _existing(s, article_id: int) -> ArticleAnalysis | None:
    return s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                     .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()


def _needs_analysis(a: Article, ex: ArticleAnalysis | None, level: int, model: str) -> bool:
    if ex is None:
        return True
    if ex.content_hash != a.content_hash:
        return True
    if (ex.prompt_version or "") != prompts.PROMPT_VERSION:
        return True
    if (ex.model or "") != model:
        return True
    if (ex.analysis_level or 0) < level:
        return True
    return False


def _candidates(limit: int, level: int) -> list[int]:
    """按价值优先级挑候选：S > A > B > C > U(未判断)"""
    with session_scope() as s:
        rows = s.execute(
            select(Article)
            .where(Article.processing_status.in_(("NEW", "FILTERED", "FAILED")))
            .where(Article.duplicate_of.is_(None))
            .where(Article.extraction_status != "failed")
            .order_by(Article.global_importance.desc().nullslast(),
                      Article.collected_at.desc())
            .limit(limit * 6)).scalars().all()
        out = []
        for a in rows:
            if a.processing_status == "FILTERED":
                continue
            out.append(a.article_id)
            if len(out) >= limit * 3:
                break
        return out


def analyze_article(article_id: int, level: int = 2) -> dict:
    """level=2 基础分析；level=3 深度分析（会先确保 level2 已完成）"""
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置模型 API（IW_AI_API_KEY），已跳过 AI 分析；原文已保存"}
    model_basic = cfg["models"].get("classify")
    model_deep = cfg["models"].get("score")

    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "reason": "NOT_FOUND"}
        ex = _existing(s, article_id)
        pub = s.get(Publisher, a.pub_id) if a.pub_id else None
        body = (a.clean_content or "")[:cfg["max_input_chars"]]
        tier = a.value_tier or "U"
        ctx = {
            "title": (a.original_title or "")[:300],
            "publisher": (pub.name if pub else "未知机构"),
            "tier": a.source_tier or "未标注",
            "publisher_domain": (a.publisher_domain or (pub.domain if pub else "未标注")),
            "pub_score": (pub.score if pub and pub.score is not None else "未评分"),
            "published": (a.published_at.strftime("%Y-%m-%d") if a.published_at else "未知"),
            "body": body or "（正文缺失，仅有标题）",
            "content_kind": value_mod.CONTENT_KINDS.get(a.content_kind or "", a.content_kind or "-"),
            "primary_domain": a.primary_domain or "-",
            "rule_tier": tier,
            "chash": a.content_hash,
        }
        need_basic = _needs_analysis(a, ex, 2, model_basic)
        need_deep = level >= 3 and _needs_analysis(a, ex, 3, model_deep)

    result: dict = {"ok": True, "article_id": article_id, "levels": {}, "errors": []}
    if need_basic:
        weights = (get_setting("scoring_weights", {}) or {})
        w = {k: weights.get(k, d) for k, d in (("impact_scope", 20), ("novelty", 20),
                                               ("evidence_value", 15), ("long_term_impact", 15),
                                               ("uniqueness", 10), ("timeliness", 10),
                                               ("user_relevance", 10))}
        try:
            r = chat_json("classify", prompts.SYSTEM_BASIC,
                          prompts.BASIC_USER.format(domains="、".join(prompts.DOMAINS),
                                                    kinds="、".join(
                                                        "%s=%s" % (k, v) for k, v in
                                                        value_mod.CONTENT_KINDS.items()),
                                                    **ctx),
                          article_id=article_id, max_tokens=700)
        except AiNotConfigured as e:
            return {"ok": False, "reason": "AI_NOT_CONFIGURED", "message": str(e)}
        except AiBudgetExceeded as e:
            return {"ok": False, "reason": "BUDGET_EXCEEDED", "message": str(e)}
        except (AiCallError, Exception) as e:  # noqa: BLE001
            with session_scope() as s:
                art = s.get(Article, article_id)
                if art:
                    art.processing_status = "FAILED"
            return {"ok": False, "reason": "CALL_FAILED", "error": redact(str(e))[:300]}
        _persist_basic(article_id, r)
        result["levels"]["basic"] = {"model": r["model"], "tokens": r["tokens_in"] + r["tokens_out"],
                                     "cost_usd": round(r["cost_usd"], 6)}

    if level >= 3 and need_deep:
        weights = (get_setting("scoring_weights", {}) or {})
        w = {k: weights.get(k, d) for k, d in (("impact_scope", 20), ("novelty", 20),
                                               ("evidence_value", 15), ("long_term_impact", 15),
                                               ("uniqueness", 10), ("timeliness", 10),
                                               ("user_relevance", 10))}
        try:
            r2 = chat_json("score", prompts.SYSTEM_DEEP,
                           prompts.DEEP_USER.format(w_impact=w["impact_scope"],
                                                    w_novelty=w["novelty"],
                                                    w_evidence=w["evidence_value"],
                                                    w_long=w["long_term_impact"],
                                                    w_unique=w["uniqueness"],
                                                    w_time=w["timeliness"],
                                                    w_rel=w["user_relevance"], **ctx),
                           article_id=article_id, max_tokens=800)
        except (AiNotConfigured, AiBudgetExceeded) as e:
            return {"ok": False, "reason": "AI_BUDGET_OR_CONFIG", "message": str(e),
                    "levels": result["levels"]}
        except (AiCallError, Exception) as e:  # noqa: BLE001
            result["errors"].append(redact(str(e))[:200])
            return result
        _persist_deep(article_id, r2)
        result["levels"]["deep"] = {"model": r2["model"],
                                    "tokens": r2["tokens_in"] + r2["tokens_out"],
                                    "cost_usd": round(r2["cost_usd"], 6)}
    return result


def _persist_basic(article_id: int, r: dict) -> None:
    d = (r.get("data") or {})
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return
        if d.get("title_zh"):
            a.title_zh = str(d["title_zh"])[:800]
        if d.get("summary_one_line"):
            a.summary_zh = str(d["summary_one_line"])[:1000]
        dom = d.get("primary_domain")
        if dom and dom in value_mod.DOMAINS_ALL:
            a.primary_domain = dom
            a.domain_method = "ai"
            a.domain_confidence = float(d.get("confidence") or 0.7)
        sec = [x for x in (d.get("secondary_domains") or []) if x in value_mod.DOMAINS_ALL][:2]
        a.secondary_domains = ",".join(sec) or a.secondary_domains
        kind = (d.get("content_kind") or "").upper()
        if kind in value_mod.CONTENT_KINDS:
            a.content_kind = kind
        if d.get("topics"):
            a.topic_tags = ",".join(str(x) for x in d["topics"][:6])[:300]
        a.processing_status = "ANALYZED"
        ex = _existing(s, article_id)
        if ex is None:
            ex = ArticleAnalysis(article_id=article_id)
            s.add(ex)
        ex.summary_one_line = d.get("summary_one_line")
        ex.key_facts = d.get("key_facts") or []
        ex.topics = d.get("topics") or []
        ex.category = a.primary_domain
        ex.content_kind = a.content_kind
        ex.classification_reason = (d.get("reason") or "")[:500] or None
        ex.model = r["model"]
        ex.prompt_version = prompts.PROMPT_VERSION
        ex.content_hash = a.content_hash
        ex.analysis_level = 2
        ex.analyzed_at = datetime.now(timezone.utc)
        ex.tokens_in = r["tokens_in"]
        ex.tokens_out = r["tokens_out"]
        ex.cost_usd = round(r["cost_usd"], 6)
        ex.confidence = float(d.get("confidence") or 0) or None
        # 用 AI 给的 content_kind 重新判层级（规则 + AI 混合）
        _reassess_tier(s, a)


def _persist_deep(article_id: int, r: dict) -> None:
    d = (r.get("data") or {})
    weights = (get_setting("scoring_weights", {}) or {})
    w = {k: weights.get(k, dv) for k, dv in (("impact_scope", 20), ("novelty", 20),
                                             ("evidence_value", 15), ("long_term_impact", 15),
                                             ("uniqueness", 10), ("timeliness", 10),
                                             ("user_relevance", 10))}
    wsum = sum(w.values()) or 100

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return
        ex = _existing(s, article_id) or ArticleAnalysis(article_id=article_id)
        s.add(ex) if ex.id is None else None
        subs = {k: num(d.get(k)) for k in ("impact_scope", "novelty", "evidence_value",
                                           "long_term_impact", "uniqueness", "timeliness",
                                           "user_relevance")}
        ex.impact_scope = subs["impact_scope"]
        ex.novelty = subs["novelty"]
        ex.evidence_value = subs["evidence_value"]
        ex.long_term_impact = subs["long_term_impact"]
        ex.uniqueness = subs["uniqueness"]
        ex.timeliness = subs["timeliness"]
        ex.user_relevance = subs["user_relevance"]
        ex.why_matters = d.get("why_matters")
        ex.potential_impact = d.get("potential_impact")
        ex.uncertainties = d.get("uncertainties")
        ex.evidence_quotes = d.get("evidence_quotes") or []
        conf = num(d.get("confidence"))
        ex.confidence = conf
        ex.needs_verification = bool(d.get("needs_verification"))
        ex.score_reason = d.get("score_reason")
        if all(v is not None for v in subs.values()):
            g = (0.32 * subs["impact_scope"] + 0.22 * subs["novelty"] +
                 0.16 * subs["evidence_value"] + 0.20 * subs["long_term_impact"] +
                 0.10 * subs["uniqueness"])
            dm = (0.30 * subs["evidence_value"] + 0.25 * subs["novelty"] +
                  0.25 * (a.completeness or 50) + 0.20 * subs["long_term_impact"])
            ex.global_importance = round(g, 1)
            ex.domain_importance = round(dm, 1)
            ex.importance_score = round(sum(subs[k] * w[k] / wsum for k in subs), 1)
            a.global_importance = round(g, 1)
            a.domain_importance = round(dm, 1)
        sug = (d.get("value_tier_suggestion") or "").upper()[:1]
        if sug in ("S", "A", "B", "C", "D"):
            a.value_tier = sug
            ex.value_tier = sug
            a.assess_method = "rule+ai"
        ex.analysis_level = 3
        ex.analyzed_at = datetime.now(timezone.utc)
        ex.model = r["model"]
        ex.prompt_version = prompts.PROMPT_VERSION
        ex.content_hash = a.content_hash
        ex.tokens_in = (ex.tokens_in or 0) + r["tokens_in"]
        ex.tokens_out = (ex.tokens_out or 0) + r["tokens_out"]
        ex.cost_usd = round((ex.cost_usd or 0) + r["cost_usd"], 6)


def _reassess_tier(s, a: Article) -> None:
    """AI 给了 content_kind/领域后，用同一套规则重新算层级（保持全球/专业双口径）"""
    from ..quality import assess_service
    pub = s.get(Publisher, a.pub_id) if a.pub_id else None
    fields = assess_service.assess_one(
        a, publisher_name=(pub.name if pub else None),
        publisher_type=(pub.type if pub else None),
        publisher_score=(pub.score if pub else None),
        publisher_domain=a.publisher_domain or (pub.domain if pub else None),
        channel_domain=a.channel_domain,
        collector=None, relation_group_size=1)
    detail = fields.pop("_value_detail")
    for k in ("value_tier", "global_importance", "domain_importance", "completeness",
              "rule_confidence", "time_state", "time_state_reason"):
        if k in fields:
            setattr(a, k, fields[k])
    a.source_metadata = dict(a.source_metadata or {}, value_detail=detail)


def analyze_batch(limit: int = 5, level: int = 2) -> dict:
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置 IW_AI_API_KEY，未执行任何 AI 分析"}
    ids = _candidates(limit, level)
    done = failed = 0
    errors: list[str] = []
    cost = 0.0
    for aid in ids:
        r = analyze_article(aid, level=level)
        if r.get("ok"):
            done += 1
            cost += sum(v.get("cost_usd", 0) for v in (r.get("levels") or {}).values())
        else:
            failed += 1
            if r.get("reason") in ("AI_NOT_CONFIGURED", "BUDGET_EXCEEDED", "AI_BUDGET_OR_CONFIG"):
                errors.append(r.get("message") or r.get("reason"))
                break
            errors.extend(r.get("errors") or [r.get("error") or r.get("reason") or ""])
        if done + failed >= limit:
            break
    return {"ok": True, "level": level, "analyzed": done, "failed": failed,
            "candidates": len(ids), "cost_usd": round(cost, 6),
            "errors": [e for e in errors if e][:10]}
