"""
registry/adapters/__init__.py —— 适配器包：import 即注册，kind→实例由 map.py 唯一映射

对外只暴露三样东西：
  * `base` 里的契约（ErrorType / AdapterContext / AdapterResult / Adapter / RequestBudget）；
  * `map` 里的映射与退化路径（KIND_TO_ADAPTER / DEGRADATION / adapter_for_kind …）；
  * `get`（按 kind 取实例，未知即抛 UnknownAdapterError）。

为什么在 import 期注册：调度器与探测服务都可能在任意线程首次用到某个 kind，
把注册做成"导入即完成"可以消除"忘记调用 setup()"这类隐式失败（v0.5 的 API 适配器就是这个毛病）。

v0.6.1 新增三个适配器（都不新增"声明 kind"，见 map.EXTRA_ADAPTER_KINDS 的注释）：
  * `sdmx`            —— 统计响应 → 数据点记录（SDMX-JSON / SDMX-ML / JSON-stat）；
  * `github_releases` —— releases.atom 优先、REST 兜底 → tag/published_at/prerelease/body；
  * `changelog_diff`  —— 官方更新日志页 → 内容指纹比对 → 只在变化时产出 1 条变更记录。
"""
from __future__ import annotations

from . import (api_auth, changelog_diff, feed, github_releases, html, js_render, json_generic,
               manual, map, pdf, sdmx, sitemap)
from .base import (TRANSPORT_MAP, Adapter, AdapterContext, AdapterResult, BudgetExhausted,
                   ErrorType, RequestBudget, UnknownAdapterError, get_adapter, list_adapters,
                   map_error, register, registered_kinds, require_adapter, resolve_kind)
from .map import (CONTENT_TYPE_TO_ADAPTER, DEGRADATION, DEGRADATION_TARGET, EXTRA_ADAPTER_KINDS,
                  FORMAT_TO_ADAPTER, HOST_TO_ADAPTER, KIND_TO_ADAPTER, adapter_for_kind,
                  adapter_table, degradation_path, degradation_target, kind_for_format,
                  kind_table, normalize_kind, recommend_adapter, resolve_adapter)

# ---- 注册（顺序无意义，但门面清晰：一个文件一个 kind 家族的实例）
for _mod in (feed, json_generic, sitemap, html, pdf, js_render, api_auth, manual,
             sdmx, github_releases, changelog_diff):
    register(_mod.ADAPTER)
    _extra = getattr(_mod, "ADAPTER_DETAIL", None)
    if _extra is not None:
        register(_extra)

__all__ = [
    "ErrorType", "TRANSPORT_MAP", "RequestBudget", "BudgetExhausted",
    "AdapterContext", "AdapterResult", "Adapter", "UnknownAdapterError",
    "register", "get_adapter", "require_adapter", "list_adapters", "registered_kinds",
    "resolve_kind", "map_error",
    "KIND_TO_ADAPTER", "FORMAT_TO_ADAPTER", "DEGRADATION", "DEGRADATION_TARGET",
    "CONTENT_TYPE_TO_ADAPTER", "HOST_TO_ADAPTER", "EXTRA_ADAPTER_KINDS",
    "adapter_for_kind", "resolve_adapter", "normalize_kind", "kind_for_format",
    "degradation_path", "degradation_target", "kind_table", "adapter_table",
    "recommend_adapter", "map",
    "feed", "json_generic", "sitemap", "html", "pdf", "js_render", "api_auth", "manual",
    "sdmx", "github_releases", "changelog_diff",
]
