"""
rss.py —— RSS 2.0 / Atom 采集器

要点（任务书 §9）：
- HTTP 200 不等于成功：必须解析出条目才算成功（ok=True 但 items 为空 → EMPTY）；
- 支持 ETag / Last-Modified → 304 视为"无新内容"，不是错误；
- 跟随重定向（http.py 已处理并复检 SSRF）；
- 日期解析：优先 published/updated，解析失败则置 None（**不得用采集时间冒充**）；
- 坏 feed：bozo 但仍有条目则接受并记录；完全解析不出则判 PARSE 错误；
- 增量：由上层按 (ep_id, url) 唯一约束 + guid/content_hash 判重，这里只负责尽量给全量最近条目。
"""
from __future__ import annotations

import calendar
from datetime import datetime, timezone

import feedparser

from ..processing.text import clean_html_text, detect_language, sanitize_html
from .base import CollectedItem, Collector, CollectorResult
from .http import FetchError, fetcher


def _to_dt(struct_time) -> datetime | None:
    if not struct_time:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(struct_time), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _entry_link(e) -> str:
    link = (e.get("link") or "").strip()
    if link:
        return link
    for l in e.get("links") or []:
        if l.get("rel") in (None, "alternate") and l.get("href"):
            return l["href"].strip()
    return (e.get("id") or "").strip() if str(e.get("id", "")).startswith("http") else ""


def _entry_content(e) -> str:
    for key in ("content",):
        val = e.get(key)
        if val:
            for part in val:
                if isinstance(part, dict) and part.get("value"):
                    return part["value"]
    return e.get("summary") or e.get("description") or ""


class RssCollector(Collector):
    name = "rss"

    def collect(self, *, url: str, config: dict | None = None, etag: str | None = None,
                last_modified: str | None = None, cursor: str | None = None) -> CollectorResult:
        cfg = config or {}
        try:
            res = fetcher().get(url, etag=etag, last_modified=last_modified)
        except FetchError as e:
            return CollectorResult(ok=False, error_type=e.error_type, error_message=e.message,
                                   http_status=e.http_status)
        if res.status == 304:
            return CollectorResult(ok=True, items=[], http_status=304, from_cache=True,
                                   etag=etag, last_modified=last_modified,
                                   note="304 Not Modified：无新内容")
        if res.status >= 400:
            return CollectorResult(ok=False, error_type="HTTP",
                                   error_message="HTTP %s" % res.status, http_status=res.status)
        feed = feedparser.parse(res.content)
        if not feed.entries:
            reason = "feed 中没有任何条目"
            if feed.bozo:
                reason += "（XML 解析异常：%s）" % str(getattr(feed, "bozo_exception", ""))[:160]
            return CollectorResult(ok=False, error_type="PARSE", error_message=reason,
                                   http_status=res.status, etag=res.headers.get("etag"),
                                   last_modified=res.headers.get("last-modified"))
        items: list[CollectedItem] = []
        limit = int(cfg.get("max_items") or 60)
        for e in feed.entries[:limit]:
            link = _entry_link(e)
            title = clean_html_text(e.get("title") or "")
            if not link or not title:
                continue
            raw_html = _entry_content(e)
            summary = clean_html_text(raw_html)[:1500]
            items.append(CollectedItem(
                url=link,
                title=title,
                summary=summary,
                content_html=sanitize_html(raw_html)[:200000],
                published_at=_to_dt(e.get("published_parsed")) or _to_dt(e.get("updated_parsed")),
                updated_at=_to_dt(e.get("updated_parsed")),
                guid=(e.get("id") or "").strip() or None,
                language=detect_language(title + " " + summary) or (feed.feed.get("language") or None),
                author=clean_html_text(e.get("author") or "") or None,
                tags=[t.get("term") for t in (e.get("tags") or []) if t.get("term")][:10],
                raw={"feed_title": feed.feed.get("title"), "entry_id": e.get("id"),
                     "link": link},
                content_type_hint=cfg.get("content_type_hint"),
            ))
        if not items:
            return CollectorResult(ok=False, error_type="PARSE",
                                   error_message="条目缺少标题或链接，无法入 库",
                                   http_status=res.status,
                                   etag=res.headers.get("etag"),
                                   last_modified=res.headers.get("last-modified"))
        return CollectorResult(ok=True, items=items, http_status=res.status,
                               etag=res.headers.get("etag"),
                               last_modified=res.headers.get("last-modified"))
