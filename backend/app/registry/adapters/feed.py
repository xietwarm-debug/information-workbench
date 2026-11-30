"""
adapters/feed.py —— RSS 2.0 / Atom / RDF 适配器（移植 se_v06/feeds.py）

判定口径（architecture_v06 §4.1 表格）：
  sample_obtained = entry ≥ 1
  sample_parsed   = ≥1 条有 link，且（≥1 条有日期 或 ≥1 条正文 > 300 字符）
另外产出 `date_field_coverage` / `content_field_coverage`——这是 §6.1 H7「日期字段消失」漂移检测的
基线来源，也是"条目字段覆盖率"的可审计证据。

坏 feed 的处理（与 collectors/rss.py:71-78 一致，但更细）：
- bozo 但有条目 → ok=True + issue `FEED_BOZO`（不丢数据，也不假装干净）；
- 解析不出任何条目 → `ErrorType.PARSE`，绝不抛异常（探测流水线不能被一条坏 feed 打断）。
"""
from __future__ import annotations

import calendar
from dataclasses import dataclass, field
from datetime import datetime, timezone

import feedparser

from ...collectors.base import CollectedItem
from ...processing.text import clean_html_text, detect_language, sanitize_html
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

MIN_USABLE_TEXT = 300

#: "feed 已经给到可用正文"的**转发线**。与 `processing/extract.py::MIN_BODY_CHARS`（200）同源：
#: 低于它的文本转发进 `content_html` 只会让下游把它当全文，所以宁可不转发、留给详情页兜底。
#: 与 `MIN_USABLE_TEXT`(300) 分开：后者是 architecture_v06 §4.1 的**能力判定**阈值，
#: 前者决定"这段文本要不要作为正文交出去"——用途不同，不能共用一个常量。
FORWARD_MIN_BODY_CHARS = 200


def _dt(struct_time) -> datetime | None:
    if not struct_time:
        return None
    try:
        return datetime.fromtimestamp(calendar.timegm(struct_time), tz=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


@dataclass
class FeedItem:
    """单条 feed 条目。**正文必须原样带出来**（v0.6.2 AUD-COL-01 修复）。

    修复前后的事实：v0.6.1 这里只有 `summary_len` / `content_len` 两个**长度**，
    `FeedAdapter` 构造 `CollectedItem` 时把 `summary` / `content_html` 写死成空串，
    而 `AdapterResult.text_chars` 却用 `content_len` 报告"有正文"——
    能力指标说 2441 字、落库材料 0 字（审计 AUD-COL-01，证据 collection_probe.json）。
    现在条目按**实际文本**落 `summary_text` / `content_text`，同时保留原始 HTML
    （`summary_html` / `content_html`），长度变成派生属性，指标与材料同源。
    """
    title: str
    link: str
    #: `<description>` / Atom `<summary>` 的原文（HTML）与其纯文本
    summary_html: str = ""
    summary_text: str = ""
    #: `<content:encoded>` / Atom `<content>` 的原文（HTML）与其纯文本
    content_html: str = ""
    content_text: str = ""
    published: str | None = None
    published_source: str | None = None
    updated: str | None = None
    author: str | None = None
    guid: str | None = None
    tags: list[str] = field(default_factory=list)

    # ---- 派生量：长度一律由**实际文本**算出，不再是可以和正文脱钩的独立字段
    @property
    def summary_len(self) -> int:
        return len(self.summary_text or "")

    @property
    def content_len(self) -> int:
        return len(self.content_text or "")

    @property
    def body_html(self) -> str:
        """条目自带的可作正文的 HTML：`content:encoded` 优先，RSS 2.0 的
        `<description>`（经常就是全文）次之。空串 = feed 没给正文。"""
        if len(self.content_text or "") >= len(self.summary_text or ""):
            return self.content_html or ""
        return self.summary_html or ""

    @property
    def body_text(self) -> str:
        return self.content_text if self.content_len >= self.summary_len else self.summary_text

    @property
    def has_fulltext(self) -> bool:
        """feed 是否已给到**可用正文**（实际文本 ≥ FORWARD_MIN_BODY_CHARS）。"""
        return max(self.summary_len, self.content_len) >= FORWARD_MIN_BODY_CHARS

    def content_grade_hint(self) -> str:
        """条目侧的内容分级提示（与 ingest_bridge 的分级同名，供审计对齐）。"""
        if self.has_fulltext:
            return "FULLTEXT"
        if self.summary_len or self.content_len:
            return "SUMMARY"
        return "METADATA"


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
    """解析 feed 字节流（feedparser），返回结构化摘要；绝不抛异常。"""
    try:
        feed = feedparser.parse(data)
    except Exception as exc:  # noqa: BLE001 —— feedparser 理论上不抛，兜底仍要有
        return FeedSummary(ok=False, parse_error="%s: %s" % (type(exc).__name__,
                                                             str(exc)[:200]))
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
        content_html = ""
        for part in (e.get("content") or []):
            if isinstance(part, dict) and part.get("value"):
                content_html = part["value"]
                break
        summary_html = (e.get("summary") or e.get("description") or "")
        pub = _dt(e.get("published_parsed"))
        upd = _dt(e.get("updated_parsed"))
        items.append(FeedItem(
            title=(e.get("title") or "").strip()[:300],
            link=link,
            # ★ AUD-COL-01：正文的实际文本必须留下（HTML 也留下，供 L1 feed_fulltext 复用）
            summary_html=summary_html,
            summary_text=clean_html_text(summary_html),
            content_html=content_html,
            content_text=clean_html_text(content_html),
            published=pub.isoformat() if pub else None,
            published_source="published" if pub else ("updated" if upd else None),
            updated=upd.isoformat() if upd else None,
            author=(e.get("author") or None),
            guid=(e.get("id") or None),
            tags=[t.get("term") for t in (e.get("tags") or [])
                  if isinstance(t, dict) and t.get("term")][:12],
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
            "with_published": round(sum(1 for i in items if i.published) / n, 3),
            "with_any_date": round(sum(1 for i in items if i.published or i.updated) / n, 3),
            "with_updated": round(sum(1 for i in items if i.updated) / n, 3),
        },
        content_field_coverage={
            "with_summary": round(sum(1 for i in items if i.summary_len > 0) / n, 3),
            "with_content": round(sum(1 for i in items if i.content_len > 0) / n, 3),
            "with_body_text": round(sum(1 for i in items if i.body_text) / n, 3),
            "with_fulltext_gt_%d" % FORWARD_MIN_BODY_CHARS:
                round(sum(1 for i in items if i.has_fulltext) / n, 3),
            "with_link": round(sum(1 for i in items if i.link) / n, 3),
            "with_guid": round(sum(1 for i in items if i.guid) / n, 3),
            "with_author": round(sum(1 for i in items if i.author) / n, 3),
        },
    )


def detect_feed_in_html(html: bytes) -> list[str]:
    """在 HTML 中找 <link rel=alternate type=application/rss+xml> 之类订阅发现线索。"""
    import re

    text = html[:200000].decode("utf-8", "replace")
    found: list[str] = []
    for m in re.finditer(r"<link[^>]+type=[\"'](application/(?:rss|atom)\+xml)[\"'][^>]*>",
                         text, re.I):
        tag = m.group(0)
        href = re.search(r"href=[\"']([^\"']+)[\"']", tag, re.I)
        title = re.search(r"title=[\"']([^\"']*)[\"']", tag, re.I)
        if href:
            found.append("%s|%s" % (href.group(1), title.group(1) if title else ""))
    return found[:10]


class FeedAdapter(Adapter):
    """feed 适配器：一次请求 + 一次解析，产出条目与字段覆盖率。"""
    kind = "feed"
    adapter_name = "feed_default"
    degradation_path = "feed_to_html_list"
    default_config = {"max_items": 60}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx)

    # ------------------------------------------------------------------ 内部
    def _run(self, ctx: AdapterContext) -> AdapterResult:
        out, early = fetch_once(ctx, accept="application/rss+xml, application/atom+xml, "
                                           "application/xml;q=0.9, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        summary = parse_feed(out.content, max_items=max(1, int(ctx.max_items)))
        res = AdapterResult(
            ok=bool(summary.ok), items=[], http_status=out.status,
            etag=out.etag, last_modified=out.last_modified,
            requests_used=ctx.budget.used, elapsed_ms=out.total_ms,
            bytes_received=out.bytes_received, observed_format=det.fmt,
            final_url=out.final_url, content_type=out.content_type, encoding=det.encoding,
            truncated=out.truncated,
            levels={"sample_obtained": False, "sample_parsed": False},
            raw={"detect": det.as_dict(),
                 "feed": {"version": summary.version, "feed_title": summary.feed_title,
                          "entry_count": summary.entry_count,
                          "date_field_coverage": summary.date_field_coverage,
                          "content_field_coverage": summary.content_field_coverage,
                          "bozo": summary.bozo, "bozo_exception": summary.bozo_exception}},
        )

        if not summary.ok:
            res.ok = False
            res.error_type = ErrorType.PARSE.value
            res.reason_code = "PARSE_NO_ENTRIES" if det.fmt in ("rss", "atom", "rdf",
                                                                "xml_other") else \
                "KIND_FORMAT_MISMATCH"
            res.error_message = ("feed 解析不出任何条目（%s）" % (summary.parse_error or "empty"))
            res.note = ("声明为 feed 但实测格式是 %s：站点可能改版"
                        % det.fmt) if res.reason_code == "KIND_FORMAT_MISMATCH" else None
            res.add_issue("PARSE_EMPTY" if res.reason_code == "PARSE_NO_ENTRIES"
                          else "KIND_FORMAT_MISMATCH",
                          severity="error" if res.reason_code == "PARSE_NO_ENTRIES" else "warning",
                          field_="endpoint",
                          message=(summary.bozo_exception or res.error_message or "")[:300])
            if det.fmt not in ("rss", "atom", "rdf", "xml_other"):
                resume_feeds = detect_feed_in_html(out.content)
                if resume_feeds:
                    res.raw["discovered_feeds"] = resume_feeds
            return res

        if summary.bozo:
            res.add_issue("FEED_BOZO", severity="warning", field_="endpoint",
                          message=("XML 不规范但仍有条目：%s"
                                   % (summary.bozo_exception or ""))[:300])

        items: list[CollectedItem] = []
        for it in summary.items:
            if not it.title or not it.link:
                continue
            # ★ AUD-COL-01：feed 给了正文就**原样透传**（`summary` 与 `content_html` 分别保留）；
            #   只有拿到 ≥MIN_USABLE_TEXT 的实际文本才算"完整原文"，此时下游不再请求详情页。
            fulltext = it.has_fulltext
            items.append(CollectedItem(
                url=it.link,
                title=clean_html_text(it.title)[:400] or it.title[:400],
                summary=it.summary_text,
                content_html=(it.body_html if fulltext else ""),
                published_at=_parse_iso(it.published) or _parse_iso(it.updated),
                updated_at=_parse_iso(it.updated),
                guid=(it.guid or "").strip() or None,
                language=detect_language(it.title) or summary.language,
                author=clean_html_text(it.author or "") or None,
                tags=list(it.tags),
                raw={"feed_title": summary.feed_title, "entry_id": it.guid,
                     "link": it.link,
                     "summary_chars": it.summary_len,
                     "content_chars": it.content_len,
                     "body_chars": len(it.body_text),
                     "has_fulltext": fulltext,
                     "content_grade_hint": it.content_grade_hint(),
                     # 兼容 v0.6.1 的键名（审计脚本/面板按这两个键读"字段是否在"）
                     "summary_len": it.summary_len, "content_len": it.content_len},
            ))
        res.items = items[: max(1, int(ctx.max_items))]
        res.sample_count = summary.entry_count

        with_link = sum(1 for i in summary.items if i.link)
        with_date = sum(1 for i in summary.items if i.published or i.updated)
        # RSS 2.0 的正文常放在 <description>（→ summary_text），content:encoded 才是 content_text；
        # 两者取大者才算"这篇有正文"，否则只有 description 的 feed 会被误判成"无正文"。
        with_content = sum(1 for i in summary.items if i.has_fulltext)
        res.levels["sample_obtained"] = summary.entry_count >= 1
        res.levels["sample_parsed"] = with_link >= 1 and (with_date >= 1 or with_content >= 1)
        res.date_available = with_date >= 1
        res.date_source = "feed_published" if with_date else None
        # ★ AUD-COL-01：这里必须与真正交给 CollectedItem 的文本同源（修复前用的是 HTML 长度，
        #   于是"报告有正文、材料正文为空"这种不自洽可以长期存在）。
        res.text_chars = max((len(i.body_text) for i in summary.items), default=0)
        res.raw["item_quality"] = {"with_link": with_link, "with_date": with_date,
                                   "with_content_gt_%d" % MIN_USABLE_TEXT: with_content,
                                   "with_body_text": sum(1 for i in summary.items
                                                         if i.body_text),
                                   "forwarded_summary": sum(1 for i in items if i.summary),
                                   "forwarded_content_html": sum(1 for i in items
                                                                 if i.content_html),
                                   "total_sampled": len(summary.items)}
        if items and not res.levels["sample_parsed"]:
            res.add_issue("PARSE_INCOMPLETE", severity="warning", field_="items",
                          message="条目可得但缺少链接/日期/正文，字段不足以稳定入库")
        res.detail_url = next((i.url for i in items if i.url), None)
        if not res.note:
            res.note = "%d 条目（%s）" % (len(items), det.fmt)
        return res


def _parse_iso(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


ADAPTER = FeedAdapter()
