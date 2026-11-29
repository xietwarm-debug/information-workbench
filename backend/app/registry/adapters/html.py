"""
adapters/html.py —— HTML 列表 / 详情适配器（正文提取瀑布 + 链接发现）

提取顺序（可被 monkeypatch / 也可被配置裁剪，声明在 `CHAIN` 里）：
  1. trafilatura —— 主适配器（多语言、带元数据），本环境已安装；
  2. readability —— readability-lxml（未安装时**如实报缺失**，不假装成功）；
  3. bs4_heuristic —— 自研块密度启发式（降级路径，纯 bs4+lxml，永远可用）；
  4. selector —— 站点级 CSS 选择器（人工维护，最后手段）。

`attempts` 会逐层记录 ok/chars/error，因此"到底走了哪一层"永远可审计——
这既是 §6.1 H10「选择器腐烂」的判据来源，也避免"结果还行但没人知道是怎么来的"。
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

from ...collectors.base import CollectedItem
from ...processing.text import clean_html_text
from ..identity import host_of
from .base import (Adapter, AdapterContext, AdapterResult, ErrorType, detect_encoding_or_text,
                   fetch_once, not_modified_result)

MIN_USABLE_TEXT = 300
LIST_MIN_DATED = 2
LIST_MIN_LINKS = 5
LIST_MIN_TEXT = 600

NAV_WORDS = (
    "首页", "登录", "注册", "订阅", "分享", "评论", "推荐阅读", "相关阅读", "Copyright",
    "版权所有", "隐私政策", "服务条款", "联系我们", "关于我们", "网站地图", "广告",
    "Sign in", "Sign up", "Log in", "Subscribe", "Newsletter", "Cookie", "Privacy Policy",
    "Terms of Service", "All rights reserved", "Share", "Advertisement", "Skip to content",
    "Read more", "More", "Home", "Menu", "Search",
)
BOILERPLATE_LINE = re.compile(
    r"^(首页|登录|注册|订阅|分享|评论|上一篇|下一篇|相关推荐|返回顶部|copyright|all rights reserved)\b",
    re.I)
DROP_TAGS = ("script", "style", "noscript", "nav", "header", "footer", "aside", "form",
             "iframe", "svg", "button", "select", "input")
DATE_IN_URL = re.compile(r"(20\d{2})[-/年.](0?[1-9]|1[0-2])[-/月.](0?[1-9]|[12]\d|3[01])")
DATE_COMPACT_IN_URL = re.compile(r"(20\d{2})(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])")
ASSET_EXT = re.compile(r"\.(css|js|png|jpg|jpeg|gif|svg|ico|woff2?|mp4|zip)(\?|$)", re.I)

# 统计载荷的守卫原因码：SDMX/JSON-stat 不是文章，绝不允许进正文瀑布（见 adapters/sdmx.py）
SDMX_GUARD_REASON = "SDMX_REQUIRES_ADAPTER"


# ================================================================ 多语言编码链
# 候选编码：header/meta 声明的优先，其后按"Web 上真实出现频率"排序。
# 为什么需要链而不是只信 header：ja/ko/zh 站大量页面 header 无 charset 或 meta 声明在 4KB 之后；
# de/fr/es 站常见 `charset=iso-8859-1` 实际是 cp1252（0x80-0x9F 区间），只按 latin-1 解会出现乱码。
ENCODING_CHAIN = ("utf-8", "utf-8-sig", "cp1252", "iso-8859-15", "gb18030", "big5",
                  "shift_jis", "cp932", "euc-jp", "euc-kr", "utf-16-le", "utf-16-be")
CHARSET_ALIASES = {"iso-8859-1": "cp1252", "latin-1": "cp1252", "latin1": "cp1252",
                   "iso8859-1": "cp1252", "windows-1252": "cp1252", "x-sjis": "cp932",
                   "sjis": "cp932", "shift-jis": "shift_jis", "utf8": "utf-8",
                   "euc_kr": "euc-kr", "euckr": "euc-kr", "gb2312": "gb18030",
                   "gbk": "gb18030", "ks_c_5601-1987": "euc-kr"}
# 典型 mojibake 特征：把 utf-8 字节按 latin-1 解出来的产物，以及 UTF-16 误解出来的 NUL 串
MOJIBAKE_MARKERS = ("Ã©", "Ã¨", "Ã ", "â€™", "â€œ", "â€", "Ã¼", "Ã¶", "Ã¤", "Ã±", "Ã§",
                    "ìŠ¤", "ãƒ", "ï¿½")


def _text_penalty(text: str) -> float:
    """
    解码质量打分（越小越好）。

    三项证据：
      * U+FFFD 替换符（硬错）；
      * mojibake 特征串（把 UTF-8 当 latin-1 解出来的产物）；
      * 若解出来的是 CJK/假名/谚文（说明多字节编码猜对了）给一个小额减分。
    """
    if not text:
        return 0.0
    sample = text[:20000]
    n = max(1, len(sample))
    bad = sample.count("\ufffd") * 3 + sum(sample.count(m) for m in MOJIBAKE_MARKERS)
    score = bad / n * 1000.0
    cjk = sum(1 for ch in sample if "\u3040" <= ch <= "\u30ff" or "\u4e00" <= ch <= "\u9fff"
              or "\uac00" <= ch <= "\ud7af")
    if cjk >= max(4, n // 200):
        score -= 2.0
    return score


def decode_html_bytes(data: bytes, content_type: str = "") -> tuple[str, str, list[str]]:
    """
    HTML 字节 → (text, encoding, evidence)。

    候选顺序：BOM → header charset → 正文 `<meta charset>`（扫前 8 KiB）→
    charset_normalizer 的猜测 → 通用候选链；
    每个候选都试解一次并按"替换符/mojibake 密度 + CJK 脚本证据"打分，取最优。
    这样 ja/ko/fr/de/es 页面不会因为 header 缺失或谎报而整篇乱码。
    """
    from ..fetch import charset_from_content_type  # 延迟导入避免循环

    evidence: list[str] = []
    candidates: list[tuple[str, str]] = []          # (encoding, 来源)

    def add(enc: str | None, why: str) -> None:
        if not enc:
            return
        norm = CHARSET_ALIASES.get(enc.strip().lower(), enc.strip().lower())
        if norm and all(norm != c[0] for c in candidates):
            candidates.append((norm, why))
            evidence.append("candidate=%s(%s)" % (norm, why))

    for bom, name in ((b"\xef\xbb\xbf", "utf-8-sig"), (b"\xff\xfe", "utf-16-le"),
                      (b"\xfe\xff", "utf-16-be")):
        if data.startswith(bom):
            add(name, "bom")
    add(charset_from_content_type(content_type), "header")
    m = re.search(rb"charset\s*=\s*[\"']?([\w\-:.]+)", data[:8192], re.I)
    if m:
        add(m.group(1).decode("ascii", "ignore"), "meta")
    declared = bool(candidates)
    if not declared:
        try:                            # 无声明：先问统计式检测器，比"按频率猜"更可靠
            from charset_normalizer import from_bytes
            best_guess = from_bytes(data).best()
            if best_guess is not None and best_guess.encoding:
                add(best_guess.encoding, "charset_normalizer")
        except Exception as exc:        # noqa: BLE001
            evidence.append("charset_normalizer_error=%s" % type(exc).__name__)
    for enc in ENCODING_CHAIN:
        add(enc, "chain")

    best: tuple[float, str, str, str] | None = None
    for enc, why in candidates:
        try:
            text = data.decode(enc, errors="replace")
        except LookupError:
            evidence.append("unknown_encoding=%s" % enc)
            continue
        penalty = _text_penalty(text)
        evidence.append("try=%s,penalty=%.2f" % (enc, penalty))
        if best is None or penalty < best[0] - 1e-9:
            best = (penalty, enc, text, why)
        if penalty <= 0.0 and why != "chain":
            break                       # 声明/检测通道已经零瑕疵：不必继续试
    if best is None:
        return data.decode("utf-8", "replace"), "utf-8-replace", evidence + ["fallback_utf8_replace"]
    penalty, enc, text, why = best
    evidence.append("picked=%s(%s),penalty=%.2f" % (enc, why, penalty))
    if penalty > 5.0:
        evidence.append("decode_quality=low")
    return text, enc, evidence


# ================================================================ 多语言日期
_MONTHS = {
    "en": {"jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
           "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
           "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9, "oct": 10,
           "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12},
    "fr": {"janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5,
           "juin": 6, "juillet": 7, "août": 8, "aout": 8, "septembre": 9, "octobre": 10,
           "novembre": 11, "décembre": 12, "decembre": 12},
    "de": {"januar": 1, "jänner": 1, "februar": 2, "märz": 3, "maerz": 3, "april": 4,
           "mai": 5, "juni": 6, "juli": 7, "august": 8, "september": 9, "oktober": 10,
           "november": 11, "dezember": 12},
    "es": {"enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6,
           "julio": 7, "agosto": 8, "septiembre": 9, "setiembre": 9, "octubre": 10,
           "noviembre": 11, "diciembre": 12},
}
_MONTH_LOOKUP: dict[str, tuple[int, str]] = {}
for _lang, _table in _MONTHS.items():
    for _name, _num in _table.items():
        _MONTH_LOOKUP.setdefault(_name, (_num, _lang))
_ALL_MONTHS = "|".join(sorted(_MONTH_LOOKUP, key=len, reverse=True))
_ISO_FULL = re.compile(r"^(\d{4})-(\d{2})-(\d{2})([T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?)?"
                       r"(Z|[+-]\d{2}:?\d{2})?$", re.I)


def _mk_date(name: str, y: int, mo: int, d: int, *, ambiguous: bool = False,
             text: str = "", fmt: str | None = None, hour: int = 0, minute: int = 0,
             second: int = 0):
    from datetime import datetime as _dt, timezone as _tz
    try:
        return {"date": _dt(y, mo, d, hour, minute, second, tzinfo=_tz.utc),
                "format": name, "precision": "DAY" if not hour else "EXACT",
                "ambiguous": ambiguous, "raw": (text or "")[:60], "strftime": fmt}
    except ValueError:
        return None


LOCALIZED_DATE_PATTERNS = (
    # 1. 日式/中式：2026年11月29日(金) 10時30分
    ("ja_kanji", re.compile(r"(20\d{2})\s*年\s*(1[0-2]|0?[1-9])\s*月\s*(3[01]|[12]\d|0?[1-9])\s*日"
                            r"(?:\s*[(（][^)）]{1,3}[)）])?"
                            r"(?:\s*(2[0-3]|1?\d)\s*[時时:]\s*([0-5]?\d)\s*分?)?")),
    # 2. 韩式：2026년 11월 29일
    ("ko_hangul", re.compile(r"(20\d{2})\s*년\s*(1[0-2]|0?[1-9])\s*월\s*(3[01]|[12]\d|0?[1-9])\s*일")),
    # 3. 点分：2026.11.29（年在前）
    ("y_dot_m_dot_d", re.compile(r"\b(20\d{2})\.(1[0-2]|0?[1-9])\.(3[01]|[12]\d|0?[1-9])\b")),
    # 4. 点分：29.11.2026（日在前，欧洲）
    ("d_dot_m_dot_y", re.compile(r"\b(3[01]|[12]\d|0?[1-9])\.(1[0-2]|0?[1-9])\.(20\d{2})\b")),
    # 5. 斜杠：29/11/2026（歧义：默认按日在前）
    ("d_slash_m_slash_y", re.compile(r"\b(3[01]|[12]\d|0?[1-9])/(1[0-2]|0?[1-9])/(20\d{2})\b")),
    # 6. 斜杠：2026/11/29（年在前，ja 站常见）
    ("y_slash_m_slash_d", re.compile(r"\b(20\d{2})/(1[0-2]|0?[1-9])/(3[01]|[12]\d|0?[1-9])\b")),
    # 7. 长月名 + 日在前：29 Nov 2026 / 29 novembre 2026 / 29. November 2026 / 29 de noviembre de 2026
    ("d_month_y", re.compile(r"\b(3[01]|[12]\d|0?[1-9])\.?\s*(?:de\s+|del\s+)?(%s)\.?,?\s*(?:de\s+)?(20\d{2})"
                             % _ALL_MONTHS, re.I)),
    # 8. 长月名 + 月在前：Nov 29, 2026 / November 29 2026
    ("month_d_y", re.compile(r"\b(%s)\.?\s+(3[01]|[12]\d|0?[1-9]),?\s+(20\d{2})"
                             % _ALL_MONTHS, re.I)),
)


def parse_localized_date(text: str, *, day_first: bool = True) -> dict | None:
    """
    多语言日期抽取（ja/ko/fr/de/es/en + ISO + 点分/斜杠/紧凑）。

    返回 `{"date","format","precision","ambiguous","raw"}`；解析不到返回 None。
    歧义格式（`29/11/2026`、`29.11.2026` 与 `2026.11.29` 同时可能）显式标 `ambiguous=True`，
    不静默替人选择——由调用方按站点语言决定（`day_first`）。
    """
    if not text:
        return None
    s = re.sub(r"\s+", " ", str(text))[:200]
    m = _ISO_FULL.match(s.strip())
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        hour = minute = 0
        if m.group(4):
            time_part = m.group(4).replace("T", " ").strip().split(":")
            hour = int(time_part[0] or 0)
            minute = int(time_part[1] or 0) if len(time_part) > 1 else 0
        return _mk_date("iso_8601", y, mo, d, text=s, hour=hour, minute=minute,
                        fmt="%Y-%m-%d")
    for name, pattern in LOCALIZED_DATE_PATTERNS:
        m = pattern.search(s)
        if not m:
            continue
        g = m.groups()
        lang = None
        if name in ("ja_kanji", "ko_hangul", "y_dot_m_dot_d", "y_slash_m_slash_d"):
            y, mo, d = int(g[0]), int(g[1]), int(g[2])
            lang = "ja" if name in ("ja_kanji", "y_slash_m_slash_d") else (
                "ko" if name == "ko_hangul" else "zh")
        elif name == "month_d_y":
            mo, lang = _month_of(g[0])
            d, y = int(g[1]), int(g[2])
        elif name == "d_month_y":
            d = int(g[0])
            mo, lang = _month_of(g[1])
            y = int(g[2])
        else:                       # 纯数字：日在前 / 月在前由 day_first 决定
            a, b, y = int(g[0]), int(g[1]), int(g[2])
            if day_first:
                d, mo = a, b
            else:
                mo, d = a, b
        if not mo:
            continue
        ambiguous = name in ("d_dot_m_dot_y", "d_slash_m_slash_y") and d <= 12
        hour = minute = 0
        if name == "ja_kanji" and len(g) > 3 and g[3]:
            hour = int(g[3])                    # 分组合法性已在正则里限定（0-23 / 0-59）
            minute = int(g[4] or 0) if len(g) > 4 and g[4] else 0
        got = _mk_date(name, y, mo, d, ambiguous=ambiguous, text=s, hour=hour, minute=minute)
        if not got:
            continue                        # 非法日期（如 2 月 30 日）：继续试下一个格式
        if lang:
            got["language"] = lang
        return got
    return None


def _month_of(token: str) -> tuple[int, str | None]:
    """月名 → (月份号, 语言)；支持 `November` / `novembre` / `November.` / `de noviembre de`。"""
    key = re.sub(r"[^\wÀ-ÿ\u4e00-\u9fff]", "", (token or "").lower())
    hit = _MONTH_LOOKUP.get(key)
    return (hit[0], hit[1]) if hit else (0, None)


def _visible_text(html: str, limit: int = 20000) -> str:
    """去标签取可见文本（日期兜底用；不走 trafilatura，避免为找日期再跑一次正文抽取）。"""
    try:
        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html[:400000], "lxml")
        for t in soup(DROP_TAGS):
            t.decompose()
        return re.sub(r"\s+", " ", soup.get_text(" ", strip=True))[:limit]
    except Exception:  # noqa: BLE001
        return re.sub(r"<[^>]+>", " ", html[:limit])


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
        d = {"adapter": self.adapter, "ok": self.ok, "char_len": len(self.text),
             "title": self.title, "author": self.author, "date": self.date,
             "date_source": self.date_source, "table_count": self.table_count,
             "image_count": self.image_count, "error": self.error,
             "elapsed_ms": self.elapsed_ms}
        d.update(self.metrics)
        return d


def text_metrics(text: str, *, link_density: float = 0.0) -> dict:
    """质量指纹（§6.1 H8/H11 与漂移基线的输入）。"""
    if not text:
        return {"paragraphs": 0, "nav_word_hits": 0, "nav_ratio": 0.0,
                "dup_line_ratio": 0.0, "avg_line_len": 0.0, "link_density": link_density}
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    nav_hits = sum(1 for l in lines if any(w in l for w in NAV_WORDS)) + \
        sum(1 for l in lines if BOILERPLATE_LINE.match(l))
    seen: dict[str, int] = {}
    for l in lines:
        seen[l] = seen.get(l, 0) + 1
    dup = sum(c - 1 for c in seen.values() if c > 1)
    return {"paragraphs": len(lines), "nav_word_hits": nav_hits,
            "nav_ratio": round(nav_hits / max(1, len(lines)), 4),
            "dup_line_ratio": round(dup / max(1, len(lines)), 4),
            "avg_line_len": round(sum(len(l) for l in lines) / max(1, len(lines)), 1),
            "link_density": link_density}


def _clean(text: str) -> str:
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n")
    # trafilatura 在 output_format="txt" + with_metadata=True 时会在正文前加一段 YAML 头
    # （`---` / `title:` / `url:` / `fingerprint:`），它既污染正文长度也让"变化检测"误判，
    # 09 文档 §6 的验收项明确要求"无 YAML/元数据头污染"，这里统一剥掉。
    text = re.sub(r"\A\s*---\s*\n.*?\n---\s*\n", "", text, flags=re.S)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


# ---------------------------------------------------------------- 1. trafilatura
def extract_trafilatura(html: str, url: str = "", **_kw) -> ExtractionResult:
    t0 = time.monotonic()
    try:
        import trafilatura
        from trafilatura.settings import use_config
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("trafilatura", False, error="import failed: %s" % exc)
    try:
        cfg = use_config()
        cfg.set("DEFAULT", "EXTRACTION_TIMEOUT", "0")
        raw = trafilatura.extract(html, url=url or None, output_format="txt",
                                  include_comments=False, include_tables=True,
                                  favor_recall=True, config=cfg, with_metadata=True)
        text = _clean(raw or "")
        tables = html.lower().count("<table")
        m = text_metrics(text)
        m["tables_in_html"] = tables
        meta: dict = {}
        try:
            tree = trafilatura.extract_metadata(html, default_url=url or None)
            if tree is not None:
                meta = {"title": tree.title, "author": tree.author, "date": tree.date}
        except Exception:  # noqa: BLE001
            meta = {}
        return ExtractionResult("trafilatura", bool(text), text=text, title=meta.get("title"),
                                author=meta.get("author"), date=meta.get("date"),
                                date_source="trafilatura_metadata" if meta.get("date") else None,
                                table_count=tables,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("trafilatura", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# ---------------------------------------------------------------- 2. readability
def extract_readability(html: str, url: str = "", **_kw) -> ExtractionResult:
    """readability-lxml 未安装时如实返回 ok=False（由瀑布继续往下走，不伪造正文）。"""
    t0 = time.monotonic()
    try:
        from readability import Document
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("readability", False,
                                error="readability-lxml 未安装（%s）" % type(exc).__name__)
    try:
        from lxml import html as lxml_html
        doc = Document(html)
        summary_html = doc.summary(html_partial=True)
        tree = lxml_html.fromstring(summary_html) if summary_html.strip() else None
        text = _clean(tree.text_content() if tree is not None else "")
        links = tree.findall(".//a") if tree is not None else []
        link_text = sum(len("".join(a.itertext())) for a in links)
        m = text_metrics(text, link_density=round(link_text / max(1, len(text)), 4))
        tables = len(tree.findall(".//table")) if tree is not None else 0
        imgs = len(tree.findall(".//img")) if tree is not None else 0
        return ExtractionResult("readability", bool(text), text=text,
                                title=doc.short_title(), table_count=tables, image_count=imgs,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("readability", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# ---------------------------------------------------------------- 3. bs4 块密度
def extract_bs4_heuristic(html: str, url: str = "", **_kw) -> ExtractionResult:
    t0 = time.monotonic()
    try:
        from bs4 import BeautifulSoup
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("bs4_heuristic", False, error="import failed: %s" % exc)
    try:
        soup = BeautifulSoup(html, "lxml")
        title_tag = soup.find("title")
        title = title_tag.get_text(strip=True) if title_tag else None
        author = None
        for name in ("author", "article:author", "twitter:creator"):
            tag = soup.find("meta", attrs={"name": name}) or soup.find(
                "meta", attrs={"property": name})
            if tag and tag.get("content"):
                author = tag["content"].strip()[:120]
                break
        tables = len(soup.find_all("table"))
        for t in soup.find_all(DROP_TAGS):
            t.decompose()
        candidates = []
        kw = re.compile(r"(article|content|post|entry|main|body|detail|text|正文|内容)", re.I)
        for el in soup.find_all(["article", "div", "section", "main"]):
            ident = " ".join([el.get("class") and " ".join(el.get("class")) or "",
                              el.get("id") or ""])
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
                p.get_text(" ", strip=True)
                for p in candidates[0][1].find_all(["p", "li", "h2", "h3", "td"])))
        m = text_metrics(text, link_density=round(
            sum(len(a.get_text(strip=True)) for a in soup.find_all("a")) / max(1, len(text)), 4))
        m["tables_in_html"] = tables
        return ExtractionResult("bs4_heuristic", bool(text), text=text, title=title,
                                author=author, table_count=tables,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("bs4_heuristic", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# ---------------------------------------------------------------- 4. selector
def extract_selector(html: str, url: str = "", *, selectors: list[str] | None = None,
                     **_kw) -> ExtractionResult:
    t0 = time.monotonic()
    if not selectors:
        return ExtractionResult("selector", False, error="no selectors configured")
    try:
        from bs4 import BeautifulSoup
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("selector", False, error="import failed: %s" % exc)
    try:
        soup = BeautifulSoup(html, "lxml")
        best = ""
        used = None
        for sel in selectors:
            try:
                nodes = soup.select(sel)
            except Exception:  # noqa: BLE001 — 非法选择器只算未命中
                continue
            if nodes:
                txt = _clean("\n".join(n.get_text("\n", strip=True) for n in nodes))
                if len(txt) > len(best):
                    best, used = txt, sel
        m = text_metrics(best)
        m["matched_selector"] = used
        return ExtractionResult("selector", bool(best), text=best,
                                elapsed_ms=int((time.monotonic() - t0) * 1000), metrics=m)
    except Exception as exc:  # noqa: BLE001
        return ExtractionResult("selector", False,
                                error="%s: %s" % (type(exc).__name__, str(exc)[:200]),
                                elapsed_ms=int((time.monotonic() - t0) * 1000))


# 瀑布：名字 → 实现（测试与运维可以只替换表项而不改流程）
EXTRACTORS = {
    "trafilatura": extract_trafilatura,
    "readability": extract_readability,
    "bs4_heuristic": extract_bs4_heuristic,
    "selector": extract_selector,
}
CHAIN = ("trafilatura", "readability", "bs4_heuristic", "selector")


def extract_content(html: str, url: str, *, config: dict | None = None,
                    chain: tuple[str, ...] | None = None) -> dict:
    """
    按 CHAIN 顺序尝试，直到某层产出 ≥ MIN_USABLE_TEXT 字符（或最后一层）。
    返回 {"text","adapter","attempts","ok","metrics"}；attempts 里逐层留痕。
    """
    cfg = config or {}
    selectors = cfg.get("selectors") or cfg.get("content_selectors") or []
    order = tuple(cfg.get("chain") or chain or CHAIN)
    attempts: list[dict] = []
    best: ExtractionResult | None = None
    for name in order:
        fn = EXTRACTORS.get(name)
        if fn is None:
            attempts.append({"stage": name, "ok": False, "chars": 0,
                             "error": "unknown extractor"})
            continue
        try:
            if name == "selector":
                r = fn(html, url, selectors=selectors)
            else:
                r = fn(html, url)
        except Exception as exc:  # noqa: BLE001 —— 任何一层崩掉都不能打断瀑布
            attempts.append({"stage": name, "ok": False, "chars": 0,
                             "error": "%s: %s" % (type(exc).__name__, str(exc)[:120])})
            continue
        attempts.append({"stage": name, "ok": bool(r.ok), "chars": len(r.text),
                         "error": r.error})
        if r.ok and r.text:
            if best is None or len(r.text) > len(best.text):
                best = r
            if len(r.text) >= int(cfg.get("min_chars", MIN_USABLE_TEXT)):
                break
    if best is None:
        return {"text": "", "adapter": None, "attempts": attempts, "ok": False, "metrics": {}}
    return {"text": best.text, "adapter": best.adapter, "attempts": attempts, "ok": True,
            "metrics": best.metrics, "title": best.title, "author": best.author}


# ---------------------------------------------------------------- 链接与日期
def collect_links(html: str, base_url: str, limit: int = 60) -> list[dict]:
    """
    同域内容链接（带日期线索）。列表页判据与漂移基线的共同输入。

    日期线索三处（真实站点三种排版都常见，缺一条就会把"有日期的列表页"误判成"无结构"）：
      ① 链接 URL 里含日期（`/2026-11-01/xx.html`、中文政府站 `202611/t20261127_1.html`）
      ② 链接自身文本里含日期
      ③ 链接所在 `<li>/<div>/<tr>` 的文本或 `<time datetime=...>` 里含日期
    """
    from bs4 import BeautifulSoup

    out: list[dict] = []
    try:
        soup = BeautifulSoup(html[:1500000], "lxml")
    except Exception:  # noqa: BLE001
        return out
    seen: set[str] = set()
    base_host = host_of(base_url)
    for a in soup.find_all("a", href=True):
        href = (a["href"] or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        full = urljoin(base_url, href)
        if not full.startswith("http"):
            continue
        if host_of(full) != base_host:
            continue
        if ASSET_EXT.search(full):
            continue
        text = a.get_text(" ", strip=True)[:160]
        if len(text) < 4:
            continue
        key = full.split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        nearby = ""
        parent = a.find_parent(["li", "tr", "div", "article", "p"])
        if parent is not None:
            time_tag = parent.find("time")
            nearby = parent.get_text(" ", strip=True)[:200]
            if time_tag is not None and time_tag.get("datetime"):
                nearby += " " + str(time_tag["datetime"])[:40]
        date = None
        m = DATE_IN_URL.search(full + " " + text + " " + nearby) or \
            DATE_COMPACT_IN_URL.search(full)
        if m:
            date = "%s-%02d-%02d" % (m.group(1), int(m.group(2)), int(m.group(3)))
        out.append({"url": full, "text": text, "date": date})
        if len(out) >= limit:
            break
    return out


def extract_date(html: str, url: str) -> dict:
    """
    复用仓内 8 级日期瀑布（research/date_extractor.py），不另造第二套；
    瀑布取不到时再走**多语言文本日期**兜底（ja/ko/fr/de/es 署名行在瀑布里会漏）。

    返回值多带一个 `multilang` 标记，便于区分"瀑布命中"与"兜底命中"。
    """
    try:
        from ...research.date_extractor import extract_publication_date
        res = extract_publication_date(html=html[:400000], url=url)
    except Exception as exc:  # noqa: BLE001
        res = {"published_at": None, "source": None,
               "error": "%s: %s" % (type(exc).__name__, exc)}
    dt = res.get("published_at")
    if dt is not None:
        return {"date": dt.isoformat() if hasattr(dt, "isoformat") else None,
                "source": res.get("source"), "precision": res.get("precision"),
                "multilang": False}
    guess = parse_localized_date(_visible_text(html)[:4000])
    if guess:
        return {"date": guess["date"].isoformat(), "source": "multilang_text",
                "precision": guess.get("precision"), "multilang": True,
                "format": guess.get("format"), "ambiguous": guess.get("ambiguous")}
    return {"date": None, "source": res.get("source"), "error": res.get("error"),
            "multilang": False}


# ---------------------------------------------------------------- 适配器
class HtmlAdapter(Adapter):
    """HTML 列表页：链接发现 + 正文瀑布（列表页正文只作"是否有内容"的旁证）。"""
    kind = "html_list"
    adapter_name = "html_trafilatura"
    degradation_path = "html_to_selector"
    default_config = {"selectors": [], "max_items": 60}

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx, detail_mode=False)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx, detail_mode=False)

    # ---- 共用实现
    def _run(self, ctx: AdapterContext, *, detail_mode: bool) -> AdapterResult:
        out, early = fetch_once(ctx, accept="text/html;q=0.9, */*;q=0.5",
                                etag=ctx.etag, last_modified=ctx.last_modified)
        if early is not None:
            return early
        if out.not_modified:
            return not_modified_result(ctx, out)

        det = detect_encoding_or_text(out.content, out.content_type)
        # 统计载荷守卫：SDMX/JSON-stat 当正文抽只会得到一堆数字垃圾（丢维度、丢单位、丢修订标记）
        guard = _sdmx_guard(out.content, out.content_type)
        if guard is not None:
            return guard
        html, enc, decode_chain = decode_html_bytes(out.content, out.content_type)
        ext = extract_content(html, ctx.endpoint_url, config=ctx.config)
        links = [] if detail_mode else collect_links(html, ctx.endpoint_url,
                                                     limit=max(10, int(ctx.max_items)))
        dated = [l for l in links if l.get("date")]
        best_len = len(ext["text"])
        date_info = extract_date(html, ctx.endpoint_url)

        res = AdapterResult(ok=True, items=[], http_status=out.status, etag=out.etag,
                            last_modified=out.last_modified, requests_used=ctx.budget.used,
                            elapsed_ms=out.total_ms, bytes_received=out.bytes_received,
                            observed_format=det.fmt, final_url=out.final_url,
                            content_type=out.content_type, encoding=enc,
                            truncated=out.truncated,
                            levels={"sample_obtained": False, "sample_parsed": False},
                            raw={"detect": det.as_dict(),
                                 "decode_chain": decode_chain,
                                 "extract": {"adapter": ext["adapter"],
                                             "attempts": ext["attempts"],
                                             "metrics": ext.get("metrics") or {}},
                                 "list_quality": {"links": len(links), "dated_links": len(dated),
                                                  "best_text_len": best_len},
                                 "date": date_info,
                                 "discovered_feeds": _feeds_in_html(out.content)})
        if det.fmt not in ("html", "text"):
            res.add_issue("KIND_FORMAT_MISMATCH", severity="warning", field_="endpoint",
                          message="声明为 HTML 但实测格式是 %s" % det.fmt)
        res.text_chars = best_len
        res.date_available = bool(date_info.get("date"))
        res.date_source = date_info.get("source")
        res.sample_count = len(links)

        if detail_mode:
            res.levels["sample_obtained"] = best_len > 0
            res.levels["sample_parsed"] = best_len >= MIN_USABLE_TEXT
            res.items = [CollectedItem(url=ctx.endpoint_url,
                                       title=(ext.get("title") or "")[:400],
                                       summary=ext["text"][:1500],
                                       content_html="",
                                       published_at=None,
                                       raw={"extract_adapter": ext["adapter"]})]
        else:
            res.levels["sample_obtained"] = bool(links) or best_len > 0
            res.levels["sample_parsed"] = (len(dated) >= LIST_MIN_DATED) or \
                (len(links) >= LIST_MIN_LINKS and best_len >= LIST_MIN_TEXT)
            res.items = [CollectedItem(url=l["url"], title=l["text"][:400],
                                       summary="", content_html="",
                                       published_at=None,
                                       raw={"link_date": l.get("date")})
                         for l in links]
            res.detail_url = links[0]["url"] if links else None
            res.items = res.items[: max(1, int(ctx.max_items))]

        if not res.levels["sample_parsed"]:
            res.add_issue("SELECTOR_OR_LIST_WEAK", severity="warning", field_="endpoint",
                          message=("列表页判据未达成：links=%d dated=%d best_text=%d"
                                   % (len(links), len(dated), best_len)))
        res.note = ("%s，正文层=%s（%d 字符），链接 %d"
                    % (det.fmt, ext["adapter"] or "none", best_len, len(links)))
        return res


class HtmlDetailAdapter(HtmlAdapter):
    """HTML 详情页：判据就是"正文 ≥300 字符"，比列表页严格得多。"""
    kind = "html_detail"
    adapter_name = "html_trafilatura"
    degradation_path = "html_to_selector"

    def probe(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx, detail_mode=True)

    def collect(self, ctx: AdapterContext) -> AdapterResult:
        return self._run(ctx, detail_mode=True)


def _feeds_in_html(data: bytes) -> list[str]:
    from .feed import detect_feed_in_html
    return detect_feed_in_html(data)


def _sdmx_guard(data: bytes, content_type: str) -> AdapterResult | None:
    """
    统计载荷守卫：识别到 SDMX/JSON-stat 就**拒绝按正文处理**，并指向 `sdmx` 适配器。

    这是任务书"禁止把 SDMX 响应当正文丢给 HTML 提取器"的落点：
    正文瀑布对它只会产出"数字列表"（维度、单位、修订状态全丢），
    与其产出似是而非的条目，不如显式报 `PARSE` + `SDMX_REQUIRES_ADAPTER`。
    """
    from .sdmx import looks_like_sdmx

    text = data[:200000].decode("utf-8", "replace")
    if not looks_like_sdmx(text, content_type=content_type):
        return None
    res = AdapterResult(ok=False, error_type=ErrorType.PARSE.value,
                        reason_code=SDMX_GUARD_REASON,
                        error_message="响应是统计载荷（SDMX/JSON-stat），不能按文章正文提取",
                        note="改用 sdmx 适配器（数据点语义）或降级到官方 JSON/HTML 页",
                        levels={"sample_obtained": False, "sample_parsed": False},
                        raw={"guard": SDMX_GUARD_REASON, "extractor": None,
                             "html_extractor_used": False,
                             "degrade_to": "sdmx"})
    res.add_issue("SDMX_AS_HTML", severity="error", field_="endpoint",
                  message="统计响应被投递到 HTML 适配器，已拒绝（避免把数据点当正文）")
    return res


ADAPTER = HtmlAdapter()
ADAPTER_DETAIL = HtmlDetailAdapter()
