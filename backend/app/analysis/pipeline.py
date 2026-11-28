"""
pipeline.py —— 分层 AI 流水线（v0.2.2：L2 / L3 完全分离）

四层结构：
  L1 规则   去重 → 时间状态 → 内容类型/层级初判（零成本）
  L2 基础   **一次调用**：分类 + 中文标题 + 一句话摘要 + 关键事实
  L3 深度   七维评分 + 为什么重要 + 潜在影响 + 不确定性 + 原文依据（只对 S/A/B 候选）
  L4 简报   只基于已有分析，不重复读全文

v0.2.2 相比 v0.2.1 的关键变化：
1. **阶段状态独立**：`article_analysis_stage` 每个 (article_id, stage) 一行，
   各自记录 status / model / prompt_version / content_hash / tokens / credits / error，
   L2 失败不会污染 L3 的状态，反之亦然。
2. **缓存独立**：L2 与 L3 的缓存键分别是 (stage, content_hash, prompt_version, model)，
   换 L3 模型不会让 L2 结果失效。
3. **自动调度**：L2 队列按"价值优先级 + 未分析"选，L3 队列按"S/A/B 且 L2 已完成"选，
   不再出现"L2 跑完把状态改成 ANALYZED 导致 L3 永远选不到"的饥饿问题。
4. **AI 结果保护**：写入后置 articles.ai_verified=True 并锁定字段，
   后续规则重评估（reprocess / reassess）不会覆盖已验证的 AI 结论。
5. 每条调用都记 stage 与真实 credits（反代 usage.credit），用于成本报告。
"""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import session_scope
from ..models import (Article, ArticleAnalysis, ArticleAnalysisStage, Publisher)
from ..quality import value as value_mod
from ..services.settings_service import ai_runtime_config, get as get_setting
from . import prompts
from .client import (AiBudgetExceeded, AiCallError, AiNotConfigured, chat_json, redact)

STAGE_BASIC = 2
STAGE_DEEP = 3
DEEP_TIERS = ("S", "A", "B")          # 只有这些层级值得做 L3
AI_LOCKED_FIELDS = ("content_kind", "value_tier", "primary_domain", "secondary_domains",
                    "topic_tags", "global_importance", "domain_importance", "title_zh",
                    "summary_zh")


# ---------------------------------------------------------------- 阶段状态
def _stage_key(article_id: int, stage: int) -> tuple[int, int]:
    return article_id, stage


def get_stage(s, article_id: int, stage: int) -> ArticleAnalysisStage | None:
    return s.execute(select(ArticleAnalysisStage)
                     .where(ArticleAnalysisStage.article_id == article_id,
                            ArticleAnalysisStage.stage == stage)).scalars().first()


def _set_stage(article_id: int, stage: int, **fields) -> None:
    with session_scope() as s:
        row = get_stage(s, article_id, stage)
        if row is None:
            row = ArticleAnalysisStage(article_id=article_id, stage=stage, status="PENDING")
            s.add(row)
            s.flush()
        for k, v in fields.items():
            setattr(row, k, v)
        row.updated_at = datetime.now(timezone.utc)
        s.commit()


def stage_cache_valid(article, row: ArticleAnalysisStage | None, model: str) -> bool:
    """缓存是否可复用：status=DONE 且 content_hash / prompt_version / model 三者都一致"""
    if row is None or row.status != "DONE":
        return False
    if row.content_hash != (article.content_hash or ""):
        return False
    if (row.prompt_version or "") != prompts.PROMPT_VERSION:
        return False
    if (row.model or "") != model:
        return False
    return True


def stage_needed(article, row, stage: int, model: str) -> tuple[bool, str]:
    """返回 (是否需要跑, 原因)"""
    if article.extraction_status == "failed":
        return False, "正文提取失败，不调用模型"
    if stage_cache_valid(article, row, model):
        return False, "缓存命中（content_hash+prompt_version+model 均未变）"
    if row is not None and row.content_hash == (article.content_hash or "") and \
            row.status == "SKIPPED":
        return False, "该阶段已判定为跳过（%s）" % (row.error or "低价值")
    return True, "需要分析"


def _existing_analysis(s, article_id: int) -> ArticleAnalysis | None:
    return s.execute(select(ArticleAnalysis).where(ArticleAnalysis.article_id == article_id)
                     .order_by(ArticleAnalysis.analyzed_at.desc()).limit(1)).scalars().first()


# ---------------------------------------------------------------- 队列
def pick_l2_queue(limit: int = 10) -> list[int]:
    """L2 队列：未完成 L2 的文章，按价值优先级（S>A>B>C>U）+ 采集时间"""
    out: list[int] = []
    with session_scope() as s:
        rows = s.execute(
            select(Article, ArticleAnalysisStage)
            .outerjoin(ArticleAnalysisStage,
                       (ArticleAnalysisStage.article_id == Article.article_id)
                       & (ArticleAnalysisStage.stage == STAGE_BASIC))
            .where(Article.duplicate_of.is_(None))
            .where(Article.extraction_status != "failed")
            .order_by(Article.global_importance.desc().nullslast(),
                      Article.collected_at.desc())
            .limit(limit * 8)).all()
        for a, st in rows:
            if st is not None and st.status in ("DONE", "SKIPPED"):
                continue
            if st is not None and st.status == "RUNNING" and st.updated_at and \
                    (datetime.now(timezone.utc).replace(tzinfo=None)
                     - st.updated_at) < timedelta(minutes=10):
                continue      # 正在跑，别重复取
            out.append(a.article_id)
            if len(out) >= limit:
                break
    return out


def pick_l3_queue(limit: int = 10) -> list[int]:
    """L3 队列：L2 已完成 且 层级属于 S/A/B 且 L3 未完成"""
    out: list[int] = []
    with session_scope() as s:
        rows = s.execute(
            select(Article)
            .join(ArticleAnalysisStage,
                  (ArticleAnalysisStage.article_id == Article.article_id)
                  & (ArticleAnalysisStage.stage == STAGE_BASIC))
            .where(Article.duplicate_of.is_(None))
            .where(Article.extraction_status != "failed")
            .where(ArticleAnalysisStage.status == "DONE")
            .where(Article.value_tier.in_(DEEP_TIERS))
            .order_by(Article.global_importance.desc().nullslast(),
                      Article.published_at.desc().nullslast())
            .limit(limit * 8)).scalars().all()
        for a in rows:
            deep = get_stage(s, a.article_id, STAGE_DEEP)
            if deep is not None and deep.status in ("DONE", "SKIPPED"):
                continue
            if deep is not None and deep.status == "RUNNING" and deep.updated_at and \
                    (datetime.now(timezone.utc).replace(tzinfo=None)
                     - deep.updated_at) < timedelta(minutes=10):
                continue
            out.append(a.article_id)
            if len(out) >= limit:
                break
    return out


# ---------------------------------------------------------------- 分析入口
def analyze_article(article_id: int, level: int = STAGE_BASIC, *, force: bool = False) -> dict:
    """level=2 只跑基础层；level=3 会先确保 L2 完成再跑深度层"""
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED",
                "message": "未配置模型 API（IW_AI_API_KEY）"}
    if not cfg["enabled"]:
        return {"ok": False, "reason": "AI_DISABLED", "message": "AI 未启用（设置中关闭）"}

    result: dict = {"ok": True, "article_id": article_id, "stages": {}, "skipped": {},
                    "credits": 0.0, "errors": []}
    basic = _run_stage(article_id, STAGE_BASIC, cfg, force=force)
    result["stages"]["basic"] = basic
    if basic.get("skipped"):
        result["skipped"]["basic"] = basic.get("reason")
    if not basic.get("ok", True) and basic.get("fatal"):
        return {**result, "ok": False, **{k: basic[k] for k in ("reason", "message")
                                          if k in basic}}
    result["credits"] += basic.get("credits", 0.0)

    if level >= STAGE_DEEP:
        with session_scope() as s:
            a = s.get(Article, article_id)
            tier = (a.value_tier if a else None) or "U"
        if tier not in DEEP_TIERS and not force:
            _set_stage(article_id, STAGE_DEEP, status="SKIPPED",
                       error="层级 %s 不做深度分析（只有 S/A/B 值得）" % tier)
            result["skipped"]["deep"] = "层级 %s 不做深度分析" % tier
        else:
            deep = _run_stage(article_id, STAGE_DEEP, cfg, force=force)
            result["stages"]["deep"] = deep
            if deep.get("skipped"):
                result["skipped"]["deep"] = deep.get("reason")
            result["credits"] += deep.get("credits", 0.0)
            if not deep.get("ok", True) and deep.get("fatal"):
                return {**result, "ok": False,
                        **{k: deep[k] for k in ("reason", "message") if k in deep}}
    return result


def _run_stage(article_id: int, stage: int, cfg: dict, *, force: bool) -> dict:
    model = cfg["models"].get("classify" if stage == STAGE_BASIC else "score")
    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return {"ok": False, "fatal": True, "reason": "NOT_FOUND"}
        row = get_stage(s, article_id, stage)
        need, why = stage_needed(a, row, stage, model)
        if not need and not force:
            return {"ok": True, "skipped": True, "reason": why}
        _set_stage(article_id, stage, status="RUNNING",
                   attempts=(row.attempts if row else 0) + 1,
                   model=model, prompt_version=prompts.PROMPT_VERSION,
                   content_hash=a.content_hash or "")
        ctx = _build_ctx(s, a)

    system, user = (prompts.SYSTEM_BASIC, _basic_user(ctx)) if stage == STAGE_BASIC \
        else (prompts.SYSTEM_DEEP, _deep_user(ctx))
    try:
        r = chat_json("classify" if stage == STAGE_BASIC else "score", system, user,
                      article_id=article_id, model=model,
                      max_tokens=1500 if stage == STAGE_BASIC else 2200, stage=stage)
    except (AiNotConfigured, AiBudgetExceeded) as e:
        _set_stage(article_id, stage, status="PENDING", error=redact(str(e))[:400])
        return {"ok": False, "fatal": True,
                "reason": "BUDGET_OR_CONFIG" if "BUDGET" in type(e).__name__.upper()
                          else "AI_NOT_CONFIGURED", "message": str(e)}
    except (AiCallError, Exception) as e:  # noqa: BLE001
        msg = redact(str(e))[:400]
        _set_stage(article_id, stage, status="FAILED", error=msg)
        return {"ok": False, "fatal": False, "reason": "CALL_FAILED", "message": msg}

    if stage == STAGE_BASIC:
        _persist_basic(article_id, r)
    else:
        _persist_deep(article_id, r)
    _set_stage(article_id, stage, status="DONE", error=None,
               tokens_in=r["tokens_in"], tokens_out=r["tokens_out"],
               cost_usd=round(r["cost_usd"], 6), credits=round(r.get("credits", 0.0), 4),
               latency_ms=r["latency_ms"], model=r["model"],
               prompt_version=prompts.PROMPT_VERSION,
               content_hash=(_chash_of(article_id)))
    return {"ok": True, "model": r["model"], "tokens": r["tokens_in"] + r["tokens_out"],
            "credits": r.get("credits", 0.0), "cost_usd": round(r["cost_usd"], 6),
            "latency_ms": r["latency_ms"]}


def _chash_of(article_id: int) -> str:
    with session_scope() as s:
        a = s.get(Article, article_id)
        return (a.content_hash if a else "") or ""


def _build_ctx(s, a: Article) -> dict:
    cfg = ai_runtime_config()
    pub = s.get(Publisher, a.pub_id) if a.pub_id else None
    return {
        "title": (a.original_title or "")[:300],
        "publisher": (pub.name if pub else "未知机构"),
        "tier": a.source_tier or "未标注",
        "publisher_domain": a.publisher_domain or (pub.domain if pub else "未标注"),
        "pub_score": (pub.score if pub and pub.score is not None else "未评分"),
        "published": (a.published_at.strftime("%Y-%m-%d") if a.published_at else "未知"),
        "body": ((a.clean_content or "")[:cfg["max_input_chars"]] or "（正文缺失，仅有标题）"),
        "content_kind": value_mod.CONTENT_KINDS.get(a.content_kind or "", a.content_kind or "-"),
        "primary_domain": a.primary_domain or "-",
        "rule_tier": a.value_tier or "U",
        "url": a.original_url or "",
    }


def _basic_user(ctx: dict) -> str:
    return prompts.BASIC_USER.format(
        domains="、".join(prompts.DOMAINS),
        kinds="、".join("%s=%s" % (k, v) for k, v in value_mod.CONTENT_KINDS.items()),
        **ctx)


def _deep_user(ctx: dict) -> str:
    w = (get_setting("scoring_weights", {}) or {})
    g = lambda k, d: w.get(k, d)   # noqa: E731
    return prompts.DEEP_USER.format(w_impact=g("impact_scope", 20), w_novelty=g("novelty", 20),
                                    w_evidence=g("evidence_value", 15),
                                    w_long=g("long_term_impact", 15),
                                    w_unique=g("uniqueness", 10), w_time=g("timeliness", 10),
                                    w_rel=g("user_relevance", 10), **ctx)


# ---------------------------------------------------------------- 落库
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
        if dom in value_mod.DOMAINS_ALL:
            a.primary_domain = dom
            a.domain_method = "ai"
            try:
                a.domain_confidence = float(d.get("confidence") or 0.7)
            except (TypeError, ValueError):
                a.domain_confidence = 0.7
        sec = [x for x in (d.get("secondary_domains") or []) if x in value_mod.DOMAINS_ALL][:2]
        if sec:
            a.secondary_domains = ",".join(sec)
        kind = (str(d.get("content_kind") or "")).upper()
        if kind in value_mod.CONTENT_KINDS:
            a.content_kind = kind
        if d.get("topics"):
            a.topic_tags = ",".join(str(x) for x in d["topics"][:6])[:300]
        a.processing_status = "ANALYZED"
        a.ai_level = max(a.ai_level or 0, STAGE_BASIC)

        ex = _existing_analysis(s, article_id)
        if ex is None:
            ex = ArticleAnalysis(article_id=article_id)
            s.add(ex)
        ex.summary_one_line = d.get("summary_one_line")
        ex.key_facts = d.get("key_facts") or []
        ex.topics = d.get("topics") or []
        ex.category = a.primary_domain
        ex.content_kind = a.content_kind
        ex.classification_reason = (str(d.get("reason") or "")[:500]) or None
        ex.model = r["model"]
        ex.prompt_version = prompts.PROMPT_VERSION
        ex.content_hash = a.content_hash
        ex.analysis_level = max(ex.analysis_level or 0, STAGE_BASIC)
        ex.analyzed_at = datetime.now(timezone.utc)
        ex.tokens_in = (ex.tokens_in or 0) + r["tokens_in"]
        ex.tokens_out = (ex.tokens_out or 0) + r["tokens_out"]
        ex.cost_usd = round((ex.cost_usd or 0) + r["cost_usd"], 6)
        try:
            c = float(d.get("confidence") or 0)
            ex.confidence = c or ex.confidence
        except (TypeError, ValueError):
            pass
        _mark_ai_locked(a, fields=("primary_domain", "secondary_domains", "content_kind",
                                   "topic_tags", "title_zh", "summary_zh"))
        _reassess_tier_after_ai(s, a)


def _persist_deep(article_id: int, r: dict) -> None:
    d = (r.get("data") or {})
    w = (get_setting("scoring_weights", {}) or {})
    wsum = sum(w.get(k, dv) for k, dv in (("impact_scope", 20), ("novelty", 20),
                                          ("evidence_value", 15), ("long_term_impact", 15),
                                          ("uniqueness", 10), ("timeliness", 10),
                                          ("user_relevance", 10))) or 100

    def num(x):
        try:
            return float(x)
        except (TypeError, ValueError):
            return None

    with session_scope() as s:
        a = s.get(Article, article_id)
        if a is None:
            return
        ex = _existing_analysis(s, article_id)
        if ex is None:
            ex = ArticleAnalysis(article_id=article_id)
            s.add(ex)
            s.flush()
        subs = {k: num(d.get(k)) for k in ("impact_scope", "novelty", "evidence_value",
                                           "long_term_impact", "uniqueness", "timeliness",
                                           "user_relevance")}
        for k, v in subs.items():
            setattr(ex, k, v)
        ex.why_matters = d.get("why_matters")
        ex.potential_impact = d.get("potential_impact")
        ex.uncertainties = d.get("uncertainties")
        ex.evidence_quotes = d.get("evidence_quotes") or []
        ex.confidence = num(d.get("confidence")) or ex.confidence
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
            ex.importance_score = round(sum(subs[k] * w.get(k, 10) / wsum for k in subs), 1)
            a.global_importance = round(g, 1)
            a.domain_importance = round(dm, 1)
        sug = (str(d.get("value_tier_suggestion") or "")).upper()[:1]
        if sug in ("S", "A", "B", "C", "D", "U"):
            a.value_tier = sug
            ex.value_tier = sug
        a.assess_method = "rule+ai"
        a.ai_level = max(a.ai_level or 0, STAGE_DEEP)
        ex.analysis_level = max(ex.analysis_level or 0, STAGE_DEEP)
        ex.analyzed_at = datetime.now(timezone.utc)
        ex.model = r["model"]
        ex.prompt_version = prompts.PROMPT_VERSION
        ex.content_hash = a.content_hash
        ex.tokens_in = (ex.tokens_in or 0) + r["tokens_in"]
        ex.tokens_out = (ex.tokens_out or 0) + r["tokens_out"]
        ex.cost_usd = round((ex.cost_usd or 0) + r["cost_usd"], 6)
        _mark_ai_locked(a, fields=("value_tier", "global_importance", "domain_importance"))


def _mark_ai_locked(a: Article, *, fields) -> None:
    cur = set((a.ai_fields_locked or "").split(",")) - {""}
    cur.update(fields)
    a.ai_fields_locked = ",".join(sorted(cur))[:200]
    a.ai_verified = True
    a.ai_verified_at = datetime.now(timezone.utc)


def _reassess_tier_after_ai(s, a: Article) -> None:
    """AI 给了内容类型/领域后，用规则重算一次层级（AI 深度评分会再覆盖）"""
    from ..quality import assess_service
    pub = s.get(Publisher, a.pub_id) if a.pub_id else None
    fields = assess_service.assess_one(
        a, publisher_name=(pub.name if pub else None),
        publisher_type=(pub.type if pub else None),
        publisher_score=(pub.score if pub else None),
        publisher_domain=a.publisher_domain or (pub.domain if pub else None),
        channel_domain=a.channel_domain, collector=None, relation_group_size=1)
    fields.pop("_value_detail", None)
    locked = set((a.ai_fields_locked or "").split(",")) - {""}
    for k in ("value_tier", "global_importance", "domain_importance", "completeness",
              "rule_confidence", "time_state", "time_state_reason"):
        if k in fields and k not in locked:
            setattr(a, k, fields[k])


# ---------------------------------------------------------------- 批量
def analyze_batch(limit: int = 5, level: int = STAGE_BASIC) -> dict:
    cfg = ai_runtime_config()
    if not cfg["configured"] or not cfg["enabled"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED" if not cfg["configured"]
                else "AI_DISABLED",
                "message": "模型未配置或未启用，未执行任何 AI 分析"}
    return _run_queue(limit, level)


def _run_queue(limit: int, level: int) -> dict:
    ids = pick_l3_queue(limit) if level >= STAGE_DEEP else pick_l2_queue(limit)
    done = failed = skipped = 0
    credits = 0.0
    errors: list[str] = []
    for aid in ids:
        r = analyze_article(aid, level=level)
        credits += r.get("credits", 0.0)
        if not r.get("ok"):
            failed += 1
            msg = r.get("message") or (r.get("errors") or [""])[0]
            if msg:
                errors.append(msg[:160])
            if r.get("reason") in ("AI_NOT_CONFIGURED", "AI_DISABLED", "BUDGET_OR_CONFIG"):
                break
        elif r.get("skipped") and not r.get("stages"):
            skipped += 1
        else:
            done += 1
    return {"ok": True, "level": level, "analyzed": done, "failed": failed,
            "skipped": skipped, "candidates": len(ids),
            "credits": round(credits, 4), "errors": errors[:8]}


def auto_run(limit_l2: int = 6, limit_l3: int = 3) -> dict:
    """调度器入口：先补 L2，再对候选做 L3"""
    cfg = ai_runtime_config()
    if not cfg["configured"] or not cfg["enabled"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED" if not cfg["configured"]
                else "AI_DISABLED"}
    l2 = _run_queue(limit_l2, STAGE_BASIC)
    l3 = _run_queue(limit_l3, STAGE_DEEP)
    return {"ok": True, "l2": l2, "l3": l3,
            "credits": round(l2.get("credits", 0) + l3.get("credits", 0), 4)}


def queue_status() -> dict:
    """L2/L3 队列与阶段分布（用于状态页与验收）"""
    from sqlalchemy import func
    with session_scope() as s:
        def dist(stage: int) -> dict:
            rows = s.execute(select(ArticleAnalysisStage.status, func.count())
                             .where(ArticleAnalysisStage.stage == stage)
                             .group_by(ArticleAnalysisStage.status)).all()
            return {k: v for k, v in rows}
        l2_pending = len(pick_l2_queue(1000))
        l3_pending = len(pick_l3_queue(1000))
        return {
            "stage2": dist(STAGE_BASIC), "stage3": dist(STAGE_DEEP),
            "l2_queue": l2_pending, "l3_queue": l3_pending,
            "ai_verified": s.execute(select(func.count()).select_from(Article)
                                     .where(Article.ai_verified.is_(True))).scalar_one(),
            "ai_level2": s.execute(select(func.count()).select_from(Article)
                                   .where(Article.ai_level == 2)).scalar_one(),
            "ai_level3": s.execute(select(func.count()).select_from(Article)
                                   .where(Article.ai_level == 3)).scalar_one(),
            "models": ai_runtime_config()["models"],
        }
