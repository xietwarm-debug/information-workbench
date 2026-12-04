"""settings_service.py —— 运行时设置（数据库持久化，覆盖 .env 中的只读默认值）"""
from __future__ import annotations

import json
import re

from ..analysis.protocols import BASES, CREDENTIALS, TASKS, credentials, local_service, validate_base
from ..db import raw_connect
from ..internal.schema import DEFAULT_SETTINGS

SECRET_KEYS = {"api_key"}


def get_all() -> dict:
    con = raw_connect()
    try:
        rows = con.execute("SELECT key,value FROM app_settings").fetchall()
    finally:
        con.close()
    out = {}
    for r in rows:
        try:
            out[r["key"]] = json.loads(r["value"])
        except (TypeError, json.JSONDecodeError):
            out[r["key"]] = r["value"]
    for k, v in DEFAULT_SETTINGS.items():
        out.setdefault(k, v)
    return out


def get(key: str, default=None):
    allv = get_all()
    return allv.get(key, default)


def validate_connection(value: dict) -> dict:
    if not isinstance(value, dict) or set(value) - {"protocol", "base_url", "models", "json_mode", "default_model"}:
        raise ValueError("模型连接只接受协议、服务地址、任务模型与 JSON 模式")
    protocol = value.get("protocol")
    if not isinstance(protocol, str) or protocol not in BASES:
        raise ValueError("请选择有效的模型协议")
    base = validate_base(value.get("base_url"))
    suffixes = {"chat": "/chat/completions", "responses": "/responses", "ollama": "/api/chat",
                "anthropic": "/messages"}
    if protocol == "gemini":
        base = re.sub(r"/models/[^/]+:generateContent$", "", base)
    else:
        base = base.removesuffix(suffixes[protocol])
    models = value.get("models")
    if not isinstance(models, dict) or set(models) != set(TASKS):
        raise ValueError("请为五项任务指定模型")
    default = value.get("default_model", models["classify"])
    if any(not isinstance(v, str) or not v.strip() or len(v) > 256 or
           any(ord(ch) < 32 for ch in v) for v in [default, *models.values()]):
        raise ValueError("请输入有效的模型标识")
    mode = value.get("json_mode", "auto")
    if mode not in ("auto", "on", "off"):
        raise ValueError("JSON 模式无效")
    return {"default_model": default.strip(), "protocol": protocol, "base_url": base, "models": {k: v.strip() for k, v in models.items()},
            "json_mode": mode}


def set_many(values: dict) -> dict:
    con = raw_connect()
    try:
        con.execute("BEGIN IMMEDIATE")
        for k, v in values.items():
            if k == "ai":
                row = con.execute("SELECT value FROM app_settings WHERE key='ai'").fetchone()
                v = {**(json.loads(row[0]) if row else DEFAULT_SETTINGS["ai"]), **v}
            con.execute("INSERT INTO app_settings(key,value,updated_at) VALUES(?,?,datetime('now')) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                        "updated_at=excluded.updated_at",
                        (k, json.dumps(v, ensure_ascii=False)))
        con.commit()
    finally:
        con.close()
    return get_all()


def ai_runtime_config() -> dict:
    """合并 .env（密钥/模型）+ 数据库（预算/开关）"""
    from ..config import settings
    db = get("ai", {}) or {}
    requested = bool(db.get("enabled", settings.ai_enabled))
    forced_off = bool(settings.ai_force_disabled)
    connection = db.get("connection") or {}
    protocol = connection.get("protocol", "chat")
    base = connection.get("base_url", settings.ai_base_url).rstrip("/")
    has_key = bool(credentials(base) if connection else settings.ai_api_key)
    local = bool(connection) and local_service(base, protocol)
    configured = has_key or local
    return {
        "default_model": connection.get("default_model", settings.ai_model_classify),
        "protocol": protocol,
        "credential_env": CREDENTIALS.get(base, "IW_AI_API_KEY"),
        "has_key": has_key,
        "local_service": local,
        "enabled": requested and configured and not forced_off,
        "requested_enabled": requested,
        "deployment_forced_disabled": forced_off,
        "configured": configured,
        "base_url": base,
        "models": connection.get("models") or {
            "classify": settings.ai_model_classify,
            "translate": settings.ai_model_translate,
            "summarize": settings.ai_model_summarize,
            "score": settings.ai_model_score,
            "brief": settings.ai_model_brief,
        },
        "daily_token_limit": int(db.get("daily_token_limit", settings.ai_daily_token_limit)),
        "daily_cost_limit_usd": float(db.get("daily_cost_limit_usd",
                                             settings.ai_daily_cost_limit_usd)),
        "daily_credit_limit": float(db.get("daily_credit_limit",
                                           getattr(settings, "ai_daily_credit_limit", 500.0))),
        # v0.3 P0：调度吞吐与服务治理（数据库可覆盖 .env）
        "l2_batch": int(db.get("l2_batch", getattr(settings, "ai_l2_batch", 12))),
        "l3_batch": int(db.get("l3_batch", getattr(settings, "ai_l3_batch", 6))),
        "schedule_minutes": int(db.get("schedule_minutes",
                                       getattr(settings, "ai_schedule_minutes", 10))),
        "max_concurrency": int(db.get("max_concurrency",
                                      getattr(settings, "ai_max_concurrency", 4))),
        "max_queue": int(db.get("max_queue", getattr(settings, "ai_max_queue", 5000))),
        "breaker_threshold": int(db.get("breaker_threshold",
                                        getattr(settings, "ai_breaker_threshold", 6))),
        "breaker_cooldown_minutes": int(db.get("breaker_cooldown_minutes",
                                               getattr(settings, "ai_breaker_cooldown_minutes", 15))),
        "backfill_days": int(db.get("backfill_days",
                                    getattr(settings, "ai_backfill_days", 30))),
        "semantic_recall": bool(db.get("semantic_recall",
                                       getattr(settings, "ai_semantic_recall", True))),
        "event_cluster_batch": int(db.get("event_cluster_batch",
                                          getattr(settings, "ai_event_cluster_batch", 8))),
        "event_facts_batch": int(db.get("event_facts_batch",
                                        getattr(settings, "ai_event_facts_batch", 4))),
        "event_facts_budget": float(db.get("event_facts_budget",
                                           getattr(settings, "ai_event_facts_budget", 3.0))),
        "event_interval_minutes": int(db.get("event_interval_minutes",
                                             getattr(settings, "ai_event_min_interval_minutes", 20))),
        "facts_interval_minutes": int(db.get("facts_interval_minutes",
                                             getattr(settings, "ai_facts_interval_minutes", 30))),
        "research_interval_minutes": int(db.get("research_interval_minutes",
                                                getattr(settings, "ai_research_interval_minutes", 10))),
        "research_batch": int(db.get("research_batch",
                                     getattr(settings, "ai_research_batch", 2))),
        "watch_interval_minutes": int(db.get("watch_interval_minutes",
                                             getattr(settings, "ai_watch_interval_minutes", 180))),
        "watch_days": int(db.get("watch_days", getattr(settings, "ai_watch_days", 1))),
        "watch_batch": int(db.get("watch_batch", getattr(settings, "ai_watch_batch", 2))),
        "verify_interval_minutes": int(db.get("verify_interval_minutes",
                                              getattr(settings, "ai_verify_interval_minutes", 120))),
        "verify_batch": int(db.get("verify_batch", getattr(settings, "ai_verify_batch", 3))),
        "fts_sync_interval_minutes": int(db.get("fts_sync_interval_minutes",
                                                getattr(settings, "ai_fts_sync_interval_minutes", 60))),
        "expected_credits_per_call": float(db.get(
            "expected_credits_per_call", getattr(settings, "ai_expected_credits_per_call", 0.3))),
        "max_input_chars": settings.ai_max_input_chars,
        "max_output_tokens": int(getattr(settings, "ai_max_output_tokens", 2048)),
        "json_mode": connection.get("json_mode", getattr(settings, "ai_json_mode", "auto")),
        "max_concurrency": settings.ai_max_concurrency,
        "timeout": settings.ai_timeout,
        "retries": settings.ai_retries,
        "price_in_per_mtok": settings.ai_input_price_per_mtok,
        "price_out_per_mtok": settings.ai_output_price_per_mtok,
    }
