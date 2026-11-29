"""
adapters/api_auth.py —— 带 Key / Token 的 API 适配器（密钥只从环境变量取）

红线（任务书与 04 文档）：**密钥不落库、不进日志、不进 probe_runs**。
`registry_sources.auth_ref` 只存"环境变量名"，本适配器在请求那一刻用 `os.environ` 取值，
并把值放在请求头里；任何记录（note / raw / issue）都不包含密钥本身。

缺密钥时返回 `ErrorType.AUTH_REQUIRED` + `reason_code="AUTH_ENV_MISSING"`，
而不是发一个必然 401 的请求——少一次无意义的对外请求。
"""
from __future__ import annotations

import os

from .base import Adapter, AdapterContext, AdapterResult, ErrorType
from .json_generic import JsonAdapter


class ApiAuthAdapter(Adapter):
    """声明式 JSON + 认证头。配置示例：
    {"record_path": "data.items", "title_field": "title", "url_field": "url",
     "auth_env": "IW_SRC_SEC_KEY", "auth_header": "Authorization",
     "auth_scheme": "Bearer", "query_key": null}
    """
    kind = "api_auth"
    adapter_name = "json_generic"
    degradation_path = "api_auth_to_json"
    default_config = {"auth_env": None, "auth_header": "Authorization",
                      "auth_scheme": "Bearer", "record_path": None}

    def validate_config(self, config: dict) -> list[str]:
        cfg = dict(config or {})
        errs: list[str] = []
        if not cfg.get("auth_env"):
            errs.append("api_auth 必须声明 auth_env（环境变量名，不得写明文密钥）")
        if cfg.get("auth_env") and ("=" in str(cfg["auth_env"]) or len(str(cfg["auth_env"])) > 120):
            errs.append("auth_env 只能是环境变量名，不得包含密钥明文")
        return errs

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        cfg = dict(ctx.config or {})
        env_name = cfg.get("auth_env")
        if not env_name:
            res = AdapterResult(ok=False, error_type=ErrorType.CONFIG.value,
                                error_message="缺少 auth_env 配置（密钥只能来自环境变量）",
                                reason_code="AUTH_ENV_NOT_CONFIGURED",
                                levels={"sample_obtained": False, "sample_parsed": False})
            res.add_issue("CONFIG_ERROR", severity="error", field_="auth_env",
                          message=res.error_message)
            return res
        token = os.environ.get(str(env_name), "")
        if not token:
            res = AdapterResult(
                ok=False, error_type=ErrorType.AUTH_REQUIRED.value,
                error_message="环境变量 %s 未设置（缺凭据）" % env_name,
                reason_code="AUTH_ENV_MISSING",
                levels={"sample_obtained": False, "sample_parsed": False})
            res.add_issue("AUTH_REQUIRED", severity="error", field_="auth_ref",
                          message=res.error_message)
            res.note = "未发请求：缺凭据时请求必然 401，先配置环境变量"
            return res

        header = str(cfg.get("auth_header") or "Authorization")
        scheme = cfg.get("auth_scheme")
        headers = {header: ("%s %s" % (scheme, token)).strip() if scheme else token}
        extra_query = cfg.get("query_key")
        url_ctx = ctx
        if extra_query:
            # 少数 API 用 query 参数放 key：仍从环境变量取值，不落库
            sep = "&" if "?" in ctx.endpoint_url else "?"
            url_ctx = AdapterContext(
                source_id=ctx.source_id,
                endpoint_url="%s%s%s=%s" % (ctx.endpoint_url, sep, extra_query, token),
                config={k: v for k, v in cfg.items() if k != "query_key"},
                http=ctx.http, budget=ctx.budget, etag=ctx.etag,
                last_modified=ctx.last_modified, cursor=ctx.cursor,
                max_items=ctx.max_items, now=ctx.now, kind=ctx.kind)

        json_adapter = JsonAdapter()
        result = json_adapter._run_with_headers(url_ctx, headers)
        if result.error_type == ErrorType.AUTH_REQUIRED.value or \
                result.error_type == ErrorType.ACCESS_RESTRICTED.value:
            result.reason_code = "AUTH_REJECTED"
            result.add_issue("AUTH_REJECTED", severity="error", field_="auth_ref",
                             message="凭据被拒绝（HTTP %s）：检查环境变量 %s 是否有效"
                                     % (result.http_status, env_name))
        result.raw["auth_env"] = env_name          # 只记变量名，绝不记值
        return result


ADAPTER = ApiAuthAdapter()
