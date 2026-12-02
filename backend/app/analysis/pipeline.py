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

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.orm import aliased

from ..db import session_scope
from ..models import (Article, ArticleAnalysis, ArticleAnalysisStage, Publisher,
                      TopicMatch, UserArticleState)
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
STALE_RUNNING_MIN = 15          # RUNNING 超过这么久没更新，视为僵死可重取
BACKFILL_DAYS = 30              # 默认值；实际以配置 ai.backfill_days 为准（见 backfill_days()）


def backfill_days() -> int:
    """历史补采排队窗口（天）—— 读用户配置，不再写死（任务书 4.4）"""
    try:
        v = int(ai_runtime_config().get("backfill_days", BACKFILL_DAYS))
    except (TypeError, ValueError):
        v = BACKFILL_DAYS
    return max(0, v)
TIER_RANK = {"S": 0, "A": 1, "B": 2, "C": 3, "U": 4, "D": 6}
FRESH_RANK = {"NEW": 0, "UPDATED": 1, "UNKNOWN_DATE": 3, "FUTURE_DATE": 4, "BACKFILL": 5}


def _cache_valid_cond(S, model: str, prompt_version: str):
    """该阶段"缓存仍然有效"的 SQL 条件（内容哈希 / 提示词版本 / 模型 三者都未变）"""
    return and_(
        S.id.isnot(None),
        S.status == "DONE",
        func.coalesce(S.content_hash, "") == func.coalesce(Article.content_hash, ""),
        func.coalesce(S.prompt_version, "") == prompt_version,
        func.coalesce(S.model, "") == model,
    )


def _needs_work_cond(S, model: str, prompt_version: str, *, stage: int):
    """该阶段"需要（重新）处理"的 SQL 条件 —— 关键：在 SQL 里就排除掉缓存仍有效的任务

    v0.2.2 的缺陷：先在 SQL 里取 limit*8 行、再在 Python 里丢掉 DONE 的行。
    一旦排序靠前的位置被"已完成"的文章占住，队列就会变短甚至为空 ——
    这正是"队列饥饿"：有待分析的文章，但队列返回 0 条。
    """
    stale_cut = datetime.now(timezone.utc).replace(tzinfo=None) - \
        timedelta(minutes=STALE_RUNNING_MIN)
    cache_ok = _cache_valid_cond(S, model, prompt_version)
    conds = [
        S.id.is_(None),                                     # 从未分析
        S.status.in_(("PENDING", "FAILED")),                 # 待处理 / 上次失败
        and_(S.status == "RUNNING", or_(S.updated_at.is_(None), S.updated_at < stale_cut)),
        and_(S.status == "DONE", ~cache_ok),                 # 内容/模型/提示词变了 → 失效重跑
        and_(S.status == "SKIPPED", ~cache_ok),              # 跳过理由可能已不成立
    ]
    if stage == STAGE_DEEP:
        # L3 因"层级不够"被跳过的，若现在层级够（S/A/B）就必须重新纳入
        conds.append(and_(S.status == "SKIPPED", Article.value_tier.in_(DEEP_TIERS)))
    return or_(*conds)


def _priority_clause():
    """优先级：用户关注 > 近期发布 > 高价值层级 > 发布时间新

    这样即使队列很长，也会先把"最近发生、用户关心、值得读"的处理掉，
    而不是无差别地从前到后扫历史补采。
    """
    topic_hit = select(TopicMatch.id).where(TopicMatch.article_id == Article.article_id).exists()
    starred = select(UserArticleState.article_id).where(
        UserArticleState.article_id == Article.article_id,
        UserArticleState.starred.is_(True)).exists()
    fresh = case(FRESH_RANK, value=Article.time_state, else_=2)
    tier = case(TIER_RANK, value=Article.value_tier, else_=5)
    return [
        case((or_(topic_hit, starred), 0), else_=1),   # 用户关注/收藏优先
        fresh,                                          # NEW/UPDATED 优先于补采
        tier,                                           # S>A>B>C>U>D
        Article.published_at.desc().nullslast(),
        Article.collected_at.desc(),
    ]


def _backfill_guard():
    """历史补采保护：太旧的内容默认不排队（除非用户收藏过或命中关注主题）"""
    from ..models import TopicMatch, UserArticleState
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=backfill_days())
    topic_hit = select(TopicMatch.id).where(TopicMatch.article_id == Article.article_id).exists()
    starred = select(UserArticleState.article_id).where(
        UserArticleState.article_id == Article.article_id,
        UserArticleState.starred.is_(True)).exists()
    return or_(
        Article.time_state.is_(None),
        Article.time_state != "BACKFILL",
        Article.published_at.is_(None),
        Article.published_at >= cutoff,
        topic_hit,
        starred,
    )


def _base_queue_query(stage: int, model: str, prompt_version: str):
    S = aliased(ArticleAnalysisStage)
    cond = _needs_work_cond(S, model, prompt_version, stage=stage)
    q = (select(Article.article_id)
         .outerjoin(S, and_(S.article_id == Article.article_id, S.stage == stage))
         .where(Article.duplicate_of.is_(None))
         .where(Article.extraction_status != "failed")
         .where(cond)
         .where(_backfill_guard()))
    if stage == STAGE_DEEP:
        # 深度分析的前提：该文章的 L2 已经跑完（不论 L2 缓存是否最新）
        l2_done = select(ArticleAnalysisStage.id).where(
            ArticleAnalysisStage.article_id == Article.article_id,
            ArticleAnalysisStage.stage == STAGE_BASIC,
            ArticleAnalysisStage.status == "DONE").exists()
        q = q.where(Article.value_tier.in_(DEEP_TIERS)).where(l2_done)
    return q, S


def _pick_queue(stage: int, limit: int, *, model: str | None = None,
                prompt_version: str | None = None) -> list[int]:
    cfg = ai_runtime_config()
    model = model or cfg["models"].get("classify" if stage == STAGE_BASIC else "score")
    prompt_version = prompt_version or prompts.PROMPT_VERSION
    if not model:
        return []
    with session_scope() as s:
        q, _S = _base_queue_query(stage, model, prompt_version)
        q = q.order_by(*_priority_clause()).limit(max(1, limit))
        return [r for r in s.execute(q).scalars().all()]


def pick_l2_queue(limit: int = 10, **kw) -> list[int]:
    """L2 队列：SQL 层排除缓存有效者，再按优先级排序取前 N"""
    return _pick_queue(STAGE_BASIC, limit, **kw)


def pick_l3_queue(limit: int = 10, **kw) -> list[int]:
    """L3 队列：L2 已完成 + 层级 S/A/B + L3 缓存失效（或未做）"""
    return _pick_queue(STAGE_DEEP, limit, **kw)


def count_queue(stage: int, *, model: str | None = None,
                prompt_version: str | None = None) -> int:
    """队列真实长度（SQL COUNT，不受 limit 影响）"""
    cfg = ai_runtime_config()
    model = model or cfg["models"].get("classify" if stage == STAGE_BASIC else "score")
    prompt_version = prompt_version or prompts.PROMPT_VERSION
    if not model:
        return 0
    with session_scope() as s:
        q, _S = _base_queue_query(stage, model, prompt_version)
        sub = q.subquery()
        return int(s.execute(select(func.count()).select_from(sub)).scalar_one())


def stale_stage_ids(stage: int, limit: int = 50, **kw) -> list[int]:
    """缓存已失效（内容/模型/提示词变化）需要重跑的文章 —— 任务 2 的显式入口"""
    return _pick_queue(stage, limit, **kw)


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

    # v0.2.3：任务的成败由"阶段结果"决定，不能一律 ok=True
    #（v0.2.2 里 CALL_FAILED 是非致命错误，于是 analyze_article 仍返回 ok=True，
    #  调用方把失败当成了成功 —— 队列计数与成功率都被高估）
    stage_results = [v for v in result["stages"].values()]
    ran = [v for v in stage_results if not v.get("skipped")]
    ok_stages = [v for v in ran if v.get("ok")]
    failed_stages = [v for v in ran if not v.get("ok")]
    result["ran_stages"] = len(ran)
    result["failed_stages"] = len(failed_stages)
    result["stage_errors"] = [v.get("message") or v.get("reason") or ""
                              for v in failed_stages]
    result["did_work"] = bool(ok_stages)
    if failed_stages and not ok_stages:
        result["ok"] = False
        result["reason"] = failed_stages[0].get("reason") or "CALL_FAILED"
        result["message"] = failed_stages[0].get("message")
    elif failed_stages:
        # 部分成功：本层失败但另一层成功 → 记为 ok，但把错误带出来，便于统计"部分失败"
        result["ok"] = True
        result["partial_failure"] = True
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
        # 哈希在建 RUNNING 时就固定下来：分析期间正文若被更新，
        # 这条 DONE 记录仍然对应"分析时的那份正文"，下次会因哈希不一致而重跑（不会误判缓存命中）
        started_hash = a.content_hash or ""
        _set_stage(article_id, stage, status="RUNNING",
                   attempts=(row.attempts if row else 0) + 1,
                   model=model, prompt_version=prompts.PROMPT_VERSION,
                   content_hash=started_hash)
        ctx = _build_ctx(s, a)

    system, user = (prompts.SYSTEM_BASIC, _basic_user(ctx)) if stage == STAGE_BASIC \
        else (prompts.SYSTEM_DEEP, _deep_user(ctx))
    try:
        r = chat_json("classify" if stage == STAGE_BASIC else "score", system, user,
                      article_id=article_id, model=model,
                      max_tokens=1800 if stage == STAGE_BASIC else 3500, stage=stage)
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
               content_hash=started_hash)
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
        if d.get("source_type") or d.get("material_role"):
            from ..material_evidence import record_model_role_candidate
            a.source_metadata = record_model_role_candidate(
                a.source_metadata if isinstance(a.source_metadata, dict) else {},
                suggested_source_type=str(d.get("source_type") or "") or None,
                suggested_role=str(d.get("material_role") or "") or None,
                source="analysis_l2_basic",
                reason="模型基础分析候选建议（不可自动覆盖文章级证据角色）",
            )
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
        _sync_analysis_cost_from_stages(s, article_id, ex)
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
        _sync_analysis_cost_from_stages(s, article_id, ex)
        _mark_ai_locked(a, fields=("value_tier", "global_importance", "domain_importance"))


def _sync_analysis_cost_from_stages(s, article_id: int, ex: ArticleAnalysis) -> None:
    """把 article_analysis 上的 tokens/cost 与"阶段表当前值"对齐（不是累加）

    v0.2.2 用 `+=` 累加，同一篇文章重跑一次就把花费记两遍。
    现在以 article_analysis_stage 的 DONE 记录为准求和 —— 重跑只会覆盖，不会翻倍。
    """
    rows = s.execute(select(ArticleAnalysisStage)
                     .where(ArticleAnalysisStage.article_id == article_id,
                            ArticleAnalysisStage.status == "DONE")).scalars().all()
    ex.tokens_in = sum(int(x.tokens_in or 0) for x in rows)
    ex.tokens_out = sum(int(x.tokens_out or 0) for x in rows)
    ex.cost_usd = round(sum(float(x.cost_usd or 0.0) for x in rows), 6)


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
    """跑一批队列。计数口径（v0.2.3 修正）：

      analyzed : 本次真的完成并落库的分析（至少一个阶段 DONE）
      failed   : 尝试了但失败了（不会被算进 analyzed）
      skipped  : 取到但发现无需处理（缓存命中/层级不够）
    """
    started = time.time()
    ids = pick_l3_queue(limit) if level >= STAGE_DEEP else pick_l2_queue(limit)
    if not ids and level >= STAGE_DEEP:
        ids = pick_l2_queue(limit)      # L3 没东西可做时，把预算用在补 L2 上
    analyzed = failed = skipped = partial = 0
    credits = 0.0
    errors: list[dict] = []
    per_stage = {"2": {"ok": 0, "fail": 0}, "3": {"ok": 0, "fail": 0}}
    for aid in ids:
        r = analyze_article(aid, level=level)
        credits += r.get("credits", 0.0)
        for name, st in (r.get("stages") or {}).items():
            key = "2" if name == "basic" else "3"
            if st.get("skipped"):
                continue
            per_stage[key]["ok" if st.get("ok") else "fail"] += 1
        if not r.get("ok"):
            failed += 1
            msg = r.get("message") or (r.get("errors") or [""])[0] or r.get("reason") or ""
            if msg:
                errors.append({"article_id": aid, "reason": r.get("reason"),
                               "message": str(msg)[:200]})
            if r.get("reason") in ("AI_NOT_CONFIGURED", "AI_DISABLED", "BUDGET_OR_CONFIG"):
                break
        elif r.get("did_work"):
            # 真的跑了至少一个阶段并成功落库
            analyzed += 1
            if r.get("partial_failure"):
                partial += 1
        else:
            # 取到了但什么都不用做（缓存命中 / 层级不够 / 已跳过）
            skipped += 1
    elapsed = max(0.001, time.time() - started)
    return {"ok": True, "level": level, "analyzed": analyzed, "failed": failed,
            "skipped": skipped, "partial": partial, "candidates": len(ids),
            "credits": round(credits, 4), "errors": errors[:8],
            "elapsed_s": round(elapsed, 1),
            "rate_per_min": round(60.0 * (analyzed + failed) / elapsed, 2),
            "per_stage": per_stage,
            "success_rate_pct": (round(100.0 * analyzed / (analyzed + failed), 1)
                                 if (analyzed + failed) else None)}


def release_stale_running(minutes: int | None = None) -> int:
    """把僵死的 RUNNING 阶段记录放回 PENDING

    进程被强杀/崩溃时，stage 记录会停在 RUNNING；v0.2.2 的队列会跳过"10 分钟内更新过"
    的 RUNNING 行，于是这些文章在窗口期内永远进不了队列 —— 表现为"队列里有活但不动"。
    每次调度开始前调用一次即可自愈。
    """
    minutes = STALE_RUNNING_MIN if minutes is None else minutes
    cutoff = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(minutes=minutes)
    released = 0
    with session_scope() as s:
        rows = s.execute(select(ArticleAnalysisStage).where(
            ArticleAnalysisStage.status == "RUNNING")).scalars().all()
        for r in rows:
            if r.updated_at is None or r.updated_at < cutoff:
                r.status = "PENDING"
                r.error = "RUNNING 超时（>%d 分钟未更新），已回收" % minutes
                r.updated_at = datetime.now(timezone.utc)
                released += 1
        if released:
            s.commit()
    return released


def auto_run(limit_l2: int = 6, limit_l3: int = 3) -> dict:
    """调度器入口：先补 L2，再对候选做 L3"""
    cfg = ai_runtime_config()
    if not cfg["configured"] or not cfg["enabled"]:
        return {"ok": False, "reason": "AI_NOT_CONFIGURED" if not cfg["configured"]
                else "AI_DISABLED"}
    released = release_stale_running()
    if not pick_l2_queue(1) and not pick_l3_queue(1):
        released += release_stale_running(0)      # 队列空时再激进回收一次
    l2 = _run_queue(limit_l2, STAGE_BASIC)
    l3 = _run_queue(limit_l3, STAGE_DEEP)
    return {"ok": True, "l2": l2, "l3": l3, "released_running": released,
            "credits": round(l2.get("credits", 0) + l3.get("credits", 0), 4)}


def queue_status(include_history: bool = True) -> dict:
    """队列/速率/成功率/失败原因（供状态页与验收）—— 全部来自真实查询与调用日志"""
    from datetime import timedelta as _td

    from ..models import AiUsageLog
    cfg = ai_runtime_config()
    model_basic = cfg["models"].get("classify")
    model_deep = cfg["models"].get("score")
    with session_scope() as s:
        def dist(stage: int) -> dict:
            rows = s.execute(select(ArticleAnalysisStage.status, func.count())
                             .where(ArticleAnalysisStage.stage == stage)
                             .group_by(ArticleAnalysisStage.status)).all()
            return {k: v for k, v in rows}

        stage2, stage3 = dist(STAGE_BASIC), dist(STAGE_DEEP)
        l2_q = count_queue(STAGE_BASIC, model=model_basic)
        l3_q = count_queue(STAGE_DEEP, model=model_deep)

        # 缓存失效（需要重跑）的条数：内容/模型/提示词变化
        stale2 = count_queue(STAGE_BASIC, model="__none__", prompt_version="__none__")
        stale3 = count_queue(STAGE_DEEP, model="__none__", prompt_version="__none__")

        ai_verified = s.execute(select(func.count()).select_from(Article)
                                .where(Article.ai_verified.is_(True))).scalar_one()
        lv2 = s.execute(select(func.count()).select_from(Article)
                        .where(Article.ai_level == 2)).scalar_one()
        lv3 = s.execute(select(func.count()).select_from(Article)
                        .where(Article.ai_level == 3)).scalar_one()
        total_articles = s.execute(select(func.count()).select_from(Article)).scalar_one()

        history = {}
        if include_history:
            since = datetime.now(timezone.utc).replace(tzinfo=None) - _td(hours=24)
            rows = s.execute(
                select(AiUsageLog.ok, func.count(), func.coalesce(func.sum(AiUsageLog.credits), 0.0),
                       func.coalesce(func.sum(AiUsageLog.latency_ms), 0))
                .where(AiUsageLog.called_at >= since)
                .group_by(AiUsageLog.ok)).all()
            ok_c = sum(r[1] for r in rows if r[0])
            bad_c = sum(r[1] for r in rows if not r[0])
            credits_24 = round(sum(r[2] for r in rows), 4)
            lat_sum = sum(r[3] for r in rows)
            history = {"calls_24h": ok_c + bad_c, "ok_24h": ok_c, "failed_24h": bad_c,
                       "credits_24h": credits_24,
                       "avg_latency_ms_24h": int(lat_sum / max(1, ok_c + bad_c)),
                       "success_rate_24h_pct": (round(100.0 * ok_c / (ok_c + bad_c), 1)
                                                if (ok_c + bad_c) else None)}
            # 失败原因 Top5（按错误前缀归类）
            fails = s.execute(select(AiUsageLog.error).where(
                AiUsageLog.called_at >= since, AiUsageLog.ok.is_(False))
                .order_by(AiUsageLog.id.desc()).limit(300)).scalars().all()
            buckets: dict[str, int] = {}
            for err in fails:
                e = (err or "unknown").lower()
                if "空输出" in e or "empty" in e:
                    k = "空输出（推理 token 吃满预算）"
                elif "不是合法 json" in e or "json" in e:
                    k = "输出被截断/非法 JSON"
                elif "http 429" in e or "限流" in e:
                    k = "限流 429"
                elif "http 4" in e or "http 5" in e:
                    k = "服务端 HTTP 错误"
                elif "timeout" in e or "timed out" in e:
                    k = "超时"
                elif "鉴权" in e or "401" in e:
                    k = "鉴权失败"
                else:
                    k = "其他"
                buckets[k] = buckets.get(k, 0) + 1
            history["failure_reasons"] = sorted(buckets.items(), key=lambda x: -x[1])[:5]

        # 处理速率时间序列：最近 3 小时，每 10 分钟一个桶（调用次数/成功/失败/credits）
        series = []
        base = datetime.now(timezone.utc).replace(tzinfo=None, second=0, microsecond=0)
        for i in range(17, -1, -1):
            b_end = base - _td(minutes=10 * i)
            b_start = b_end - _td(minutes=10)
            row = s.execute(
                select(func.count(),
                       func.coalesce(func.sum(case((AiUsageLog.ok.is_(True), 1), else_=0)), 0),
                       func.coalesce(func.sum(AiUsageLog.credits), 0.0))
                .where(AiUsageLog.called_at >= b_start, AiUsageLog.called_at < b_end)).one()
            series.append({"t": b_start.strftime("%H:%M"), "calls": int(row[0] or 0),
                           "ok": int(row[1] or 0), "credits": round(float(row[2] or 0), 3)})
        hour_ago = datetime.now(timezone.utc).replace(tzinfo=None) - _td(hours=1)
        done_1h = s.execute(select(func.count()).select_from(ArticleAnalysisStage)
                            .where(ArticleAnalysisStage.status == "DONE",
                                   ArticleAnalysisStage.updated_at >= hour_ago)).scalar_one()

        return {
            "stage2": stage2, "stage3": stage3,
            "l2_queue": l2_q, "l3_queue": l3_q,
            "queue_total": l2_q + l3_q,
            "stale_cache_l2": stale2, "stale_cache_l3": stale3,
            "ai_verified": ai_verified, "ai_level2": lv2, "ai_level3": lv3,
            "articles_total": total_articles,
            "coverage_pct": round(100.0 * ai_verified / total_articles, 1) if total_articles else 0.0,
            "throughput_per_hour": done_1h,
            "rate_series_10min": series,
            "backfill_days_guard": backfill_days(),
            "prompt_version": prompts.PROMPT_VERSION,
            "models": cfg["models"],
            "history": history,
        }
