"""
governor.py —— 模型服务治理：预算预留、失败分类、熔断、动态节流（v0.3 P0）

解决的问题（对应任务书 4.1–4.5）：
  1. **动态调节吞吐**：根据积压量、服务健康度、预算余量决定这一轮做多少条，而不是写死 6/3。
  2. **预算预留**：并发请求各自只看"已花费"，会同时越过上限。这里用"已花费 + 在途预留"
     做准入判断，保证不会因为并发而超预算。
  3. **失败分类统计**：把错误分成 NETWORK_TIMEOUT / AUTH / RATE_LIMIT / MODEL_UNAVAILABLE /
     PARSE_ERROR / BUDGET / OTHER，分别计数，供状态页与熔断判断使用。
  4. **熔断**：连续失败达到阈值 → 自动暂停一段时间（指数退避）→ 冷却后允许一次"试探"请求；
     试探成功恢复，失败继续暂停；也支持手动恢复。
  5. **重试不重复记账**：每次尝试的 credits 都真实落库一次（client 已保证一次尝试一条账），
     这里只负责"把在途预留释放并换成真实花费"。
"""
from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from ..db import session_scope
from ..event_models import AiServiceState
from ..services.settings_service import ai_runtime_config, get as get_setting

# 失败类别（与前端/文档一致）
ERR_NETWORK = "NETWORK_TIMEOUT"
ERR_AUTH = "AUTH"
ERR_RATE_LIMIT = "RATE_LIMIT"
ERR_MODEL_UNAVAILABLE = "MODEL_UNAVAILABLE"
ERR_PARSE = "PARSE_ERROR"
ERR_BUDGET = "BUDGET"
ERR_OTHER = "OTHER"
ERROR_KINDS = (ERR_NETWORK, ERR_AUTH, ERR_RATE_LIMIT, ERR_MODEL_UNAVAILABLE,
               ERR_PARSE, ERR_BUDGET, ERR_OTHER)

_reserve_lock = threading.Lock()
_reserved_credits = 0.0          # 本进程内"已批准但尚未落账"的额度


# ---------------------------------------------------------------- 基础状态
def get_state() -> AiServiceState:
    with session_scope() as s:
        row = s.execute(select(AiServiceState).order_by(AiServiceState.id)).scalars().first()
        if row is None:
            row = AiServiceState(id=1, consecutive_failures=0, total_calls=0, total_failures=0,
                                 paused_until=None, pause_reason=None, breaker_level=0)
            s.add(row)
            s.commit()
        s.expunge(row) if hasattr(s, "expunge") else None
        return row


def state_dict() -> dict:
    st = get_state()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    paused = bool(st.paused_until and st.paused_until > now)
    return {
        "paused": paused,
        "paused_until": st.paused_until.isoformat() if st.paused_until else None,
        "pause_reason": st.pause_reason,
        "consecutive_failures": st.consecutive_failures or 0,
        "breaker_level": st.breaker_level or 0,
        "total_calls": st.total_calls or 0,
        "total_failures": st.total_failures or 0,
        "last_error_kind": st.last_error_kind,
        "last_error": st.last_error,
        "last_success_at": st.last_success_at.isoformat() if st.last_success_at else None,
        "last_failure_at": st.last_failure_at.isoformat() if st.last_failure_at else None,
        "error_counts": {k: getattr(st, "err_" + k.lower()) or 0 for k in ERROR_KINDS},
        "probe_allowed": paused and _probe_due(st),
    }


def _probe_due(st: AiServiceState) -> bool:
    """冷却期内允许"试探"（每冷却窗口只放一次，由 probe_started_at 控制）"""
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if not st.paused_until or st.paused_until <= now:
        return True
    if not st.probe_started_at:
        return True
    return (now - st.probe_started_at) >= timedelta(minutes=3)


# ---------------------------------------------------------------- 失败分类
def classify_error(msg: str | None, status: int | None = None) -> str:
    m = (msg or "").lower()
    if status in (401, 403) or "鉴权" in m or "unauthorized" in m or "invalid_api_key" in m:
        return ERR_AUTH
    if status == 429 or "429" in m or "限流" in m or "rate limit" in m:
        return ERR_RATE_LIMIT
    if "credit 上限" in m or "token 上限" in m or "budget" in m or "费用上限" in m:
        return ERR_BUDGET
    if "timeout" in m or "timed out" in m or "超时" in m or "connection" in m or \
            "connect" in m or "network" in m or "502" in m or "503" in m or "504" in m:
        return ERR_MODEL_UNAVAILABLE if ("502" in m or "503" in m or "504" in m) else ERR_NETWORK
    if "json" in m or "空输出" in m or "截断" in m or "解析" in m:
        return ERR_PARSE
    return ERR_OTHER


# ---------------------------------------------------------------- 记录结果 / 熔断
def record_result(*, ok: bool, error: str | None = None, status: int | None = None,
                  credits: float = 0.0, latency_ms: int | None = None) -> dict:
    """每次调用结束后调用：累计成功/失败，必要时自动暂停"""
    cfg = ai_runtime_config()
    threshold = int(cfg.get("breaker_threshold", 6))
    cooldown = int(cfg.get("breaker_cooldown_minutes", 15))
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        st = s.execute(select(AiServiceState).order_by(AiServiceState.id)).scalars().first()
        if st is None:
            st = AiServiceState(id=1, consecutive_failures=0, total_calls=0, total_failures=0,
                                breaker_level=0)
            s.add(st)
            s.flush()
        st.total_calls = (st.total_calls or 0) + 1
        st.updated_at = now
        if ok:
            st.consecutive_failures = 0
            st.last_success_at = now
            if st.paused_until and st.paused_until > now:
                # 试探成功 → 立即恢复
                st.paused_until = None
                st.pause_reason = None
                st.breaker_level = 0
                st.probe_started_at = None
        else:
            kind = classify_error(error, status)
            st.consecutive_failures = (st.consecutive_failures or 0) + 1
            st.total_failures = (st.total_failures or 0) + 1
            st.last_error_kind = kind
            st.last_error = (error or "")[:400]
            st.last_failure_at = now
            col = "err_" + kind.lower()
            setattr(st, col, (getattr(st, col) or 0) + 1)
            if st.consecutive_failures >= threshold:
                st.breaker_level = min(4, (st.breaker_level or 0) + 1)
                backoff = cooldown * (2 ** max(0, st.breaker_level - 1))
                st.paused_until = now + timedelta(minutes=backoff)
                st.pause_reason = "连续失败 %d 次（%s），冷却 %d 分钟" % (
                    st.consecutive_failures, kind, backoff)
                st.probe_started_at = None
        s.commit()
        return {"paused": bool(st.paused_until and st.paused_until > now),
                "consecutive_failures": st.consecutive_failures,
                "breaker_level": st.breaker_level}


def pause(minutes: int = 30, reason: str = "手动暂停") -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        st = s.execute(select(AiServiceState).order_by(AiServiceState.id)).scalars().first()
        if st is None:
            st = AiServiceState(id=1, consecutive_failures=0, total_calls=0, total_failures=0,
                                breaker_level=0)
            s.add(st)
            s.flush()
        st.paused_until = now + timedelta(minutes=max(1, minutes))
        st.pause_reason = reason
        st.updated_at = now
        s.commit()
    return state_dict()


def resume(reason: str = "手动恢复") -> dict:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    with session_scope() as s:
        st = s.execute(select(AiServiceState).order_by(AiServiceState.id)).scalars().first()
        if st is None:
            return state_dict()
        st.paused_until = None
        st.pause_reason = reason
        st.consecutive_failures = 0
        st.breaker_level = 0
        st.probe_started_at = None
        st.updated_at = now
        s.commit()
    return state_dict()


def acquire_slot(*, expected_credits: float = 0.3) -> tuple[bool, str]:
    """调用前的准入：熔断状态 + 预算（含在途预留）

    v0.2.3 的问题：并发请求各自基于"已花费"判断，N 个并发可以同时越过上限。
    这里把"已批准但未落账"的额度也计入，保证总花费不会超出预算。
    """
    from .client import _today_usage_full      # 延迟导入，避免循环依赖
    st = get_state()
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if st.paused_until and st.paused_until > now:
        if not _probe_due(st):
            return False, "熔断中：%s（至 %s）" % (
                st.pause_reason or "服务异常", st.paused_until.strftime("%H:%M:%S"))
        with session_scope() as s:
            row = s.execute(select(AiServiceState).order_by(AiServiceState.id)).scalars().first()
            if row is not None:
                row.probe_started_at = now
                s.commit()
    cfg = ai_runtime_config()
    _tok, _cost, credits_today = _today_usage_full()
    limit = float(cfg.get("daily_credit_limit", 1e9))
    global _reserved_credits
    # 检查与自增必须在同一把锁里，否则并发下多个请求会同时通过检查（check-then-act 竞态）
    with _reserve_lock:
        in_flight = _reserved_credits
        if credits_today + in_flight + expected_credits > limit:
            return False, "预算不足：已用 %.2f + 在途 %.2f + 预估 %.2f > 上限 %.2f" % (
                credits_today, in_flight, expected_credits, limit)
        _reserved_credits += expected_credits
    return True, ""


def release_slot(expected_credits: float = 0.3, actual_credits: float | None = None) -> None:
    """调用结束后释放预留（实际花费已由 client 落账）"""
    global _reserved_credits
    with _reserve_lock:
        _reserved_credits = max(0.0, _reserved_credits - expected_credits)


def reserved_credits() -> float:
    with _reserve_lock:
        return round(_reserved_credits, 4)


def daily_credit_remaining() -> float | None:
    """返回全局当日剩余 AI credit（已扣在途预留）；AI 未启用或未设正数上限时返回 None。"""
    from ..config import settings
    from .client import _today_usage_full

    cfg = ai_runtime_config()
    db_ai = get_setting("ai", {}) or {}
    enabled = bool(cfg.get("enabled")) or bool(db_ai.get("enabled")) or bool(
        getattr(settings, "ai_enabled", False)
    )
    limit = float(cfg.get("daily_credit_limit") or 0.0)
    if not enabled or limit <= 0:
        return None
    _tok, _cost, credits_today = _today_usage_full()
    with _reserve_lock:
        in_flight = _reserved_credits
    return round(limit - credits_today - in_flight, 6)


# ---------------------------------------------------------------- 动态节流（4.1）
def adaptive_plan(*, l2_queue: int, l3_queue: int, credits_left: float,
                  avg_credits: float = 0.25) -> dict:
    """根据积压 / 健康度 / 预算给出本轮应处理的数量

    原则（任务书 4.1）：不要盲目提高并发。这里只调节"批次大小与间隔"，
    并发上限受 `IW_AI_MAX_CONCURRENCY` 与熔断状态约束。
    """
    cfg = ai_runtime_config()
    l2_max = int(get_setting("ai", {}).get("l2_batch", cfg.get("l2_batch", 12)))
    l3_max = int(get_setting("ai", {}).get("l3_batch", cfg.get("l3_batch", 6)))
    max_queue = int(cfg.get("max_queue", 5000))
    st = state_dict()

    if st["paused"] and not st["probe_allowed"]:
        return {"l2": 1, "l3": 1, "reason": "熔断中，仅允许试探性请求",
                "concurrency": 1, "interval_minutes": int(cfg.get("schedule_minutes", 15)),
                "health": "PAUSED"}

    affordable = max(0, int(credits_left / max(0.01, avg_credits)))
    backlog = l2_queue + l3_queue
    if backlog > max_queue:
        health = "OVERLOADED"
    elif st["consecutive_failures"] >= max(1, int(cfg.get("breaker_threshold", 6)) // 2):
        health = "DEGRADED"
    else:
        health = "HEALTHY"

    # 积压越多、预算越充裕 → 批越大；健康度差 → 收敛
    scale = 1.0 if health == "HEALTHY" else 0.4
    if backlog > 500:
        scale *= 2.0
    elif backlog > 100:
        scale *= 1.5
    l2 = max(1, min(l2_max, int(round(l2_max * scale)), max(1, affordable)))
    l3 = max(1, min(l3_max, int(round(l3_max * scale)), max(1, affordable // 2)))
    # 预算不足时按比例收缩，且优先保 L2（先把基础分析补齐，再谈深度）
    if l2 + l3 > max(1, affordable):
        if affordable < 2:
            l2, l3 = max(1, min(l2, affordable or 1)), 0
        else:
            ratio = affordable / float(l2 + l3)
            l2 = max(1, int(l2 * ratio))
            l3 = max(0, int(l3 * ratio))
    l2 = min(l2, max(1, affordable))
    concurrency = int(cfg.get("max_concurrency", 4))
    if health != "HEALTHY":
        concurrency = max(1, concurrency // 2)
    return {"l2": l2, "l3": l3, "concurrency": concurrency,
            "interval_minutes": int(cfg.get("schedule_minutes", 15)),
            "health": health, "backlog": backlog, "affordable_calls": affordable,
            "reserved_credits": reserved_credits()}
