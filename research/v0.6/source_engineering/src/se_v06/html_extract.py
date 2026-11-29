"""
html_extract.py — HTML 正文提取适配器栈（Stage D 的核心）。

适配器（可独立启停）：
  trafilatura   —— 主适配器，多语言、带元数据抽取
  readability   —— readability-lxml，DOM 清洗类
  bs4_heuristic —— 自研块密度启发式（对照组 / 降级路径）
  selector      —— 站点级 CSS 选择器（人工维护，最后手段）

每个适配器输出统一的 ExtractionResult，并附带质量指纹：
  * text 长度、段落数、平均句长
  * 链接密度、导航噪声词比例、重复行比例
  * 表格保留数量
  * 标题/作者/日期（来自同一适配器，便于归因）
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

NAV_WORDS = (
    "首页", "登录", "注册", "订阅", "分享", "评论", "推荐阅读", "相关阅读", "Copyright",
    "版权所有", "隐私政策", "服务条款", "联系我们", "关于我们", "网站地图", "广告",
    "Sign in", "Sign up", "Log in", "Subscribe", "Newsletter", "Cookie", "Privacy Policy",
    "Terms of Service", "All rights reserved", "Share", "Advertisement", "Skip to content",
    "Read more", "More", "Home", "Menu", "Search",
)

BOILERPLATE_LINE = re.compile(
    r"^(首页|登录|注册|订阅|分享|评论|上一篇|下一篇|相关推荐|返回顶部|copyright|all rights reserved)\b",
    re.I,
)


@dataclass
class ExtractionResult:
    adapter: str
    ok: bool
    text: str = ""
    title: str | None = None
    author: str | None = None
    date: str | None = None
    date_source: str | None = None
    table_count: int = 0
    image_count: int = 0
    error: str | None = None
    elapsed_ms: int = 0
    metrics: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {
            "adapter": self.adapter,
            "ok": self.ok,
            "char_len": len(self.text),
            "title": self.title,
            "author": self.author,
            "date": self.date,
            "date_source": self.date_source,
            "table_count": self.table_count,
            "image_count": self.image_count,
            "error": self.error,
            "elapsed_ms": self.elapsed_ms,
        }
        d.update(self.metrics)
        return d


def _text_metrics(text: str) -> dict:
    if not text:
        return {"paragraphs": 0, "link_density": 0.0, "nav_word_hits": 0,
                "nav_ratio": 0.0, "dup_line_ratio": 0.0, "avg_line_len": 0.0}
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    nav_hits = sum(1 for l in lines if any(w in l for w in NAV_WORDS)) + \
        sum(1 for l in lines if BOILERPLATE_LINE.match(l))
    seen: dict[str, int] = {}
    for l in lines:
        seen[l] = seen.get(l, 0) + 1
    dup = sum(c - 1 for c in seen.values() if c > 1)
    return {
        "paragraphs": len(lines),
        "nav_word_hits": nav_hits,
        "nav_ratio": round(nav_hits / max(1, len(lines)), 4),
        "dup_line_ratio": round(dup / max(1, len(lines)), 4),
        "avg_line_len": round(sum(len(l) for l in lines) / max(1, len(lines)), 1),
        "link_density": 0.0,  # 由各自的适配器补充
    }


def _clean(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# --------------------------------------------------------------------------
# Adapter 1: trafilatura
# --------------------------------------------------------------------------
def extract_trafilatura(html: str, url: str = "") -> ExtractionResult:
    import time

    t0 = time.monotonic()
    try:
        import trafilatura
        from trafilatura.settings import use_config
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("trafilatura", False, error="import failed: %s" % exc)

    try:
        cfg = use_config()
        cfg.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")
        # 注意：with_metadata 必须为 False。trafilatura 2.x 在 output_format="txt" 且
        # with_metadata=True 时会把 title/url/hostname/... 以 YAML 头写进 txt 正文，
        # 污染正文长度与首段内容（Stage D 实测 29/31 篇受影响）。
        # 元数据另走 extract_metadata，二者互不干扰。
        raw = trafilatura.extract(
            html, url=url or None, output_format="txt", include_comments=False,
            include_tables=True, favor_recall=True, config=cfg,
            with_metadata=False,
        )
        text = _clean(raw or "")
        m: dict = _text_metrics(text)
        meta = {}
        try:
            tree = trafilatura.extract_metadata(html, default_url=url or None)
            if tree is not None:
                meta = {
                    "title": tree.title, "author": tree.author,
                    "date": tree.date, "sitename": tree.sitename,
                }
        except Exception:  # noqa: BLE001
            meta = {}
        tables = html.lower().count("<table")
        m["tables_in_html"] = tables
        return ExtractionResult(
            "trafilatura", bool(text), text=text,
            title=meta.get("title"), author=meta.get("author"),
            date=meta.get("date"), date_source="trafilatura_metadata" if meta.get("date") else None,
            table_count=tables,
            elapsed_ms=int((time.monotonic() - t0) * 1000),
            metrics=m,
        )
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("trafilatura", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# --------------------------------------------------------------------------
# Adapter 2: readability-lxml
# --------------------------------------------------------------------------
def extract_readability(html: str, url: str = "") -> ExtractionResult:
    import time

    t0 = time.monotonic()
    try:
        from readability import Document
        from lxml import html as lxml_html
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("readability", False, error="import failed: %s" % exc)
    try:
        doc = Document(html)
        summary_html = doc.summary(html_partial=True)
        title = doc.short_title()
        tree = lxml_html.fromstring(summary_html) if summary_html.strip() else None
        text = _clean(tree.text_content() if tree is not None else "")
        links = tree.findall(".//a") if tree is not None else []
        link_text = sum(len("".join(a.itertext())) for a in links)
        m = _text_metrics(text)
        m["link_density"] = round(link_text / max(1, len(text)), 4)
        tables = len(tree.findall(".//table")) if tree is not None else 0
        m["tables_in_html"] = tables
        imgs = len(tree.findall(".//img")) if tree is not None else 0
        return ExtractionResult("readability", bool(text), text=text, title=title,
                                table_count=tables, image_count=imgs,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("readability", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# --------------------------------------------------------------------------
# Adapter 3: bs4 块密度启发式（降级路径 / 对照）
# --------------------------------------------------------------------------
DROP_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "aside", "form",
             "iframe", "svg", "button", "select", "input")


def extract_bs4_heuristic(html: str, url: str = "") -> ExtractionResult:
    import time

    t0 = time.monotonic()
    try:
        from bs4 import BeautifulSoup
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("bs4_heuristic", False, error="import failed: %s" % exc)
    try:
        soup = BeautifulSoup(html, "lxml")
        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else None
        # JSON-LD / meta 作者
        author = None
        for name in ("author", "article:author", "twitter:creator"):
            tag = soup.find("meta", attrs={"name": name}) or soup.find("meta", attrs={"property": name})
            if tag and tag.get("content"):
                author = tag["content"].strip()[:120]
                break
        tables_html = soup.find_all("table")
        table_count = len(tables_html)

        for t in soup.find_all(DROP_TAGS):
            t.decompose()

        # 选正文容器：class/id 命中正文关键词，否则按块打分选最优
        candidates = []
        kw = re.compile(r"(article|content|post|entry|main|body|detail|text|正文|内容)", re.I)
        for el in soup.find_all(["article", "div", "section", "main"]):
            ident = " ".join([el.get("class") and " ".join(el.get("class")) or "", el.get("id") or ""])
            p_text = el.find_all("p")
            chars = sum(len(p.get_text(" ", strip=True)) for p in p_text)
            if chars < 120:
                continue
            score = chars + (400 if kw.search(ident) else 0) + min(len(p_text), 40) * 20
            candidates.append((score, el, chars))
        if not candidates:
            body = soup.find("body") or soup
            text = _clean(body.get_text("\n", strip=True))
        else:
            candidates.sort(key=lambda x: -x[0])
            text = _clean("\n".join(
                p.get_text(" ", strip=True) for p in candidates[0][1].find_all(["p", "li", "h2", "h3", "td"])
            ))
        m = _text_metrics(text)
        m["tables_in_html"] = table_count
        m["link_density"] = round(
            sum(len(a.get_text(strip=True)) for a in soup.find_all("a")) / max(1, len(text)), 4)
        return ExtractionResult("bs4_heuristic", bool(text), text=text, title=title,
                                author=author, table_count=table_count,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("bs4_heuristic", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# --------------------------------------------------------------------------
# Adapter 4: 站点级 CSS 选择器（人工维护）
# --------------------------------------------------------------------------
def extract_selector(html: str, selectors: list[str], url: str = "") -> ExtractionResult:
    import time

    t0 = time.monotonic()
    if not selectors:
        return ExtractionResult("selector", False, error="no selectors configured")
    try:
        from bs4 import BeautifulSoup
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("selector", False, error="import failed: %s" % exc)
    try:
        soup = BeautifulSoup(html, "lxml")
        parts: list[str] = []
        used = None
        for sel in selectors:
            try:
                nodes = soup.select(sel)
            except Exception:  # noqa: BLE001
                continue
            if nodes:
                txt = _clean("\n".join(n.get_text("\n", strip=True) for n in nodes))
                if len(txt) > len("\n".join(parts)):
                    parts = [txt]
                    used = sel
        text = _clean("\n".join(parts))
        m = _text_metrics(text)
        m["matched_selector"] = used
        return ExtractionResult("selector", bool(text), text=text,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("selector", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


ADAPTERS = {
    "trafilatura": extract_trafilatura,
    "readability": extract_readability,
    "bs4_heuristic": extract_bs4_heuristic,
}


def run_all(html: str, url: str = "") -> dict[str, ExtractionResult]:
    return {name: fn(html, url) for name, fn in ADAPTERS.items()}
