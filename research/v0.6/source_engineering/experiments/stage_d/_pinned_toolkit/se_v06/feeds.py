"""
feeds.py — RSS 2.0 / Atom / RDF 解析与结构化摘要。

只回答"这个入口能不能稳定解析出条目、条目里有没有日期/正文"，
不替上层做入库决策。
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import datetime, timezone

import feedparser


def _dt(struct_time) -> datetime | None:
    if not struct_time:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(struct_time), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class FeedItem:
    title: str
    link: str
    summary_len: int = 0
    content_len: int = 0
    published: str | None = None
    published_source: str | None = None
    updated: str | None = None
    author: str | None = None
    guid: str | None = None
    tags: list[str] = field(default_factory=list)


@dataclass
class FeedSummary:
    ok: bool
    version: str | None = None
    feed_title: str | None = None
    feed_link: str | None = None
    language: str | None = None
    entry_count: int = 0
    items: list[FeedItem] = field(default_factory=list)
    bozo: bool = False
    bozo_exception: str | None = None
    parse_error: str | None = None
    date_field_coverage: dict = field(default_factory=dict)
    content_field_coverage: dict = field(default_factory=dict)


def parse_feed(data: bytes, max_items: int = 30) -> FeedSummary:
    feed = feedparser.parse(data)
    if not feed.entries:
        return FeedSummary(
            ok=False,
            version=getattr(feed, "version", None),
            feed_title=(feed.feed or {}).get("title"),
            bozo=bool(feed.bozo),
            bozo_exception=str(getattr(feed, "bozo_exception", ""))[:300],
            parse_error="no entries parsed",
        )

    items: list[FeedItem] = []
    for e in feed.entries[:max_items]:
        link = (e.get("link") or "").strip()
        if not link:
            for l in e.get("links") or []:
                if l.get("rel") in (None, "alternate") and l.get("href"):
                    link = l["href"].strip()
                    break
        content_val = ""
        for part in (e.get("content") or []):
            if isinstance(part, dict) and part.get("value"):
                content_val = part["value"]
                break
        pub = _dt(e.get("published_parsed"))
        upd = _dt(e.get("updated_parsed"))
        items.append(FeedItem(
            title=(e.get("title") or "").strip()[:300],
            link=link,
            summary_len=len(e.get("summary") or e.get("description") or ""),
            content_len=len(content_val),
            published=pub.isoformat() if pub else None,
            published_source="published" if pub else ("updated" if upd else None),
            updated=upd.isoformat() if upd else None,
            author=(e.get("author") or None),
            guid=(e.get("id") or None),
            tags=[t.get("term") for t in (e.get("tags") or []) if isinstance(t, dict) and t.get("term")][:12],
        ))

    n = max(1, len(items))
    return FeedSummary(
        ok=True,
        version=getattr(feed, "version", None),
        feed_title=(feed.feed or {}).get("title"),
        feed_link=(feed.feed or {}).get("link"),
        language=(feed.feed or {}).get("language"),
        entry_count=len(feed.entries),
        items=items,
        bozo=bool(feed.bozo),
        bozo_exception=str(getattr(feed, "bozo_exception", ""))[:300] if feed.bozo else None,
        date_field_coverage={
            "with_published": sum(1 for i in items if i.published) / n,
            "with_any_date": sum(1 for i in items if i.published or i.updated) / n,
            "with_updated": sum(1 for i in items if i.updated) / n,
        },
        content_field_coverage={
            "with_summary": sum(1 for i in items if i.summary_len > 0) / n,
            "with_content": sum(1 for i in items if i.content_len > 0) / n,
            "with_link": sum(1 for i in items if i.link) / n,
            "with_guid": sum(1 for i in items if i.guid) / n,
            "with_author": sum(1 for i in items if i.author) / n,
        },
    )


def detect_feed_in_html(html: bytes) -> list[str]:
    """在 HTML 中查找 <link rel=alternate type=application/rss+xml> 等订阅发现线索。"""
    import re

    text = html[:200000].decode("utf-8", "replace")
    found: list[str] = []
    for m in re.finditer(
        r"<link[^>]+type=[\"'](application/(?:rss|atom)\+xml)[\"'][^>]*>", text, re.I
    ):
        tag = m.group(0)
        href = re.search(r"href=[\"']([^\"']+)[\"']", tag, re.I)
        title = re.search(r"title=[\"']([^\"']*)[\"']", tag, re.I)
        if href:
            found.append("%s|%s" % (href.group(1), title.group(1) if title else ""))
    return found[:10]
