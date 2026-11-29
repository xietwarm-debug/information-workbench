"""
registry/__init__.py —— v0.6 信源治理包

只做“导出与登记”，不在这里做业务导入：
`app/models.py` 末尾会执行 `from .registry import models`，若本文件在 import 期
就拉进 service/import_service，会形成 `app.models → app.registry → app.registry.models
→ app.models` 的循环。因此这里用模块级 `__getattr__` 做惰性导出，
谁要什么就 import 什么，注册顺序保持可控。
"""
from __future__ import annotations

from importlib import import_module

__all__ = [
    "identity", "models", "service", "import_service", "review_service",
    # 常用纯函数直接暴露，方便脚本与测试
    "normalize_url", "url_key", "make_id", "source_id_for", "organization_id_for",
    "publisher_id_for", "channel_id_for", "independence_count", "inflation_report",
    "quality_score", "QUALITY_WEIGHTS",
]

_LAZY = {
    "normalize_url": ("identity", "normalize_url"),
    "url_key": ("identity", "url_key"),
    "make_id": ("identity", "make_id"),
    "source_id_for": ("identity", "source_id_for"),
    "organization_id_for": ("identity", "organization_id_for"),
    "publisher_id_for": ("identity", "publisher_id_for"),
    "channel_id_for": ("identity", "channel_id_for"),
    "independence_count": ("identity", "independence_count"),
    "inflation_report": ("identity", "inflation_report"),
    "quality_score": ("identity", "quality_score"),
    "QUALITY_WEIGHTS": ("identity", "QUALITY_WEIGHTS"),
}


def __getattr__(name: str):
    if name in ("identity", "models", "service", "import_service", "review_service"):
        return import_module("%s.%s" % (__name__, name))
    if name in _LAZY:
        mod, attr = _LAZY[name]
        return getattr(import_module("%s.%s" % (__name__, mod)), attr)
    raise AttributeError("module %s has no attribute %s" % (__name__, name))
