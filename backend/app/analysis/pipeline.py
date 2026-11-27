"""
pipeline.py —— AI 处理流水线（分类 → 翻译 → 摘要 → 评分）

成本策略（任务书 §14）：
1. 只处理 processing_status='NEW' 且通过规则初筛（FILTERED 的不分析）的条目；
2. 优先分析：核心信源(P0/P1) > 用户主题命中 > 高等级(L1/L2) > 更新时间新；
3. 已有分析且正文未变（content_hash 相同）的条目跳过；
4. 单次批量有限额（默认 5），避免一次烧掉预算；
5. 输入按 ai_max_input_chars 截断；
6. 失败不影响原文保存，只在 processing_status 标记 FAILED 并记录原因。

重要：没有配置模型时，本模块**什么都不做**，条目保持 NEW 状态，前端显示"待分析"。
绝不生成占位假摘要。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select

from ..db import session_scope
from ..models import Article, ArticleAnalysis
from ..services.settings_service import ai_runtime_config, get as get_setting
from . import prompts
from .client import AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json, redact


def _priority_articles(limit: int, only_ids: list[int] | None = None) -> list[int]:
    with session_scope() as s:
        q = (select(Article)
             .where(Article.processing_status.in_(("NEW", "FAILED")))
             .where(Article.duplicate_of.is_(None))
             .order_by(Article.source_tier.asc(), Article.published_at.desc().nullslast(),
                       Article.collected_at.desc())
             .limit(limit * 4))
        rows = list(s.execute(q).scalars())
        if only_ids:
            want = set(only_ids)
            rows = [r for r in rows if r.article_id in want] or rows
        # 已有分析且**正文指纹未变** → 跳过；正文变了（或从未分析）→ 重新分析
        out = []
        for a in rows:
            ex = s.execute(select(ArticleAnalysis)
                           .where(ArticleAnalysis.article_id == a.article_id)
                           .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
            already_analyzed_same_content = (
                ex is not None
                and ex.model
                and a.content_hash
                and ex.content_hash == a.content_hash
            )
            if already_analyzed_same_content:
                continue
            out.append(a.article_id)
            if len(out) >= limit:
                break
        return out


def _publisher_info(s, pub_id: str | None) -> tuple[str, str | None, float | None]:
    if not pub_id:
        return "未知机构", None, None
    from ..models import Publisher
    p = s.get(Publisher, pub_id)
    if not p:
        return "未知机构", None, None
    return p.name or "未知机构", p.tier_top, p.score


def analyze_article(article_id: int, tasks: tuple[str, ...] = ("classify", "translate",
                                                               "summary", "score")) -> dict:
    """对单条信息执行指定 AI 任务，返回执行结果（含错误原因，不抛异常）"""
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置模型 API，跳过 AI 分析（原文已保存）"}
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "reason": "NOT_FOUND"}
        pub_name, tier_top, pub_score = _publisher_info(s, a.pub_id)
        body = (a.clean_content or "")[:cfg["max_input_chars"]]
        ctx = {
            "title": (a.original_title or "")[:300],
            "publisher": pub_name,
            "tier": a.source_tier or tier_top or "未标注",
            "published": a.published_at.strftime("%Y-%m-%d %H:%M") if a.published_at else "未知",
            "body": body or "（正文缺失，仅有标题）",
            "pub_score": pub_score if pub_score is not None else "未评分",
            "content_hash": a.content_hash,
            "search_text": ((a.original_title or "") + " " + (body or ""))[:2000],
        }

    weights = (get_setting("scoring_weights", {}) or {})
    w = {k: weights.get(k, d) for k, d in (("impact_scope", 20), ("novelty", 20),
                                           ("evidence_value", 15), ("long_term_impact", 15),
                                           ("uniqueness", 10), ("timeliness", 10),
                                           ("user_relevance", 10))}
    wsum = sum(w.values()) or 100

    results: dict = {"ok": True, "tasks": {}, "errors": []}
    for task in tasks:
        try:
            if task == "classify":
                r = chat_json("classify", prompts.SYSTEM_CLASSIFY,
                              prompts.CLASSIFY_USER.format(
                                  domains="、".join(prompts.DOMAINS),
                                  types="、".join(prompts.CONTENT_TYPES), **ctx),
                              article_id=article_id, max_tokens=500)
            elif task == "translate":
                r = chat_json("translate", prompts.SYSTEM_TRANSLATE,
                              prompts.TRANSLATE_USER.format(**ctx),
                              article_id=article_id, max_tokens=300)
            elif task == "summary":
                r = chat_json("summary", prompts.SYSTEM_SUMMARY,
                              prompts.SUMMARY_USER.format(**ctx),
                              article_id=article_id, max_tokens=1200)
            elif task == "score":
                r = chat_json("score", prompts.SYSTEM_SCORE,
                              prompts.SCORE_USER.format(w_impact=w["impact_scope"],
                                                        w_novelty=w["novelty"],
                                                        w_evidence=w["evidence_value"],
                                                        w_long=w["long_term_impact"],
                                                        w_unique=w["uniqueness"],
                                                        w_time=w["timeliness"],
                                                        w_rel=w["user_relevance"], **ctx),
                              article_id=article_id, max_tokens=700)
            else:
                results["errors"].append("未知任务：%s" % task)
                continue
            results["tasks"][task] = {"data": r["data"], "model": r["model"],
                                      "tokens_in": r["tokens_in"],
                                      "tokens_out": r["tokens_out"],
                                      "cost_usd": r["cost_usd"]}
        except AiNotConfigured as e:
            return {"ok": False, "reason": "AI_NOT_CONFIGURED", "message": str(e)}
        except AiBudgetExceeded as e:
            return {"ok": False, "reason": "BUDGET_EXCEEDED", "message": str(e)}
        except (AiCallError, Exception) as e:  # noqa: BLE001
            results["errors"].append("%s: %s" % (task, redact(str(e))[:200]))

    if not results["tasks"]:
        with session_scope() as s:
            a = s.get(Article, article_id)
            if a:
                a.processing_status = "FAILED"
        return {"ok": False, "reason": "ALL_FAILED", "errors": results["errors"]}

    _persist(article_id, results, w, wsum, ctx["content_hash"])
    return results


def _persist(article_id: int, results: dict, w: dict, wsum: int,
             chash: str | None) -> None:
    d_c = (results["tasks"].get("classify") or {}).get("data") or {}
    d_t = (results["tasks"].get("translate") or {}).get("data") or {}
    d_s = (results["tasks"].get("summary") or {}).get("data") or {}
    d_sc = (results["tasks"].get("score") or {}).get("data") or {}
    models = {k: v["model"] for k, v in results["tasks"].items()}
    tin = sum(v["tokens_in"] for v in results["tasks"].values())
    tout = sum(v["tokens_out"] for v in results["tasks"].values())
    cost = round(sum(v["cost_usd"] for v in results["tasks"].values()), 6)

    def _num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    subs = {k: _num(d_sc.get(k)) for k in ("impact_scope", "novelty", "evidence_value",
                                           "long_term_impact", "uniqueness", "timeliness",
                                           "user_relevance")}
    score = None
    if all(v is not None for v in subs.values()):
        score = round(sum((subs[k] or 0) * w[k] / wsum for k in subs), 1)

    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return
        if d_t.get("title_zh"):
            a.title_zh = str(d_t["title_zh"])[:800]
        if d_s.get("summary_one_line"):
            a.summary_zh = str(d_s["summary_one_line"])[:1000]
        if d_c.get("primary_domain"):
            a.primary_domain = str(d_c["primary_domain"])[:60]
        if d_c.get("secondary_domains"):
            a.secondary_domains = ",".join(str(x) for x in d_c["secondary_domains"][:3])[:300]
        if d_c.get("content_kind"):
            a.content_type = str(d_c["content_kind"])[:40]
        a.processing_status = "ANALYZED"

        old = s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                        .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()
        if old is not None:
            s.delete(old)
            s.flush()
        an = ArticleAnalysis(
            article_id=article_id,
            summary_one_line=d_s.get("summary_one_line"),
            key_facts=d_s.get("key_facts") or [],
            key_numbers=d_s.get("key_numbers") or [],
            entities=d_s.get("entities") or [],
            why_matters=d_s.get("why_matters"),
            potential_impact=d_s.get("potential_impact"),
            uncertainties=d_s.get("uncertainties"),
            evidence_quotes=d_s.get("evidence_quotes") or [],
            impact_scope=subs["impact_scope"], novelty=subs["novelty"],
            evidence_value=subs["evidence_value"], long_term_impact=subs["long_term_impact"],
            uniqueness=subs["uniqueness"], timeliness=subs["timeliness"],
            user_relevance=subs["user_relevance"], importance_score=score,
            score_reason=d_sc.get("reason"),
            confidence=_num(d_sc.get("confidence")),
            needs_verification=bool(d_sc.get("needs_verification")),
            category=d_c.get("primary_domain"), subcategory=d_c.get("content_kind"),
            topics=d_c.get("topics") or [], content_kind=d_c.get("content_kind"),
            classification_reason=d_c.get("reason"),
            model=",".join(sorted(set(str(m) for m in models.values())))[:80],
            prompt_version=prompts.PROMPT_VERSION,
            content_hash=chash,
            analyzed_at=datetime.now(timezone.utc),
            tokens_in=tin, tokens_out=tout, cost_usd=cost,
        )
        s.add(an)
        try:
            from ..internal.schema import fts_sync
            fts_sync(a.article_id, a.original_title or "", a.title_zh or "",
                     a.summary_zh or "", a.clean_content or "")
        except Exception:  # noqa: BLE001
            pass


def analyze_batch(limit: int = 5, tasks: tuple[str, ...] | None = None) -> dict:
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置 IW_AI_API_KEY，未执行任何 AI 分析"}
    ids = _priority_articles(limit)
    tasks = tasks or ("classify", "translate", "summary", "score")
    done, failed, errors = 0, 0, []
    for aid in ids:
        r = analyze_article(aid, tasks)
        if r.get("ok"):
            done += 1
        else:
            failed += 1
            if r.get("reason") in ("AI_NOT_CONFIGURED", "BUDGET_EXCEEDED"):
                errors.append(r.get("message"))
                break
            errors.extend(r.get("errors") or [r.get("message") or r.get("reason")])
    return {"ok": True, "analyzed": done, "failed": failed, "candidates": len(ids),
            "errors": errors[:10]}
