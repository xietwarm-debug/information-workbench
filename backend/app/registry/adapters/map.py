"""
adapters/map.py —— endpoint_kind → 适配器 的唯一映射表 + 退化路径声明

为什么要一张显式表（architecture_v06 §4.1、§6.1）：
- 同一个"声明 kind"（`registry_sources.endpoint_kind`，13 个取值）与"实现"（本包 9 个适配器）
  不是一一对应：RSS/Atom 共用 feed 适配器，json_api/xml_api/open_data 共用声明式 JSON 适配器。
  这层映射必须集中写在一处，否则调度、探测、导入三处会各自漂移。
- 未知 kind 必须**显式报错**（`UnknownAdapterError`，code=`UNKNOWN_ADAPTER_KIND`），
  绝不能静默返回空条目——空条目会被健康层误判成"条目塌陷"。
- `DEGRADATION` 是"这个入口坏掉时下一步该改用哪种接入方式"的声明，
  供 §6.1 H9/H10 的漂移处置与 `service.source_detail_extra` 的 `degradation_path` 字段使用。
"""
from __future__ import annotations

import importlib

from .base import Adapter, UnknownAdapterError

# ---- 声明 kind（= service.SOURCE_KINDS 的 13 个取值）→ 适配器 kind ----
KIND_TO_ADAPTER: dict[str, str] = {
    "rss": "feed",
    "atom": "feed",
    "json_api": "json",
    "xml_api": "json",
    "open_data": "json",
    "html_list": "html_list",
    "html_detail": "html_detail",
    "pdf_doc": "pdf",
    "sitemap": "sitemap",
    "js_render": "js_render",
    "calendar": "html_list",       # 发布日历页本质是 HTML 列表（日历只影响调度，不影响解析）
    "email": "manual",             # 邮件源不能程序化采集 → 人工通道
    "manual_only": "manual",
}

# ---- 退化路径：当前接入方式失效时的下一选择（None = 已无更弱路径） ----
DEGRADATION: dict[str, str | None] = {
    "feed": "feed_to_html_list",
    "json": "json_to_html_list",
    "sitemap": "sitemap_to_html_list",
    "html_list": "html_to_selector",
    "html_detail": "html_to_selector",
    "pdf": "pdf_to_html_detail",
    "js_render": "js_render_to_html_list",
    "api_auth": "api_auth_to_json",
    "manual": None,
}

# 退化后推荐的目标 kind（供漂移处置建议，不自动改配置）
DEGRADATION_TARGET: dict[str, str | None] = {
    "feed": "html_list",
    "json": "html_list",
    "sitemap": "html_list",
    "html_list": "html_detail",
    "html_detail": "js_render",
    "pdf": "html_detail",
    "js_render": "html_list",
    "api_auth": "json",
    "manual": None,
}

# 观测格式 → 适配器 kind（用于"声明 rss 实测 html"时的自动降级判定）
FORMAT_TO_ADAPTER: dict[str, str] = {
    "rss": "feed",
    "atom": "feed",
    "rdf": "feed",
    "xml_other": "sitemap",
    "json": "json",
    "html": "html_list",
    "pdf": "pdf",
    "csv": "json",
    "text": "html_list",
}

_ENSURED = False


def _ensure_registered() -> None:
    """确保 adapters 包的 __init__ 已被执行（各模块在 import 期注册自己的实例）。"""
    global _ENSURED
    if _ENSURED:
        return
    importlib.import_module(__package__)   # app.registry.adapters
    _ENSURED = True


def normalize_kind(kind: str | None) -> str:
    """声明 kind → 适配器 kind；未知 kind 抛 UnknownAdapterError。"""
    k = (kind or "").strip().lower()
    if k in KIND_TO_ADAPTER:
        return KIND_TO_ADAPTER[k]
    if k in DEGRADATION:          # 已经是适配器 kind（如 "feed"）时直接返回
        return k
    raise UnknownAdapterError(kind or "", list(KIND_TO_ADAPTER))


def kind_for_format(observed_format: str | None) -> str:
    """实测格式 → 适配器 kind；未知格式按 HTML 处理（最保守，能覆盖最多站点）。"""
    return FORMAT_TO_ADAPTER.get((observed_format or "").strip().lower(), "html_list")


def adapter_for_kind(kind: str | None) -> Adapter:
    """按声明 kind 取适配器实例；未知 kind 显式报错。"""
    _ensure_registered()
    from .base import _REGISTRY  # noqa: PLC0415  （注册表本体）

    name = normalize_kind(kind)
    adapter = _REGISTRY.get(name)
    if adapter is None:
        raise UnknownAdapterError(kind or "", list(_REGISTRY))
    return adapter


def degradation_path(kind: str | None) -> str | None:
    """退货路径名（契约 `source.adapter.degradation_path`）。"""
    try:
        return DEGRADATION.get(normalize_kind(kind))
    except UnknownAdapterError:
        return None


def degradation_target(kind: str | None) -> str | None:
    try:
        return DEGRADATION_TARGET.get(normalize_kind(kind))
    except UnknownAdapterError:
        return None


def kind_table() -> list[dict]:
    """完整声明表（接口 `/registry/health/overview` 的说明性字段与测试断言用）。"""
    return [{"endpoint_kind": k, "adapter": v, "degradation_path": DEGRADATION.get(v),
             "degradation_target": DEGRADATION_TARGET.get(v)}
            for k, v in sorted(KIND_TO_ADAPTER.items())]


def resolve_adapter(declared: str | None, *, observed_format: str | None = None) -> Adapter:
    """
    声明 kind 与实测格式的合并判定：
    声明可用即用声明（人工配置优先）；声明未知时才按实测格式兜底。
    """
    if declared:
        try:
            return adapter_for_kind(declared)
        except UnknownAdapterError:
            if not observed_format:
                raise
    return adapter_for_kind(kind_for_format(observed_format))
