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

SECRET_RE = re.compile(r"(sk-[A-Za-z0-9_\-]{8,}|Bearer\s+[A-Za-z0-9._\-]{8,})")


def redact(s: str) -> str:
    return SECRET_RE.sub("[REDACTED]", s or "")


class AiNotConfigured(RuntimeError):
    pass


class AiBudgetExceeded(RuntimeError):
    pass


class AiCallError(RuntimeError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


def _today_usage() -> tuple[int, float]:
    tok, cost, _cr = _today_usage_full()
    return tok, cost


def _today_usage_full() -> tuple[int, float, float]:
    from sqlalchemy import func, select
    from ..models import AiUsageLog as L
    day_start = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    with session_scope() as s:
        rows = s.execute(select(func.coalesce(func.sum(L.tokens_in), 0),
                                func.coalesce(func.sum(L.tokens_out), 0),
                                func.coalesce(func.sum(L.cost_usd), 0.0),
                                func.coalesce(func.sum(L.credits), 0.0))
                         .where(L.called_at >= day_start, L.ok.is_(True))).one()
    return int(rows[0] or 0) + int(rows[1] or 0), float(rows[2] or 0.0), float(rows[3] or 0.0)


def usage_snapshot() -> dict:
    cfg = ai_runtime_config()
    tokens, cost, credits = _today_usage_full()
    return {"tokens_today": tokens, "cost_usd_today": round(cost, 6),
            "credits_today": round(credits, 4), "base_url": cfg["base_url"],
            "token_limit": cfg["daily_token_limit"], "cost_limit_usd": cfg["daily_cost_limit_usd"],
            "remaining_tokens": max(0, cfg["daily_token_limit"] - tokens),
            "remaining_usd": round(max(0.0, cfg["daily_cost_limit_usd"] - cost), 6),
            "credit_limit": cfg.get("daily_credit_limit"),
            "remaining_credits": round(max(0.0, cfg.get("daily_credit_limit", 0) - credits), 2),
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

    v0.2.2 适配"推理型模型"的三个现实问题：
    1. 推理 token 会吃掉 max_tokens，导致 content 为空且 finish_reason=length
       → 自动放大预算重试（最多 2 次，上限 cfg.max_output_tokens）；
    2. 部分反代的 `response_format=json_object` 会导致空 content
       → 先按配置决定是否带；带上了仍为空则**去掉**再试一次；
    3. 思考内容在 `reasoning_content` 里，绝不当作答案使用（避免伪造/半截 JSON）。
    """
    cfg = ai_runtime_config()
    if not cfg["configured"]:
        raise AiNotConfigured("未配置模型 API（缺少 IW_AI_API_KEY）")
    if not cfg["enabled"]:
        raise AiNotConfigured("AI 未启用（IW_AI_ENABLED=false 或设置中关闭）")
    tokens_today, cost_today, credits_today = _today_usage_full()
    if tokens_today >= cfg["daily_token_limit"]:
        raise AiBudgetExceeded("已达当日 token 上限（%d）" % cfg["daily_token_limit"])
    if cost_today >= cfg["daily_cost_limit_usd"]:
        raise AiBudgetExceeded("已达当日费用上限（%.2f USD）" % cfg["daily_cost_limit_usd"])
    if credits_today >= cfg.get("daily_credit_limit", 1e9):
        raise AiBudgetExceeded("已达当日 credit 上限（%.1f）" % cfg["daily_credit_limit"])

    model = model or cfg["models"].get(task) or cfg["models"]["classify"]
    url = cfg["base_url"].rstrip("/") + "/chat/completions"
    budget = int(max_tokens or cfg.get("max_output_tokens", 2048))
    ceiling = int(cfg.get("max_output_tokens", 2048))
    json_mode = cfg.get("json_mode", "auto")
    headers = {"Authorization": "Bearer %s" % settings.ai_api_key,
               "Content-Type": "application/json"}

    last_err = None
    grow = 0
    for attempt in range(cfg["retries"] + 3):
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
                if r.status_code in (401, 403):
                    raise AiCallError("模型服务鉴权失败（HTTP %s）" % r.status_code, r.status_code)
                if r.status_code == 429:
                    last_err = "模型服务限流（429）"
                    time.sleep(2 * (attempt + 1))
                    continue
                raise AiCallError("模型服务返回 HTTP %s" % r.status_code, r.status_code)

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

            # 空输出 + 被截断：推理吃掉了预算 → 放大预算重试（并去掉 json_object 再试）
            if not content.strip():
                _log(task, model, article_id, tin, tout, cost, latency, False,
                     "空输出（finish_reason=%s, reasoning_tokens=%s）"
                     % (finish, usage.get("completion_thinking_tokens")),
                     credits=credits, stage=stage)
                grow += 1
                budget = min(ceiling, max(budget * 2, 1024))
                if grow >= 2:
                    payload.pop("response_format", None)
                last_err = "模型返回空内容（finish_reason=%s）" % finish
                continue

            _log(task, model, article_id, tin, tout, cost, latency, True, None,
                 credits=credits, stage=stage)
            try:
                parsed = json.loads(_extract_json(content))
            except json.JSONDecodeError as e:
                # 截断或非法 JSON 都再试一次（放大预算 + 去掉 json_object）
                if grow < 2:
                    grow += 1
                    budget = min(ceiling, max(budget * 2, 1024))
                    last_err = "输出不是合法 JSON（%s，finish=%s）" % (e, finish)
                    _log(task, model, article_id, tin, tout, cost, latency, False,
                         last_err, credits=credits, stage=stage)
                    continue
                raise AiCallError("模型输出不是合法 JSON：%s" % e)
            return {"data": parsed, "model": model, "tokens_in": tin, "tokens_out": tout,
                    "cost_usd": cost, "credits": credits, "latency_ms": latency,
                    "finish_reason": finish,
                    "reasoning_tokens": int(usage.get("completion_thinking_tokens") or 0)}
        except AiCallError:
            raise
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            latency = int((time.time() - t0) * 1000)
            last_err = "%s: %s" % (type(e).__name__, redact(str(e))[:200])
            _log(task, model, article_id, 0, 0, 0.0, latency, False, last_err, stage=stage)
            time.sleep(1.5 * (attempt + 1))
    raise AiCallError(last_err or "模型调用失败")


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
