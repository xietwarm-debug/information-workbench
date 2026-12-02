"""
client.py —— OpenAI 兼容模型客户端（统一入口，含预算控制与用量记账）

设计要点（任务书 §14）：
- 只用标准 `POST {base_url}/chat/completions`，不绑定任何厂商 SDK；
- 每次调用都写 ai_usage_logs（task / model / tokens / cost / 延迟 / 错误）；
- 调用前检查当日 token 与费用上限，超限直接拒绝（不静默降级、不伪造结果）；
- 失败重试有上限；失败信息如实记录，绝不返回伪造的分析结果；
- API Key 只从环境变量读取，日志与错误信息里做脱敏。
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone

import httpx

from ..config import settings
from ..db import session_scope
from ..models import AiUsageLog
from ..services.settings_service import ai_runtime_config
from . import governor

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,})")


def redact(s: str) -> str:
    return SECRET_RE.sub("[REDACTED]", s or "")


class AiNotConfigured(RuntimeError):
    pass


class AiBudgetExceeded(RuntimeError):
    def __init__(self, message: str, *, credits: float = 0.0,
                 tokens_in: int = 0, tokens_out: int = 0):
        super().__init__(message)
        self.credits = float(credits or 0.0)
        self.tokens_in = int(tokens_in or 0)
        self.tokens_out = int(tokens_out or 0)


class AiCallError(RuntimeError):
    def __init__(self, message: str, status: int | None = None,
                 credits: float = 0.0, tokens_in: int = 0, tokens_out: int = 0):
        super().__init__(message)
        self.status = status
        self.credits = float(credits or 0.0)
        self.tokens_in = int(tokens_in or 0)
        self.tokens_out = int(tokens_out or 0)


def _today_usage() -> tuple[int, float]:
    tok, cost, _cr = _today_usage_full()
    return tok, cost


def _today_usage_detail() -> dict:
    """当日用量明细。

    v0.2.3 修复：**失败调用也可能真实扣费**（模型已返回但 JSON 被截断/为空时，
    反代照样计 credit）。v0.2.2 只统计 ok=True 的行，导致预算被低估、实际花费超出闸门。
    现在 tokens/credits 一律统计全部调用，同时把成功/失败分列出来。
    """
    from sqlalchemy import case, func, select
    from ..models import AiUsageLog as L
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as s:
        row = s.execute(
            select(func.coalesce(func.sum(L.tokens_in), 0),
                   func.coalesce(func.sum(L.tokens_out), 0),
                   func.coalesce(func.sum(L.cost_usd), 0.0),
                   func.coalesce(func.sum(L.credits), 0.0),
                   func.count(),
                   func.coalesce(func.sum(case((L.ok.is_(True), 1), else_=0)), 0),
                   func.coalesce(func.sum(case((L.ok.is_(False), 1), else_=0)), 0),
                   func.coalesce(func.sum(case((L.ok.is_(False), L.credits), else_=0.0)), 0.0))
            .where(L.called_at >= day_start)).one()
    return {
        "tokens": int(row[0] or 0) + int(row[1] or 0),
        "cost_usd": float(row[2] or 0.0),
        "credits": float(row[3] or 0.0),
        "calls": int(row[4] or 0),
        "ok_calls": int(row[5] or 0),
        "failed_calls": int(row[6] or 0),
        "failed_credits": float(row[7] or 0.0),
    }


def _today_usage_full() -> tuple[int, float, float]:
    d = _today_usage_detail()
    return d["tokens"], d["cost_usd"], d["credits"]


def usage_snapshot() -> dict:
    cfg = ai_runtime_config()
    d = _today_usage_detail()
    tokens, cost, credits = d["tokens"], d["cost_usd"], d["credits"]
    remaining_credits = max(0.0, cfg.get("daily_credit_limit", 0) - credits)
    avg_per_call = (credits / d["calls"]) if d["calls"] else 0.0
    success_rate = round(100.0 * d["ok_calls"] / d["calls"], 1) if d["calls"] else None
    return {"tokens_today": tokens, "cost_usd_today": round(cost, 6),
            "credits_today": round(credits, 4), "base_url": cfg["base_url"],
            "token_limit": cfg["daily_token_limit"], "cost_limit_usd": cfg["daily_cost_limit_usd"],
            "remaining_tokens": max(0, cfg["daily_token_limit"] - tokens),
            "remaining_usd": round(max(0.0, cfg["daily_cost_limit_usd"] - cost), 6),
            "credit_limit": cfg.get("daily_credit_limit"),
            "remaining_credits": round(remaining_credits, 2),
            "calls_today": d["calls"], "ok_calls_today": d["ok_calls"],
            "failed_calls_today": d["failed_calls"],
            "failed_credits_today": round(d["failed_credits"], 4),
            "success_rate_pct": success_rate,
            "avg_credits_per_call": round(avg_per_call, 4),
            "affordable_calls_left": (int(remaining_credits / avg_per_call)
                                      if avg_per_call > 0 else None),
            "configured": cfg["configured"], "enabled": cfg["enabled"]}


def _log(task: str, model: str, article_id: int | None, tin: int, tout: int, cost: float,
         latency: int, ok: bool, error: str | None, *, credits: float = 0.0,
         stage: int | None = None) -> None:
    with session_scope() as s:
        s.add(AiUsageLog(task=task, model=model, article_id=article_id, tokens_in=tin,
                         tokens_out=tout, cost_usd=cost, credits=credits, stage=stage,
                         latency_ms=latency, ok=ok,
                         error=(redact(error)[:500] if error else None)))


def chat_json(task: str, system: str, user: str, *, article_id: int | None = None,
              model: str | None = None, temperature: float = 0.1,
              max_tokens: int | None = None, stage: int | None = None) -> dict:
    """调用模型并解析 JSON；失败抛异常（绝不返回假数据）

    v0.2.3 修复三个记账/预算缺陷：
    1. **一次尝试只写一条账**：v0.2.2 在校验 JSON 之前就写了 ok=True，解析失败后又写一条
       ok=False，同一次调用被记两遍（成本重复计入）。
    2. **失败调用也计花费**：模型已返回但内容为空/被截断时，反代照样扣 credit，
       这条账必须带 credits 落库，否则预算被低估。
    3. **重试之间复查预算**：v0.2.2 只在函数入口检查一次，重试循环可以把预算打穿。
    """
    cfg = ai_runtime_config()
    if cfg.get("deployment_forced_disabled"):
        raise AiNotConfigured("AI_DEPLOYMENT_DISABLED: IW_AI_ENABLED 显式关闭")
    if not cfg["configured"]:
        raise AiNotConfigured("未配置模型 API（缺少 IW_AI_API_KEY）")
    if not cfg["enabled"]:
        raise AiNotConfigured("AI 未启用（IW_AI_ENABLED=false 或设置中关闭）")

    model = model or cfg["models"].get(task) or cfg["models"]["classify"]
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    budget = int(max_tokens or cfg.get("max_output_tokens", 2048))
    ceiling = int(cfg.get("max_output_tokens", 2048))
    json_mode = cfg.get("json_mode", "auto")
    headers = {"Authorization": "Bearer %s" % settings.ai_api_key,
               "Content-Type": "application/json"}

    def _check_budget(extra_credits: float = 0.0, *,
                      spent_cr: float = 0.0, spent_tin: int = 0, spent_tout: int = 0) -> None:
        tokens_today, cost_today, credits_today = _today_usage_full()
        if tokens_today >= cfg["daily_token_limit"]:
            raise AiBudgetExceeded("已达当日 token 上限（%d）" % cfg["daily_token_limit"],
                                   credits=spent_cr, tokens_in=spent_tin, tokens_out=spent_tout)
        if cost_today >= cfg["daily_cost_limit_usd"]:
            raise AiBudgetExceeded("已达当日费用上限（%.2f USD）" % cfg["daily_cost_limit_usd"],
                                   credits=spent_cr, tokens_in=spent_tin, tokens_out=spent_tout)
        if credits_today + extra_credits >= cfg.get("daily_credit_limit", 1e9):
            raise AiBudgetExceeded("已达当日 credit 上限（%.1f）" % cfg["daily_credit_limit"],
                                   credits=spent_cr, tokens_in=spent_tin, tokens_out=spent_tout)

    _check_budget()
    last_err = None
    grow = 0
    spent_credits = 0.0
    spent_in = 0
    spent_out = 0
    expect = float(cfg.get("expected_credits_per_call", 0.3))
    for attempt in range(cfg["retries"] + 3):
        live_cfg = ai_runtime_config()
        if live_cfg.get("deployment_forced_disabled"):
            raise AiNotConfigured("AI_DEPLOYMENT_DISABLED: IW_AI_ENABLED 显式关闭")
        if not live_cfg["enabled"]:
            raise AiNotConfigured("AI_DISABLED: 模型调用在请求前被关闭")
        _check_budget(0.0, spent_cr=spent_credits, spent_tin=spent_in, spent_tout=spent_out)
        # v0.3：熔断 + 并发感知的预算预留（并发请求不会同时越过上限）
        ok_slot, why = governor.acquire_slot(expected_credits=expect)
        if not ok_slot:
            if why.startswith("熔断"):
                raise AiCallError("模型服务熔断中：%s" % why, None,
                                  credits=spent_credits, tokens_in=spent_in, tokens_out=spent_out)
            raise AiBudgetExceeded(why, credits=spent_credits,
                                   tokens_in=spent_in, tokens_out=spent_out)
        slot_held = True
        payload = {
            "model": model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": budget,
        }
        if json_mode in ("on", "auto") and not grow:
            payload["response_format"] = {"type": "json_object"}
        t0 = time.time()
        try:
            with httpx.Client(timeout=cfg["timeout"]) as c:
                r = c.post(url, json=payload, headers=headers)
            latency = int((time.time() - t0) * 1000)

            if r.status_code >= 400:
                body = redact(r.text[:400])
                _log(task, model, article_id, 0, 0, 0.0, latency, False,
                     "HTTP %s: %s" % (r.status_code, body), stage=stage)
                governor.release_slot(expect)
                slot_held = False
                governor.record_result(ok=False, error="HTTP %s: %s" % (r.status_code, body),
                                       status=r.status_code, latency_ms=latency)
                if r.status_code in (401, 403):
                    raise AiCallError("模型服务鉴权失败（HTTP %s）" % r.status_code, r.status_code,
                                      credits=spent_credits, tokens_in=spent_in,
                                      tokens_out=spent_out)
                if r.status_code == 429:
                    last_err = "模型服务限流（429）"
                    time.sleep(2 * (attempt + 1))
                    continue
                raise AiCallError("模型服务返回 HTTP %s" % r.status_code, r.status_code,
                                  credits=spent_credits, tokens_in=spent_in, tokens_out=spent_out)

            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            content = msg.get("content") or ""
            finish = choice.get("finish_reason")
            usage = data.get("usage") or {}
            tin = int(usage.get("prompt_tokens") or 0)
            tout = int(usage.get("completion_tokens") or 0)
            credits = float(usage.get("credit") or usage.get("credits") or 0.0)
            cost = (tin / 1_000_000) * cfg["price_in_per_mtok"] + \
                   (tout / 1_000_000) * cfg["price_out_per_mtok"]
            spent_credits = round(spent_credits + credits, 6)
            spent_in += tin
            spent_out += tout

            # 先解析，再决定这条账是成功还是失败（一次尝试只落一条）
            parsed = None
            parse_err = None
            if not content.strip():
                parse_err = "空输出（finish_reason=%s, reasoning_tokens=%s）" % (
                    finish, usage.get("completion_thinking_tokens"))
            else:
                try:
                    parsed = json.loads(_extract_json(content))
                except json.JSONDecodeError as e:
                    parse_err = "输出不是合法 JSON（%s，finish=%s）" % (e, finish)

            _log(task, model, article_id, tin, tout, cost, latency,
                 parsed is not None, parse_err, credits=credits, stage=stage)

            governor.release_slot(expect, credits)
            slot_held = False
            governor.record_result(ok=parsed is not None, error=parse_err,
                                   credits=credits, latency_ms=latency)
            if parsed is not None:
                return {"data": parsed, "model": model, "tokens_in": spent_in,
                        "tokens_out": spent_out, "cost_usd": cost,
                        "credits": spent_credits, "latency_ms": latency,
                        "finish_reason": finish, "attempts": attempt + 1,
                        "reasoning_tokens": int(usage.get("completion_thinking_tokens") or 0)}

            last_err = parse_err
            grow += 1
            budget = min(ceiling, max(budget * 2, 1500))
            if grow >= 2:
                payload.pop("response_format", None)
            if grow >= 3:
                break
            continue
        except AiCallError:
            if slot_held:
                governor.release_slot(expect)
            raise
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            latency = int((time.time() - t0) * 1000)
            last_err = "%s: %s" % (type(e).__name__, redact(str(e))[:200])
            _log(task, model, article_id, 0, 0, 0.0, latency, False, last_err, stage=stage)
            if slot_held:
                governor.release_slot(expect)
                slot_held = False
            governor.record_result(ok=False, error=last_err, latency_ms=latency)
            time.sleep(1.5 * (attempt + 1))
    raise AiCallError(last_err or "模型调用失败",
                      credits=spent_credits, tokens_in=spent_in, tokens_out=spent_out)


def _extract_json(text: str) -> str:
    """容忍模型输出 ```json 包裹或前后有解释文字"""
    t = (text or "").strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i >= 0 and j > i:
        return t[i:j + 1]
    return t
