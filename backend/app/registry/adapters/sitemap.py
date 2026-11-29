"""
adapters/sitemap.py —— sitemap / sitemapindex 适配器（移植 se_v06/sitemap.py）

用途：给没有 RSS 的站点提供"有边界、可增量"的入口判定。
克制点：只解析一层——sitemapindex 只报告子 sitemap 数量与样例，**不递归抓整站**
（递归会让一个源变成无界采集，违背"每源 ≤3 次请求"的预算约定）。
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from lxml import etree

from ...collectors.base import CollectedItem
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}
NEWS_SITEMAP_HINTS = re.compile(r"(news|latest|post|article|press|update)", re.I)


@dataclass
class SitemapSummary:
    ok: bool
    kind: str = "unknown"        # urlset | sitemapindex
    url_count: int = 0
    child_count: int = 0
    with_lastmod: int = 0
    sample_urls: list[str] = field(default_factory=list)
    entries: list[dict] = field(default_factory=list)
    error: str | None = None

    def to_dict(self) -> dict:
        return {"ok": self.ok, "kind": self.kind, "url_count": self.url_count,
                "child_count": self.child_count, "with_lastmod": self.with_lastmod,
                "sample_urls": self.sample_urls[:5], "error": self.error}


def _text(node, path: str) -> str:
    return (node.findtext("sm:" + path, default="", namespaces=NS)
            or node.findtext(path, default="") or "")


def parse_sitemap(data: bytes, max_sample: int = 5, max_entries: int = 60) -> SitemapSummary:
    """解析一层 sitemap；XML 语法错误返回 ok=False（不抛异常）。"""
    try:
        root = etree.fromstring(data)
    except (etree.XMLSyntaxError, ValueError) as exc:
        return SitemapSummary(False, error="xml_syntax: %s" % str(exc)[:200])
    tag = etree.QName(root).localname.lower()
    if tag == "sitemapindex":
        children = root.findall(".//sm:sitemap", NS) or root.findall(".//sitemap")
        locs = [_text(c, "loc") for c in children]
        mods = [_text(c, "lastmod") for c in children]
        entries = [{"loc": loc, "lastmod": mod} for loc, mod in zip(locs, mods) if loc]
        return SitemapSummary(True, kind="sitemapindex", child_count=len(children),
                              with_lastmod=sum(1 for m in mods if m),
                              sample_urls=[e["loc"] for e in entries[:max_sample]],
                              entries=entries[:max_entries])
    if tag == "urlset":
        urls = root.findall(".//sm:url", NS) or root.findall(".//url")
        entries: list[dict] = []
        for u in urls:
            loc = _text(u, "loc")
            mod = _text(u, "lastmod")
            if loc:
                entries.append({"loc": loc, "lastmod": mod})
        return SitemapSummary(True, kind="urlset", url_count=len(entries),
                              with_lastmod=sum(1 for e in entries if e["lastmod"]),
                              sample_urls=[e["loc"] for e in entries[:max_sample]],
                              entries=entries[:max_entries])
    return SitemapSummary(False, kind=tag, error="unknown_root=%s" % tag)


def discover_from_robots(robots_text: str) -> list[str]:
    """从 robots.txt 的 Sitemap: 行发现 sitemap（探测期补入口用）。"""
    return [m.group(1).strip()
            for m in re.finditer(r"(?im)^\s*sitemap\s*:\s*(\S+)\s*$", robots_text or "")][:10]


class SitemapAdapter(Adapter):
    kind = "sitemap"
    adapter_name = "sitemap_default"
    degradation_path = "sitemap_to_html_list"
    default_config = {"max_items": 60}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def _run(self, ctx: AdapterContext) -> AdapterResult:
        out, early = fetch_once(ctx, accept="application/xml;q=0.9, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        sm = parse_sitemap(out.content, max_entries=max(1, int(ctx.max_items)))
        res = AdapterResult(ok=sm.ok, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt, final_url=out.final_url,
                            content_type=out.content_type, encoding=det.encoding,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict(), "sitemap": sm.to_dict()})
        if not sm.ok:
            res.ok = False
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "SITEMAP_PARSE_ERROR"
            res.error_message = "sitemap 解析失败：%s" % (sm.error or "")
            res.add_issue("PARSE_ERROR", severity="error", field_="endpoint",
                          message=res.error_message[:300])
            return res

        items: list[CollectedItem] = []
        for entry in sm.entries:
            loc = entry["loc"]
            items.append(CollectedItem(
                url=loc, title=loc.rstrip("/").rsplit("/", 1)[-1][:200] or loc[:200],
                published_at=None,
                raw={"lastmod": entry.get("lastmod"), "sitemap_kind": sm.kind},
            ))
        res.items = items
        res.sample_count = sm.url_count or sm.child_count
        res.levels["sample_obtained"] = bool(sm.url_count or sm.child_count)
        res.levels["sample_parsed"] = bool(sm.url_count > 0 or sm.child_count > 0)
        res.date_available = sm.with_lastmod > 0
        res.date_source = "sitemap_lastmod" if res.date_available else None
        res.detail_url = next((e["loc"] for e in sm.entries if e["loc"]), None)
        if sm.kind == "sitemapindex":
            res.note = ("sitemapindex：%d 个子 sitemap，需再取 1 层才能拿到内容 URL"
                        % sm.child_count)
            res.add_issue("SITEMAP_INDEX_ONLY", severity="warning", field_="endpoint",
                          message=res.note)
        else:
            res.note = "%d 个 URL（lastmod %d）" % (sm.url_count, sm.with_lastmod)
        return res


ADAPTER = SitemapAdapter()
