"""
sitemap.py — sitemap / sitemapindex 解析（列表发现路径之一）。

目的：为没有 RSS 的站点提供"有边界、可增量"的入口判断。
不递归抓取整站，只解析一层 sitemapindex（记录子 sitemap 数量与样例）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}


@dataclass
class SitemapSummary:
    ok: bool
    kind: str = "unknown"        # urlset | sitemapindex
    url_count: int = 0
    child_count: int = 0
    with_lastmod: int = 0
    sample_urls: list[str] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "url_count": self.url_count,
                "child_count": self.child_count, "with_lastmod": self.with_lastmod,
                "sample_urls": self.sample_urls[:5], "error": self.error}


def parse_sitemap(data: bytes, max_sample: int = 5) -> SitemapSummary:
    try:
        root = etree.fromstring(data)
    except etree.XMLSyntaxError as exc:
        return SitemapSummary(False, error="xml_syntax: %s" % str(exc)[:200])
    tag = etree.QName(root).localname.lower()
    if tag == "sitemapindex":
        children = root.findall(".//sm:sitemap", NS) or root.findall(".//sitemap")
        locs = [c.findtext("sm:loc", default="", namespaces=NS) or c.findtext("loc", default="")
                for c in children]
        return SitemapSummary(True, kind="sitemapindex", child_count=len(children),
                              sample_urls=[l for l in locs if l][:max_sample])
    if tag == "urlset":
        urls = root.findall(".//sm:url", NS) or root.findall(".//url")
        locs: list[str] = []
        with_mod = 0
        for u in urls:
            loc = u.findtext("sm:loc", default="", namespaces=NS) or u.findtext("loc", default="")
            mod = u.findtext("sm:lastmod", default="", namespaces=NS) or u.findtext("lastmod", default="")
            if loc:
                locs.append(loc)
            if mod:
                with_mod += 1
        return SitemapSummary(True, kind="urlset", url_count=len(locs), with_lastmod=with_mod,
                              sample_urls=locs[:max_sample])
    return SitemapSummary(False, kind=tag, error="unknown_root=%s" % tag)


def discover_from_robots(robots_text: str) -> list[str]:
    return [m.group(1).strip() for m in re.finditer(r"(?im)^\s*sitemap\s*:\s*(\S+)\s*$", robots_text or "")][:10]


NEWS_SITEMAP_HINTS = re.compile(r"(news|latest|post|article|press|update)", re.I)
