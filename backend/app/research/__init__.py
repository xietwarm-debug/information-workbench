# -*- coding: utf-8 -*-
"""v0.4 统一搜索接入层。

只导出最常用的入口；具体适配器都在 ``providers`` 里。

    from app.research.providers import SearchRequest, SearchRouter, fetch_page
"""
from __future__ import annotations

from .providers import (  # noqa: F401
    SearchRequest,
    SearchHit,
    SearchProvider,
    KeyedProvider,
    SearxngProvider,
    BraveProvider,
    TavilyProvider,
    ExaProvider,
    SerperProvider,
    DdgsProvider,
    BingHtmlProvider,
    So360Provider,
    CrossrefProvider,
    OfficialSiteProvider,
    JinaReaderProvider,
    SearchRouter,
    default_providers,
    default_router,
    fetch_page,
    check_url_allowed,
    normalize_url,
    split_site_operators,
    redact,
)

__all__ = [
    "SearchRequest", "SearchHit", "SearchProvider", "KeyedProvider",
    "SearxngProvider", "BraveProvider", "TavilyProvider", "ExaProvider", "SerperProvider",
    "DdgsProvider", "BingHtmlProvider", "So360Provider", "CrossrefProvider",
    "OfficialSiteProvider", "JinaReaderProvider",
    "SearchRouter", "default_providers", "default_router",
    "fetch_page", "check_url_allowed", "normalize_url", "split_site_operators", "redact",
]
