"""
html_list.py —— 通用可配置 HTML 列表采集器

为什么不给每个站写一个爬虫：Phase 1 有 1 013 个"结构稳定的列表页"，
它们的差别只是几个 CSS 选择器。用一个配置驱动的适配器 + YAML 规则即可覆盖大部分。

配置字段（config/adapters/*.yaml 里的 html 块）：
  list_selector     列表容器（可选；为空则在全页找条目）
  item_selector     条目节点（必填）
  title_selector    标题节点（相对 item，默认取 item 文本）
  link_selector     链接节点，默认取 item 内第一个 <a href>
  date_selector     时间节点（相对 item）
  summary_selector  摘要节点（可选）
  date_formats      日期格式列表（按顺序尝试）
  max_items         单页最多取多少条
  max_pages         翻页上限（1 = 不翻页）
  next_selector     下一页链接的 CSS 选择器（可选）
  url_pattern       只保留 href 匹配该正则的链接（过滤导航）
  base_url          拼接相对链接

安全：只抓允许自动访问的页面；遇到登录/验证码/付费墙标记时返回 ACCESS_RESTRICTED，绝不绕过。
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..processing.text import clean_html_text, detect_language
from .base import CollectedItem, Collector, CollectorResult
from .http import FetchError, fetcher

BLOCK_MARKERS = [
    ("captcha", "ACCESS_RESTRICTED"), ("cf-challenge", "ACCESS_RESTRICTED"),
    ("just a moment", "ACCESS_RESTRICTED"), ("enable javascript", "ACCESS_RESTRICTED"),
    ("sign in to continue", "AUTH_REQUIRED"), ("log in to continue", "AUTH_REQUIRED"),
    ("subscriber-only", "PAID_REQUIRED"), ("subscribe to read", "PAID_REQUIRED"),
    ("403 forbidden", "ACCESS_RESTRICTED"), ("access denied", "ACCESS_RESTRICTED"),
]

DATE_PATTERNS = [
    "%Y-%m-%d", "%Y/%m/%d", "%d %B %Y", "%B %d, %Y", "%d.%m.%Y", "%Y年%m月%d日",
    "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%d/%m/%Y", "%b %d, %Y", "%Y-%m",
]


def parse_date(text: str, formats: list[str] | None = None) -> datetime | None:
    """解析列表页上的日期文本；失败返回 None（未知就是未知）"""
    if not text:
        return None
    t = re.sub(r"\s+", " ", text.strip())
    t = re.sub(r"(\d+)(st|nd|rd|th)", r"\1", t)
    for fmt in (formats or DATE_PATTERNS):
        try:
            dt = datetime.strptime(t[:len(datetime.now().strftime(fmt)) + 2].strip(), fmt)
            return dt.replace(tzinfo=timezone.utc)
        except ValueError:
            continue
    m = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", t)
    if m:
        try:
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                            tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


class HtmlListCollector(Collector):
    name = "html"

    def collect(self, *, url: str, config: dict | None = None, etag: str | None = None,
                last_modified: str | None = None, cursor: str | None = None) -> CollectorResult:
        cfg = config or {}
        if not cfg.get("item_selector"):
            return CollectorResult(ok=False, error_type="CONFIG",
                                   error_message="缺少 item_selector（未配置适配器）")
        items: list[CollectedItem] = []
        page_url = url
        max_pages = max(1, int(cfg.get("max_pages") or 1))
        max_items = int(cfg.get("max_items") or 30)
        last_status = None
        seen: set[str] = set()
        for page in range(max_pages):
            try:
                res = fetcher().get(page_url)
            except FetchError as e:
                if page == 0:
                    return CollectorResult(ok=False, error_type=e.error_type,
                                           error_message=e.message, http_status=e.http_status)
                break
            last_status = res.status
            if res.status in (401, 403, 429, 451) or res.status >= 500:
                if page == 0:
                    return CollectorResult(ok=False, error_type="HTTP",
                                           error_message="HTTP %s" % res.status,
                                           http_status=res.status)
                break
            html = res.text
            low = html[:8000].lower()
            for marker, etype in BLOCK_MARKERS:
                if marker in low and len(html) < 20000:
                    return CollectorResult(ok=False, error_type=etype,
                                           error_message="页面被 %s 拦截（不绕过）" % marker,
                                           http_status=res.status)
            soup = BeautifulSoup(html, "lxml")
            scope = soup
            if cfg.get("list_selector"):
                scope = soup.select_one(cfg["list_selector"]) or soup
            nodes = scope.select(cfg["item_selector"])[:max_items]
            pattern = cfg.get("url_pattern")
            base = cfg.get("base_url") or "%s://%s" % (urlparse(page_url).scheme,
                                                       urlparse(page_url).netloc)
            for n in nodes:
                a = n.select_one(cfg.get("link_selector") or "a[href]")
                href = (a.get("href") if a else "") or ""
                if not href or href.startswith(("#", "javascript:", "mailto:")):
                    continue
                full = urljoin(base, href.strip())
                if pattern and not re.search(pattern, full):
                    continue
                if full in seen:
                    continue
                seen.add(full)
                tnode = n.select_one(cfg["title_selector"]) if cfg.get("title_selector") else None
                title = clean_html_text(tnode.get_text(" ") if tnode else
                                        (a.get_text(" ") if a else n.get_text(" ")))
                if not title or len(title) < 4:
                    continue
                dnode = n.select_one(cfg["date_selector"]) if cfg.get("date_selector") else None
                published = parse_date(dnode.get_text(" ") if dnode else "",
                                       cfg.get("date_formats"))
                snode = n.select_one(cfg["summary_selector"]) if cfg.get("summary_selector") else None
                summary = clean_html_text(snode.get_text(" "))[:600] if snode else ""
                items.append(CollectedItem(
                    url=full, title=title[:400], summary=summary,
                    published_at=published, language=detect_language(title),
                    content_type_hint=cfg.get("content_type_hint"),
                    raw={"source_page": page_url, "date_text": (dnode.get_text(" ") if dnode else None)},
                ))
            # 翻页
            if cfg.get("next_selector"):
                nx = soup.select_one(cfg["next_selector"])
                if not nx or not nx.get("href"):
                    break
                page_url = urljoin(base, nx["href"])
            else:
                break
        if not items:
            return CollectorResult(ok=True, items=[], http_status=last_status,
                                   note="列表页未解析出条目：可能需要更新选择器（ADAPTER）")
        return CollectorResult(ok=True, items=items, http_status=last_status)
